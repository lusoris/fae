# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read the Git index and detect entries that can change checkout content."""

from __future__ import annotations

import os
import posixpath
import re
import shlex
import stat
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import NamedTuple

ATTRIBUTES = ("filter", "working-tree-encoding")
ALLOWED_MODES = frozenset({"100644", "100755"})
Entry = tuple[str, int, str]
AttributeValues = dict[tuple[str, str], str]
SHELL_OPERATORS = "();<>|&"
WORKFLOW_KEY = re.compile(r"^( *)(- )?([A-Za-z0-9_-]+):(.*)$")
WORKFLOW_BLOCK = re.compile(r"[|>](?:[1-9][+-]?|[+-][1-9]?)?(?:[ \t]+#.*)?")
WORKFLOW_DIRECTORY = re.compile(
    r"""(?:"([^"\\]*)"|'([^']*)'|([^'"\s\[\]{}&*!|>@`#?][^\r\n]*?))(?:[ \t]+#.*)?"""
)
WORKFLOW_PLACEMENT_ERROR = "cannot place command in a block-style workflow run step"
PYTHON_IMPORT_SETTINGS = frozenset({"PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE"})
SCANNER_ENV_NAMES = (
    "PATH",  # Resolves the installed scanner and its helper executables.
    "HOME",  # Supplies the scanner's home directory for runtime state.
    "LANG", "LC_ALL",  # Select the scanner's locale and text encoding.
    "TMPDIR",  # Selects the directory for temporary scanner files.
    "NO_COLOR",  # Preserves the caller's diagnostic color preference.
)


class WorkflowEntry(NamedTuple):
    """Record a YAML key, its inline value and the half-open span of its physical lines."""

    key: str
    value: str
    start: int
    stop: int


def git_environment() -> dict[str, str]:
    """Remove inherited Git overrides before inspecting the checkout."""
    # The comprehension visits at most len(os.environ) inherited variables.
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def scanner_environment(git_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Keep scanner runtime settings and preserve explicit Git fixture isolation."""
    # SCANNER_ENV_NAMES contains six runtime variable names.
    env = {name: os.environ[name] for name in SCANNER_ENV_NAMES if name in os.environ}
    if git_env is not None:
        # These exact fixture values disable global and system Git configuration.
        if git_env.get("GIT_CONFIG_GLOBAL") == os.devnull:
            env["GIT_CONFIG_GLOBAL"] = os.devnull
        if git_env.get("GIT_CONFIG_NOSYSTEM") == "1":
            env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def tracked_entries(cwd: Path, *, env: dict[str, str] | None = None) -> list[Entry]:
    """Return mode, stage and path for each index entry."""
    completed = subprocess.run(
        ["git", "ls-files", "--cached", "-s", "-z"], cwd=cwd,
        env=git_environment() if env is None else env, capture_output=True, timeout=30, check=True,
    )
    records = os.fsdecode(completed.stdout).split("\0")[:-1]
    entries = []
    # Git emits at most len(records) index entries.
    for record in records:
        header, path = record.split("\t", 1)
        mode, _, stage = header.split()
        entries.append((mode, int(stage), path))
    return entries


def read_attributes(cwd: Path, data: bytes, env: dict[str, str], *, cached: bool) -> AttributeValues:
    """Read explicit filter and encoding attributes from one Git view.

    Values are the text `git check-attr` prints, so an unset attribute and the value `unset`
    are the same string.
    """
    view = ["--cached"] if cached else []
    completed = subprocess.run(
        ["git", "check-attr", "--all", "-z", "--stdin", *view],
        cwd=cwd, input=data, env=env, capture_output=True, timeout=30, check=True,
    )
    fields = os.fsdecode(completed.stdout).split("\0")[:-1]
    # Git emits at most len(fields) // 3 triples of path, attribute and value.
    return {
        (path, attribute): value
        for path, attribute, value in zip(fields[::3], fields[1::3], fields[2::3])
        if attribute in ATTRIBUTES
    }


def unset_filter_configured(cwd: Path, env: dict[str, str]) -> bool:
    """Check whether any Git config key defines a filter named unset."""
    completed = subprocess.run(
        ["git", "config", "--get-regexp", r"^filter\.unset\."], cwd=cwd, env=env,
        capture_output=True, timeout=30, check=False,
    )
    if completed.returncode not in (0, 1):
        completed.check_returncode()
    return bool(completed.stdout)


def attribute_faults(cwd: Path, paths: list[str], *, env: dict[str, str] | None = None) -> dict[str, str]:
    """Refuse checkout transformations and attribute disagreements between Git views.

    Git reports `-filter` and `filter=unset` with the same value `unset`, so this function
    cannot tell them apart: a path with one form in the index and the other in the working
    tree is not a disagreement. The value `unset` passes only while no Git config key
    `filter.unset.*` exists; when one does, it is refused as
    `unsupported Git attribute filter: 'unset'`.
    """
    env = git_environment() if env is None else env
    data = os.fsencode("\0".join(paths) + "\0") if paths else b""
    indexed = read_attributes(cwd, data, env, cached=True)
    working = read_attributes(cwd, data, env, cached=False)
    # The index view contains at most two attributes per supplied path.
    has_unset = any(attribute == "filter" and value == "unset" for (_, attribute), value in indexed.items())
    allow_unset = not has_unset or not unset_filter_configured(cwd, env)
    faults = {}
    # Each view contains at most two attributes per supplied path.
    for path, attribute in sorted(indexed.keys() | working.keys()):
        key = (path, attribute)
        index_value, working_value = indexed.get(key), working.get(key)
        if index_value != working_value:
            index_label = repr(index_value) if index_value is not None else "absent"
            working_label = repr(working_value) if working_value is not None else "absent"
            fault = f"Git attribute {attribute} differs: index {index_label}, working tree {working_label}"
        elif attribute == "filter" and index_value == "unset" and allow_unset:
            continue
        else:
            fault = f"unsupported Git attribute {attribute}: {index_value!r}"
        faults[path] = f"{faults[path]} | {fault}" if path in faults else fault
    return faults


def tree_faults(entries: list[Entry], attributes: dict[str, str]) -> dict[str, str]:
    """Combine index and attribute faults, prioritizing unsupported index entries."""
    faults: dict[str, str] = {}
    # The index has at most len(entries) entries, including conflict stages.
    for mode, stage, path in entries:
        if mode not in ALLOWED_MODES:
            faults.setdefault(path, f"unsupported Git mode {mode}")
        elif stage != 0:
            faults.setdefault(path, f"unsupported Git stage {stage}")
    return attributes | faults


def is_workflow(path: PurePosixPath) -> bool:
    """Recognize .yml and .yaml files directly under .github/workflows."""
    return path.parent == PurePosixPath(".github/workflows") and path.suffix in (".yml", ".yaml")


def consumer_lines(cwd: Path, tracked: set[str]) -> Iterator[tuple[str, int, str]]:
    """Yield tracked consumer lines with continuations joined and full-line comments skipped."""
    # The Git index supplies len(tracked) candidate paths.
    for path in sorted(tracked):
        relative = PurePosixPath(path)
        if not (is_workflow(relative) or path in ("Makefile", "lefthook.yml") or relative.suffix == ".sh"):
            continue
        source = cwd / path
        if not stat.S_ISREG(source.lstat().st_mode):
            raise ValueError(f"{path}: expected a tracked regular consumer file")
        lines = source.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
        start = 1
        pending: list[str] = []
        # A consumer supplies len(lines) physical lines.
        for number, line in enumerate(lines, start=1):
            if line.lstrip().startswith("#"):
                continue
            if not pending:
                start = number
            trailing_backslashes = len(line) - len(line.rstrip("\\"))
            if trailing_backslashes % 2:
                pending.append(line[:-1])
                continue
            pending.append(line)
            yield path, start, "".join(pending)
            pending.clear()
        if pending:
            yield path, start, "".join(pending)


def shell_without_comment(line: str) -> str:
    """Trim an unquoted, unescaped hash at a shell word boundary and keep hashes inside words."""
    quote = ""
    escaped = False
    boundary = True
    # Each iteration reads one of the len(line) characters.
    for index, character in enumerate(line):
        if escaped:
            escaped = False
        elif character == "\\" and quote != "'":
            escaped = True
            boundary = False
        elif quote:
            if character == quote:
                quote = ""
        elif character in "'\"":
            quote = character
            boundary = False
        elif character == "#" and boundary:
            return line[:index]
        else:
            boundary = character in " \t\r\n" + SHELL_OPERATORS
    return line


def shell_words(line: str) -> list[str]:
    """Read shell-like words and operators, stopping at word-start comments without evaluating expansions."""
    lexer = shlex.shlex(shell_without_comment(line), posix=True, punctuation_chars=SHELL_OPERATORS)
    lexer.whitespace_split = True
    lexer.commenters = ""
    words = []
    # Each token consumes at least one of the len(line) input characters.
    for _ in range(len(line)):
        try:
            word = lexer.get_token()
        except ValueError:
            break
        if word is None:
            break
        words.append(word)
    return words


def workflow_entries(lines: list[str], start: int, stop: int, *, steps: bool = False) -> list[WorkflowEntry]:
    """Read one indentation level of a block mapping or step sequence with physical line spans."""
    entries: list[WorkflowEntry] = []
    depth = None
    # The span contains at most stop - start physical lines.
    for index in range(start, stop):
        line = lines[index]
        content = line.lstrip(" ")
        if not content or content.startswith("#") or (start == 0 and content in ("---", "...")):
            continue
        indent = len(line) - len(content)
        if depth is None:
            depth = indent
        if indent > depth:
            continue
        if not steps and entries and content.startswith("- ") and indent == depth:
            # YAML allows a mapping value's sequence to begin at the same indentation as its key.
            continue
        match = WORKFLOW_KEY.fullmatch(line)
        if match is None and start == 0 and re.match(r"""^(['"])on\1:""", line):
            # Quoting the top-level trigger key keeps YAML 1.1 tools from reading it as a boolean.
            match = WORKFLOW_KEY.fullmatch("on" + line[4:])
        if indent != depth or match is None or bool(match[2]) != steps:
            raise ValueError(WORKFLOW_PLACEMENT_ERROR)
        if entries:
            entries[-1] = entries[-1]._replace(stop=index)
        entries.append(WorkflowEntry(match[3], match[4].strip(), index, stop))
    return entries


def workflow_keys(entries: list[WorkflowEntry]) -> dict[str, WorkflowEntry]:
    """Index a block mapping's entries and refuse duplicate keys."""
    # Each of the len(entries) entries supplies one key.
    keys = {entry.key: entry for entry in entries}
    if len(keys) != len(entries):
        raise ValueError(WORKFLOW_PLACEMENT_ERROR)
    return keys


def workflow_children(lines: list[str], entry: WorkflowEntry, *, steps: bool = False) -> list[WorkflowEntry]:
    """Read a key's block children after refusing inline mapping or sequence values."""
    if entry.value and not entry.value.startswith("#"):
        raise ValueError(WORKFLOW_PLACEMENT_ERROR)
    return workflow_entries(lines, entry.start + 1, entry.stop, steps=steps)


def workflow_owner(entries: list[WorkflowEntry], index: int) -> WorkflowEntry:
    """Find the job or step whose line span contains the install, or refuse its placement."""
    # The mapping or sequence supplies len(entries) disjoint spans.
    for entry in entries:
        if entry.start <= index < entry.stop:
            return entry
    raise ValueError(WORKFLOW_PLACEMENT_ERROR)


def workflow_default_directory(lines: list[str], defaults: WorkflowEntry | None) -> WorkflowEntry | None:
    """Return a block defaults.run.working-directory entry when present."""
    if defaults is None:
        return None
    run = workflow_keys(workflow_children(lines, defaults)).get("run")
    return None if run is None else workflow_keys(workflow_children(lines, run)).get("working-directory")


def repository_path(path: str) -> str:
    """Normalize a nonempty POSIX path and refuse absolute paths and paths outside the checkout."""
    normalized = posixpath.normpath(path)
    if not path or posixpath.isabs(path) or normalized == ".." or normalized.startswith("../"):
        raise ValueError(f"{path!r} must be relative to and stay within the repository")
    return normalized


def workflow_directory_value(lines: list[str], entry: WorkflowEntry) -> str:
    """Read one literal directory scalar and refuse expressions, multiline values and paths outside the checkout."""
    value = entry.value
    match = WORKFLOW_DIRECTORY.fullmatch(value)
    # The entry has at most entry.stop - entry.start - 1 continuation lines.
    multiline = any(line.strip() and not line.lstrip().startswith("#") for line in lines[entry.start + 1:entry.stop])
    if match is None or multiline:
        raise ValueError(f"unsupported workflow working-directory {value!r}")
    path = match[1] or match[2] or match[3] or ""
    if "${{" in path:
        raise ValueError(f"unsupported workflow working-directory {path!r}")
    try:
        return repository_path(path)
    except ValueError as exc:
        raise ValueError(f"workflow working-directory {exc}") from exc


def workflow_working_directory(cwd: Path, consumer: str, number: int) -> str:
    """Resolve a workflow run line's step, job or workflow directory, defaulting to the checkout root."""
    lines = (cwd / consumer).read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    index = number - 1
    top = workflow_keys(workflow_entries(lines, 0, len(lines)))
    try:
        jobs = workflow_keys(workflow_children(lines, top["jobs"]))
        job = workflow_owner(list(jobs.values()), index)
        job_keys = workflow_keys(workflow_children(lines, job))
        step = workflow_owner(workflow_children(lines, job_keys["steps"], steps=True), index)
        # Replace the sequence marker with spaces so the first step key aligns with its siblings.
        indent = len(lines[step.start]) - len(lines[step.start].lstrip(" "))
        lines[step.start] = " " * (indent + 2) + lines[step.start][indent + 2:]
        step_keys = workflow_keys(workflow_entries(lines, step.start, step.stop))
        run = step_keys["run"]
    except KeyError as exc:
        raise ValueError(WORKFLOW_PLACEMENT_ERROR) from exc
    if not run.start <= index < run.stop or run.value.startswith(("{", "[", "&", "*", "!")):
        raise ValueError(WORKFLOW_PLACEMENT_ERROR)
    if index != run.start and not WORKFLOW_BLOCK.fullmatch(run.value):
        raise ValueError(WORKFLOW_PLACEMENT_ERROR)
    directory = (
        step_keys.get("working-directory")
        or workflow_default_directory(lines, job_keys.get("defaults"))
        or workflow_default_directory(lines, top.get("defaults"))
    )
    return "." if directory is None else workflow_directory_value(lines, directory)

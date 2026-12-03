# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read the Git index and detect entries that can change checkout content."""

from __future__ import annotations

import os
import shlex
import stat
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath

ATTRIBUTES = ("filter", "working-tree-encoding")
ALLOWED_MODES = frozenset({"100644", "100755"})
Entry = tuple[str, int, str]
AttributeValues = dict[tuple[str, str], str]
SHELL_OPERATORS = "();<>|&"
PYTHON_IMPORT_SETTINGS = frozenset({"PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE"})
SCANNER_ENV_NAMES = (
    "PATH",  # Resolves the installed scanner and its helper executables.
    "HOME",  # Supplies the scanner's home directory for runtime state.
    "LANG", "LC_ALL",  # Select the scanner's locale and text encoding.
    "TMPDIR",  # Selects the directory for temporary scanner files.
    "NO_COLOR",  # Preserves the caller's diagnostic color preference.
)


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
    """Read explicit filter and encoding attributes from one Git view."""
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
    """Refuse checkout transformations and attribute disagreements between Git views."""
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


def consumer_lines(cwd: Path, tracked: set[str]) -> Iterator[tuple[str, int, str]]:
    """Yield tracked consumer lines with continuations joined and full-line comments skipped."""
    # The Git index supplies len(tracked) candidate paths.
    for path in sorted(tracked):
        relative = PurePosixPath(path)
        workflow = relative.parent == PurePosixPath(".github/workflows") and relative.suffix in (".yml", ".yaml")
        if not (workflow or path in ("Makefile", "lefthook.yml") or relative.suffix == ".sh"):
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


def shell_words(line: str) -> list[str]:
    """Read shell-like words and operators without evaluating expansions."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=SHELL_OPERATORS)
    lexer.whitespace_split = True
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

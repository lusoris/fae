# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Allow-list checks for Renovate's pip-compile manager configuration and pip locks.

Mirrors the Renovate 45.16.1 pip-compile extractor (`common.ts`, `extract.ts`) and
the repository's lock conventions:
- `renovate.json` has no top-level `pip_requirements` key (only absence passes, so the
  manager stays on for other requirements files such as `tools/ge_mcp/requirements.txt`)
  and exactly one `packageRules` entry (at most `MAX_PACKAGE_RULES` entries) whose
  `matchManagers` names `pip_requirements`; that entry holds only `description` (a
  non-empty string), `matchManagers` `["pip_requirements"]`, `enabled` strictly `False`
  and `matchFileNames` listing exactly the three expected lock paths below as literal
  strings without duplicates. `renovate.json` also sets
  `pip-compile.managerFilePatterns` (at most `MAX_PATTERNS` entries) to
  `/<regex>/` strings matching `.config/docs/requirements.txt`,
  `.config/semgrep/requirements.txt` and
  `requirements-test.txt` and no other tracked path (at most `MAX_TRACKED_FILES`
  paths). A tracked path containing CR or LF is a fault (fail closed) and is left out
  of pattern matching, because Python `$` also matches before a final newline while
  JavaScript `RegExp` without `m` does not.
- Each matched expected lock has regular-file Git index mode (`100644` or `100755`),
  starts with leading `#` comment lines and a four-space `#    uv pip compile ...`
  header matched by Renovate's header regex (at most `MAX_HEADER_ARGS` words), uses
  only this repository's uv option allow-list (`--generate-hashes`, `--universal`,
  `--python-version=`, `--exclude-newer=`, `--override=`, `--output-file=`) with `=`
  on every value-taking option and no duplicates, carries `--generate-hashes`, sets
  `--output-file=` to the lock's
  own path and `--exclude-newer=P3D`, names a readable regular-mode (`100644` or
  `100755`) tracked path when `--override=` is given, carries no `-` stdin token, and
  names at least one readable regular-mode tracked `.in` file as a positional argument
  (header words split on ASCII whitespace).
- Every `.in` file (at most `MAX_LOCK_LINES` lines) contains at least one exact
  `name==version` pin and no unpinned directives; every lock (at most `MAX_LOCK_LINES`
  lines) contains only comment, blank, four-space comment or `--hash=sha256:...`, and
  unindented `name==version` lines, and every unindented pin is followed by at least
  one `--hash=sha256:` line joined to it by trailing ` \` continuations, with no hash
  line that continues nothing and no unindented line other than a blank or `#` line
  right after a line ending in ` \`, which pip would join to the previous requirement
  (what `pip install --require-hashes` needs); and when lock
  lines have no format faults, every
  `.in` pin (under PEP 503 name normalization) matches every version recorded for that
  package in its lock.
- Validation reads `renovate.json`, each matched lock, any `--override=` file, and each
  `.in` source through one `read_text(rel_path)` seam, defaulting to `read_live`, which
  runs the parent-directory symlink checks and `test_renovate_preset._read_bounded_bytes`
  (1 MiB cap, final component opened without following a symlink) together in one
  `call_within` worker under one 10 s deadline, refusing a working-tree symlink at any
  level, and turning reader `OSError`, `UnicodeDecodeError`, `ValueError`, or
  `TimeoutError` into `<path>: <error>` faults.
  Live index enumeration runs `git ls-files -s -z` through `capped_command_output`,
  which sends the output to an anonymous temporary file with an explicit timeout and
  checks its size against the `MAX_LS_FILES_BYTES` byte cap before reading it, so memory
  never holds more than the cap plus one byte; a `MAX_TRACKED_FILES` entry cap then maps
  stage-0 paths to index modes without filesystem stat calls. Synthetic test fixtures
  hold file text and index modes in memory; only the symlink tests write files, into a
  temporary directory.
"""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from collections.abc import Callable, Mapping, Sequence
from unittest import mock

try:
    from test_renovate_preset import MAX_CONFIG_BYTES, READ_DEADLINE_S, _read_bounded_bytes, call_within
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_renovate_preset import (  # type: ignore[no-redef]
        MAX_CONFIG_BYTES,
        READ_DEADLINE_S,
        _read_bounded_bytes,
        call_within,
    )

# Path.absolute avoids the unbounded filesystem symlink walk of resolve (HISS-02);
# for an already-absolute __file__ it returns self without touching the filesystem.
ROOT = pathlib.Path(__file__).absolute().parent.parent
EXPECTED_LOCKS: tuple[str, str, str] = (
    ".config/docs/requirements.txt",
    ".config/semgrep/requirements.txt",
    "requirements-test.txt",
)
REGULAR_FILE_MODES: frozenset[str] = frozenset({"100644", "100755"})
READ_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    UnicodeDecodeError,
    ValueError,
    TimeoutError,
)
PIP_REQUIREMENTS_RULE_KEYS: frozenset[str] = frozenset(
    {"description", "matchManagers", "matchFileNames", "enabled"}
)
UV_FLAGS: frozenset[str] = frozenset({"--generate-hashes", "--universal"})
UV_VALUE_OPTIONS: frozenset[str] = frozenset(
    {"--python-version", "--exclude-newer", "--override", "--output-file"}
)
RENOVATE_REGEX_RE = re.compile(r"/(?P<body>.+)/")
HEADER_RE = re.compile(r"\A(?:#.*?\r?\n)+# {4}(?P<command>\S*)(?P<arguments> .*?)?\r?\n")
PKG_SPEC = (
    r"(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?:\[[A-Za-z0-9._,-]+\])?==(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*)"
)
PIN_RE = re.compile(PKG_SPEC)
LOCK_PIN_RE = re.compile(rf"{PKG_SPEC}(?:\s*;[^\\#]*)?(?:\s*\\)?")
INDENTED_LOCK_RE = re.compile(r" {4}(?:#.*|--hash=sha256:[0-9a-f]{64}(?: \\)?)")
NORM_SEP_RE = re.compile(r"[-_.]+")
STAGE_PREFIX_RE = re.compile(r"(?P<mode>[0-7]{6}) [0-9a-f]{40}(?:[0-9a-f]{24})? (?P<stage>[0-3])")

GIT_TIMEOUT_S = 10.0
MAX_LS_FILES_BYTES = 4 * 1024 * 1024
MAX_TRACKED_FILES = 10_000
MAX_PATTERNS = 32
MAX_PACKAGE_RULES = 256
MAX_HEADER_ARGS = 64
MAX_LOCK_LINES = 5_000
MAX_PATH_PARTS = 32

DOCS_LOCK = ".config/docs/requirements.txt"
SEMGREP_LOCK = ".config/semgrep/requirements.txt"
TEST_LOCK = "requirements-test.txt"
FIXTURE_TRACKED: tuple[str, ...] = (
    ".config/docs/requirements.in",
    DOCS_LOCK,
    ".config/reuse/requirements.txt",
    ".config/semgrep/overrides.txt",
    ".config/semgrep/requirements.in",
    SEMGREP_LOCK,
    "CONTRIBUTING.md",
    "README.md",
    "renovate.json",
    "requirements-test.in",
    TEST_LOCK,
)
SAMPLE_HASH = "0" * 64
DOCS_HEADER = (
    "# This file was autogenerated by uv via the following command:\n"
    "#    uv pip compile --generate-hashes --universal --python-version=3.14 "
    "--exclude-newer=P3D --output-file=.config/docs/requirements.txt .config/docs/requirements.in\n"
)
SEMGREP_HEADER = (
    "# This file was autogenerated by uv via the following command:\n"
    "#    uv pip compile --generate-hashes --universal --python-version=3.11 "
    "--exclude-newer=P3D --override=.config/semgrep/overrides.txt "
    "--output-file=.config/semgrep/requirements.txt .config/semgrep/requirements.in\n"
)
TEST_HEADER = (
    "# Test-only dependency: PyYAML for the YAML oracle tests under tests/.\n"
    "# This file was autogenerated by uv via the following command:\n"
    "#    uv pip compile --generate-hashes --universal --python-version=3.10 "
    "--exclude-newer=P3D --output-file=requirements-test.txt requirements-test.in\n"
)


@dataclasses.dataclass
class HeaderParse:
    """Parsed flags, option=value pairs, positional sources and faults from one lock header."""

    flags: set[str] = dataclasses.field(default_factory=set)
    options: dict[str, str] = dataclasses.field(default_factory=dict)
    sources: list[str] = dataclasses.field(default_factory=list)
    saw_stdin: bool = False
    faults: list[str] = dataclasses.field(default_factory=list)


def normalize_name(name: str) -> str:
    """Return the PEP 503 normalized package name."""
    return NORM_SEP_RE.sub("-", name).lower()


def is_repo_rel_path(path: str) -> bool:
    """Return True when path is a normalized repository-relative POSIX path without '..'."""
    if not path or path.startswith("/") or "\\" in path or "\n" in path or "\r" in path:
        return False
    pure = pathlib.PurePosixPath(path)
    return pure.as_posix() == path and ".." not in pure.parts


def is_tracked_regular_file(rel_path: str, tracked: Mapping[str, str]) -> bool:
    """Return True when rel_path is normalized and has mode 100644 or 100755 in tracked."""
    return is_repo_rel_path(rel_path) and tracked.get(rel_path) in REGULAR_FILE_MODES


def parse_ls_files_stage(raw: bytes) -> dict[str, str]:
    """Parse NUL-terminated `git ls-files -s -z` output bytes into a {path: mode} map.

    Raises ValueError when raw exceeds MAX_LS_FILES_BYTES, lacks a trailing NUL when
    non-empty, exceeds MAX_TRACKED_FILES entries, fails UTF-8 decoding, misses the TAB
    separator or `<mode> <oid> <stage>` header fields, uses a non-zero index stage, or
    repeats a path.
    """
    if len(raw) > MAX_LS_FILES_BYTES:
        raise ValueError(f"git ls-files output exceeds {MAX_LS_FILES_BYTES} bytes")
    if not raw:
        return {}
    if not raw.endswith(b"\0"):
        raise ValueError("git ls-files output missing terminating NUL")
    entries = raw[:-1].split(b"\0", MAX_TRACKED_FILES)
    if len(entries) > MAX_TRACKED_FILES:
        raise ValueError(f"tracked file count exceeds {MAX_TRACKED_FILES}")
    modes: dict[str, str] = {}
    for raw_entry in entries[:MAX_TRACKED_FILES]:  # bound: MAX_TRACKED_FILES NUL-terminated entries
        entry = raw_entry.decode("utf-8")
        prefix, sep, path = entry.partition("\t")
        header = STAGE_PREFIX_RE.fullmatch(prefix) if sep and path else None
        if header is None:
            raise ValueError(f"malformed git ls-files stage record: {raw_entry!r}")
        if header.group("stage") != "0":
            raise ValueError(f"unmerged git index entry for {path!r}")
        if path in modes:
            raise ValueError(f"duplicate git index path {path!r}")
        modes[path] = header.group("mode")
    return modes


def capped_command_output(
    args: Sequence[str], cwd: pathlib.Path, timeout_s: float, max_bytes: int
) -> bytes:
    """Return the stdout bytes of args run in cwd, holding at most max_bytes + 1 of them in memory.

    The command writes into an anonymous temporary file instead of a pipe, under an explicit
    timeout_s deadline, with stderr discarded. The file size is checked before anything is
    read: ValueError when it exceeds max_bytes. Raises subprocess.TimeoutExpired past
    timeout_s, subprocess.CalledProcessError on a non-zero exit, and OSError when the
    command cannot start.
    """
    with tempfile.TemporaryFile() as sink:
        subprocess.run(list(args), cwd=cwd, stdout=sink, stderr=subprocess.DEVNULL, timeout=timeout_s, check=True)
        size = os.fstat(sink.fileno()).st_size
        if size > max_bytes:
            raise ValueError(f"{args[0]} output of {size} bytes exceeds {max_bytes} bytes")
        sink.seek(0)
        return sink.read(max_bytes + 1)


def tracked_files(
    root: pathlib.Path = ROOT, timeout_s: float = GIT_TIMEOUT_S, max_bytes: int = MAX_LS_FILES_BYTES
) -> dict[str, str]:
    """Return {path: mode} from `git ls-files -s -z` in root within timeout_s.

    Reads the listing through capped_command_output, so memory holds at most max_bytes + 1
    bytes of it. Raises subprocess.SubprocessError or OSError when git fails or times out,
    and ValueError when the listing exceeds max_bytes or parse_ls_files_stage rejects it.
    """
    raw = capped_command_output(["git", "ls-files", "-s", "-z"], root, timeout_s, max_bytes)
    return parse_ls_files_stage(raw)


def compile_manager_patterns(raw_patterns: object) -> tuple[list[re.Pattern[str]], list[str]]:
    """Compile Renovate /<regex>/ strings from managerFilePatterns; return (compiled, faults)."""
    if not isinstance(raw_patterns, list) or not raw_patterns:
        return [], ["renovate.json: missing pip-compile.managerFilePatterns"]
    if len(raw_patterns) > MAX_PATTERNS:
        return [], [f"renovate.json: more than {MAX_PATTERNS} pip-compile.managerFilePatterns entries"]
    compiled: list[re.Pattern[str]] = []
    faults: list[str] = []
    for entry in raw_patterns[:MAX_PATTERNS]:  # bound: MAX_PATTERNS pattern entries
        wrapped = RENOVATE_REGEX_RE.fullmatch(entry) if isinstance(entry, str) else None
        if wrapped is None:
            faults.append(f"renovate.json: invalid pip-compile pattern {entry!r}")
            continue
        try:
            compiled.append(re.compile(wrapped.group("body")))
        except re.error as error:
            faults.append(f"renovate.json: invalid pip-compile regex {entry!r}: {error}")
    return compiled, faults


def match_manager_locks(compiled: list[re.Pattern[str]], tracked: Sequence[str]) -> set[str]:
    """Return the single-line tracked paths matched by at least one compiled Renovate pattern.

    Paths holding CR or LF are left out here; check_renovate_config reports each as a fault.
    """
    if len(tracked) > MAX_TRACKED_FILES:
        raise ValueError(f"tracked file count exceeds {MAX_TRACKED_FILES}")
    matched: set[str] = set()
    for path in tracked[:MAX_TRACKED_FILES]:  # bound: MAX_TRACKED_FILES tracked paths
        if "\n" in path or "\r" in path:
            continue
        if any(
            pattern.search(path) is not None
            for pattern in compiled[:MAX_PATTERNS]  # bound: MAX_PATTERNS compiled regexes
        ):
            matched.add(path)
    return matched


def check_pip_requirements_rule(config: dict[str, object]) -> list[str]:
    """Check that pip_requirements is off for exactly the expected locks and for no other file.

    Only absence of a top-level `pip_requirements` key passes: a global setting there
    would also stop updates for other requirements files. A missing or non-list
    `packageRules` counts as no entries; more than `MAX_PACKAGE_RULES` entries is one fault
    and stops the entry checks. Exactly one dict entry may name `pip_requirements` in a
    list `matchManagers`, and it must hold only `description` (a non-empty string),
    `matchManagers` `["pip_requirements"]`, `enabled` strictly `False` and `matchFileNames`
    listing each EXPECTED_LOCKS path once as a literal string (a glob or `/regex/` string
    is a mismatch). Returns one fault string per broken rule.
    """
    faults: list[str] = []
    if "pip_requirements" in config:
        faults.append("renovate.json: top-level pip_requirements must be absent; disable it per lock in packageRules")
    rules = config.get("packageRules")
    if not isinstance(rules, list):
        rules = []
    if len(rules) > MAX_PACKAGE_RULES:
        return [*faults, f"renovate.json: more than {MAX_PACKAGE_RULES} packageRules entries"]
    candidates = [
        rule
        for rule in rules[:MAX_PACKAGE_RULES]  # bound: MAX_PACKAGE_RULES packageRules entries
        if isinstance(rule, dict)
        and isinstance(rule.get("matchManagers"), list)
        and "pip_requirements" in rule["matchManagers"]
    ]
    if not candidates:
        return [*faults, "renovate.json: no packageRules entry disables pip_requirements for the pip-compile locks"]
    if len(candidates) > 1:
        return [*faults, "renovate.json: more than one packageRules entry names pip_requirements"]
    rule = candidates[0]
    description = rule.get("description")
    if (
        set(rule) != PIP_REQUIREMENTS_RULE_KEYS
        or rule["matchManagers"] != ["pip_requirements"]
        or rule.get("enabled") is not False
        or not isinstance(description, str)
        or not description
    ):
        faults.append(
            "renovate.json: the pip_requirements packageRules entry must hold only description, "
            'matchManagers ["pip_requirements"], matchFileNames and enabled false'
        )
    names = rule.get("matchFileNames")
    if (
        not isinstance(names, list)
        or len(names) != len(EXPECTED_LOCKS)
        or sorted(name for name in names if isinstance(name, str)) != sorted(EXPECTED_LOCKS)
    ):
        faults.append(
            "renovate.json: the pip_requirements packageRules entry must list exactly "
            f"{' and '.join(EXPECTED_LOCKS)}"
        )
    return faults


def check_renovate_config(config: object, tracked: Sequence[str]) -> tuple[set[str], list[str]]:
    """Check the pip_requirements rule, pip-compile.managerFilePatterns and tracked path line terminators.

    A tracked path holding CR or LF is one fault each (fail closed): Python `$` and
    JavaScript `$` without `m` disagree on a final newline, so its match cannot be checked.
    `check_pip_requirements_rule` faults (top-level `pip_requirements` present, or no
    single exact `packageRules` entry turning it off for the expected locks) are added.
    """
    if not isinstance(config, dict):
        return set(), ["renovate.json: top-level JSON value must be an object"]
    faults: list[str] = []
    for path in tracked[:MAX_TRACKED_FILES]:  # bound: MAX_TRACKED_FILES tracked paths
        if "\n" in path or "\r" in path:
            faults.append(f"renovate.json: tracked path {path!r} holds a line terminator")
    faults.extend(check_pip_requirements_rule(config))
    pip_compile = config.get("pip-compile")
    raw_patterns = pip_compile.get("managerFilePatterns") if isinstance(pip_compile, dict) else None
    compiled, pattern_faults = compile_manager_patterns(raw_patterns)
    faults.extend(pattern_faults)
    if not compiled:
        return set(), faults
    matched = match_manager_locks(compiled, tracked)
    expected = set(EXPECTED_LOCKS)
    for lock in EXPECTED_LOCKS:  # bound: three expected lock paths
        if lock not in matched:
            faults.append(f"renovate.json: pip-compile.managerFilePatterns misses {lock}")
    for extra in sorted(matched - expected)[:MAX_TRACKED_FILES]:  # bound: MAX_TRACKED_FILES extra paths
        faults.append(f"renovate.json: pip-compile.managerFilePatterns matches unexpected {extra}")
    return matched & expected, faults


def _consume_eq_option(lock_path: str, opt: str, val: str, parsed: HeaderParse) -> None:
    """Validate one --option=value token against the repository uv allow-list."""
    if opt in UV_FLAGS:
        parsed.faults.append(f"{lock_path}: flag {opt} takes no '=' value")
    elif opt not in UV_VALUE_OPTIONS:
        parsed.faults.append(f"{lock_path}: unsupported option {opt}={val}")
    elif not val:
        parsed.faults.append(f"{lock_path}: option {opt}= requires a non-empty value")
    elif opt in parsed.options:
        parsed.faults.append(f"{lock_path}: duplicate option {opt}")
    else:
        parsed.options[opt] = val


def _consume_bare_option(lock_path: str, tokens: list[str], index: int, parsed: HeaderParse) -> int:
    """Validate one option token written without '=' and return the next token index."""
    token = tokens[index]
    if token in UV_FLAGS:
        if token in parsed.flags:
            parsed.faults.append(f"{lock_path}: duplicate flag {token}")
        else:
            parsed.flags.add(token)
        return index + 1
    if token in UV_VALUE_OPTIONS:
        parsed.faults.append(f"{lock_path}: option {token} must use '='")
        if index + 1 < len(tokens) and not tokens[index + 1].startswith("-"):
            parsed.options.setdefault(token, tokens[index + 1])
            return index + 2
        return index + 1
    parsed.faults.append(f"{lock_path}: unsupported option {token}")
    return index + 1


def parse_lock_header(lock_path: str, text: str) -> HeaderParse | str:
    """Extract and tokenize the Renovate pip-compile header of text, or return one header fault."""
    match = HEADER_RE.match(text)
    if match is None:
        return f"{lock_path}: missing valid pip-compile header"
    command = match.group("command")
    if command != "uv":
        return f"{lock_path}: expected header command 'uv', got {command!r}"
    words = (match.group("arguments") or "").split()
    if len(words) > MAX_HEADER_ARGS:
        return f"{lock_path}: header exceeds {MAX_HEADER_ARGS} arguments"
    if words[:2] != ["pip", "compile"]:
        return f"{lock_path}: expected 'uv pip compile' in header"
    tokens = words[2:]
    parsed = HeaderParse()
    index = 0
    for _ in range(MAX_HEADER_ARGS):  # bound: MAX_HEADER_ARGS header tokens
        if index >= len(tokens):
            break
        token = tokens[index]
        if token == "-":
            parsed.saw_stdin = True
            parsed.faults.append(f"{lock_path}: stdin '-' source is not supported")
            index += 1
        elif "=" in token and token.startswith("-"):
            opt, _, val = token.partition("=")
            _consume_eq_option(lock_path, opt, val, parsed)
            index += 1
        elif token.startswith("-"):
            index = _consume_bare_option(lock_path, tokens, index, parsed)
        else:
            parsed.sources.append(token)
            index += 1
    return parsed


def parse_in_pins(source_path: str, text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ((raw_name, version) pins, faults) from an .in source file."""
    lines = text.splitlines()
    if len(lines) > MAX_LOCK_LINES:
        return [], [f"{source_path}: exceeds {MAX_LOCK_LINES} lines"]
    pins: list[tuple[str, str]] = []
    faults: list[str] = []
    for number, raw in enumerate(lines[:MAX_LOCK_LINES], start=1):  # bound: MAX_LOCK_LINES source lines
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = PIN_RE.fullmatch(stripped)
        if match is None:
            faults.append(f"{source_path}:{number}: expected exact name==version pin, got {stripped!r}")
        else:
            pins.append((match.group("name"), match.group("version")))
    if not pins and not faults:
        faults.append(f"{source_path}: contains no top-level pins")
    return pins, faults


def parse_lock_pins(lock_path: str, text: str) -> tuple[dict[str, set[str]], list[str]]:
    """Return (normalized_name -> versions, faults) from entries of a compiled lock.

    pip joins a line to the next only when it ends in a backslash, so a four-space
    `--hash=sha256:` line belongs to a pin only when the pin line and every hash line
    between them end in a space and a backslash. Each unindented pin needs at least one such
    hash line; a pin without one is a fault, because `pip install --require-hashes` rejects
    it, and a hash line that continues no line is a fault of its own. An unindented line
    other than a blank or `#` line, right after a line ending in a space and a backslash,
    is a fault too: pip joins it to the previous requirement, so a pin there is never
    installed; a blank or `#` line ends the join and stays valid.
    """
    lines = text.splitlines()
    if len(lines) > MAX_LOCK_LINES:
        return {}, [f"{lock_path}: exceeds {MAX_LOCK_LINES} lines"]
    versions: dict[str, set[str]] = {}
    faults: list[str] = []
    unhashed: tuple[int, str] | None = None
    continued = False
    for number, raw in enumerate(lines[:MAX_LOCK_LINES], start=1):  # bound: MAX_LOCK_LINES lock lines
        if raw.startswith(" "):
            is_hash = INDENTED_LOCK_RE.fullmatch(raw) is not None and raw.startswith("    --hash=")
            if INDENTED_LOCK_RE.fullmatch(raw) is None:
                faults.append(f"{lock_path}:{number}: unsupported indented lock line")
            elif is_hash and not continued:
                faults.append(f"{lock_path}:{number}: --hash line continues no pin")
            elif is_hash:
                unhashed = None
            continued = is_hash and continued and raw.endswith(" \\")
            continue
        if unhashed is not None:
            faults.append(f"{lock_path}:{unhashed[0]}: pin {unhashed[1]} has no --hash line")
            unhashed = None
        if continued and raw and not raw.startswith("#"):
            faults.append(f"{lock_path}:{number}: line continues the previous requirement")
        continued = False
        if not raw or raw.startswith("#"):
            continue
        match = LOCK_PIN_RE.fullmatch(raw)
        if match is None:
            faults.append(f"{lock_path}:{number}: unsupported top-level lock line {raw!r}")
            continue
        versions.setdefault(normalize_name(match.group("name")), set()).add(match.group("version"))
        unhashed = (number, match.group("name"))
        continued = raw.endswith(" \\")
    if unhashed is not None:
        faults.append(f"{lock_path}:{unhashed[0]}: pin {unhashed[1]} has no --hash line")
    return versions, faults


def _check_header_values(
    lock_path: str,
    parsed: HeaderParse,
    tracked: Mapping[str, str],
    read_text: Callable[[str], str],
) -> tuple[list[str], list[str]]:
    """Validate header options (--generate-hashes required), --override= path, and .in sources.

    Returns (valid_sources, faults), turning read_text READ_ERRORS on --override= into a
    `<path>: <error>` fault.
    """
    faults = list(parsed.faults)
    if "--generate-hashes" not in parsed.flags:
        faults.append(f"{lock_path}: header lacks --generate-hashes")
    output_file = parsed.options.get("--output-file")
    if output_file != lock_path:
        faults.append(f"{lock_path}: --output-file={output_file!r} does not match {lock_path!r}")
    exclude_newer = parsed.options.get("--exclude-newer")
    if exclude_newer != "P3D":
        faults.append(f"{lock_path}: expected --exclude-newer=P3D, got {exclude_newer!r}")
    override = parsed.options.get("--override")
    if override is not None:
        if not is_tracked_regular_file(override, tracked):
            faults.append(f"{lock_path}: --override={override!r} is not an existing tracked file")
        else:
            try:
                read_text(override)
            except READ_ERRORS as error:
                faults.append(f"{override}: {error}")
    if not parsed.sources and not parsed.saw_stdin:
        faults.append(f"{lock_path}: header names no .in source file")
    valid_sources: list[str] = []
    for source in parsed.sources[:MAX_HEADER_ARGS]:  # bound: MAX_HEADER_ARGS positional sources
        if not source.endswith(".in") or not is_tracked_regular_file(source, tracked):
            faults.append(f"{lock_path}: source {source!r} is not an existing tracked .in file")
        else:
            valid_sources.append(source)
    return valid_sources, faults


def _check_source_pins_in_lock(
    lock_path: str,
    sources: list[str],
    lock_versions: dict[str, set[str]],
    read_text: Callable[[str], str],
) -> list[str]:
    """Read up to MAX_HEADER_ARGS .in sources via read_text and match their pins to lock_versions.

    Records `<source>: <error>` on read_text READ_ERRORS, includes parse_in_pins faults, and
    checks up to MAX_LOCK_LINES pins per readable source.
    """
    faults: list[str] = []
    for source in sources[:MAX_HEADER_ARGS]:  # bound: MAX_HEADER_ARGS validated .in sources
        try:
            source_text = read_text(source)
        except READ_ERRORS as error:
            faults.append(f"{source}: {error}")
            continue
        pins, pin_faults = parse_in_pins(source, source_text)
        faults.extend(pin_faults)
        for raw_name, version in pins[:MAX_LOCK_LINES]:  # bound: MAX_LOCK_LINES pins per .in file
            found = lock_versions.get(normalize_name(raw_name))
            if found is None:
                faults.append(f"{lock_path}: pin {raw_name}=={version} from {source} missing from lock")
            elif found != {version}:
                joined = ", ".join(sorted(found)[:MAX_HEADER_ARGS])
                faults.append(
                    f"{lock_path}: pin {raw_name}=={version} from {source} mismatches lock ({joined})"
                )
    return faults


def _read_live_bytes(root: pathlib.Path, parts: tuple[str, ...]) -> bytes:
    """Refuse a symlinked parent directory of parts under root, then read the file bytes.

    Raises ValueError naming the first parent directory that is a working-tree symlink, and
    otherwise returns _read_bounded_bytes(root/parts): at most MAX_CONFIG_BYTES + 1 bytes,
    final component opened without following a symlink (ValueError for one).
    """
    current = root
    for part in parts[:-1][:MAX_PATH_PARTS]:  # bound: MAX_PATH_PARTS parent directories
        current = current / part
        if current.is_symlink():
            raise ValueError(f"parent directory {current.relative_to(root)} is a symlink")
    return _read_bounded_bytes(root.joinpath(*parts))


def read_live(rel_path: str, root: pathlib.Path = ROOT, deadline_s: float = READ_DEADLINE_S) -> str:
    """Return the UTF-8 text of rel_path under root, refusing symlinks, within deadline_s.

    The parent-directory symlink checks and the bounded read run together in one call_within
    worker, so one deadline covers every filesystem call. Raises ValueError when rel_path is
    not a normalized repository-relative path, has more than MAX_PATH_PARTS components, has
    a symlinked parent directory or final component, or exceeds MAX_CONFIG_BYTES bytes;
    TimeoutError past deadline_s; OSError on open or read failure; UnicodeDecodeError on
    invalid UTF-8.
    """
    if not is_repo_rel_path(rel_path):
        raise ValueError(f"{rel_path!r}: not a normalized repository-relative path")
    parts = pathlib.PurePosixPath(rel_path).parts
    if len(parts) > MAX_PATH_PARTS:
        raise ValueError(f"{rel_path}: more than {MAX_PATH_PARTS} path components")
    data = call_within(f"read {rel_path}", _read_live_bytes, root, parts, deadline_s=deadline_s)
    if len(data) > MAX_CONFIG_BYTES:
        raise ValueError(f"{rel_path}: more than {MAX_CONFIG_BYTES} bytes")
    return data.decode("utf-8")


def check_lock(
    lock_path: str,
    tracked: Mapping[str, str],
    read_text: Callable[[str], str] = read_live,
) -> list[str]:
    """Validate one lock's index mode, header, options, lock lines and .in pins via read_text.

    Returns one fault early when lock_path lacks regular-file mode in tracked, when
    read_text raises one of READ_ERRORS for lock_path, or when parse_lock_header fails;
    skips source-pin matching when lock lines fault.
    """
    if not is_tracked_regular_file(lock_path, tracked):
        return [f"{lock_path}: lock is not an existing tracked regular file"]
    try:
        text = read_text(lock_path)
    except READ_ERRORS as error:
        return [f"{lock_path}: {error}"]
    parsed = parse_lock_header(lock_path, text)
    if isinstance(parsed, str):
        return [parsed]
    valid_sources, faults = _check_header_values(lock_path, parsed, tracked, read_text)
    lock_versions, lock_faults = parse_lock_pins(lock_path, text)
    faults.extend(lock_faults)
    if not lock_faults:
        faults.extend(_check_source_pins_in_lock(lock_path, valid_sources, lock_versions, read_text))
    return faults


def validate_repository(
    tracked: Mapping[str, str] | None = None,
    read_text: Callable[[str], str] = read_live,
) -> list[str]:
    """Validate renovate.json and matched expected pip-compile locks using tracked and read_text.

    Calls tracked_files(ROOT) when tracked is None (propagating git or parse errors), faults
    when tracked exceeds MAX_TRACKED_FILES or read_text('renovate.json')/JSON parsing raises
    READ_ERRORS, and checks each matched expected lock.
    """
    modes = tracked_files(ROOT) if tracked is None else tracked
    if len(modes) > MAX_TRACKED_FILES:
        return [f"renovate.json: tracked file count exceeds {MAX_TRACKED_FILES}"]
    try:
        config = json.loads(read_text("renovate.json"))
    except READ_ERRORS as error:
        return [f"renovate.json: {error}"]
    matched_expected, faults = check_renovate_config(config, tuple(modes))
    for lock_path in sorted(matched_expected)[: len(EXPECTED_LOCKS)]:  # bound: three expected locks
        faults.extend(check_lock(lock_path, modes, read_text))
    return faults


def fixture_pip_rule(**changes: object) -> dict[str, object]:
    """Return a fresh valid pip_requirements packageRules entry, with changes applied on top."""
    rule: dict[str, object] = {
        "description": "pip-compile locks: the pip-compile manager updates these files",
        "matchManagers": ["pip_requirements"],
        "matchFileNames": list(EXPECTED_LOCKS),
        "enabled": False,
    }
    rule.update(changes)
    return rule


def fixture_tree() -> tuple[dict[str, str], dict[str, str], dict[str, object]]:
    """Return in-memory (files, tracked_modes, renovate_config) for a valid synthetic repository."""
    config: dict[str, object] = {
        "packageRules": [fixture_pip_rule()],
        "pip-compile": {
            "managerFilePatterns": [
                r"/^\.config/docs/requirements\.txt$/",
                r"/^\.config/semgrep/requirements\.txt$/",
                r"/^requirements-test\.txt$/",
            ]
        },
    }
    files: dict[str, str] = {
        ".config/docs/requirements.in": "mkdocs==1.6.1\n",
        DOCS_LOCK: (
            f"{DOCS_HEADER}mkdocs==1.6.1 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            "    # via -r .config/docs/requirements.in\n"
        ),
        ".config/reuse/requirements.txt": "# praetor-managed\n\nreuse==6.2.0\n",
        ".config/semgrep/overrides.txt": "mcp==1.30.0\n",
        ".config/semgrep/requirements.in": "semgrep==1.188.0\n",
        SEMGREP_LOCK: (
            f"{SEMGREP_HEADER}semgrep==1.188.0 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            "    # via -r .config/semgrep/requirements.in\n"
        ),
        "CONTRIBUTING.md": "# Contributing\n",
        "README.md": "# README\n",
        "renovate.json": json.dumps(config, indent=2) + "\n",
        "requirements-test.in": "pyyaml==6.0.4\n",
        TEST_LOCK: (
            f"{TEST_HEADER}pyyaml==6.0.4 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            "    # via -r requirements-test.in\n"
        ),
    }
    tracked = {
        path: "100644"
        for path in FIXTURE_TRACKED[:MAX_TRACKED_FILES]  # bound: eleven fixture tracked paths
    }
    return files, tracked, config


def fixture_reader(files: Mapping[str, str]) -> Callable[[str], str]:
    """Return a read_text callable backed by files that raises FileNotFoundError on absent keys."""

    def _read(rel_path: str) -> str:
        """Return files[rel_path] or raise FileNotFoundError when rel_path is absent."""
        if rel_path not in files:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", rel_path)
        return files[rel_path]

    return _read


def plant_lock_edit(rel_lock: str, old: str, new: str) -> list[str]:
    """Replace old with new once in rel_lock of an in-memory fixture and return its faults.

    Raises KeyError when rel_lock is absent and ValueError when old does not occur in rel_lock.
    """
    files, tracked, _config = fixture_tree()
    original = files[rel_lock]
    if old not in original:
        raise ValueError(f"{old!r} not in {rel_lock}")
    files[rel_lock] = original.replace(old, new, 1)
    return validate_repository(tracked, fixture_reader(files))


def plant_config_edit(mutator: dict[str, object], drop_key: str | None = None) -> list[str]:
    """Apply drop_key and mutator to renovate.json of an in-memory fixture and return its faults."""
    files, tracked, config = fixture_tree()
    if drop_key is not None:
        config.pop(drop_key, None)
    config.update(mutator)
    files["renovate.json"] = json.dumps(config, indent=2) + "\n"
    return validate_repository(tracked, fixture_reader(files))


def assert_single_fault(
    case: unittest.TestCase, faults: list[str], expected_file: str, expected_reason: str
) -> None:
    """Assert faults has length 1 and its sole message names expected_file and expected_reason."""
    case.assertEqual(len(faults), 1, f"expected 1 fault, got {faults!r}")
    case.assertTrue(faults[0].startswith(f"{expected_file}:"), faults[0])
    case.assertIn(expected_reason, faults[0])


class Positive(unittest.TestCase):
    """Live repository and in-memory synthetic fixture pass the allow-list checks."""

    def test_live_repository_passes(self) -> None:
        """renovate.json and all three matched pip locks in the live worktree pass without network."""
        self.assertEqual(validate_repository(), [])

    def test_live_expected_locks_pass_directly(self) -> None:
        """All three expected locks pass index-mode, header, option, .in source and pin checks directly."""
        tracked = tracked_files(ROOT)
        for lock_path in EXPECTED_LOCKS:  # bound: three expected lock paths
            with self.subTest(lock_path=lock_path):
                self.assertEqual(check_lock(lock_path, tracked), [])

    def test_fixture_tree_and_tracked_list_pass(self) -> None:
        """In-memory synthetic fixture passes against its tracked mode map."""
        files, tracked, _config = fixture_tree()
        self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])


class Negative(unittest.TestCase):
    """Each planted defect produces one exact fault naming file and reason, or raises ValueError."""

    def test_stdin_dash_source_faults(self) -> None:
        """A '-' stdin source in a lock header produces one fault naming the lock and stdin."""
        faults = plant_lock_edit(SEMGREP_LOCK, ".config/semgrep/requirements.in\n", "-\n")
        assert_single_fault(self, faults, SEMGREP_LOCK, "stdin '-'")

    def test_option_without_equals_faults(self) -> None:
        """'--python-version 3.11' without '=' produces one fault without cascading into sources."""
        faults = plant_lock_edit(SEMGREP_LOCK, "--python-version=3.11", "--python-version 3.11")
        assert_single_fault(self, faults, SEMGREP_LOCK, "option --python-version must use '='")

    def test_unknown_and_no_header_options_fault(self) -> None:
        """'--no-annotate' and '--no-header' each produce one unsupported-option fault."""
        for bad_opt in ("--no-annotate", "--no-header"):  # bound: two disallowed uv options
            with self.subTest(option=bad_opt):
                faults = plant_lock_edit(TEST_LOCK, "--universal ", f"--universal {bad_opt} ")
                assert_single_fault(self, faults, TEST_LOCK, f"unsupported option {bad_opt}")

    def test_missing_source_file_faults(self) -> None:
        """An untracked .in source or one absent from read_text each produce one fault."""
        files, tracked, _config = fixture_tree()
        tracked.pop("requirements-test.in")
        untracked_faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(
            self,
            untracked_faults,
            TEST_LOCK,
            "source 'requirements-test.in' is not an existing tracked .in file",
        )
        files_missing, tracked_present, _cfg = fixture_tree()
        files_missing.pop("requirements-test.in")
        missing_faults = validate_repository(tracked_present, fixture_reader(files_missing))
        assert_single_fault(self, missing_faults, "requirements-test.in", "No such file or directory")

    def test_symlink_source_mode_faults(self) -> None:
        """A source .in tracked with symlink mode 120000 produces one fault naming lock and source."""
        files, tracked, _config = fixture_tree()
        tracked["requirements-test.in"] = "120000"
        faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(
            self, faults, TEST_LOCK, "source 'requirements-test.in' is not an existing tracked .in file"
        )

    def test_override_missing_from_reader_faults(self) -> None:
        """A tracked --override= file absent from the reader's files produces one fault."""
        files, tracked, _config = fixture_tree()
        del files[".config/semgrep/overrides.txt"]
        faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(self, faults, ".config/semgrep/overrides.txt", "No such file or directory")

    def test_malformed_ls_files_stage_record_raises(self) -> None:
        """parse_ls_files_stage raises ValueError on a stage record missing its TAB separator."""
        no_tab = b"100644 " + b"a" * 40 + b" 0 requirements-test.txt\0"
        with self.assertRaises(ValueError):
            parse_ls_files_stage(no_tab)

    def test_output_file_mismatch_faults(self) -> None:
        """An --output-file= path different from the lock path produces one fault."""
        faults = plant_lock_edit(
            TEST_LOCK, "--output-file=requirements-test.txt", "--output-file=other.txt"
        )
        assert_single_fault(
            self, faults, TEST_LOCK, "--output-file='other.txt' does not match 'requirements-test.txt'"
        )

    def test_fixed_date_exclude_newer_faults(self) -> None:
        """A fixed timestamp in --exclude-newer= instead of P3D produces one fault."""
        faults = plant_lock_edit(
            SEMGREP_LOCK, "--exclude-newer=P3D", "--exclude-newer=2026-12-06T09:00:00Z"
        )
        assert_single_fault(
            self, faults, SEMGREP_LOCK, "expected --exclude-newer=P3D, got '2026-12-06T09:00:00Z'"
        )

    def test_global_pip_requirements_disable_faults(self) -> None:
        """A top-level pip_requirements disable (CodeRabbit 4838384034) produces one fault."""
        for value in ({"enabled": False}, {"enabled": True}, {}):  # bound: three top-level values
            with self.subTest(value=value):
                faults = plant_config_edit({"pip_requirements": value})
                assert_single_fault(self, faults, "renovate.json", "top-level pip_requirements must be absent")

    def test_pip_requirements_rule_missing_faults(self) -> None:
        """No packageRules, or rules without a pip_requirements entry, produce one fault."""
        cases = (
            ("dropped", None),
            ("empty", {"packageRules": []}),
            ("not a list", {"packageRules": {"matchManagers": ["pip_requirements"]}}),
        )
        for label, mutator in cases:  # bound: three missing-rule cases
            with self.subTest(case=label):
                faults = plant_config_edit(mutator or {}, drop_key="packageRules" if mutator is None else None)
                assert_single_fault(
                    self, faults, "renovate.json", "no packageRules entry disables pip_requirements"
                )

    def test_pip_requirements_rule_wrong_files_faults(self) -> None:
        """A rule naming one lock, a third file, a glob or a duplicate produces one fault."""
        cases = (
            ["requirements-test.txt"],
            [*EXPECTED_LOCKS, "tools/ge_mcp/requirements.txt"],
            ["**/requirements*.txt"],
            ["/requirements(-test)?\\.txt$/", SEMGREP_LOCK],
            [TEST_LOCK, TEST_LOCK],
            "requirements-test.txt",
        )
        for names in cases:  # bound: six wrong matchFileNames cases
            with self.subTest(names=names):
                faults = plant_config_edit({"packageRules": [fixture_pip_rule(matchFileNames=names)]})
                assert_single_fault(self, faults, "renovate.json", "must list exactly")


    def test_pattern_missing_one_lock_faults(self) -> None:
        """A managerFilePatterns list missing requirements-test.txt produces one fault."""
        faults = plant_config_edit(
            {
                "pip-compile": {
                    "managerFilePatterns": [
                        r"/^\.config/docs/requirements\.txt$/",
                        r"/^\.config/semgrep/requirements\.txt$/",
                    ]
                }
            }
        )
        assert_single_fault(self, faults, "renovate.json", "misses requirements-test.txt")

    def test_pattern_matching_reuse_lock_faults(self) -> None:
        """A pattern that also matches .config/reuse/requirements.txt produces one fault."""
        faults = plant_config_edit(
            {"pip-compile": {"managerFilePatterns": [r"/requirements\.txt$/", r"/^requirements-test\.txt$/"]}}
        )
        assert_single_fault(
            self, faults, "renovate.json", "matches unexpected .config/reuse/requirements.txt"
        )

    def test_in_pin_missing_or_mismatched_in_lock_faults(self) -> None:
        """An .in pin absent from or version-mismatched against its lock produces one fault."""
        cases = (
            ("pyyaml==6.0.4\npackaging==26.4\n", "pin packaging==26.4 from requirements-test.in missing"),
            ("PyYAML==6.0.5\n", "pin PyYAML==6.0.5 from requirements-test.in mismatches lock (6.0.4)"),
        )
        for in_text, reason in cases:  # bound: two .in-vs-lock mismatch cases
            with self.subTest(reason=reason):
                files, tracked, _config = fixture_tree()
                files["requirements-test.in"] = in_text
                faults = validate_repository(tracked, fixture_reader(files))
                assert_single_fault(self, faults, TEST_LOCK, reason)


    def test_lock_without_hashes_faults(self) -> None:
        """A header without --generate-hashes, or a top-level pin with no --hash line, each produce one fault."""
        header = plant_lock_edit(TEST_LOCK, "--generate-hashes ", "")
        assert_single_fault(self, header, TEST_LOCK, "header lacks --generate-hashes")
        unhashed = plant_lock_edit(TEST_LOCK, f"pyyaml==6.0.4 \\\n    --hash=sha256:{SAMPLE_HASH}\n", "pyyaml==6.0.4\n")
        assert_single_fault(self, unhashed, TEST_LOCK, "pin pyyaml has no --hash line")

    def test_tracked_path_with_line_terminator_faults(self) -> None:
        """A tracked path ending in LF or CR produces one renovate.json fault instead of being skipped."""
        for suffix in ("\n", "\r"):  # bound: two line terminators
            with self.subTest(suffix=repr(suffix)):
                files, tracked, _config = fixture_tree()
                tracked[TEST_LOCK + suffix] = "100644"
                faults = validate_repository(tracked, fixture_reader(files))
                assert_single_fault(self, faults, "renovate.json", "holds a line terminator")

    def test_ls_files_byte_cap_raises(self) -> None:
        """tracked_files raises ValueError when the git listing of this repository exceeds a 16-byte cap."""
        with self.assertRaisesRegex(ValueError, "exceeds 16 bytes"):
            tracked_files(ROOT, max_bytes=16)

    def test_working_tree_symlinks_are_refused(self) -> None:
        """A symlinked file or a symlinked parent directory raises ValueError; a regular file reads."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "real").mkdir()
            (root / "real" / "lock.txt").write_text("pyyaml==6.0.4\n", encoding="utf-8")
            try:
                (root / "link.txt").symlink_to(root / "real" / "lock.txt")
                (root / "linkdir").symlink_to(root / "real", target_is_directory=True)
            except (OSError, NotImplementedError) as error:
                self.skipTest(f"symlink creation is not permitted on this platform: {error}")
            self.assertEqual(read_live("real/lock.txt", root), "pyyaml==6.0.4\n")
            for rel_path in ("link.txt", "linkdir/lock.txt"):  # bound: two symlink shapes
                with self.subTest(rel_path=rel_path), self.assertRaises(ValueError):
                    read_live(rel_path, root)


    def test_pin_without_continuation_faults(self) -> None:
        """A pin that loses only its trailing backslash keeps no hash, and its hash line continues nothing."""
        faults = plant_lock_edit(TEST_LOCK, "pyyaml==6.0.4 \\\n", "pyyaml==6.0.4\n")
        self.assertEqual(len(faults), 2, faults)
        self.assertIn("--hash line continues no pin", faults[0])
        self.assertIn("pin pyyaml has no --hash line", faults[1])
        for fault in faults:  # bound: two faults
            self.assertTrue(fault.startswith(f"{TEST_LOCK}:"), fault)

    def test_pin_after_continued_hash_faults(self) -> None:
        """A pin right after a hash line ending ' \\' (CodeRabbit 4838384055) produces one fault on its line."""
        faults = plant_lock_edit(
            TEST_LOCK,
            f"    --hash=sha256:{SAMPLE_HASH}\n    # via",
            f"    --hash=sha256:{SAMPLE_HASH} \\\npackaging==26.4 \\\n    --hash=sha256:{SAMPLE_HASH}\n    # via",
        )
        assert_single_fault(self, faults, TEST_LOCK, "line continues the previous requirement")
        pin_line = TEST_HEADER.count("\n") + 3
        self.assertTrue(faults[0].startswith(f"{TEST_LOCK}:{pin_line}: "), faults[0])

    def test_parent_check_stall_hits_the_read_deadline(self) -> None:
        """A parent-directory symlink check that stalls past deadline_s makes read_live raise TimeoutError."""
        release = threading.Event()

        def stalled_is_symlink(_path: pathlib.Path) -> bool:
            release.wait(5.0)
            return False

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "a").mkdir()
            (root / "a" / "b.txt").write_text("x\n", encoding="utf-8")
            try:
                with mock.patch.object(pathlib.Path, "is_symlink", stalled_is_symlink):
                    with self.assertRaisesRegex(TimeoutError, "read a/b.txt"):
                        read_live("a/b.txt", root, deadline_s=0.05)
            finally:
                release.set()


class Boundary(unittest.TestCase):
    """Leading comment lines, header indentation, index modes and scalar bounds follow the allow-list."""

    def test_multiple_leading_comment_lines_pass(self) -> None:
        """Multiple '#' comment lines before the four-space command header pass."""
        faults = plant_lock_edit(
            TEST_LOCK,
            "# Test-only dependency:",
            "# First comment\n# Second comment\n# Test-only dependency:",
        )
        self.assertEqual(faults, [])

    def test_three_and_five_space_header_indentation_fault(self) -> None:
        """Three spaces fail the header regex; five spaces fail the 'uv' command check."""
        cases = (
            ("#   uv pip compile", "missing valid pip-compile header"),
            ("#     uv pip compile", "expected header command 'uv', got ''"),
        )
        for prefix, reason in cases:  # bound: two indentation boundary cases
            with self.subTest(prefix=prefix):
                faults = plant_lock_edit(TEST_LOCK, "#    uv pip compile", prefix)
                assert_single_fault(self, faults, TEST_LOCK, reason)

    def test_flag_equals_and_scalar_bounds_fault(self) -> None:
        """Boolean flag with '=', untrackable newline path, and pattern count bound behave as specified."""
        faults = plant_lock_edit(TEST_LOCK, "--universal ", "--universal=true ")
        assert_single_fault(self, faults, TEST_LOCK, "flag --universal takes no '=' value")
        compiled = [re.compile(r"^requirements-test\.txt\Z")]
        self.assertEqual(match_manager_locks(compiled, ["requirements-test.txt\n"]), set())
        too_many = [r"/^a$/"] * (MAX_PATTERNS + 1)
        _, pattern_faults = compile_manager_patterns(too_many)
        assert_single_fault(self, pattern_faults, "renovate.json", f"more than {MAX_PATTERNS}")

    def test_index_modes_and_stage_parser_boundaries(self) -> None:
        """Modes 100644/100755 pass; 120000/160000 and '..' fail; stage parser handles empty and bad bytes."""
        modes = {
            "normal.txt": "100644",
            "exec.py": "100755",
            "link.txt": "120000",
            "submod": "160000",
            "../escape.txt": "100644",
        }
        self.assertTrue(is_tracked_regular_file("normal.txt", modes))
        self.assertTrue(is_tracked_regular_file("exec.py", modes))
        self.assertFalse(is_tracked_regular_file("link.txt", modes))
        self.assertFalse(is_tracked_regular_file("submod", modes))
        self.assertFalse(is_tracked_regular_file("../escape.txt", modes))
        self.assertEqual(parse_ls_files_stage(b""), {})
        oid = b"b" * 40
        valid = b"100644 " + oid + b" 0\ta.txt\0" + b"100755 " + oid + b" 0\tb.sh\0"
        self.assertEqual(parse_ls_files_stage(valid), {"a.txt": "100644", "b.sh": "100755"})
        bad_records = (
            b"100644 " + oid + b" 0\ta.txt",
            b"100644 " + oid + b" 1\ta.txt\0",
            b"100644 " + oid + b" 0\ta.txt\0" + b"100644 " + oid + b" 0\ta.txt\0",
        )
        for bad in bad_records:  # bound: three malformed stage byte streams
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_ls_files_stage(bad)


    def test_hash_line_boundaries(self) -> None:
        """A hashless pin before the next pin, or at the end of the lock, each produce one fault."""
        cases = (
            ("pyyaml==6.0.4 \\", "early==1.0\npyyaml==6.0.4 \\", "pin early has no --hash line"),
            (
                "    # via -r requirements-test.in\n",
                "    # via -r requirements-test.in\nlate==1.0\n",
                "pin late has no --hash line",
            ),
        )
        for old, new, reason in cases:  # bound: two hashless pin positions
            with self.subTest(reason=reason):
                assert_single_fault(self, plant_lock_edit(TEST_LOCK, old, new), TEST_LOCK, reason)

    def test_capped_output_boundary(self) -> None:
        """Output of exactly max_bytes is returned whole; one byte over the cap raises ValueError."""
        args = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x' * 100)"]
        self.assertEqual(capped_command_output(args, ROOT, GIT_TIMEOUT_S, 100), b"x" * 100)
        with self.assertRaisesRegex(ValueError, "exceeds 99 bytes"):
            capped_command_output(args, ROOT, GIT_TIMEOUT_S, 99)


    def test_hash_continuation_boundaries(self) -> None:
        """Two continued hash lines pass; a middle hash line without its backslash leaves the next one orphaned."""
        one = f"    --hash=sha256:{SAMPLE_HASH}\n"
        second = "    --hash=sha256:" + "1" * 64 + "\n"
        continued = plant_lock_edit(TEST_LOCK, one, one.replace("\n", " \\\n") + second)
        self.assertEqual(continued, [])
        broken = plant_lock_edit(TEST_LOCK, one, one + second)
        assert_single_fault(self, broken, TEST_LOCK, "--hash line continues no pin")

    def test_pip_requirements_rule_shape_faults(self) -> None:
        """enabled true, an extra key, an empty description or a second manager produce one fault."""
        cases = (
            fixture_pip_rule(enabled=True),
            fixture_pip_rule(enabled=0),
            fixture_pip_rule(automerge=False),
            fixture_pip_rule(description=""),
            fixture_pip_rule(matchManagers=["pip_requirements", "pip-compile"]),
        )
        for rule in cases:  # bound: five rule-shape cases
            with self.subTest(rule=rule):
                faults = plant_config_edit({"packageRules": [rule]})
                assert_single_fault(self, faults, "renovate.json", "must hold only description")

    def test_two_pip_requirements_rules_fault(self) -> None:
        """Two entries naming pip_requirements produce one fault, even when both are valid."""
        faults = plant_config_edit({"packageRules": [fixture_pip_rule(), fixture_pip_rule()]})
        assert_single_fault(self, faults, "renovate.json", "more than one packageRules entry")

    def test_package_rules_cap_faults(self) -> None:
        """More than MAX_PACKAGE_RULES entries produce one fault; exactly the cap passes."""
        filler = [{"matchPackageNames": ["x"], "enabled": False}] * (MAX_PACKAGE_RULES - 1)
        at_cap = plant_config_edit({"packageRules": [*filler, fixture_pip_rule()]})
        self.assertEqual(at_cap, [])
        over = plant_config_edit({"packageRules": [*filler, fixture_pip_rule(), {"enabled": False}]})
        assert_single_fault(self, over, "renovate.json", f"more than {MAX_PACKAGE_RULES} packageRules entries")

    def test_other_package_rules_pass(self) -> None:
        """Unrelated packageRules entries beside the pip_requirements entry pass."""
        rules = [{"matchManagers": ["github-actions"], "enabled": False}, "not a dict", fixture_pip_rule()]
        self.assertEqual(plant_config_edit({"packageRules": rules}), [])

    def test_continued_hash_before_blank_or_comment_passes(self) -> None:
        """A hash line ending ' \\' followed by a blank or top-level '#' line passes (pip ends the join)."""
        for follower in ("\n", "# trailing comment\n"):  # bound: two join-ending lines
            with self.subTest(follower=follower):
                faults = plant_lock_edit(
                    TEST_LOCK,
                    f"    --hash=sha256:{SAMPLE_HASH}\n    # via",
                    f"    --hash=sha256:{SAMPLE_HASH} \\\n{follower}    # via",
                )
                self.assertEqual(faults, [])


if __name__ == "__main__":
    unittest.main()

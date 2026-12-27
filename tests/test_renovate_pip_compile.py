# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Allow-list checks for Renovate's pip-compile manager configuration and pip locks.

Mirrors the Renovate 45.16.1 pip-compile extractor (`common.ts`, `extract.ts`) and
the repository's lock conventions:
- `renovate.json` has no top-level `pip_requirements` key (only absence passes, so the
  manager stays on for other requirements files such as `.config/reuse/requirements.txt`),
  a missing or non-list `packageRules` counts as empty, and a `packageRules` list has at
  most `MAX_PACKAGE_RULES` entries. Exactly one `packageRules`
  entry names `pip_requirements` in `matchManagers`; that entry holds only `description`
  (a non-empty string), `matchManagers` `["pip_requirements"]`, `enabled` strictly `False`
  and `matchFileNames` listing exactly the four expected lock paths below as literal
  strings without duplicates. For every parsed numeric two-sided range `name>=A,<B` /
  `name<B,>=A` in a readable tracked `.in` source of a matched expected lock without lock
  format faults (each source checked once across matched locks when `packageRules` does
  not exceed `MAX_PACKAGE_RULES`), `renovate.json` also holds exactly one `packageRules`
  entry with strictly the five keys `description` (a non-empty string), `matchManagers`
  `["pip-compile"]`, `matchFileNames` `[<that .in path>]`, `matchPackageNames`
  `[<PEP 503 normalized name>]`, and `allowedVersions` `"<B"` whose numeric dotted bound
  `B` (at most `MAX_VERSION_PARTS` segments) equals the `.in` range's upper bound under
  trailing-zero-padded numeric comparison; entries with `enabled` `false` or any extra or
  missing key do not count as the cap rule, missing/duplicate/empty-description/mismatched
  rules each produce one fault naming `renovate.json`, the `.in` path, and the range line,
  and once that cap rule passes, `check_range_cap_rule` verifies allow-listed keys in
  order across top level (`$schema`, `extends`, `packageRules`, `customManagers`,
  `pip-compile`, `pip_requirements`; `check_pip_requirements_rule` still faults on any
  top-level `pip_requirements`), `customManagers` entries (`CUSTOM_MANAGER_KEYS`, with
  `managerFilePatterns` exactly `CUSTOM_MANAGER_FILE_PATTERNS`, because the cap rule does
  not bind a custom manager), dict `pip-compile` and `pip_requirements` blocks
  (`managerFilePatterns`, `enabled`), and dict `packageRules` entries in front of the cap
  rule (`description`, `enabled`, `allowedVersions`, `automerge`, `matchManagers`,
  `matchFileNames`, `matchPackageNames`, `matchUpdateTypes`, with `enabled` only `false`
  because `true` could turn `pip_requirements` back on; earlier rules may carry any
  `allowedVersions` because a later matching rule wins in Renovate, while non-dict entries
  in front are skipped and a preset named in `extends` is not read by this check, a known
  limit), faulting once on the first sorted unknown key (`renovate.json: <place> key
  '<key>' is not reviewed and could override the pip-compile cap rule for <range line> in
  <.in path>`). Behind the cap rule, only another exact five-key `pip-compile` cap rule may
  stand (`PIP_COMPILE_CAP_RULE_KEYS`, `matchManagers` `["pip-compile"]`, `matchFileNames`
  holding one plain `[A-Za-z0-9._/-]+` literal not starting with `/` and ending in `".in"`,
  and `matchPackageNames` holding one plain literal equal to its own `normalize_name`,
  differing from the cap rule in package name or lower-cased `.in` path); any other entry
  behind the cap rule, non-dict entries included, faults on the first hit naming
  `renovate.json`, its 0-based entry index, the range line, and the `.in` path (exact
  duplicate cap rules still fault first as duplicates). Exact
  `name==version` pins need no cap rule. `renovate.json` also sets
  `pip-compile.managerFilePatterns` (at most `MAX_PATTERNS` entries) to
  `/<regex>/` strings matching `.config/docs/requirements.txt`, `.config/semgrep/requirements.txt`,
  `requirements-test.txt`, and `tools/ge_mcp/requirements.txt` and no other tracked path
  (at most `MAX_TRACKED_FILES` paths). A tracked path containing CR or LF is a fault
  (fail closed) and is left out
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
- Every `.in` file (at most `MAX_LOCK_LINES` lines) contains only blank lines, `#`
  comment lines, exact `name==version` pins (optional `[extras]`), or two-sided numeric
  dotted ranges `name>=A,<B` / `name<B,>=A` (optional `[extras]`, `A` and `B` each at
  most `MAX_VERSION_PARTS` dot-separated ASCII digit segments), with at least one pin or
  range and no other directives. Every lock (at most `MAX_LOCK_LINES` lines) contains
  only comment, blank, four-space comment or `--hash=sha256:...`, and unindented
  `name==version` lines (optional `[extras]` and `; marker`), and every unindented pin
  is followed by at least one `--hash=sha256:` line joined to it by trailing ` \`
  continuations, with no hash line that continues nothing and no unindented line other
  than a blank or `#` line right after a line ending in ` \`, which pip would join to
  the previous requirement (what `pip install --require-hashes` needs). When lock lines
  have no format faults, multiple lock entries of the same PEP 503 normalized package
  and exact version string carry the same set of `--hash=sha256:` digests (else one fault
  naming package and version), every `.in` exact pin (under PEP 503 name normalization)
  is present in the lock and matches every version recorded for that package, and every
  `.in` numeric range is present in the lock with purely numeric dotted lock versions
  (at most `MAX_VERSION_PARTS` segments) satisfying `A <= v < B` when numeric release
  parts are compared padded with trailing zeros.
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
from typing import TypeGuard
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
EXPECTED_LOCKS: tuple[str, ...] = (
    ".config/docs/requirements.txt",
    ".config/semgrep/requirements.txt",
    "requirements-test.txt",
    "tools/ge_mcp/requirements.txt",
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
PIP_COMPILE_CAP_RULE_KEYS: frozenset[str] = frozenset(
    {"description", "matchManagers", "matchFileNames", "matchPackageNames", "allowedVersions"}
)
RENOVATE_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {"$schema", "extends", "packageRules", "customManagers", "pip-compile", "pip_requirements"}
)
CUSTOM_MANAGER_KEYS: frozenset[str] = frozenset(
    {
        "currentValueTemplate",
        "customType",
        "datasourceTemplate",
        "depNameTemplate",
        "description",
        "managerFilePatterns",
        "matchStrings",
        "packageNameTemplate",
    }
)
CUSTOM_MANAGER_FILE_PATTERNS: tuple[str, ...] = (r"/^\.github/workflows/[^/]+\.ya?ml$/",)
KEY_HINT = "; the reviewed keys and values stand in tests/test_renovate_pip_compile.py"
ORDER_HINT = "; move it in front of the cap rule"
PIP_MANAGER_BLOCK_KEYS: frozenset[str] = frozenset({"managerFilePatterns", "enabled"})
PRIOR_PACKAGE_RULE_KEYS: frozenset[str] = frozenset(
    {
        "description",
        "enabled",
        "allowedVersions",
        "automerge",
        "matchManagers",
        "matchFileNames",
        "matchPackageNames",
        "matchUpdateTypes",
    }
)
UV_FLAGS: frozenset[str] = frozenset({"--generate-hashes", "--universal"})
UV_VALUE_OPTIONS: frozenset[str] = frozenset(
    {"--python-version", "--exclude-newer", "--override", "--output-file"}
)
RENOVATE_REGEX_RE = re.compile(r"/(?P<body>.+)/")
PLAIN_LITERAL_RE = re.compile(r"[A-Za-z0-9._/-]+")
HEADER_RE = re.compile(r"\A(?:#.*?\r?\n)+# {4}(?P<command>\S*)(?P<arguments> .*?)?\r?\n")
NAME_SPEC = (
    r"(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?:\[[A-Za-z0-9._,-]+\])?"
)
PKG_SPEC = rf"{NAME_SPEC}==(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*)"
NUMERIC_VERSION_SPEC = r"[0-9]+(?:\.[0-9]+)*"
PIN_RE = re.compile(PKG_SPEC)
RANGE_RE = re.compile(
    rf"{NAME_SPEC}(?:"
    rf">=(?P<lower_first>{NUMERIC_VERSION_SPEC}),<(?P<upper_second>{NUMERIC_VERSION_SPEC})"
    rf"|<(?P<upper_first>{NUMERIC_VERSION_SPEC}),>=(?P<lower_second>{NUMERIC_VERSION_SPEC})"
    r")"
)
NUMERIC_VERSION_RE = re.compile(NUMERIC_VERSION_SPEC)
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
MAX_VERSION_PARTS = 32

DOCS_LOCK = ".config/docs/requirements.txt"
SEMGREP_LOCK = ".config/semgrep/requirements.txt"
TEST_LOCK = "requirements-test.txt"
GE_MCP_LOCK = "tools/ge_mcp/requirements.txt"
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
    "tools/ge_mcp/requirements.in",
    GE_MCP_LOCK,
)
SAMPLE_HASH = "0" * 64
DOCS_HEADER = (
    "# This file was autogenerated by uv via the following command:\n"
    "#    uv pip compile --generate-hashes --universal --python-version=3.14 "
    "--exclude-newer=P3D --output-file=.config/docs/requirements.txt .config/docs/requirements.in\n"
)
ALT_HASH = "1" * 64
THIRD_HASH = "2" * 64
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
GE_MCP_HEADER = (
    "# This file was autogenerated by uv via the following command:\n"
    "#    uv pip compile --generate-hashes --universal --python-version=3.10 "
    "--exclude-newer=P3D --output-file=tools/ge_mcp/requirements.txt tools/ge_mcp/requirements.in\n"
)


@dataclasses.dataclass(frozen=True)
class ExactPin:
    """One exact name==version requirement parsed from an .in source line."""

    raw_name: str
    version: str


@dataclasses.dataclass(frozen=True)
class VersionRange:
    """One numeric two-sided range requirement (lower <= v < upper) parsed from an .in line."""

    raw_line: str
    raw_name: str
    lower: tuple[int, ...]
    upper: tuple[int, ...]


SourceRequirement = ExactPin | VersionRange


@dataclasses.dataclass
class _LockScan:
    """Running parser state across lines of one compiled pip lock."""

    versions: dict[str, set[str]] = dataclasses.field(default_factory=dict)
    seen_hashes: dict[tuple[str, str], frozenset[str]] = dataclasses.field(default_factory=dict)
    mismatched: set[tuple[str, str]] = dataclasses.field(default_factory=set)
    format_faults: list[str] = dataclasses.field(default_factory=list)
    hash_faults: list[str] = dataclasses.field(default_factory=list)
    current_entry: tuple[int, str, str] | None = None
    current_hashes: set[str] = dataclasses.field(default_factory=set)
    continued: bool = False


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
            f"{', '.join(EXPECTED_LOCKS[:-1])} and {EXPECTED_LOCKS[-1]}"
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
    for lock in EXPECTED_LOCKS:  # bound: len(EXPECTED_LOCKS) paths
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


def parse_numeric_version(version: str) -> tuple[int, ...] | None:
    """Parse a purely numeric dotted version padded with trailing zeros to MAX_VERSION_PARTS.

    Accepts 1 to MAX_VERSION_PARTS dot-separated non-empty ASCII digit segments and returns
    their integer values padded with trailing zeros to length MAX_VERSION_PARTS so tuple
    order compares numeric release parts (for example, '2' == '2.0' and '1.30' == '1.30.0').
    Returns None when version contains any other character, an empty segment, or more than
    MAX_VERSION_PARTS segments.
    """
    if NUMERIC_VERSION_RE.fullmatch(version) is None:
        return None
    raw_parts = version.split(".", MAX_VERSION_PARTS)
    if len(raw_parts) > MAX_VERSION_PARTS:
        return None
    parts = tuple(
        int(part)
        for part in raw_parts[:MAX_VERSION_PARTS]  # bound: MAX_VERSION_PARTS numeric release parts
    )
    return parts + (0,) * (MAX_VERSION_PARTS - len(parts))


def _parse_in_line(stripped: str) -> SourceRequirement | None:
    """Parse one stripped non-comment .in line as an ExactPin or VersionRange, or None.

    Accepts `name==version` (with optional `[extras]`) as ExactPin, or `name>=A,<B` /
    `name<B,>=A` (with optional `[extras]` and purely numeric dotted A and B of at most
    MAX_VERSION_PARTS segments each) as VersionRange. Returns None for every other form.
    """
    pin = PIN_RE.fullmatch(stripped)
    if pin is not None:
        return ExactPin(raw_name=pin.group("name"), version=pin.group("version"))
    bounded = RANGE_RE.fullmatch(stripped)
    if bounded is None:
        return None
    lower_raw = bounded.group("lower_first") or bounded.group("lower_second") or ""
    upper_raw = bounded.group("upper_second") or bounded.group("upper_first") or ""
    lower = parse_numeric_version(lower_raw)
    upper = parse_numeric_version(upper_raw)
    if lower is None or upper is None:
        return None
    return VersionRange(
        raw_line=stripped,
        raw_name=bounded.group("name"),
        lower=lower,
        upper=upper,
    )


def parse_in_requirements(
    source_path: str, text: str
) -> tuple[list[SourceRequirement], list[str]]:
    """Return (validated SourceRequirement entries, faults) from an .in source file.

    Ignores blank lines and lines whose stripped text starts with `#`. Faults when text
    exceeds MAX_LOCK_LINES lines, when any non-comment line is neither an exact
    `name==version` pin nor a numeric `name>=A,<B` / `name<B,>=A` range, or when no valid
    requirement and no line fault were found.
    """
    lines = text.splitlines()
    if len(lines) > MAX_LOCK_LINES:
        return [], [f"{source_path}: exceeds {MAX_LOCK_LINES} lines"]
    requirements: list[SourceRequirement] = []
    faults: list[str] = []
    for number, raw in enumerate(lines[:MAX_LOCK_LINES], start=1):  # bound: MAX_LOCK_LINES source lines
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parsed = _parse_in_line(stripped)
        if parsed is None:
            faults.append(
                f"{source_path}:{number}: expected exact name==version pin or numeric "
                f"name>=A,<B range, got {stripped!r}"
            )
        else:
            requirements.append(parsed)
    if not requirements and not faults:
        faults.append(f"{source_path}: contains no top-level requirements")
    return requirements, faults


def _finish_lock_entry(lock_path: str, scan: _LockScan) -> None:
    """Validate a completed lock pin's hashes and check duplicate-version hash-set equality.

    Does nothing when no pin is open. Appends a format fault naming the pin's line and raw
    package name when the pin accumulated no `--hash` lines; otherwise compares its hash set
    against the first hashed entry seen for `(normalize_name(raw_name), version)` and appends
    at most one hash fault per `(normalized_name, version)` pair when a later entry's hash
    set differs.
    """
    if scan.current_entry is None:
        return
    line_no, raw_name, version = scan.current_entry
    scan.current_entry = None
    hashes = frozenset(scan.current_hashes)
    scan.current_hashes.clear()
    if not hashes:
        scan.format_faults.append(f"{lock_path}:{line_no}: pin {raw_name} has no --hash line")
        return
    key = (normalize_name(raw_name), version)
    previous = scan.seen_hashes.get(key)
    if previous is None:
        scan.seen_hashes[key] = hashes
    elif previous != hashes and key not in scan.mismatched:
        scan.mismatched.add(key)
        scan.hash_faults.append(
            f"{lock_path}:{line_no}: {key[0]}=={version} entries have different --hash sets"
        )


def _consume_indented_lock_line(lock_path: str, number: int, raw: str, scan: _LockScan) -> None:
    """Validate one space-indented lock comment or `--hash=sha256:` continuation line.

    Appends a format fault when raw is not a four-space `#` comment or valid
    `--hash=sha256:<64 hex>` line, or when a hash line does not continue an open ` \\`-ended
    pin or hash line. Records normalized `--hash=sha256:<64 hex>` tokens on `scan` for
    connected hash lines and keeps `scan.continued` True only when a connected hash line
    itself ends with ` \\`.
    """
    matched = INDENTED_LOCK_RE.fullmatch(raw) is not None
    is_hash = matched and raw.startswith("    --hash=")
    if not matched:
        scan.format_faults.append(f"{lock_path}:{number}: unsupported indented lock line")
    elif is_hash and not scan.continued:
        scan.format_faults.append(f"{lock_path}:{number}: --hash line continues no pin")
    elif is_hash:
        scan.current_hashes.add(raw.strip().removesuffix(" \\"))
    scan.continued = is_hash and scan.continued and raw.endswith(" \\")


def parse_lock_pins(lock_path: str, text: str) -> tuple[dict[str, set[str]], list[str], list[str]]:
    """Return (normalized_name -> versions, format_faults, hash_faults) from a compiled lock.

    pip joins a line to the next only when it ends in a backslash, so a four-space
    `--hash=sha256:` line belongs to a pin only when the pin line and every hash line
    between them end in a space and a backslash. Each unindented pin needs at least one such
    hash line; a pin without one is a format fault, because `pip install --require-hashes`
    rejects it, and a hash line that continues no line is a format fault of its own. An
    unindented line other than a blank or `#` line, right after a line ending in a space and
    a backslash, is a format fault too: pip joins it to the previous requirement, so a pin
    there is never installed; a blank or `#` line ends the join and stays valid. Multiple
    hashed entries of the same normalized package and version with different `--hash` sets
    produce one hash fault naming that package and version.
    """
    lines = text.splitlines()
    if len(lines) > MAX_LOCK_LINES:
        return {}, [f"{lock_path}: exceeds {MAX_LOCK_LINES} lines"], []
    scan = _LockScan()
    for number, raw in enumerate(lines[:MAX_LOCK_LINES], start=1):  # bound: MAX_LOCK_LINES lock lines
        if raw.startswith(" "):
            _consume_indented_lock_line(lock_path, number, raw, scan)
            continue
        _finish_lock_entry(lock_path, scan)
        if scan.continued and raw and not raw.startswith("#"):
            scan.format_faults.append(f"{lock_path}:{number}: line continues the previous requirement")
        scan.continued = False
        if not raw or raw.startswith("#"):
            continue
        match = LOCK_PIN_RE.fullmatch(raw)
        if match is None:
            scan.format_faults.append(f"{lock_path}:{number}: unsupported top-level lock line {raw!r}")
            continue
        scan.versions.setdefault(normalize_name(match.group("name")), set()).add(match.group("version"))
        scan.current_entry = (number, match.group("name"), match.group("version"))
        scan.continued = raw.endswith(" \\")
    _finish_lock_entry(lock_path, scan)
    return scan.versions, scan.format_faults, scan.hash_faults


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


def _check_one_requirement(
    lock_path: str,
    source: str,
    req: SourceRequirement,
    lock_versions: Mapping[str, set[str]],
) -> list[str]:
    """Check one .in ExactPin or VersionRange against lock_versions for its normalized name.

    Faults when the package is absent from lock_versions. For ExactPin, faults when the set
    of recorded lock versions differs from `{req.version}` (listing up to MAX_HEADER_ARGS
    sorted lock versions). For VersionRange, checks up to MAX_LOCK_LINES sorted lock
    versions and faults naming lock_path, req.raw_line, source, and the lock version
    whenever a lock version is not purely numeric dotted (up to MAX_VERSION_PARTS segments)
    or falls outside `req.lower <= v < req.upper`.
    """
    found = lock_versions.get(normalize_name(req.raw_name))
    if isinstance(req, ExactPin):
        if found is None:
            return [f"{lock_path}: pin {req.raw_name}=={req.version} from {source} missing from lock"]
        if found != {req.version}:
            joined = ", ".join(sorted(found)[:MAX_HEADER_ARGS])
            return [
                f"{lock_path}: pin {req.raw_name}=={req.version} from {source} mismatches lock ({joined})"
            ]
        return []
    if found is None:
        return [f"{lock_path}: range {req.raw_line} from {source} missing from lock"]
    faults: list[str] = []
    for lock_version in sorted(found)[:MAX_LOCK_LINES]:  # bound: MAX_LOCK_LINES versions per package
        parsed = parse_numeric_version(lock_version)
        if parsed is None:
            faults.append(
                f"{lock_path}: range {req.raw_line} from {source} requires numeric lock version, "
                f"got {lock_version}"
            )
        elif not (req.lower <= parsed < req.upper):
            faults.append(
                f"{lock_path}: range {req.raw_line} from {source} unsatisfied by lock version "
                f"{lock_version}"
            )
    return faults


def _is_cap_rule_candidate(
    rule: object, source: str, normalized_name: str
) -> TypeGuard[dict[str, object]]:
    """Return True when rule is a five-key pip-compile cap selector for source and package.

    Requires a dict with keys strictly equal to PIP_COMPILE_CAP_RULE_KEYS, matchManagers
    ["pip-compile"], matchFileNames [source], and matchPackageNames [normalized_name].
    Entries with enabled false or any extra or missing key return False; description and
    allowedVersions values are validated by check_range_cap_rule after uniqueness.
    """
    return (
        isinstance(rule, dict)
        and set(rule) == PIP_COMPILE_CAP_RULE_KEYS
        and rule["matchManagers"] == ["pip-compile"]
        and rule["matchFileNames"] == [source]
        and rule["matchPackageNames"] == [normalized_name]
    )


def _is_plain_literal(value: object) -> TypeGuard[str]:
    """Return True when value is a non-empty [A-Za-z0-9._/-]+ string not starting with '/'.

    Renovate reads both `/regex/` and `/regex/i` as a regular expression.
    """
    return (
        isinstance(value, str)
        and PLAIN_LITERAL_RE.fullmatch(value) is not None
        and not value.startswith("/")
    )


def _is_other_exact_cap_rule(rule: object, source: str, normalized_name: str) -> bool:
    """Return True when rule is an exact five-key pip-compile cap rule for another .in target.

    Requires a dict whose keys strictly equal PIP_COMPILE_CAP_RULE_KEYS, matchManagers
    ['pip-compile'], matchFileNames a one-element list holding a plain [A-Za-z0-9._/-]+
    literal (not starting with '/') ending in '.in', and matchPackageNames a one-element
    list holding a plain literal equal to its own normalize_name, differing from the
    checked cap rule in package name or in lower-cased .in path. Description and
    allowedVersions values are not checked here. Returns False for every other value,
    non-dict entries included.
    """
    if not isinstance(rule, dict) or set(rule) != PIP_COMPILE_CAP_RULE_KEYS:
        return False
    if rule["matchManagers"] != ["pip-compile"]:
        return False
    files = rule["matchFileNames"]
    packages = rule["matchPackageNames"]
    if not (isinstance(files, list) and len(files) == 1 and _is_plain_literal(files[0])):
        return False
    if not files[0].endswith(".in"):
        return False
    if not (isinstance(packages, list) and len(packages) == 1 and _is_plain_literal(packages[0])):
        return False
    if packages[0] != normalize_name(packages[0]):
        return False
    return packages[0] != normalized_name or files[0].lower() != source.lower()


def _find_unreviewed_custom_manager(raw: object) -> tuple[str, str] | None:
    """Return (place, key) for the first part of a customManagers value that is not reviewed, or None.

    A custom manager runs outside the pip-compile manager, so the cap rule does not bind it.
    raw must be a list of at most MAX_PATTERNS dict entries (else 'top level',
    'customManagers'); each entry may hold only CUSTOM_MANAGER_KEYS and must set
    managerFilePatterns to exactly CUSTOM_MANAGER_FILE_PATTERNS, which match no pip file.
    """
    if not isinstance(raw, list) or len(raw) > MAX_PATTERNS:
        return "top level", "customManagers"
    for index, entry in enumerate(raw[:MAX_PATTERNS]):  # bound: MAX_PATTERNS custom managers
        if not isinstance(entry, dict):
            return "top level", "customManagers"
        extra = set(entry) - CUSTOM_MANAGER_KEYS
        if extra:
            return f"customManagers entry {index}", min(map(str, extra))
        if entry.get("managerFilePatterns") != list(CUSTOM_MANAGER_FILE_PATTERNS):
            return f"customManagers entry {index}", "managerFilePatterns"
    return None


def _find_unreviewed_cap_key(
    config: Mapping[str, object], prior_rules: Sequence[object]
) -> tuple[str, str] | None:
    """Return (place, key) for the first unreviewed key before the cap rule, or None.

    Checks keys in order against allow-lists: top-level config against
    RENOVATE_TOP_LEVEL_KEYS ('top level'), a present 'customManagers' value through
    _find_unreviewed_custom_manager, dict values at 'pip-compile' and
    'pip_requirements' against PIP_MANAGER_BLOCK_KEYS (non-dict or absent manager values
    are skipped), and dict entries in prior_rules (up to MAX_PACKAGE_RULES; non-dict
    entries are skipped) against PRIOR_PACKAGE_RULE_KEYS ('packageRules entry <index>').
    'enabled' in a prior rule may only be False: True would turn pip_requirements back on
    for a lock, and the cap rule does not bind that manager. The rule naming
    pip_requirements is left out here because check_pip_requirements_rule checks it.
    Presets named in 'extends' are not read (known limit). Within each mapping, unknown
    keys are compared as strings in sorted order; returns None when all checked keys are
    allow-listed.
    """
    top_extra = set(config) - RENOVATE_TOP_LEVEL_KEYS
    if top_extra:
        return "top level", min(map(str, top_extra))
    if "customManagers" in config:
        custom = _find_unreviewed_custom_manager(config["customManagers"])
        if custom is not None:
            return custom
    for manager in ("pip-compile", "pip_requirements"):  # bound: two pip manager keys
        block = config.get(manager)
        if isinstance(block, dict):
            block_extra = set(block) - PIP_MANAGER_BLOCK_KEYS
            if block_extra:
                return manager, min(map(str, block_extra))
    for index, entry in enumerate(prior_rules[:MAX_PACKAGE_RULES]):  # bound: MAX_PACKAGE_RULES prior rules
        if isinstance(entry, dict):
            rule_extra = set(entry) - PRIOR_PACKAGE_RULE_KEYS
            if rule_extra:
                return f"packageRules entry {index}", min(map(str, rule_extra))
            managers = entry.get("matchManagers")
            names_pip = isinstance(managers, list) and "pip_requirements" in managers
            if not names_pip and entry.get("enabled", False) is not False:
                return f"packageRules entry {index}", "enabled"
    return None


def _check_cap_rule_values(
    rule: Mapping[str, object], source: str, req: VersionRange
) -> str | None:
    """Return one fault when a cap candidate's description or allowedVersions is invalid, or None.

    Requires rule['description'] to be a non-empty string and rule['allowedVersions'] to be
    a '<B' string whose parse_numeric_version(B) equals req.upper; returns None when both
    hold.
    """
    description = rule["description"]
    if not isinstance(description, str) or not description:
        return (
            f"renovate.json: pip-compile cap rule for {req.raw_line} in {source} "
            "requires a non-empty description"
        )
    allowed = rule["allowedVersions"]
    cap_upper = (
        parse_numeric_version(allowed[1:])
        if isinstance(allowed, str) and allowed.startswith("<")
        else None
    )
    if cap_upper != req.upper:
        return (
            f"renovate.json: pip-compile cap rule allowedVersions {allowed!r} "
            f"does not match {req.raw_line} in {source}"
        )
    return None


def check_range_cap_rule(config: Mapping[str, object], source: str, req: VersionRange) -> list[str]:
    """Check that config holds one exact pip-compile cap rule for req in source and no override.

    A missing or non-list packageRules counts as empty; more than MAX_PACKAGE_RULES entries
    returns one fault without scanning entries. Scans up to MAX_PACKAGE_RULES entries via
    _is_cap_rule_candidate (rules with enabled false or extra/missing keys do not count) and
    returns one fault naming renovate.json, source, and req.raw_line when zero or multiple
    candidates match or _check_cap_rule_values rejects description or allowedVersions. Once
    the candidate passes, runs _find_unreviewed_cap_key once across top-level keys
    (RENOVATE_TOP_LEVEL_KEYS), customManagers entries, dict 'pip-compile' and
    'pip_requirements' blocks
    (PIP_MANAGER_BLOCK_KEYS), and dict packageRules entries in front of the cap rule
    (PRIOR_PACKAGE_RULE_KEYS; earlier rules may carry any allowedVersions because later
    rules win in Renovate, and presets named in extends are not read, a known limit),
    returning one fault on the first sorted unknown key. Then requires every entry behind
    the cap rule (non-dict entries included) to pass _is_other_exact_cap_rule, returning one
    fault naming the 0-based entry index on the first violation; else returns [].
    """
    raw_rules = config.get("packageRules")
    rules = raw_rules if isinstance(raw_rules, list) else []
    if len(rules) > MAX_PACKAGE_RULES:
        return [f"renovate.json: more than {MAX_PACKAGE_RULES} packageRules entries"]
    normalized = normalize_name(req.raw_name)
    candidates = [
        (index, rule)
        for index, rule in enumerate(rules[:MAX_PACKAGE_RULES])  # bound: MAX_PACKAGE_RULES packageRules entries
        if _is_cap_rule_candidate(rule, source, normalized)
    ]
    if not candidates:
        return [f"renovate.json: missing pip-compile allowedVersions cap rule for {req.raw_line} in {source}"]
    if len(candidates) > 1:
        return [f"renovate.json: duplicate pip-compile allowedVersions cap rule for {req.raw_line} in {source}"]
    cap_index, rule = candidates[0]
    value_fault = _check_cap_rule_values(rule, source, req)
    if value_fault is not None:
        return [value_fault]
    unreviewed = _find_unreviewed_cap_key(config, rules[:cap_index])
    if unreviewed is not None:
        place, bad_key = unreviewed
        return [
            f"renovate.json: {place} key '{bad_key}' is not reviewed and could override "
            f"the pip-compile cap rule for {req.raw_line} in {source}{KEY_HINT}"
        ]
    after = rules[cap_index + 1 :]
    for offset, entry in enumerate(after[:MAX_PACKAGE_RULES], start=1):  # bound: MAX_PACKAGE_RULES rules
        if not _is_other_exact_cap_rule(entry, source, normalized):
            return [
                f"renovate.json: packageRules entry {cap_index + offset} can override the "
                f"pip-compile cap rule for {req.raw_line} in {source}{ORDER_HINT}"
            ]
    return []


def _check_source_requirements_in_lock(
    lock_path: str,
    sources: list[str],
    lock_versions: Mapping[str, set[str]],
    read_text: Callable[[str], str],
    cap_config: Mapping[str, object] | None = None,
    checked_cap_sources: set[str] | None = None,
) -> list[str]:
    """Read up to MAX_HEADER_ARGS .in sources via read_text and check lock and cap rules.

    Records `<source>: <error>` on read_text READ_ERRORS, includes parse_in_requirements
    faults, and checks up to MAX_LOCK_LINES parsed pins or ranges per readable source
    against lock_versions. When cap_config is not None and source is not already in
    checked_cap_sources (recording source in checked_cap_sources when given), also checks
    each parsed VersionRange against cap_config via check_range_cap_rule; ExactPin entries
    need no cap rule.
    """
    faults: list[str] = []
    for source in sources[:MAX_HEADER_ARGS]:  # bound: MAX_HEADER_ARGS validated .in sources
        try:
            source_text = read_text(source)
        except READ_ERRORS as error:
            faults.append(f"{source}: {error}")
            continue
        requirements, req_faults = parse_in_requirements(source, source_text)
        faults.extend(req_faults)
        active_cap_config = (
            cap_config
            if checked_cap_sources is None or source not in checked_cap_sources
            else None
        )
        if active_cap_config is not None and checked_cap_sources is not None:
            checked_cap_sources.add(source)
        for req in requirements[:MAX_LOCK_LINES]:  # bound: MAX_LOCK_LINES requirements per .in file
            faults.extend(_check_one_requirement(lock_path, source, req, lock_versions))
            if active_cap_config is not None and isinstance(req, VersionRange):
                faults.extend(check_range_cap_rule(active_cap_config, source, req))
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
    cap_config: Mapping[str, object] | None = None,
    checked_cap_sources: set[str] | None = None,
) -> list[str]:
    """Validate one lock's index mode, header, options, lock lines, hash sets and .in sources.

    Returns one fault early when lock_path lacks regular-file mode in tracked, when
    read_text raises one of READ_ERRORS for lock_path, or when parse_lock_header fails.
    Skips duplicate-version hash-set checks, .in source matching, and (when cap_config is
    not None) renovate.json pip-compile cap-rule checks when lock lines have format faults;
    otherwise forwards cap_config and checked_cap_sources to
    _check_source_requirements_in_lock.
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
    lock_versions, format_faults, hash_faults = parse_lock_pins(lock_path, text)
    faults.extend(format_faults)
    if not format_faults:
        faults.extend(hash_faults)
        faults.extend(
            _check_source_requirements_in_lock(
                lock_path,
                valid_sources,
                lock_versions,
                read_text,
                cap_config,
                checked_cap_sources,
            )
        )
    return faults


def validate_repository(
    tracked: Mapping[str, str] | None = None,
    read_text: Callable[[str], str] = read_live,
) -> list[str]:
    """Validate renovate.json, matched expected pip-compile locks, and .in range cap rules.

    Calls tracked_files(ROOT) when tracked is None (propagating git or parse errors), faults
    when tracked exceeds MAX_TRACKED_FILES or read_text('renovate.json')/JSON parsing raises
    READ_ERRORS, and checks each matched expected lock. Unless packageRules is a list
    exceeding MAX_PACKAGE_RULES entries (already faulted by check_renovate_config), also
    checks each validated .in source once across matched locks so every VersionRange has a
    matching pip-compile allowedVersions cap rule in renovate.json.
    """
    modes = tracked_files(ROOT) if tracked is None else tracked
    if len(modes) > MAX_TRACKED_FILES:
        return [f"renovate.json: tracked file count exceeds {MAX_TRACKED_FILES}"]
    try:
        config = json.loads(read_text("renovate.json"))
    except READ_ERRORS as error:
        return [f"renovate.json: {error}"]
    matched_expected, faults = check_renovate_config(config, tuple(modes))
    rules = config.get("packageRules") if isinstance(config, dict) else None
    cap_config = (
        config
        if isinstance(config, dict)
        and not (isinstance(rules, list) and len(rules) > MAX_PACKAGE_RULES)
        else None
    )
    checked_cap_sources: set[str] = set()
    for lock_path in sorted(matched_expected)[: len(EXPECTED_LOCKS)]:  # bound: four expected locks
        faults.extend(check_lock(lock_path, modes, read_text, cap_config, checked_cap_sources))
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


def fixture_cap_rule(**changes: object) -> dict[str, object]:
    """Return a fresh valid pip-compile allowedVersions cap rule for ge-mcp, with changes applied."""
    rule: dict[str, object] = {
        "description": (
            "ge-mcp mcp cap: the pinned ge-mcp release imports mcp.server.fastmcp, "
            "which mcp 2 removed; lift together with the cap in tools/ge_mcp/requirements.in"
        ),
        "matchManagers": ["pip-compile"],
        "matchFileNames": ["tools/ge_mcp/requirements.in"],
        "matchPackageNames": ["mcp"],
        "allowedVersions": "<2",
    }
    rule.update(changes)
    return rule


def fixture_custom_manager(**changes: object) -> dict[str, object]:
    """Return a fresh reviewed customManagers entry (workflow engine pin), with changes applied."""
    entry: dict[str, object] = {
        "customType": "regex",
        "managerFilePatterns": list(CUSTOM_MANAGER_FILE_PATTERNS),
        "matchStrings": ["(?<currentDigest>[0-9a-f]{40})"],
        "depNameTemplate": "engine-pin",
        "datasourceTemplate": "git-refs",
    }
    entry.update(changes)
    return entry


def fixture_tree() -> tuple[dict[str, str], dict[str, str], dict[str, object]]:
    """Return in-memory (files, tracked_modes, renovate_config) with pip and ge-mcp cap rules."""
    config: dict[str, object] = {
        "packageRules": [fixture_pip_rule(), fixture_cap_rule()],
        "pip-compile": {
            "managerFilePatterns": [
                r"/^\.config/docs/requirements\.txt$/",
                r"/^\.config/semgrep/requirements\.txt$/",
                r"/^requirements-test\.txt$/",
                r"/^tools/ge_mcp/requirements\.txt$/",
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
        "tools/ge_mcp/requirements.in": "mcp>=1.30.0,<2\n",
        GE_MCP_LOCK: (
            f"{GE_MCP_HEADER}mcp==1.30.0 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            "    # via -r tools/ge_mcp/requirements.in\n"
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
        """renovate.json and all matched pip locks in the live worktree pass without network."""
        self.assertEqual(validate_repository(), [])

    def test_live_expected_locks_pass_directly(self) -> None:
        """All four expected locks pass index-mode, header, option, source and lock checks directly."""
        tracked = tracked_files(ROOT)
        for lock_path in EXPECTED_LOCKS:  # bound: len(EXPECTED_LOCKS) paths
            with self.subTest(lock_path=lock_path):
                self.assertEqual(check_lock(lock_path, tracked), [])

    def test_fixture_tree_and_tracked_list_pass(self) -> None:
        """In-memory synthetic fixture passes against its tracked mode map."""
        files, tracked, _config = fixture_tree()
        self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])

    def test_range_satisfied_in_either_bound_order_passes(self) -> None:
        """A two-sided numeric .in range (>=A,<B or <B,>=A, with extras or case) passes when satisfied."""
        for line in ("mcp>=1.30.0,<2", "mcp<2,>=1.30.0", "MCP[cli]<2,>=1.30.0"):  # bound: three range lines
            with self.subTest(line=line):
                files, tracked, _config = fixture_tree()
                files["tools/ge_mcp/requirements.in"] = f"{line}\n"
                files[GE_MCP_LOCK] = (
                    f"{GE_MCP_HEADER}mcp==1.45.2 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
                )
                self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])

    def test_cap_rule_matches_range_and_zero_padded_bound(self) -> None:
        """Equal numeric upper bounds (including '<2.0' vs '<2' and PEP 503 package normalization) pass."""
        cases = (
            ("mcp>=1.30.0,<2", "mcp", "<2", "mcp==1.30.0"),
            ("mcp>=1.30.0,<2", "mcp", "<2.0", "mcp==1.30.0"),
            ("mcp>=1.30.0,<2.0.0", "mcp", "<2", "mcp==1.30.0"),
            ("Fast_MCP.Tool[cli]>=1.0,<2", "fast-mcp-tool", "<2.0", "fast-mcp-tool==1.5.0"),
        )
        for in_line, pkg_name, cap_value, lock_pin in cases:  # bound: four matching cap-rule cases
            with self.subTest(in_line=in_line, cap_value=cap_value):
                files, tracked, config = fixture_tree()
                config["packageRules"] = [
                    fixture_pip_rule(),
                    fixture_cap_rule(matchPackageNames=[pkg_name], allowedVersions=cap_value),
                ]
                files["renovate.json"] = json.dumps(config, indent=2) + "\n"
                files["tools/ge_mcp/requirements.in"] = f"{in_line}\n"
                files[GE_MCP_LOCK] = (
                    f"{GE_MCP_HEADER}{lock_pin} \\\n    --hash=sha256:{SAMPLE_HASH}\n"
                )
                self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])

    def test_two_entries_same_version_same_hashes_pass(self) -> None:
        """Two marker-split entries of one package and version pass when their hash sets match."""
        files, tracked, _config = fixture_tree()
        files[GE_MCP_LOCK] = (
            f"{GE_MCP_HEADER}"
            f"mcp==1.30.0 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"pycparser==3.12 ; python_full_version < '3.11' \\\n"
            f"    --hash=sha256:{SAMPLE_HASH} \\\n    --hash=sha256:{ALT_HASH}\n"
            f"pycparser==3.12 ; python_full_version >= '3.11' \\\n"
            f"    --hash=sha256:{ALT_HASH} \\\n    --hash=sha256:{SAMPLE_HASH}\n"
        )
        self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])

    def test_two_entries_different_versions_different_hashes_pass(self) -> None:
        """Two marker-split entries with distinct versions pass with distinct hash sets when both fit range."""
        files, tracked, _config = fixture_tree()
        files[GE_MCP_LOCK] = (
            f"{GE_MCP_HEADER}"
            f"mcp==1.30.0 ; python_full_version < '3.11' \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"mcp==1.31.0 ; python_full_version >= '3.11' \\\n    --hash=sha256:{ALT_HASH}\n"
            f"rpds-py==0.30.0 ; python_full_version < '3.11' \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"rpds-py==2026.9.1 ; python_full_version >= '3.11' \\\n    --hash=sha256:{THIRD_HASH}\n"
        )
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
        """Missing/non-list/empty packageRules fault on both rules; omitting pip_requirements faults once."""
        without_pip = plant_config_edit({"packageRules": [fixture_cap_rule()]})
        assert_single_fault(
            self, without_pip, "renovate.json", "no packageRules entry disables pip_requirements"
        )
        cases = (
            ("dropped", None),
            ("empty", {"packageRules": []}),
            ("not a list", {"packageRules": {"matchManagers": ["pip_requirements"]}}),
        )
        for label, mutator in cases:  # bound: three missing-packageRules cases
            with self.subTest(case=label):
                faults = plant_config_edit(mutator or {}, drop_key="packageRules" if mutator is None else None)
                self.assertEqual(len(faults), 2, faults)
                assert_single_fault(
                    self, [faults[0]], "renovate.json", "no packageRules entry disables pip_requirements"
                )
                assert_single_fault(
                    self,
                    [faults[1]],
                    "renovate.json",
                    "missing pip-compile allowedVersions cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in",
                )

    def test_pip_requirements_rule_wrong_files_faults(self) -> None:
        """A rule naming one lock, an extra file, a glob, a regex or a duplicate produces one fault."""
        cases = (
            ["requirements-test.txt"],
            [*EXPECTED_LOCKS, ".config/reuse/requirements.txt"],
            ["**/requirements*.txt"],
            ["/requirements(-test)?\\.txt$/", SEMGREP_LOCK, GE_MCP_LOCK, DOCS_LOCK],
            [SEMGREP_LOCK, TEST_LOCK, TEST_LOCK, DOCS_LOCK],
            "requirements-test.txt",
        )
        for names in cases:  # bound: six wrong matchFileNames cases
            with self.subTest(names=names):
                faults = plant_config_edit(
                    {"packageRules": [fixture_pip_rule(matchFileNames=names), fixture_cap_rule()]}
                )
                assert_single_fault(self, faults, "renovate.json", "must list exactly")


    def test_pattern_missing_one_lock_faults(self) -> None:
        """A managerFilePatterns list missing requirements-test.txt produces one fault."""
        faults = plant_config_edit(
            {
                "pip-compile": {
                    "managerFilePatterns": [
                        r"/^\.config/docs/requirements\.txt$/",
                        r"/^\.config/semgrep/requirements\.txt$/",
                        r"/^tools/ge_mcp/requirements\.txt$/",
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

    def test_mcp_version_above_upper_cap_faults(self) -> None:
        """Planted mcp==2.4.1 under mcp>=1.30.0,<2 faults naming lock, source line and 2.4.1."""
        faults = plant_lock_edit(GE_MCP_LOCK, "mcp==1.30.0", "mcp==2.4.1")
        assert_single_fault(self, faults, GE_MCP_LOCK, "mcp>=1.30.0,<2")
        self.assertIn("2.4.1", faults[0])

    def test_in_cap_raised_above_renovate_cap_rule_faults(self) -> None:
        """Raising .in to mcp>=1.30.0,<3 with lock mcp==2.4.1 while renovate.json stays '<2' faults."""
        files, tracked, _config = fixture_tree()
        files["tools/ge_mcp/requirements.in"] = "mcp>=1.30.0,<3\n"
        files[GE_MCP_LOCK] = (
            f"{GE_MCP_HEADER}mcp==2.4.1 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
        )
        faults = validate_repository(tracked, fixture_reader(files))
        self.assertEqual(
            faults,
            [
                "renovate.json: pip-compile cap rule allowedVersions '<2' does not match "
                "mcp>=1.30.0,<3 in tools/ge_mcp/requirements.in"
            ],
        )

    def test_cap_rule_missing_or_empty_description_faults(self) -> None:
        """Missing cap rule, dropped required key, or empty/non-string description each fault once."""
        without_desc = fixture_cap_rule()
        without_desc.pop("description")
        without_allowed = fixture_cap_rule()
        without_allowed.pop("allowedVersions")
        missing_cases = (
            ("absent", [fixture_pip_rule()]),
            ("missing description key", [fixture_pip_rule(), without_desc]),
            ("missing allowedVersions key", [fixture_pip_rule(), without_allowed]),
        )
        for label, rules in missing_cases:  # bound: three missing-or-incomplete cap-rule cases
            with self.subTest(case=label):
                faults = plant_config_edit({"packageRules": rules})
                assert_single_fault(self, faults, "renovate.json", "mcp>=1.30.0,<2")
                self.assertIn("tools/ge_mcp/requirements.in", faults[0])
        for bad_desc in ("", None, 7):  # bound: three invalid description values
            with self.subTest(description=bad_desc):
                faults = plant_config_edit(
                    {"packageRules": [fixture_pip_rule(), fixture_cap_rule(description=bad_desc)]}
                )
                assert_single_fault(self, faults, "renovate.json", "mcp>=1.30.0,<2")
                self.assertIn("tools/ge_mcp/requirements.in", faults[0])

    def test_cap_rule_bound_mismatch_or_invalid_faults(self) -> None:
        """Rule '<3' or non-numeric/missing '<' allowedVersions each produce one fault."""
        bad_bounds: tuple[object, ...] = (
            "<3",
            "2",
            "<=2",
            "/^1/",
            ">=1,<2",
            "<2,>=1",
            "<",
            "",
            "<2rc1",
            "<" + "2" + ".0" * MAX_VERSION_PARTS,
            2,
        )
        for bad_bound in bad_bounds:  # bound: eleven mismatched or non-numeric allowedVersions values
            with self.subTest(allowedVersions=bad_bound):
                faults = plant_config_edit(
                    {"packageRules": [fixture_pip_rule(), fixture_cap_rule(allowedVersions=bad_bound)]}
                )
                assert_single_fault(self, faults, "renovate.json", "mcp>=1.30.0,<2")
                self.assertIn("tools/ge_mcp/requirements.in", faults[0])

    def test_two_cap_rules_fault(self) -> None:
        """Two five-key pip-compile cap rules for the same source and package produce one fault."""
        for second_bound in ("<2", "<3", "<=2"):  # bound: three duplicate cap-rule bounds
            with self.subTest(second_bound=second_bound):
                faults = plant_config_edit(
                    {
                        "packageRules": [
                            fixture_pip_rule(),
                            fixture_cap_rule(),
                            fixture_cap_rule(allowedVersions=second_bound),
                        ]
                    }
                )
                assert_single_fault(self, faults, "renovate.json", "mcp>=1.30.0,<2")
                self.assertIn("tools/ge_mcp/requirements.in", faults[0])
                self.assertIn("duplicate", faults[0])

    def test_cap_rule_wrong_selectors_or_extra_keys_fault(self) -> None:
        """Wrong file, wrong manager, wrong package, enabled false, or extra key does not count as cap rule."""
        cases = (
            ("lock path instead of .in", fixture_cap_rule(matchFileNames=[GE_MCP_LOCK])),
            ("two files", fixture_cap_rule(matchFileNames=["tools/ge_mcp/requirements.in", "requirements-test.in"])),
            ("glob file", fixture_cap_rule(matchFileNames=["**/requirements.in"])),
            ("string file", fixture_cap_rule(matchFileNames="tools/ge_mcp/requirements.in")),
            ("wrong manager", fixture_cap_rule(matchManagers=["pep621"])),
            ("two managers", fixture_cap_rule(matchManagers=["pip-compile", "pep621"])),
            ("string manager", fixture_cap_rule(matchManagers="pip-compile")),
            ("unnormalized package", fixture_cap_rule(matchPackageNames=["MCP"])),
            ("two packages", fixture_cap_rule(matchPackageNames=["mcp", "anyio"])),
            ("wrong package", fixture_cap_rule(matchPackageNames=["anyio"])),
            ("enabled false", fixture_cap_rule(enabled=False)),
            ("enabled true", fixture_cap_rule(enabled=True)),
            ("matchUpdateTypes extra key", fixture_cap_rule(matchUpdateTypes=["major"])),
            ("automerge extra key", fixture_cap_rule(automerge=False)),
        )
        for label, rule in cases:  # bound: fourteen wrong-selector or extra-key rules
            with self.subTest(case=label):
                faults = plant_config_edit({"packageRules": [fixture_pip_rule(), rule]})
                assert_single_fault(self, faults, "renovate.json", "mcp>=1.30.0,<2")
                self.assertIn("tools/ge_mcp/requirements.in", faults[0])

    def test_later_package_rule_overriding_cap_faults(self) -> None:
        """A later packageRules entry behind the cap rule that can override allowedVersions faults."""
        no_selectors = fixture_cap_rule(allowedVersions="<3")
        no_selectors.pop("matchManagers")
        no_selectors.pop("matchFileNames")
        no_selectors.pop("matchPackageNames")
        extends_only = fixture_cap_rule(extends=["github>plurano/horistes"])
        extends_only.pop("allowedVersions")
        cases = (
            ("automerge extra key with <3", fixture_cap_rule(allowedVersions="<3", automerge=True)),
            ("enabled false with <3", fixture_cap_rule(allowedVersions="<3", enabled=False)),
            ("no selectors with <3", no_selectors),
            ("glob file name", fixture_cap_rule(matchFileNames=["**/requirements.in"], allowedVersions="<3")),
            ("regex package slash-only chars", fixture_cap_rule(matchPackageNames=["/anyio/"], allowedVersions="<3")),
            ("regex package with i flag", fixture_cap_rule(matchPackageNames=["/mcp/i"], allowedVersions="<3")),
            ("lock file name", fixture_cap_rule(matchFileNames=[GE_MCP_LOCK], allowedVersions="<3")),
            (
                "file name in other letter case",
                fixture_cap_rule(matchFileNames=["Tools/GE_MCP/requirements.in"], allowedVersions="<3"),
            ),
            ("manager in other letter case", fixture_cap_rule(matchManagers=["PIP-Compile"], allowedVersions="<3")),
            ("regex package anchored", fixture_cap_rule(matchPackageNames=["/^mcp/"], allowedVersions="<3")),
            ("negated package !anyio", fixture_cap_rule(matchPackageNames=["!anyio"], allowedVersions="<3")),
            ("string selector", fixture_cap_rule(matchPackageNames="anyio", allowedVersions="<3")),
            ("empty list", fixture_cap_rule(matchPackageNames=[], allowedVersions="<3")),
            ("non-string selector entry", fixture_cap_rule(matchPackageNames=["anyio", 7], allowedVersions="<3")),
            ("package MCP", fixture_cap_rule(matchPackageNames=["MCP"], allowedVersions="<3")),
            ("two packages with mcp", fixture_cap_rule(matchPackageNames=["anyio", "mcp"], allowedVersions="<3")),
            ("matchUpdateTypes extra key", fixture_cap_rule(allowedVersions="<3", matchUpdateTypes=["major"])),
            ("extends without allowedVersions", extends_only),
        )
        expected = (
            "renovate.json: packageRules entry 2 can override the pip-compile cap rule "
            "for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + ORDER_HINT
        )
        for label, later_rule in cases:  # bound: eighteen later overriding packageRules cases
            with self.subTest(case=label):
                faults = plant_config_edit(
                    {"packageRules": [fixture_pip_rule(), fixture_cap_rule(), later_rule]}
                )
                self.assertEqual(faults, [expected])

    def test_non_cap_entry_behind_cap_rule_faults(self) -> None:
        """Any entry behind the cap rule that is not an exact cap rule for another .in target faults."""
        no_cap_keys = fixture_cap_rule(automerge=False)
        no_cap_keys.pop("allowedVersions")
        cases: tuple[tuple[str, object], ...] = (
            ("other manager literal", fixture_cap_rule(matchManagers=["pep621"], allowedVersions="<3")),
            ("extra-key rule without allowedVersions", no_cap_keys),
            ("non-dict entry", "not a dict"),
            ("force in rule behind", {"matchPackageNames": ["anyio"], "force": {"allowedVersions": "<3"}}),
            (
                "names anyio with matchPackagePatterns ^mcp",
                fixture_cap_rule(
                    matchPackageNames=["anyio"], matchPackagePatterns=["^mcp"], allowedVersions="<3"
                ),
            ),
            (
                "lock file with other package",
                fixture_cap_rule(
                    matchFileNames=[GE_MCP_LOCK], matchPackageNames=["anyio"], allowedVersions="<3"
                ),
            ),
            (
                "own file in other letter case",
                fixture_cap_rule(matchFileNames=["TOOLS/GE_MCP/requirements.in"], allowedVersions="<3"),
            ),
            (
                "unnormalized package Any_IO",
                fixture_cap_rule(matchPackageNames=["Any_IO"], allowedVersions="<3"),
            ),
            (
                "two .in files",
                fixture_cap_rule(
                    matchFileNames=["requirements-test.in", ".config/semgrep/requirements.in"],
                    allowedVersions="<3",
                ),
            ),
            (
                "glob .in file with other package",
                fixture_cap_rule(
                    matchFileNames=["other/*.in"], matchPackageNames=["anyio"], allowedVersions="<3"
                ),
            ),
        )
        expected = (
            "renovate.json: packageRules entry 2 can override the pip-compile cap rule "
            "for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + ORDER_HINT
        )
        for label, later_entry in cases:  # bound: ten non-cap entries behind the cap rule
            with self.subTest(case=label):
                faults = plant_config_edit(
                    {"packageRules": [fixture_pip_rule(), fixture_cap_rule(), later_entry]}
                )
                self.assertEqual(faults, [expected])

    def test_unreviewed_top_and_manager_keys_fault(self) -> None:
        """Unreviewed keys at top level or nested in pip-compile or pip_requirements fault deterministically."""
        _files, _tracked, base_config = fixture_tree()
        pip_compile_patterns = dict(base_config["pip-compile"])  # type: ignore[arg-type]
        nested_rules = [fixture_cap_rule(allowedVersions="<3")]
        nested_pip_compile = {**pip_compile_patterns, "packageRules": nested_rules}
        cases: tuple[tuple[str, dict[str, object], str, str], ...] = (
            ("top-level force", {"force": {"allowedVersions": "<3"}}, "top level", "force"),
            ("nested in pip-compile", {"pip-compile": nested_pip_compile}, "pip-compile", "packageRules"),
            ("top-level packages", {"packages": [{"allowedVersions": "<3"}]}, "top level", "packages"),
            ("top-level python", {"python": {"allowedVersions": "<3"}}, "top level", "python"),
            ("top-level major", {"major": {"allowedVersions": "<3"}}, "top level", "major"),
            ("sorted first of python and major", {"python": {}, "major": {}}, "top level", "major"),
        )
        for label, mutator, place, bad_key in cases:  # bound: six top-level or pip-compile key cases
            with self.subTest(case=label):
                expected = (
                    f"renovate.json: {place} key '{bad_key}' is not reviewed and could override "
                    "the pip-compile cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + KEY_HINT
                )
                self.assertEqual(plant_config_edit(mutator), [expected])
        nested_pip_req = {"packageRules": nested_rules}
        expected_pip_req = (
            "renovate.json: pip_requirements key 'packageRules' is not reviewed and could override "
            "the pip-compile cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + KEY_HINT
        )
        direct_req = VersionRange(
            raw_line="mcp>=1.30.0,<2",
            raw_name="mcp",
            lower=parse_numeric_version("1.30.0") or (),
            upper=parse_numeric_version("2") or (),
        )
        self.assertEqual(
            check_range_cap_rule(
                {**base_config, "pip_requirements": nested_pip_req},
                "tools/ge_mcp/requirements.in",
                direct_req,
            ),
            [expected_pip_req],
        )
        self.assertEqual(
            plant_config_edit({"pip_requirements": nested_pip_req}),
            [
                "renovate.json: top-level pip_requirements must be absent; disable it per lock in packageRules",
                expected_pip_req,
            ],
        )

    def test_unreviewed_custom_managers_fault(self) -> None:
        """A custom manager that could read a pip file, or an unreadable customManagers value, faults."""
        lock_reader = fixture_custom_manager(
            managerFilePatterns=[r"/^tools/ge_mcp/requirements\.txt$/"],
            matchStrings=["(?<depName>mcp)==(?<currentValue>[0-9.]+)"],
            depNameTemplate="mcp",
            datasourceTemplate="pypi",
        )
        source_reader = {**lock_reader, "managerFilePatterns": [r"/^tools/ge_mcp/requirements\.in$/"]}
        added = [*CUSTOM_MANAGER_FILE_PATTERNS, r"/^tools/ge_mcp/requirements\.txt$/"]
        no_patterns = fixture_custom_manager()
        no_patterns.pop("managerFilePatterns")
        reviewed = fixture_custom_manager()
        cases: tuple[tuple[str, object, str, str], ...] = (
            ("lock file", [lock_reader], "customManagers entry 0", "managerFilePatterns"),
            (
                ".in file behind a reviewed entry",
                [reviewed, source_reader],
                "customManagers entry 1",
                "managerFilePatterns",
            ),
            (
                "second pattern",
                [fixture_custom_manager(managerFilePatterns=added)],
                "customManagers entry 0",
                "managerFilePatterns",
            ),
            ("no patterns", [no_patterns], "customManagers entry 0", "managerFilePatterns"),
            (
                "old key fileMatch",
                [fixture_custom_manager(fileMatch=["requirements"])],
                "customManagers entry 0",
                "fileMatch",
            ),
            ("not a list", reviewed, "top level", "customManagers"),
            ("non-dict entry", ["not a dict"], "top level", "customManagers"),
            ("too many", [reviewed] * (MAX_PATTERNS + 1), "top level", "customManagers"),
        )
        for label, value, place, bad_key in cases:  # bound: eight custom manager cases
            with self.subTest(case=label):
                expected = (
                    f"renovate.json: {place} key '{bad_key}' is not reviewed and could override "
                    "the pip-compile cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + KEY_HINT
                )
                self.assertEqual(plant_config_edit({"customManagers": value}), [expected])

    def test_unreviewed_prior_package_rule_keys_fault(self) -> None:
        """Unreviewed keys in a packageRules entry in front of the cap rule fault naming its entry index."""
        cases: tuple[tuple[str, dict[str, object], str], ...] = (
            (
                "force in rule in front",
                {"matchPackageNames": ["mcp"], "force": {"allowedVersions": "<3"}},
                "force",
            ),
            (
                "matchPackagePatterns",
                {"matchPackagePatterns": ["^mcp"], "allowedVersions": "<3"},
                "matchPackagePatterns",
            ),
            ("matchPaths", {"matchPaths": ["tools/ge_mcp/**"], "allowedVersions": "<3"}, "matchPaths"),
            ("packageNames", {"packageNames": ["mcp"], "allowedVersions": "<3"}, "packageNames"),
            ("extends", {"extends": ["github>plurano/horistes"]}, "extends"),
            ("enabled true on the lock", {"matchFileNames": [GE_MCP_LOCK], "enabled": True}, "enabled"),
            ("enabled null", {"matchFileNames": [GE_MCP_LOCK], "enabled": None}, "enabled"),
        )
        for label, prior_rule, bad_key in cases:  # bound: seven unreviewed prior-rule cases
            with self.subTest(case=label):
                expected = (
                    f"renovate.json: packageRules entry 1 key '{bad_key}' is not reviewed and could override "
                    "the pip-compile cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + KEY_HINT
                )
                faults = plant_config_edit(
                    {"packageRules": [fixture_pip_rule(), prior_rule, fixture_cap_rule()]}
                )
                self.assertEqual(faults, [expected])

    def test_range_with_one_entry_below_lower_bound_faults(self) -> None:
        """Two lock entries for a range package fault on the one entry below the lower bound."""
        files, tracked, _config = fixture_tree()
        files[GE_MCP_LOCK] = (
            f"{GE_MCP_HEADER}"
            f"mcp==1.29.9 ; python_full_version < '3.11' \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"mcp==1.30.0 ; python_full_version >= '3.11' \\\n    --hash=sha256:{ALT_HASH}\n"
        )
        faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(self, faults, GE_MCP_LOCK, "mcp>=1.30.0,<2")
        self.assertIn("1.29.9", faults[0])
        self.assertNotIn("lock version 1.30.0", faults[0])

    def test_range_missing_package_or_non_numeric_lock_version_faults(self) -> None:
        """A range package absent from its lock or locked to a non-numeric version produces one fault."""
        missing = plant_lock_edit(GE_MCP_LOCK, "mcp==1.30.0", "anyio==4.16.0")
        assert_single_fault(self, missing, GE_MCP_LOCK, "range mcp>=1.30.0,<2 from tools/ge_mcp/requirements.in missing")
        bad_versions = (
            "1.30.0rc1",
            "1.31.0a1",
            "1.30.0.post1",
            "1.30.0.dev0",
            "1.30.0+local",
            "1!1.30.0",
        )
        for bad_ver in bad_versions:  # bound: six non-numeric PEP 440 lock versions
            with self.subTest(version=bad_ver):
                faults = plant_lock_edit(GE_MCP_LOCK, "mcp==1.30.0", f"mcp=={bad_ver}")
                assert_single_fault(self, faults, GE_MCP_LOCK, "mcp>=1.30.0,<2")
                self.assertIn(bad_ver, faults[0])

    def test_same_version_entries_with_different_hashes_fault(self) -> None:
        """Two or three entries of one normalized package and version with different hash sets produce one fault."""
        files, tracked, _config = fixture_tree()
        files[GE_MCP_LOCK] = (
            f"{GE_MCP_HEADER}"
            f"mcp==1.30.0 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"pydantic-settings==2.16.4 ; python_full_version < '3.11' \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"pydantic-settings==2.16.4 ; python_full_version >= '3.11' \\\n    --hash=sha256:{ALT_HASH}\n"
        )
        faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(self, faults, GE_MCP_LOCK, "pydantic-settings==2.16.4")
        files[GE_MCP_LOCK] += (
            f"Pydantic_Settings==2.16.4 ; sys_platform == 'win32' \\\n    --hash=sha256:{THIRD_HASH}\n"
        )
        three_entry_faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(self, three_entry_faults, GE_MCP_LOCK, "pydantic-settings==2.16.4")

    def test_refused_in_range_and_directive_forms_fault(self) -> None:
        """Every .in directive other than exact name==version or numeric >=A,<B / <B,>=A faults."""
        refused = (
            "mcp",
            "mcp>=1.30.0",
            "mcp<2",
            "mcp>1.30.0,<2",
            "mcp<2,>1.30.0",
            "mcp>=1.30.0,<=2",
            "mcp<=2,>=1.30.0",
            "mcp~=1.30.0",
            "mcp~=1.30.0,<2",
            "mcp!=1.31.0",
            "mcp>=1.30.0,<2,!=1.31.0",
            "mcp==1.30.*",
            "mcp>=1.30.*,<2",
            "mcp>=1.30.0,<2.*",
            "mcp>=1.30.0a1,<2",
            "mcp>=1.30.0,<2rc1",
            "mcp>=1.30.0.post1,<2",
            "mcp>=1.30.0,<2.dev0",
            "mcp>=v1.30.0,<2",
            "mcp>=1!1.30.0,<2",
            "mcp>=1.30.0+local,<2",
            "mcp>=1..30,<2",
            "mcp>=.1,<2",
            "mcp>=1.,<2",
            "mcp>=1.0,>=1.30.0,<2",
            "mcp>=1.30.0,<2,<3",
        )
        for bad_line in refused:  # bound: twenty-six refused .in directive forms
            with self.subTest(line=bad_line):
                files, tracked, _config = fixture_tree()
                files["tools/ge_mcp/requirements.in"] = f"{bad_line}\n"
                faults = validate_repository(tracked, fixture_reader(files))
                assert_single_fault(self, faults, "tools/ge_mcp/requirements.in", repr(bad_line))
        files, tracked, _config = fixture_tree()
        files["tools/ge_mcp/requirements.in"] = "# only a comment\n\n"
        empty_faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(
            self, empty_faults, "tools/ge_mcp/requirements.in", "contains no top-level requirements"
        )


class Boundary(unittest.TestCase):
    """Leading comments, header indentation, index modes, range endpoints and scalar caps follow the allow-list."""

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
                faults = plant_config_edit({"packageRules": [rule, fixture_cap_rule()]})
                assert_single_fault(self, faults, "renovate.json", "must hold only description")

    def test_two_pip_requirements_rules_fault(self) -> None:
        """Two entries naming pip_requirements produce one fault, even when both are valid."""
        faults = plant_config_edit(
            {"packageRules": [fixture_pip_rule(), fixture_pip_rule(), fixture_cap_rule()]}
        )
        assert_single_fault(self, faults, "renovate.json", "more than one packageRules entry")

    def test_package_rules_cap_faults(self) -> None:
        """More than MAX_PACKAGE_RULES entries produce one fault; exactly MAX_PACKAGE_RULES passes or checks."""
        filler = [{"matchPackageNames": ["x"], "enabled": False}] * (MAX_PACKAGE_RULES - 2)
        at_cap = plant_config_edit({"packageRules": [*filler, fixture_pip_rule(), fixture_cap_rule()]})
        self.assertEqual(at_cap, [])
        missing_at_cap = plant_config_edit(
            {"packageRules": [*filler, {"matchPackageNames": ["y"], "enabled": False}, fixture_pip_rule()]}
        )
        assert_single_fault(self, missing_at_cap, "renovate.json", "mcp>=1.30.0,<2")
        self.assertIn("tools/ge_mcp/requirements.in", missing_at_cap[0])
        over_rules: list[object] = [*filler, fixture_pip_rule(), fixture_cap_rule(), {"enabled": False}]
        over = plant_config_edit({"packageRules": over_rules})
        assert_single_fault(self, over, "renovate.json", f"more than {MAX_PACKAGE_RULES} packageRules entries")
        direct_req = VersionRange(
            raw_line="mcp>=1.30.0,<2",
            raw_name="mcp",
            lower=parse_numeric_version("1.30.0") or (),
            upper=parse_numeric_version("2") or (),
        )
        direct_over = check_range_cap_rule(
            {"packageRules": over_rules}, "tools/ge_mcp/requirements.in", direct_req
        )
        assert_single_fault(
            self, direct_over, "renovate.json", f"more than {MAX_PACKAGE_RULES} packageRules entries"
        )

    def test_other_package_rules_pass(self) -> None:
        """Unrelated packageRules entries (including enabled false or extra keys) beside required rules pass."""
        rules = [
            {"matchManagers": ["github-actions"], "enabled": False},
            "not a dict",
            fixture_cap_rule(enabled=False),
            fixture_cap_rule(automerge=False),
            fixture_pip_rule(),
            fixture_cap_rule(),
        ]
        self.assertEqual(plant_config_edit({"packageRules": rules}), [])

    def test_reviewed_custom_managers_pass(self) -> None:
        """No entry, one reviewed entry and MAX_PATTERNS reviewed entries pass."""
        for count in (0, 1, MAX_PATTERNS):  # bound: three entry counts
            with self.subTest(count=count):
                value = [fixture_custom_manager()] * count
                self.assertEqual(plant_config_edit({"customManagers": value}), [])

    def test_cap_override_at_last_allowed_index_and_first_hit_faults(self) -> None:
        """Sole/last cap rule and MAX_PACKAGE_RULES exact caps pass; last-index and first-hit overrides fault."""
        direct_req = VersionRange(
            raw_line="mcp>=1.30.0,<2",
            raw_name="mcp",
            lower=parse_numeric_version("1.30.0") or (),
            upper=parse_numeric_version("2") or (),
        )
        self.assertEqual(
            check_range_cap_rule(
                {"packageRules": [fixture_cap_rule()]}, "tools/ge_mcp/requirements.in", direct_req
            ),
            [],
        )
        other_cap = fixture_cap_rule(matchPackageNames=["anyio"], allowedVersions="<3")
        trailing_caps = [other_cap] * (MAX_PACKAGE_RULES - 3)
        at_max_exact = plant_config_edit(
            {"packageRules": [fixture_pip_rule(), fixture_cap_rule(), *trailing_caps, other_cap]}
        )
        self.assertEqual(at_max_exact, [])
        override = fixture_cap_rule(allowedVersions="<3", automerge=True)
        last_index = MAX_PACKAGE_RULES - 1
        at_last = plant_config_edit(
            {"packageRules": [fixture_pip_rule(), fixture_cap_rule(), *trailing_caps, override]}
        )
        self.assertEqual(
            at_last,
            [
                f"renovate.json: packageRules entry {last_index} can override the "
                "pip-compile cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + ORDER_HINT
            ],
        )
        first_hit = plant_config_edit(
            {
                "packageRules": [
                    fixture_pip_rule(),
                    fixture_cap_rule(),
                    other_cap,
                    override,
                    fixture_cap_rule(allowedVersions="<4", enabled=False),
                ]
            }
        )
        self.assertEqual(
            first_hit,
            [
                "renovate.json: packageRules entry 3 can override the "
                "pip-compile cap rule for mcp>=1.30.0,<2 in tools/ge_mcp/requirements.in" + ORDER_HINT
            ],
        )

    def test_non_overriding_rules_around_cap_rule_pass(self) -> None:
        """An earlier overriding rule and later exact cap rules for another package or .in file pass."""
        override = fixture_cap_rule(allowedVersions="<3", automerge=True)
        cases: tuple[tuple[str, list[object]], ...] = (
            ("same overriding rule before cap rule", [fixture_pip_rule(), override, fixture_cap_rule()]),
            (
                "exact cap rule for another package behind cap rule",
                [
                    fixture_pip_rule(),
                    fixture_cap_rule(),
                    fixture_cap_rule(matchPackageNames=["anyio"], allowedVersions="<3"),
                ],
            ),
            (
                "exact cap rule for another .in file behind cap rule",
                [
                    fixture_pip_rule(),
                    fixture_cap_rule(),
                    fixture_cap_rule(matchFileNames=["requirements-test.in"], allowedVersions="<3"),
                ],
            ),
        )
        for label, rules in cases:  # bound: three non-overriding packageRules layouts
            with self.subTest(case=label):
                self.assertEqual(plant_config_edit({"packageRules": rules}), [])

    def test_exact_pins_only_and_multi_range_cap_rule_boundaries(self) -> None:
        """Sources with only exact pins need no cap rule; multiple ranges each need one; duplicate sources check once."""
        files, tracked, config = fixture_tree()
        config["packageRules"] = [fixture_pip_rule()]
        files["renovate.json"] = json.dumps(config, indent=2) + "\n"
        files["tools/ge_mcp/requirements.in"] = "mcp==1.30.0\n"
        self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])

        files_two, tracked_two, cfg_two = fixture_tree()
        files_two["tools/ge_mcp/requirements.in"] = "mcp>=1.30.0,<2\nanyio>=4.0,<5\n"
        files_two[GE_MCP_LOCK] = (
            f"{GE_MCP_HEADER}"
            f"mcp==1.30.0 \\\n    --hash=sha256:{SAMPLE_HASH}\n"
            f"anyio==4.16.0 \\\n    --hash=sha256:{ALT_HASH}\n"
        )
        missing_second = validate_repository(tracked_two, fixture_reader(files_two))
        assert_single_fault(self, missing_second, "renovate.json", "anyio>=4.0,<5")
        self.assertIn("tools/ge_mcp/requirements.in", missing_second[0])

        cfg_two["packageRules"] = [
            fixture_pip_rule(),
            fixture_cap_rule(),
            fixture_cap_rule(matchPackageNames=["anyio"], allowedVersions="<5"),
        ]
        files_two["renovate.json"] = json.dumps(cfg_two, indent=2) + "\n"
        self.assertEqual(validate_repository(tracked_two, fixture_reader(files_two)), [])

        dup_files, dup_tracked, dup_cfg = fixture_tree()
        dup_cfg["packageRules"] = [fixture_pip_rule()]
        dup_files["renovate.json"] = json.dumps(dup_cfg, indent=2) + "\n"
        dup_files[GE_MCP_LOCK] = dup_files[GE_MCP_LOCK].replace(
            "tools/ge_mcp/requirements.in\n",
            "tools/ge_mcp/requirements.in tools/ge_mcp/requirements.in\n",
            1,
        )
        dup_faults = validate_repository(dup_tracked, fixture_reader(dup_files))
        assert_single_fault(self, dup_faults, "renovate.json", "mcp>=1.30.0,<2")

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

    def test_range_version_and_zero_padding_boundaries(self) -> None:
        """Inclusive lower/exclusive upper bounds, zero-padded equality, reversed order and MAX_VERSION_PARTS hold."""
        passing = (
            ("mcp>=1.30.0,<2", "1.30.0"),
            ("mcp>=1.30.0,<2", "1.30"),
            ("mcp>=1.30,<2", "1.30.0"),
            ("mcp<2,>=1.30.0", "1.30"),
            ("mcp>=1.0,<2", "1" + ".0" * (MAX_VERSION_PARTS - 1)),
        )
        for in_line, lock_ver in passing:  # bound: five passing boundary pairs
            with self.subTest(in_line=in_line, lock_ver=lock_ver):
                files, tracked, _config = fixture_tree()
                files["tools/ge_mcp/requirements.in"] = f"{in_line}\n"
                files[GE_MCP_LOCK] = f"{GE_MCP_HEADER}mcp=={lock_ver} \\\n    --hash=sha256:{SAMPLE_HASH}\n"
                self.assertEqual(validate_repository(tracked, fixture_reader(files)), [])
        faulting = (
            ("mcp>=1.30.0,<2", "2"),
            ("mcp>=1.30.0,<2", "2.0"),
            ("mcp<2,>=1.30.0", "2.0.0"),
            ("mcp>=1.30.0,<2", "1.29.999"),
            ("mcp>=1.0,<2", "1" + ".0" * MAX_VERSION_PARTS),
        )
        for in_line, lock_ver in faulting:  # bound: five faulting boundary pairs
            with self.subTest(in_line=in_line, lock_ver=lock_ver):
                files, tracked, _config = fixture_tree()
                files["tools/ge_mcp/requirements.in"] = f"{in_line}\n"
                files[GE_MCP_LOCK] = f"{GE_MCP_HEADER}mcp=={lock_ver} \\\n    --hash=sha256:{SAMPLE_HASH}\n"
                faults = validate_repository(tracked, fixture_reader(files))
                assert_single_fault(self, faults, GE_MCP_LOCK, in_line)
                self.assertIn(lock_ver, faults[0])
        too_many_in = f"mcp>={'1' + '.0' * MAX_VERSION_PARTS},<2"
        files, tracked, _config = fixture_tree()
        files["tools/ge_mcp/requirements.in"] = f"{too_many_in}\n"
        in_faults = validate_repository(tracked, fixture_reader(files))
        assert_single_fault(self, in_faults, "tools/ge_mcp/requirements.in", repr(too_many_in))


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check that owned policy files change only under commits carrying an owner scope.

Validates the working-tree `.config/scope-owners.txt` against `git ls-files -z`, `.gitattributes`
LF rules and the required `.config/scope-owners.txt` self row with `scopes` among its scopes,
parses Conventional Commit subjects `type(scope[,scope...])[!]: text` with `fullmatch`, resolves
`origin/main` and `HEAD` once to commit OIDs, collects first-parent non-merge UTF-8 subjects
(`git log --first-parent --no-merges --format=%s`) and `os.fsdecode` `--no-renames` diff paths
from their `git merge-base` to the pinned `HEAD` commit (ending every revision list with `--`),
checks changed paths against `.config/scope-owners.txt` blobs at both `merge base` (empty when
absent) and `head` validated against `git ls-tree -r -z` and the self-row rule, reports owner-map
and scope faults together, streams Git pipes under byte and time bounds, runs every direct
filesystem call through `call_within` or `read_config` under `READ_DEADLINE_S` (checked on this
module's AST), and replays PR 41 fixtures and isolated temporary Git repositories.
"""

from __future__ import annotations

import ast
import errno
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Mapping, Sequence, Set as AbstractSet
from typing import BinaryIO
from unittest import mock

from test_renovate_preset import READ_DEADLINE_S, call_within, read_config

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT / "tests" / "test_scope_owners.py"
OWNERS_REL_PATH = pathlib.PurePosixPath(".config/scope-owners.txt")
OWNERS_PATH = ROOT / OWNERS_REL_PATH
SELF_OWNER_SCOPE = "scopes"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "scope_owners"
DEFAULT_BASE_REF = "origin/main"

GIT_TIMEOUT_S = 30.0
REAP_TIMEOUT_S = 5.0
PIPE_READ_SIZE = 32_768
MAX_GIT_BYTES = 1_048_576
MAX_STDERR_BYTES = 65_536
MAX_OWNER_LINES = 4_096
MAX_FIXTURE_LINES = 4_096
MAX_TRACKED_PATHS = 65_536
MAX_SUBJECTS = 16_384
MAX_DIFF_PATHS = 65_536
MAX_AST_NODES = 262_144

FILESYSTEM_CALL_NAMES = frozenset({
    "read_text",
    "write_text",
    "read_bytes",
    "write_bytes",
    "open",
    "copyfile",
    "copy",
    "copy2",
    "mkdir",
    "makedirs",
    "mkfifo",
    "chmod",
    "unlink",
    "rmtree",
    "TemporaryDirectory",
})

SCOPE_TOKEN = r"[a-z0-9][a-z0-9-]*"
SCOPE_LIST = rf"{SCOPE_TOKEN}(?:,{SCOPE_TOKEN})*"
PATH_SEGMENT = r"[A-Za-z0-9._-]+"
OWNER_ENTRY_RE = re.compile(
    rf"(?P<path>{PATH_SEGMENT}(?:/{PATH_SEGMENT})*) (?P<scopes>{SCOPE_LIST})",
)
SUBJECT_RE = re.compile(
    rf"(?P<type>{SCOPE_TOKEN})(?:\((?P<scopes>{SCOPE_LIST})\))?!?: (?P<text>[^\r\n]*\S[^\r\n]*)",
)
FIXTURE_LINE_RE = re.compile(r"(?P<kind>subject|path): (?P<value>[^\r\n]*\S[^\r\n]*)")
HEX_OID_RE = re.compile(r"[0-9a-f]{40,64}")

# bound: at most len(os.environ) inherited environment variables.
GIT_ENV = {
    name: value for name, value in os.environ.items() if not name.startswith("GIT_")
} | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}

GIT_IDENTITY_ARGS = (
    "-c", "user.name=Scope Fixture",
    "-c", "user.email=scope@example.invalid",
    "-c", "commit.gpgsign=false",
)

OWNED_SEED_FILES: tuple[tuple[str, str], ...] = (
    (".config/lane-brief.yaml", "required_by_stage:\n  impl:\n    - doc-omits-behaviour\n"),
    ("renovate.json", '{\n  "extends": ["github>plurano/horistes"]\n}\n'),
    (".coderabbit.yaml", "reviews:\n  profile: assertive\n"),
    (".github/pull_request_template.md", "## Description\n\nSummary.\n"),
)


class MissingRefError(Exception):
    """Raised when a comparison ref (`base_ref` or `head_ref`) does not resolve to a commit."""


def _drain_pipe(
    stream: BinaryIO,
    tag: str,
    limit: int,
    events: queue.SimpleQueue[tuple[str, bytes | BaseException | None]],
    stop: threading.Event,
) -> None:
    """Read up to `limit + 1` bytes from `stream` into `events`, stopping at EOF, `stop`, or overflow."""
    seen = 0
    # bound: each non-EOF read yields >= 1 byte up to limit + 1 bytes, plus 1 EOF read.
    for _ in range(limit + 2):
        if stop.is_set():
            return
        try:
            chunk = stream.read1(min(PIPE_READ_SIZE, limit + 1 - seen))
        except BaseException as error:
            events.put((tag, error))
            return
        if not chunk:
            events.put((tag, None))
            return
        seen += len(chunk)
        events.put((tag, chunk))
        if seen > limit:
            return


def _terminate_and_wait(
    proc: subprocess.Popen[bytes],
    threads: Sequence[threading.Thread],
    streams: Sequence[BinaryIO],
) -> None:
    """Kill `proc` if still running, wait for it, join reader `threads`, and close idle `streams`."""
    try:
        if proc.returncode is None:
            proc.kill()
            proc.wait(timeout=REAP_TIMEOUT_S)
    finally:
        # bound: two reader threads (stdout and stderr).
        for thread in threads:
            thread.join(timeout=REAP_TIMEOUT_S)
        # bound: two pipe streams (stdout and stderr).
        for thread, stream in zip(threads, streams, strict=True):
            if not thread.is_alive():
                stream.close()


def _collect_pipes(
    proc: subprocess.Popen[bytes],
    events: queue.SimpleQueue[tuple[str, bytes | BaseException | None]],
    cmd: Sequence[str],
    subcommand: str,
    max_bytes: int,
    timeout_s: float,
    deadline: float,
) -> tuple[bytes, bytes]:
    """Collect `stdout` and `stderr` from `events` under `max_bytes`, `MAX_STDERR_BYTES` and `deadline`."""
    buffers: dict[str, bytearray] = {"output": bytearray(), "stderr": bytearray()}
    caps = {"output": max_bytes, "stderr": MAX_STDERR_BYTES}
    open_pipes = 2
    max_events = max_bytes + MAX_STDERR_BYTES + 4
    # bound: at most max_bytes + 1 stdout chunks, MAX_STDERR_BYTES + 1 stderr chunks, and 2 EOFs.
    for _ in range(max_events):
        if open_pipes == 0:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(
                cmd, timeout_s, bytes(buffers["output"]), bytes(buffers["stderr"]),
            )
        try:
            tag, payload = events.get(timeout=remaining)
        except queue.Empty:
            raise subprocess.TimeoutExpired(
                cmd, timeout_s, bytes(buffers["output"]), bytes(buffers["stderr"]),
            ) from None
        if payload is None:
            open_pipes -= 1
            continue
        if isinstance(payload, BaseException):
            raise payload
        buffers[tag].extend(payload)
        if len(buffers[tag]) > caps[tag]:
            raise ValueError(f"git {subcommand} {tag} exceeds {caps[tag]} bytes")
    stdout = bytes(buffers["output"])
    stderr = bytes(buffers["stderr"])
    try:
        proc.wait(timeout=max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        raise subprocess.TimeoutExpired(cmd, timeout_s, stdout, stderr) from None
    return stdout, stderr


def run_git(
    cwd: pathlib.Path,
    *args: str,
    max_bytes: int = MAX_GIT_BYTES,
    timeout_s: float = GIT_TIMEOUT_S,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Run Git in `cwd` through pipes, killing and reaping it on `max_bytes`, `MAX_STDERR_BYTES` or `timeout_s`."""
    if max_bytes < 0:
        raise ValueError(f"max_bytes must be non-negative, got {max_bytes}")
    cmd = ["git", *args]
    subcommand = args[0] if args else "git"
    deadline = time.monotonic() + timeout_s
    events: queue.SimpleQueue[tuple[str, bytes | BaseException | None]] = queue.SimpleQueue()
    stop = threading.Event()
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=GIT_ENV, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if proc.stdout is None or proc.stderr is None:
        proc.kill()
        proc.wait(timeout=REAP_TIMEOUT_S)
        raise RuntimeError("subprocess.Popen did not open stdout and stderr pipes")
    streams = (proc.stdout, proc.stderr)
    specs = (("output", proc.stdout, max_bytes), ("stderr", proc.stderr, MAX_STDERR_BYTES))
    # bound: two standard streams (stdout and stderr).
    threads = tuple(
        threading.Thread(
            target=_drain_pipe, args=(stream, tag, cap, events, stop), daemon=True,
        )
        for tag, stream, cap in specs
    )
    try:
        # bound: two reader threads started.
        for thread in threads:
            thread.start()
        stdout, stderr = _collect_pipes(
            proc, events, cmd, subcommand, max_bytes, timeout_s, deadline,
        )
    except BaseException:
        stop.set()
        _terminate_and_wait(proc, threads, streams)
        raise
    _terminate_and_wait(proc, threads, streams)
    if check and proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, stdout, stderr)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def make_dirs(path: pathlib.Path) -> None:
    """Create `path` and any missing parents within `READ_DEADLINE_S` seconds."""
    call_within(f"mkdir {path.name}", path.mkdir, parents=True, exist_ok=True)


def write_lf_text(
    path: pathlib.Path, content: str, deadline_s: float = READ_DEADLINE_S,
) -> None:
    """Write UTF-8 `content` with LF newlines to `path` within `deadline_s` seconds."""
    call_within(
        f"write {path.name}",
        path.write_text,
        content,
        deadline_s=deadline_s,
        encoding="utf-8",
        newline="\n",
    )


def copy_file(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Copy `src` to `dst` via `shutil.copyfile` within `READ_DEADLINE_S` seconds."""
    call_within(f"copy {src.name}", shutil.copyfile, src, dst)


def make_temp_dir(case: unittest.TestCase) -> pathlib.Path:
    """Create a `TemporaryDirectory` under `call_within` and register bounded cleanup on `case`."""
    temp_dir = call_within("mkdtemp", tempfile.TemporaryDirectory)
    case.addCleanup(call_within, "rmtree temp_dir", temp_dir.cleanup)
    return pathlib.Path(temp_dir.name)


def _extract_keyword_fn(keywords: Sequence[ast.keyword]) -> ast.AST | None:
    """Return the `fn=` value when `keywords` sets `fn` once without `**kwargs` unpacking."""
    found: ast.AST | None = None
    # bound: keywords of one Call node, bounded by MAX_AST_NODES.
    for kw in keywords:
        if kw.arg is None:
            return None
        if kw.arg == "fn":
            found = kw.value
    return found


def _allowed_call_within_fn(call: ast.Call) -> ast.AST | None:
    """Return the `fn` reference node when `call` matches `call_within(label, fn, ...)`."""
    if not (isinstance(call.func, ast.Name) and call.func.id == "call_within"):
        return None
    if not call.args or isinstance(call.args[0], ast.Starred):
        return None
    candidate: ast.AST | None = None
    if len(call.args) >= 2 and not isinstance(call.args[1], ast.Starred):
        # bound: keywords of one Call node, bounded by MAX_AST_NODES.
        has_kw_fn = any(kw.arg == "fn" for kw in call.keywords)
        candidate = None if has_kw_fn else call.args[1]
    elif len(call.args) == 1:
        candidate = _extract_keyword_fn(call.keywords)
    return candidate if isinstance(candidate, (ast.Name, ast.Attribute)) else None


def _is_disallowed_import_alias(node: ast.Import | ast.ImportFrom, alias: ast.alias) -> bool:
    """Return True when `alias` imports a `FILESYSTEM_CALL_NAMES` member or shadows `call_within`."""
    if alias.asname == "call_within":
        return True
    if not isinstance(node, ast.ImportFrom):
        return alias.name == "call_within"
    if alias.name in FILESYSTEM_CALL_NAMES:
        return True
    return alias.name == "call_within" and node.module != "test_renovate_preset"


def _filesystem_node_faults(
    node: ast.AST, scope: str, allowed_fn_ids: AbstractSet[int],
) -> list[str]:
    """Return `<scope>:<line>: <name>` faults when `node` uses `FILESYSTEM_CALL_NAMES` outside `allowed_fn_ids`."""
    if isinstance(node, ast.Name) and node.id == "call_within" and not isinstance(node.ctx, ast.Load):
        return [f"{scope}:{node.lineno}: rebinding call_within"]
    target_name = node.id if isinstance(node, ast.Name) else (
        node.attr if isinstance(node, ast.Attribute) else None
    )
    if target_name in FILESYSTEM_CALL_NAMES and id(node) not in allowed_fn_ids:
        return [f"{scope}:{node.lineno}: {target_name}"]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        # bound: at most MAX_AST_NODES imported aliases in statement.
        return [
            f"{scope}:{node.lineno}: {alias.asname or alias.name}"
            for alias in node.names
            if _is_disallowed_import_alias(node, alias)
        ]
    return []


def filesystem_call_faults(source: str) -> list[str]:
    """Parse `source` and list `<qualname>:<line>: <name>` uses of `FILESYSTEM_CALL_NAMES` outside `call_within`."""
    tree = ast.parse(source)
    allowed_fn_ids: set[int] = set()
    faults: list[str] = []
    stack: list[tuple[str, ast.AST]] = [("<module>", tree)]
    visited = 0
    # bound: at most MAX_AST_NODES + 1 AST nodes before raising ValueError.
    for _ in range(MAX_AST_NODES + 1):
        if not stack:
            return faults
        visited += 1
        if visited > MAX_AST_NODES:
            raise ValueError(f"AST exceeds {MAX_AST_NODES} nodes")
        scope, node = stack.pop()
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "call_within":
                faults.append(f"{scope}:{node.lineno}: redefining call_within")
            child_scope = node.name if scope == "<module>" else f"{scope}.{node.name}"
        else:
            child_scope = scope
        if isinstance(node, ast.Call):
            fn_node = _allowed_call_within_fn(node)
            if fn_node is not None:
                allowed_fn_ids.add(id(fn_node))
        faults.extend(_filesystem_node_faults(node, scope, allowed_fn_ids))
        children = tuple(ast.iter_child_nodes(node))
        # bound: children of one AST node, bounded overall by MAX_AST_NODES.
        for child in reversed(children):
            stack.append((child_scope, child))
    raise ValueError(f"AST exceeds {MAX_AST_NODES} nodes")


def split_lf_lines(text: str, limit: int, label: str) -> list[str]:
    """Split LF-delimited `text` into at most `limit` lines without splitting on CR or other controls."""
    if not text:
        return []
    body = text[:-1] if text.endswith("\n") else text
    lines = body.split("\n")
    if len(lines) > limit:
        raise ValueError(f"{label} exceeds {limit} lines")
    return lines


def split_nul_records(raw: str, limit: int, label: str) -> list[str]:
    """Split NUL-terminated `raw` output into at most `limit` non-empty path strings."""
    if not raw:
        return []
    if not raw.endswith("\0"):
        raise ValueError(f"{label} output missing trailing NUL")
    records = raw[:-1].split("\0")
    if len(records) > limit:
        raise ValueError(f"{label} exceeds {limit} records")
    # bound: at most limit NUL-terminated records.
    if any(not item for item in records):
        raise ValueError(f"{label} contains an empty path")
    return records


def _require_oid(value: str, label: str) -> str:
    """Return `value` when it is a lowercase hex Git object ID, or raise `ValueError`."""
    if HEX_OID_RE.fullmatch(value) is None:
        raise ValueError(f"unexpected {label} output {value!r}")
    return value


def tracked_paths(cwd: pathlib.Path) -> frozenset[str]:
    """Return `os.fsdecode` paths listed by `git ls-files -z` in `cwd`."""
    raw = os.fsdecode(run_git(cwd, "ls-files", "-z").stdout)
    return frozenset(split_nul_records(raw, MAX_TRACKED_PATHS, "git ls-files"))


def commit_tracked_paths(cwd: pathlib.Path, commit: str) -> frozenset[str]:
    """Return `os.fsdecode` paths listed by `git ls-tree -r -z --name-only` at `commit`."""
    oid = _require_oid(commit, "commit")
    raw = os.fsdecode(run_git(cwd, "ls-tree", "-r", "-z", "--name-only", oid, "--").stdout)
    return frozenset(split_nul_records(raw, MAX_TRACKED_PATHS, "git ls-tree"))


def parse_owners(
    text: str, tracked: AbstractSet[str],
) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Parse `.config/scope-owners.txt` text against `tracked`, returning `(owners, faults)`.

    Empty lines and `#` comment lines (without CR) are skipped. Every other line must
    fullmatch `<path> <scope>[,<scope>...]`, name a path not seen earlier in `text`,
    and appear in `tracked`; violations append one fault naming the 1-based line number.
    Raises `ValueError` above `MAX_OWNER_LINES` lines.
    """
    lines = split_lf_lines(text, MAX_OWNER_LINES, "scope-owners")
    owners: dict[str, frozenset[str]] = {}
    seen_paths: set[str] = set()
    faults: list[str] = []
    # bound: at most MAX_OWNER_LINES lines in text.
    for line_no, line in enumerate(lines, start=1):
        if not line or (line.startswith("#") and "\r" not in line):
            continue
        match = OWNER_ENTRY_RE.fullmatch(line)
        if match is None:
            faults.append(f"line {line_no}: invalid owner entry {line!r}")
            continue
        path = match.group("path")
        if path in seen_paths:
            faults.append(f"line {line_no}: duplicate path {path}")
            continue
        seen_paths.add(path)
        if path not in tracked:
            faults.append(f"line {line_no}: untracked path {path}")
            continue
        owners[path] = frozenset(match.group("scopes").split(","))
    return owners, faults


def parse_owner_map(
    text: str, tracked: AbstractSet[str], label: str = "",
) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Parse `text` against `tracked` and require `.config/scope-owners.txt` to include `scopes`.

    Appends `missing self row .config/scope-owners.txt scopes` when the parsed map lacks
    `.config/scope-owners.txt` or its scope set omits `scopes`, and prefixes every fault with
    `<label> ` when `label` is non-empty.
    """
    owners, raw_faults = parse_owners(text, tracked)
    owners_rel = OWNERS_REL_PATH.as_posix()
    if SELF_OWNER_SCOPE not in owners.get(owners_rel, frozenset()):
        raw_faults.append(f"missing self row {owners_rel} {SELF_OWNER_SCOPE}")
    prefix = f"{label} " if label else ""
    # bound: at most MAX_OWNER_LINES + 1 owner-map faults.
    return owners, [f"{prefix}{fault}" for fault in raw_faults]


def read_owners(root: pathlib.Path) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Read `.config/scope-owners.txt` under `root` via `read_config` and validate entries and self row."""
    return parse_owner_map(read_config(root / OWNERS_REL_PATH), tracked_paths(root))


def read_commit_owners(
    cwd: pathlib.Path, commit: str, label: str,
) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Read `.config/scope-owners.txt` at `commit` against its tree and require the self row.

    Returns `({}, [])` when `.config/scope-owners.txt` is absent in `commit`. Prefixes any
    owner-map or self-row fault from `parse_owner_map` with `<label> `.
    """
    oid = _require_oid(commit, "commit")
    tracked = commit_tracked_paths(cwd, oid)
    owners_rel = OWNERS_REL_PATH.as_posix()
    if owners_rel not in tracked:
        return {}, []
    text = run_git(cwd, "show", f"{oid}:{owners_rel}", "--").stdout.decode("utf-8")
    return parse_owner_map(text, tracked, label=label)


def subject_scopes(subject: str) -> frozenset[str]:
    """Return scopes from a `type(scope[,scope...])[!]: text` subject, or empty set otherwise."""
    match = SUBJECT_RE.fullmatch(subject)
    if match is None or match.group("scopes") is None:
        return frozenset()
    return frozenset(match.group("scopes").split(","))


def scope_faults(
    owners: Mapping[str, AbstractSet[str]],
    subjects: Sequence[str],
    paths: Sequence[str],
) -> list[str]:
    """Return one sorted fault per unique owned path in `paths` whose scopes do not meet `subjects`.

    Raises `ValueError` above `MAX_SUBJECTS` subjects or `MAX_DIFF_PATHS` paths.
    """
    if len(subjects) > MAX_SUBJECTS:
        raise ValueError(f"subjects exceed {MAX_SUBJECTS} entries")
    if len(paths) > MAX_DIFF_PATHS:
        raise ValueError(f"paths exceed {MAX_DIFF_PATHS} entries")
    seen: set[str] = set()
    # bound: at most MAX_SUBJECTS commit subjects.
    for subject in subjects:
        seen.update(subject_scopes(subject))
    unique_paths = sorted(set(paths))
    faults: list[str] = []
    # bound: at most MAX_DIFF_PATHS unique changed paths.
    for path in unique_paths:
        required = owners.get(path)
        if required is not None and not (seen & required):
            owner_text = ",".join(sorted(required))
            seen_text = ",".join(sorted(seen)) if seen else "none"
            faults.append(f"{path}: owner scopes {owner_text}; scopes seen {seen_text}")
    return faults


def resolve_commit(cwd: pathlib.Path, ref: str) -> str:
    """Resolve `ref` to a commit OID with `rev-parse`, raising `MissingRefError` when absent."""
    probe = run_git(
        cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", "--", check=False,
    )
    if probe.returncode == 1 and not probe.stderr:
        raise MissingRefError(f"missing Git ref {ref}")
    if probe.returncode != 0:
        raise subprocess.CalledProcessError(
            probe.returncode, probe.args, probe.stdout, probe.stderr,
        )
    return _require_oid(probe.stdout.decode("utf-8").strip(), "rev-parse")


def collect_branch(
    cwd: pathlib.Path,
    base_ref: str = DEFAULT_BASE_REF,
    head_ref: str = "HEAD",
) -> tuple[str, str, list[str], list[str]]:
    """Resolve `base_ref` and `head_ref` once and return `(base, head, subjects, paths)`.

    Pins both commit OIDs, computes `base` with `git merge-base`, reads `--first-parent --no-merges`
    UTF-8 subjects over `base..head` and `os.fsdecode` `--no-renames` diff paths from `base` to `head`,
    ending every revision list with `--`. Raises `MissingRefError` when `base_ref` or `head_ref` is
    absent, `CalledProcessError` on Git failures, and `ValueError` on malformed or oversized output.
    """
    base_oid = resolve_commit(cwd, base_ref)
    head = resolve_commit(cwd, head_ref)
    base_raw = run_git(cwd, "merge-base", base_oid, head, "--").stdout.decode("utf-8").strip()
    base = _require_oid(base_raw, "merge-base")
    log_text = run_git(
        cwd, "log", "--first-parent", "--no-merges", "--format=%s", f"{base}..{head}", "--",
    ).stdout.decode("utf-8")
    subjects = split_lf_lines(log_text, MAX_SUBJECTS, "git log")
    diff_text = os.fsdecode(
        run_git(cwd, "diff", "--no-renames", "--name-only", "-z", base, head, "--").stdout,
    )
    paths = split_nul_records(diff_text, MAX_DIFF_PATHS, "git diff")
    return base, head, subjects, paths


def live_scope_faults(
    case: unittest.TestCase,
    cwd: pathlib.Path,
    base_ref: str = DEFAULT_BASE_REF,
    head_ref: str = "HEAD",
) -> list[str]:
    """Return owner-map faults and deduplicated sorted scope faults across `merge base` and `head` maps.

    Reads and validates both commit maps (including the self row when present) from their pinned
    commit OIDs (treating an absent map as empty) and skips `case` when `base_ref` or `head_ref`
    is missing.
    """
    try:
        base, head, subjects, paths = collect_branch(cwd, base_ref=base_ref, head_ref=head_ref)
    except MissingRefError as error:
        case.skipTest(str(error))
    base_owners, base_faults = read_commit_owners(cwd, base, "merge base")
    head_owners, head_faults = read_commit_owners(cwd, head, "head")
    violated = sorted(
        set(scope_faults(base_owners, subjects, paths))
        | set(scope_faults(head_owners, subjects, paths))
    )
    return [*base_faults, *head_faults, *violated]


def read_fixture(path: pathlib.Path) -> tuple[list[str], list[str]]:
    """Read a `subject:` / `path:` plain-text replay fixture into `(subjects, paths)`.

    Raises `ValueError` on malformed lines, missing `subject:` or `path:` entries, or
    above `MAX_FIXTURE_LINES` lines.
    """
    lines = split_lf_lines(read_config(path), MAX_FIXTURE_LINES, path.name)
    subjects: list[str] = []
    paths: list[str] = []
    # bound: at most MAX_FIXTURE_LINES lines in fixture file.
    for line_no, line in enumerate(lines, start=1):
        if not line or (line.startswith("#") and "\r" not in line):
            continue
        match = FIXTURE_LINE_RE.fullmatch(line)
        if match is None:
            raise ValueError(f"{path.name}:{line_no}: invalid fixture line {line!r}")
        if match.group("kind") == "subject":
            subjects.append(match.group("value"))
        else:
            paths.append(match.group("value"))
    if not subjects or not paths:
        raise ValueError(f"{path.name}: fixture must define at least one subject and one path")
    return subjects, paths


class LiveRepositoryTests(unittest.TestCase):
    """Verify `.gitattributes` LF rules, worktree owner map, and live branch maps against `origin/main`."""

    root: pathlib.Path = ROOT

    def test_repository_owner_map_has_no_faults(self) -> None:
        """Worktree `.config/scope-owners.txt` entries parse cleanly, name tracked files, and keep the self row."""
        owners, faults = read_owners(self.root)
        self.assertEqual(faults, [])
        self.assertGreaterEqual(len(owners), 1)

    def test_live_worktree_branch_has_no_scope_faults(self) -> None:
        """The live collector reports no owner-map or scope faults across merge-base and HEAD maps."""
        self.assertEqual(live_scope_faults(self, self.root), [])

    def test_owner_map_and_fixtures_force_lf_checkout(self) -> None:
        """`.gitattributes` pins `eol: lf` on `.config/scope-owners.txt` and both replay fixtures."""
        rel_paths = (
            OWNERS_REL_PATH.as_posix(),
            "tests/fixtures/scope_owners/pr41-red-head.txt",
            "tests/fixtures/scope_owners/pr41-final-head.txt",
        )
        # bound: three LF-pinned text paths.
        for rel_path in rel_paths:
            with self.subTest(path=rel_path):
                out = run_git(ROOT, "check-attr", "eol", "--", rel_path).stdout.decode("utf-8")
                self.assertEqual(out, f"{rel_path}: eol: lf\n")


class FixtureReplayTests(unittest.TestCase):
    """Replay PR 41 red and final heads from plain-text fixtures against `.config/scope-owners.txt`."""

    def test_pr41_red_head_reports_lane_brief_fault(self) -> None:
        """PR 41 red head faults on `.config/lane-brief.yaml` with owner `lanes` and seen `lint`."""
        owners, owner_faults = read_owners(ROOT)
        self.assertEqual(owner_faults, [])
        subjects, paths = read_fixture(FIXTURES_DIR / "pr41-red-head.txt")
        self.assertEqual(
            scope_faults(owners, subjects, paths),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_pr41_final_head_reports_no_faults(self) -> None:
        """PR 41 final head touches no owned file and reports zero faults."""
        owners, owner_faults = read_owners(ROOT)
        self.assertEqual(owner_faults, [])
        subjects, paths = read_fixture(FIXTURES_DIR / "pr41-final-head.txt")
        self.assertEqual(scope_faults(owners, subjects, paths), [])

    def test_malformed_or_incomplete_fixture_raises_value_error(self) -> None:
        """A fixture with an unknown prefix or without both `subject:` and `path:` raises `ValueError`."""
        sample = make_temp_dir(self) / "bad.txt"
        # bound: three invalid fixture bodies.
        for body in ("other: x\n", "subject: feat(lanes): x\n", "path: renovate.json\n"):
            with self.subTest(body=body):
                write_lf_text(sample, body)
                with self.assertRaises(ValueError):
                    read_fixture(sample)


class OwnerMapReaderTests(unittest.TestCase):
    """Positive, negative and boundary tests for `parse_owners` and `parse_owner_map`."""

    TRACKED = frozenset({
        ".config/lane-brief.yaml",
        ".config/scope-owners.txt",
        "renovate.json",
    })

    def test_comments_blank_lines_and_multi_scope_entries_pass(self) -> None:
        """Leading and interior `#` comments, empty lines and comma-joined scopes parse cleanly."""
        text = (
            "# leading comment one\n"
            "# leading comment two\n"
            "\n"
            ".config/lane-brief.yaml lanes\n"
            "# middle comment\n"
            "\n"
            "renovate.json renovate,deps\n"
        )
        owners, faults = parse_owners(text, self.TRACKED)
        self.assertEqual(faults, [])
        self.assertEqual(
            owners,
            {
                ".config/lane-brief.yaml": frozenset({"lanes"}),
                "renovate.json": frozenset({"renovate", "deps"}),
            },
        )

    def test_malformed_untracked_and_duplicate_lines_fault_with_line_number(self) -> None:
        """Two spaces, tab, uppercase scope, trailing comma, untracked path and duplicate path each fault."""
        cases: tuple[tuple[str, str, list[str]], ...] = (
            (
                "two_spaces",
                "# header\n\n.config/lane-brief.yaml  lanes\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml  lanes'"],
            ),
            (
                "tab",
                "# header\n\n.config/lane-brief.yaml\tlanes\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml\\tlanes'"],
            ),
            (
                "uppercase_scope",
                "# header\n\n.config/lane-brief.yaml laneS\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml laneS'"],
            ),
            (
                "trailing_comma",
                "# header\n\n.config/lane-brief.yaml lanes,\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml lanes,'"],
            ),
            (
                "untracked_path",
                "# header\n\nuntracked.txt lanes\n",
                ["line 3: untracked path untracked.txt"],
            ),
            (
                "duplicate_path",
                "# header\n\n.config/lane-brief.yaml lanes\n.config/lane-brief.yaml scopes\n",
                ["line 4: duplicate path .config/lane-brief.yaml"],
            ),
        )
        # bound: six negative owner-map cases.
        for label, text, expected in cases:
            with self.subTest(case=label):
                _, faults = parse_owners(text, self.TRACKED)
                self.assertEqual(faults, expected)

    def test_owner_line_bound_accepts_cap_and_rejects_above_cap(self) -> None:
        """An owner file of `MAX_OWNER_LINES` comment lines passes; one line more raises `ValueError`."""
        at_cap = "# c\n" * MAX_OWNER_LINES
        owners, faults = parse_owners(at_cap, self.TRACKED)
        self.assertEqual((owners, faults), ({}, []))
        with self.assertRaises(ValueError):
            parse_owners("# c\n" * (MAX_OWNER_LINES + 1), self.TRACKED)

    def test_parse_owner_map_requires_self_row_with_scopes(self) -> None:
        """`parse_owner_map` faults when the self row is absent or lacks `scopes`, and passes with `scopes,review`."""
        missing_self = ".config/lane-brief.yaml lanes\nrenovate.json renovate,deps\n"
        _, faults = parse_owner_map(missing_self, self.TRACKED)
        self.assertEqual(faults, ["missing self row .config/scope-owners.txt scopes"])

        wrong_scope = ".config/scope-owners.txt review\nrenovate.json renovate,deps\n"
        _, faults = parse_owner_map(wrong_scope, self.TRACKED)
        self.assertEqual(faults, ["missing self row .config/scope-owners.txt scopes"])

        multi_scope = ".config/scope-owners.txt scopes,review\nrenovate.json renovate,deps\n"
        owners, faults = parse_owner_map(multi_scope, self.TRACKED)
        self.assertEqual(faults, [])
        self.assertEqual(owners[".config/scope-owners.txt"], frozenset({"scopes", "review"}))


class SubjectAndPureCheckTests(unittest.TestCase):
    """Positive, negative and boundary tests for `subject_scopes`, `scope_faults`, `call_within` and AST/Git bounds."""

    def test_breaking_subjects_parse_and_malformed_subjects_return_empty_set(self) -> None:
        """`feat!: x` and `feat(a)!: x` match `SUBJECT_RE`; invalid or merge subjects return empty."""
        self.assertIsNotNone(SUBJECT_RE.fullmatch("feat!: x"))
        self.assertEqual(subject_scopes("feat!: x"), frozenset())
        self.assertIsNotNone(SUBJECT_RE.fullmatch("feat(a)!: x"))
        self.assertEqual(subject_scopes("feat(a)!: x"), frozenset({"a"}))
        self.assertEqual(subject_scopes("chore(lint,lanes): x"), frozenset({"lint", "lanes"}))
        rejected = (
            "feat(a b): x",
            "feat(): x",
            "Merge branch 'main'",
            "feat(a,): x",
            "feat(A): x",
            "feat(a): ",
        )
        # bound: six rejected subject forms.
        for subject in rejected:
            with self.subTest(subject=subject):
                self.assertIsNone(SUBJECT_RE.fullmatch(subject))
                self.assertEqual(subject_scopes(subject), frozenset())

    def test_scope_faults_sorts_and_deduplicates_paths_and_scopes(self) -> None:
        """Repeated changed paths emit one fault per path with sorted owner and seen scopes."""
        owners = {
            "renovate.json": frozenset({"renovate", "deps"}),
            ".coderabbit.yaml": frozenset({"review"}),
        }
        faults = scope_faults(
            owners,
            ["test(z-scope): a", "fix(a-scope): b", "feat!: c"],
            ["renovate.json", ".coderabbit.yaml", "renovate.json", "README.md"],
        )
        self.assertEqual(
            faults,
            [
                ".coderabbit.yaml: owner scopes review; scopes seen a-scope,z-scope",
                "renovate.json: owner scopes deps,renovate; scopes seen a-scope,z-scope",
            ],
        )

    def test_run_git_enforces_output_byte_cap(self) -> None:
        """`run_git` accepts output at `max_bytes` and raises `ValueError` at `max_bytes=16` or one byte tighter."""
        full = run_git(ROOT, "rev-parse", "HEAD", "--").stdout
        exact = run_git(ROOT, "rev-parse", "HEAD", "--", max_bytes=len(full)).stdout
        self.assertEqual(exact, full)
        with self.assertRaises(ValueError) as tight_ctx:
            run_git(ROOT, "rev-parse", "HEAD", "--", max_bytes=len(full) - 1)
        self.assertIn(f"exceeds {len(full) - 1} bytes", str(tight_ctx.exception))
        with self.assertRaises(ValueError) as small_ctx:
            run_git(ROOT, "rev-parse", "HEAD", "--", max_bytes=16)
        self.assertIn("exceeds 16 bytes", str(small_ctx.exception))

    def test_run_git_enforces_stderr_cap_and_kills_before_exit(self) -> None:
        """`run_git` enforces `MAX_STDERR_BYTES` and kills/reaps processes on cap overflow or deadline."""
        folder_path = make_temp_dir(self)
        patch_path = folder_path / "bad.patch"
        hunks: list[str] = []
        # bound: 2,500 invalid patch hunks (~127 KiB of git apply stderr).
        for index in range(2_500):
            name = f"missing_{index:04d}.txt"
            hunks.append(f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-a\n+b\n")
        write_lf_text(patch_path, "".join(hunks))
        with self.assertRaises(ValueError) as stderr_ctx:
            run_git(folder_path, "apply", "--check", str(patch_path))
        self.assertIn(f"stderr exceeds {MAX_STDERR_BYTES} bytes", str(stderr_ctx.exception))

        real_popen = subprocess.Popen
        spawned: list[subprocess.Popen[bytes]] = []
        scripts = [
            "import sys, time; sys.stdout.buffer.write(b'x' * 32); sys.stdout.flush(); time.sleep(5)",
            "import time; time.sleep(5)",
        ]

        def launch_script(_cmd: Sequence[str], **kwargs: object) -> subprocess.Popen[bytes]:
            """Spawn the next scripted Python child in place of `git` and record its handle."""
            child = real_popen([sys.executable, "-I", "-c", scripts[len(spawned)]], **kwargs)
            spawned.append(child)
            return child

        with mock.patch.object(subprocess, "Popen", side_effect=launch_script):
            with self.assertRaises(ValueError) as kill_ctx:
                run_git(ROOT, "log", max_bytes=16, timeout_s=0.5)
            with self.assertRaises(subprocess.TimeoutExpired):
                run_git(ROOT, "log", timeout_s=0.1)
        self.assertIn("exceeds 16 bytes", str(kill_ctx.exception))
        self.assertEqual(len(spawned), 2)
        # bound: two spawned child processes.
        for child in spawned:
            self.assertIsNotNone(child.returncode)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "a write that never finishes needs a POSIX named pipe")
    def test_call_within_fifo_write_past_deadline_raises_timeout_error(self) -> None:
        """`call_within` over a readerless FIFO write raises `TimeoutError` naming the label within `deadline_s`."""
        folder = make_temp_dir(self)
        pipe = folder / "blocked.fifo"
        call_within("mkfifo", os.mkfifo, pipe)
        with self.assertRaises(TimeoutError) as ctx:
            call_within("fifo write", pipe.write_text, "x\n", deadline_s=0.2, encoding="utf-8")
        self.assertIn("fifo write", str(ctx.exception))
        try:
            fd = call_within("unblock fifo", os.open, pipe, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            return
        call_within("close fifo", os.close, fd)

    def test_call_within_returns_result_and_reraises_oserror_unchanged(self) -> None:
        """`call_within` returns `fn`'s value and re-raises `fn`'s `OSError` instance unchanged."""
        self.assertEqual(
            call_within("format pair", lambda left, right, sep=":": f"{left}{sep}{right}", "k", "v", sep="="),
            "k=v",
        )
        boom = OSError(errno.EACCES, "blocked fixture path")

        def fail_os() -> None:
            """Raise the prebuilt `OSError` instance `boom`."""
            raise boom

        with self.assertRaises(OSError) as ctx:
            call_within("fail os", fail_os)
        self.assertIs(ctx.exception, boom)

    def test_filesystem_calls_use_call_within(self) -> None:
        """Every `FILESYSTEM_CALL_NAMES` reference in this module is the `fn` argument of `call_within`."""
        self.assertEqual(filesystem_call_faults(read_config(MODULE_PATH)), [])

    def test_filesystem_call_faults_allows_fn_reference_and_rejects_other_shapes(self) -> None:
        """`filesystem_call_faults` accepts `call_within(label, fn, ...)` and rejects non-allow-listed forms."""
        allowed = (
            "from test_renovate_preset import call_within\n"
            "def ok(p, s, d):\n"
            "    call_within('w', p.write_text, 'x')\n"
            "    call_within('c', fn=s.copyfile, src=p, dst=d)\n"
        )
        self.assertEqual(filesystem_call_faults(allowed), [])
        rejected = (
            "from os import mkfifo\n"
            "class Box:\n"
            "    def bad(self, p):\n"
            "        p.write_text('x')\n"
            "        call_within('r', int, p.read_text())\n"
            "        call_within('t', p.TemporaryDirectory())\n"
            "        call_within('l', lambda: open('x'))\n"
            "        alias = p.mkdir\n"
            "        return alias\n"
        )
        self.assertEqual(
            filesystem_call_faults(rejected),
            [
                "<module>:1: mkfifo",
                "Box.bad:4: write_text",
                "Box.bad:5: read_text",
                "Box.bad:6: TemporaryDirectory",
                "Box.bad:7: open",
                "Box.bad:8: mkdir",
            ],
        )


class TempRepositoryTests(unittest.TestCase):
    """Hermetic temporary Git repository tests for `collect_branch` and `live_scope_faults`."""

    def setUp(self) -> None:
        """Seed an isolated Git repository with `.config/scope-owners.txt` and owned files under `READ_DEADLINE_S`."""
        self.repo = make_temp_dir(self)
        self.git("init", "-q", "--template=")
        owners_dest = self.repo / OWNERS_REL_PATH
        make_dirs(owners_dest.parent)
        copy_file(OWNERS_PATH, owners_dest)
        seeded_paths = [OWNERS_REL_PATH.as_posix()]
        # bound: four additional seeded owned files in OWNED_SEED_FILES.
        for rel_path, content in OWNED_SEED_FILES:
            self.write_repo_file(rel_path, content)
            seeded_paths.append(rel_path)
        self.git("add", "--", *seeded_paths)
        self.git("commit", "-qm", "chore(scopes): seed owned files")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.owners, owner_faults = read_owners(self.repo)
        self.assertEqual(owner_faults, [])

    def git(self, *args: str) -> bytes:
        """Run Git in `self.repo` with test identity flags and isolated configuration."""
        return run_git(self.repo, *GIT_IDENTITY_ARGS, *args).stdout

    def write_repo_file(self, rel_path: str, content: str) -> None:
        """Make parent directories and write LF UTF-8 `content` to `rel_path` in `self.repo` under `READ_DEADLINE_S`."""
        target = self.repo / rel_path
        make_dirs(target.parent)
        write_lf_text(target, content)

    def commit_repo_file(self, rel_path: str, content: str, subject: str) -> None:
        """Write `content` to `rel_path`, stage it, and commit with `subject`."""
        self.write_repo_file(rel_path, content)
        self.git("add", "--", rel_path)
        self.git("commit", "-qm", subject)

    def rewrite_owner_entry(self, old_line: str, new_line: str) -> None:
        """Replace `old_line` with `new_line` in `self.repo`'s `.config/scope-owners.txt` under `READ_DEADLINE_S`."""
        owners_file = self.repo / OWNERS_REL_PATH
        current = read_config(owners_file)
        self.assertIn(old_line, current)
        write_lf_text(owners_file, current.replace(old_line, new_line, 1))

    def test_head_equal_to_base_and_missing_origin_main_boundary(self) -> None:
        """`HEAD` at `origin/main` yields zero faults; removing `origin/main` skips naming the ref."""
        self.assertEqual(live_scope_faults(self, self.repo), [])
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(unittest.SkipTest) as ctx:
            live_scope_faults(self, self.repo)
        self.assertIn("origin/main", str(ctx.exception))

    def test_wrong_scope_commit_on_lane_brief_faults(self) -> None:
        """Changing `.config/lane-brief.yaml` under `test(lint): x` reports one scope fault."""
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): x")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_matching_single_and_multi_scope_commits_pass(self) -> None:
        """`chore(lanes): x` and `chore(lint,lanes): x` each authorize `.config/lane-brief.yaml`."""
        # bound: two valid scoped commit subjects.
        for subject in ("chore(lanes): x", "chore(lint,lanes): x"):
            with self.subTest(subject=subject):
                self.git("checkout", "-q", "--detach", "origin/main")
                self.write_repo_file(".config/lane-brief.yaml", f"# {subject}\n")
                self.git("add", "--", ".config/lane-brief.yaml")
                self.git("commit", "-qm", subject)
                self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_unscoped_commit_on_owned_file_faults(self) -> None:
        """An unscoped `chore: x` commit grants nothing and faults with `scopes seen none`."""
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "chore: x")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen none"],
        )

    def test_renamed_owned_file_faults_naming_old_path(self) -> None:
        """Renaming `.config/lane-brief.yaml` under `test(lint)` without updating the map reports both faults."""
        self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): move lane brief")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [
                "head line 5: untracked path .config/lane-brief.yaml",
                ".config/lane-brief.yaml: owner scopes lanes; scopes seen lint",
            ],
        )

    def test_merge_commit_subject_grants_no_scope(self) -> None:
        """A `chore(lanes): sync` merge commit does not authorize a `test(lint)` owned-file edit."""
        self.git("checkout", "-qb", "side", "origin/main")
        self.write_repo_file("notes.txt", "side change\n")
        self.git("add", "--", "notes.txt")
        self.git("commit", "-qm", "docs: side note")
        self.git("checkout", "-qb", "work", "origin/main")
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): edit brief")
        self.git("merge", "--no-ff", "-qm", "chore(lanes): sync", "side")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_merged_side_branch_commit_grants_no_scope(self) -> None:
        """A `chore(lanes)` commit on a merged side branch does not authorize a first-parent `fix(lint)` edit."""
        self.git("checkout", "-qb", "side", "origin/main")
        self.commit_repo_file("side-only.txt", "side change\n", "chore(lanes): side touch")
        self.git("checkout", "-qb", "work", "origin/main")
        self.git("merge", "--no-ff", "-qm", "chore: merge side", "side")
        self.commit_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n", "fix(lint): edit brief")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_reverted_owned_change_produces_no_fault_in_net_diff(self) -> None:
        """A later commit restoring the owned file leaves zero net diff on it and zero faults."""
        original = read_config(self.repo / ".config" / "lane-brief.yaml")
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.write_repo_file("notes.txt", "kept change\n")
        self.git("add", "--", ".config/lane-brief.yaml", "notes.txt")
        self.git("commit", "-qm", "test(lint): touch brief and notes")
        self.write_repo_file(".config/lane-brief.yaml", original)
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "chore(lint): leave the lane brief guard to its own PR")
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_dropping_or_weakening_merge_base_owner_entry_still_faults(self) -> None:
        """Removing or weakening `.config/lane-brief.yaml` in `HEAD`'s map still faults against `merge base`."""
        with self.subTest(case="drop_entry_after_rename"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
            self.rewrite_owner_entry(".config/lane-brief.yaml lanes\n", "")
            self.git("add", "--", ".config/scope-owners.txt")
            self.git("commit", "-qm", "chore(scopes): drop lane-brief owner")
            self.assertEqual(
                live_scope_faults(self, self.repo),
                [".config/lane-brief.yaml: owner scopes lanes; scopes seen scopes"],
            )

        with self.subTest(case="weaken_entry_to_lint"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.rewrite_owner_entry(".config/lane-brief.yaml lanes\n", ".config/lane-brief.yaml lint\n")
            self.git("add", "--", ".config/scope-owners.txt")
            self.git("commit", "-qm", "chore(scopes): weaken lane-brief owner")
            self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
            self.git("add", "--", ".config/lane-brief.yaml")
            self.git("commit", "-qm", "fix(lint): edit brief")
            self.assertEqual(
                live_scope_faults(self, self.repo),
                [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint,scopes"],
            )

    def test_owner_map_absent_at_merge_base_passes_when_added_under_scopes(self) -> None:
        """Adding `.config/scope-owners.txt` under `test(scopes)` when absent at `merge base` reports no fault."""
        self.git("rm", "-q", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore: baseline before scope owners")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        copy_file(OWNERS_PATH, self.repo / OWNERS_REL_PATH)
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "test(scopes): add scope owners")
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_renamed_owned_file_with_stale_head_map_faults_until_map_updates(self) -> None:
        """Renaming under `chore(lanes)` faults on the stale head map until a `chore(scopes)` commit updates it."""
        self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
        self.git("commit", "-qm", "chore(lanes): rename lane brief")
        expected_fault = ["head line 5: untracked path .config/lane-brief.yaml"]
        self.assertEqual(live_scope_faults(self, self.repo), expected_fault)

        live_case = LiveRepositoryTests("test_live_worktree_branch_has_no_scope_faults")
        live_case.root = self.repo
        with self.assertRaises(AssertionError) as ctx:
            live_case.test_live_worktree_branch_has_no_scope_faults()
        self.assertIn(expected_fault[0], str(ctx.exception))

        self.rewrite_owner_entry(
            ".config/lane-brief.yaml lanes\n",
            ".config/moved-lane-brief.yaml lanes\n",
        )
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(scopes): follow lane brief rename")
        self.assertEqual(live_scope_faults(self, self.repo), [])
        live_case.test_live_worktree_branch_has_no_scope_faults()

    def test_committed_head_and_revision_oid_filenames_succeed(self) -> None:
        """Committed files named `HEAD` and `<base_oid>` do not collide with Git revision arguments."""
        self.commit_repo_file("HEAD", "not a revision\n", "docs: add file named HEAD")
        base, head, subjects, paths = collect_branch(self.repo)
        self.assertEqual(subjects, ["docs: add file named HEAD"])
        self.assertEqual(paths, ["HEAD"])
        self.assertNotEqual(base, head)
        self.assertEqual(live_scope_faults(self, self.repo), [])

        self.commit_repo_file(base, "oid-named file\n", "docs: add file named after merge-base oid")
        _, _, _, both_paths = collect_branch(self.repo)
        self.assertEqual(sorted(both_paths), sorted(["HEAD", base]))
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_non_utf8_filename_round_trips_through_fsdecode(self) -> None:
        """A committed filename containing raw byte `0xff` decodes via `os.fsdecode` without raising."""
        raw_name = b"non-utf8-\xff.txt"
        try:
            decoded_name = os.fsdecode(raw_name)
            if os.fsencode(decoded_name) != raw_name:
                self.skipTest("filesystem encoding does not round-trip raw byte 0xff")
            call_within("write non-utf8 path", (self.repo / decoded_name).write_bytes, b"payload\n")
        except (OSError, UnicodeError, ValueError) as error:
            self.skipTest(f"filesystem refuses non-UTF-8 filename: {error}")
        self.git("add", "--", decoded_name)
        self.git("commit", "-qm", "docs: add non-utf8 path")
        _, _, subjects, paths = collect_branch(self.repo)
        self.assertEqual(subjects, ["docs: add non-utf8 path"])
        self.assertEqual(paths, [decoded_name])
        self.assertIn(decoded_name, tracked_paths(self.repo))
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_collect_branch_respects_explicit_pinned_head_ref(self) -> None:
        """Passing `head_ref` set to the branch's first commit ignores `HEAD`'s later commits and edits."""
        self.commit_repo_file("first.txt", "first\n", "docs: first branch commit")
        first_oid = resolve_commit(self.repo, "HEAD")
        self.commit_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n", "fix(lint): second commit on HEAD")

        base, head, subjects, paths = collect_branch(self.repo, head_ref=first_oid)
        self.assertEqual(base, resolve_commit(self.repo, "origin/main"))
        self.assertEqual(head, first_oid)
        self.assertEqual(subjects, ["docs: first branch commit"])
        self.assertEqual(paths, ["first.txt"])
        self.assertEqual(live_scope_faults(self, self.repo, head_ref=first_oid), [])
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_dropping_non_scopes_owner_row_under_other_scope_faults_on_map(self) -> None:
        """Dropping `renovate.json renovate,deps` under `chore(lanes)` faults on `.config/scope-owners.txt`."""
        self.rewrite_owner_entry("renovate.json renovate,deps\n", "")
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(lanes): drop renovate owner")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/scope-owners.txt: owner scopes scopes; scopes seen lanes"],
        )

    def test_dropping_self_row_under_scopes_commit_faults_on_head_self_row(self) -> None:
        """Dropping `.config/scope-owners.txt scopes` under `chore(scopes)` reports the head self-row fault."""
        self.rewrite_owner_entry(".config/scope-owners.txt scopes\n", "")
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(scopes): drop self row")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            ["head missing self row .config/scope-owners.txt scopes"],
        )


if __name__ == "__main__":
    unittest.main()

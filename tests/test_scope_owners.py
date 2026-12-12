# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check that owned policy files change only under commits carrying an owner scope.

Validates the working-tree `.config/scope-owners.txt` against `git ls-files -z`, `.gitattributes`
LF rules and the required `.config/scope-owners.txt` self row with `scopes` among its scopes,
parses Conventional Commit subjects `type(scope[,scope...])[!]: text` with `fullmatch`, resolves
`refs/remotes/origin/main` and `HEAD` once and peels those OIDs to commits (skipping when a ref is
absent and raising `CalledProcessError` when a present or dangling symbolic ref, including an
unborn `HEAD`, fails to peel to a commit), collects first-parent non-merge UTF-8 subjects
(`git log --first-parent --no-merges --no-notes --encoding=UTF-8 --format=%s`), `os.fsdecode`
`--no-renames` diff paths and `git diff -M --name-status -z` rename pairs from their
`git merge-base` to the pinned `HEAD` commit (ending every revision list with `--`), checks changed
paths against `.config/scope-owners.txt` blobs at both `merge base` (empty when absent) and `head`
validated against `git ls-tree -r -z` and the self-row rule (faulting when a `merge base` map is
removed at `head` while allowing an absent `merge base` map to be added), requires a `head` owner
row for rename destinations of `merge base` owned paths and a `scopes` commit when a `merge base`
row is dropped or changes scopes at `head`, reports owner-map and scope faults together, streams
Git pipes under byte and time bounds, runs every direct filesystem call (including `close`) in this
module and `tests/test_renovate_preset.py` through `call_within` or symlink-refusing `read_config`
under `READ_DEADLINE_S` and `MAX_LIVE_WORKERS` (checked on both ASTs), and replays PR 41 fixtures
against `tests/fixtures/scope_owners/owners-snapshot.txt` and isolated temporary Git repositories.
`ScopeCheckDocumentationTests` checks the CONTRIBUTING.md sentence about where the branch check runs.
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
import threading
import time
import unittest
from collections.abc import Mapping, Sequence, Set as AbstractSet
from fnmatch import fnmatchcase
from typing import BinaryIO
from unittest import mock

import test_renovate_preset
from test_renovate_preset import READ_DEADLINE_S, call_within, make_temp_dir, read_config

if not pathlib.Path(__file__).is_absolute():
    raise ImportError(f"expected absolute __file__, got {__file__!r}")
ROOT = pathlib.Path(__file__).absolute().parent.parent
MODULE_PATH = ROOT / "tests" / "test_scope_owners.py"
PRESET_MODULE_PATH = ROOT / "tests" / "test_renovate_preset.py"
OWNERS_REL_PATH = pathlib.PurePosixPath(".config/scope-owners.txt")
OWNERS_PATH = ROOT / OWNERS_REL_PATH
SELF_OWNER_SCOPE = "scopes"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "scope_owners"
OWNERS_SNAPSHOT_PATH = FIXTURES_DIR / "owners-snapshot.txt"
DEFAULT_BASE_REF = "refs/remotes/origin/main"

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
    "close",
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
    "resolve",
    "realpath",
    "readlink",
    "exists",
    "is_file",
    "is_dir",
    "stat",
    "lstat",
    "iterdir",
    "glob",
    "rglob",
    "listdir",
    "scandir",
    "walk",
    "rename",
    "replace",
    "rmdir",
    "touch",
    "symlink_to",
    "samefile",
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
SINGLE_STATUS_RE = re.compile(r"[ADMTUX](?:[0-9]{1,3})?")
PAIR_STATUS_RE = re.compile(r"[RC](?:[0-9]{1,3})?")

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

SEED_OWNER_SCOPES: Mapping[str, str] = {
    ".config/lane-brief.yaml": "lanes",
    "renovate.json": "renovate,deps",
    ".coderabbit.yaml": "review",
    ".github/pull_request_template.md": "pr-body",
}


def seed_owner_map_text() -> str:
    """Build the fixed `.config/scope-owners.txt` text for `TempRepositoryTests` from `OWNED_SEED_FILES`."""
    first_path, _ = OWNED_SEED_FILES[0]
    # REUSE-IgnoreStart: the seed map's own SPDX header lines are data, not this file's licence.
    rows = [
        "# SPDX-FileCopyrightText: 2026 Lusoris",
        "# SPDX-License-Identifier: EUPL-1.2",
        # REUSE-IgnoreEnd
        "#",
        "# Fixed scope-owner map for hermetic TempRepositoryTests.",
        f"{first_path} {SEED_OWNER_SCOPES[first_path]}",
        f"{OWNERS_REL_PATH.as_posix()} {SELF_OWNER_SCOPE}",
    ]
    # bound: remaining three seeded owned files in OWNED_SEED_FILES.
    for rel_path, _ in OWNED_SEED_FILES[1:]:
        rows.append(f"{rel_path} {SEED_OWNER_SCOPES[rel_path]}")
    return "\n".join(rows) + "\n"


class MissingRefError(Exception):
    """Raised when a comparison ref (`base_ref` or `head_ref`) is absent from the repository."""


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


def _close_idle_streams(
    threads: Sequence[threading.Thread],
    streams: Sequence[BinaryIO],
) -> BaseException | None:
    """Close `streams` whose reader `threads` are unstarted or finished via `call_within`, returning the first error."""
    first_error: BaseException | None = None
    # bound: two pipe streams (stdout and stderr).
    for thread, stream in zip(threads, streams, strict=True):
        if thread.ident is None or not thread.is_alive():
            try:
                call_within("close git pipe", stream.close)
            except BaseException as error:
                if first_error is None:
                    first_error = error
    return first_error


def _terminate_and_wait(
    proc: subprocess.Popen[bytes],
    threads: Sequence[threading.Thread],
    streams: Sequence[BinaryIO],
) -> None:
    """Kill `proc` if running, wait for it, join started `threads`, and close idle `streams` via `call_within`.

    Attempts every idle stream close; suppresses close failures when an error is already
    propagating (from `kill`/`wait`, `thread.join`, or an active caller `except` block) and
    otherwise raises the first close failure.
    """
    prior_error: BaseException | None = sys.exc_info()[1]
    try:
        if proc.returncode is None:
            proc.kill()
            proc.wait(timeout=REAP_TIMEOUT_S)
    except BaseException as error:
        prior_error = error
        raise
    finally:
        join_error: BaseException | None = None
        # bound: two reader threads (stdout and stderr).
        for thread in threads:
            if thread.ident is not None:
                try:
                    thread.join(timeout=REAP_TIMEOUT_S)
                except BaseException as error:
                    if join_error is None:
                        join_error = error
        close_error = _close_idle_streams(threads, streams)
        if prior_error is None and join_error is not None:
            raise join_error
        if prior_error is None and close_error is not None:
            raise close_error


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
    call_within(
        f"mkdir {path.name}", path.mkdir, fn_kwargs={"parents": True, "exist_ok": True},
    )


def write_lf_text(
    path: pathlib.Path, content: str, deadline_s: float = READ_DEADLINE_S,
) -> None:
    """Write UTF-8 `content` with LF newlines to `path` within `deadline_s` seconds."""
    call_within(
        f"write {path.name}",
        path.write_text,
        content,
        deadline_s=deadline_s,
        fn_kwargs={"encoding": "utf-8", "newline": "\n"},
    )


def copy_file(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Copy `src` to `dst` via `shutil.copyfile` within `READ_DEADLINE_S` seconds."""
    call_within(f"copy {src.name}", shutil.copyfile, src, dst)


CALL_WITHIN_KEYWORDS = frozenset({"deadline_s", "fn_kwargs"})


def _extract_keyword_fn(keywords: Sequence[ast.keyword]) -> ast.AST | None:
    """Return `fn=` when `keywords` sets `fn` once and uses only `fn`, `deadline_s` and `fn_kwargs`."""
    found: ast.AST | None = None
    # bound: keywords of one Call node, bounded by MAX_AST_NODES.
    for kw in keywords:
        if kw.arg == "fn":
            if found is not None:
                return None
            found = kw.value
        elif kw.arg not in CALL_WITHIN_KEYWORDS:
            return None
    return found


def _allowed_call_within_fn(call: ast.Call) -> ast.AST | None:
    """Return the `fn` reference node when `call` matches `call_within(label, fn, ...)` or `fn=`."""
    if not (isinstance(call.func, ast.Name) and call.func.id == "call_within"):
        return None
    if not call.args or isinstance(call.args[0], ast.Starred):
        return None
    candidate: ast.AST | None = None
    if len(call.args) >= 2 and not isinstance(call.args[1], ast.Starred):
        # bound: keywords of one Call node, bounded by MAX_AST_NODES.
        valid_kws = all(kw.arg in CALL_WITHIN_KEYWORDS for kw in call.keywords)
        candidate = call.args[1] if valid_kws else None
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


def _is_provider_bounded_open(node: ast.AST, scope: str, defines_call_within: bool) -> bool:
    """Return True for `os.open`, `os.lstat` or `os.close` inside `test_renovate_preset._read_bounded_bytes`."""
    return (
        defines_call_within
        and scope == "_read_bounded_bytes"
        and isinstance(node, ast.Attribute)
        and node.attr in {"open", "lstat", "close"}
    )


def _is_unguarded_provider_worker(
    node: ast.AST, allowed_fn_ids: AbstractSet[int], defines_call_within: bool,
) -> bool:
    """Return True when `_read_bounded_bytes` is loaded outside `allowed_fn_ids`."""
    return (
        defines_call_within
        and isinstance(node, ast.Name)
        and node.id == "_read_bounded_bytes"
        and isinstance(node.ctx, ast.Load)
        and id(node) not in allowed_fn_ids
    )


def _filesystem_node_faults(
    node: ast.AST,
    scope: str,
    allowed_fn_ids: AbstractSet[int],
    *,
    defines_call_within: bool = False,
) -> list[str]:
    """Return `<scope>:<line>: <name>` faults when `node` uses `FILESYSTEM_CALL_NAMES` outside `allowed_fn_ids`."""
    if isinstance(node, ast.Name) and node.id == "call_within" and not isinstance(node.ctx, ast.Load):
        return [f"{scope}:{node.lineno}: rebinding call_within"]
    if _is_unguarded_provider_worker(node, allowed_fn_ids, defines_call_within):
        return [f"{scope}:{node.lineno}: _read_bounded_bytes"]
    if _is_provider_bounded_open(node, scope, defines_call_within):
        return []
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


def _enter_ast_scope(
    node: ast.AST, scope: str, defines_call_within: bool, seen_defs: int,
) -> tuple[str, int, list[str]]:
    """Return `(child_scope, seen_defs, faults)` on entering `node` under `scope`."""
    if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return scope, seen_defs, []
    child_scope = node.name if scope == "<module>" else f"{scope}.{node.name}"
    if node.name != "call_within":
        return child_scope, seen_defs, []
    if defines_call_within and seen_defs == 0 and scope == "<module>" and isinstance(node, ast.FunctionDef):
        return child_scope, seen_defs + 1, []
    return child_scope, seen_defs, [f"{scope}:{node.lineno}: redefining call_within"]


def filesystem_call_faults(source: str, *, defines_call_within: bool = False) -> list[str]:
    """Parse `source` and list `<qualname>:<line>: <name>` uses of `FILESYSTEM_CALL_NAMES` outside `call_within`.

    When `defines_call_within` is True (for `test_renovate_preset`), allows one top-level
    `def call_within` and `os.open`, `os.lstat` and `os.close` inside `_read_bounded_bytes`
    while requiring every `_read_bounded_bytes` load to pass as `call_within`'s `fn` argument.
    """
    tree = ast.parse(source)
    allowed_fn_ids: set[int] = set()
    faults: list[str] = []
    stack: list[tuple[str, ast.AST]] = [("<module>", tree)]
    visited = 0
    call_within_defs = 0
    # bound: at most MAX_AST_NODES + 1 AST nodes before raising ValueError.
    for _ in range(MAX_AST_NODES + 1):
        if not stack:
            return faults
        visited += 1
        if visited > MAX_AST_NODES:
            raise ValueError(f"AST exceeds {MAX_AST_NODES} nodes")
        scope, node = stack.pop()
        child_scope, call_within_defs, def_faults = _enter_ast_scope(
            node, scope, defines_call_within, call_within_defs,
        )
        faults.extend(def_faults)
        if isinstance(node, ast.Call):
            fn_node = _allowed_call_within_fn(node)
            if fn_node is not None:
                allowed_fn_ids.add(id(fn_node))
        faults.extend(
            _filesystem_node_faults(
                node, scope, allowed_fn_ids, defines_call_within=defines_call_within,
            )
        )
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
    """Read non-symlink `.config/scope-owners.txt` under `root` via `read_config` and validate entries and self row."""
    return parse_owner_map(read_config(root / OWNERS_REL_PATH), tracked_paths(root))


def read_snapshot_owners(
    path: pathlib.Path = OWNERS_SNAPSHOT_PATH,
) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Read non-symlink `path` via `read_config` and validate its rows and self row against its own row paths."""
    text = read_config(path)
    lines = split_lf_lines(text, MAX_OWNER_LINES, "scope-owners")
    # bound: at most MAX_OWNER_LINES lines in snapshot owner map.
    row_paths = frozenset(
        match.group("path")
        for line in lines
        if line and not (line.startswith("#") and "\r" not in line)
        and (match := OWNER_ENTRY_RE.fullmatch(line)) is not None
    )
    return parse_owner_map(text, row_paths)


def read_commit_owners(
    cwd: pathlib.Path, commit: str, label: str,
) -> tuple[dict[str, frozenset[str]], list[str], bool]:
    """Read `.config/scope-owners.txt` at `commit` against its tree, returning `(owners, faults, present)`.

    Returns `({}, [], False)` when `.config/scope-owners.txt` is absent in `commit` and
    `(owners, faults, True)` when tracked, prefixing any `parse_owner_map` fault with
    `<label> `.
    """
    oid = _require_oid(commit, "commit")
    tracked = commit_tracked_paths(cwd, oid)
    owners_rel = OWNERS_REL_PATH.as_posix()
    if owners_rel not in tracked:
        return {}, [], False
    text = run_git(cwd, "show", f"{oid}:{owners_rel}", "--").stdout.decode("utf-8")
    owners, faults = parse_owner_map(text, tracked, label=label)
    return owners, faults, True


def owner_map_removal_faults(base_present: bool, head_present: bool) -> list[str]:
    """Fault `.config/scope-owners.txt: owner map removed at head` when tracked at `merge base` and absent at `head`."""
    if base_present and not head_present:
        return [f"{OWNERS_REL_PATH.as_posix()}: owner map removed at head"]
    return []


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
    """Resolve `ref` once and peel its first lookup's OID to a commit, raising `MissingRefError` or `CalledProcessError`.

    Probes `ref` with `git rev-parse --verify --quiet <ref> --`; on rc 1 with empty stderr,
    runs `git symbolic-ref --quiet <ref> --` so an absent ref (rc 1, empty stderr) raises
    `MissingRefError` while a dangling symbolic ref or unborn `HEAD` (rc 0) or other failure
    raises `CalledProcessError`. Peels `<first_oid>^{commit}` so `ref` is not resolved twice.
    """
    probe = run_git(cwd, "rev-parse", "--verify", "--quiet", ref, "--", check=False)
    if probe.returncode == 1 and not probe.stderr:
        symref = run_git(cwd, "symbolic-ref", "--quiet", ref, "--", check=False)
        if symref.returncode == 1 and not symref.stderr:
            raise MissingRefError(f"missing Git ref {ref}")
        raise subprocess.CalledProcessError(
            probe.returncode, probe.args, probe.stdout, symref.stdout or symref.stderr,
        )
    if probe.returncode != 0:
        raise subprocess.CalledProcessError(
            probe.returncode, probe.args, probe.stdout, probe.stderr,
        )
    oid = _require_oid(probe.stdout.decode("utf-8").strip(), "rev-parse")
    peeled = run_git(cwd, "rev-parse", "--verify", "--quiet", f"{oid}^{{commit}}", "--")
    return _require_oid(peeled.stdout.decode("utf-8").strip(), "rev-parse")


def _consume_name_status_record(
    fields: Sequence[str], index: int,
) -> tuple[int, tuple[str, str] | None]:
    """Consume one `--name-status -z` record at `index`, returning `(next_index, rename_pair)`."""
    status = fields[index]
    if SINGLE_STATUS_RE.fullmatch(status) is not None:
        if index + 1 >= len(fields):
            raise ValueError(f"truncated git diff --name-status record {status!r}")
        return index + 2, None
    if PAIR_STATUS_RE.fullmatch(status) is not None:
        if index + 2 >= len(fields):
            raise ValueError(f"truncated git diff --name-status pair {status!r}")
        pair = (fields[index + 1], fields[index + 2]) if status.startswith("R") else None
        return index + 3, pair
    raise ValueError(f"unexpected git diff --name-status token {status!r}")


def parse_rename_pairs(raw: str) -> list[tuple[str, str]]:
    """Parse `git diff -M --name-status -z` text into `(old_path, new_path)` rename pairs.

    Accepts at most `MAX_DIFF_PATHS` status records and raises `ValueError` on unknown
    status tokens, truncated records, or above `MAX_DIFF_PATHS` records.
    """
    fields = split_nul_records(raw, MAX_DIFF_PATHS * 3, "git diff --name-status")
    pairs: list[tuple[str, str]] = []
    index = 0
    records = 0
    # bound: each iteration consumes >= 2 fields out of <= MAX_DIFF_PATHS * 3 fields.
    for _ in range(MAX_DIFF_PATHS + 1):
        if index >= len(fields):
            return pairs
        records += 1
        if records > MAX_DIFF_PATHS:
            raise ValueError(f"git diff --name-status exceeds {MAX_DIFF_PATHS} records")
        index, pair = _consume_name_status_record(fields, index)
        if pair is not None:
            pairs.append(pair)
    raise ValueError(f"git diff --name-status exceeds {MAX_DIFF_PATHS} records")


def collect_renames(cwd: pathlib.Path, base: str, head: str) -> list[tuple[str, str]]:
    """Return `(old_path, new_path)` pairs detected by `git diff -M --name-status -z` from `base` to `head`."""
    base_oid = _require_oid(base, "base")
    head_oid = _require_oid(head, "head")
    raw = os.fsdecode(
        run_git(cwd, "diff", "-M", "--name-status", "-z", base_oid, head_oid, "--").stdout,
    )
    return parse_rename_pairs(raw)


def rename_destination_faults(
    base_owners: Mapping[str, AbstractSet[str]],
    head_owners: Mapping[str, AbstractSet[str]],
    renames: Sequence[tuple[str, str]],
) -> list[str]:
    """Require a `head_owners` row for every destination renamed from a `base_owners` path.

    Git's rename detection (`git diff -M`) decides what counts as a rename; raises
    `ValueError` above `MAX_DIFF_PATHS` pairs.
    """
    if len(renames) > MAX_DIFF_PATHS:
        raise ValueError(f"renames exceed {MAX_DIFF_PATHS} entries")
    faults: set[str] = set()
    # bound: at most MAX_DIFF_PATHS rename pairs.
    for old_path, new_path in renames:
        if old_path in base_owners and new_path not in head_owners:
            faults.add(f"{new_path}: renamed from {old_path}; no owner row at head")
    return sorted(faults)


def owner_row_change_faults(
    base_owners: Mapping[str, AbstractSet[str]],
    head_owners: Mapping[str, AbstractSet[str]],
    subjects: Sequence[str],
) -> list[str]:
    """Require `scopes` in `subjects` when a `base_owners` row is dropped or changed in `head_owners`.

    Added rows in `head_owners` keep the self row's scopes rule and are not faulted here.
    Raises `ValueError` above `MAX_SUBJECTS` subjects or `MAX_OWNER_LINES` `base_owners` rows.
    """
    if len(subjects) > MAX_SUBJECTS:
        raise ValueError(f"subjects exceed {MAX_SUBJECTS} entries")
    if len(base_owners) > MAX_OWNER_LINES:
        raise ValueError(f"base_owners exceed {MAX_OWNER_LINES} entries")
    seen: set[str] = set()
    # bound: at most MAX_SUBJECTS commit subjects.
    for subject in subjects:
        seen.update(subject_scopes(subject))
    if SELF_OWNER_SCOPE in seen:
        return []
    seen_text = ",".join(sorted(seen)) if seen else "none"
    # bound: at most MAX_OWNER_LINES merge-base owner rows.
    changed = sorted(
        path for path, scopes in base_owners.items() if head_owners.get(path) != scopes
    )
    # bound: at most MAX_OWNER_LINES changed merge-base owner rows.
    return [f"{path}: owner row dropped or changed; scopes seen {seen_text}" for path in changed]


def collect_branch(
    cwd: pathlib.Path,
    base_ref: str = DEFAULT_BASE_REF,
    head_ref: str = "HEAD",
) -> tuple[str, str, list[str], list[str]]:
    """Resolve `base_ref` (`refs/remotes/origin/main` by default) and `head_ref` once into `(base, head, subjects, paths)`.

    Pins both commit OIDs, computes `base` with `git merge-base`, reads `--first-parent --no-merges`
    `--no-notes --encoding=UTF-8` subjects over `base..head` and `os.fsdecode` `--no-renames` diff
    paths from `base` to `head`, ending every revision list with `--`. Raises `MissingRefError` when
    `base_ref` or `head_ref` is absent, `CalledProcessError` when a present or dangling symbolic ref
    (including an unborn `HEAD`) fails to peel to a commit or another Git command fails, and
    `ValueError` on malformed or oversized output.
    """
    base_oid = resolve_commit(cwd, base_ref)
    head = resolve_commit(cwd, head_ref)
    base_raw = run_git(cwd, "merge-base", base_oid, head, "--").stdout.decode("utf-8").strip()
    base = _require_oid(base_raw, "merge-base")
    log_text = run_git(
        cwd,
        "log",
        "--first-parent",
        "--no-merges",
        "--no-notes",
        "--encoding=UTF-8",
        "--format=%s",
        f"{base}..{head}",
        "--",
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
    """Return owner-map faults and sorted removal, scope, rename-destination and row-change faults across `merge base` and `head`.

    Defaults `base_ref` to `refs/remotes/origin/main`, reads and validates both commit maps
    (including the self row when present) from their pinned commit OIDs (treating an absent map
    as empty), faults `.config/scope-owners.txt: owner map removed at head` when tracked at
    `merge base` and absent at `head` (allowing a map absent at `merge base` to be added), checks
    `--no-renames` paths against both maps, requires a `head` owner row when `git diff -M` renames
    a `merge base` owned path, requires a `scopes` commit when a `merge base` row is dropped or
    changes scopes at `head`, skips `case` when `base_ref` or `head_ref` is absent, and propagates
    `CalledProcessError` on broken or dangling refs (including an unborn `HEAD`).
    """
    try:
        base, head, subjects, paths = collect_branch(cwd, base_ref=base_ref, head_ref=head_ref)
    except MissingRefError as error:
        case.skipTest(str(error))
    renames = collect_renames(cwd, base, head)
    base_owners, base_faults, base_present = read_commit_owners(cwd, base, "merge base")
    head_owners, head_faults, head_present = read_commit_owners(cwd, head, "head")
    violated = sorted(
        set(owner_map_removal_faults(base_present, head_present))
        | set(scope_faults(base_owners, subjects, paths))
        | set(scope_faults(head_owners, subjects, paths))
        | set(rename_destination_faults(base_owners, head_owners, renames))
        | set(owner_row_change_faults(base_owners, head_owners, subjects))
    )
    return [*base_faults, *head_faults, *violated]


def read_fixture(path: pathlib.Path) -> tuple[list[str], list[str]]:
    """Read a non-symlink `subject:` / `path:` plain-text replay fixture via `read_config` into `(subjects, paths)`.

    Raises `ValueError` on symlinks, malformed lines, missing `subject:` or `path:` entries,
    or above `MAX_FIXTURE_LINES` lines.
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
    """Verify `.gitattributes` LF rules, worktree owner map, and live branch maps against `refs/remotes/origin/main`."""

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
        """`.gitattributes` pins `eol: lf` on `.config/scope-owners.txt`, `owners-snapshot.txt` and replay fixtures."""
        rel_paths = (
            OWNERS_REL_PATH.as_posix(),
            "tests/fixtures/scope_owners/owners-snapshot.txt",
            "tests/fixtures/scope_owners/pr41-red-head.txt",
            "tests/fixtures/scope_owners/pr41-final-head.txt",
        )
        # bound: four LF-pinned text paths.
        for rel_path in rel_paths:
            with self.subTest(path=rel_path):
                out = run_git(ROOT, "check-attr", "eol", "--", rel_path).stdout.decode("utf-8")
                self.assertEqual(out, f"{rel_path}: eol: lf\n")


SCOPE_CHECK_CLAIMS = "runs in `make verify-all` (the `test` target), not in the pull-request workflows"
DISCOVERY_COMMAND_RE = re.compile(
    r"""(?:[\w./-]*/)?python(?:3(?:\.\d+)?)?[ \t]+(?:-[\w-]+[ \t]+)*-m[ \t]*['"]?unittest['"]?"""
    r"""(?:[ \t]+-[\w-]+)*[ \t]+['"]?discover['"]?(?:[ \t]+(.*))?""",
)


def scope_check_doc_faults(text: str) -> list[str]:
    """Require both execution claims together in CONTRIBUTING.md, regardless of line wrapping."""
    if SCOPE_CHECK_CLAIMS in " ".join(text.split()):
        return []
    return [f"CONTRIBUTING.md: missing branch scope check statement that it {SCOPE_CHECK_CLAIMS}"]


def discovery_options(command: str) -> tuple[str, str] | None:
    """Return the start directory and filename pattern from a literal Python unittest discovery command."""
    match = DISCOVERY_COMMAND_RE.fullmatch(command)
    if match is None:
        return None
    args = (match[1] or "").split()
    options = {"start": ".", "pattern": "test*.py"}
    names = {"-s": "start", "--start-directory": "start", "-p": "pattern", "--pattern": "pattern"}
    # bound: two optional positional arguments for the start and pattern, before named options.
    for name, arg in zip(("start", "pattern"), args):
        if arg.startswith("-"):
            break
        options[name] = arg.strip("'\"")
    # bound: at most len(args) tokens in the discovery command.
    for index, arg in enumerate(args):
        flag, equals, value = arg.partition("=")
        if flag in names and (equals or index + 1 < len(args)):
            options[names[flag]] = (value if equals else args[index + 1]).strip("'\"")
    return options["start"].removeprefix("./").rstrip("/") or ".", options["pattern"]


def scope_check_makefile_faults(text: str) -> list[str]:
    """Require verify-all to depend on test and that target's recipe to discover tests/test_*.py."""
    target = ""
    has_test_dependency = False
    has_discovery = False
    lines = " ".join(text.split("\\\n")).splitlines()
    # bound: at most len(lines) Makefile lines.
    for line in lines:
        statement = line.partition("#")[0].strip()
        if line.startswith("\t"):
            if target == "test" and discovery_options(statement.lstrip("@+-")) == ("tests", "test_*.py"):
                has_discovery = True
        elif statement:
            name, colon, prerequisites = statement.partition(":")
            target = name.strip() if colon and not prerequisites.startswith("=") else ""
            if target == "verify-all" and "test" in prerequisites.split():
                has_test_dependency = True
    faults = []
    if not has_test_dependency:
        faults.append("Makefile: verify-all must depend on test")
    if not has_discovery:
        faults.append("Makefile: test recipe must run unittest discovery over tests with pattern test_*.py")
    return faults


def scope_check_workflow_faults(workflows: Mapping[str, str]) -> list[str]:
    """Report workflows naming the scope check, invoking its Makefile targets, or discovering its tests."""
    faults = []
    # bound: at most len(workflows) tracked workflow files.
    for path, text in workflows.items():
        if "test_scope_owners" in text:
            faults.append(f"{path}: names test_scope_owners")
            continue
        lines = " ".join(text.split("\\\n")).splitlines()
        # bound: at most len(lines) lines in this workflow file.
        for line in lines:
            command = line.strip().removeprefix("- ").removeprefix("run:").strip()
            if command[:1] in ("'", '"') and command[-1:] == command[:1]:
                command = command[1:-1]
            command = command.partition(" #")[0].strip()
            words = command.split()
            if words and words[0] in ("make", "gmake") and {"test", "verify-all"}.intersection(words[1:]):
                faults.append(f"{path}: invokes a Makefile target that runs the scope check")
                break
            options = discovery_options(command)
            if options and options[0] in (".", "tests") and fnmatchcase(MODULE_PATH.name, options[1]):
                faults.append(f"{path}: runs repository test discovery that includes {MODULE_PATH.name}")
                break
    return faults


class ScopeCheckDocumentationTests(unittest.TestCase):
    """Keep the contributor instructions in step with the Makefile and tracked workflows."""

    def test_documented_execution_matches_repository(self) -> None:
        """CONTRIBUTING.md, the Makefile and the tracked workflows agree on where the branch check runs."""
        doc_faults = scope_check_doc_faults(read_config(ROOT / "CONTRIBUTING.md"))
        makefile_faults = scope_check_makefile_faults(read_config(ROOT / "Makefile"))
        # bound: at most MAX_TRACKED_PATHS paths, enforced by tracked_paths.
        workflows = {
            path: read_config(ROOT / path)
            for path in sorted(tracked_paths(ROOT))
            if path.startswith(".github/workflows/")
        }
        self.assertEqual([*doc_faults, *makefile_faults, *scope_check_workflow_faults(workflows)], [])

    def test_documentation_requires_both_claims(self) -> None:
        """A text missing either execution claim, or both, gives one fault."""
        cases = (
            "The check runs locally.",
            "It runs in `make verify-all` (the `test` target).",
            "The check does not run in the pull-request workflows.",
        )
        # bound: three texts, omitting both claims or one of them.
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(len(scope_check_doc_faults(text)), 1)

    def test_documentation_accepts_rewrapped_claims(self) -> None:
        """Line breaks and tabs inside the claims do not hide them."""
        text = "The check runs in `make\nverify-all` (the `test` target),\n not in the pull-request\tworkflows."
        self.assertEqual(scope_check_doc_faults(text), [])

    def test_makefile_requires_discovery_in_test_recipe(self) -> None:
        """Discovery in a recipe other than the test target does not count."""
        text = (
            "verify-all: test\ntest: build\n\t@true\nbuild:\n"
            "\t@python3 -I -m unittest discover -s tests -p 'test_*.py'\n"
        )
        self.assertEqual(
            scope_check_makefile_faults(text),
            ["Makefile: test recipe must run unittest discovery over tests with pattern test_*.py"],
        )

    def test_makefile_requires_test_dependency(self) -> None:
        """A test named only in a comment is not a verify-all dependency."""
        text = "verify-all: audit # test\ntest: build\n\t@python3 -I -m unittest discover -s tests -p 'test_*.py'"
        self.assertEqual(scope_check_makefile_faults(text), ["Makefile: verify-all must depend on test"])

    def test_workflow_rejects_repository_discovery(self) -> None:
        """Discovery over tests whose pattern matches this module is a workflow fault."""
        path = ".github/workflows/scope.yml"
        # bound: three discovery commands that select this module.
        for args in ("-s tests", "-s tests -p 'test_*.py'", "--start-directory=./tests --pattern='test_scope*.py'"):
            with self.subTest(args=args):
                text = f"steps:\n  - run: python3 -I -B -m unittest discover {args}\n"
                self.assertEqual(
                    scope_check_workflow_faults({path: text}),
                    [f"{path}: runs repository test discovery that includes test_scope_owners.py"],
                )

    def test_workflow_rejects_module_name(self) -> None:
        """A workflow naming test_scope_owners is a fault."""
        path = ".github/workflows/scope.yml"
        text = "steps:\n  - run: python3 -I -B -m unittest discover -s tests -p test_scope_owners.py\n"
        self.assertEqual(scope_check_workflow_faults({path: text}), [f"{path}: names test_scope_owners"])

    def test_workflow_rejects_makefile_targets(self) -> None:
        """A workflow running make test or make verify-all is a fault."""
        path = ".github/workflows/scope.yml"
        # bound: two Makefile entry points that run the scope check.
        for target in ("test", "verify-all"):
            with self.subTest(target=target):
                text = f"steps:\n  - run: make {target}\n"
                self.assertEqual(
                    scope_check_workflow_faults({path: text}),
                    [f"{path}: invokes a Makefile target that runs the scope check"],
                )

    def test_workflow_allows_discovery_of_another_module(self) -> None:
        """Discovery limited to another module is not a fault."""
        text = "steps:\n  - run: python3 -I -B -m unittest discover -s tests -p 'test_trivy_scope.py'\n"
        self.assertEqual(scope_check_workflow_faults({".github/workflows/trivy.yml": text}), [])


class FixtureReplayTests(unittest.TestCase):
    """Replay PR 41 red and final heads from plain-text fixtures against `owners-snapshot.txt`."""

    def test_pr41_red_head_reports_lane_brief_fault(self) -> None:
        """PR 41 red head faults on `.config/lane-brief.yaml` with owner `lanes` and seen `lint`."""
        owners, owner_faults = read_snapshot_owners()
        self.assertEqual(owner_faults, [])
        subjects, paths = read_fixture(FIXTURES_DIR / "pr41-red-head.txt")
        self.assertEqual(
            scope_faults(owners, subjects, paths),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_pr41_final_head_reports_no_faults(self) -> None:
        """PR 41 final head touches no owned file and reports zero faults."""
        owners, owner_faults = read_snapshot_owners()
        self.assertEqual(owner_faults, [])
        subjects, paths = read_fixture(FIXTURES_DIR / "pr41-final-head.txt")
        self.assertEqual(scope_faults(owners, subjects, paths), [])

    def test_pr41_replays_do_not_call_live_read_owners(self) -> None:
        """With `read_owners` patched to raise, both PR 41 replay tests still pass with unchanged faults."""
        with mock.patch(f"{__name__}.read_owners", side_effect=AssertionError("live map read forbidden")):
            self.test_pr41_red_head_reports_lane_brief_fault()
            self.test_pr41_final_head_reports_no_faults()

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

    def test_read_snapshot_owners_validates_syntax_duplicates_and_self_row(self) -> None:
        """`read_snapshot_owners` validates against its own row paths without calling `git ls-files`."""
        sample = make_temp_dir(self) / "snapshot.txt"
        write_lf_text(sample, ".config/scope-owners.txt scopes\nhistorical/only.yaml lanes\n")
        owners, faults = read_snapshot_owners(sample)
        self.assertEqual(faults, [])
        self.assertEqual(owners["historical/only.yaml"], frozenset({"lanes"}))
        write_lf_text(sample, "bad  line\nhistorical/only.yaml lanes\n")
        _, bad_faults = read_snapshot_owners(sample)
        self.assertEqual(
            bad_faults,
            [
                "line 1: invalid owner entry 'bad  line'",
                "missing self row .config/scope-owners.txt scopes",
            ],
        )


def _open_fifo_pair(case: unittest.TestCase, pipe: pathlib.Path) -> tuple[int, int]:
    """Create FIFO `pipe` and return `(blocking_rfd, wfd)` with LIFO cleanup closing `wfd` first."""
    call_within("mkfifo", os.mkfifo, pipe)
    init_rfd = call_within("open fifo init", os.open, pipe, os.O_RDONLY | os.O_NONBLOCK)
    wfd = call_within("open fifo write", os.open, pipe, os.O_WRONLY)
    rfd = call_within("open fifo read", os.open, pipe, os.O_RDONLY)
    call_within("close fifo init", os.close, init_rfd)

    def close_quietly(fd: int) -> None:
        """Close `fd` via `call_within`, ignoring `EBADF` when already closed by the test."""
        try:
            call_within("close fifo", os.close, fd)
        except OSError as error:
            if error.errno != errno.EBADF:
                raise

    case.addCleanup(close_quietly, rfd)
    case.addCleanup(close_quietly, wfd)
    return rfd, wfd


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
        """`run_git` kills and reaps children by signal under 4 s on `MAX_STDERR_BYTES`, `max_bytes` or `timeout_s`."""
        real_popen = subprocess.Popen
        spawned: list[subprocess.Popen[bytes]] = []
        scripts = [
            (
                f"import sys, time; sys.stderr.buffer.write(b'x' * {MAX_STDERR_BYTES + 1024}); "
                "sys.stderr.flush(); time.sleep(5)"
            ),
            "import sys, time; sys.stdout.buffer.write(b'x' * 32); sys.stdout.flush(); time.sleep(5)",
            "import time; time.sleep(5)",
        ]

        def launch_script(_cmd: Sequence[str], **kwargs: object) -> subprocess.Popen[bytes]:
            """Spawn the next scripted Python child in place of `git` and record its handle."""
            child = real_popen([sys.executable, "-I", "-c", scripts[len(spawned)]], **kwargs)
            spawned.append(child)
            return child

        with mock.patch.object(subprocess, "Popen", side_effect=launch_script):
            t0 = time.monotonic()
            with self.assertRaises(ValueError) as stderr_ctx:
                run_git(ROOT, "apply", timeout_s=6.0)
            self.assertLess(time.monotonic() - t0, 4.0)
            t1 = time.monotonic()
            with self.assertRaises(ValueError) as kill_ctx:
                run_git(ROOT, "log", max_bytes=16, timeout_s=6.0)
            self.assertLess(time.monotonic() - t1, 4.0)
            t2 = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                run_git(ROOT, "log", timeout_s=0.1)
            self.assertLess(time.monotonic() - t2, 4.0)
        self.assertIn(f"stderr exceeds {MAX_STDERR_BYTES} bytes", str(stderr_ctx.exception))
        self.assertIn("exceeds 16 bytes", str(kill_ctx.exception))
        self.assertEqual(len(spawned), 3)
        # bound: three spawned child processes.
        for child in spawned:
            self.assertIsNotNone(child.returncode)
            if os.name == "posix":
                self.assertLess(child.returncode, 0)

    def test_terminate_and_wait_preserves_propagating_error_and_raises_first_close_error(self) -> None:
        """Close failures in `_terminate_and_wait` never mask a propagating error and otherwise raise the first failure."""
        closed_tags: list[str] = []
        first_close = OSError("stdout close failed")
        second_close = TimeoutError("stderr close timed out")

        class FailingStream:
            """Idle pipe double recording `tag` and raising `exc` on `close()`."""

            def __init__(self, tag: str, exc: BaseException) -> None:
                """Store `tag` and `exc` for `close()`."""
                self._tag = tag
                self._exc = exc

            def close(self) -> None:
                """Append `self._tag` to `closed_tags` and raise `self._exc`."""
                closed_tags.append(self._tag)
                raise self._exc

        def pair(first: tuple[str, BaseException], second: tuple[str, BaseException]) -> tuple[BinaryIO, BinaryIO]:
            """Return two `FailingStream` instances typed as a `BinaryIO` pair."""
            return FailingStream(*first), FailingStream(*second)  # type: ignore[return-value]

        unstarted = (threading.Thread(), threading.Thread())
        kill_boom = PermissionError("kill denied")
        running_proc = mock.MagicMock(returncode=None)
        running_proc.kill.side_effect = kill_boom
        with self.assertRaises(PermissionError) as kill_ctx:
            _terminate_and_wait(running_proc, unstarted, pair(("s1", first_close), ("s2", second_close)))
        self.assertIs(kill_ctx.exception, kill_boom)
        self.assertEqual(closed_tags, ["s1", "s2"])

        closed_tags.clear()
        caller_boom = RuntimeError("collect failed")
        exited_proc = mock.MagicMock(returncode=0)
        with self.assertRaises(RuntimeError) as caller_ctx:
            try:
                raise caller_boom
            except RuntimeError:
                _terminate_and_wait(exited_proc, unstarted, pair(("c1", second_close), ("c2", first_close)))
                raise
        self.assertIs(caller_ctx.exception, caller_boom)
        self.assertEqual(closed_tags, ["c1", "c2"])

        closed_tags.clear()
        with self.assertRaises(OSError) as close_ctx:
            _terminate_and_wait(exited_proc, unstarted, pair(("f1", first_close), ("f2", second_close)))
        self.assertIs(close_ctx.exception, first_close)
        self.assertEqual(closed_tags, ["f1", "f2"])

    def test_run_git_propagates_second_reader_start_error_and_closes_pipes(self) -> None:
        """If the second reader's `start()` raises `RuntimeError`, `run_git` reaps the child, closes both pipes, and re-raises it."""
        real_popen = subprocess.Popen
        real_start = threading.Thread.start
        spawned: list[subprocess.Popen[bytes]] = []
        starts = 0
        boom = RuntimeError("can't start new thread")

        def record_popen(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            """Spawn the Git child via `real_popen` and record its handle."""
            child = real_popen(*args, **kwargs)  # type: ignore[call-overload]
            spawned.append(child)
            return child

        def fail_second_start(thread_self: threading.Thread) -> None:
            """Start the first reader thread normally and raise `boom` on the second."""
            nonlocal starts
            starts += 1
            if starts == 2:
                raise boom
            real_start(thread_self)

        with (
            mock.patch.object(subprocess, "Popen", side_effect=record_popen),
            mock.patch.object(threading.Thread, "start", autospec=True, side_effect=fail_second_start),
            self.assertRaises(RuntimeError) as ctx,
        ):
            run_git(ROOT, "rev-parse", "HEAD", "--")
        self.assertIs(ctx.exception, boom)
        self.assertEqual(len(spawned), 1)
        child = spawned[0]
        self.assertIsNotNone(child.returncode)
        assert child.stdout is not None and child.stderr is not None
        self.assertTrue(child.stdout.closed)
        self.assertTrue(child.stderr.closed)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "a write that never finishes needs a POSIX named pipe")
    def test_call_within_fifo_write_past_deadline_raises_timeout_error(self) -> None:
        """`call_within` over a readerless FIFO write raises `TimeoutError` naming the label within `deadline_s`."""
        folder = make_temp_dir(self)
        pipe = folder / "blocked.fifo"
        call_within("mkfifo", os.mkfifo, pipe)
        with self.assertRaises(TimeoutError) as ctx:
            call_within(
                "fifo write", pipe.write_text, "x\n", deadline_s=0.2, fn_kwargs={"encoding": "utf-8"},
            )
        self.assertIn("fifo write", str(ctx.exception))
        try:
            fd = call_within("unblock fifo", os.open, pipe, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            return
        call_within("close fifo", os.close, fd)
        # bound: active threads <= MAX_LIVE_WORKERS + main.
        for thread in threading.enumerate():
            if thread.name == "fifo write":
                thread.join(timeout=READ_DEADLINE_S)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "a write that never finishes needs a POSIX named pipe")
    def test_call_within_worker_cap_blocks_at_limit_and_recovers_after_fifo_unblock(self) -> None:
        """At `MAX_LIVE_WORKERS=1`, a FIFO-blocked worker causes the next call to fail without starting a thread until unblocked."""
        rfd, wfd = _open_fifo_pair(self, make_temp_dir(self) / "cap.fifo")
        real_thread = threading.Thread
        spawned: list[threading.Thread] = []

        def record_thread(*args: object, **kwargs: object) -> threading.Thread:
            """Create a `Thread` and record it in `spawned`."""
            worker = real_thread(*args, **kwargs)  # type: ignore[arg-type]
            spawned.append(worker)
            return worker

        with (
            mock.patch.object(test_renovate_preset, "MAX_LIVE_WORKERS", 1),
            mock.patch.object(test_renovate_preset, "_LIVE_WORKERS", threading.BoundedSemaphore(1)),
            mock.patch.object(threading, "Thread", side_effect=record_thread),
        ):
            with self.assertRaises(TimeoutError) as first_ctx:
                call_within("fifo read", os.read, rfd, 1, deadline_s=0.2)
            self.assertIn("fifo read", str(first_ctx.exception))
            self.assertEqual(len(spawned), 1)
            with self.assertRaises(TimeoutError) as cap_ctx:
                call_within("second call", lambda: "ok", deadline_s=0.2)
            self.assertEqual(
                str(cap_ctx.exception),
                "second call: 1 workers still running past their deadline",
            )
            self.assertEqual(len(spawned), 1)
            os.write(wfd, b"x")
            spawned[0].join(timeout=READ_DEADLINE_S)
            self.assertFalse(spawned[0].is_alive())
            self.assertEqual(call_within("after unblock", lambda: "ok"), "ok")
            self.assertEqual(len(spawned), 2)

    def test_call_within_returns_result_and_reraises_oserror_unchanged(self) -> None:
        """`call_within` returns `fn`'s value and re-raises `fn`'s `OSError` instance unchanged."""
        self.assertEqual(
            call_within(
                "format pair",
                lambda left, right, sep=":": f"{left}{sep}{right}",
                "k",
                "v",
                fn_kwargs={"sep": "="},
            ),
            "k=v",
        )
        boom = OSError(errno.EACCES, "blocked fixture path")

        def fail_os() -> None:
            """Raise the prebuilt `OSError` instance `boom`."""
            raise boom

        with self.assertRaises(OSError) as ctx:
            call_within("fail os", fail_os)
        self.assertIs(ctx.exception, boom)

    def test_call_within_forwards_deadline_s_in_fn_kwargs_and_keeps_own_deadline(self) -> None:
        """`call_within` passes `fn_kwargs={'deadline_s': 3}` to `fn` while enforcing its own `deadline_s`."""
        self.assertEqual(
            call_within("echo kw", lambda **kw: kw, deadline_s=0.5, fn_kwargs={"deadline_s": 3}),
            {"deadline_s": 3},
        )
        gate = threading.Event()
        self.addCleanup(gate.set)

        def block_with_deadline_kw(deadline_s: int = 0) -> int:
            """Block on `gate` until released and return `deadline_s`."""
            gate.wait(5.0)
            return deadline_s

        started = time.monotonic()
        with self.assertRaises(TimeoutError) as ctx:
            call_within("own deadline", block_with_deadline_kw, deadline_s=0.1, fn_kwargs={"deadline_s": 3})
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertIn("0.1 s", str(ctx.exception))
        gate.set()
        # bound: active threads <= MAX_LIVE_WORKERS + main.
        for thread in threading.enumerate():
            if thread.name == "own deadline":
                thread.join(timeout=READ_DEADLINE_S)

    def test_filesystem_calls_use_call_within(self) -> None:
        """Every `FILESYSTEM_CALL_NAMES` reference in this module and `test_renovate_preset` uses `call_within`."""
        self.assertEqual(filesystem_call_faults(read_config(MODULE_PATH)), [])
        self.assertEqual(
            filesystem_call_faults(read_config(PRESET_MODULE_PATH), defines_call_within=True),
            [],
        )

    def test_filesystem_call_faults_allows_fn_reference_and_rejects_other_shapes(self) -> None:
        """`filesystem_call_faults` flags module-level `resolve` and rejects non-allow-listed forms."""
        self.assertEqual(
            filesystem_call_faults("ROOT = pathlib.Path(__file__).resolve().parent\n"),
            ["<module>:1: resolve"],
        )
        allowed = (
            "from test_renovate_preset import call_within\n"
            "def ok(p, s, d):\n"
            "    call_within('w', p.write_text, 'x')\n"
            "    call_within('c', fn=s.copyfile, fn_kwargs={'src': p, 'dst': d})\n"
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
            "        call_within('k', p.write_text, encoding='utf-8')\n"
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
                "Box.bad:9: write_text",
            ],
        )

    def test_filesystem_call_faults_flags_bare_close_and_allows_call_within_close(self) -> None:
        """`filesystem_call_faults` flags bare `stream.close()` and `os.close(fd)` and accepts `call_within` closes."""
        bare = (
            "stream.close()\n"
            "os.close(fd)\n"
            "def cleanup(s, f):\n"
            "    s.close()\n"
            "    os.close(f)\n"
        )
        self.assertEqual(
            filesystem_call_faults(bare),
            ["<module>:1: close", "<module>:2: close", "cleanup:4: close", "cleanup:5: close"],
        )
        wrapped = (
            "from test_renovate_preset import call_within\n"
            "call_within('cs', stream.close)\n"
            "def cleanup(s, f):\n"
            "    call_within('cs2', s.close)\n"
            "    call_within('cf', os.close, f)\n"
        )
        self.assertEqual(filesystem_call_faults(wrapped), [])

    def test_parse_rename_pairs_and_pure_rename_or_row_change_bounds(self) -> None:
        """`parse_rename_pairs`, `rename_destination_faults` and `owner_row_change_faults` validate inputs and caps."""
        raw = "R090\0.config/lane-brief.yaml\0.config/v2.yaml\0M\0README.md\0C100\0a.txt\0b.txt\0"
        self.assertEqual(parse_rename_pairs(raw), [(".config/lane-brief.yaml", ".config/v2.yaml")])
        # bound: three malformed git diff --name-status payloads.
        for bad in ("Z\0a.txt\0", "M\0", "R100\0only-old.txt\0"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_rename_pairs(bad)
        with self.assertRaises(ValueError):
            rename_destination_faults({}, {}, [("a", "b")] * (MAX_DIFF_PATHS + 1))
        with self.assertRaises(ValueError):
            owner_row_change_faults({}, {}, ["chore: x"] * (MAX_SUBJECTS + 1))


class TempRepositoryTests(unittest.TestCase):
    """Hermetic temporary Git repository tests for `collect_branch` and `live_scope_faults`."""

    def setUp(self) -> None:
        """Seed an isolated Git repository with `seed_owner_map_text()` and owned files under `READ_DEADLINE_S`."""
        self.repo = make_temp_dir(self)
        self.git("init", "-q", "--template=")
        self.write_repo_file(OWNERS_REL_PATH.as_posix(), seed_owner_map_text())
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
        head, _, tail = current.partition(old_line)
        write_lf_text(owners_file, f"{head}{new_line}{tail}")

    def test_setup_uses_fixed_seed_map_without_reading_live_owners_path(self) -> None:
        """`setUp` writes `seed_owner_map_text()`, and `TempRepositoryTests` never references `OWNERS_PATH`."""
        self.assertEqual(read_config(self.repo / OWNERS_REL_PATH), seed_owner_map_text())
        tree = ast.parse(read_config(MODULE_PATH))
        # bound: at most MAX_AST_NODES top-level module statements.
        cls_nodes = [
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "TempRepositoryTests"
        ]
        self.assertEqual(len(cls_nodes), 1)
        stack: list[ast.AST] = [cls_nodes[0]]
        forbidden_hits: list[str] = []
        # bound: at most MAX_AST_NODES AST nodes inside TempRepositoryTests.
        for _ in range(MAX_AST_NODES):
            if not stack:
                break
            node = stack.pop()
            if isinstance(node, ast.Name) and node.id in {"OWNERS_PATH", "OWNERS_SNAPSHOT_PATH", "ROOT"}:
                forbidden_hits.append(f"{node.lineno}:{node.id}")
            stack.extend(ast.iter_child_nodes(node))
        self.assertEqual(forbidden_hits, [])

    def test_dangling_origin_main_raises_called_process_error(self) -> None:
        """A present `refs/remotes/origin/main` pointing at a missing OID raises `CalledProcessError` instead of skipping."""
        ref_file = self.repo / ".git" / "refs" / "remotes" / "origin" / "main"
        write_lf_text(ref_file, "deadbeef" * 5 + "\n")
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                live_scope_faults(self, self.repo)
        except unittest.SkipTest as error:
            self.fail(f"dangling origin/main skipped instead of raising CalledProcessError: {error}")

    def test_latin1_log_output_encoding_still_reads_utf8_subject(self) -> None:
        """`i18n.logOutputEncoding=ISO-8859-1` does not corrupt UTF-8 commit subjects in `collect_branch`."""
        self.git("config", "i18n.logOutputEncoding", "ISO-8859-1")
        self.commit_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n", "chore(lanes): café")
        _, _, subjects, _ = collect_branch(self.repo)
        self.assertEqual(subjects, ["chore(lanes): café"])
        self.assertEqual(live_scope_faults(self, self.repo), [])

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
        """Renaming `.config/lane-brief.yaml` under `test(lint)` without updating the map reports map, rename, row and scope faults."""
        self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): move lane brief")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [
                "head line 5: untracked path .config/lane-brief.yaml",
                ".config/lane-brief.yaml: owner row dropped or changed; scopes seen lint",
                ".config/lane-brief.yaml: owner scopes lanes; scopes seen lint",
                ".config/moved-lane-brief.yaml: renamed from .config/lane-brief.yaml; no owner row at head",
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
        """Removing `.config/lane-brief.yaml` after rename or weakening it in `HEAD` still faults."""
        with self.subTest(case="drop_entry_after_rename"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
            self.rewrite_owner_entry(".config/lane-brief.yaml lanes\n", "")
            self.git("add", "--", ".config/scope-owners.txt")
            self.git("commit", "-qm", "chore(scopes): drop lane-brief owner")
            self.assertEqual(
                live_scope_faults(self, self.repo),
                [
                    ".config/lane-brief.yaml: owner scopes lanes; scopes seen scopes",
                    ".config/moved-lane-brief.yaml: renamed from .config/lane-brief.yaml; no owner row at head",
                ],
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
        self.write_repo_file(OWNERS_REL_PATH.as_posix(), seed_owner_map_text())
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "test(scopes): add scope owners")
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_renamed_owned_file_with_stale_head_map_faults_until_map_updates(self) -> None:
        """Renaming under `chore(lanes)` faults on the stale head map until a `chore(scopes)` commit updates it."""
        self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
        self.git("commit", "-qm", "chore(lanes): rename lane brief")
        expected_fault = [
            "head line 5: untracked path .config/lane-brief.yaml",
            ".config/lane-brief.yaml: owner row dropped or changed; scopes seen lanes",
            ".config/moved-lane-brief.yaml: renamed from .config/lane-brief.yaml; no owner row at head",
        ]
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

    def test_renamed_owned_file_requires_destination_owner_row_at_head(self) -> None:
        """Renaming `.config/lane-brief.yaml` under `chore(lanes)` requires a `HEAD` row for the destination path."""
        self.git("mv", ".config/lane-brief.yaml", ".config/lane-brief-v2.yaml")
        self.git("commit", "-qm", "chore(lanes): rename lane brief")
        self.rewrite_owner_entry(".config/lane-brief.yaml lanes\n", "")
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(scopes): drop old lane-brief row")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief-v2.yaml: renamed from .config/lane-brief.yaml; no owner row at head"],
        )

        self.git("checkout", "-q", "--detach", "origin/main")
        self.git("mv", ".config/lane-brief.yaml", ".config/lane-brief-v2.yaml")
        self.git("commit", "-qm", "chore(lanes): rename lane brief")
        self.rewrite_owner_entry(
            ".config/lane-brief.yaml lanes\n",
            ".config/lane-brief-v2.yaml lanes\n",
        )
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(scopes): move lane-brief row to destination")
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_dropping_or_changing_owner_row_under_non_scopes_self_scope_faults(self) -> None:
        """With self row `scopes,review`, dropping or changing a `merge base` row requires `scopes`, while adding passes."""
        self.rewrite_owner_entry(".config/scope-owners.txt scopes\n", ".config/scope-owners.txt scopes,review\n")
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(scopes): allow review on self row")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

        with self.subTest(case="drop_under_review_faults"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.rewrite_owner_entry("renovate.json renovate,deps\n", "")
            self.git("add", "--", OWNERS_REL_PATH.as_posix())
            self.git("commit", "-qm", "chore(review): drop renovate row")
            self.assertEqual(
                live_scope_faults(self, self.repo),
                ["renovate.json: owner row dropped or changed; scopes seen review"],
            )

        with self.subTest(case="drop_under_scopes_passes"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.rewrite_owner_entry("renovate.json renovate,deps\n", "")
            self.git("add", "--", OWNERS_REL_PATH.as_posix())
            self.git("commit", "-qm", "chore(scopes): drop renovate row")
            self.assertEqual(live_scope_faults(self, self.repo), [])

        with self.subTest(case="weaken_under_review_faults"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.rewrite_owner_entry("renovate.json renovate,deps\n", "renovate.json deps\n")
            self.git("add", "--", OWNERS_REL_PATH.as_posix())
            self.git("commit", "-qm", "chore(review): weaken renovate row")
            self.assertEqual(
                live_scope_faults(self, self.repo),
                ["renovate.json: owner row dropped or changed; scopes seen review"],
            )

        with self.subTest(case="added_row_under_review_passes"):
            self.git("checkout", "-q", "--detach", "origin/main")
            self.write_repo_file("extra.yaml", "k: v\n")
            self.rewrite_owner_entry(
                "renovate.json renovate,deps\n",
                "renovate.json renovate,deps\nextra.yaml review\n",
            )
            self.git("add", "--", "extra.yaml", OWNERS_REL_PATH.as_posix())
            self.git("commit", "-qm", "chore(review): add extra owned file")
            self.assertEqual(live_scope_faults(self, self.repo), [])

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
        self.assertEqual(base, resolve_commit(self.repo, DEFAULT_BASE_REF))
        self.assertEqual(head, first_oid)
        self.assertEqual(subjects, ["docs: first branch commit"])
        self.assertEqual(paths, ["first.txt"])
        self.assertEqual(live_scope_faults(self, self.repo, head_ref=first_oid), [])
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_dropping_non_scopes_owner_row_under_other_scope_faults_on_map(self) -> None:
        """Dropping `renovate.json renovate,deps` under `chore(lanes)` faults on the map and the dropped row."""
        self.rewrite_owner_entry("renovate.json renovate,deps\n", "")
        self.git("add", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(lanes): drop renovate owner")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [
                ".config/scope-owners.txt: owner scopes scopes; scopes seen lanes",
                "renovate.json: owner row dropped or changed; scopes seen lanes",
            ],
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

    def test_tag_named_origin_main_does_not_shadow_remote_tracking_base(self) -> None:
        """A local tag `origin/main` at `HEAD` does not shadow `refs/remotes/origin/main`."""
        self.commit_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n", "test(lint): x")
        self.git("tag", "origin/main", "HEAD")
        base, _, _, _ = collect_branch(self.repo)
        self.assertEqual(base, resolve_commit(self.repo, "refs/remotes/origin/main"))
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_resolve_commit_peels_first_oid_handles_annotated_tag_and_rejects_tree(self) -> None:
        """`resolve_commit` peels the first lookup's OID, peels annotated tags, and raises on tree OIDs."""
        first_commit = resolve_commit(self.repo, DEFAULT_BASE_REF)
        self.commit_repo_file("notes.txt", "next\n", "docs: advance head")
        second_commit = resolve_commit(self.repo, "HEAD")
        self.assertNotEqual(first_commit, second_commit)

        real_run_git = run_git
        moved = False

        def move_after_first_probe(
            cwd: pathlib.Path, *args: str, **kwargs: object,
        ) -> subprocess.CompletedProcess[bytes]:
            """Move `refs/remotes/origin/main` right after `resolve_commit`'s first `rev-parse` returns."""
            nonlocal moved
            result = real_run_git(cwd, *args, **kwargs)  # type: ignore[arg-type]
            if not moved and args[:3] == ("rev-parse", "--verify", "--quiet"):
                moved = True
                real_run_git(cwd, "update-ref", DEFAULT_BASE_REF, second_commit)
            return result

        with mock.patch(f"{__name__}.run_git", side_effect=move_after_first_probe):
            resolved = resolve_commit(self.repo, DEFAULT_BASE_REF)
        self.assertTrue(moved)
        self.assertEqual(resolved, first_commit)

        self.git("tag", "-a", "-m", "annotated v1", "v1.0.0", "HEAD")
        tag_oid = self.git("rev-parse", "--verify", "refs/tags/v1.0.0").decode("utf-8").strip()
        self.assertNotEqual(tag_oid, second_commit)
        self.assertEqual(resolve_commit(self.repo, "refs/tags/v1.0.0"), second_commit)

        tree_oid = self.git("rev-parse", "--verify", "HEAD^{tree}").decode("utf-8").strip()
        write_lf_text(self.repo / ".git" / "refs" / "remotes" / "origin" / "main", f"{tree_oid}\n")
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                live_scope_faults(self, self.repo)
        except unittest.SkipTest as error:
            self.fail(f"tree-pointing ref skipped instead of raising CalledProcessError: {error}")

    def test_removing_merge_base_owner_map_always_faults_while_absent_base_allows_commits(self) -> None:
        """Deleting a `merge base` map faults under `scopes` or `review`; commits with map absent at both pass."""
        self.git("rm", "-q", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(scopes): remove owner map")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/scope-owners.txt: owner map removed at head"],
        )

        self.git("checkout", "-q", "--detach", "origin/main")
        self.git("rm", "-q", "--", OWNERS_REL_PATH.as_posix())
        self.git("commit", "-qm", "chore(review): remove owner map")
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [
                ".coderabbit.yaml: owner row dropped or changed; scopes seen review",
                ".config/lane-brief.yaml: owner row dropped or changed; scopes seen review",
                ".config/scope-owners.txt: owner map removed at head",
                ".config/scope-owners.txt: owner row dropped or changed; scopes seen review",
                ".config/scope-owners.txt: owner scopes scopes; scopes seen review",
                ".github/pull_request_template.md: owner row dropped or changed; scopes seen review",
                "renovate.json: owner row dropped or changed; scopes seen review",
            ],
        )

        self.git("update-ref", DEFAULT_BASE_REF, "HEAD")
        self.commit_repo_file("README.md", "docs without map\n", "docs: add readme")
        self.assertEqual(live_scope_faults(self, self.repo), [])

    def test_symlinked_worktree_owner_map_raises_value_error_without_echoing_target(self) -> None:
        """Replacing `.config/scope-owners.txt` with a symlink raises `ValueError` without echoing target text."""
        bad_target = self.repo / "malformed-owners.txt"
        write_lf_text(bad_target, "bad  malformed  owner  line\n")
        owners_file = self.repo / OWNERS_REL_PATH
        call_within("unlink map", owners_file.unlink)
        try:
            call_within("symlink map", owners_file.symlink_to, bad_target)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlinks unavailable in test environment: {exc}")
        with self.assertRaises(ValueError) as ctx:
            read_owners(self.repo)
        message = str(ctx.exception)
        self.assertEqual(message, "scope-owners.txt: symlinked config is refused")
        self.assertNotIn("bad  malformed  owner  line", message)

    def test_dangling_symbolic_refs_raise_called_process_error_without_skipping(self) -> None:
        """Dangling `refs/remotes/origin/main` and dangling `HEAD` symbolic refs raise `CalledProcessError`."""
        self.git("symbolic-ref", "refs/remotes/origin/main", "refs/remotes/origin/gone")
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                live_scope_faults(self, self.repo)
        except unittest.SkipTest as error:
            self.fail(f"dangling symbolic origin/main skipped: {error}")

        self.git("symbolic-ref", "--delete", "refs/remotes/origin/main")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("symbolic-ref", "HEAD", "refs/heads/gone")
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                live_scope_faults(self, self.repo)
        except unittest.SkipTest as error:
            self.fail(f"dangling symbolic HEAD skipped: {error}")

    def test_git_notes_with_display_ref_are_not_read_as_commit_subjects(self) -> None:
        """`collect_branch` returns only commit subjects when `notes.displayRef` matches a `chore(scopes)` note."""
        self.commit_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n", "test(lint): edit brief")
        self.git("notes", "add", "-m", "chore(scopes): x", "HEAD")
        self.git("config", "notes.displayRef", "refs/notes/*")
        _, _, subjects, _ = collect_branch(self.repo)
        self.assertEqual(subjects, ["test(lint): edit brief"])
        self.assertEqual(
            live_scope_faults(self, self.repo),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )


if __name__ == "__main__":
    unittest.main()

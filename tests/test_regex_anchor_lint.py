# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint Python string literals for trailing dollar anchors.

Use fullmatch without '$', or anchor with '\Z', when a match must reach the end of the string.
The lint checks every str and bytes literal, including docstrings, regardless of use.
Adjacent literals are checked as the one value the parser joins them into.
For an f-string it checks the trailing literal parts joined with the interpolations of a plain
string constant (no conversion other than '!s', no format specification), back to the last
interpolation it cannot resolve. An f-string ending in such an interpolation stays unchecked.
Literals used in an interpolation are checked on their own, except a plain string constant joined
into the known suffix, which is checked as part of that suffix only.
A format specification is checked like an f-string of its own.
It reports the first line of the literal or f-string. Bytes are decoded as Latin-1,
one code point per byte, which preserves ASCII regex syntax.
It refuses ASTs above MAX_AST_NODES.

The linear scanner starts with external MULTILINE off and tries both external VERBOSE
settings. It tracks escapes, character classes (including a literal ']' after '[' or '[^'),
'(?#...)' comment groups, global and scoped inline flags, and active VERBOSE whitespace
and line comments. Trailing ')', closed comment groups and active VERBOSE trivia preserve
a preceding anchor. Above MAX_PATTERN_CHARS the scanner checks only for an unescaped
dollar after stripping trailing ')'.

Reported although safe

- Text literals that are used for something other than regex matching.
- Format specifications ending in a dollar sign.
- Patterns intentionally used with a MULTILINE flags argument. Use an inline flag,
  such as '(?m)' or '(?m:...)', to enable MULTILINE at the anchor for the lint.
- Negative lookahead shapes 'a(?!$)' and 'x(?!\n)$', which both reject the sample with
  a final newline, as pinned by the runtime oracle.
- Alternations such as '(?:[^-A-Za-z0-9_]|$)' where the other branch matches the newline,
  so '$' and '\Z' give the same search truth value at the end of the input.

Patterns built at runtime are unchecked. Examples include concatenation with a non-literal,
chr, str.join, '%' or format, an f-string ending in an interpolation it cannot resolve, and values read
from files or returned by other calls. Any literal operands are still checked.
The runtime oracle tests pin Python's regex behavior on representative inputs.

The repository scan uses one worker and a shared deadline for Git path enumeration,
file reads, parsing, and validation of the worker result. Git lists distinct tracked paths
from the repository directory without a pathspec. The Git process receives the present
names in GIT_PATH_ENV_NAMES, LC_ALL=C, and settings that disable global and system Git
configuration. Settings defined only there, such as safe.directory, are unavailable
to enumeration. The worker keeps names ending in '.py' subject to the output byte and
Python file count bounds. It sends regular file bytes
within the size bound to the Python parser, which handles line endings, source encoding
declarations and UTF-8 BOMs.
File read, decode and parse errors are findings. The worker tracks the exact bytes of its progress
records and result line. When they would exceed MAX_WORKER_OUTPUT_BYTES it starts no further path,
flushes its output and exits with OUTPUT_BUDGET_STATUS, which the supervisor reports as an output-cap
failure. The supervisor still checks the output size after exit. When progress is readable, deadline
and worker output-cap failures name the last complete path available to the supervisor,
or the tracked path enumeration stage if there is none.

Supervisor limits

The deadline starts before launch. Accepted risk: an exec stall inside Popen can
outlast the deadline. A leader wait timeout triggers a process-group signal. After a wait
OSError other than a lost status, the runner retries once within the remaining budget and
uses the same group cleanup if the retry times out or raises OSError. The stage assertion
keeps the first OSError as its cause and adds a note for any group cleanup failure,
including its cause when available. If the retry loses the status, the assertion instead
reports "child process exit status was lost" with ECHILD as its cause. An output close
failure is a separate stage assertion, or a note if another failure is in progress.
If the signal succeeds or the group is gone, the runner waits for the leader within a cleanup bound.
If the wait observes the leader exit by the final deadline poll, surviving members are
left alone. If that poll finds the leader pending, cleanup sends
SIGKILL to the group even if a foreign reaper collects the leader in the meantime, so
surviving members of the timed-out worker are signalled. An empty group gives
ProcessLookupError, which cleanup ignores. Group ID reuse after the group ends remains
possible. During group cleanup the runner attempts to reap only the leader, so killed group
members the runner adopts as PID 1 or as a child subreaper can remain zombies until it exits.
Reads of the unlinked temporary file are bounded in size. The runner checks the deadline before each
additional result read and uses the progress already read if that check expires.
The diagnostic reads at most MAX_PROGRESS_TAIL_BYTES bytes from the tail. It makes
at most MAX_PROGRESS_TAIL_READS positional reads, including any check of the byte
preceding the tail, and reports the last complete progress record in the bytes read.
It checks the size again after validating the result and checks the deadline
after closing the output file, using the last path from the validated output. It does
not interrupt a read or close in progress.
The worker calls git ls-files with a temporary file for stdout and waits within the
remaining budget before reading it. A nonzero exit status or a lost status (ECHILD)
fails the scan before Git paths or worker results are accepted, whatever disposition
or reaper caused the loss. Both launchers refuse to start a child if Python reports
SIGCHLD as ignored and skip signal cleanup when the status wait detects ECHILD.
Accepted limit: the launch guard does not see a discard of a child's exit status that
is not made through Python, such as a SIGCHLD handler or flag set by native code or a
reaper outside Python, and such a discard between a status poll and Popen.kill can let
the signal reach a recycled PID. Starting at offset zero,
the worker makes at most MAX_TRACKED_OUTPUT_READS positional reads and reads at most
MAX_TRACKED_OUTPUT_BYTES plus one byte. It rejects a read shorter than the bounded size
observed before reading. Git can write more than the read byte bound before it exits.
A Git descendant that keeps the output descriptor can still change bytes in place before
the read or write after the second size check, and enumeration rejects a difference between
the sizes observed by the two checks.
If a Git wait fails and the child remains unaccounted for, the worker calls kill(),
then wait() with a cleanup timeout if kill() returns. It reads paths only after
reaping Git. Closing the output file is outside the wait error handler.

Oracle (Python stdlib re documentation): '$' matches the end of the string OR just before
the newline at the end of the string in default single-line mode, so re.match(r"^a$", "a\n")
matches, whereas re.fullmatch(r"a", "a\n") and re.match(r"a\Z", "a\n") return None.
"""

from __future__ import annotations

import ast
import collections
import contextlib
import dataclasses
import datetime
import errno
import io
import json
import math
import os
import pathlib
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from typing import BinaryIO, Callable
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRACKED_FILES = 10_000
MAX_TRACKED_OUTPUT_BYTES = 64 * 1024 * 1024
MAX_TRACKED_OUTPUT_READS = 64
MAX_FIXTURE_OUTPUT_BYTES = 1024 * 1024
GIT_ARGV = ("git",)
GIT_PATH_ENV_NAMES = ("PATH", "SYSTEMROOT", "PATHEXT", "TMPDIR", "TEMP", "TMP")
SCAN_DEADLINE_SECONDS = 30
WORKER_REAP_SECONDS = 2
CHILD_STATUS_POLL_SECONDS = 0.01
# Outside the POSIX exit and signal range. A non-None returncode keeps Popen from calling waitpid.
LOST_CHILD_STATUS = sys.maxsize
MAX_WORKER_OUTPUT_BYTES = 64 * 1024 * 1024
# Worker exit status for a stopped scan that would exceed MAX_WORKER_OUTPUT_BYTES. No fixture uses it.
OUTPUT_BUDGET_STATUS = 75
# Git output reserves a NUL per path. ASCII JSON uses at most six bytes per input byte.
MAX_PROGRESS_TAIL_BYTES = 6 * (MAX_TRACKED_OUTPUT_BYTES - 1) + len(b'START ""\n')
MAX_PROGRESS_TAIL_READS = 64
SUPERVISED_SCAN_SKIP_REASON = "supervised scan worker needs os.killpg and os.pread"
# HISS-02: scalar upper bounds on whole-module iterative AST walks and linear pattern scans.
MAX_AST_NODES = 2 * MAX_FILE_BYTES
MAX_PATTERN_CHARS = MAX_FILE_BYTES
INLINE_FLAG_CHARS = frozenset("aiLmsux")
NEG_INLINE_FLAG_CHARS = frozenset("imsx")
VERBOSE_WHITESPACE = frozenset(" \t\n\r\f\v")
# The anchor lint reads literals only. Build dollar signs needed at runtime.
DOLLAR = chr(0x24)
SCAN_RULE = "regex-dollar-anchor"
FINDING_MESSAGE = (
    r"pattern ends in $, which also matches before a trailing newline; "
    r"use fullmatch without $, or \Z"
)


@dataclasses.dataclass(frozen=True)
class ScanException:
    """One temporary exception for specific finding lines in a tracked file."""

    path: str
    rule: str
    sites: tuple[int, ...]
    reason: str
    category: str
    entered: datetime.date
    expires: datetime.date


TRACKED_SCAN_EXCEPTIONS = (
    ScanException(
        path=".config/agent/hooks/block_evasion.py",
        rule=SCAN_RULE,
        sites=(102, 365, 395, 593),
        reason=(
            "Praetor renders these command checks. Line 102 searches for privilege wrappers in "
            "shell text and line 365 searches for standards commands targeting dev. A final "
            "newline can reach both searches. Line 395 searches for constructs that veto removing "
            "read-only words. It can receive shell text containing a final newline. Line 593 "
            "compares one shell character to the expansion marker, so a newline can reach the "
            "comparison but is a different character. The fix belongs in the Praetor template. "
            "Renewed as category D on 2026-12-09: the fix lies outside this repository."
        ),
        category="D",
        entered=datetime.date(2026, 12, 9),
        expires=datetime.date(2027, 4, 8),
    ),
    ScanException(
        path=".config/lefthook/scripts/checkpoint.py",
        rule=SCAN_RULE,
        sites=(26, 72, 73, 74),
        reason=(
            "Praetor renders these validators. Line 26 fullmatches a stripped session hash. "
            "Line 72 fullmatches an object ID after stripping Git output or splitting it into "
            "fields. A final newline cannot reach either fullmatch. Lines 73 and 74 fullmatch "
            "repository components and ref names, respectively. A final newline can reach "
            "both via configuration strings, where fullmatch rejects it. The fix belongs in "
            "the Praetor template. Renewed as category D on 2026-12-09: the fix lies outside "
            "this repository."
        ),
        category="D",
        entered=datetime.date(2026, 12, 9),
        expires=datetime.date(2027, 4, 8),
    ),
    ScanException(
        path="tools/research_import/reconcile.py",
        rule=SCAN_RULE,
        sites=(175, 176),
        reason=(
            "Lines 175 and 176 hold the Windows console device names CONIN$ and CONOUT$ as plain "
            "text in WINDOWS_DEVICES: member names are compared against the set, and nothing "
            "compiles it as a regex. The lint reports text literals (its 'Reported although safe' "
            "list). Category D, 120 days: the lint change is queued in the gates backlog as issue "
            "194 while fae builds the game mod."
        ),
        category="D",
        entered=datetime.date(2026, 12, 13),
        expires=datetime.date(2027, 4, 12),
    ),
    ScanException(
        path="tests/test_research_reconcile.py",
        rule=SCAN_RULE,
        sites=(608,),
        reason=(
            "Line 608 lists member names the importer must refuse; R/CONIN$ is a Windows console "
            "device name used as text, never as a regex. Category D, 120 days: the lint change is "
            "queued in the gates backlog as issue 194 while fae builds the game mod."
        ),
        category="D",
        entered=datetime.date(2026, 12, 13),
        expires=datetime.date(2027, 4, 12),
    ),
)


@dataclasses.dataclass
class PatternScanState:
    """Mutable state for the single-pass linear regex inline-flag and end-anchor scan."""

    pos: int = 0
    in_class: bool = False
    base_m: bool = False
    base_x: bool = False
    dollar_is_bad: bool = False
    stack: list[tuple[bool | None, bool | None]] = dataclasses.field(
        default_factory=lambda: [(None, None)]
    )


def pattern_ends_in_dollar(pattern: str) -> bool:
    r"""Return True when pattern, after dropping trailing ')', ends in an unescaped '$'."""
    stripped = pattern.rstrip(")")
    if not stripped.endswith(DOLLAR):
        return False
    prefix = stripped[:-1]
    backslashes = len(prefix) - len(prefix.rstrip("\\"))
    return backslashes % 2 == 0


def skip_comment_group(pattern: str, start: int, end: int) -> tuple[int, bool]:
    """Return (index past unescaped closing ')' of '(?#...)', True) or (end, False) if unclosed."""
    pos = start
    for _ in range(end - start + 1):  # HISS-02: bounded by remaining pattern slice.
        if pos >= end:
            return end, False
        if pattern[pos] == "\\":
            pos += 2
        elif pattern[pos] == ")":
            return pos + 1, True
        else:
            pos += 1
    return end, False


def read_flag_run(pattern: str, start: int, end: int, allowed: frozenset[str]) -> int:
    """Return the index after consecutive characters in allowed starting at start."""
    pos = start
    for index in range(start, end):  # HISS-02: bounded slice [start, end).
        if pattern[index] not in allowed:
            break
        pos = index + 1
    return pos


def scoped_flag_state(flag: str, add: str, rem: str, current: bool | None) -> bool | None:
    """Compute pushed flag override for flag in a scoped '(?<add>-<rem>:...)' group."""
    if flag in rem:
        return False
    if flag in add:
        return True
    return current


def try_inline_flag_group(
    pattern: str,
    start: int,
    end: int,
    current: tuple[bool | None, bool | None],
) -> tuple[int, bool, tuple[bool | None, bool | None]] | None:
    """Parse a global or scoped inline flag header starting immediately after '(?'."""
    add_end = read_flag_run(pattern, start, end, INLINE_FLAG_CHARS)
    if add_end >= end:
        return None
    add = pattern[start:add_end]
    delim = pattern[add_end]
    if delim == ")" and add:
        return add_end + 1, True, ("m" in add, "x" in add)
    if delim == ":" and add:
        next_pair = (
            scoped_flag_state("m", add, "", current[0]),
            scoped_flag_state("x", add, "", current[1]),
        )
        return add_end + 1, False, next_pair
    if delim != "-":
        return None
    rem_end = read_flag_run(pattern, add_end + 1, end, NEG_INLINE_FLAG_CHARS)
    rem = pattern[add_end + 1 : rem_end]
    if not rem or rem_end >= end or pattern[rem_end] != ":":
        return None
    next_pair = (
        scoped_flag_state("m", add, rem, current[0]),
        scoped_flag_state("x", add, rem, current[1]),
    )
    return rem_end + 1, False, next_pair


def step_open_paren(pattern: str, end: int, state: PatternScanState) -> None:
    """Advance state past '(' or an inline comment/flag group header."""
    pos = state.pos
    if pos + 1 < end and pattern[pos + 1] == "?":
        if pos + 2 < end and pattern[pos + 2] == "#":
            next_pos, closed = skip_comment_group(pattern, pos + 3, end)
            state.pos = next_pos
            if not closed:
                state.dollar_is_bad = False
            return
        parsed = try_inline_flag_group(pattern, pos + 2, end, state.stack[-1])
        if parsed is not None:
            next_pos, is_global, flag_pair = parsed
            state.pos = next_pos
            state.dollar_is_bad = False
            if is_global:
                # Non-initial (?<letters>) follows Python 3.10 (global); Python 3.11+ refuses it.
                state.base_m = state.base_m or bool(flag_pair[0])
                state.base_x = state.base_x or bool(flag_pair[1])
            else:
                state.stack.append(flag_pair)
            return
    state.stack.append(state.stack[-1])
    state.pos = pos + 1
    state.dollar_is_bad = False


def enter_char_class(pattern: str, pos: int, end: int) -> int:
    """Advance past '[' plus optional '^' and an immediately following literal ']'."""
    pos += 1
    if pos < end and pattern[pos] == "^":
        pos += 1
    if pos < end and pattern[pos] == "]":
        pos += 1
    return pos


def effective_flags(state: PatternScanState) -> tuple[bool, bool]:
    """Return active (multiline, verbose) booleans at state's current position."""
    top_m, top_x = state.stack[-1]
    return (
        state.base_m if top_m is None else top_m,
        state.base_x if top_x is None else top_x,
    )


def skip_verbose_trivia(pattern: str, end: int, state: PatternScanState) -> bool:
    """Skip one re.VERBOSE whitespace char or '#...\\n' comment outside classes; return True if skipped."""
    ch = pattern[state.pos]
    if ch in VERBOSE_WHITESPACE:
        state.pos += 1
        return True
    if ch == "#":
        pos = state.pos + 1
        for _ in range(end - pos):
            if pos >= end:
                break
            token = pattern[pos]
            pos += 2 if token == "\\" else 1
            if token == "\n":
                break
        state.pos = min(pos, end)
        return True
    return False


def step_pattern_scan(pattern: str, end: int, state: PatternScanState) -> None:
    """Advance one token in pattern, updating inline m/x flags and trailing-dollar state."""
    pos = state.pos
    ch = pattern[pos]
    if ch == "\\":
        state.pos = min(pos + 2, end)
        state.dollar_is_bad = False
        return
    if state.in_class:
        state.pos = pos + 1
        state.in_class = ch != "]"
        state.dollar_is_bad = False
        return
    eff_m, eff_x = effective_flags(state)
    if eff_x and skip_verbose_trivia(pattern, end, state):
        return
    if ch == "[":
        state.pos = enter_char_class(pattern, pos, end)
        state.in_class = True
        state.dollar_is_bad = False
        return
    if ch == "(":
        step_open_paren(pattern, end, state)
        return
    if ch == ")":
        if len(state.stack) > 1:
            state.stack.pop()
        state.pos = pos + 1
        return
    state.pos = pos + 1
    state.dollar_is_bad = ch == DOLLAR and not eff_m


def scan_pattern_unanchored_dollar(pattern: str, ext_m: bool, ext_x: bool) -> bool:
    r"""Check for a terminal non-MULTILINE dollar under (ext_m, ext_x).

    Tracks escapes, '[...]' character classes, '(?#...)' comments, global and scoped inline
    'm'/'x' flags, and re.VERBOSE whitespace and '#...\n' comments (Python stdlib re
    documentation, 'Regular Expression Syntax' and re.VERBOSE). Rejects '$' inside '(?#...)'
    or verbose comments, and preserves '$' across trailing ')', closed '(?#...)', and active
    verbose whitespace and comments. Oversized patterns use the suffix check without tracking flags.
    """
    end = len(pattern)
    if end == 0:
        return False
    if end > MAX_PATTERN_CHARS:
        return pattern_ends_in_dollar(pattern)
    state = PatternScanState(base_m=ext_m, base_x=ext_x)
    for _ in range(end):  # HISS-02: state.pos advances >= 1 per iteration up to end.
        if state.pos >= end:
            break
        step_pattern_scan(pattern, end, state)
    return not state.in_class and state.dollar_is_bad


def is_unanchored_dollar_pattern(pattern: str, flag_bits: int | None) -> bool:
    """Scan with known flags or try both VERBOSE modes starting with MULTILINE off."""
    if flag_bits is None:
        return scan_pattern_unanchored_dollar(
            pattern, ext_m=False, ext_x=False
        ) or scan_pattern_unanchored_dollar(pattern, ext_m=False, ext_x=True)
    return scan_pattern_unanchored_dollar(
        pattern, ext_m=bool(flag_bits & re.MULTILINE), ext_x=bool(flag_bits & re.VERBOSE)
    )


def fstring_part_text(part: ast.expr) -> str | None:
    """Return the run-time text of one f-string part when it is statically known, else None.

    Known parts are a str constant and an interpolation of a str constant with conversion -1 or
    's' and no format specification. Any other conversion or a format specification is unresolved.
    """
    if isinstance(part, ast.Constant):
        return part.value if isinstance(part.value, str) else None
    if not isinstance(part, ast.FormattedValue) or part.format_spec is not None:
        return None
    if part.conversion not in (-1, ord("s")):
        return None
    inner = part.value
    if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
        return inner.value
    return None


def fstring_known_suffix(node: ast.JoinedStr) -> tuple[str, int] | None:
    """Join the statically known trailing parts of an f-string in source order.

    Walks node.values from the end and stops at the first part whose text is unknown. The loop is
    bounded by len(node.values). It also stops once the joined text is longer than MAX_PATTERN_CHARS,
    so the scanner then takes its oversized suffix path. Returns the joined text with the number of
    trailing parts it joined, or None when the last part is unknown.
    """
    pieces: list[str] = []
    length = 0
    for part in reversed(node.values):  # HISS-02: bounded by len(node.values).
        text = fstring_part_text(part)
        if text is None:
            break
        pieces.append(text)
        length += len(text)
        if length > MAX_PATTERN_CHARS:
            break
    if not pieces:
        return None
    return "".join(reversed(pieces)), len(pieces)


def fstring_children(node: ast.JoinedStr) -> tuple[list[tuple[ast.AST, bool]], str | None]:
    """Return the parts of an f-string to walk, in source order, and its known suffix text.

    Each entry is marked as an f-string part. A FormattedValue part joined into the known suffix
    yields its constant instead of itself, so that constant is checked only inside the suffix. Every
    other part is walked as it is, so literals in calls and format specifications are still checked.
    The known suffix text is None when the last part is unknown.
    """
    suffix = fstring_known_suffix(node)
    cut = len(node.values) - (suffix[1] if suffix else 0)
    children: list[tuple[ast.AST, bool]] = []
    for index, part in enumerate(node.values):  # HISS-02: bounded by len(node.values).
        if index >= cut and isinstance(part, ast.FormattedValue):
            children.append((part.value, True))
        else:
            children.append((part, True))
    return children, suffix[0] if suffix else None


def findings(source: str | bytes, path: str) -> list[str]:
    """Parse text or original source bytes and report matches in order or reject an oversized AST."""
    todo: list[tuple[ast.AST, bool]] = [(ast.parse(source, filename=path), False)]
    hits: list[tuple[int, int]] = []
    for _ in range(MAX_AST_NODES):
        if not todo:
            break
        node, is_fstring_part = todo.pop()
        value: object = None
        if isinstance(node, ast.JoinedStr):
            children, value = fstring_children(node)
            todo.extend(children)
        else:
            todo.extend((child, False) for child in ast.iter_child_nodes(node))
            if isinstance(node, ast.Constant) and not is_fstring_part:
                value = node.value
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        if isinstance(value, str) and is_unanchored_dollar_pattern(value, None):
            hits.append((node.lineno, node.col_offset))
    if todo:
        raise ValueError(f"{path}: AST exceeds {MAX_AST_NODES} nodes")
    return [f"{path}:{line}: {FINDING_MESSAGE}" for line, _ in sorted(hits)]


def read_tracked_paths(data: bytes) -> list[str]:
    """Keep NUL-delimited paths ending in '.py' within the byte and Python path count bounds."""
    paths: list[str] = []
    start = 0
    limit = min(len(data), MAX_TRACKED_OUTPUT_BYTES)
    for _ in range(limit):
        end = data.find(b"\0", start, limit)
        if end < 0:
            break
        if data.endswith(b".py", start, end):
            if len(paths) == MAX_TRACKED_FILES:
                raise ValueError(f"{len(paths) + 1} tracked Python files exceed bound {MAX_TRACKED_FILES}")
            paths.append(os.fsdecode(data[start:end]))
        start = end + 1
    if len(data) > limit:
        raise ValueError(f"tracked Python path output exceeds {MAX_TRACKED_OUTPUT_BYTES} bytes")
    if start < limit:
        raise ValueError("unterminated tracked Python path")
    return paths


def seconds_left(deadline: float, clock: Callable[[], float] = time.monotonic) -> float:
    """Return the remaining monotonic budget, clamped to zero."""
    return max(0, deadline - clock())


def git_path_environment() -> dict[str, str]:
    """Allow-list the Git child's environment, set its locale, and disable global and system config."""
    env = {name: os.environ[name] for name in GIT_PATH_ENV_NAMES if name in os.environ}
    env.update(LC_ALL="C", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return env


def require_child_exit_status(error_type: type[Exception]) -> None:
    """Refuse an ignored SIGCHLD before launch. The wait still checks for a lost status."""
    if hasattr(signal, "SIGCHLD") and signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN:
        raise error_type("cannot start child process with SIGCHLD set to SIG_IGN")


def wait_child_status(
    process: subprocess.Popen[bytes], deadline: float, error_type: type[Exception],
    *, clock: Callable[[], float],
) -> int:
    """Poll once even at expiry, then use the caller's deadline for any further waits.

    TimeoutExpired reports the nonnegative budget at entry. ECHILD raises error_type.
    """
    initial_budget = seconds_left(deadline, clock)
    poll_limit = math.ceil(initial_budget / CHILD_STATUS_POLL_SECONDS) + 1
    for poll in range(poll_limit):  # Bounded by one immediate poll and the budget in poll intervals.
        try:
            pid, status = os.waitpid(process.pid, os.WNOHANG)
        except ChildProcessError as exc:
            # CPython Popen._try_wait maps ECHILD to zero. Cache a terminal marker for Popen cleanup.
            process.returncode = LOST_CHILD_STATUS
            raise error_type("child process exit status was lost") from exc
        if pid and not os.WIFSTOPPED(status):
            process.returncode = os.waitstatus_to_exitcode(status)
            return process.returncode
        remaining = seconds_left(deadline, clock)
        if not remaining or poll + 1 == poll_limit:
            break
        time.sleep(min(remaining, CHILD_STATUS_POLL_SECONDS))
    raise subprocess.TimeoutExpired(process.args, initial_budget)


def tracked_python_paths(
    root: pathlib.Path, deadline: float, *, clock: Callable[[], float] = time.monotonic
) -> list[str]:
    """Return sorted, distinct tracked '.py' paths after Git succeeds.

    Raise OSError if SIGCHLD is ignored before launch or Git's status is lost.
    Repository scans call this in the deadline-supervised worker, gated by
    supervised_scan_supported() for os.pread availability.
    """
    require_child_exit_status(OSError)
    command = [*GIT_ARGV, "ls-files", "-z", "--deduplicate"]
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(command, cwd=root, stdout=output, env=git_path_environment())
        try:
            status = wait_child_status(process, deadline, OSError, clock=clock)
        except (OSError, subprocess.TimeoutExpired):
            if process.returncode is None:
                with contextlib.suppress(OSError):
                    process.kill()
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    process.wait(timeout=WORKER_REAP_SECONDS)
            raise
        if status:
            raise subprocess.CalledProcessError(status, command)
        fd = output.fileno()
        initial_size = os.fstat(fd).st_size
        size = min(initial_size, MAX_TRACKED_OUTPUT_BYTES + 1)
        data = read_worker_bytes(fd, size, 0, max_reads=MAX_TRACKED_OUTPUT_READS)
        if len(data) != size:
            raise ValueError("incomplete tracked Python path output")
        paths = read_tracked_paths(data)
        if os.fstat(fd).st_size != initial_size:
            raise ValueError("tracked Python path output changed size")
    return sorted(paths)


def read_regular_file(path: pathlib.Path, max_bytes: int) -> bytes:
    """Read up to max_bytes + 1 bytes from a regular file through a binary stream.

    Refuse non-regular files with ValueError after fstat on the open descriptor.
    Suppress OSError when closing the stream after a read error and when closing
    the descriptor on any error after os.open, so a failing stream or descriptor
    close never replaces the read, check, fdopen or stream-close error. Close both
    normally on success.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        handle = os.fdopen(fd, "rb", closefd=False)
        try:
            data = handle.read(max_bytes + 1)
        except BaseException:
            with contextlib.suppress(OSError):
                handle.close()
            raise
        handle.close()
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.close(fd)
    return data


class WorkerOutputBudgetExceeded(Exception):
    """Raised by scan_paths when the tracked worker output would exceed its byte budget."""


# json.dumps of two empty lists is "[[], []]". The worker adds one newline after the result.
RESULT_FRAME_BYTES = len(json.dumps([[], []])) + 1


class OutputTally:
    """Count the exact bytes a worker writes: progress records and the final result line.

    With no limit it counts nothing and never raises. A charge that takes the total above the
    limit raises WorkerOutputBudgetExceeded. Equality with the limit is allowed.
    """

    def __init__(self, limit: int | None) -> None:
        """Start from the bytes of an empty result line and keep the optional limit."""
        self.limit = limit
        self.total = RESULT_FRAME_BYTES

    def charge(self, size: int) -> None:
        """Add size bytes and raise if the total is then above the limit."""
        self.total += size
        if self.limit is not None and self.total > self.limit:
            raise WorkerOutputBudgetExceeded(f"worker output would exceed {self.limit} bytes")

    def progress(self, path: str) -> None:
        """Charge the 'START <json path>' record that report_path_started prints."""
        if self.limit is not None:
            self.charge(len(f"START {json.dumps(path)}\n".encode("ascii")))

    def entry(self, text: str, first: bool) -> None:
        """Charge one result string and, unless it is first in its list, the ', ' separator."""
        if self.limit is not None:
            self.charge(len(json.dumps(text)) + (0 if first else len(", ")))


def scan_paths(
    root: pathlib.Path,
    rel_paths: list[str],
    max_bytes: int = MAX_FILE_BYTES,
    *,
    report_started: Callable[[str], None] | None = None,
    output_budget: int | None = None,
) -> tuple[list[str], list[str]]:
    """Scan supplied paths, reporting each start and recording refusals and errors.

    With output_budget set, track the bytes the worker writes: each progress record that
    report_started would print and the final json.dumps result with its newline. Raise
    WorkerOutputBudgetExceeded before starting a path whose record would cross the budget, or
    as soon as an added diagnostic or skipped entry crosses it, and start no later path.
    Without a budget the result is unchanged.
    """
    all_findings: list[str] = []
    skipped: list[str] = []
    tally = OutputTally(output_budget)
    for rel_path in rel_paths:  # Bounded by len(rel_paths).
        tally.progress(rel_path)
        if report_started is not None:
            report_started(rel_path)
        try:
            raw = read_regular_file(root / rel_path, max_bytes)
            if len(raw) > max_bytes:
                message = f"{rel_path}: skipped (exceeds {max_bytes} bytes)"
                tally.entry(message, not skipped)
                skipped.append(message)
                continue
            file_findings = findings(raw, rel_path)
        except (LookupError, OSError, RecursionError, SyntaxError, ValueError) as exc:
            message = f"{rel_path}: {type(exc).__name__}: {exc}"
            tally.entry(message, not all_findings)
            all_findings.append(message)
            continue
        for item in file_findings:  # Bounded by len(file_findings).
            tally.entry(item, not all_findings)
            all_findings.append(item)
    return all_findings, skipped


def report_path_started(path: str) -> None:
    """Send an escaped progress record before a worker opens the path."""
    print(f"START {json.dumps(path)}", flush=True)


def scan_worker_main(root: pathlib.Path, deadline: float) -> None:
    """Enumerate and scan the repository inside the deadline-supervised process.

    Scans with output_budget=MAX_WORKER_OUTPUT_BYTES. If scan_paths raises
    WorkerOutputBudgetExceeded, flush stdout, print no result line and exit with
    OUTPUT_BUDGET_STATUS. Other errors propagate.
    """
    paths = tracked_python_paths(root, deadline)
    try:
        result = scan_paths(
            root, paths, report_started=report_path_started, output_budget=MAX_WORKER_OUTPUT_BYTES
        )
    except WorkerOutputBudgetExceeded:
        sys.stdout.flush()
        raise SystemExit(OUTPUT_BUDGET_STATUS) from None
    print(json.dumps(result), flush=True)


def decode_started_path(record: bytes) -> str:
    """Decode one progress record and require a string path."""
    if not record.startswith(b"START "):
        raise ValueError("invalid scan worker progress record")
    path = json.loads(record[6:])
    if not isinstance(path, str):
        raise ValueError("invalid scan worker progress path")
    return path


def last_started_path(output: bytes) -> str:
    """Return the last complete progress path or the enumeration label."""
    end = output.rfind(b"\n")
    for _ in range(len(output)):
        if end < 0:
            break
        start = output.rfind(b"\n", 0, end) + 1
        if output.startswith(b"START ", start, end):
            try:
                return repr(decode_started_path(output[start:end]))
            except (ValueError, RecursionError):
                pass
        end = start - 1
    return "tracked path enumeration"


@contextmanager
def worker_io(failure: str) -> Iterator[None]:
    """Report a supervisor I/O failure at its stage with the original error as cause."""
    try:
        yield
    except OSError as exc:
        raise AssertionError(failure) from exc


@contextmanager
def child_output_file(owner: str) -> Iterator[BinaryIO]:
    """Create and close temporary child output, adding a close failure to any pending error as a note.

    Creation and standalone close failures from OSError carry the supervisor stage and original cause.
    """
    with worker_io(f"{owner} could not create its output file"):
        output_file = tempfile.TemporaryFile()
    try:
        yield output_file
    except BaseException as failure:
        close_error = None
        try:
            output_file.close()
        except BaseException as exc:
            close_error = exc
        if isinstance(close_error, OSError):
            failure.add_note(f"{owner} could not close its output file: {close_error}")
        elif close_error is not None:
            cause = close_error.__cause__
            failure.add_note(f"{close_error}: {cause}" if cause is not None else str(close_error))
        raise
    with worker_io(f"{owner} could not close its output file"):
        output_file.close()


def stop_scan_worker(process: subprocess.Popen[bytes]) -> None:
    """Signal the worker group, then try to reap its leader within the cleanup bound."""
    group_id = process.pid
    if group_id <= 1:
        raise ValueError(f"invalid scan worker process group {group_id}")
    with worker_io("scan worker could not signal its process group"):
        try:
            os.killpg(group_id, signal.SIGKILL)
        except ProcessLookupError:
            pass
    with worker_io("scan worker could not reap its timed-out leader"):
        process.wait(timeout=WORKER_REAP_SECONDS)


def supervised_scan_supported() -> bool:
    """Require POSIX group signalling and position-independent file reads."""
    return hasattr(os, "killpg") and hasattr(os, "pread")


def read_worker_bytes(
    fd: int, size: int, offset: int, *, max_reads: int | None = None, deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic, timeout: float = SCAN_DEADLINE_SECONDS,
    deadline_failure: Callable[[], AssertionError] | None = None,
) -> bytes:
    """Bound the bytes and reads, checking the deadline before each additional read.

    Use the caller's deadline error when supplied, or report the worker's last progress.
    """
    chunks = []
    remaining = size
    read_limit = size if max_reads is None else min(size, max_reads)
    for read_index in range(read_limit):  # Bounded by size and any caller-supplied read cap.
        if not remaining:
            break
        if read_index and deadline is not None and clock() >= deadline:
            if deadline_failure is not None:
                raise deadline_failure()
            path = last_started_path(b"".join(chunks))
            raise worker_deadline_failure(timeout, path)
        chunk = os.pread(fd, remaining, offset)
        if not chunk:
            break
        chunks.append(chunk)
        offset += len(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def last_progress_path(fd: int) -> str:
    """Report the last complete record within the diagnostic byte and read bounds."""
    with worker_io("scan worker could not stat progress output"):
        size = os.fstat(fd).st_size
    start = max(0, size - MAX_PROGRESS_TAIL_BYTES)
    with worker_io("scan worker could not read progress output"):
        tail = read_worker_bytes(fd, size - start, start, max_reads=MAX_PROGRESS_TAIL_READS - int(start > 0))
        if start and os.pread(fd, 1, start - 1) != b"\n":
            tail = tail.partition(b"\n")[2]
    return last_started_path(tail)


def worker_deadline_failure(timeout: float, path: str, cleanup: str = "") -> AssertionError:
    """Build the deadline failure with the supplied progress location and cleanup diagnostic."""
    return AssertionError(f"scan deadline ({timeout:g} s) exceeded at {path}{cleanup}")


def timed_out_worker_failure(process: subprocess.Popen[bytes], fd: int, timeout: float) -> AssertionError:
    """Attempt group cleanup, reporting cleanup wait expiry in the deadline failure."""
    cleanup = ""
    try:
        stop_scan_worker(process)
    except subprocess.TimeoutExpired:
        cleanup = "; worker could not be reaped within the cleanup bound"
    return worker_deadline_failure(timeout, last_progress_path(fd), cleanup)


def worker_wait_failure(
    process: subprocess.Popen[bytes], deadline: float, clock: Callable[[], float]
) -> AssertionError:
    """Retry a failed wait once. A lost status fails immediately without group cleanup."""
    failure = AssertionError("scan worker could not wait for its leader")
    try:
        wait_child_status(process, deadline, AssertionError, clock=clock)
    except (OSError, subprocess.TimeoutExpired):
        try:
            stop_scan_worker(process)
        except subprocess.TimeoutExpired:
            failure.add_note("worker could not be reaped within the cleanup bound")
        except (AssertionError, ValueError) as exc:
            note = f"worker cleanup failed: {exc}"
            if exc.__cause__ is not None:
                note = f"{note}: {exc.__cause__}"
            failure.add_note(note)
    return failure


def read_worker_result(
    fd: int, status: int, deadline: float, clock: Callable[[], float], timeout: float
) -> tuple[tuple[list[str], list[str]], str]:
    """Read the result with deadline checks, reject size changes, and return it with the last progress path.

    A worker status of OUTPUT_BUDGET_STATUS fails with the output-cap text, naming the last progress
    path. Any other non-zero status fails with its number. An output file above
    MAX_WORKER_OUTPUT_BYTES fails with the same output-cap text.
    """
    if status == OUTPUT_BUDGET_STATUS:
        raise AssertionError(
            f"scan worker output exceeds {MAX_WORKER_OUTPUT_BYTES} bytes at {last_progress_path(fd)}"
        )
    if status:
        raise AssertionError(f"scan worker exited with status {status} at {last_progress_path(fd)}")
    with worker_io("scan worker could not stat result output before reading"):
        size = os.fstat(fd).st_size
    if size > MAX_WORKER_OUTPUT_BYTES:
        raise AssertionError(
            f"scan worker output exceeds {MAX_WORKER_OUTPUT_BYTES} bytes at {last_progress_path(fd)}"
        )
    with worker_io("scan worker could not read result output"):
        output = read_worker_bytes(fd, size, 0, deadline=deadline, clock=clock, timeout=timeout)
    if len(output) != size:
        raise AssertionError(f"incomplete scan worker output at {last_progress_path(fd)}")
    result = parse_scan_output(output)
    with worker_io("scan worker could not stat result output after validation"):
        final_size = os.fstat(fd).st_size
    if final_size != size:
        raise AssertionError(f"scan worker output changed size at {last_progress_path(fd)}")
    return result, last_started_path(output)


def run_scan_worker(
    argv: list[str], timeout: float = SCAN_DEADLINE_SECONDS, *, clock: Callable[[], float] = time.monotonic
) -> tuple[list[str], list[str]]:
    """Supervise the leader, accepting a validated result if closing the output leaves time.

    Raise AssertionError if SIGCHLD is ignored before launch or the leader's status is lost.
    """
    require_child_exit_status(AssertionError)
    deadline = clock() + timeout
    with child_output_file("scan worker") as output_file:
        with worker_io("scan worker could not inspect its output file descriptor"):
            fd = output_file.fileno()
        with worker_io("scan worker could not start at tracked path enumeration"):
            process = subprocess.Popen([*argv, str(deadline)], stdout=output_file, start_new_session=True)
        try:
            status = wait_child_status(process, deadline, AssertionError, clock=clock)
        except subprocess.TimeoutExpired as exc:
            raise timed_out_worker_failure(process, fd, timeout) from exc
        except OSError as exc:
            raise worker_wait_failure(process, deadline, clock) from exc
        if clock() >= deadline:
            raise worker_deadline_failure(timeout, last_progress_path(fd))
        result, path = read_worker_result(fd, status, deadline, clock, timeout)
    if clock() >= deadline:
        raise worker_deadline_failure(timeout, path)
    return result


def parse_scan_output(output: bytes) -> tuple[list[str], list[str]]:
    """Validate progress and result records, reporting protocol failures with the last path."""
    records = output.splitlines()
    try:
        if not records:
            raise ValueError("missing scan worker result")
        for record in records[:-1]:  # Bounded by the number of records in output.
            decode_started_path(record)
        result = json.loads(records[-1])
    except (ValueError, RecursionError) as exc:
        raise AssertionError(f"invalid scan worker output at {last_started_path(output)}") from exc
    if not isinstance(result, list) or len(result) != 2 or not all(
        isinstance(group, list) and all(isinstance(item, str) for item in group) for group in result
    ):
        raise AssertionError(f"invalid scan worker result at {last_started_path(output)}")
    hits, skipped = result
    return hits, skipped


def scan_repository(root: pathlib.Path) -> tuple[list[str], list[str]]:
    """Check all tracked Python files through a single isolated worker."""
    argv = [sys.executable, "-I", "-B", __file__, "--scan-worker", str(root)]
    return run_scan_worker(argv)


def apply_scan_exceptions(
    all_findings: list[str], exceptions: tuple[ScanException, ...], today: datetime.date
) -> list[str]:
    """Validate active sites before consuming findings, and reject expired or stale exceptions."""
    active = []
    seen = set()
    for entry in exceptions:  # HISS-02: bounded by len(exceptions).
        name = f"{entry.path} ({entry.rule})"
        if entry.rule != SCAN_RULE:
            raise AssertionError(f"{name}: unsupported exception rule")
        if today > entry.expires:
            raise AssertionError(f"{name}: exception expired on {entry.expires}")
        if today < entry.entered:
            continue
        for line in entry.sites:  # Bounded by len(entry.sites).
            site = (entry.path, entry.rule, line)
            if site in seen:
                raise AssertionError(f"{name}: duplicate active exception site at line {line}")
            seen.add(site)
        active.append(entry)

    remaining = all_findings
    for entry in active:  # Bounded by len(exceptions).
        expected = collections.Counter(f"{entry.path}:{line}: {FINDING_MESSAGE}" for line in entry.sites)
        missing = expected - collections.Counter(remaining)
        if missing:
            name = f"{entry.path} ({entry.rule})"
            raise AssertionError(f"{name}: unused exception sites: {', '.join(sorted(missing))}")
        unexempted = []
        for finding in remaining:  # Bounded by the number of input findings.
            if expected[finding]:
                expected[finding] -= 1
            else:
                unexempted.append(finding)
        remaining = unexempted
    return remaining


def assert_scan_clean(
    testcase: unittest.TestCase,
    root: pathlib.Path,
    paths: list[str] | None,
    max_bytes: int = MAX_FILE_BYTES,
    *,
    exceptions: tuple[ScanException, ...] = (),
) -> None:
    """Require no oversized files or findings outside the supplied exception sites."""
    if paths is None:
        all_findings, skipped = scan_repository(root)
    else:
        all_findings, skipped = scan_paths(root, paths, max_bytes)
    testcase.assertEqual(skipped, [], "; ".join(skipped))
    if exceptions:
        all_findings = apply_scan_exceptions(all_findings, exceptions, datetime.date.today())
    testcase.assertEqual(all_findings, [])


class LiteralTests(unittest.TestCase):
    """Check that the lint reports literal sites independently of their use."""

    def test_str_and_bytes_literals_in_module_and_function_bodies(self) -> None:
        """Both literal types are checked and sorted by source location."""
        source = f'text = "module{DOLLAR}"\ndef check():\n    return b"\\xe9{DOLLAR}"\n'
        self.assertEqual(findings(source, "m.py"), [f"m.py:{line}: {FINDING_MESSAGE}" for line in (1, 3)])

    def test_docstrings_are_checked_at_their_first_line(self) -> None:
        """Module and function docstrings are literals with their own source locations."""
        source = f'"""module\nanchor{DOLLAR}"""\ndef check():\n    """function{DOLLAR}"""\n'
        self.assertEqual(findings(source, "m.py"), [f"m.py:{line}: {FINDING_MESSAGE}" for line in (1, 4)])

    def test_adjacent_literals_are_checked_as_one_value(self) -> None:
        """Only a dollar at the end of the joined str or bytes value reports a finding."""
        hit = [f"m.py:1: {FINDING_MESSAGE}"]
        self.assertEqual(findings(f'p = "x{DOLLAR}" "tail"', "m.py"), [])
        self.assertEqual(findings(f'p = "x" "{DOLLAR}"', "m.py"), hit)
        self.assertEqual(findings(f'p = b"x" b"{DOLLAR}"', "m.py"), hit)

    def test_fstring_final_literal_part_is_checked_at_the_fstring_line(self) -> None:
        """Report the outer f-string start; an interpolated literal joined into the known suffix reports once."""
        source = (
            f'text = f"""first\n{{value}}x{DOLLAR}"""\n'
            f'clean = f"skip{DOLLAR}{{value}}tail"\n'
            f'text = f"{{\'inside{DOLLAR}\'}}"\n'
        )
        self.assertEqual(findings(source, "m.py"), [f"m.py:{line}: {FINDING_MESSAGE}" for line in (1, 4)])

    def test_joined_interpolated_constant_is_checked_once(self) -> None:
        """A constant joined into the known suffix is one finding, with and without a trailing literal."""
        hit = [f"m.py:1: {FINDING_MESSAGE}"]
        self.assertEqual(findings(f'p = f"{{\'inside{DOLLAR}\'}}"', "m.py"), hit)
        self.assertEqual(findings(f'f"a{{\'{DOLLAR}\'}}"', "m.py"), hit)
        self.assertEqual(findings(f'f"(?x)# {{\'\'}}[\\n^x{DOLLAR}"', "m.py"), hit)

    def test_constants_outside_the_known_suffix_are_checked_alone(self) -> None:
        """A constant before an unresolved part, in a call, with '!r' (also at the cut) or a format spec reports."""
        hit = [f"m.py:1: {FINDING_MESSAGE}"]
        cases = (
            f'p = f"{{\'a{DOLLAR}\'}}{{x}}b"',
            f'f"{{re.sub(\'a{DOLLAR}\', \'\', s)}}"',
            f'f"a{{\'{DOLLAR}\'!r}}"',
            f'f"a{{\'{DOLLAR}\':>3}}"',
            f'f"{{\'a{DOLLAR}\'!r}}b"',
        )
        for source in cases:  # Bounded by the five cases.
            with self.subTest(source=source):
                self.assertEqual(findings(source, "m.py"), hit)

    def test_fstring_format_specifications_are_checked(self) -> None:
        """A dollar ending a plain or interpolated format specification reports a finding."""
        hit = [f"m.py:1: {FINDING_MESSAGE}"]
        self.assertEqual(findings(f'p = f"{{stamp:%Y{DOLLAR}}}"', "m.py"), hit)
        self.assertEqual(findings('p = f"{stamp:%Y}"', "m.py"), [])
        self.assertEqual(findings(f'p = f"{{x:{{w}}{DOLLAR}}}"', "m.py"), hit)

    def test_verbose_keyword_unpack_is_irrelevant(self) -> None:
        """The verbose spelling is reported even when flags arrive by unpacking."""
        source = f'import re; re.search("x{DOLLAR} # tail", "x\\n", **{{"flags": re.X}})'
        self.assertEqual(findings(source, "m.py"), [f"m.py:1: {FINDING_MESSAGE}"])

    def test_receiver_names_are_irrelevant(self) -> None:
        """Report the attribute's literal once and leave the safe regex call alone."""
        source = f'import re; C = type("C", (), {{}}); C.re = "x{DOLLAR}"; re.match(r"x\\Z", "x\\n")'
        self.assertEqual(findings(source, "m.py"), [f"m.py:1: {FINDING_MESSAGE}"])
        self.assertEqual(
            findings(source.replace("; re.match", "\nre.match"), "m.py"), [f"m.py:1: {FINDING_MESSAGE}"]
        )

    def test_external_multiline_flag_does_not_exempt_a_literal(self) -> None:
        """An argument does not change the lexical result, while an inline flag does."""
        source = (
            f'import re\nre.search(r"^a{DOLLAR}", s, re.M)\n'
            f're.search(r"(?m)^a{DOLLAR}", s)\n'
        )
        self.assertEqual(findings(source, "m.py"), [f"m.py:2: {FINDING_MESSAGE}"])

    def test_class_and_runtime_values_are_clean(self) -> None:
        """Ignore dollars in classes, nonfinal f-string parts and runtime-built values."""
        source = (
            f'char_class = "[{DOLLAR}]"\n'
            f'unclosed = "*~[&{DOLLAR}"\n'
            f'format_value = f"prefix{DOLLAR}{{value}}"\n'
            'runtime = "x" + chr(0x24)\n'
        )
        self.assertEqual(findings(source, "m.py"), [])

    def test_pattern_character_bound(self) -> None:
        """At the cap inline flags are parsed, while the fallback checks the bare suffix."""
        prefix = "(?m)"
        exact = prefix + "x" * (MAX_PATTERN_CHARS - len(prefix) - 1) + DOLLAR
        over = exact[:-1] + "x" + DOLLAR
        self.assertEqual(len(exact), MAX_PATTERN_CHARS)
        self.assertEqual(len(over), MAX_PATTERN_CHARS + 1)
        self.assertEqual(findings(f"pattern = {exact!r}", "m.py"), [])
        self.assertEqual(findings(f"pattern = {over!r}", "m.py"), [f"m.py:1: {FINDING_MESSAGE}"])

    def test_ast_node_bound(self) -> None:
        """A five-node AST is accepted at the bound and rejected one node below it."""
        source = f"pattern = {DOLLAR!r}"
        with mock.patch.dict(globals(), {"MAX_AST_NODES": 5}):
            self.assertEqual(findings(source, "m.py"), [f"m.py:1: {FINDING_MESSAGE}"])
        with mock.patch.dict(globals(), {"MAX_AST_NODES": 4}):
            with self.assertRaises(ValueError) as ctx:
                findings(source, "m.py")
        self.assertEqual(str(ctx.exception), "m.py: AST exceeds 4 nodes")


class FlaggedScannerTests(unittest.TestCase):
    """Exercise literal spellings the regex scanner flags."""

    def test_escaped_newline_in_verbose_comment_is_flagged(self) -> None:
        """Finding 4 false negative: an escaped newline leaves verbose comment mode active."""
        source = 'import re\n' + r're.match("(?x)^x' + DOLLAR + r' # \x5c\nignored", "x\n")'
        self.assertEqual(findings(source, "t.py"), [f"t.py:2: {FINDING_MESSAGE}"])
        even_backslashes = r're.match("(?x)^x' + DOLLAR + r' # \x5c\x5c\nignored", "x\n")'
        self.assertEqual(findings('import re\n' + even_backslashes, "t.py"), [])

    def test_direct_re_match_with_dollar_is_flagged(self) -> None:
        """re.match(r'^a$', s) produces a finding on its call line."""
        source = 'import re\nre.match(r"^a$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_direct_re_search_with_dollar_is_flagged(self) -> None:
        """re.search('b$', s) produces a finding on its call line."""
        source = 'import re\nre.search("b$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_dollar_before_or_after_group_close_is_flagged(self) -> None:
        """Both r'^(?:a|b)$' and r'^(?:a|b$)' (anchor before trailing ')') are flagged."""
        source = 'import re\nre.match(r"^(?:a|b)$", s)\nre.match(r"^(?:a|b$)", s)\n'
        expected = [f"sample.py:2: {FINDING_MESSAGE}", f"sample.py:3: {FINDING_MESSAGE}"]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_even_backslashes_before_dollar_is_flagged(self) -> None:
        r"""re.match(r'a\\$', s) has an escaped backslash followed by a real '$' anchor."""
        source = 'import re\nre.match(r"a\\\\$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_scoped_inline_non_multiline_patterns_are_flagged(self) -> None:
        r"""(?-m:...), (?i:...), exited (?m:a)$, class [(?m:]a$, escaped \(?m:a$ and nested -m report."""
        source = (
            "import re\n"
            're.match(r"(?m)(?-m:a$)", s)\n'
            're.match(r"(?-m:a$)", s, re.M)\n'
            're.match(r"(?i:a$)", s)\n'
            're.match(r"(?m:a)$", s)\n'
            're.match(r"[(?m:]a$", s)\n'
            're.match(r"\\(?m:a$", s)\n'
            're.match(r"(?m:(?-m:a$))", s)\n'
            're.match(r"[](?m:]a$", s)\n'
            're.match(r"[^](?m:]a$", s)\n'
            're.match(r"(?i-m:a$)", s, re.M)\n'
        )
        expected = [f"x.py:{line}: {FINDING_MESSAGE}" for line in range(2, 12)]
        self.assertEqual(findings(source, "x.py"), expected)

    def test_verbose_comments_and_trailing_verbose_trivia_are_flagged(self) -> None:
        """(?m: inside a verbose comment, trailing verbose comment after '$', and exited (?x:...) report."""
        f2_repro = 'import re\nre.match("(?x)# (?m:\\n^a$", t)\n'
        self.assertEqual(findings(f2_repro, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])
        v1_repro = f'import re\nre.match(r"^a{DOLLAR}  # end", t, re.X)\n'
        self.assertEqual(findings(v1_repro, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])
        must_stay_scoped = 'import re\nre.match("(?x:# (?m:\\n)^a$", t)\n'
        self.assertEqual(findings(must_stay_scoped, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])
        more = (
            "import re\n"
            "from re import VERBOSE as VX\n"
            're.match(r"^a$  # end", t, VX)\n'
            're.match("(?x:^a$  # end\\n)", t)\n'
            're.match(r"(?-x:^a  # $)", t, re.VERBOSE)\n'
        )
        self.assertEqual(findings(more, "p.py"), [f"p.py:{ln}: {FINDING_MESSAGE}" for ln in (3, 4, 5)])

    def test_comment_groups_before_or_after_dollar_are_flagged(self) -> None:
        r"""r'^a(?#c)$', V3 r'^a$(?#note)' and grouped trailing comment groups produce findings."""
        before_dollar = 'import re\nre.match(r"^a(?#c)$", t)\n'
        self.assertEqual(findings(before_dollar, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])
        v3_after_dollar = 'import re\nre.match(r"^a$(?#note)", t)\n'
        self.assertEqual(findings(v3_after_dollar, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])
        nested = 'import re\nre.match(r"^(a$(?#note\\)))(?#tail)", t)\n'
        self.assertEqual(findings(nested, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])

    def test_bytes_patterns_direct_and_compiled_are_flagged(self) -> None:
        """Flag bytes literals in assignments, calls and verbose patterns on the literal lines."""
        source = (
            "import re\n"
            f're.compile(rb"^x{DOLLAR}").match(t)\n'
            f'P = re.compile(rb"^x{DOLLAR}")\n'
            "P.match(t)\n"
            f're.match(rb"^x{DOLLAR}", t)\n'
            f're.match(rb"^x{DOLLAR}  # end", t, re.X)\n'
        )
        self.assertEqual(findings(source, "p.py"), [f"p.py:{line}: {FINDING_MESSAGE}" for line in (2, 3, 5, 6)])

    def test_fstring_final_dollar_is_flagged_with_interpolation_variants(self) -> None:
        """A bound name, unresolved name, conversion or format specifier leaves the tail eligible."""
        source = (
            "import re\n"
            'K = "a"\n'
            f'P = re.compile(rf"^{{K}}{DOLLAR}")\n'
            f're.match(rf"(?m)^{{dynamic}}{DOLLAR}", t)\n'
            f're.match(rf"^{{K!r}}{DOLLAR}", t, re.M)\n'
            f're.match(rf"^{{K:s}}{DOLLAR}", t, re.M)\n'
        )
        self.assertEqual(findings(source, "p.py"), [f"p.py:{line}: {FINDING_MESSAGE}" for line in (3, 4, 5, 6)])

    def test_fstring_known_interpolations_extend_the_checked_suffix(self) -> None:
        """Interpolated str constants without conversion or specification join the checked suffix."""
        cases = {
            "review example": 'p = f"(?x)# {\'\'}[\\n^x' + DOLLAR + '"',
            "known final interpolation": 'p = f"(?x)# {\'[\\n' + DOLLAR + '\'}"',
            "known prefix interpolation": 'p = f"{\'(?x)#\'}[\\nx' + DOLLAR + '"',
            "explicit str conversion": 'p = f"(?x)# {\'[\\n' + DOLLAR + '\'!s}"',
            "str conversion before literal": 'p = f"{\'a\'!s}' + DOLLAR + '"',
        }
        for name, source in cases.items():  # Bounded by the five cases.
            with self.subTest(case=name):
                self.assertEqual(findings(source, "m.py"), [f"m.py:1: {FINDING_MESSAGE}"])


class CleanScannerTests(unittest.TestCase):
    """Exercise literal spellings the regex scanner accepts."""

    def test_fullmatch_and_backslash_z_are_clean(self) -> None:
        r"""Fullmatch needs no dollar anchor, and the lint accepts \Z."""
        source = (
            "import re\n"
            're.fullmatch(r"^a", s)\n'
            're.match(r"a\\Z", s)\n'
            'P = re.compile(r"a")\n'
            "P.fullmatch(s)\n"
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_inline_multiline_flag_is_clean(self) -> None:
        """Inline (?m) and (?im) flag prefixes enable MULTILINE and produce no finding."""
        source = 'import re\nre.match(r"(?m)a$", s)\nre.search(r"(?im)a$", s)\n'
        self.assertEqual(findings(source, "clean.py"), [])

    def test_escaped_literal_dollar_is_clean(self) -> None:
        r"""Odd backslash counts before '$' (r'a\$', r'a\\\$', r'(a\$)') match literal '$'."""
        source = (
            "import re\n"
            're.match(r"a\\$", s)\n'
            're.match(r"a\\\\\\$", s)\n'
            're.match(r"(a\\$)", s)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_scoped_inline_multiline_groups_are_clean(self) -> None:
        """Scoped (?m:a$), (?-m:(?m:a$)), (?m-i:a$) and post-class []](?m:a$) pass."""
        source = (
            "import re\n"
            're.match(r"(?m:a$)", s)\n'
            're.match(r"(?-m:(?m:a$))", s)\n'
            're.match(r"(?m-i:a$)", s)\n'
            're.match(r"[]](?m:a$)", s)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_verbose_comment_dollars_and_escaped_or_class_hashes_are_clean(self) -> None:
        r"""V2 comment '$', escaped '\#' before (?m:, class '[#]' before (?m:, and scoped -x pass."""
        v2 = 'import re\nre.match(r"(?x)^a  # ends with $", t)\n'
        self.assertEqual(findings(v2, "clean.py"), [])
        must_stay_escaped = 'import re\nre.match("(?x)^a\\\\# (?m:\\n$)", t)\n'
        self.assertEqual(findings(must_stay_escaped, "clean.py"), [])
        must_stay_class = 'import re\nre.match(r"(?x)^[#](?m:a$)", t)\n'
        self.assertEqual(findings(must_stay_class, "clean.py"), [])
        self.assertFalse(is_unanchored_dollar_pattern("^a  # ends with " + DOLLAR, re.X))
        scoped_off = 'import re\nre.match(r"(?-x:^a$  # literal)", t, re.X)\n'
        self.assertEqual(findings(scoped_off, "clean.py"), [])

    def test_dollar_inside_comment_group_is_clean(self) -> None:
        r"""r'^a(?#price $)', escaped '\)' inside (?#...) and MULTILINE trailing (?#...) pass."""
        repro = 'import re\nre.match(r"^a(?#price $)", t)\n'
        self.assertEqual(findings(repro, "clean.py"), [])
        more = (
            "import re\n"
            're.match(r"^a(?#\\)price $)", t)\n'
            're.match(r"^(a(?#price $))", t)\n'
            're.match(r"(?m)^a$(?#note)", t)\n'
        )
        self.assertEqual(findings(more, "clean.py"), [])

    def test_bytes_patterns_with_z_multiline_or_fullmatch_are_clean(self) -> None:
        r"""Byte literals use the same \Z, inline MULTILINE and comment rules as text."""
        source = (
            "import re\n"
            're.match(rb"^x\\Z", t)\n'
            f'P = re.compile(rb"(?m)^x{DOLLAR}")\n'
            "P.match(t)\n"
            're.compile(rb"^x").fullmatch(t)\n'
            f're.match(rb"(?x)^x  # {DOLLAR}", t)\n'
            f're.match(rb"^x(?#price {DOLLAR})", t)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_fstring_z_fullmatch_multiline_and_trailing_interpolation_are_clean(self) -> None:
        r"""Accept \Z, a final part with inline MULTILINE, and a trailing interpolation."""
        source = (
            "import re\n"
            're.match(rf"^{K}\\Z", t)\n'
            're.fullmatch(rf"^{K}", t)\n'
            f'example = rf"{{K}}(?m)^x{DOLLAR}"\n'
            'example = rf"^{K}"\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_fstring_unresolved_interpolation_cuts_the_checked_suffix(self) -> None:
        """A name, repr conversion or format specification leaves the earlier text out of the join."""
        cases = {
            "unknown name cuts the join": 'p = f"(?x)# {x}[\\n' + DOLLAR + '"',
            "class suffix after unknown name": 'p = f"{x}[' + DOLLAR + ']"',
            "repr conversion is unresolved": 'p = f"(?x)# {\'[\\n' + DOLLAR + '\'!r}"',
            "format specification is unresolved": 'p = f"(?x)# {\'[\\n' + DOLLAR + '\':>3}"',
            "ends in unknown name": 'p = f"a{x}"',
        }
        for name, source in cases.items():  # Bounded by the five cases.
            with self.subTest(case=name):
                self.assertEqual(findings(source, "m.py"), [])


class BoundaryTests(unittest.TestCase):
    """Exercise minimal literals and the repository scan bounds."""

    def test_bare_dollar_is_flagged_and_empty_pattern_is_clean(self) -> None:
        """re.match(r'$', s) is flagged on its line while re.match(r'', s) is clean."""
        source = 'import re\nre.match(r"$", s)\nre.match(r"", s)\n'
        self.assertEqual(findings(source, "edge.py"), [f"edge.py:2: {FINDING_MESSAGE}"])

    def test_fstring_known_suffix_cap_boundary(self) -> None:
        """A known suffix of MAX_PATTERN_CHARS is scanned in full, and a longer one takes the suffix check."""
        hit = [f"m.py:1: {FINDING_MESSAGE}"]
        cases = (
            ("at cap, final dollar", 'p = f"{\'aaa\'}aa' + DOLLAR + '"', hit),
            ("over cap, final dollar", 'p = f"{\'aaa\'}aaa' + DOLLAR + '"', hit),
            ("at cap, open class stays clean", 'p = f"{\'[aa\'}aa' + DOLLAR + '"', []),
            ("over cap, suffix check flags", 'p = f"{\'[aa\'}aaa' + DOLLAR + '"', hit),
        )
        with mock.patch.dict(globals(), {"MAX_PATTERN_CHARS": 6}):
            for name, source, expected in cases:  # Bounded by the four cases.
                with self.subTest(case=name):
                    self.assertEqual(findings(source, "m.py"), expected)

    def test_nested_scope_compile_and_size_cap_boundary(self) -> None:
        """Function-scope compile is flagged; scan_paths reads at max_bytes and skips max_bytes + 1."""
        nested = 'import re\ndef check(s: str) -> object:\n    local = re.compile(r"^x$")\n    return local.match(s)\n'
        self.assertEqual(findings(nested, "nested.py"), [f"nested.py:3: {FINDING_MESSAGE}"])
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            body = b'import re\nre.match(r"^x$", s)\n'
            (base / "at_cap.py").write_bytes(body)
            (base / "over_cap.py").write_bytes(b"#" * (len(body) + 1))
            hits, skipped = scan_paths(base, ["at_cap.py", "over_cap.py"], max_bytes=len(body))
            self.assertEqual(hits, [f"at_cap.py:2: {FINDING_MESSAGE}"])
            self.assertEqual(skipped, [f"over_cap.py: skipped (exceeds {len(body)} bytes)"])

    def test_assert_scan_clean_fails_on_oversized_file_and_passes_at_cap(self) -> None:
        """assert_scan_clean fails naming each skipped oversized file and passes on an at-cap clean file."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            clean_body = b'import re\nre.fullmatch(r"x", s)\n'
            (base / "at_cap.py").write_bytes(clean_body)
            (base / "over_one.py").write_bytes(b"#" * (len(clean_body) + 1))
            (base / "over_two.py").write_bytes(b"#" * (len(clean_body) + 2))
            assert_scan_clean(self, base, ["at_cap.py"], max_bytes=len(clean_body))
            with self.assertRaises(AssertionError) as ctx:
                assert_scan_clean(self, base, ["at_cap.py", "over_one.py", "over_two.py"], max_bytes=len(clean_body))
            self.assertIn("over_one.py", str(ctx.exception))
            self.assertIn("over_two.py", str(ctx.exception))

    def test_module_at_max_file_bytes_plus_one_is_rejected(self) -> None:
        """A synthetic module one byte over the cap is rejected after a capped read."""
        stream = io.BytesIO(b"#" * (MAX_FILE_BYTES + 1))
        read = stream.read

        def bounded_read(size: int = -1) -> bytes:
            """Reject attempts to read past the capped prefix."""
            if not 0 <= size <= MAX_FILE_BYTES + 1:
                raise AssertionError(f"scan requested an invalid read size: {size}")
            return read(size)

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            path = "oversized.py"
            (root / path).touch()
            diagnostic = f"{path}: skipped (exceeds {MAX_FILE_BYTES} bytes)"
            with (
                mock.patch.object(stream, "read", side_effect=bounded_read),
                mock.patch.object(os, "fdopen", return_value=stream),
                self.assertRaisesRegex(AssertionError, re.escape(diagnostic) + r"\Z"),
            ):
                assert_scan_clean(self, root, [path])

    def test_read_regular_file_preserves_read_error_when_stream_close_fails(self) -> None:
        """Keep the stream read error when closing the stream raises OSError, and close the descriptor once."""
        read_error = OSError(errno.EIO, "planted stream read failure")
        close_error = OSError(errno.EIO, "planted stream close failure")
        stream = io.BytesIO(b"x = 1\n")
        with tempfile.TemporaryDirectory() as tmp:
            sample = pathlib.Path(tmp) / "sample.py"
            sample.write_bytes(b"x = 1\n")
            with (
                mock.patch.object(stream, "read", side_effect=read_error) as read_call,
                mock.patch.object(stream, "close", side_effect=close_error) as close_stream,
                mock.patch.object(os, "fdopen", return_value=stream) as fdopen_call,
                mock.patch.object(os, "close", wraps=os.close) as close_fd,
                self.assertRaises(OSError) as ctx,
            ):
                read_regular_file(sample, 16)
        self.assertIs(ctx.exception, read_error)
        self.assertIsNone(read_error.__context__)
        read_call.assert_called_once_with(17)
        close_stream.assert_called_once_with()
        opened_fd = fdopen_call.call_args.args[0]
        fdopen_call.assert_called_once_with(opened_fd, "rb", closefd=False)
        close_fd.assert_called_once_with(opened_fd)

    def _assert_fifo_is_refused(self, base: pathlib.Path, name: str) -> None:
        """Check nonblocking flags before delegating the open to the operating system."""
        real_open = os.open

        def checked_open(path: pathlib.Path, flags: int) -> int:
            """Refuse any attempt to open the FIFO without O_NONBLOCK."""
            self.assertTrue(flags & os.O_NONBLOCK, "open omitted O_NONBLOCK")
            if not flags & os.O_NONBLOCK:
                raise ValueError("fixture refused a blocking open")
            return real_open(path, flags)

        with mock.patch.object(os, "open", side_effect=checked_open) as open_spy:
            self.assertEqual(scan_paths(base, [name]), ([f"{name}: ValueError: not a regular file"], []))
        open_spy.assert_called_once()

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(os, "O_NONBLOCK"), "FIFO support is unavailable")
    def test_scan_refuses_fifo_without_writer(self) -> None:
        """A tracked FIFO with no writer is refused as not a regular file."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            os.mkfifo(base / "pipe.py")
            self._assert_fifo_is_refused(base, "pipe.py")

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(os, "O_NONBLOCK"), "FIFO support is unavailable")
    def test_scan_refuses_symlink_to_fifo_without_writer(self) -> None:
        """A tracked symlink to a FIFO is refused after the open follows it."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            os.mkfifo(base / "pipe")
            (base / "link.py").symlink_to("pipe")
            self._assert_fifo_is_refused(base, "link.py")

    def test_scan_refuses_directory(self) -> None:
        """A directory at a tracked path yields one finding naming the path."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / "directory.py").mkdir()
            hits, skipped = scan_paths(base, ["directory.py"])
        self.assertEqual(skipped, [])
        self.assertEqual(len(hits), 1)
        if os.name == "posix":
            self.assertEqual(hits, ["directory.py: ValueError: not a regular file"])
        else:
            self.assertTrue(hits[0].startswith("directory.py: "), hits)

    @unittest.skipUnless(os.name == "posix", "arbitrary non-UTF-8 path bytes require POSIX")
    def test_tracked_paths_preserve_non_utf8_filename_bytes(self) -> None:
        """A non-UTF-8 POSIX filename round-trips through os.fsdecode."""
        paths = read_tracked_paths(b"\xff.py\0")
        self.assertEqual([os.fsencode(path) for path in paths], [b"\xff.py"])

    def test_tracked_output_byte_cap_boundary(self) -> None:
        """A complete path at the byte cap passes. One extra byte raises ValueError."""
        data = b"x.py\0"
        with mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_BYTES": len(data)}):
            self.assertEqual(read_tracked_paths(data), ["x.py"])
            with self.assertRaises(ValueError) as ctx:
                read_tracked_paths(data + b"\0")
        self.assertEqual(str(ctx.exception), f"tracked Python path output exceeds {len(data)} bytes")

    def test_tracked_paths_stop_at_10001_python_files(self) -> None:
        """The Python file limit permits intervening non-Python paths and stops at entry 10,001."""
        at_cap = b"x.py\0" * MAX_TRACKED_FILES
        other_file = b"x.PY\0"
        overflow = b"y.py\0"
        data = at_cap + other_file + overflow + b"\xff.py\0"
        with mock.patch.object(os, "fsdecode", wraps=os.fsdecode) as decode, self.assertRaises(ValueError) as ctx:
            read_tracked_paths(data)
        self.assertEqual(str(ctx.exception), "10001 tracked Python files exceed bound 10000")
        self.assertEqual(decode.call_args_list, [mock.call(b"x.py")] * MAX_TRACKED_FILES)
        self.assertEqual(len(read_tracked_paths(at_cap + other_file)), MAX_TRACKED_FILES)

    @unittest.skipUnless(hasattr(os, "pread"), "Git output reads require os.pread")
    def test_unterminated_git_output_closes_stdout_after_reap(self) -> None:
        """A truncated Git path closes output without signalling the already reaped child."""
        with completed_child_output(b"incomplete.py") as (output, process):
            with self.assertRaises(ValueError) as ctx:
                tracked_python_paths(ROOT, 10.0, clock=lambda: 2.5)
            self.assertTrue(output.closed)
        self.assertEqual(str(ctx.exception), "unterminated tracked Python path")
        self.assertEqual(process.returncode, 0)
        process.kill.assert_not_called()
        process.wait.assert_not_called()

    @unittest.skipUnless(hasattr(os, "pread"), "Git output reads require os.pread")
    def test_tracked_python_paths_passes_only_allow_listed_environment(self) -> None:
        """Pass exactly the six allowed variables, the locale, and both config isolation settings."""
        allowed = {
            "PATH": "/fixture/bin",
            "SYSTEMROOT": "/fixture/system",
            "PATHEXT": ".EXE",
            "TMPDIR": "/fixture/tmpdir",
            "TEMP": "/fixture/temp",
            "TMP": "/fixture/tmp",
        }
        parent = {
            **allowed, "LC_ALL": "fixture-locale", "FAE_PROBE": "ignored", "GIT_DIR": "/other/.git",
            "HOME": "/fixture/home", "USERPROFILE": "/fixture/profile", "XDG_CONFIG_HOME": "/fixture/xdg",
        }
        with (
            mock.patch.dict(os.environ, parent, clear=True),
            completed_child_output(b"m.py\0"),
        ):
            self.assertEqual(tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0), ["m.py"])
            self.assertEqual(subprocess.Popen.call_args.kwargs["env"], {
                **allowed, "LC_ALL": "C", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            })

    def test_python_source_cookie_uses_physical_line_numbers(self) -> None:
        """Ignore a line-three cookie under CR and CRLF, and apply a line-two CR cookie."""
        cookie = b"# coding: unicode_escape"
        literal = br'p = r"\\$"'
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cases = (
                ("line three CR", b"\r", (b"# one", b"# two", cookie, literal), [f"m.py:4: {FINDING_MESSAGE}"]),
                ("line three CRLF", b"\r\n", (b"# one", b"# two", cookie, literal), [f"m.py:4: {FINDING_MESSAGE}"]),
                ("line two CR", b"\r", (b"# one", cookie, literal), []),
            )
            for case, newline, lines, expected in cases:  # Bounded by three source layouts.
                with self.subTest(case=case):
                    (root / "m.py").write_bytes(newline.join(lines) + newline)
                    self.assertEqual(scan_paths(root, ["m.py"]), (expected, []))

    def test_python_source_decoding_bom_cookies_and_decode_errors(self) -> None:
        """Parse BOM and encoding-cookie sources and record diagnostics for undecodable or invalid files."""
        bom_raw = b'\xef\xbb\xbfimport re\nre.match(r"^x$", s)\n'
        latin1_raw = b'# -*- coding: latin-1 -*-\nlabel = "\xe9"\nimport re\nre.match(r"^x$", s)\n'
        self.assertEqual(findings(bom_raw, "bom.py"), [f"bom.py:2: {FINDING_MESSAGE}"])
        self.assertEqual(findings(latin1_raw, "lat.py"), [f"lat.py:4: {FINDING_MESSAGE}"])
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / "bom_clean.py").write_bytes(b'\xef\xbb\xbfimport re\nre.fullmatch(r"x", s)\n')
            (base / "latin1_hit.py").write_bytes(latin1_raw)
            (base / "bad_cookie.py").write_bytes(b"# -*- coding: no-such-encoding -*-\nx = 1\n")
            (base / "bad_utf8.py").write_bytes(b"# line 1\n# line 2\nx = \"\xff\"\n")
            (base / "bad_syntax.py").write_bytes(b"def broken(:\n")
            names = ["bom_clean.py", "latin1_hit.py", "bad_cookie.py", "bad_utf8.py", "bad_syntax.py"]
            hits, skipped = scan_paths(base, names)
            self.assertEqual(skipped, [])
            self.assertEqual(hits, [
                f"latin1_hit.py:4: {FINDING_MESSAGE}",
                "bad_cookie.py: SyntaxError: unknown encoding: no-such-encoding (bad_cookie.py, line 0)",
                r"bad_utf8.py: SyntaxError: Non-UTF-8 code starting with '\xff' on line 3, "
                "but no encoding declared; see https://peps.python.org/pep-0263/ for details (bad_utf8.py, line 3)",
                "bad_syntax.py: SyntaxError: invalid syntax (bad_syntax.py, line 1)",
            ])


def require_fixture_pread() -> None:
    """Skip fixture capture on platforms without positional file reads."""
    if not hasattr(os, "pread"):
        raise unittest.SkipTest("fixture capture requires os.pread")


def skip_if_sigchld_ignored() -> None:
    """Skip a real-child test when the runner discards child exit statuses."""
    if hasattr(signal, "SIGCHLD") and signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN:
        raise unittest.SkipTest("real child exit status unavailable with inherited SIGCHLD=SIG_IGN")


@contextmanager
def mock_waitable_popen(**kwargs: object) -> Iterator[mock.Mock]:
    """Stub the exit-status guard and Popen, preserving signal disposition reads."""
    with (
        mock.patch.dict(globals(), {"require_child_exit_status": mock.Mock()}),
        mock.patch.object(subprocess, "Popen", **kwargs) as launch,
    ):
        yield launch


def finish_fixture_child(
    process: subprocess.Popen[bytes], deadline: float, clock: Callable[[], float], failure: BaseException,
) -> None:
    """Retry within the original deadline, then signal and reap with a separate cleanup bound.

    Accepted limits: On POSIX, Popen.kill polls before signalling the numeric PID, as does
    the Git path launcher through the same Popen.kill call. If another reaper in this test
    process consumes the child's status after the poll and the kernel recycles the PID
    before the signal, SIGKILL can reach an unrelated process. Only the forced foreign-reap
    tests introduce such a reaper. If the poll sees a traced child stop, Popen caches the
    negative stop signal as its return code and cleanup neither signals nor reaps the child.
    A status discard not made through Python falls under the accepted limit in the module
    docstring; no test makes one.
    A failed post-signal wait adds a note to the original failure and ends cleanup without
    retrying, including when a child is still pending at the cleanup deadline. On Linux,
    PEP 475 retries waitpid on EINTR when the signal handler returns normally. With these
    waitpid arguments, errnos other than EINTR and ECHILD are injected in these fixtures.
    """
    if process.returncode is not None:
        return
    try:
        wait_child_status(process, deadline, AssertionError, clock=clock)
    except BaseException as exc:
        failure.add_note(f"fixture child status retry failed: {exc}")
    if process.returncode is not None:
        return

    try:
        process.kill()
    except BaseException as exc:
        failure.add_note(f"fixture child signal failed: {exc}")
    if process.returncode == 0:
        # The internal poll in Popen.kill can map a foreign reap to zero.
        process.returncode = LOST_CHILD_STATUS
        failure.add_note("fixture child exit status could not be verified during signalling")
    elif process.returncode is None:
        try:
            reap_deadline = clock() + WORKER_REAP_SECONDS
            wait_child_status(process, reap_deadline, AssertionError, clock=clock)
        except BaseException as exc:
            failure.add_note(f"fixture child exit status unavailable after cleanup: {exc}")


def fixture_capture_deadline(stream: str) -> AssertionError:
    """Name the fixture stream whose read budget expired."""
    return AssertionError(f"fixture child capture deadline exceeded while reading {stream}")


def capture_fixture_child(
    argv: list[str], *, cwd: pathlib.Path | None = None, env: dict[str, str] | None = None, check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Verify the exit status before reading either capture stream from offset zero.

    Read at most MAX_FIXTURE_OUTPUT_BYTES plus one overflow byte per stream and reject
    overflow. Child writes to the unlinked temporary files can exceed the read cap.
    The deadline includes launch and cannot interrupt Popen or file I/O. Check it
    before every additional read of a stream and after resolving the stderr descriptor.
    The child has been reaped before either stream is read, so capture errors do not
    run child cleanup. Skip platforms without os.pread.
    """
    require_fixture_pread()
    require_child_exit_status(AssertionError)
    clock = time.monotonic
    deadline = clock() + SCAN_DEADLINE_SECONDS
    with child_output_file("fixture child") as stdout, child_output_file("fixture child") as stderr:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=stdout, stderr=stderr)
        try:
            status = wait_child_status(process, deadline, AssertionError, clock=clock)
        except BaseException as exc:
            finish_fixture_child(process, deadline, clock, exc)
            raise
        cap = MAX_FIXTURE_OUTPUT_BYTES
        out = read_worker_bytes(
            stdout.fileno(), cap + 1, 0, deadline=deadline, clock=clock,
            deadline_failure=lambda: fixture_capture_deadline("stdout"),
        )
        stderr_fd = stderr.fileno()
        if clock() >= deadline:
            raise fixture_capture_deadline("stderr")
        err = read_worker_bytes(
            stderr_fd, cap + 1, 0, deadline=deadline, clock=clock,
            deadline_failure=lambda: fixture_capture_deadline("stderr"),
        )
        if max(len(out), len(err)) > cap:
            raise AssertionError(f"fixture child output exceeds {cap} bytes per stream")
    result = subprocess.CompletedProcess(argv, status, out, err)
    if check:
        result.check_returncode()
    return result


def run_child_exit_fixture(disposition: str, code: str, *args: str) -> str:
    """Run isolated Python fixture code and return its stdout after a verified exit."""
    setup = (
        "import os, pathlib, signal, stat, subprocess, sys, time\n"
        "from unittest import mock\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import test_regex_anchor_lint as scanner\n"
        f"signal.signal(signal.SIGCHLD, {disposition})\n"
    )
    result = capture_fixture_child(
        [sys.executable, "-I", "-B", "-c", setup + code, str(pathlib.Path(__file__).resolve().parent), *args],
    )
    with io.TextIOWrapper(io.BytesIO(result.stdout)) as output:
        return output.read()


def consume_fixture_status(process: subprocess.Popen[bytes]) -> int:
    """Reap within the fixture budget, leaving the Popen object unaware of the status."""
    clock = time.monotonic
    status = wait_child_status(process, clock() + SCAN_DEADLINE_SECONDS, AssertionError, clock=clock)
    process.returncode = None
    return status


@contextmanager
def reap_fixture_child_after_launch(enabled: bool) -> Iterator[None]:
    """Let a foreign reaper consume the fixture's exit status before the scanner waits."""
    popen = subprocess.Popen

    def launch(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        """Start the short-lived fixture and consume its status before returning it."""
        process = popen(*args, **kwargs)
        consume_fixture_status(process)
        return process

    with mock.patch.object(subprocess, "Popen", side_effect=launch if enabled else popen):
        yield


@contextmanager
def completed_child_output(payload: bytes) -> Iterator[tuple[BinaryIO, mock.Mock]]:
    """Supply an unbuffered output file and the mock status of a successfully exited child."""
    process = mock.Mock(pid=42, returncode=None)
    with tempfile.TemporaryFile(buffering=0) as output:
        if output.write(payload) != len(payload):
            raise AssertionError("incomplete fixture output")
        with (
            mock.patch.object(tempfile, "TemporaryFile", return_value=output),
            mock_waitable_popen(return_value=process),
            mock.patch.object(os, "waitpid", return_value=(process.pid, 0)),
        ):
            yield output, process


@unittest.skipUnless(os.name == "posix", "child status waits require POSIX waitpid")
class ChildStatusTests(unittest.TestCase):
    """Check that the wait distinguishes a status, a lost status, and a pending child."""

    def test_wait_child_status_records_nonzero_exit(self) -> None:
        """Return and cache a terminal status from the single zero-budget poll."""
        process = mock.Mock(pid=42, returncode=None)
        with mock.patch.object(os, "waitpid", return_value=(42, 3 << 8)) as wait:
            self.assertEqual(wait_child_status(process, 10.0, AssertionError, clock=lambda: 10.0), 3)
        wait.assert_called_once_with(42, os.WNOHANG)
        self.assertEqual(process.returncode, 3)

    def test_wait_child_status_marks_echild_as_lost(self) -> None:
        """Record a terminal state outside the exit range and report the exact failure."""
        process = mock.Mock(pid=42, returncode=None)
        error = ChildProcessError(errno.ECHILD, "fixture status consumed")
        with mock.patch.object(os, "waitpid", side_effect=error), self.assertRaises(OSError) as ctx:
            wait_child_status(process, 0, OSError, clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "child process exit status was lost")
        self.assertIs(ctx.exception.__cause__, error)
        self.assertEqual(process.returncode, LOST_CHILD_STATUS)
        process.kill.assert_not_called()

    def pending_child_timeout(
        self, deadline: float, clock: Callable[[], float],
    ) -> tuple[mock.Mock, subprocess.TimeoutExpired]:
        """Wait on a child that stays pending; require one poll, no sleep, and return the timeout."""
        process = mock.Mock(pid=42, returncode=None, args=["fixture"])
        with (
            mock.patch.object(os, "waitpid", return_value=(0, 0)) as wait,
            mock.patch.object(time, "sleep") as sleep,
            self.assertRaises(subprocess.TimeoutExpired) as ctx,
        ):
            wait_child_status(process, deadline, AssertionError, clock=clock)
        wait.assert_called_once_with(42, os.WNOHANG)
        sleep.assert_not_called()
        return process, ctx.exception

    def test_wait_child_status_stops_at_deadline(self) -> None:
        """An expired deadline stops polling a pending child even with poll slots left."""
        clock = mock.Mock(side_effect=[0.0, 0.02, 0.02, 0.02, 0.02])
        process, error = self.pending_child_timeout(0.02, clock)
        self.assertEqual(str(error), "Command '['fixture']' timed out after 0.02 seconds")
        self.assertIsNone(process.returncode)

    def test_wait_child_status_polls_once_after_expiry(self) -> None:
        """An already expired deadline still polls once and reports a zero timeout."""
        process, error = self.pending_child_timeout(10.0, lambda: 11.0)
        self.assertEqual(str(error), "Command '['fixture']' timed out after 0 seconds")
        self.assertIsNone(process.returncode)

    def test_wait_child_status_honors_deadline_after_caller_delay(self) -> None:
        """A budget sampled just before a caller stalls cannot extend the wait."""
        deadline = 10.0
        clock = mock.Mock(side_effect=[9.0, 11.0, 11.0])
        self.assertEqual(seconds_left(deadline, clock), 1.0)
        _, error = self.pending_child_timeout(deadline, clock)
        self.assertEqual(error.timeout, 0)

    def test_wait_child_status_stops_at_poll_limit(self) -> None:
        """A stalled clock still allows only the configured number of polls."""
        process = mock.Mock(pid=42, returncode=None, args=["fixture"])
        with (
            mock.patch.object(os, "waitpid", side_effect=[(0, 0)] * 3) as wait,
            mock.patch.object(time, "sleep") as sleep,
            self.assertRaises(subprocess.TimeoutExpired) as ctx,
        ):
            wait_child_status(process, 0.02, AssertionError, clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "Command '['fixture']' timed out after 0.02 seconds")
        self.assertEqual(wait.call_args_list, [mock.call(42, os.WNOHANG)] * 3)
        self.assertEqual(sleep.call_args_list, [mock.call(0.01)] * 2)

    def test_wait_child_status_passes_over_a_stopped_child(self) -> None:
        """A traced child's stop status leaves the wait pending until a terminal status."""
        process = mock.Mock(pid=42, returncode=None, args=["fixture"])
        stopped = (signal.SIGSTOP << 8) | 0x7f
        with (
            mock.patch.object(os, "waitpid", side_effect=[(42, stopped), (42, signal.SIGKILL)]) as wait,
            mock.patch.object(time, "sleep"),
        ):
            self.assertEqual(wait_child_status(process, 0.01, AssertionError, clock=lambda: 0.0), -signal.SIGKILL)
        self.assertEqual(process.returncode, -signal.SIGKILL)
        self.assertEqual(wait.call_args_list, [mock.call(42, os.WNOHANG)] * 2)

    def test_wait_child_status_records_signal_on_first_poll(self) -> None:
        """A terminal signal status returns and is cached on the first poll."""
        process = mock.Mock(pid=42, returncode=None)
        with mock.patch.object(os, "waitpid", return_value=(42, signal.SIGKILL)) as wait:
            self.assertEqual(wait_child_status(process, 0.0, AssertionError, clock=lambda: 0.0), -signal.SIGKILL)
        self.assertEqual(process.returncode, -signal.SIGKILL)
        wait.assert_called_once_with(42, os.WNOHANG)

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_fixture_launchers_refuse_ignored_sigchld_before_launch(self) -> None:
        """Verify launch refusal in isolation or in a runner already using SIG_IGN."""
        require_fixture_pread()
        if signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN:
            self.assert_fixture_launchers_refuse_ignored_sigchld()
        else:
            result = run_child_exit_fixture(
                "signal.SIG_IGN", "scanner.ChildStatusTests().assert_fixture_launchers_refuse_ignored_sigchld()",
            )
            self.assertEqual(result, "")

    def assert_fixture_launchers_refuse_ignored_sigchld(self) -> None:
        """Check each fixture's exact refusal without starting a child."""
        fixture = ScanWorkerTests()
        env = fixture.git_fixture_environment()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cases = (
                ("child exit", lambda: run_child_exit_fixture("signal.SIG_DFL", "sys.exit(3)")),
                ("fixture Git", lambda: fixture.run_fixture_git(root, env, "status")),
                ("fixture paths", lambda: fixture.list_fixture_paths(root, env)),
                ("group child", lambda: self.enterContext(fixture.blocked_group_child(0))),
            )
            for label, invoke in cases:  # Bounded by the four fixture launchers.
                with (
                    self.subTest(launcher=label),
                    mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected fixture launch")) as start,
                ):
                    with self.assertRaises(AssertionError) as ctx:
                        invoke()
                    self.assertEqual(str(ctx.exception), "cannot start child process with SIGCHLD set to SIG_IGN")
                    start.assert_not_called()

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_mock_waitable_popen_preserves_ignored_sigchld(self) -> None:
        """Check the mock with SIG_IGN in a fixture child or in the SIG_IGN wrapper."""
        require_fixture_pread()
        if signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN:
            self.assert_mock_waitable_popen_preserves_ignored_sigchld()
            return
        result = run_child_exit_fixture(
            "signal.SIG_IGN", "scanner.ChildStatusTests().assert_mock_waitable_popen_preserves_ignored_sigchld()",
        )
        self.assertEqual(result, "")

    def assert_mock_waitable_popen_preserves_ignored_sigchld(self) -> None:
        """Compare SIGCHLD reads before and inside the mock and verify that capture launches."""
        before = signal.getsignal(signal.SIGCHLD)
        self.assertEqual(before, signal.SIG_IGN)
        with (
            mock_waitable_popen() as launch,
            mock.patch.dict(globals(), {"wait_child_status": mock.Mock(return_value=0)}),
        ):
            self.assertEqual(signal.getsignal(signal.SIGCHLD), before)
            self.assertEqual(capture_fixture_child(["fixture"]).returncode, 0)
        launch.assert_called_once()

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_child_exit_fixture_rejects_reaped_success_and_failure(self) -> None:
        """A foreign reap rejects either status before reading either capture stream or signalling."""
        skip_if_sigchld_ignored()
        require_fixture_pread()
        popen = subprocess.Popen
        for status in (0, 3):  # Bounded by the two fixture exit statuses.
            with self.subTest(status=status):
                with (
                    tempfile.TemporaryFile() as stdout,
                    tempfile.TemporaryFile() as stderr,
                    mock.patch.object(tempfile, "TemporaryFile", side_effect=[stdout, stderr]),
                    mock.patch.object(stdout, "read", wraps=stdout.read) as stdout_read,
                    mock.patch.object(stderr, "read", wraps=stderr.read) as stderr_read,
                    mock.patch.object(os, "pread", wraps=os.pread) as pread,
                    mock.patch.object(popen, "kill") as kill,
                    mock.patch.object(popen, "send_signal") as send_signal,
                    mock.patch.object(os, "kill") as kill_pid,
                    reap_fixture_child_after_launch(True),
                    self.assertRaises(AssertionError) as ctx,
                ):
                    run_child_exit_fixture("signal.SIG_DFL", f"print('ok'); sys.exit({status})")
                self.assertEqual(str(ctx.exception), "child process exit status was lost")
                self.assertIsInstance(ctx.exception.__cause__, ChildProcessError)
                self.assertEqual(ctx.exception.__cause__.errno, errno.ECHILD)
                self.assertEqual((stdout_read.call_count, stderr_read.call_count, pread.call_count), (0, 0, 0))
                kill.assert_not_called()
                send_signal.assert_not_called()
                kill_pid.assert_not_called()

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_child_exit_fixture_returns_output_only_for_success(self) -> None:
        """A real exit 3 reports status and captured bytes, and exit 0 returns text."""
        skip_if_sigchld_ignored()
        with self.assertRaises(subprocess.CalledProcessError) as ctx:
            run_child_exit_fixture("signal.SIG_DFL", "print('ok'); sys.exit(3)")
        self.assertEqual(ctx.exception.returncode, 3)
        self.assertEqual(ctx.exception.stdout, b"ok\n")
        self.assertEqual(run_child_exit_fixture("signal.SIG_DFL", "print('ok'); sys.exit(0)"), "ok\n")

    def test_fixture_capture_bounds_both_output_streams(self) -> None:
        """Accept each stream at the cap and diagnose an excess byte from either stream."""
        skip_if_sigchld_ignored()
        stub = ScanWorkerTests.stub
        with mock.patch.dict(globals(), {"MAX_FIXTURE_OUTPUT_BYTES": 2}):
            output = capture_fixture_child(stub("import sys; sys.stdout.write('ab'); sys.stderr.write('cd')"))
            self.assertEqual((output.stdout, output.stderr), (b"ab", b"cd"))
            for stream in ("stdout", "stderr"):  # Bounded by the two captured streams.
                with self.subTest(stream=stream):
                    with self.assertRaises(AssertionError) as ctx:
                        capture_fixture_child(stub(f"import sys; sys.{stream}.write('abc')"))
                    self.assertEqual(str(ctx.exception), "fixture child output exceeds 2 bytes per stream")

    def test_fixture_capture_resumes_short_reads_within_each_stream_cap(self) -> None:
        """After a verified exit, bound each request and the total read from each stream."""
        require_fixture_pread()
        pread = os.pread
        process = mock.Mock(pid=42, returncode=None)
        requests: dict[int, list[tuple[int, int, int]]] = {}

        def short_read(fd: int, size: int, offset: int) -> bytes:
            """Record the request and force a short read at the beginning of each stream."""
            self.assertEqual(process.returncode, 0)
            self.assertLessEqual(size, 3)
            data = pread(fd, min(size, 1) if offset == 0 else size, offset)
            requests[fd].append((size, offset, len(data)))
            return data

        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            for stream, data in ((stdout, b"ab"), (stderr, b"cdef")):  # Bounded by the two capture streams.
                self.assertEqual(stream.write(data), len(data))
                stream.flush()
                requests[stream.fileno()] = []
            stdout_reads, stderr_reads = requests[stdout.fileno()], requests[stderr.fileno()]
            with (
                mock.patch.dict(globals(), {"MAX_FIXTURE_OUTPUT_BYTES": 2}),
                mock.patch.object(tempfile, "TemporaryFile", side_effect=[stdout, stderr]),
                mock_waitable_popen(return_value=process),
                mock.patch.object(os, "waitpid", return_value=(process.pid, 0)),
                mock.patch.object(os, "pread", side_effect=short_read),
                self.assertRaises(AssertionError) as ctx,
            ):
                capture_fixture_child(["fixture"])
        self.assertEqual(str(ctx.exception), "fixture child output exceeds 2 bytes per stream")
        self.assertEqual(stdout_reads, [(3, 0, 1), (2, 1, 1), (1, 2, 0)])
        self.assertEqual(stderr_reads, [(3, 0, 1), (2, 1, 2)])
        for stream_reads in requests.values():  # Bounded by the two capture descriptors.
            self.assertLessEqual(sum(count for _, _, count in stream_reads), 3)

    def mock_fixture_capture_reads(
        self, advance_at: tuple[str, int | None], new_time: float, *, stderr_payload: bytes = b"cd",
    ) -> tuple[mock.Mock, int, int]:
        """Advance the clock at a one-byte read offset or at stderr descriptor lookup for None."""
        require_fixture_pread()
        out_file = self.enterContext(tempfile.TemporaryFile())
        err_file = self.enterContext(tempfile.TemporaryFile())
        stdout, stderr = out_file.fileno(), err_file.fileno()
        files = {stdout: ("stdout", b"ab"), stderr: ("stderr", stderr_payload)}
        process = mock.Mock(pid=42, returncode=None)
        clock = mock.Mock(return_value=0.0)
        cleanup = mock.Mock()

        def stderr_descriptor() -> int:
            """Resolve the descriptor and advance the clock when selected."""
            if advance_at == ("stderr", None):
                clock.return_value = new_time
            return stderr

        def pread(fd: int, size: int, offset: int) -> bytes:
            """Check that the child is reaped, then return one byte or EOF."""
            self.assertEqual(process.returncode, 0)
            stream, data = files[fd]
            if (stream, offset) == advance_at:
                clock.return_value = new_time
            return data[offset:offset + min(size, 1)]

        self.enterContext(mock.patch.object(tempfile, "TemporaryFile", side_effect=[out_file, err_file]))
        self.enterContext(mock.patch.object(err_file, "fileno", side_effect=stderr_descriptor))
        self.enterContext(mock_waitable_popen(return_value=process))
        self.enterContext(mock.patch.object(os, "waitpid", return_value=(process.pid, 0)))
        self.enterContext(mock.patch.object(time, "monotonic", clock))
        self.enterContext(mock.patch.dict(globals(), {"MAX_FIXTURE_OUTPUT_BYTES": 2, "finish_fixture_child": cleanup}))
        reads = self.enterContext(mock.patch.object(os, "pread", side_effect=pread))
        self.addCleanup(cleanup.assert_not_called)
        return reads, stdout, stderr

    def test_fixture_capture_stops_stdout_reads_at_deadline(self) -> None:
        """An expired first short stdout read prevents the next read on either stream."""
        reads, stdout, _ = self.mock_fixture_capture_reads(("stdout", 0), SCAN_DEADLINE_SECONDS + 1)
        with self.assertRaises(AssertionError) as ctx:
            capture_fixture_child(["fixture"])
        self.assertEqual(str(ctx.exception), "fixture child capture deadline exceeded while reading stdout")
        reads.assert_called_once_with(stdout, 3, 0)

    def assert_capture_stops_before_stderr(
        self, advance_at: tuple[str, int | None], new_time: float, *, stderr_payload: bytes = b"cd",
    ) -> None:
        """Expect the stderr deadline failure after the three stdout reads and no stderr read."""
        reads, stdout, _ = self.mock_fixture_capture_reads(advance_at, new_time, stderr_payload=stderr_payload)
        with self.assertRaises(AssertionError) as ctx:
            capture_fixture_child(["fixture"])
        self.assertEqual(str(ctx.exception), "fixture child capture deadline exceeded while reading stderr")
        self.assertEqual(reads.call_args_list, [mock.call(stdout, 3, 0), mock.call(stdout, 2, 1), mock.call(stdout, 1, 2)])

    def test_fixture_capture_checks_deadline_before_reading_stderr(self) -> None:
        """If stdout reaches EOF after expiry, stderr is never read."""
        self.assert_capture_stops_before_stderr(("stdout", 2), SCAN_DEADLINE_SECONDS + 1)

    def test_fixture_capture_checks_deadline_after_resolving_stderr_descriptor(self) -> None:
        """Reaching the deadline during descriptor lookup prevents even an empty stderr read."""
        self.assert_capture_stops_before_stderr(("stderr", None), SCAN_DEADLINE_SECONDS, stderr_payload=b"")

    def test_fixture_capture_stops_stderr_reads_at_deadline(self) -> None:
        """An expired first short stderr read prevents a second stderr read."""
        reads, stdout, stderr = self.mock_fixture_capture_reads(("stderr", 0), SCAN_DEADLINE_SECONDS + 1)
        with self.assertRaises(AssertionError) as ctx:
            capture_fixture_child(["fixture"])
        self.assertEqual(str(ctx.exception), "fixture child capture deadline exceeded while reading stderr")
        self.assertEqual(reads.call_args_list, [
            mock.call(stdout, 3, 0), mock.call(stdout, 2, 1), mock.call(stdout, 1, 2), mock.call(stderr, 3, 0),
        ])

    def test_fixture_capture_returns_both_streams_just_before_deadline(self) -> None:
        """Both streams can reach the byte cap at the last representable time before expiry."""
        self.mock_fixture_capture_reads(("stdout", 0), math.nextafter(SCAN_DEADLINE_SECONDS, 0.0))
        output = capture_fixture_child(["fixture"])
        self.assertEqual((output.stdout, output.stderr), (b"ab", b"cd"))

    def capture_with_shifted_stdout(self, cap: int) -> subprocess.CompletedProcess[bytes]:
        """Move a duplicate of stdout to EOF before capture and after any attempted rewind."""
        require_fixture_pread()
        wait_status = wait_child_status
        with tempfile.TemporaryFile(buffering=0) as stdout, tempfile.TemporaryFile() as stderr:
            with os.fdopen(os.dup(stdout.fileno()), "rb", buffering=0) as duplicate:
                seek = stdout.seek

                def shift_after_wait(*args: object, **kwargs: object) -> int:
                    """Verify the exit and move the shared position before the consumer reads."""
                    status = wait_status(*args, **kwargs)
                    self.assertEqual(os.lseek(duplicate.fileno(), 0, os.SEEK_END), 3)
                    return status

                def shift_after_rewind(offset: int) -> int:
                    """Model a descriptor holder moving the offset between seek and read."""
                    result = seek(offset)
                    self.assertEqual(os.lseek(duplicate.fileno(), 0, os.SEEK_END), 3)
                    return result

                with (
                    mock.patch.dict(globals(), {"MAX_FIXTURE_OUTPUT_BYTES": cap, "wait_child_status": shift_after_wait}),
                    mock.patch.object(tempfile, "TemporaryFile", side_effect=[stdout, stderr]),
                    mock.patch.object(stdout, "seek", side_effect=shift_after_rewind),
                ):
                    return capture_fixture_child(ScanWorkerTests.stub("print('abc', end='')"))

    def test_fixture_capture_ignores_shared_offset_at_eof(self) -> None:
        """Length three overflows a cap of two and is captured at a cap of three."""
        skip_if_sigchld_ignored()
        with self.assertRaises(AssertionError) as ctx:
            self.capture_with_shifted_stdout(2)
        self.assertEqual(str(ctx.exception), "fixture child output exceeds 2 bytes per stream")
        self.assertEqual(self.capture_with_shifted_stdout(3).stdout, b"abc")

    def wait_for_fixture_exit(self, pid: int, clock: Callable[[], float]) -> None:
        """Observe a waitable exit within the fixture budget without consuming its status."""
        limit = int(SCAN_DEADLINE_SECONDS / CHILD_STATUS_POLL_SECONDS)
        deadline = clock() + SCAN_DEADLINE_SECONDS
        for _ in range(limit):  # Bounded by the poll count and the real monotonic deadline.
            if clock() >= deadline:
                break
            if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                if clock() < deadline:
                    return
                break
            remaining = deadline - clock()
            if remaining <= 0:
                break
            time.sleep(min(remaining, CHILD_STATUS_POLL_SECONDS))
        self.fail("fixture did not exit before the first poll failed")

    def assert_fixture_wait_error_reaped(self, *, child_exits: bool) -> None:
        """Inject EIO into the first poll and verify the owned child's real reap status."""
        require_fixture_pread()
        popen, waitpid = subprocess.Popen, os.waitpid
        real_monotonic = time.monotonic
        first_error = OSError(errno.EIO, "fixture poll failure")
        clock = mock.Mock(return_value=10.0)
        deadline = 10.0 + SCAN_DEADLINE_SECONDS
        wait_status = mock.Mock(wraps=wait_child_status)
        child = None
        # The pending child waits for the test to close its pipe, even if the runner pauses.
        code = "pass" if child_exits else "import sys; sys.stdin.buffer.read(1)"

        def launch(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            """Hold the child's stdin open and register cleanup if the assertion fails."""
            nonlocal child
            child = popen(*args, stdin=subprocess.PIPE, **kwargs)
            assert child.stdin is not None
            self.addCleanup(ScanWorkerTests.reap_fixture, child)
            self.addCleanup(child.stdin.close)
            return child

        def first_poll_error(pid: int, flags: int) -> tuple[int, int]:
            """Expire the capture budget on EIO, optionally observing a waitable exit first."""
            if polls.call_count == 1:
                if child_exits:
                    self.wait_for_fixture_exit(pid, real_monotonic)
                clock.return_value = deadline
                raise first_error
            return waitpid(pid, flags)

        with (
            mock.patch.object(time, "monotonic", clock),
            mock.patch.dict(globals(), {"wait_child_status": wait_status}),
            mock.patch.object(subprocess, "Popen", side_effect=launch) as start,
            mock.patch.object(popen, "kill", autospec=True, side_effect=popen.kill) as kill,
            mock.patch.object(os, "waitpid", side_effect=first_poll_error) as polls,
            self.assertRaises(OSError) as ctx,
        ):
            capture_fixture_child(ScanWorkerTests.stub(code))
        self.assertIs(ctx.exception, first_error)
        start.assert_called_once()
        assert child is not None
        expected_waits = [mock.call(child, deadline, AssertionError, clock=clock)] * 2
        if child_exits:
            kill.assert_not_called()
        else:
            kill.assert_called_once_with(child)
            expected_waits.append(mock.call(child, deadline + WORKER_REAP_SECONDS, AssertionError, clock=clock))
        self.assertEqual(wait_status.call_args_list, expected_waits)
        self.assertEqual(child.returncode, 0 if child_exits else -signal.SIGKILL)
        with self.assertRaises(ChildProcessError):
            waitpid(child.pid, os.WNOHANG)

    def test_fixture_capture_kills_pending_child_after_wait_error(self) -> None:
        """EIO propagates unchanged after one kill and a bounded reap of the pending child."""
        skip_if_sigchld_ignored()
        self.assert_fixture_wait_error_reaped(child_exits=False)

    @unittest.skipUnless(hasattr(os, "waitid"), "observing an exit without reaping requires os.waitid")
    def test_fixture_capture_reaps_exit_after_wait_error_without_signalling(self) -> None:
        """The retry reaps an already exited child without sending any signal."""
        skip_if_sigchld_ignored()
        self.assert_fixture_wait_error_reaped(child_exits=True)

    def test_fixture_capture_notes_retry_timeout_on_first_wait_error(self) -> None:
        """Keep the initial EIO with the exact retry timeout note after a successful reap."""
        process = mock.Mock(pid=42, returncode=None, args=["fixture"])
        first_error = OSError(errno.EIO, "fixture poll failure")
        clock = mock.Mock(side_effect=[10, 40, 40, 40, 41, 43])
        with (
            mock_waitable_popen(return_value=process),
            mock.patch.object(time, "monotonic", clock),
            mock.patch.object(os, "waitpid", side_effect=[first_error, (0, 0), (42, signal.SIGKILL)]),
            self.assertRaises(OSError) as ctx,
        ):
            capture_fixture_child(process.args)
        self.assertIs(ctx.exception, first_error)
        self.assertEqual(getattr(ctx.exception, "__notes__", []), [
            "fixture child status retry failed: Command '['fixture']' timed out after 0 seconds",
        ])
        process.kill.assert_called_once_with()
        self.assertEqual(process.returncode, -signal.SIGKILL)

    def test_fixture_capture_keeps_first_error_when_retry_loses_status(self) -> None:
        """Loss on retry is recorded on the original error and suppresses signalling."""
        process = mock.Mock(pid=42, returncode=None)
        first_error = OSError(errno.EIO, "fixture poll failure")
        lost_error = ChildProcessError(errno.ECHILD, "fixture status consumed")
        with (
            mock_waitable_popen(return_value=process),
            mock.patch.object(os, "waitpid", side_effect=[first_error, lost_error]),
            self.assertRaises(OSError) as ctx,
        ):
            capture_fixture_child(["fixture"])
        self.assertIs(ctx.exception, first_error)
        self.assertEqual(process.returncode, LOST_CHILD_STATUS)
        self.assertEqual(ctx.exception.__notes__, ["fixture child status retry failed: child process exit status was lost"])
        process.kill.assert_not_called()

    def test_fixture_capture_attempts_reap_when_signalling_fails(self) -> None:
        """Attach retry, signal, reap, and file-close errors to the original wait error."""
        process = mock.Mock(returncode=None)
        first_error = OSError(errno.EIO, "fixture poll failure")
        signal_error = OSError(errno.EPERM, "fixture signal failure")
        process.kill.side_effect = signal_error
        cleanup = subprocess.TimeoutExpired(["fixture"], WORKER_REAP_SECONDS)
        wait = mock.Mock(side_effect=[first_error, first_error, cleanup])
        clock = mock.Mock(return_value=10)
        close_error = OSError(errno.ENOSPC, "fixture close failure")
        with (
            tempfile.TemporaryFile() as stdout,
            tempfile.TemporaryFile() as stderr,
            mock.patch.object(tempfile, "TemporaryFile", side_effect=[stdout, stderr]),
            mock.patch.object(stdout, "close", side_effect=close_error),
            mock.patch.object(time, "monotonic", clock),
            mock.patch.dict(globals(), {"wait_child_status": wait}),
            mock_waitable_popen(return_value=process),
            self.assertRaises(OSError) as ctx,
        ):
            capture_fixture_child(["fixture"])
        self.assertIs(ctx.exception, first_error)
        self.assertEqual(ctx.exception.__notes__, [
            f"fixture child status retry failed: {first_error}",
            f"fixture child signal failed: {signal_error}",
            f"fixture child exit status unavailable after cleanup: {cleanup}",
            f"fixture child could not close its output file: {close_error}",
        ])
        self.assertEqual(wait.call_args_list, [
            mock.call(process, 40, AssertionError, clock=clock),
            mock.call(process, 40, AssertionError, clock=clock),
            mock.call(process, 12, AssertionError, clock=clock),
        ])
        process.kill.assert_called_once_with()

    def test_fixture_capture_records_status_consumed_inside_kill(self) -> None:
        """Keep the wait failure and both notes when the signalling poll sees a foreign reap."""
        skip_if_sigchld_ignored()
        popen = subprocess.Popen
        kill = popen.kill
        waitpid = os.waitpid
        first_error = OSError(errno.EIO, "fixture poll failure")
        argv = ScanWorkerTests.stub("raise SystemExit(3)")

        def launch(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            """Keep the real fixture owned even if capture misses its cleanup."""
            process = popen(*args, **kwargs)
            self.addCleanup(ScanWorkerTests.reap_fixture, process)
            return process

        def inject_wait_error(pid: int, flags: int) -> tuple[int, int]:
            """Fail the first poll, report pending on retry, and allow the foreign reap."""
            if polls.call_count == 1:
                raise first_error
            if polls.call_count == 2:
                return (0, 0)
            return waitpid(pid, flags)

        def foreign_reap_then_kill(process: subprocess.Popen[bytes]) -> None:
            """Consume the child's status immediately before CPython's signalling poll."""
            with mock.patch.dict(globals(), {"SCAN_DEADLINE_SECONDS": WORKER_REAP_SECONDS}):
                self.assertEqual(consume_fixture_status(process), 3)
            kill(process)
            self.assertEqual(process.returncode, 0)

        with (
            mock.patch.dict(globals(), {"SCAN_DEADLINE_SECONDS": 0.0}),
            mock.patch.object(os, "waitpid", side_effect=inject_wait_error) as polls,
            mock.patch.object(popen, "kill", autospec=True, side_effect=foreign_reap_then_kill) as cleanup,
            mock.patch.object(subprocess, "Popen", side_effect=launch),
            mock.patch.object(os, "kill") as signal_pid,
            self.assertRaises(OSError) as ctx,
        ):
            capture_fixture_child(argv)
        self.assertIs(ctx.exception, first_error)
        self.assertEqual(ctx.exception.__notes__, [
            f"fixture child status retry failed: Command '{argv}' timed out after 0 seconds",
            "fixture child exit status could not be verified during signalling",
        ])
        cleanup.assert_called_once()
        self.assertEqual(cleanup.call_args.args[0].returncode, LOST_CHILD_STATUS)
        signal_pid.assert_not_called()

    def test_fixture_capture_skips_without_pread_before_launch(self) -> None:
        """Refuse the fixture before launch if positional reads are unavailable."""
        with (
            mock.patch.dict(vars(os)),
            mock.patch.object(subprocess, "Popen") as start,
            self.assertRaises(unittest.SkipTest) as ctx,
        ):
            vars(os).pop("pread", None)
            capture_fixture_child(["fixture"])
        self.assertEqual(str(ctx.exception), "fixture capture requires os.pread")
        start.assert_not_called()

    def test_fixture_capture_timeout_kills_and_reaps_within_cleanup_budget(self) -> None:
        """A pending status at both deadline polls triggers one kill and a bounded reap."""
        process = mock.Mock(pid=42, returncode=None, args=["fixture"])
        clock = mock.Mock(side_effect=[10, 40, 40, 40, 40, 41, 43])
        wait_status = mock.Mock(wraps=wait_child_status)
        with (
            mock.patch.object(time, "monotonic", clock),
            mock_waitable_popen(return_value=process),
            mock.patch.object(os, "waitpid", side_effect=[(0, 0), (0, 0), (42, signal.SIGKILL)]) as wait,
            mock.patch.object(time, "sleep") as sleep,
            mock.patch.dict(globals(), {"wait_child_status": wait_status}),
            self.assertRaises(subprocess.TimeoutExpired) as ctx,
        ):
            capture_fixture_child(process.args)
        self.assertEqual(str(ctx.exception), "Command '['fixture']' timed out after 0 seconds")
        self.assertEqual(process.returncode, -signal.SIGKILL)
        self.assertEqual(wait.call_args_list, [mock.call(42, os.WNOHANG)] * 3)
        self.assertEqual(wait_status.call_args_list, [
            mock.call(process, 40, AssertionError, clock=clock),
            mock.call(process, 40, AssertionError, clock=clock),
            mock.call(process, 43, AssertionError, clock=clock),
        ])
        process.kill.assert_called_once_with()
        sleep.assert_not_called()


@unittest.skipUnless(os.name == "posix" and hasattr(os, "pread"), "fake Git tests require a POSIX shell and os.pread")
class GitCommandTests(unittest.TestCase):
    """Exercise Git enumeration with real and mocked children."""

    @staticmethod
    @contextmanager
    def fake_git(body: str) -> Iterator[pathlib.Path]:
        """Run a non-executable Git fixture script through /bin/sh."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            script = root / "git"
            script.write_text(f"{body}\n", encoding="ascii")
            script.chmod(0o600)
            with (
                mock.patch.dict(globals(), {"GIT_ARGV": ("/bin/sh", str(script))}),
                mock.patch.dict(os.environ, {"PATH": f"{tmp}{os.pathsep}{os.defpath}"}, clear=True),
            ):
                yield root

    @staticmethod
    def git_exit_fixture(disposition: str, status: int, *, foreign_reaper: bool = False) -> str:
        """Report enumeration's result, marker and signal attempts in an isolated interpreter."""
        return run_child_exit_fixture(disposition, r"""
body = rf": > started; printf 'a.py\000'; exit {sys.argv[2]}"
popen = subprocess.Popen
with (
    scanner.GitCommandTests.fake_git(body) as root,
    scanner.reap_fixture_child_after_launch(sys.argv[3] == "True"),
    mock.patch.object(os, "kill") as kill,
    mock.patch.object(popen, "send_signal") as send_signal,
):
    try:
        paths = scanner.tracked_python_paths(root, time.monotonic() + scanner.SCAN_DEADLINE_SECONDS)
    except OSError as exc:
        print(type(exc).__name__, exc)
    except subprocess.CalledProcessError as exc:
        print(type(exc).__name__, exc.returncode)
    else:
        print(paths, oct(stat.S_IMODE((root / "git").stat().st_mode)))
    print((root / "started").exists())
    print(kill.call_count, send_signal.call_count)
""", str(status), str(foreign_reaper))

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_git_refuses_ignored_sigchld_without_launching(self) -> None:
        """Refuse ignored SIGCHLD before Git can write a marker or lose its failure status."""
        skip_if_sigchld_ignored()
        self.assertEqual(
            self.git_exit_fixture("signal.SIG_IGN", 3),
            "OSError cannot start child process with SIGCHLD set to SIG_IGN\nFalse\n0 0\n",
        )

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_git_reports_nonzero_exit_with_python_sigchld_handler(self) -> None:
        """With a Python signal handler, reject the path despite receiving it from Git."""
        skip_if_sigchld_ignored()
        self.assertEqual(self.git_exit_fixture("lambda *_: None", 3), "CalledProcessError 3\nTrue\n0 0\n")

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_git_returns_paths_with_default_sigchld(self) -> None:
        """With default SIGCHLD, accept the path from the non-executable script."""
        skip_if_sigchld_ignored()
        self.assertEqual(self.git_exit_fixture("signal.SIG_DFL", 0), "['a.py'] 0o600\nTrue\n0 0\n")

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_git_rejects_lost_exit_status_without_signalling(self) -> None:
        """A foreign reaper makes both successful and failing Git output unusable."""
        skip_if_sigchld_ignored()
        for status in (0, 3):  # Bounded by the two exit statuses.
            with self.subTest(status=status):
                self.assertEqual(
                    self.git_exit_fixture("signal.SIG_DFL", status, foreign_reaper=True),
                    "OSError child process exit status was lost\nTrue\n0 0\n",
                )

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_git_reports_nonzero_exit_with_default_sigchld(self) -> None:
        """Without a foreign reaper, preserve exit three as a CalledProcessError."""
        skip_if_sigchld_ignored()
        self.assertEqual(self.git_exit_fixture("signal.SIG_DFL", 3), "CalledProcessError 3\nTrue\n0 0\n")

    def test_git_wait_times_out_with_stdout_open(self) -> None:
        """A timed-out Git child is killed and reaped with the distinct wait budgets."""
        skip_if_sigchld_ignored()
        popen = subprocess.Popen
        wait = popen.wait

        def cleanup(process: subprocess.Popen[bytes]) -> None:
            """Reap the fixture if the code under test leaves it running, then close its pipe."""
            assert process.stdin is not None
            with process.stdin:
                if process.returncode is None:
                    process.kill()
                    wait(process, timeout=WORKER_REAP_SECONDS)

        def launch(command: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
            """Keep the child blocked on a pipe while the fixture holds its write end open."""
            process = popen(command, stdin=subprocess.PIPE, **kwargs)
            self.addCleanup(cleanup, process)
            return process

        with (
            self.fake_git("exec cat") as root,
            mock.patch.object(popen, "wait", autospec=True, side_effect=wait) as waits,
            mock.patch.object(subprocess, "Popen", side_effect=launch),
            self.assertRaises(subprocess.TimeoutExpired) as ctx,
        ):
            tracked_python_paths(root, 3.0, clock=lambda: 2.5)
        waits.assert_called_once_with(mock.ANY, timeout=WORKER_REAP_SECONDS)
        process = waits.call_args.args[0]
        self.assertEqual(ctx.exception.cmd, ["/bin/sh", str(root / "git"), "ls-files", "-z", "--deduplicate"])
        self.assertEqual(ctx.exception.timeout, 0.5)
        self.assertEqual(process.returncode, -signal.SIGKILL)

    def test_git_reads_one_nul_terminated_path_after_success(self) -> None:
        """A successful Git child returns one NUL-terminated path through a closed-after-use file."""
        skip_if_sigchld_ignored()
        with (
            self.fake_git(r"printf 'a.py\000'") as root,
            mock.patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch,
        ):
            self.assertEqual(tracked_python_paths(root, time.monotonic() + SCAN_DEADLINE_SECONDS), ["a.py"])
        output = launch.call_args.kwargs["stdout"]
        self.assertIsInstance(output, io.IOBase)
        self.assertTrue(output.closed)

    def test_git_reads_from_zero_even_if_a_stdout_holder_seeks(self) -> None:
        """Moving the shared offset before each short read preserves both tracked paths."""
        first = b"b.py\0"
        payload = first + b"a.py\0"
        output, _ = self.enterContext(completed_child_output(payload))
        fd = output.fileno()
        pread = os.pread
        read = output.read
        read_fd = os.read

        def move_before_pread(descriptor: int, size: int, offset: int) -> bytes:
            """Move the shared offset beyond the first path and return at most one path's worth of bytes."""
            os.lseek(fd, len(first), os.SEEK_SET)
            return pread(descriptor, min(size, len(first)), offset)

        def move_before_read(size: int = -1) -> bytes:
            """Move the shared offset beyond the first path before a file-object read."""
            os.lseek(fd, len(first), os.SEEK_SET)
            return read(size)

        def move_before_fd_read(descriptor: int, size: int) -> bytes:
            """Move the shared offset beyond the first path before a descriptor read."""
            os.lseek(fd, len(first), os.SEEK_SET)
            return read_fd(descriptor, size)

        with (
            mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_READS": 2}),
            mock.patch.object(output, "read", side_effect=move_before_read),
            mock.patch.object(os, "read", side_effect=move_before_fd_read),
            mock.patch.object(os, "pread", side_effect=move_before_pread) as reads,
        ):
            self.assertEqual(tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0), ["a.py", "b.py"])
        self.assertEqual(reads.call_args_list, [mock.call(fd, len(payload), 0), mock.call(fd, len(first), len(first))])

    def assert_size_check(self, *, changed: bool) -> None:
        """Expect the size-change refusal for changed output, else the single fixture path."""
        if not changed:
            self.assertEqual(tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0), ["a.py"])
            return
        with self.assertRaises(ValueError) as ctx:
            tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "tracked Python path output changed size")

    def test_git_rejects_output_growth_before_first_read(self) -> None:
        """Accept unchanged output and reject a one-byte or whole-path append before the first read."""
        payload = b"a.py\0"
        pread = os.pread

        for suffix in (b"", b"x", b"b.py\0"):  # Bounded by the three append cases.
            with self.subTest(suffix=suffix), completed_child_output(payload) as (output, process):
                fd = output.fileno()

                def append_before_read(descriptor: int, size: int, offset: int) -> bytes:
                    """Append the fixture suffix at the original end before the positional read."""
                    if suffix:
                        self.assertEqual(os.pwrite(descriptor, suffix, len(payload)), len(suffix))
                    return pread(descriptor, size, offset)

                with (
                    mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_BYTES": len(payload)}),
                    mock.patch.object(os, "pread", side_effect=append_before_read) as reads,
                ):
                    self.assert_size_check(changed=bool(suffix))

                self.assertEqual(reads.call_args_list, [mock.call(fd, len(payload), 0)])
                process.kill.assert_not_called()
                process.wait.assert_not_called()

    def test_git_rejects_output_resize_during_path_parsing(self) -> None:
        """Reject one-byte growth or shrinkage before the parser returns and accept an unchanged size."""
        payload = b"a.py\0"
        parse_paths = read_tracked_paths
        for size in (len(payload) - 1, len(payload), len(payload) + 1):  # Bounded by the three sizes.
            with self.subTest(size=size), completed_child_output(payload) as (output, process):

                def resize_before_return(data: bytes) -> list[str]:
                    """Parse the original bytes with the real parser, then resize the file before returning."""
                    paths = parse_paths(data)
                    output.truncate(size)
                    return paths

                parser = mock.Mock(side_effect=resize_before_return)
                with mock.patch.dict(globals(), {"read_tracked_paths": parser}):
                    self.assert_size_check(changed=size != len(payload))
                parser.assert_called_once_with(payload)
                self.assertEqual(process.mock_calls, [])

    def test_git_compares_raw_output_sizes(self) -> None:
        """With the parser stubbed, compare raw sizes even where the read bound truncates output."""
        pread = os.pread
        for payload, suffix in ((b"a.py\0x", b"y"), (b"a.py\0xy", b"")):  # Bounded by two suffix cases.
            with self.subTest(suffix=suffix), completed_child_output(payload):
                read_paths = mock.Mock(return_value=["a.py"])

                def append_before_read(fd: int, size: int, offset: int) -> bytes:
                    """Append the fixture suffix without moving the read offset."""
                    self.assertEqual(os.pwrite(fd, suffix, len(payload)), len(suffix))
                    return pread(fd, size, offset)

                with (
                    mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_BYTES": 5, "read_tracked_paths": read_paths}),
                    mock.patch.object(os, "pread", side_effect=append_before_read),
                ):
                    self.assert_size_check(changed=bool(suffix))
                read_paths.assert_called_once_with(b"a.py\0x")

    def test_git_output_byte_cap_boundary(self) -> None:
        """A complete path at five bytes passes and a second path already in the file exceeds the cap."""
        with mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_BYTES": 5}):
            with completed_child_output(b"a.py\0"):
                self.assertEqual(tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0), ["a.py"])
            with completed_child_output(b"a.py\0b.py\0"), self.assertRaises(ValueError) as ctx:
                tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "tracked Python path output exceeds 5 bytes")

    def test_git_short_reads_cannot_return_a_complete_prefix_at_the_read_cap(self) -> None:
        """A complete first path cannot pass when the read cap leaves a second path unread."""
        payload = b"a.py\0b.py\0"
        output, _ = self.enterContext(completed_child_output(payload))
        fd = output.fileno()
        pread = os.pread
        read_cap = len(b"a.py\0")

        def read_one(descriptor: int, size: int, offset: int) -> bytes:
            """Return at most one byte per positional read."""
            return pread(descriptor, min(size, 1), offset)

        with (
            mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_READS": read_cap}),
            mock.patch.object(os, "pread", side_effect=read_one) as reads,
            self.assertRaises(ValueError) as ctx,
        ):
            tracked_python_paths(ROOT, 10.0, clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "incomplete tracked Python path output")
        self.assertEqual(reads.call_args_list, [mock.call(fd, len(payload) - i, i) for i in range(read_cap)])

    def test_git_rejects_output_from_nonzero_exit(self) -> None:
        """Exit status three rejects otherwise valid Git output before stat, read, or parse."""
        skip_if_sigchld_ignored()
        read_paths = mock.Mock(wraps=read_tracked_paths)
        output = self.enterContext(tempfile.TemporaryFile())
        fd = output.fileno()
        with (
            self.fake_git(r"printf 'a.py\000'; exit 3") as root,
            mock.patch.dict(globals(), {"read_tracked_paths": read_paths}),
            mock.patch.object(tempfile, "TemporaryFile", return_value=output),
            mock.patch.object(os, "fstat", wraps=os.fstat) as stats,
            mock.patch.object(os, "pread", wraps=os.pread) as reads,
            self.assertRaises(subprocess.CalledProcessError) as ctx,
        ):
            tracked_python_paths(root, time.monotonic() + SCAN_DEADLINE_SECONDS)
        read_paths.assert_not_called()
        self.assertEqual(ctx.exception.returncode, 3)
        self.assertEqual(ctx.exception.cmd, ["/bin/sh", str(root / "git"), "ls-files", "-z", "--deduplicate"])
        self.assertEqual([call for call in stats.call_args_list if call.args[0] == fd], [])
        self.assertEqual([call for call in reads.call_args_list if call.args[0] == fd], [])


class ScanWorkerSupportTests(unittest.TestCase):
    """Check the platform predicate without starting a worker."""

    def test_process_group_support_requires_killpg_and_pread(self) -> None:
        """Either missing POSIX primitive prevents worker supervision."""
        self.assertEqual(supervised_scan_supported(), hasattr(os, "killpg") and hasattr(os, "pread"))
        for primitive in ("killpg", "pread"):
            with self.subTest(present=primitive):
                partial_os = types.ModuleType("partial_os")
                setattr(partial_os, primitive, mock.Mock())
                with mock.patch.dict(globals(), {"os": partial_os}):
                    self.assertFalse(supervised_scan_supported())


@unittest.skipUnless(supervised_scan_supported(), SUPERVISED_SCAN_SKIP_REASON)
class ScanWorkerTests(unittest.TestCase):
    """Cover worker output, the launch and wait deadline, and group cleanup."""

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_scan_worker_refuses_ignored_sigchld_without_launching(self) -> None:
        """Refuse ignored SIGCHLD before invoking the worker launcher."""
        skip_if_sigchld_ignored()
        result = run_child_exit_fixture("signal.SIG_IGN", """
with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected worker launch")) as launch:
    try:
        scanner.run_scan_worker(["fixture"])
    except AssertionError as exc:
        print(type(exc).__name__, exc)
    print(launch.call_count)
""")
        self.assertEqual(result, "AssertionError cannot start child process with SIGCHLD set to SIG_IGN\n0\n")

    @staticmethod
    def worker_exit_fixture(disposition: str, *, foreign_reaper: bool = False) -> str:
        """Report isolated worker supervision and any attempts to signal its child or group."""
        return run_child_exit_fixture(disposition, '''
popen = subprocess.Popen
argv = scanner.ScanWorkerTests.stub("print('[[],[]]')")
with (
    scanner.reap_fixture_child_after_launch(sys.argv[2] == "True"),
    mock.patch.object(os, "kill") as kill,
    mock.patch.object(popen, "send_signal") as send_signal,
    mock.patch.object(os, "killpg") as kill_group,
):
    try:
        print(scanner.run_scan_worker(argv))
    except AssertionError as exc:
        print(type(exc).__name__, exc)
    print(kill.call_count, send_signal.call_count, kill_group.call_count)
''', str(foreign_reaper))

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_scan_worker_rejects_lost_exit_status_without_signalling(self) -> None:
        """A reaped leader's valid protocol result still fails without process or group signalling."""
        skip_if_sigchld_ignored()
        self.assertEqual(
            self.worker_exit_fixture("signal.SIG_DFL", foreign_reaper=True),
            "AssertionError child process exit status was lost\n0 0 0\n",
        )

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_scan_worker_accepts_result_with_python_sigchld_handler(self) -> None:
        """A callable handler that leaves the status available permits successful supervision."""
        skip_if_sigchld_ignored()
        self.assertEqual(self.worker_exit_fixture("lambda *_: None"), "([], [])\n0 0 0\n")

    def test_stop_scan_worker_rejects_reserved_group_ids(self) -> None:
        """Reject groups zero and one before attempting to signal or wait."""
        for pid in (0, 1):  # Bounded by the two reserved group IDs.
            process = mock.Mock(pid=pid)
            with self.subTest(pid=pid), mock.patch.object(os, "killpg") as kill_group:
                with self.assertRaises(ValueError) as ctx:
                    stop_scan_worker(process)
                self.assertEqual(str(ctx.exception), f"invalid scan worker process group {pid}")
                kill_group.assert_not_called()
                process.wait.assert_not_called()

    def test_stop_scan_worker_signals_group_two(self) -> None:
        """Signal group two and wait for its leader within the cleanup bound."""
        process = mock.Mock(pid=2)
        with mock.patch.object(os, "killpg") as kill_group:
            stop_scan_worker(process)
        kill_group.assert_called_once_with(2, signal.SIGKILL)
        process.wait.assert_called_once_with(timeout=WORKER_REAP_SECONDS)

    def test_stop_scan_worker_waits_when_group_has_vanished(self) -> None:
        """Wait for the leader within the cleanup bound even when the signal finds no group."""
        process = mock.Mock(pid=2)
        with mock.patch.object(os, "killpg", side_effect=ProcessLookupError) as kill_group:
            stop_scan_worker(process)
        kill_group.assert_called_once_with(2, signal.SIGKILL)
        process.wait.assert_called_once_with(timeout=WORKER_REAP_SECONDS)

    @staticmethod
    def stub(code: str, *args: str) -> list[str]:
        """Run fixture source with the worker's isolated Python flags."""
        return [sys.executable, "-I", "-B", "-c", code, *args]

    @staticmethod
    def reap_fixture(process: subprocess.Popen[bytes]) -> None:
        """Kill a fixture that is still running and reap it within the cleanup bound."""
        if process.poll() is None:
            process.kill()
        process.wait(timeout=WORKER_REAP_SECONDS)

    def scan_fixture(self, output: bytes) -> tuple[list[str], list[str]]:
        """Run the repository scan with a worker that writes the supplied bytes."""
        worker = run_scan_worker
        argv = self.stub(f"import sys; sys.stdout.buffer.write({output!r})")
        with mock.patch.dict(globals(), {"run_scan_worker": lambda _argv: worker(argv)}):
            return scan_repository(ROOT)

    def test_normal_worker_returns_output(self) -> None:
        """A normally exited worker returns output from an unlinked regular file without a signal."""
        skip_if_sigchld_ignored()
        popen = subprocess.Popen

        def launch(argv: list[str], *, stdout: BinaryIO, start_new_session: bool) -> subprocess.Popen[bytes]:
            """Verify the worker destination before launching the real process."""
            self.assertNotEqual(stdout, subprocess.PIPE)
            file_stat = os.fstat(stdout.fileno())
            self.assertTrue(stat.S_ISREG(file_stat.st_mode))
            self.assertEqual(file_stat.st_nlink, 0)
            return popen(argv, stdout=stdout, start_new_session=start_new_session)

        with mock.patch.object(os, "killpg") as kill_group:
            with mock.patch.object(subprocess, "Popen", side_effect=launch):
                self.assertEqual(self.scan_fixture(b'[["worker result"],[]]\n'), (["worker result"], []))
        kill_group.assert_not_called()

    def mock_worker_output(
        self, output: bytes, *, process: mock.Mock | None = None, offset: int | None = None,
    ) -> None:
        """Supply output and an exited status without launching a process."""
        if process is None:
            process = mock.Mock(pid=42, returncode=None)

        def launch(argv: list[str], *, stdout: BinaryIO, start_new_session: bool) -> mock.Mock:
            """Fill the stdout descriptor and optionally reposition its shared offset."""
            fd = stdout.fileno()
            self.assertEqual(os.write(fd, output), len(output))
            if offset is not None:
                os.lseek(fd, offset, os.SEEK_SET)
            return process

        self.enterContext(mock_waitable_popen(side_effect=launch))
        self.enterContext(mock.patch.object(os, "waitpid", return_value=(process.pid, 0)))

    def test_worker_rejects_output_above_cap(self) -> None:
        """A valid result at the cap is accepted and one extra byte is refused."""
        skip_if_sigchld_ignored()
        result = b"[[],[]]\n"
        with mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": len(result)}):
            self.assertEqual(self.scan_fixture(result), ([], []))
            with self.assertRaises(AssertionError) as ctx:
                self.scan_fixture(result + b"x")
        self.assertEqual(str(ctx.exception), "scan worker output exceeds 8 bytes at tracked path enumeration")

    def test_worker_rejects_output_growth_after_initial_size_check(self) -> None:
        """A one-byte append before the first read invalidates an otherwise valid at-cap result."""
        pread = os.pread
        result = b"[[],[]]\n"
        cases = ((b"", "tracked path enumeration"), (b'START "a.py"\n', "'a.py'"))
        for progress, location in cases:
            with self.subTest(progress=progress):
                payload = progress + result
                self.mock_worker_output(payload)
                appended = False

                def append_before_read(fd: int, size: int, offset: int) -> bytes:
                    """Append one byte on the first read, leaving the following diagnostic read intact."""
                    nonlocal appended
                    if not appended:
                        self.assertEqual(os.lseek(fd, 0, os.SEEK_END), len(payload))
                        self.assertEqual(os.write(fd, b"x"), 1)
                        appended = True
                    return pread(fd, size, offset)

                with (
                    mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": len(payload)}),
                    mock.patch.object(os, "pread", side_effect=append_before_read),
                    self.assertRaises(AssertionError) as ctx,
                ):
                    run_scan_worker(["fixture"])
                self.assertEqual(str(ctx.exception), f"scan worker output changed size at {location}")

    def test_worker_rejects_output_resize_after_parsing(self) -> None:
        """Reject one-byte growth or shrinkage after parsing a valid at-cap result."""
        payload = b'START "a.py"\n[[],[]]\n'
        parse = parse_scan_output
        for size in (len(payload) - 1, len(payload) + 1):  # Bounded by two one-byte resizes.
            with self.subTest(size=size), completed_child_output(payload) as (output, _):

                def resize_after_parse(data: bytes) -> tuple[list[str], list[str]]:
                    """Parse the original bytes with the real parser before resizing the file."""
                    result = parse(data)
                    output.truncate(size)
                    return result

                parser = mock.Mock(side_effect=resize_after_parse)
                with (
                    mock.patch.dict(globals(), {
                        "parse_scan_output": parser, "MAX_WORKER_OUTPUT_BYTES": len(payload),
                    }),
                    self.assertRaises(AssertionError) as ctx,
                ):
                    run_scan_worker(["fixture"])
                parser.assert_called_once_with(payload)
                self.assertEqual(str(ctx.exception), "scan worker output changed size at 'a.py'")

    def test_worker_rejects_oversized_file_with_offset_at_a_valid_result(self) -> None:
        """The stat size rejects bytes hidden before a valid result at the shared offset."""
        self.mock_worker_output(b"xxxxxxxx[[],[]]\n", offset=8)
        with (
            mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": 8, "MAX_PROGRESS_TAIL_BYTES": 8}),
            mock.patch.object(os, "pread", wraps=os.pread) as pread,
        ):
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(["fixture"])
        self.assertEqual(str(ctx.exception), "scan worker output exceeds 8 bytes at tracked path enumeration")
        self.assertEqual(pread.call_args_list, [mock.call(mock.ANY, 8, 8), mock.call(mock.ANY, 1, 7)])

    def test_worker_reads_from_zero_even_if_a_stdout_holder_seeks(self) -> None:
        """A seek immediately before the body read does not change the result."""
        payload = b'START "a.py"\n[["hit"],[]]\n'
        self.mock_worker_output(payload)
        pread = os.pread
        read = os.read

        def move_before_pread(fd: int, size: int, offset: int) -> bytes:
            """Change the shared offset just before a positional read."""
            os.lseek(fd, 8, os.SEEK_SET)
            return pread(fd, size, offset)

        def move_before_read(fd: int, size: int) -> bytes:
            """Change the shared offset just before a sequential read."""
            os.lseek(fd, 8, os.SEEK_SET)
            return read(fd, size)

        with (
            mock.patch.object(os, "pread", side_effect=move_before_pread) as body,
            mock.patch.object(os, "read", side_effect=move_before_read),
        ):
            self.assertEqual(run_scan_worker(["fixture"]), (["hit"], []))
        body.assert_called_once_with(mock.ANY, len(payload), 0)

    def test_worker_collects_short_positional_reads(self) -> None:
        """A short read advances by the bytes received and still parses the whole result."""
        self.mock_worker_output(b"[[],[]]\n")
        pread = os.pread

        def short_read(fd: int, size: int, offset: int) -> bytes:
            """Return no more than three bytes per read."""
            return pread(fd, min(size, 3), offset)

        with mock.patch.object(os, "pread", side_effect=short_read) as reads:
            self.assertEqual(run_scan_worker(["fixture"]), ([], []))
        self.assertEqual(reads.call_args_list, [
            mock.call(mock.ANY, 8, 0), mock.call(mock.ANY, 5, 3), mock.call(mock.ANY, 2, 6),
        ])

    def test_worker_rejects_short_output_even_when_its_prefix_parses(self) -> None:
        """A concurrent truncation cannot make a smaller valid result pass the size check."""
        self.mock_worker_output(b"[[],[]]\ntruncated")
        pread = os.pread

        def truncate_before_read(fd: int, size: int, offset: int) -> bytes:
            """Leave a valid prefix after fstat observed a larger file."""
            os.ftruncate(fd, 8)
            return pread(fd, size, offset)

        with mock.patch.object(os, "pread", side_effect=truncate_before_read):
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(["fixture"])
        self.assertEqual(str(ctx.exception), "incomplete scan worker output at tracked path enumeration")

    def test_output_cap_reports_progress_beyond_the_capped_prefix(self) -> None:
        """The last complete path wins even when its record lies past the output cap."""
        skip_if_sigchld_ignored()
        first = b'START "a.py"\n'
        second = b'START "b.py"\n'
        with mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": len(first), "MAX_PROGRESS_TAIL_BYTES": len(second)}):
            with self.assertRaises(AssertionError) as ctx:
                self.scan_fixture(first + second)
        self.assertEqual(str(ctx.exception), f"scan worker output exceeds {len(first)} bytes at 'b.py'")

    def test_progress_tail_refuses_a_record_cut_by_its_start(self) -> None:
        """A START-looking tail fragment cannot be promoted to a full progress record."""
        skip_if_sigchld_ignored()
        fake_record = b'START "cut.py"\n'
        with mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": 8, "MAX_PROGRESS_TAIL_BYTES": len(fake_record)}):
            with self.assertRaises(AssertionError) as ctx:
                self.scan_fixture(b"x" + fake_record)
        self.assertEqual(str(ctx.exception), "scan worker output exceeds 8 bytes at tracked path enumeration")

    def test_deadline_progress_tail_read_cap_keeps_only_complete_records(self) -> None:
        """The tail stops at its read cap and reports a record only after its newline."""
        first = b'START "a.py"\n'
        third = b'START "c.py"\n'
        stem = "b" * (MAX_PROGRESS_TAIL_READS - len(first) - len(b'START ".py"\n'))
        cases = (
            ("ends at newline", f"{stem}.py", 1, f"'{stem}.py'", MAX_PROGRESS_TAIL_READS),
            ("short of newline", f"{stem}b.py", 1, "'a.py'", MAX_PROGRESS_TAIL_READS),
            ("full read", "b.py", MAX_PROGRESS_TAIL_READS, "'c.py'", 1),
        )
        pread = os.pread
        timeout = 7.5
        for name, second_path, read_size, location, count in cases:  # Bounded by three read cases.
            with self.subTest(case=name):
                second = f"START {json.dumps(second_path)}\n".encode("ascii")
                self.mock_worker_output(first + second + third)
                clock = mock.Mock(side_effect=(0.0, 0.0, timeout))

                def read_tail(fd: int, size: int, offset: int) -> bytes:
                    """Return no more than the case's allowed bytes per read."""
                    return pread(fd, min(size, read_size), offset)

                with (
                    mock.patch.object(os, "pread", side_effect=read_tail) as reads,
                    self.assertRaises(AssertionError) as ctx,
                ):
                    run_scan_worker(["fixture"], timeout=timeout, clock=clock)
                self.assertEqual(reads.call_count, count)
                self.assertEqual(str(ctx.exception), f"scan deadline (7.5 s) exceeded at {location}")

    def test_progress_tail_read_cap_includes_alignment_read(self) -> None:
        """With a one-byte trim, the alignment read uses the final read slot."""
        first = b'START "a.py"\n'
        frame = b'START ".py"\n'
        second = b'START "' + b"b" * (MAX_PROGRESS_TAIL_READS - len(first) - len(frame)) + b'.py"\n'
        tail = first + second
        output = self.enterContext(tempfile.TemporaryFile(buffering=0))
        self.assertEqual(output.write(b"\n" + tail), len(tail) + 1)
        fd = output.fileno()
        pread = os.pread

        def read_one(descriptor: int, size: int, offset: int) -> bytes:
            """Return at most one byte per positional read."""
            return pread(descriptor, min(size, 1), offset)

        with (
            mock.patch.dict(globals(), {"MAX_PROGRESS_TAIL_BYTES": len(tail)}),
            mock.patch.object(os, "pread", side_effect=read_one) as reads,
        ):
            path = last_progress_path(fd)
        self.assertEqual(path, "'a.py'")
        self.assertEqual(reads.call_count, MAX_PROGRESS_TAIL_READS)
        self.assertEqual(reads.call_args_list, [
            mock.call(fd, len(tail) + 1 - offset, offset) for offset in range(1, MAX_PROGRESS_TAIL_READS)
        ] + [mock.call(fd, 1, 0)])

    def test_worker_rejects_invalid_protocol_with_last_path(self) -> None:
        """Missing and malformed records report the last complete, valid progress path."""
        skip_if_sigchld_ignored()
        cases = (
            (b"", "output"),
            (b'START "partial.py"', "output"),
            (b'START 42\n[[], []]\n', "output"),
            (b'garbage\n[[], []]\n', "output"),
            (b'[[],\n', "output"),
            (b'{"hits": [], "skipped": []}\n', "result"),
            (b'[[]]\n', "result"),
            (b'[[1], []]\n', "result"),
            (b'[[], null]\n', "result"),
        )
        with mock.patch.object(os, "killpg"):
            for tail, defect in cases:
                with self.subTest(tail=tail):
                    with self.assertRaises(AssertionError) as ctx:
                        self.scan_fixture(b'START "a.py"\n' + tail)
                    self.assertEqual(str(ctx.exception), f"invalid scan worker {defect} at 'a.py'")

    def test_launch_time_counts_against_deadline(self) -> None:
        """A launch that returns at the deadline leaves the final wait zero budget."""
        now = 0.0
        self.mock_worker_output(b'START "a.py"\n[[],[]]\n')
        popen = subprocess.Popen.side_effect
        wait = mock.Mock(wraps=wait_child_status)

        def clock() -> float:
            """Expose the same clock to the runner and status wait."""
            return now

        def launch(argv: list[str], **kwargs: object) -> mock.Mock:
            """Set the clock to the deadline before handing back an exited child."""
            nonlocal now
            self.assertEqual(float(argv[-1]), SCAN_DEADLINE_SECONDS)
            process = popen(argv, **kwargs)
            now = float(SCAN_DEADLINE_SECONDS)
            return process

        with (
            mock.patch.dict(globals(), {"wait_child_status": wait}),
            mock.patch.object(subprocess, "Popen", side_effect=launch),
            mock.patch.object(os, "killpg") as kill_group,
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(["fixture"], clock=clock)
        wait.assert_called_once_with(mock.ANY, SCAN_DEADLINE_SECONDS, AssertionError, clock=clock)
        kill_group.assert_not_called()
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

    def test_deadline_rejects_complete_result_after_final_wait(self) -> None:
        """A successful final wait at the deadline fails without signalling the reaped leader's group."""
        skip_if_sigchld_ignored()
        now = 0.0
        wait = wait_child_status

        def finish_wait(
            process: subprocess.Popen[bytes], deadline: float, error_type: type[Exception],
            *, clock: Callable[[], float],
        ) -> int:
            """Reach the deadline after reaping the successful worker."""
            nonlocal now
            status = wait(process, deadline, error_type, clock=clock)
            self.assertEqual(status, 0)
            now = float(SCAN_DEADLINE_SECONDS)
            return status

        argv = self.stub('print(\'START "a.py"\\n[[], []]\')')
        with mock.patch.object(os, "killpg") as kill_group:
            with mock.patch.dict(globals(), {"wait_child_status": finish_wait}):
                with self.assertRaises(AssertionError) as ctx:
                    run_scan_worker(argv, clock=lambda: now)
        kill_group.assert_not_called()
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

    def test_deadline_rejects_complete_result_after_output_read(self) -> None:
        """A valid result read past the deadline is refused even when the leader exited in time."""
        now = 0.0
        pread = os.pread
        self.mock_worker_output(b"[[],[]]\n")

        def read_at_deadline(fd: int, size: int, offset: int) -> bytes:
            """Advance the clock past the deadline during the read."""
            nonlocal now
            now = float(SCAN_DEADLINE_SECONDS + 1)
            return pread(fd, size, offset)

        with mock.patch.object(os, "pread", side_effect=read_at_deadline):
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(["fixture"], clock=lambda: now)
        self.assertEqual(
            str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at tracked path enumeration"
        )

    def test_deadline_stops_result_reads_after_first_short_read(self) -> None:
        """A short read that expires the budget names its completed progress, if any."""
        timeout = 7.5
        pread = os.pread
        cases = ((b"", "tracked path enumeration"), (b'START "a.py"\n', "'a.py'"))
        for progress, location in cases:  # Bounded by the two progress cases.
            with self.subTest(progress=progress):
                now = 0.0
                payload = progress + b"[[],[]]\n"
                self.mock_worker_output(payload)

                def short_read_past_deadline(fd: int, size: int, offset: int) -> bytes:
                    """Read a complete progress record or a single byte, then expire the budget."""
                    nonlocal now
                    data = pread(fd, min(size, len(progress) or 1), offset)
                    now = timeout + 1
                    return data

                with (
                    mock.patch.object(os, "pread", side_effect=short_read_past_deadline) as reads,
                    self.assertRaises(AssertionError) as ctx,
                ):
                    run_scan_worker(["fixture"], timeout=timeout, clock=lambda: now)
                self.assertEqual(str(ctx.exception), f"scan deadline (7.5 s) exceeded at {location}")
                reads.assert_called_once_with(mock.ANY, len(payload), 0)

    def test_deadline_rejects_result_if_validation_exceeds_the_budget(self) -> None:
        """The post-validation check catches time spent in the protocol parser."""
        now = 0.0
        parse = parse_scan_output
        self.mock_worker_output(b'START "a.py"\n[[],[]]\n')

        def parse_at_deadline(output: bytes) -> tuple[list[str], list[str]]:
            """Validate a good result, then advance the injected clock."""
            nonlocal now
            result = parse(output)
            now = float(SCAN_DEADLINE_SECONDS)
            return result

        with mock.patch.dict(globals(), {"parse_scan_output": parse_at_deadline}):
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(["fixture"], clock=lambda: now)
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

    def test_deadline_includes_output_close(self) -> None:
        """Closing one step before the deadline passes, while equality and overrun fail."""
        self.mock_worker_output(b'START "a.py"\n[[],[]]\n')
        step = 0.125
        cases = (SCAN_DEADLINE_SECONDS - step, SCAN_DEADLINE_SECONDS, SCAN_DEADLINE_SECONDS + 1)
        for close_time in cases:  # Bounded by the three close times.
            with self.subTest(close_time=close_time), tempfile.TemporaryFile() as output:
                now = 0.0
                close = output.close

                def finish_wait(pid: int, flags: int) -> tuple[int, int]:
                    """Reap the leader one second before the deadline."""
                    nonlocal now
                    now = SCAN_DEADLINE_SECONDS - 1
                    return pid, 0

                def close_on_clock() -> None:
                    """Advance the clock to the case's final time after closing the output."""
                    nonlocal now
                    close()
                    now = close_time

                with (
                    mock.patch.object(os, "waitpid", side_effect=finish_wait),
                    mock.patch.object(tempfile, "TemporaryFile", return_value=output),
                    mock.patch.object(output, "close", side_effect=close_on_clock),
                    mock.patch.object(os, "killpg") as kill_group,
                ):
                    if close_time < SCAN_DEADLINE_SECONDS:
                        self.assertEqual(run_scan_worker(["fixture"], clock=lambda: now), ([], []))
                    else:
                        with self.assertRaises(AssertionError) as ctx:
                            run_scan_worker(["fixture"], clock=lambda: now)
                        self.assertEqual(
                            str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'"
                        )
                kill_group.assert_not_called()

    def test_launch_oserror_names_enumeration_and_preserves_cause(self) -> None:
        """A nonexistent executable produces a stage-specific assertion with its original cause."""
        skip_if_sigchld_ignored()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker([str(pathlib.Path(tmp) / "missing")])
        self.assertEqual(str(ctx.exception), "scan worker could not start at tracked path enumeration")
        self.assertIsInstance(ctx.exception.__cause__, FileNotFoundError)

    def test_output_file_creation_oserror_names_stage_and_preserves_cause(self) -> None:
        """Descriptor exhaustion reports the output file stage before launch."""
        error = OSError(errno.EMFILE, "fixture descriptor exhaustion")
        with (
            mock.patch.object(tempfile, "TemporaryFile", side_effect=error),
            mock_waitable_popen() as launch,
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(["fixture"])
        launch.assert_not_called()
        self.assertEqual(str(ctx.exception), "scan worker could not create its output file")
        self.assertIs(ctx.exception.__cause__, error)

    def test_result_pread_oserror_names_stage_without_retrying(self) -> None:
        """A failed read keeps its cause and is never retried for progress, even past the deadline."""
        self.mock_worker_output(b'START "a.py"\n[[],[]]\n')
        now = 0.0
        error = OSError(errno.EIO, "fixture read failure")
        progress = mock.Mock()

        def fail_at_deadline(fd: int, size: int, offset: int) -> bytes:
            """Advance the clock to the deadline and raise the original read error."""
            nonlocal now
            now = float(SCAN_DEADLINE_SECONDS)
            raise error

        with (
            mock.patch.object(os, "pread", side_effect=fail_at_deadline) as reads,
            mock.patch.dict(globals(), {"last_progress_path": progress}),
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(["fixture"], clock=lambda: now)
        reads.assert_called_once()
        progress.assert_not_called()
        self.assertEqual(str(ctx.exception), "scan worker could not read result output")
        self.assertIs(ctx.exception.__cause__, error)

    def test_worker_wait_oserror_names_stage_and_preserves_cause(self) -> None:
        """A wait error and retry timeout signal and reap the live leader while preserving the first error."""
        skip_if_sigchld_ignored()
        error = OSError(errno.EIO, "fixture wait failure")
        popen = subprocess.Popen
        wait = wait_child_status
        leader = None
        now = 0.0

        def cleanup() -> None:
            """Release the fixture on failure or verify its signalled exit and close the pipe."""
            assert leader is not None
            expected_status = -signal.SIGKILL if leader.returncode == -signal.SIGKILL else 0
            self.close_and_reap_pipe_fixture(leader, expected_status)

        def launch(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            """Launch an owned leader with a pipe for blocking until signal or cleanup."""
            nonlocal leader
            leader = popen(*args, stdin=subprocess.PIPE, **kwargs)
            self.addCleanup(cleanup)
            return leader

        def wait_with_error(
            process: subprocess.Popen[bytes], deadline: float, error_type: type[Exception],
            *, clock: Callable[[], float],
        ) -> int:
            """Raise EIO on the live leader's first wait and delegate subsequent waits."""
            nonlocal now
            if now == 0.0:
                self.assertIsNone(process.poll())
                now = SCAN_DEADLINE_SECONDS - 0.125
                raise error
            return wait(process, deadline, error_type, clock=clock)

        def clock() -> float:
            """Expose the same clock to the runner and both wait attempts."""
            return now

        waits = mock.Mock(side_effect=wait_with_error)
        argv = self.stub(
            "import select, sys; "
            "assert select.select([sys.stdin], [], [], 600)[0]; assert sys.stdin.buffer.read(1) == b''"
        )
        with (
            mock.patch.object(subprocess, "Popen", side_effect=launch),
            mock.patch.dict(globals(), {"wait_child_status": waits}),
            mock.patch.object(popen, "wait", autospec=True, side_effect=popen.wait) as reap,
            mock.patch.object(os, "killpg", wraps=os.killpg) as kill_group,
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(argv, clock=clock)
        self.assertEqual(str(ctx.exception), "scan worker could not wait for its leader")
        self.assertIs(ctx.exception.__cause__, error)
        assert leader is not None
        self.assertEqual(leader.returncode, -signal.SIGKILL)
        kill_group.assert_called_once_with(leader.pid, signal.SIGKILL)
        self.assertEqual(waits.call_args_list, [mock.call(leader, SCAN_DEADLINE_SECONDS, AssertionError, clock=clock)] * 2)
        reap.assert_called_once_with(leader, timeout=WORKER_REAP_SECONDS)

    def test_wait_error_retry_reaps_without_signalling_at_zero_budget(self) -> None:
        """An immediate successful retry at zero remaining budget needs no group cleanup."""
        error = OSError(errno.EIO, "fixture wait failure")
        self.mock_worker_output(b"")
        clock = mock.Mock(side_effect=[0, 0, SCAN_DEADLINE_SECONDS])
        wait = mock.Mock(wraps=wait_child_status)
        with (
            mock.patch.dict(globals(), {"wait_child_status": wait}),
            mock.patch.object(os, "waitpid", side_effect=[error, (42, 0)]),
            mock.patch.object(os, "killpg") as kill_group,
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(["fixture"], clock=clock)
        self.assertEqual(str(ctx.exception), "scan worker could not wait for its leader")
        self.assertIs(ctx.exception.__cause__, error)
        kill_group.assert_not_called()
        self.assertEqual(wait.call_args_list, [mock.call(mock.ANY, SCAN_DEADLINE_SECONDS, AssertionError, clock=clock)] * 2)

    def test_wait_error_retry_detects_lost_exit_status_without_signalling(self) -> None:
        """ECHILD on the retry aborts supervision without signalling the former group."""
        first_error = OSError(errno.EIO, "fixture wait failure")
        lost_error = ChildProcessError(errno.ECHILD, "fixture status consumed")
        self.mock_worker_output(b"[[],[]]\n")
        with (
            mock.patch.object(os, "waitpid", side_effect=[first_error, lost_error]),
            mock.patch.object(os, "killpg") as kill_group,
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(["fixture"], clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "child process exit status was lost")
        self.assertIs(ctx.exception.__cause__, lost_error)
        kill_group.assert_not_called()

    def test_wait_retry_and_cleanup_failures_preserve_first_wait_error(self) -> None:
        """Failed group signalling and output close are notes on the first wait failure."""
        first_error = OSError(errno.EIO, "fixture wait failure")
        retry_error = OSError(errno.EIO, "fixture retry failure")
        signal_error = OSError(errno.EPERM, "fixture signal failure")
        close_error = OSError("fixture close failure")
        self.mock_worker_output(b"")
        with tempfile.TemporaryFile() as output:
            with (
                mock.patch.object(tempfile, "TemporaryFile", return_value=output),
                mock.patch.object(output, "close", side_effect=close_error),
                mock.patch.object(os, "waitpid", side_effect=[first_error, retry_error]) as wait,
                mock.patch.object(os, "killpg", side_effect=signal_error) as kill_group,
                self.assertRaises(AssertionError) as ctx,
            ):
                run_scan_worker(["fixture"], clock=lambda: 0.0)
        self.assertEqual(str(ctx.exception), "scan worker could not wait for its leader")
        self.assertIs(ctx.exception.__cause__, first_error)
        self.assertEqual(ctx.exception.__notes__, [
            "worker cleanup failed: scan worker could not signal its process group: "
            f"[Errno {errno.EPERM}] fixture signal failure",
            "scan worker could not close its output file: fixture close failure",
        ])
        kill_group.assert_called_once_with(42, signal.SIGKILL)
        self.assertEqual(wait.call_args_list, [mock.call(42, os.WNOHANG)] * 2)

    def test_worker_io_errors_preserve_stage_and_cause(self) -> None:
        """Supervisor descriptor, close, signal, reap and progress errors keep their own causes."""
        error = OSError(errno.EIO, "fixture stage failure")
        timeout = subprocess.TimeoutExpired(["fixture"], SCAN_DEADLINE_SECONDS)
        process = mock.Mock(pid=42)
        wait = mock.Mock()
        with tempfile.TemporaryFile() as output:
            payload = b'START "a.py"\n[[],[]]\n'
            self.assertEqual(output.write(payload), len(payload))
            output.flush()
            cases = (
                (output, "fileno", False, "inspect its output file descriptor"),
                (os, "killpg", True, "signal its process group"),
                (process, "wait", True, "reap its timed-out leader"),
                (os, "fstat", True, "stat progress output"),
                (os, "pread", True, "read progress output"),
                (output, "close", False, "close its output file"),
            )
            with (
                mock.patch.object(tempfile, "TemporaryFile", return_value=output),
                mock_waitable_popen(return_value=process),
                mock.patch.dict(globals(), {"wait_child_status": wait}),
                mock.patch.object(os, "killpg"),
            ):
                for target, attribute, timed_out, stage in cases:  # Bounded by the six stages.
                    with self.subTest(stage=stage):
                        wait.side_effect = timeout if timed_out else None
                        wait.return_value = 0
                        # Keep the shared file open between cases unless close itself is under test.
                        with mock.patch.object(output, "close"):
                            with (
                                mock.patch.object(target, attribute, side_effect=error),
                                self.assertRaises(AssertionError) as ctx,
                            ):
                                run_scan_worker(["fixture"], clock=lambda: 0.0)
                        self.assertEqual(str(ctx.exception), f"scan worker could not {stage}")
                        self.assertIs(ctx.exception.__cause__, error)

    def test_result_stat_oserrors_identify_both_size_checks(self) -> None:
        """Stat failures identify which result size check failed and keep the original cause."""
        error = OSError(errno.EIO, "fixture stat failure")
        result = b"[[],[]]\n"
        self.mock_worker_output(result)
        stat_result = types.SimpleNamespace(st_size=len(result))
        cases = (([error], "before reading"), ([stat_result, error], "after validation"))
        for effects, stage in cases:
            with self.subTest(stage=stage):
                with mock.patch.object(os, "fstat", side_effect=effects), self.assertRaises(AssertionError) as ctx:
                    run_scan_worker(["fixture"])
                self.assertEqual(str(ctx.exception), f"scan worker could not stat result output {stage}")
                self.assertIs(ctx.exception.__cause__, error)

    def test_deadline_cleanup_wait_is_bounded(self) -> None:
        """Timeout cleanup passes its own fixed wait budget after signalling the group."""
        process = mock.Mock(pid=42)
        timeout = subprocess.TimeoutExpired(["fixture"], SCAN_DEADLINE_SECONDS)
        wait = mock.Mock(side_effect=timeout)
        clock = mock.Mock(return_value=0.0)
        self.mock_worker_output(b'START "a.py"\n', process=process)
        with (
            mock.patch.dict(globals(), {"wait_child_status": wait}),
            mock.patch.object(os, "killpg") as kill_group,
            self.assertRaises(AssertionError) as ctx,
        ):
            run_scan_worker(["fixture"], clock=clock)
        kill_group.assert_called_once_with(42, signal.SIGKILL)
        wait.assert_called_once_with(process, SCAN_DEADLINE_SECONDS, AssertionError, clock=clock)
        process.wait.assert_called_once_with(timeout=WORKER_REAP_SECONDS)
        self.assertIs(ctx.exception.__cause__, timeout)
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

    def test_deadline_cleanup_timeout_preserves_progress_and_diagnostic(self) -> None:
        """A cleanup wait that also expires is reported once, with the last complete path."""
        process = mock.Mock(pid=42)
        timeout = subprocess.TimeoutExpired(["fixture"], SCAN_DEADLINE_SECONDS)
        cleanup = subprocess.TimeoutExpired(["fixture"], WORKER_REAP_SECONDS)
        process.wait.side_effect = cleanup
        first = b'START "a.py"\n'
        second = b'START "b.py"\n'
        self.mock_worker_output(first + second, process=process)
        with (
            mock.patch.object(os, "killpg") as kill_group,
            mock.patch.dict(globals(), {
                "MAX_WORKER_OUTPUT_BYTES": len(first),
                "MAX_PROGRESS_TAIL_BYTES": len(second),
                "wait_child_status": mock.Mock(side_effect=timeout),
            }),
        ):
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(["fixture"], clock=lambda: 0.0)
        kill_group.assert_called_once_with(42, signal.SIGKILL)
        process.wait.assert_called_once_with(timeout=WORKER_REAP_SECONDS)
        self.assertEqual(
            str(ctx.exception),
            f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'b.py'; "
            "worker could not be reaped within the cleanup bound",
        )

    def attach_group_member(self, *, share_stdout: bool) -> None:
        """Launch an owned group member, optionally sharing stdout, before releasing the leader."""
        popen = subprocess.Popen

        def launch(argv: list[str], *, stdout: BinaryIO, start_new_session: bool) -> subprocess.Popen[bytes]:
            """Use a group in this session so the test can own and reap both processes."""
            self.assertTrue(start_new_session)
            if share_stdout:
                self.assertNotEqual(stdout, subprocess.PIPE)
            leader = popen(argv, stdin=subprocess.PIPE, stdout=stdout, process_group=0)
            self.addCleanup(self.reap_fixture, leader)
            assert leader.stdin is not None
            with leader.stdin:
                self.group_member = popen(
                    self.stub(
                        "import select, sys; "
                        "assert select.select([sys.stdin], [], [], 600)[0]; "
                        "assert sys.stdin.buffer.read(1) == b''"
                    ),
                    stdin=subprocess.PIPE,
                    stdout=stdout if share_stdout else subprocess.DEVNULL,
                    process_group=leader.pid,
                )
                self.addCleanup(self.close_and_reap_pipe_fixture, self.group_member)
            return leader

        self.enterContext(mock.patch.object(subprocess, "Popen", side_effect=launch))

    def group_leader(self, status: int) -> list[str]:
        """Wait for the launcher to close stdin, then report progress and exit."""
        return self.stub(
            "import select, sys; "
            f"assert select.select([sys.stdin], [], [], {SCAN_DEADLINE_SECONDS})[0]; "
            f"print('START \"a.py\"'); print('[[],[]]'); sys.exit({status})"
        )

    def assert_group_member_survived(self) -> None:
        """Check that the group member keeps waiting while the test holds its pipe open."""
        with self.assertRaises(subprocess.TimeoutExpired):
            self.group_member.wait(timeout=0.5)

    def close_and_reap_pipe_fixture(self, process: subprocess.Popen[bytes], expected_status: int = 0) -> None:
        """Close the pipe and verify the exit status, reaping within the bound if needed."""
        assert process.stdin is not None
        try:
            process.stdin.close()
            if process.returncode is None:
                clock = time.monotonic
                wait_child_status(process, clock() + WORKER_REAP_SECONDS, AssertionError, clock=clock)
        except (OSError, subprocess.TimeoutExpired):
            self.reap_fixture(process)
            raise
        self.assertEqual(process.returncode, expected_status)

    @staticmethod
    def git_fixture_environment() -> dict[str, str]:
        """Strip inherited Git settings, disable global and system config, and supply PATH if absent."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        env.setdefault("PATH", os.defpath)
        return env

    def test_git_fixture_environment_preserves_or_defaults_path(self) -> None:
        """Use os.defpath for an absent PATH and preserve an explicit PATH verbatim."""
        parent: dict[str, str] = {}
        with mock.patch.object(os, "environ", parent):
            self.assertEqual(self.git_fixture_environment()["PATH"], os.defpath)
            parent["PATH"] = "/opt/git/bin"
            self.assertEqual(self.git_fixture_environment()["PATH"], "/opt/git/bin")

    def test_git_fixture_environment_replaces_inherited_git_settings(self) -> None:
        """Discard Git overrides and preserve the non-Git value from a synthetic parent."""
        parent = {
            "GIT_INDEX_FILE": "/fixture/index",
            "GIT_DIR": "/fixture/.git",
            "GIT_CONFIG_GLOBAL": "/fixture/parent.gitconfig",
            "GIT_CONFIG_NOSYSTEM": "0",
            "FIXTURE_LABEL": " keep verbatim ",
        }
        with mock.patch.object(os, "environ", parent):
            self.assertEqual(self.git_fixture_environment(), {
                "PATH": os.defpath,
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "FIXTURE_LABEL": " keep verbatim ",
            })

    @staticmethod
    def run_fixture_git(
        root: pathlib.Path, env: dict[str, str], *args: str, check: bool = True
    ) -> subprocess.CompletedProcess[bytes]:
        """Capture bounded fixture Git output with explicit identity and signing disabled."""
        return capture_fixture_child(
            ["git", "-c", "user.name=Fae Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", *args],
            cwd=root, env=env, check=check,
        )

    def list_fixture_paths(self, root: pathlib.Path, env: dict[str, str]) -> list[str]:
        """Enumerate paths in isolated Python and decode stdout after a verified exit."""
        argv = self.stub(
            "import json, pathlib, runpy, sys, time; "
            "module = runpy.run_path(sys.argv[1]); "
            "paths = module['tracked_python_paths'](pathlib.Path.cwd(), time.monotonic() + float(sys.argv[2])); "
            "print(json.dumps(paths))",
            __file__, str(SCAN_DEADLINE_SECONDS),
        )
        result = capture_fixture_child(argv, cwd=root, env=env)
        return json.loads(result.stdout)

    def test_git_fixture_launchers_reject_reaped_status(self) -> None:
        """Unchecked Git preserves exit 128, and both launchers reject a foreign reap."""
        skip_if_sigchld_ignored()
        env = self.git_fixture_environment()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.run_fixture_git(root, env, "init", "-q", "--template=")
            command = ("rev-parse", "--verify", "HEAD")
            failure = self.run_fixture_git(root, env, *command, check=False)
            self.assertEqual(failure.returncode, 128)
            cases = (
                ("unchecked Git", lambda: self.run_fixture_git(root, env, *command, check=False)),
                ("path enumeration", lambda: self.list_fixture_paths(root, env)),
            )
            for label, invoke in cases:  # Bounded by the two fixture Git launchers.
                with self.subTest(launcher=label):
                    with reap_fixture_child_after_launch(True), self.assertRaises(AssertionError) as ctx:
                        invoke()
                    self.assertEqual(str(ctx.exception), "child process exit status was lost")
                    self.assertIsInstance(ctx.exception.__cause__, ChildProcessError)

    def test_tracked_python_paths_ignore_inherited_git_environment(self) -> None:
        """Enumerate A despite inherited Git overrides or an environment containing only PATH."""
        skip_if_sigchld_ignored()
        env = self.git_fixture_environment()
        with tempfile.TemporaryDirectory() as tmp:
            a, b = pathlib.Path(tmp) / "a", pathlib.Path(tmp) / "b"
            for root in (a, b):  # Bounded by the two fixture repositories.
                root.mkdir()
                self.run_fixture_git(root, env, "init", "-q", "--template=")
                name = f"{root.name}.py"
                (root / name).touch()
                self.run_fixture_git(root, env, "add", "--force", "--", name)
            cases = (
                {"GIT_DIR": str(b / ".git")},
                {"GIT_WORK_TREE": str(b)},
                {"GIT_INDEX_FILE": str(b / ".git/index")},
                {"GIT_DIR": str(b / ".git"), "GIT_WORK_TREE": str(b)},
                {"GIT_LITERAL_PATHSPECS": "1"},
                {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.worktree", "GIT_CONFIG_VALUE_0": str(b)},
            )
            for overrides in cases:  # Bounded by the six settings above.
                with (
                    self.subTest(settings=tuple(overrides)),
                    mock.patch.dict(os.environ, {**env, **overrides}, clear=True),
                ):
                    self.assertEqual(tracked_python_paths(a, time.monotonic() + SCAN_DEADLINE_SECONDS), ["a.py"])
            self.assertEqual(self.list_fixture_paths(a, {"PATH": env["PATH"]}), ["a.py"])

    def test_tracked_python_paths_ignore_malformed_user_config(self) -> None:
        """Validate the malformed fixture configs and enumerate with each user config location set."""
        skip_if_sigchld_ignored()
        env = self.git_fixture_environment()
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            root, home, xdg = base / "repo", base / "home", base / "xdg"
            root.mkdir()
            home.mkdir()
            (xdg / "git").mkdir(parents=True)
            (home / ".gitconfig").write_text("[broken\n", encoding="ascii")
            (xdg / "git/config").write_text("[broken\n", encoding="ascii")
            self.run_fixture_git(root, env, "init", "-q", "--template=")
            (root / "a.py").touch()
            self.run_fixture_git(root, env, "add", "--force", "--", "a.py")
            cases = (("HOME", home), ("XDG_CONFIG_HOME", xdg), ("USERPROFILE", home))
            for setting, directory in cases:  # Bounded by three user config location variables.
                parent = {"PATH": env["PATH"], setting: str(directory)}
                with self.subTest(setting=setting), mock.patch.dict(os.environ, parent, clear=True):
                    control = dict(os.environ)
                    if setting == "USERPROFILE" and os.name != "nt":
                        # Git derives HOME from USERPROFILE only on Windows.
                        control["HOME"] = str(directory)
                    config = self.run_fixture_git(root, control, "config", "--list", "--global", check=False)
                    self.assertNotEqual(config.returncode, 0)
                    self.assertIn(b"bad config line 1", config.stderr)
                    self.assertEqual(tracked_python_paths(root, time.monotonic() + SCAN_DEADLINE_SECONDS), ["a.py"])

    def test_tracked_python_paths_list_conflicted_file_once(self) -> None:
        """Override user merge attributes and list a three-stage conflict once."""
        skip_if_sigchld_ignored()
        name = "conflicted.py"
        base = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        root, home = base / "repo", base / "home"
        root.mkdir()
        (home / "git").mkdir(parents=True)
        (home / "git/attributes").write_text("*.py merge=union\n", encoding="ascii")
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(home), "XDG_CONFIG_HOME": str(home)}))
        env = self.git_fixture_environment()
        self.run_fixture_git(root, env, "init", "-q", "--template=", "--initial-branch=main")
        user_merge = self.run_fixture_git(root, env, "check-attr", "merge", "--", name)
        self.assertEqual(user_merge.stdout, b"conflicted.py: merge: union\n")
        attributes = root / ".git/info/attributes"
        attributes.parent.mkdir(exist_ok=True)
        attributes.write_text(f"{name} merge=text\n", encoding="ascii")
        path = root / name
        path.write_text('pattern = "base"\n', encoding="utf-8")
        self.run_fixture_git(root, env, "add", "--force", "--", name)
        self.run_fixture_git(root, env, "commit", "-qm", "base")
        self.run_fixture_git(root, env, "switch", "-qc", "incoming")
        path.write_text('pattern = "theirs"\n', encoding="utf-8")
        self.run_fixture_git(root, env, "commit", "-qam", "incoming")
        self.run_fixture_git(root, env, "switch", "-q", "main")
        path.write_text('pattern = "ours"\n', encoding="utf-8")
        self.run_fixture_git(root, env, "commit", "-qam", "main")
        merge = self.run_fixture_git(root, env, "merge", "incoming", check=False)
        self.assertEqual(merge.returncode, 1)
        unmerged = self.run_fixture_git(root, env, "ls-files", "--unmerged").stdout.splitlines()
        self.assertEqual([entry.split()[2:] for entry in unmerged], [
            [b"1", b"conflicted.py"], [b"2", b"conflicted.py"], [b"3", b"conflicted.py"],
        ])
        path.write_text(f'pattern = r"ours{DOLLAR}"\n', encoding="utf-8")
        paths = tracked_python_paths(root, time.monotonic() + SCAN_DEADLINE_SECONDS)
        self.assertEqual(paths, [name])
        self.assertEqual(scan_paths(root, paths), ([f"{name}:1: {FINDING_MESSAGE}"], []))

    def test_tracked_python_path_enumeration_includes_nested_files(self) -> None:
        """List nested paths under each pathspec setting and retain only exact '.py' suffixes.

        The repository scan reports the finding in the final tracked path and ignores
        the finding in the untracked path.
        """
        skip_if_sigchld_ignored()
        env = self.git_fixture_environment()
        tracked = ("pkg/sub/a.py", "top.py", "notes.txt", "z.py")
        suffix_cases = (".py", "x.PY", "py")
        pathspec_settings = (
            "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            xdg = root / "xdg"
            (xdg / "git").mkdir(parents=True)
            (xdg / "git/ignore").write_text("notes.txt\n", encoding="utf-8")
            env["XDG_CONFIG_HOME"] = str(xdg)
            (root / "pkg/sub").mkdir(parents=True)
            for name in (*tracked, *suffix_cases):  # Bounded by the seven fixture paths.
                (root / name).touch()
            source = f'pattern = r"a{DOLLAR}"\n'
            (root / "pkg/sub/b.py").write_text(source, encoding="utf-8")
            (root / "z.py").write_text(source, encoding="utf-8")
            self.run_fixture_git(root, env, "init", "-q", "--template=")

            self.run_fixture_git(root, env, "add", "--force", "--", *tracked)
            for setting in pathspec_settings:  # Bounded by the four pathspec settings.
                with self.subTest(setting=setting):
                    self.assertEqual(
                        self.list_fixture_paths(root, {**env, setting: "1"}), ["pkg/sub/a.py", "top.py", "z.py"],
                    )
            self.run_fixture_git(root, env, "add", "--", *suffix_cases)
            self.assertEqual(self.list_fixture_paths(root, env), [".py", "pkg/sub/a.py", "top.py", "z.py"])
            self.assertEqual(scan_repository(root), ([f"z.py:1: {FINDING_MESSAGE}"], []))

    def test_failed_worker_reports_status_and_leaves_group_member(self) -> None:
        """A failed leader reports its status and leaves its surviving group member alone."""
        skip_if_sigchld_ignored()
        self.attach_group_member(share_stdout=False)
        with mock.patch.object(os, "killpg") as kill_group:
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(self.group_leader(1))
        self.assert_group_member_survived()
        kill_group.assert_not_called()
        self.assertEqual(str(ctx.exception), "scan worker exited with status 1 at 'a.py'")

    @staticmethod
    def budget_fixture(base: pathlib.Path) -> list[str]:
        """Write one file with two findings and one clean file, returning their paths."""
        (base / "a.py").write_text(
            f'import re\nre.match(r"^x{DOLLAR}", s)\nre.match(r"^y{DOLLAR}", s)\n', encoding="utf-8"
        )
        (base / "b.py").write_text('import re\nre.fullmatch(r"x", s)\n', encoding="utf-8")
        return ["a.py", "b.py"]

    @staticmethod
    def worker_output_size(paths: list[str], result: tuple[list[str], list[str]]) -> int:
        """Count the progress records and result line a worker prints for the paths."""
        records = sum(len(f"START {json.dumps(path)}\n") for path in paths)
        return records + len(json.dumps(result)) + 1

    def test_output_budget_at_the_exact_size_matches_the_unbudgeted_result(self) -> None:
        """A budget equal to the bytes the worker writes changes nothing."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            paths = self.budget_fixture(base)
            expected = scan_paths(base, paths)
            self.assertEqual(expected, ([f"a.py:{line}: {FINDING_MESSAGE}" for line in (2, 3)], []))
            budget = self.worker_output_size(paths, expected)
            self.assertEqual(scan_paths(base, paths, output_budget=budget), expected)

    def test_output_budget_one_byte_short_starts_no_later_path(self) -> None:
        """A budget one byte short raises at the crossing, before any later path starts."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            paths = self.budget_fixture(base)
            total = self.worker_output_size(paths, scan_paths(base, paths))
            record_b = len(f"START {json.dumps('b.py')}\n")
            cases = (("progress record crosses", total - 1), ("diagnostic crosses", total - record_b - 1))
            for name, budget in cases:  # Bounded by the two cases.
                with self.subTest(case=name):
                    started: list[str] = []
                    with self.assertRaises(WorkerOutputBudgetExceeded) as ctx:
                        scan_paths(base, paths, report_started=started.append, output_budget=budget)
                    self.assertEqual(started, ["a.py"])
                    self.assertEqual(str(ctx.exception), f"worker output would exceed {budget} bytes")

    def test_output_budget_below_the_first_progress_record_starts_nothing(self) -> None:
        """A budget smaller than the first progress record raises before any path starts."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            paths = self.budget_fixture(base)
            record_a = len(f"START {json.dumps('a.py')}\n")
            for budget in (record_a - 1, RESULT_FRAME_BYTES + record_a - 1):  # Bounded by the two budgets.
                with self.subTest(budget=budget):
                    started: list[str] = []
                    with self.assertRaises(WorkerOutputBudgetExceeded):
                        scan_paths(base, paths, report_started=started.append, output_budget=budget)
                    self.assertEqual(started, [])

    def test_no_output_budget_keeps_every_finding(self) -> None:
        """Without a budget a file with many findings returns all of them in order."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            lines = "".join(f'import re\nre.match(r"^{i}{DOLLAR}", s)\n' for i in range(50))
            (base / "many.py").write_text(lines, encoding="utf-8")
            expected = [f"many.py:{line}: {FINDING_MESSAGE}" for line in range(2, 101, 2)]
            self.assertEqual(scan_paths(base, ["many.py"]), (expected, []))
            self.assertEqual(scan_paths(base, ["many.py"], output_budget=None), (expected, []))

    def test_worker_main_output_size_equals_the_tracked_total(self) -> None:
        """The bytes scan_worker_main prints are the bytes the budget tracks, no more and no less."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            paths = self.budget_fixture(base)
            printed = io.StringIO()
            with (
                mock.patch.dict(globals(), {"tracked_python_paths": lambda _root, _deadline: paths}),
                contextlib.redirect_stdout(printed),
            ):
                scan_worker_main(base, 0.0)
            size = len(printed.getvalue().encode("ascii"))
            result = scan_paths(base, paths)
            self.assertEqual(size, self.worker_output_size(paths, result))
            self.assertEqual(scan_paths(base, paths, output_budget=size), result)
            with self.assertRaises(WorkerOutputBudgetExceeded):
                scan_paths(base, paths, output_budget=size - 1)

    def test_worker_main_exits_with_budget_status_after_flushing_progress(self) -> None:
        """Over the cap, scan_worker_main prints the progress so far, no result, and exits 75."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            paths = self.budget_fixture(base)
            record_a = f"START {json.dumps('a.py')}\n"
            printed = io.StringIO()
            cap = RESULT_FRAME_BYTES + len(record_a)
            with (
                mock.patch.dict(globals(), {
                    "tracked_python_paths": lambda _root, _deadline: paths,
                    "MAX_WORKER_OUTPUT_BYTES": cap,
                }),
                contextlib.redirect_stdout(printed),
                self.assertRaises(SystemExit) as ctx,
            ):
                scan_worker_main(base, 0.0)
            self.assertEqual(ctx.exception.code, OUTPUT_BUDGET_STATUS)
            self.assertEqual(OUTPUT_BUDGET_STATUS, 75)
            self.assertEqual(printed.getvalue(), record_a)

    def test_supervisor_maps_only_the_budget_status_to_the_output_cap_text(self) -> None:
        """OUTPUT_BUDGET_STATUS reports the output cap, and any other non-zero status keeps its number."""
        skip_if_sigchld_ignored()
        code = "import sys; print('START \"a.py\"'); sys.exit({status})"
        with self.assertRaises(AssertionError) as ctx:
            run_scan_worker(self.stub(code.format(status=OUTPUT_BUDGET_STATUS)))
        self.assertEqual(
            str(ctx.exception), f"scan worker output exceeds {MAX_WORKER_OUTPUT_BYTES} bytes at 'a.py'"
        )
        for status in (3, OUTPUT_BUDGET_STATUS + 1):  # Bounded by the two other statuses.
            with self.subTest(status=status), self.assertRaises(AssertionError) as other:
                run_scan_worker(self.stub(code.format(status=status)))
            self.assertEqual(str(other.exception), f"scan worker exited with status {status} at 'a.py'")

    def test_exited_worker_returns_with_group_member_holding_stdout(self) -> None:
        """A successful leader's output is readable while its group member holds stdout open."""
        skip_if_sigchld_ignored()
        self.attach_group_member(share_stdout=True)
        with mock.patch.object(os, "killpg") as kill_group:
            self.assertEqual(run_scan_worker(self.group_leader(0)), ([], []))
        self.assert_group_member_survived()
        kill_group.assert_not_called()

    @contextmanager
    def blocked_group_child(self, group_id: int) -> Iterator[subprocess.Popen[bytes]]:
        """Check SIGCHLD before launch and reap the group child after releasing stdin."""
        require_child_exit_status(AssertionError)
        code = (
            "import select, sys; "
            f"assert select.select([sys.stdin], [], [], {SCAN_DEADLINE_SECONDS})[0]; "
            "assert sys.stdin.buffer.read(1) == b''"
        )
        child = subprocess.Popen(self.stub(code), stdin=subprocess.PIPE, process_group=group_id)
        try:
            yield child
        finally:
            status = child.returncode
            self.close_and_reap_pipe_fixture(child, 0 if status is None else status)

    def assert_deadline_group_signal_after_foreign_reap(self) -> None:
        """Reap the pending leader between the deadline poll and the real group cleanup."""
        popen = subprocess.Popen
        killpg = os.killpg
        stop = stop_scan_worker
        polls = []

        def observe_poll(pid: int, flags: int) -> tuple[int, int]:
            """Record the real waitpid result before returning it to the caller."""
            result = waitpid(pid, flags)
            polls.append((pid, flags, result))
            return result

        def reap_then_stop(process: subprocess.Popen[bytes]) -> None:
            """Consume the leader's status as a foreign reaper before cleanup."""
            self.assertIs(process, leader)
            self.assertEqual(polls, [(leader.pid, os.WNOHANG, (0, 0))])
            assert leader.stdin is not None
            leader.stdin.close()
            self.assertEqual(consume_fixture_status(leader), 0)
            self.assertIsNone(leader.returncode)
            stop(process)

        def signal_owned_group(group_id: int, sig: int) -> None:
            """Forward only SIGKILL addressed to the group with the owned member."""
            self.assertEqual(group_id, leader.pid)
            self.assertEqual(sig, signal.SIGKILL)
            if not isinstance(group_id, int) or isinstance(group_id, bool) or group_id <= 1 or group_id == os.getpgrp():
                self.fail(f"refusing to signal process group {group_id}")
            killpg(group_id, sig)

        waitpid = os.waitpid
        clock = mock.Mock(side_effect=[0, SCAN_DEADLINE_SECONDS, SCAN_DEADLINE_SECONDS])
        with self.blocked_group_child(0) as leader, self.blocked_group_child(leader.pid) as member:
            with (
                mock.patch.object(subprocess, "Popen", return_value=leader),
                mock.patch.object(os, "waitpid", side_effect=observe_poll),
                mock.patch.object(os, "killpg", side_effect=signal_owned_group) as kill_group,
                mock.patch.object(os, "kill") as kill,
                mock.patch.object(popen, "send_signal") as send_signal,
                mock.patch.dict(globals(), {"stop_scan_worker": reap_then_stop}),
                self.assertRaises(AssertionError) as ctx,
            ):
                run_scan_worker(["fixture"], clock=clock)
            self.assertEqual(
                str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at tracked path enumeration",
            )
            kill_group.assert_called_once_with(leader.pid, signal.SIGKILL)
            kill.assert_not_called()
            send_signal.assert_not_called()
            deadline = time.monotonic() + WORKER_REAP_SECONDS
            status = wait_child_status(member, deadline, AssertionError, clock=time.monotonic)
            self.assertEqual(status, -signal.SIGKILL)

    def test_deadline_signals_group_after_pending_leader_is_reaped(self) -> None:
        """An isolated interpreter owns and reaps both children across the cleanup race."""
        skip_if_sigchld_ignored()
        result = run_child_exit_fixture(
            "signal.SIG_DFL", "scanner.ScanWorkerTests().assert_deadline_group_signal_after_foreign_reap()",
        )
        self.assertEqual(result, "")

    def assert_deadline_after_progress(self, close_stdout: bool) -> None:
        """Expire after the progress marker and observe the leader's status at group signalling."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        marker = pathlib.Path(tmp.name) / "started"
        code = (
            "import os, pathlib, select, sys; "
            'print(\'START "prior.py"\', flush=True); print(\'START "a.py"\', flush=True); '
            + ("os.close(1); " if close_stdout else "")
            + "pathlib.Path(sys.argv[1]).touch(); "
            + "assert select.select([sys.stdin], [], [], 600)[0]; assert sys.stdin.buffer.read(1) == b''"
        )
        popen = subprocess.Popen
        killpg = os.killpg
        leader = None
        expected_status = 0

        def close_leader() -> None:
            """Close the leader's pipe and check its natural or signalled exit status."""
            assert leader is not None
            self.close_and_reap_pipe_fixture(leader, expected_status)

        def launch(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            """Save the real leader for inspecting its wait status and fixture cleanup."""
            nonlocal leader
            leader = popen(*args, stdin=subprocess.PIPE, **kwargs)
            self.addCleanup(close_leader)
            return leader

        def clock() -> float:
            """Hold time at zero until launch and expire after the worker flushes its path."""
            if leader is None:
                return 0.0
            for _ in range(SCAN_DEADLINE_SECONDS * 100):
                if marker.is_file():
                    return float(SCAN_DEADLINE_SECONDS)
                time.sleep(0.01)
            self.fail("worker did not write the progress marker")

        def record_killpg(group_id: int, sig: int) -> None:
            """Prove the leader is blocked before forwarding the signal to its group."""
            nonlocal expected_status
            assert leader is not None
            self.assertEqual(group_id, leader.pid)
            self.assertEqual(sig, signal.SIGKILL)
            with self.assertRaises(subprocess.TimeoutExpired):
                leader.wait(timeout=0.5)
            if group_id > 1 and leader.returncode is None:
                killpg(group_id, sig)
                expected_status = -signal.SIGKILL

        with mock.patch.object(subprocess, "Popen", side_effect=launch):
            with mock.patch.object(os, "killpg", side_effect=record_killpg):
                with self.assertRaises(AssertionError) as ctx:
                    run_scan_worker(self.stub(code, str(marker)), clock=clock)
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")
        assert leader is not None
        self.assertEqual(leader.returncode, -signal.SIGKILL)

    def test_deadline_reports_last_started_path(self) -> None:
        """A leader blocked on stdin is signalled before reap and the timeout names its last path."""
        skip_if_sigchld_ignored()
        self.assert_deadline_after_progress(close_stdout=False)

    def test_deadline_reports_progress_after_stdout_closes(self) -> None:
        """Closing stdout preserves the last path and the deadline still supervises exit."""
        skip_if_sigchld_ignored()
        self.assert_deadline_after_progress(close_stdout=True)


class OracleTests(unittest.TestCase):
    """Verify the Python re '$' vs fullmatch / '\\Z' premise on the running interpreter."""

    def test_dollar_matches_before_trailing_newline_while_fullmatch_and_z_do_not(self) -> None:
        """Finding 10 weak oracle: the runtime witness also has to produce a lint finding."""
        dollar_anchored = r"^a" + DOLLAR
        self.assertIsNotNone(self.runtime_match(dollar_anchored, "a\n"))
        self.assertIsNone(re.compile(r"a").fullmatch("a\n"))
        self.assertIsNone(re.compile(r"a\Z").match("a\n"))
        source = f'import re\nre.match({dollar_anchored!r}, "a\\n")\n'
        self.assertEqual(findings(source, "oracle.py"), [f"oracle.py:2: {FINDING_MESSAGE}"])

    def test_dollar_in_negative_lookahead_is_reported(self) -> None:
        r"""The dollar rejects a final newline, while \Z inside this lookahead accepts it."""
        negative_lookahead = r"a(?!" + DOLLAR + ")"
        self.assertIsNone(self.runtime_match(negative_lookahead, "a\n"))
        self.assertIsNotNone(self.runtime_match(r"a(?!\Z)", "a\n"))
        source = f'import re\nre.match({negative_lookahead!r}, "a\\n")\n'
        self.assertEqual(findings(source, "oracle.py"), [f"oracle.py:2: {FINDING_MESSAGE}"])

    def test_dollar_after_newline_rejecting_lookahead_is_reported(self) -> None:
        r"""Both anchor spellings reject a final newline after x(?!\n)."""
        negative_lookahead = r"x(?!\n)" + DOLLAR
        for pattern in (negative_lookahead, r"x(?!\n)\Z"):
            with self.subTest(pattern=pattern):
                self.assertIsNone(self.runtime_match(pattern, "x\n"))
                self.assertIsNotNone(self.runtime_match(pattern, "x"))
        source = f'import re\nre.match({negative_lookahead!r}, "x\\n")\n'
        self.assertEqual(findings(source, "oracle.py"), [f"oracle.py:2: {FINDING_MESSAGE}"])

    def test_dollar_alternative_is_reported_with_a_newline_matching_branch(self) -> None:
        r"""The delimiter branch provides the same search truth value with dollar or \Z."""
        dollar = r"word(?:[^-A-Za-z0-9_]|" + DOLLAR + ")"
        absolute = r"word(?:[^-A-Za-z0-9_]|\Z)"
        for sample, matches in (("word", True), ("word\n", True), ("word ", True), ("wordx", False)):
            with self.subTest(sample=sample):
                self.assertEqual(re.search(dollar, sample) is not None, matches)
                self.assertEqual(re.search(absolute, sample) is not None, matches)
        self.assertEqual(findings(f"pattern = {dollar!r}", "oracle.py"), [f"oracle.py:1: {FINDING_MESSAGE}"])
        self.assertEqual(findings(f"pattern = {absolute!r}", "oracle.py"), [])

    def test_cleared_multiline_and_inline_compile_match_before_trailing_newline(self) -> None:
        """Both trailing-newline runtime witnesses also produce lint findings."""
        dollar_anchored = r"^x" + DOLLAR
        self.assertIsNotNone(self.runtime_match(dollar_anchored, "x\n", flags=re.I & ~re.M))
        self.assertIsNotNone(self.runtime_match(dollar_anchored, "x\n", compile_first=True))
        source = (
            f'import re\nre.match({dollar_anchored!r}, "x\\n", flags=re.I & ~re.M)\n'
            f're.compile({dollar_anchored!r}).match("x\\n")\n'
        )
        self.assertEqual(findings(source, "oracle.py"), [f"oracle.py:{line}: {FINDING_MESSAGE}" for line in (2, 3)])

    @staticmethod
    def runtime_match(
        pattern: str | bytes, sample: str | bytes, flags: int = 0, *, compile_first: bool = False
    ) -> re.Match[str] | re.Match[bytes] | None:
        """Run the regex supplied by an oracle fixture using the selected match API."""
        compiled = re.compile(pattern, flags)
        if compile_first:
            return compiled.match(sample)
        return re.match(pattern, sample, flags)

    def test_scoped_inline_flag_patterns_agree_with_runtime_re_match(self) -> None:
        r"""Compile each R4 pattern, match '<prefix>a\n' and '<prefix>a\nb', and compare with findings."""
        cases = (
            (r"(?m:a$)", "0", 0, "", True),
            (r"(?m)(?-m:a" + DOLLAR + r")", "0", 0, "", False),
            (r"(?-m:a" + DOLLAR + r")", "re.M", re.M, "", False),
            (r"(?i:a" + DOLLAR + r")", "0", 0, "", False),
            (r"(?m:a)" + DOLLAR, "0", 0, "", False),
            (r"[(?m:]a" + DOLLAR, "0", 0, "(", False),
            (r"\(?m:a" + DOLLAR, "0", 0, "(m:", False),
            (r"(?m:(?-m:a" + DOLLAR + r"))", "0", 0, "", False),
            (r"(?-m:(?m:a$))", "0", 0, "", True),
            (r"(?i-m:a" + DOLLAR + r")", "re.M", re.M, "", False),
            (r"(?m-i:a$)", "0", 0, "", True),
            (r"[]](?m:a$)", "0", 0, "]", True),
        )
        for pattern, flag_src, flag_val, prefix, expect_clean in cases:
            with self.subTest(pattern=pattern, flags=flag_src):
                compiled = re.compile(pattern, flag_val)
                self.assertIsNotNone(compiled.match(f"{prefix}a\n"))
                self.assertIsNotNone(re.match(pattern, f"{prefix}a\n", flag_val))
                runtime_multiline = re.match(pattern, f"{prefix}a\nb", flag_val) is not None
                source = f"import re\nre.match({pattern!r}, s, {flag_src})\n"
                expected = [] if expect_clean else [f"oracle.py:2: {FINDING_MESSAGE}"]
                self.assertEqual(runtime_multiline, expect_clean)
                self.assertEqual(findings(source, "oracle.py"), expected)

    def test_verbose_comment_and_bytes_patterns_agree_with_runtime_re(self) -> None:
        """Runtime re single-line end-anchor behaviour matches findings across E2, E3 and E4 cases."""
        str_cases = (
            ("(?x)# (?m:\n^a" + DOLLAR, "0", 0, "a", False),
            (r"^a" + DOLLAR + r"  # end", "re.X", re.X, "a", False),
            ("(?x:^a" + DOLLAR + "  # end\n)", "0", 0, "a", False),
            (r"(?x)^a  # ends with $", "0", 0, "a", True),
            ("(?x)^a\\# (?m:\n$)", "0", 0, "a#", True),
            (r"(?x)^[#](?m:a$)", "0", 0, "#a", True),
            ("(?x:# (?m:\n)^a" + DOLLAR, "0", 0, "a", False),
            (r"^a(?#price $)", "0", 0, "a", True),
            (r"^a(?#c)" + DOLLAR, "0", 0, "a", False),
            (r"^a" + DOLLAR + r"(?#note)", "0", 0, "a", False),
        )
        for pattern, flag_src, flag_val, sample, expect_clean in str_cases:
            with self.subTest(pattern=pattern, flags=flag_src):
                compiled = re.compile(pattern, flag_val)
                matches_trailing_nl = compiled.match(f"{sample}\n") is not None
                self.assertTrue(matches_trailing_nl)
                matches_mid_nl = compiled.match(f"{sample}\nb") is not None
                non_multiline_end_anchor = matches_trailing_nl and not matches_mid_nl
                source = f"import re\nre.match({pattern!r}, s, {flag_src})\n"
                expected = [] if expect_clean else [f"oracle.py:2: {FINDING_MESSAGE}"]
                self.assertEqual(not non_multiline_end_anchor, expect_clean)
                self.assertEqual(findings(source, "oracle.py"), expected)
        bytes_pat = b"^x" + DOLLAR.encode("ascii")
        self.assertIsNotNone(self.runtime_match(bytes_pat, b"x\n", compile_first=True))
        self.assertIsNone(self.runtime_match(bytes_pat, b"x\nb", compile_first=True))


class ScanExceptionTests(unittest.TestCase):
    """Exercise exact exception sites and entry lifetime on a temporary source tree."""

    def setUp(self) -> None:
        """Create a fixture tree and an exception ending on the reference date."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.today = datetime.date(2026, 12, 2)
        self.entry = ScanException(
            path=".config/agent/hooks/block_evasion.py",
            rule=SCAN_RULE,
            sites=(2, 3),
            reason="Synthetic exception",
            category="C",
            entered=self.today - datetime.timedelta(days=10),
            expires=self.today,
        )
        self.exempted_file = self.root / self.entry.path
        self.exempted_file.parent.mkdir(parents=True)
        self.flagged_source = 'import re\nre.search(r"^x$", s)\nre.match(r"^y$", s)\n'
        self.exempted_file.write_text(self.flagged_source, encoding="utf-8")
        self.listed_hits = [f"{self.entry.path}:{line}: {FINDING_MESSAGE}" for line in (2, 3)]

    def test_colon_containing_sibling_path_is_not_exempted(self) -> None:
        """A similarly prefixed path listed first still keeps its own findings."""
        other_path = f"{self.entry.path}:other.py"
        other_hits = findings(self.flagged_source, other_path)
        self.assertEqual(other_hits, [f"{other_path}:{line}: {FINDING_MESSAGE}" for line in (2, 3)])
        hits = other_hits + self.listed_hits
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), other_hits)

    def test_syntax_error_on_exact_path_is_not_exempted(self) -> None:
        """An exception consumes only matching lint findings, never syntax errors."""
        self.exempted_file.write_text("def broken(:\n", encoding="utf-8")
        diagnostics, skipped = scan_paths(self.root, [self.entry.path])
        self.assertEqual(skipped, [])
        self.assertEqual(len(diagnostics), 1)
        self.assertTrue(diagnostics[0].startswith(f"{self.entry.path}: SyntaxError:"))
        hits = self.listed_hits + diagnostics
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), diagnostics)
        with self.assertRaises(AssertionError) as ctx:
            apply_scan_exceptions(diagnostics, (self.entry,), self.today)
        self.assertEqual(
            str(ctx.exception),
            f"{self.entry.path} ({self.entry.rule}): unused exception sites: {', '.join(self.listed_hits)}",
        )

    def test_finding_on_unlisted_line_is_not_exempted(self) -> None:
        """An additional finding on a different line remains."""
        self.exempted_file.write_text(self.flagged_source + 're.search(r"^z$", s)\n', encoding="utf-8")
        hits, skipped = scan_paths(self.root, [self.entry.path])
        self.assertEqual(skipped, [])
        unlisted = [f"{self.entry.path}:4: {FINDING_MESSAGE}"]
        self.assertEqual(hits, self.listed_hits + unlisted)
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), unlisted)

    def test_second_finding_on_listed_line_is_not_exempted(self) -> None:
        """Each listed site consumes one finding; a second finding on that line remains."""
        source = 'import re\nre.search("x$", s) or re.search("z$", s)\nre.match("y$", s)\n'
        hits = findings(source, self.entry.path)
        duplicate = [self.listed_hits[0]]
        self.assertEqual(hits, duplicate + self.listed_hits)
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), duplicate)

    def test_interpolated_constant_line_is_exempted_by_one_site(self) -> None:
        """An f-string with a joined constant is one finding, so one listed site exempts it."""
        source = f'import re\np = f"{{\'inside{DOLLAR}\'}}"\nre.match("y{DOLLAR}", s)\n'
        hits = findings(source, self.entry.path)
        self.assertEqual(hits, [f"{self.entry.path}:{line}: {FINDING_MESSAGE}" for line in (2, 3)])
        entry = dataclasses.replace(self.entry, sites=(2,))
        self.assertEqual(apply_scan_exceptions(hits, (entry,), self.today), hits[1:])

    def test_all_listed_sites_are_exempted_on_expiry_date(self) -> None:
        """The last day of the exception still consumes the listed findings."""
        hits, skipped = scan_paths(self.root, [self.entry.path])
        self.assertEqual(skipped, [])
        self.assertEqual(hits, self.listed_hits)
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), [])

    def test_duplicate_active_sites_are_rejected(self) -> None:
        """A repeated line in one active entry or shared between two entries is invalid."""
        first = dataclasses.replace(self.entry, sites=(2,))
        repeated = dataclasses.replace(self.entry, sites=(2, 2))
        hits = [self.listed_hits[0]] * 2
        for entries in ((repeated,), (first, self.entry)):
            with self.subTest(entries=entries):
                with self.assertRaises(AssertionError) as ctx:
                    apply_scan_exceptions(hits + self.listed_hits[1:], entries, self.today)
                self.assertEqual(
                    str(ctx.exception), f"{self.entry.path} ({self.entry.rule}): duplicate active exception site at line 2"
                )

    def test_unsupported_exception_rule_cannot_consume_finding(self) -> None:
        """An active entry for another rule cannot consume a matching finding."""
        entry = dataclasses.replace(self.entry, rule="other-rule", sites=(2,))
        with self.assertRaises(AssertionError) as ctx:
            apply_scan_exceptions(self.listed_hits[:1], (entry,), self.today)
        self.assertEqual(str(ctx.exception), f"{entry.path} (other-rule): unsupported exception rule")

    def test_different_rules_cannot_consume_same_site_twice(self) -> None:
        """An unsupported rule is refused even when two findings match the shared site."""
        supported = dataclasses.replace(self.entry, sites=(2,))
        unsupported = dataclasses.replace(supported, rule="other-rule")
        with self.assertRaises(AssertionError) as ctx:
            apply_scan_exceptions(self.listed_hits[:1] * 2, (supported, unsupported), self.today)
        self.assertEqual(str(ctx.exception), f"{unsupported.path} (other-rule): unsupported exception rule")

    def test_distinct_active_sites_in_separate_entries_are_consumed(self) -> None:
        """Separate active entries can cover different lines in the same file."""
        first = dataclasses.replace(self.entry, sites=(2,))
        second = dataclasses.replace(self.entry, sites=(3,))
        self.assertEqual(apply_scan_exceptions(self.listed_hits, (first, second), self.today), [])

    def test_exception_does_not_consume_sites_before_entry(self) -> None:
        """Each tracked exception keeps its findings the day before its entered date and consumes them on that date."""
        entries = TRACKED_SCAN_EXCEPTIONS
        self.assertEqual(sum(len(entry.sites) for entry in entries), 11)
        for entry in entries:  # Bounded by len(TRACKED_SCAN_EXCEPTIONS).
            with self.subTest(path=entry.path):
                hits = [f"{entry.path}:{line}: {FINDING_MESSAGE}" for line in entry.sites]
                before = entry.entered - datetime.timedelta(days=1)
                self.assertEqual(apply_scan_exceptions(hits, (entry,), before), hits)
                self.assertEqual(apply_scan_exceptions(hits, (entry,), entry.entered), [])

    def test_future_exception_does_not_duplicate_an_active_site(self) -> None:
        """An active entry consumes the sole finding when a future entry names the same site."""
        active = dataclasses.replace(self.entry, sites=(2,))
        tomorrow = self.today + datetime.timedelta(days=1)
        future = dataclasses.replace(active, entered=tomorrow, expires=tomorrow)
        self.assertEqual(apply_scan_exceptions(self.listed_hits[:1], (active, future), self.today), [])

    def test_exception_expired_yesterday_fails(self) -> None:
        """An expired exception fails with its path, rule and expiry date."""
        yesterday = self.today - datetime.timedelta(days=1)
        expired = dataclasses.replace(self.entry, expires=yesterday)
        hits, skipped = scan_paths(self.root, [expired.path])
        self.assertEqual(skipped, [])
        with self.assertRaises(AssertionError) as ctx:
            apply_scan_exceptions(hits, (expired,), self.today)
        self.assertEqual(
            str(ctx.exception), f"{expired.path} ({expired.rule}): exception expired on {yesterday}"
        )

    def test_exception_fails_when_one_listed_site_is_missing(self) -> None:
        """An active exception fails when it lists a missing finding."""
        self.exempted_file.write_text('import re\nre.search(r"^x$", s)\nre.fullmatch(r"y", s)\n', encoding="utf-8")
        hits, skipped = scan_paths(self.root, [self.entry.path])
        self.assertEqual(skipped, [])
        self.assertEqual(hits, self.listed_hits[:1])
        with self.assertRaises(AssertionError) as ctx:
            apply_scan_exceptions(hits, (self.entry,), self.today)
        self.assertEqual(
            str(ctx.exception), f"{self.entry.path} ({self.entry.rule}): unused exception sites: {self.listed_hits[1]}"
        )


@unittest.skipUnless(supervised_scan_supported(), SUPERVISED_SCAN_SKIP_REASON)
class RepoTests(unittest.TestCase):
    """Git-tracked Python files satisfy the '$' anchor rule with declared exceptions."""

    def test_tracked_python_files_have_no_unanchored_dollar_literals(self) -> None:
        """All tracked files ending in '.py' fit within MAX_FILE_BYTES and have no unexempted findings.

        An inherited SIGCHLD=SIG_IGN fails this test: the scan supervisor refuses to start its worker.
        """
        self.maxDiff = None
        with mock.patch.dict(globals(), {
            "scan_paths": mock.Mock(side_effect=AssertionError("parent attempted to scan paths")),
            "tracked_python_paths": mock.Mock(side_effect=AssertionError("parent attempted Git enumeration")),
        }):
            assert_scan_clean(self, ROOT, None, exceptions=TRACKED_SCAN_EXCEPTIONS)

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "child exit disposition tests require SIGCHLD")
    def test_tracked_scan_fails_with_ignored_sigchld(self) -> None:
        """Run the tracked-file test under SIGCHLD=SIG_IGN in a fixture child or in the SIG_IGN wrapper."""
        require_fixture_pread()
        if signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN:
            self.assert_tracked_scan_fails_with_ignored_sigchld()
            return
        result = run_child_exit_fixture(
            "signal.SIG_IGN", "scanner.RepoTests().assert_tracked_scan_fails_with_ignored_sigchld()",
        )
        self.assertEqual(result, "")

    def assert_tracked_scan_fails_with_ignored_sigchld(self) -> None:
        """Require one failure with the launch refusal, no skip and no worker launch."""
        outcome = unittest.TestResult()
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected scan launch")) as start:
            RepoTests("test_tracked_python_files_have_no_unanchored_dollar_literals").run(outcome)
        self.assertEqual((len(outcome.failures), outcome.errors, outcome.skipped), (1, [], []))
        self.assertIn("cannot start child process with SIGCHLD set to SIG_IGN", outcome.failures[0][1])
        start.assert_not_called()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--scan-worker":
        scan_worker_main(pathlib.Path(sys.argv[2]), float(sys.argv[3]))
    else:
        unittest.main()

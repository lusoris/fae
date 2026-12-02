# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint test for trailing '$' anchors in the match and search shapes listed below.

Use fullmatch without '$', or anchor with '\Z', when a match must reach the end of the string.
The lint reports a trailing unescaped '$' where it recognizes single-line matching or uses
the conservative flags or f-string checks described below. Bytes are scanned as latin-1,
one code point per byte, which preserves ASCII regex syntax.

Inline flags, comments and flags argument: a linear scan up to MAX_PATTERN_CHARS tracks '\'
escapes, '[...]' character classes (']' is literal right after '[' or '[^'), '(?#...)' comment
groups, global '(?<letters>)' groups, scoped '(?aiLmsux-imsx:...)' groups, and active
re.VERBOSE ('x') whitespace and '#...\n' comments (Python stdlib re documentation, 'Regular
Expression Syntax' and re.VERBOSE). Candidate '$' tokens inside '[...]', '(?#...)', or verbose
comments are not anchors; trailing ')', closed '(?#...)', and active verbose trivia after '$'
preserve the '$' anchor state. Flags expressions evaluate int constants (not bool),
<re_mod>.<NAME> and resolved bare imported flag names under |, &, ^, + and unary ~, up to
MAX_FLAG_NODES ast.expr nodes. If flags are unknown, the lint scans with external MULTILINE
off and tries both external VERBOSE settings. Above MAX_PATTERN_CHARS, the scanner only
checks for an unescaped '$' after dropping trailing ')'.

Binding model

1. Module identity. The lint collects bindings throughout the file, including nested and
   conditional code. A name may be the re module if any binding is an import of that module.
   Bare dotted imports such as 'import re._parser' bind 're'. Dotted imports with an
   alias bind the submodule. Calls through possible module names use the re APIs below.
2. Flags. A qualified flag needs a name whose bindings are all re module imports. A bare
   flag needs only 'from re import <FLAG>' bindings of the same flag value. Star imports
   make imported flag names and module-qualified flags unknown. Unknown flags use the
   MULTILINE-off and dual-VERBOSE scans described above.
3. Callables. A name may represent any of re.match, re.search and re.compile through
   a from-re import, a module-qualified assignment, or an assignment from another name.
   A bounded queue propagates each possible callable kind through aliases independently.
4. Pattern values. A name or final attribute name (shared by 'a.p', 'self.p' and 'C.p')
   is flagged if any write to that key supplies a flagged pattern. Writes include
   assignments, annotated assignments with values, walruses, and import bindings. Matching
   tuple or list displays without starred values are paired element by element.
   Starred targets supply no pattern value. Flags are checked on inline
   patterns and compile calls. A flagged key stays flagged when passed to match or search.
   Flagged values are single-line trailing-dollar str or bytes literals, f-strings as
   described below, recognized compile calls of flagged patterns, and aliases of flagged
   keys. Compile calls require flags that do not establish MULTILINE. A bounded queue
   propagates flagged keys, including through compile calls with named patterns.
5. Unknown values. Function parameters, other call results, subscripts, getattr, globals()
   and dynamic imports supply no pattern or callable value. Their use alone yields no
   finding. A known write to the same key can still cause a finding.

For a plain '{NAME}' interpolation without conversion or format specifier, the lint
uses a single file-wide str literal binding. Resolution is bounded by MAX_WALK_NODES
parts and MAX_FSTRING_CHARS characters. Resolved f-strings use the literal scanner.
An unresolved f-string with a final literal ending in an unescaped '$' after dropping
trailing ')' is flagged, even with known flags at a direct match or search call.

The repository scan uses one worker with a shared deadline for Git path enumeration,
reads, decoding and parsing. Tracked regular files are decoded via importlib.util.decode_source
with PEP 263 encoding declarations and UTF-8 BOM support. Read, decode and parse errors
are findings. A timeout reports the last path the worker said it started.

Supervisor limits

The deadline starts before Popen. A launch that stalls inside Popen before the child
execs can block beyond the deadline. The runner signals the process group only if its
timed wait for the leader raises TimeoutExpired, before the runner reaps the leader.
When the wait returns an exit status, the runner neither signals nor reaps group members
that outlive the leader. It also does not reap group members it adopts as PID 1 or a child
subreaper.
The worker's only child is git ls-files. The worker waits for Git with the remaining
budget. On an I/O, path-output or wait-timeout error, it calls kill and tries to reap
Git within the remaining budget.

What the lint detects

- Direct match and search calls through a possible re module or imported or assigned
  re callable, with a flagged str, bytes or f-string pattern.
- Inline compile results, through the same module and callable forms, used as match or
  search receivers or passed as patterns to a recognized re.match or re.search call.
- Flagged names and final attribute names used in either position, including aliases and
  values assigned by matching tuple or list unpacking.

Shapes outside this closed list are unchecked. Runtime oracle tests and review provide
the second barrier.

Reported although safe

- A name has a flagged write followed by a safe write before the call.
- One function reuses a name another function assigned a flagged value.
- An attribute on one object shares its final name with a flagged attribute on another.
- A negative lookahead with '$' rejects a trailing newline, as in re.match(r"a(?!$)", "a\n").

Examples of unchecked shapes

- A pattern supplied only by a function parameter, other call result, subscript,
  getattr or globals() lookup.
- A regex module or callable obtained only through a dynamic import.
- Unpacking from a value that is not a tuple or list display of the same length,
  or from a display with a starred value.
- An unresolved f-string that ends with an interpolation rather than literal text.

Oracle (Python stdlib re documentation): '$' matches the end of the string OR just before
the newline at the end of the string in default single-line mode, so re.match(r"^a$", "a\n")
matches, whereas re.fullmatch(r"a", "a\n") and re.match(r"a\Z", "a\n") return None.
"""

from __future__ import annotations

import ast
import collections
import dataclasses
import datetime
import importlib.util
import io
import json
import os
import pathlib
import signal
import re
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from typing import BinaryIO, Callable
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRACKED_FILES = 10_000
MAX_TRACKED_OUTPUT_BYTES = 64 * 1024 * 1024
SCAN_DEADLINE_SECONDS = 30
WORKER_REAP_SECONDS = 2
MAX_WORKER_OUTPUT_BYTES = 64 * 1024 * 1024
SUPERVISED_SCAN_SKIP_REASON = "supervised scan worker needs POSIX process groups (os.killpg)"
MAX_FLAG_NODES = 64
MAX_WALK_NODES = 4096
MAX_FSTRING_CHARS = 65_536
# HISS-02: scalar upper bounds on whole-module iterative AST walks and linear pattern scans.
MAX_AST_NODES = 2 * MAX_FILE_BYTES
MAX_PATTERN_CHARS = MAX_FILE_BYTES
INLINE_FLAG_CHARS = frozenset("aiLmsux")
NEG_INLINE_FLAG_CHARS = frozenset("imsx")
VERBOSE_WHITESPACE = frozenset(" \t\n\r\f\v")
TYPE_ALIAS_NODE = getattr(ast, "TypeAlias", ())
CHECKED_METHODS = ("match", "search")
RE_CALLABLES = (*CHECKED_METHODS, "compile")
TYPE_PARAM_NODES = tuple(getattr(ast, name) for name in ("TypeVar", "ParamSpec", "TypeVarTuple") if hasattr(ast, name))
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
        sites=(459, 514, 839),
        reason=(
            r"Praetor renders this hook. The first branch of (?:[^-A-Za-z0-9_]|$) matches a "
            r"final newline, so $ and \Z give the same re.search truth value for every input. "
            "The fix belongs in the Praetor template."
        ),
        category="C",
        entered=datetime.date(2026, 12, 2),
        expires=datetime.date(2026, 12, 12),
    ),
)

@dataclasses.dataclass
class ModuleIndex:
    """File-wide bindings, value writes, and calls gathered in one bounded AST walk."""

    bindings: dict[str, list[str | ast.expr | None]] = dataclasses.field(default_factory=dict)
    writes: list[tuple[str, ast.expr]] = dataclasses.field(default_factory=list)
    calls: list[ast.Call] = dataclasses.field(default_factory=list)
    star_import: bool = False
    may_be_re: set[str] = dataclasses.field(default_factory=set)
    only_re: set[str] = dataclasses.field(default_factory=set)
    callables: dict[str, set[str]] = dataclasses.field(default_factory=dict)
    flag_values: dict[str, int] = dataclasses.field(default_factory=dict)
    strings: dict[str, str] = dataclasses.field(default_factory=dict)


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


_alias_work: collections.Counter[str] | None = None


def pattern_ends_in_dollar(pattern: str) -> bool:
    r"""Return True when pattern, after dropping trailing ')', ends in an unescaped '$'."""
    stripped = pattern.rstrip(")")
    if not stripped.endswith("$"):
        return False
    prefix = stripped[:-1]
    backslashes = len(prefix) - len(prefix.rstrip("\\"))
    return backslashes % 2 == 0


def extract_arg(call: ast.Call, index: int, keyword_name: str) -> ast.expr | None:
    """Return the positional argument at index or keyword_name value, if present."""
    if len(call.args) > index:
        return call.args[index]
    for keyword in call.keywords:
        if keyword.arg == keyword_name:
            return keyword.value
    return None


def flag_expr_nodes(flags: ast.expr) -> list[ast.expr]:
    """Return flags's ast.expr nodes in post-order (operators, attributes, leaves; not ast.Load)."""
    todo: list[ast.expr] = [flags]
    rev_post: list[ast.expr] = []
    for _ in range(MAX_WALK_NODES):  # HISS-02: bounded expression walk.
        if not todo:
            rev_post.reverse()
            return rev_post
        node = todo.pop()
        rev_post.append(node)
        todo.extend(child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr))
    return [flags] * (MAX_WALK_NODES + 1)


def apply_flag_binop(op: ast.operator, left: int, right: int) -> int | None:
    """Evaluate a supported integer binary operator (|, &, ^, +) or return None."""
    if isinstance(op, ast.BitOr):
        return left | right
    if isinstance(op, ast.BitAnd):
        return left & right
    if isinstance(op, ast.BitXor):
        return left ^ right
    if isinstance(op, ast.Add):
        return left + right
    return None


def eval_flag_operator(node: ast.UnaryOp | ast.BinOp, stack: list[object]) -> bool:
    """Apply unary ~ or binary |, &, ^, + to top int operand(s) on stack."""
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, ast.Invert) or not stack:
            return False
        operand = stack.pop()
        if not isinstance(operand, int):
            return False
        stack.append(~operand)
        return True
    if len(stack) < 2:
        return False
    right = stack.pop()
    left = stack.pop()
    if not isinstance(left, int) or not isinstance(right, int):
        return False
    combined = apply_flag_binop(node.op, left, right)
    if combined is None:
        return False
    stack.append(combined)
    return True


def eval_flag_step(
    node: ast.expr,
    stack: list[object],
    re_module: object,
    index: ModuleIndex,
) -> bool:
    """Evaluate one flags expression node or return False when its value is unknown."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, int) and not isinstance(node.value, bool):
            stack.append(int(node.value))
            return True
        return False
    if isinstance(node, ast.Name):
        if node.id in index.flag_values:
            stack.append(index.flag_values[node.id])
            return True
        if node.id in index.only_re:
            stack.append(re_module)
            return True
        return False
    if isinstance(node, ast.Attribute):
        if stack and stack.pop() is re_module and node.attr in re.RegexFlag.__members__:
            stack.append(int(re.RegexFlag[node.attr]))
            return True
        return False
    if isinstance(node, (ast.UnaryOp, ast.BinOp)):
        return eval_flag_operator(node, stack)
    return False


def eval_flag_expr(flags: ast.expr, index: ModuleIndex) -> int | None:
    """Evaluate flags to an int via a bounded post-order stack, or None if unknown."""
    nodes = flag_expr_nodes(flags)
    if len(nodes) > MAX_FLAG_NODES:
        return None
    re_module = object()
    stack: list[object] = []
    for node in nodes:
        if not eval_flag_step(node, stack, re_module, index):
            return None
    if len(stack) == 1 and isinstance(stack[0], int):
        return stack[0]
    return None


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
    """Parse '(?<letters>)' or '(?aiLmsux-imsx:...)' starting after '(?' at start."""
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
    state.dollar_is_bad = ch == "$" and not eff_m


def scan_pattern_unanchored_dollar(pattern: str, ext_m: bool, ext_x: bool) -> bool:
    r"""Return True when pattern ends in an unescaped non-MULTILINE '$' under (ext_m, ext_x).

    Tracks escapes, '[...]' character classes, '(?#...)' comments, global and scoped inline
    'm'/'x' flags, and re.VERBOSE whitespace and '#...\n' comments (Python stdlib re
    documentation, 'Regular Expression Syntax' and re.VERBOSE). Rejects '$' inside '(?#...)'
    or verbose comments, and preserves '$' across trailing ')', closed '(?#...)', and active
    verbose whitespace and comments.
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
    """Scan a pattern with known flags or both VERBOSE modes if flags are unknown."""
    if flag_bits is None:
        return scan_pattern_unanchored_dollar(
            pattern, ext_m=False, ext_x=False
        ) or scan_pattern_unanchored_dollar(pattern, ext_m=False, ext_x=True)
    return scan_pattern_unanchored_dollar(
        pattern, ext_m=bool(flag_bits & re.MULTILINE), ext_x=bool(flag_bits & re.VERBOSE)
    )


def resolve_interpolation(part: ast.FormattedValue, strings: dict[str, str]) -> str | None:
    """Resolve a plain '{NAME}' using an unambiguous file-wide str literal binding."""
    if part.conversion == -1 and part.format_spec is None and isinstance(part.value, ast.Name):
        return strings.get(part.value.id)
    return None


def resolve_joined_str(node: ast.JoinedStr, strings: dict[str, str]) -> str | None:
    """Resolve an f-string within the part and character bounds, or return None."""
    if len(node.values) > MAX_WALK_NODES:
        return None
    parts: list[str] = []
    total_chars = 0
    for part in node.values:  # Bounded by MAX_WALK_NODES above.
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            piece: str | None = part.value
        elif isinstance(part, ast.FormattedValue):
            piece = resolve_interpolation(part, strings)
        else:
            piece = None
        if piece is None or total_chars + len(piece) > MAX_FSTRING_CHARS:
            return None
        total_chars += len(piece)
        parts.append(piece)
    return "".join(parts)


def unresolved_joined_str_ends_in_dollar(node: ast.JoinedStr) -> bool:
    """Return True when an unresolved f-string's final part is a literal ending in '$'.

    The suffix alone can establish a possible anchor when an interpolation is unknown.
    """
    if not node.values:
        return False
    last = node.values[-1]
    return (
        isinstance(last, ast.Constant)
        and isinstance(last.value, str)
        and pattern_ends_in_dollar(last.value)
    )


def import_binding(node: ast.Import | ast.ImportFrom, alias: ast.alias) -> str | None:
    """Identify imports of the re module and supported re callables or flags."""
    if isinstance(node, ast.Import):
        if alias.name == "re" or (alias.asname is None and alias.name.startswith("re.")):
            return "re"
    elif node.level == 0 and node.module == "re":
        if alias.name in RE_CALLABLES or alias.name in re.RegexFlag.__members__:
            return alias.name
    return None


def record_import(node: ast.Import | ast.ImportFrom, index: ModuleIndex) -> None:
    """Record each named import and uncertainty from star imports."""
    for alias in node.names:  # Bounded by len(node.names).
        if alias.name == "*":
            index.star_import = True
        else:
            name = alias.asname or alias.name.partition(".")[0]
            index.bindings.setdefault(name, []).append(import_binding(node, alias))


def pattern_key(node: ast.expr | None) -> str | None:
    """Use the bare name or the final attribute name as a pattern key."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def target_elements(target: ast.Tuple | ast.List, value: ast.expr | None) -> list[ast.expr | None]:
    """Pair a matching display with its targets or mark each unpacked value unknown."""
    if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts):
        if not any(isinstance(item, ast.Starred) for item in value.elts):
            return list(value.elts)
    return [None] * len(target.elts)


def record_target_writes(target: ast.expr, value: ast.expr | None, index: ModuleIndex) -> None:
    """Collect name bindings and supported pattern values from an assignment target."""
    todo = [(target, value)]
    for _ in range(MAX_AST_NODES + 1):
        if not todo:
            return
        target, value = todo.pop()
        if isinstance(target, (ast.Tuple, ast.List)):
            todo.extend(zip(target.elts, target_elements(target, value)))
        elif isinstance(target, ast.Starred):
            todo.append((target.value, None))
        else:
            if isinstance(target, ast.Name):
                index.bindings.setdefault(target.id, []).append(value)
            if value is not None and (key := pattern_key(target)) is not None:
                index.writes.append((key, value))
    raise ValueError(f"assignment target exceeds {MAX_AST_NODES} AST nodes")


def unknown_binding_targets(node: ast.AST) -> tuple[ast.expr, ...] | list[ast.expr]:
    """Return targets that introduce or invalidate bindings without a supported value."""
    if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension, ast.AugAssign)):
        return (node.target,)
    if isinstance(node, ast.withitem) and node.optional_vars is not None:
        return (node.optional_vars,)
    if isinstance(node, ast.Delete):
        return node.targets
    if TYPE_ALIAS_NODE and isinstance(node, TYPE_ALIAS_NODE):
        return (node.name,)
    return ()


def declared_name(node: ast.AST) -> str | None:
    """Return a parameter, definition name, exception binding or match capture."""
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar, *TYPE_PARAM_NODES)):
        return node.name
    if isinstance(node, ast.MatchMapping):
        return node.rest
    return None


def record_node(node: ast.AST, index: ModuleIndex) -> None:
    """Collect the facts supplied by one AST node without following scope or order."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        record_import(node, index)
    elif isinstance(node, ast.Assign):
        for target in node.targets:  # Bounded by len(node.targets).
            record_target_writes(target, node.value, index)
    elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
        if node.value is not None:
            record_target_writes(node.target, node.value, index)
    elif isinstance(node, ast.Call):
        index.calls.append(node)
    else:
        if (name := declared_name(node)) is not None:
            index.bindings.setdefault(name, []).append(None)
        for target in unknown_binding_targets(node):  # Bounded by the number of targets.
            record_target_writes(target, None, index)


def unique_flag(bindings: list[str | ast.expr | None]) -> int | None:
    """Resolve repeated imports only when all bindings denote the same flag value."""
    bits = set()
    for binding in bindings:  # Bounded by len(bindings).
        if not isinstance(binding, str) or binding not in re.RegexFlag.__members__:
            return None
        bits.add(int(re.RegexFlag[binding]))
    return bits.pop() if len(bits) == 1 else None


def index_imports_and_strings(index: ModuleIndex) -> None:
    """Separate possible module identities from definite flag and str bindings."""
    for name, bindings in index.bindings.items():  # Bounded by the AST node count.
        if "re" in bindings:
            index.may_be_re.add(name)
        if index.star_import:
            continue
        if all(binding == "re" for binding in bindings):
            index.only_re.add(name)
        if (flag := unique_flag(bindings)) is not None:
            index.flag_values[name] = flag
        first = bindings[0]
        if len(bindings) == 1 and isinstance(first, ast.Constant) and isinstance(first.value, str):
            index.strings[name] = first.value


def build_module_index(tree: ast.Module, path: str) -> ModuleIndex:
    """Collect the file's bindings and calls in one pass, failing on excess AST nodes."""
    index = ModuleIndex()
    todo: list[ast.AST] = [tree]
    for _ in range(MAX_AST_NODES):
        if not todo:
            break
        node = todo.pop()
        record_node(node, index)
        todo.extend(ast.iter_child_nodes(node))
    if todo:
        raise ValueError(f"{path}: AST exceeds {MAX_AST_NODES} nodes")
    index_imports_and_strings(index)
    return index


def unwrap_named_expr(node: ast.expr | None) -> ast.expr | None:
    """Follow nested walrus values within the expression-walk bound."""
    for _ in range(MAX_WALK_NODES):
        if not isinstance(node, ast.NamedExpr):
            return node
        node = node.value
    raise ValueError(f"nested walruses exceed {MAX_WALK_NODES} nodes")


def propagate_aliases(
    flagged: set[str], watchers: dict[str, list[str]], edge_bound: int, work_kind: str
) -> set[str]:
    """Visit each reachable key and each of its outgoing edges once."""
    queue = collections.deque(flagged)
    for _ in range(len(flagged) + edge_bound):
        if not queue:
            break
        source = queue.popleft()
        for target in watchers.get(source, ()):  # Bounded by the indexed edges.
            if _alias_work is not None:
                _alias_work[work_kind] += 1
            if target not in flagged:
                flagged.add(target)
                queue.append(target)
    return flagged


def index_callables(index: ModuleIndex) -> None:
    """Seed each re callable kind and propagate it through assignments to bare names."""
    seeds: dict[str, set[str]] = {kind: set() for kind in RE_CALLABLES}
    watchers: dict[str, list[str]] = {}
    edge_count = 0
    for name, bindings in index.bindings.items():  # Bounded by the AST node count.
        for binding in bindings:  # Bounded by the writes to this name.
            value = unwrap_named_expr(binding) if isinstance(binding, ast.expr) else binding
            if isinstance(value, str) and value in seeds:
                seeds[value].add(name)
            elif isinstance(value, ast.Name):
                watchers.setdefault(value.id, []).append(name)
                edge_count += 1
            elif isinstance(value, ast.Attribute) and is_module_callable(value, RE_CALLABLES, index):
                seeds[value.attr].add(name)
    for kind, names in seeds.items():  # Three callable kinds.
        index.callables[kind] = propagate_aliases(names, watchers, edge_count, "callables")


def is_module_callable(node: ast.Attribute, kinds: tuple[str, ...], index: ModuleIndex) -> bool:
    """Recognize checked module attributes through any possible re import."""
    return isinstance(node.value, ast.Name) and node.value.id in index.may_be_re and node.attr in kinds


def is_re_call(func: ast.expr, kinds: tuple[str, ...], index: ModuleIndex) -> bool:
    """Recognize a module-qualified callable or any matching kind of a bare callable."""
    if isinstance(func, ast.Attribute):
        return is_module_callable(func, kinds, index)
    return isinstance(func, ast.Name) and any(func.id in index.callables[kind] for kind in kinds)


def literal_is_flagged(node: ast.expr | None, flags: int | None) -> bool:
    """Scan supported literal regex text with known or conservative flags."""
    if not isinstance(node, ast.Constant):
        return False
    if isinstance(node.value, (str, bytes)):
        pattern = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
        return is_unanchored_dollar_pattern(pattern, flags)
    return False


def pattern_fact(
    node: ast.expr | None, flags: int | None, index: ModuleIndex
) -> bool | str:
    """Return a direct flag result or a dependency on a named pattern key."""
    for _ in range(MAX_WALK_NODES):
        node = unwrap_named_expr(node)
        if not isinstance(node, ast.Call) or not is_re_call(node.func, ("compile",), index):
            break
        flags = call_flags(node, 1, index)
        if flags is not None and flags & re.MULTILINE:
            return False
        node = extract_arg(node, 0, "pattern")
    else:
        raise ValueError(f"nested compile calls exceed {MAX_WALK_NODES} nodes")
    if (key := pattern_key(node)) is not None:
        return key
    if isinstance(node, ast.JoinedStr):
        text = resolve_joined_str(node, index.strings)
        if text is not None:
            return is_unanchored_dollar_pattern(text, flags)
        return unresolved_joined_str_ends_in_dollar(node)
    return literal_is_flagged(node, flags)


def call_flags(call: ast.Call, flags_position: int, index: ModuleIndex) -> int | None:
    """Read flags at the call's signature position, defaulting omitted flags to zero."""
    expr = extract_arg(call, flags_position, "flags")
    return eval_flag_expr(expr, index) if expr is not None else 0


def propagate_flagged_bindings(index: ModuleIndex) -> set[str]:
    """Index direct flagged writes and dependencies, then propagate them to aliases."""
    seeds: set[str] = set()
    watchers: dict[str, list[str]] = {}
    for key, value in index.writes:  # Bounded by the AST node count.
        fact = pattern_fact(value, 0, index)
        if isinstance(fact, str):
            watchers.setdefault(fact, []).append(key)
        elif fact:
            seeds.add(key)
    return propagate_aliases(seeds, watchers, len(index.writes), "patterns")


def is_flagged_call(call: ast.Call, index: ModuleIndex, flagged: set[str]) -> bool:
    """Check both regex function arguments and match/search receivers."""
    func = call.func
    if is_re_call(func, CHECKED_METHODS, index):
        argument = extract_arg(call, 0, "pattern")
        fact = pattern_fact(argument, call_flags(call, 2, index), index)
        if fact is True or fact in flagged:
            return True
    if isinstance(func, ast.Attribute) and func.attr in CHECKED_METHODS:
        receiver = unwrap_named_expr(func.value)
        if isinstance(receiver, (ast.Name, ast.Attribute, ast.Call)):
            fact = pattern_fact(receiver, 0, index)
            return fact is True or fact in flagged
    return False


def findings(source: str, path: str) -> list[str]:
    """Return findings for supported match/search calls in source order."""
    index = build_module_index(ast.parse(source, filename=path), path)
    index_callables(index)
    flagged = propagate_flagged_bindings(index)
    hits = sorted(
        (call.lineno, call.col_offset) for call in index.calls if is_flagged_call(call, index, flagged)
    )
    return [f"{path}:{line}: {FINDING_MESSAGE}" for line, _ in hits]


def decode_python_source(raw: bytes) -> str:
    """Decode Python source bytes per PEP 263 encoding declarations and UTF-8 BOM rules.

    Uses importlib.util.decode_source (Python stdlib importlib.util documentation;
    Python Language Reference, Lexical analysis, 'Encoding declarations').
    """
    return importlib.util.decode_source(raw)


def read_tracked_paths(stream: BinaryIO) -> list[str]:
    """Consume NUL-delimited paths, failing at the first byte past either bound."""
    paths: list[str] = []
    entry = bytearray()
    for _ in range(MAX_TRACKED_OUTPUT_BYTES):
        byte = stream.read(1)
        if not byte:
            break
        if len(paths) == MAX_TRACKED_FILES:
            raise ValueError(f"{len(paths) + 1} tracked Python files exceed bound {MAX_TRACKED_FILES}")
        if byte == b"\0":
            paths.append(os.fsdecode(bytes(entry)))
            entry.clear()
        else:
            entry.extend(byte)
    else:
        if stream.read(1):
            raise ValueError(f"tracked Python path output exceeds {MAX_TRACKED_OUTPUT_BYTES} bytes")
    if entry:
        raise ValueError("unterminated tracked Python path")
    return paths


def seconds_left(deadline: float, clock: Callable[[], float] = time.monotonic) -> float:
    """Return the remaining monotonic budget, clamped to zero."""
    return max(0, deadline - clock())


def tracked_python_paths(root: pathlib.Path, deadline: float) -> list[str]:
    """List tracked Python paths within the worker's process group and budget."""
    command = ["git", "ls-files", "-z", "--", "*.py"]
    process = subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE)
    assert process.stdout is not None
    try:
        with process.stdout:
            paths = read_tracked_paths(process.stdout)
        status = process.wait(timeout=seconds_left(deadline))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        process.kill()
        process.wait(timeout=seconds_left(deadline))
        raise
    if status:
        raise subprocess.CalledProcessError(status, command)
    return sorted(paths)


def read_regular_file(path: pathlib.Path, max_bytes: int) -> bytes:
    """Read a bounded prefix after checking the type of the opened descriptor."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return handle.read(max_bytes + 1)
    finally:
        os.close(fd)


def scan_paths(
    root: pathlib.Path,
    rel_paths: list[str],
    max_bytes: int = MAX_FILE_BYTES,
    *,
    report_started: Callable[[str], None] | None = None,
) -> tuple[list[str], list[str]]:
    """Scan supplied paths, reporting each start and recording refusals and errors."""
    all_findings: list[str] = []
    skipped: list[str] = []
    for rel_path in rel_paths:  # Bounded by len(rel_paths).
        if report_started is not None:
            report_started(rel_path)
        try:
            raw = read_regular_file(root / rel_path, max_bytes)
            if len(raw) > max_bytes:
                skipped.append(f"{rel_path}: skipped (exceeds {max_bytes} bytes)")
                continue
            source = decode_python_source(raw)
            file_findings = findings(source, rel_path)
        except (LookupError, OSError, RecursionError, SyntaxError, ValueError) as exc:
            all_findings.append(f"{rel_path}: {type(exc).__name__}: {exc}")
            continue
        all_findings.extend(file_findings)
    return all_findings, skipped


def report_path_started(path: str) -> None:
    """Send an escaped progress record before a worker opens the path."""
    print(f"START {json.dumps(path)}", flush=True)


def scan_worker_main(root: pathlib.Path, deadline: float) -> None:
    """Enumerate and scan the repository inside the deadline-supervised process."""
    paths = tracked_python_paths(root, deadline)
    result = scan_paths(root, paths, report_started=report_path_started)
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


def stop_scan_worker(process: subprocess.Popen[bytes]) -> None:
    """Signal the timed-out worker group before reaping its leader."""
    group_id = process.pid
    if group_id <= 1:
        raise ValueError(f"invalid scan worker process group {group_id}")
    try:
        os.killpg(group_id, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=WORKER_REAP_SECONDS)


def supervised_scan_supported() -> bool:
    """Use os.killpg availability to identify platforms that support the supervisor."""
    return hasattr(os, "killpg")


def run_scan_worker(
    argv: list[str], timeout: float = SCAN_DEADLINE_SECONDS, *, clock: Callable[[], float] = time.monotonic
) -> bytes:
    """Wait for the leader, signal its group on wait timeout, and read bounded output."""
    deadline = clock() + timeout
    deadline_error = None
    cleanup = ""
    with tempfile.TemporaryFile() as output_file:
        process = subprocess.Popen(
            [*argv, str(deadline)], stdout=output_file, start_new_session=True
        )
        remaining = seconds_left(deadline, clock)
        status = None
        try:
            status = process.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            deadline_error = exc
            try:
                stop_scan_worker(process)
            except subprocess.TimeoutExpired:
                cleanup = "; worker could not be reaped within the cleanup bound"
        expired = deadline_error is not None or clock() >= deadline
        output_file.seek(0)
        output = output_file.read(MAX_WORKER_OUTPUT_BYTES + 1)
    if expired:
        message = f"scan deadline ({timeout:g} s) exceeded at {last_started_path(output)}"
        raise AssertionError(message + cleanup) from deadline_error
    if status:
        raise AssertionError(f"scan worker exited with status {status} at {last_started_path(output)}")
    if len(output) > MAX_WORKER_OUTPUT_BYTES:
        raise AssertionError(f"scan worker output exceeds {MAX_WORKER_OUTPUT_BYTES} bytes at {last_started_path(output)}")
    return output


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
    return parse_scan_output(run_scan_worker(argv))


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


class NegativeTests(unittest.TestCase):
    """Examples of flagged trailing '$' anchors in match and search calls."""

    def test_compiled_pattern_argument_is_flagged(self) -> None:
        """Finding 1 false negative: re.search accepts a compiled pattern argument."""
        source = r'import re; p = re.compile("x$"); re.search(p, "x\n")'
        self.assertEqual(findings(source, "t.py"), [f"t.py:1: {FINDING_MESSAGE}"])
        inline = r'import re; re.search(pattern=re.compile("x$"), string="x\n")'
        self.assertEqual(findings(inline, "t.py"), [f"t.py:1: {FINDING_MESSAGE}"])
        safe = r'import re; p = re.compile("x$", re.M); re.match(p, "x\n")'
        self.assertEqual(findings(safe, "t.py"), [])

    def test_named_pattern_argument_is_flagged(self) -> None:
        """Finding 2 false negative: module and local single-binding constants are patterns."""
        source = r'import re; PAT = "x$"; re.match(PAT, "x\n")'
        self.assertEqual(findings(source, "t.py"), [f"t.py:1: {FINDING_MESSAGE}"])
        local = 'import re\ndef f():\n    PAT = "x$"\n    return re.match(PAT, "x\\n")\n'
        self.assertEqual(findings(local, "t.py"), [f"t.py:4: {FINDING_MESSAGE}"])

    def test_shadowed_re_flag_receiver_is_flagged(self) -> None:
        """Finding 3 false negative: the lambda parameter's rx.M is not re.MULTILINE."""
        source = (
            "import re as rx; from re import match; from types import SimpleNamespace\n"
            r'(lambda rx: match("x$", "x\n", rx.M))(SimpleNamespace(M=0))'
        )
        self.assertEqual(findings(source, "t.py"), [f"t.py:2: {FINDING_MESSAGE}"])

    def test_escaped_newline_in_verbose_comment_is_flagged(self) -> None:
        """Finding 4 false negative: an escaped newline leaves verbose comment mode active."""
        source = 'import re\n' + r're.match("(?x)^x$ # \x5c\nignored", "x\n")'
        self.assertEqual(findings(source, "t.py"), [f"t.py:2: {FINDING_MESSAGE}"])
        even_backslashes = r're.match("(?x)^x$ # \x5c\x5c\nignored", "x\n")'
        self.assertEqual(findings('import re\n' + even_backslashes, "t.py"), [])

    def test_direct_re_match_with_dollar_is_flagged(self) -> None:
        """re.match(r'^a$', s) produces a finding on its call line."""
        source = 'import re\nre.match(r"^a$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_direct_re_search_with_dollar_is_flagged(self) -> None:
        """re.search('b$', s) produces a finding on its call line."""
        source = 'import re\nre.search("b$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_compiled_match_and_search_are_flagged(self) -> None:
        """P = re.compile(r'^a$') flags both P.match(s) and P.search(s)."""
        source = 'import re\nP = re.compile(r"^a$")\nP.match(s)\nP.search(s)\n'
        expected = [f"sample.py:3: {FINDING_MESSAGE}", f"sample.py:4: {FINDING_MESSAGE}"]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_dollar_before_or_after_group_close_is_flagged(self) -> None:
        """Both r'^(?:a|b)$' and r'^(?:a|b$)' (anchor before trailing ')') are flagged."""
        source = 'import re\nre.match(r"^(?:a|b)$", s)\nre.match(r"^(?:a|b$)", s)\n'
        expected = [f"sample.py:2: {FINDING_MESSAGE}", f"sample.py:3: {FINDING_MESSAGE}"]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_even_backslashes_before_dollar_is_flagged(self) -> None:
        r"""re.match(r'a\\$', s) has an escaped backslash followed by a real '$' anchor."""
        source = 'import re\nre.match(r"a\\\\$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_cleared_or_zero_multiline_flags_are_flagged(self) -> None:
        """Flags expressions whose value clears MULTILINE or equals 0 produce findings."""
        source = (
            "import re\n"
            're.match(r"^a$", s, re.I & ~re.M)\n'
            're.match(r"^a$", s, re.M ^ re.M)\n'
            're.match(r"^a$", s, ~re.M & re.M)\n'
            're.match(r"^a$", s, flags=re.I & ~re.MULTILINE)\n'
            're.match(r"^a$", s, flags=0)\n'
            'P = re.compile(r"^a$", re.I & ~re.M)\n'
            "P.match(s)\n"
        )
        expected = [
            f"sample.py:2: {FINDING_MESSAGE}",
            f"sample.py:3: {FINDING_MESSAGE}",
            f"sample.py:4: {FINDING_MESSAGE}",
            f"sample.py:5: {FINDING_MESSAGE}",
            f"sample.py:6: {FINDING_MESSAGE}",
            f"sample.py:8: {FINDING_MESSAGE}",
        ]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_re_noflag_is_flagged(self) -> None:
        """re.NOFLAG (value 0) does not enable MULTILINE and produces a finding where present."""
        if not hasattr(re, "NOFLAG"):
            self.skipTest("re.NOFLAG was added in Python 3.11 and is absent on this interpreter")
        source = 'import re\nre.match(r"^a$", s, re.NOFLAG)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_unknown_flags_expressions_are_flagged(self) -> None:
        """Variables, calls, subscripts, bools, unsupported ops and non-re attrs are not exempt."""
        source = (
            "import re\n"
            're.match(r"^a$", s, flags=f)\n'
            're.match(r"^a$", s, flags=int(re.M))\n'
            're.match(r"^a$", s, flags=re.M[0])\n'
            're.match(r"^a$", s, flags=True)\n'
            're.match(r"^a$", s, flags=re.M - 0)\n'
            're.match(r"^a$", s, flags=+re.M)\n'
            're.match(r"^a$", s, flags=other.M)\n'
            're.match(r"^a$", s, flags=re)\n'
        )
        expected = [f"sample.py:{line}: {FINDING_MESSAGE}" for line in range(2, 10)]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_inline_compiled_match_and_search_are_flagged(self) -> None:
        """Inline re.compile('$').match/.search calls (single- and two-line) report outer call line."""
        source = (
            "import re\n"
            're.compile(r"^x$").match(s)\n'
            're.compile(r"^x$").search(s)\n'
            "(\n"
            '    re.compile(r"^x$")).match(s)\n'
            're.compile(r"^x$").search(\n'
            "    s)\n"
            're.compile(r"^x$", re.I & ~re.M).match(s)\n'
        )
        expected = [
            f"sample.py:2: {FINDING_MESSAGE}",
            f"sample.py:3: {FINDING_MESSAGE}",
            f"sample.py:4: {FINDING_MESSAGE}",
            f"sample.py:6: {FINDING_MESSAGE}",
            f"sample.py:8: {FINDING_MESSAGE}",
        ]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_aliased_re_module_calls_and_flags_are_flagged(self) -> None:
        """'import re as r' reports r.match, r.search, r.compile(...).match and flags=r.I."""
        source = (
            "import re as r\n"
            'r.match(r"^a$", s)\n'
            'r.search(r"^a$", s)\n'
            'P = r.compile(r"^a$")\n'
            "P.match(s)\n"
            'r.match(r"^a$", s, flags=r.I)\n'
        )
        expected = [
            f"sample.py:2: {FINDING_MESSAGE}",
            f"sample.py:3: {FINDING_MESSAGE}",
            f"sample.py:5: {FINDING_MESSAGE}",
            f"sample.py:6: {FINDING_MESSAGE}",
        ]
        self.assertEqual(findings(source, "sample.py"), expected)

    def test_from_re_imported_functions_are_flagged(self) -> None:
        """Direct and aliased 'from re import match, search, compile' calls produce findings."""
        self.assertEqual(
            findings('from re import match\nmatch(r"^a$", s)\n', "sample.py"),
            [f"sample.py:2: {FINDING_MESSAGE}"],
        )
        self.assertEqual(
            findings('from re import search as s2\ns2(r"^a$", s)\n', "sample.py"),
            [f"sample.py:2: {FINDING_MESSAGE}"],
        )
        self.assertEqual(
            findings('from re import compile as c\nP = c(r"^a$")\nP.match(s)\n', "sample.py"),
            [f"sample.py:3: {FINDING_MESSAGE}"],
        )

    def test_compiled_alias_and_attribute_are_flagged(self) -> None:
        """Compiled aliases and methods sharing an attribute report."""
        alias_src = 'import re\nP = re.compile(r"^a$")\nQ = P\nQ.match(s)\n'
        self.assertEqual(findings(alias_src, "x.py"), [f"x.py:4: {FINDING_MESSAGE}"])
        attr_src = (
            "import re\n"
            "class C:\n"
            "    def __init__(self):\n"
            '        self.pattern = re.compile(r"^a$")\n'
            "    def check(self, s):\n"
            "        return self.pattern.match(s)\n"
        )
        self.assertEqual(findings(attr_src, "x.py"), [f"x.py:6: {FINDING_MESSAGE}"])

    def test_alias_chains_of_two_and_five_hops_are_flagged(self) -> None:
        """Multi-hop alias chains Q = P; R = Q and 5-hop chains propagate to a fixed point."""
        two_hop = 'import re\nP = re.compile(r"^a$")\nQ = P\nR = Q\nR.match(s)\n'
        self.assertEqual(findings(two_hop, "x.py"), [f"x.py:5: {FINDING_MESSAGE}"])
        five_hop = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "A1 = P\n"
            "A2 = A1\n"
            "A3 = A2\n"
            "A4 = A3\n"
            "A5 = A4\n"
            "A5.match(s)\n"
        )
        self.assertEqual(findings(five_hop, "x.py"), [f"x.py:8: {FINDING_MESSAGE}"])

    def test_global_and_nonlocal_compiled_bindings_are_flagged(self) -> None:
        """Writes in a different function can flag a global or nonlocal target scope."""
        global_src = (
            "import re\n"
            "def setup():\n"
            "    global P\n"
            '    P = re.compile(r"^a$")\n'
            "P.match(s)\n"
        )
        self.assertEqual(findings(global_src, "x.py"), [f"x.py:5: {FINDING_MESSAGE}"])
        nonlocal_src = (
            "import re\n"
            "def outer(s):\n"
            '    p = re.compile(r"^a\\Z")\n'
            "    def inner():\n"
            "        nonlocal p\n"
            '        p = re.compile(r"^a$")\n'
            "    inner()\n"
            "    return p.match(s)\n"
        )
        self.assertEqual(findings(nonlocal_src, "x.py"), [f"x.py:8: {FINDING_MESSAGE}"])

    def test_direct_global_literal_remains_a_pattern_argument(self) -> None:
        """A string assigned in a function is collected even with a global declaration."""
        source = 'import re\ndef f():\n    global p\n    p = "x$"\n    return re.search(p, "x\\n")'
        self.assertEqual(findings(source, "x.py"), [f"x.py:5: {FINDING_MESSAGE}"])

    def test_foreign_global_write_does_not_mask_module_import(self) -> None:
        """A callable import remains possible despite a global write in another function."""
        source = (
            "from re import search\n"
            "def reset():\n"
            "    global search\n"
            "    search = str.endswith\n"
            '    return search("x$", "x\\n")\n'
            'search("x$", "x\\n")\n'
            "def check():\n"
            '    return search("x$", "x\\n")\n'
        )
        self.assertEqual(findings(source, "x.py"), [f"x.py:{line}: {FINDING_MESSAGE}" for line in (5, 6, 8)])

    def test_conditional_global_write_keeps_scope_wide_finding(self) -> None:
        """A direct safe write cannot mask a flagged conditional write in the same function."""
        source = (
            "import re\n"
            "def check(flag):\n"
            "    global p\n"
            '    p = re.compile("x")\n'
            "    if flag:\n"
            '        p = re.compile("x$")\n'
            '    return p.match("x")\n'
        )
        self.assertEqual(findings(source, "x.py"), [f"x.py:7: {FINDING_MESSAGE}"])

    def test_annassign_namedexpr_and_class_body_direct_calls_are_flagged(self) -> None:
        """AnnAssign, NamedExpr, and calls in class bodies and methods report."""
        source = (
            "import re\n"
            'ann: re.Pattern[str] = re.compile(r"^a$")\n'
            "ann.match(s)\n"
            'if (walrus := re.compile(r"^b$")):\n'
            "    walrus.search(s)\n"
            'OUTER = re.compile(r"^c$")\n'
            "class Box:\n"
            '    DIRECT = re.compile(r"^d$")\n'
            "    HIT = DIRECT.match(s)\n"
            '    OUTER = re.compile(r"^c\\Z")\n'
            "    def method(self, s):\n"
            "        return OUTER.match(s)\n"
        )
        expected = [
            f"x.py:3: {FINDING_MESSAGE}",
            f"x.py:5: {FINDING_MESSAGE}",
            f"x.py:9: {FINDING_MESSAGE}",
            f"x.py:12: {FINDING_MESSAGE}",
        ]
        self.assertEqual(findings(source, "x.py"), expected)

    def test_class_attribute_and_chained_attribute_receivers_are_flagged(self) -> None:
        """Class and chained attributes share their final keys across owners."""
        source = (
            "import re\n"
            "class Cls:\n"
            '    PATTERN = re.compile(r"^a$")\n'
            "    def via_self(self, s):\n"
            "        return self.PATTERN.match(s)\n"
            "    def via_cls(self, s):\n"
            "        return Cls.PATTERN.match(s)\n"
            'obj.a.b = re.compile(r"^a$")\n'
            "q = other.b\n"
            "q.search(s)\n"
            "r = obj.a.b\n"
            "r.search(s)\n"
        )
        expected = [
            f"x.py:5: {FINDING_MESSAGE}",
            f"x.py:7: {FINDING_MESSAGE}",
            f"x.py:10: {FINDING_MESSAGE}",
            f"x.py:12: {FINDING_MESSAGE}",
        ]
        self.assertEqual(findings(source, "x.py"), expected)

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

    def test_shadowed_or_unimported_bare_flag_names_are_flagged(self) -> None:
        """Shadowed, unimported, star-imported or multi-bound bare flag names fail closed."""
        param_repro = (
            "import re\n"
            "from re import M\n"
            "def check(s, M=0):\n"
            '    return re.match(r"^x$", s, M)\n'
        )
        self.assertEqual(findings(param_repro, "p.py"), [f"p.py:4: {FINDING_MESSAGE}"])
        local_assign = (
            "import re\n"
            "from re import M\n"
            "def check(s):\n"
            "    M = 0\n"
            '    return re.match(r"^x$", s, M)\n'
        )
        self.assertEqual(findings(local_assign, "p.py"), [f"p.py:5: {FINDING_MESSAGE}"])
        star_import = 'import re\nfrom re import *\nre.match(r"^x$", s, M)\n'
        self.assertEqual(findings(star_import, "p.py"), [f"p.py:3: {FINDING_MESSAGE}"])
        unimported = 'import re\nre.match(r"^x$", s, M)\n'
        self.assertEqual(findings(unimported, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])

    def test_all_inner_scope_and_duplicate_module_flag_bindings_are_flagged(self) -> None:
        """Lambda, comprehension, walrus, loop/with/except/import/del, class and module rebinds report."""
        shadows = (
            "import re\n"
            "from re import M\n"
            'lam = lambda s, M=0: re.match(r"^x$", s, M)\n'
            'comp = [re.match(r"^x$", s, M) for M in [0]]\n'
            "def via_walrus(s):\n"
            '    return (M := 0) or re.match(r"^x$", s, M)\n'
            "def via_del(s):\n"
            "    del M\n"
            '    return re.match(r"^x$", s, M)\n'
            "def via_for_with_except_import(items, ctx, s):\n"
            "    for M in items:\n"
            '        re.match(r"^x$", s, M)\n'
            "    def w():\n"
            "        with ctx as M:\n"
            '            return re.match(r"^x$", s, M)\n'
            "    def ex():\n"
            "        try:\n"
            "            pass\n"
            "        except Exception as M:\n"
            '            return re.match(r"^x$", s, M)\n'
            "    def imp():\n"
            "        import math as M\n"
            '        return re.match(r"^x$", s, M)\n'
            "    return w(), ex(), imp()\n"
            "class Direct:\n"
            "    M = 0\n"
            '    HIT = re.match(r"^x$", s, M)\n'
        )
        expected = [f"s.py:{ln}: {FINDING_MESSAGE}" for ln in (3, 4, 6, 9, 12, 15, 20, 23, 27)]
        self.assertEqual(findings(shadows, "s.py"), expected)
        rebound_mod = 'import re\nfrom re import M\nM = 0\nre.match(r"^x$", s, M)\n'
        self.assertEqual(findings(rebound_mod, "s.py"), [f"s.py:4: {FINDING_MESSAGE}"])
        global_rebind = (
            "import re\n"
            "from re import M\n"
            "def clobber():\n"
            "    global M\n"
            "    M = 0\n"
            're.match(r"^x$", s, M)\n'
        )
        self.assertEqual(findings(global_rebind, "s.py"), [f"s.py:6: {FINDING_MESSAGE}"])

    def test_verbose_comments_and_trailing_verbose_trivia_are_flagged(self) -> None:
        """(?m: inside a verbose comment, trailing verbose comment after '$', and exited (?x:...) report."""
        f2_repro = 'import re\nre.match("(?x)# (?m:\\n^a$", t)\n'
        self.assertEqual(findings(f2_repro, "p.py"), [f"p.py:2: {FINDING_MESSAGE}"])
        v1_repro = 'import re\nre.match(r"^a$  # end", t, re.X)\n'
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
        """Direct, inline-compiled, bound, aliased and verbose bytes patterns ending in '$' report."""
        repro = 'import re\nre.compile(rb"^x$").match(t)\nre.match(rb"^x$", t)\n'
        expected_repro = [f"p.py:2: {FINDING_MESSAGE}", f"p.py:3: {FINDING_MESSAGE}"]
        self.assertEqual(findings(repro, "p.py"), expected_repro)
        bound = (
            "import re\n"
            'P = re.compile(rb"^x$")\n'
            "Q = P\n"
            "Q.match(t)\n"
            "Q.search(t)\n"
            're.match(rb"^x$  # end", t, re.X)\n'
            're.match(b"^\\xff$", t)\n'
        )
        self.assertEqual(findings(bound, "p.py"), [f"p.py:{ln}: {FINDING_MESSAGE}" for ln in (4, 5, 6, 7)])

    def test_fstring_resolved_and_unresolved_dollar_patterns_are_flagged(self) -> None:
        """Resolved K/P and 9daaa56 NODE f-strings and unresolved '$'-ending f-strings report."""
        kp_repro = (
            "import re\n"
            'K = "a"\n'
            'P = re.compile(rf"^{K}$")\n'
            "def f(t):\n"
            "    return P.match(t)\n"
        )
        self.assertEqual(findings(kp_repro, "p.py"), [f"p.py:5: {FINDING_MESSAGE}"])
        planted_node = (
            "import re\n"
            "SQ = r\"'(?:[^'\\n]|'')*'\"\n"
            'DQ = r\'"(?:[^"\\\\\\n]|\\\\.)*"\'\n'
            'PLAIN = r"""(?:[^\\s\\-?:,\\[\\]{}#&*!|>\'"%@`]|[-?:](?=\\S))(?:[^:\\n]|:(?=\\S))*?"""\n'
            'FLOW_PLAIN = r"""(?:[^\\s\\-?:,\\[\\]{}#&*!|>\'"%@`]|[-?:](?=[^\\s,\\[\\]{}]))(?:[^:,\\[\\]{}#\'"\\n]|:(?=[^\\s,\\[\\]{}]))*"""\n'
            'FLOW_ITEM = rf"(?:{SQ}|{DQ}|{FLOW_PLAIN})"\n'
            'VALUE = rf"(?:{SQ}|{DQ}|\\[\\s*(?:{FLOW_ITEM}\\s*(?:,\\s*{FLOW_ITEM}\\s*)*)?\\]|\\{{\\s*\\}}|{PLAIN})"\n'
            'KEY = r"""(?:(?!uses:)[A-Za-z0-9_-]+|\'(?!uses\')[A-Za-z0-9_-]+\'|"(?!uses")[A-Za-z0-9_-]+")"""\n'
            'NODE = re.compile(rf"^ *(?:-\\s+)*(?:{KEY}:(?:\\s+{VALUE})?|{VALUE})(?:\\s+#.*)?\\s*$")\n'
            "def check(line):\n"
            "    return NODE.match(line)\n"
        )
        self.assertEqual(findings(planted_node, "pins.py"), [f"pins.py:11: {FINDING_MESSAGE}"])
        unresolved = (
            "import re\n"
            'K = "(?m:a"\n'
            "def f(local_k, t):\n"
            '    a = re.match(rf"^{local_k}$", t, re.M)\n'
            '    b = re.match(rf"(?m)^{local_k}$", t)\n'
            '    c = re.match(rf"^{K!r}$", t, re.M)\n'
            '    d = re.match(rf"^{K:s}$", t, re.M)\n'
            "    return a, b, c, d\n"
        )
        self.assertEqual(findings(unresolved, "u.py"), [f"u.py:{ln}: {FINDING_MESSAGE}" for ln in (4, 5, 6, 7)])


class PositiveTests(unittest.TestCase):
    """Examples of calls the lint leaves unflagged."""

    def test_fullmatch_and_backslash_z_are_clean(self) -> None:
        r"""re.fullmatch(r'^a$', s), P.fullmatch(s) and re.match(r'a\Z', s) produce no finding."""
        source = (
            "import re\n"
            're.fullmatch(r"^a$", s)\n'
            're.match(r"a\\Z", s)\n'
            'P = re.compile(r"a$")\n'
            "P.fullmatch(s)\n"
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_positional_and_keyword_multiline_flags_are_clean(self) -> None:
        """Positional re.M, keyword flags=re.MULTILINE | re.S and imported M pass."""
        source = (
            "import re\n"
            "from re import M\n"
            're.match(r"a$", s, re.M)\n'
            're.match(r"a$", s, flags=re.MULTILINE | re.S)\n'
            're.search(r"a$", s, M)\n'
            'P = re.compile(r"^a$", re.MULTILINE)\n'
            "P.match(s)\n"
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

    def test_non_constant_pattern_is_clean(self) -> None:
        """A re.match call with an unknown pattern name produces no finding."""
        self.assertEqual(findings("import re\nre.match(name, s)\n", "clean.py"), [])

    def test_evaluated_multiline_flag_expressions_are_clean(self) -> None:
        """Known flags expressions whose evaluated int sets re.MULTILINE produce no finding."""
        self.assertEqual(8, re.MULTILINE)
        source = (
            "import re\n"
            "from re import M\n"
            're.match(r"^a$", s, re.M)\n'
            're.match(r"^a$", s, re.MULTILINE | re.S)\n'
            're.match(r"^a$", s, re.I | re.M)\n'
            're.match(r"^a$", s, re.M & re.M)\n'
            're.match(r"^a$", s, re.M + re.I)\n'
            're.match(r"^a$", s, ~~re.M)\n'
            're.match(r"^a$", s, 8)\n'
            're.match(r"^a$", s, M)\n'
            're.match(r"^a$", s, re.I ^ (re.I | re.M))\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_inline_compiled_multiline_z_and_fullmatch_are_clean(self) -> None:
        r"""Inline re.compile with re.M, '\Z', or .fullmatch(s) produces no finding."""
        source = (
            "import re\n"
            're.compile(r"^x$", re.M).match(s)\n'
            're.compile(r"^x\\Z").match(s)\n'
            're.compile(r"^x$").fullmatch(s)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_aliased_multiline_local_match_and_unrelated_regex_module_are_clean(self) -> None:
        """r.M with 'import re as r', imported M, local match() without re import, and regex as re2 pass."""
        aliased_m = 'import re as r\nr.match(r"^a$", s, r.M)\n'
        self.assertEqual(findings(aliased_m, "clean.py"), [])
        imported_m = 'import re\nfrom re import M\nre.match(r"^a$", s, M)\n'
        self.assertEqual(findings(imported_m, "clean.py"), [])
        local_match = 'def match(pattern, text):\n    return None\nmatch(r"^a$", s)\n'
        self.assertEqual(findings(local_match, "clean.py"), [])
        other_mod = 'import regex as re2\nre2.match(r"^a$", s)\n'
        self.assertEqual(findings(other_mod, "clean.py"), [])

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

    def test_repeated_compatible_flag_imports_are_known(self) -> None:
        """Repeated module imports and equal bare flag imports keep MULTILINE known."""
        source = (
            "import re\n"
            "import re._parser\n"
            "from re import M as ML\n"
            "def with_imports(s):\n"
            "    global re\n"
            "    import re\n"
            "    from re import MULTILINE as ML\n"
            '    re.match("x$", s, re.M)\n'
            '    re.search("x$", s, ML)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_dotted_import_with_alias_is_not_re(self) -> None:
        """An aliased dotted import identifies a submodule, even when aliased as re."""
        source = 'import re._parser as re\nre.search("x$", s)\n'
        self.assertEqual(findings(source, "clean.py"), [])

    def test_verbose_comment_dollars_and_escaped_or_class_hashes_are_clean(self) -> None:
        r"""V2 comment '$', escaped '\#' before (?m:, class '[#]' before (?m:, and scoped -x pass."""
        v2 = 'import re\nre.match(r"(?x)^a  # ends with $", t)\n'
        self.assertEqual(findings(v2, "clean.py"), [])
        must_stay_escaped = 'import re\nre.match("(?x)^a\\\\# (?m:\\n$)", t)\n'
        self.assertEqual(findings(must_stay_escaped, "clean.py"), [])
        must_stay_class = 'import re\nre.match(r"(?x)^[#](?m:a$)", t)\n'
        self.assertEqual(findings(must_stay_class, "clean.py"), [])
        scoped_off = (
            "import re\n"
            're.match(r"^a  # ends with $", t, re.X)\n'
            're.match(r"(?-x:^a$  # literal)", t, re.X)\n'
        )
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
        r"""rb'^x\Z', re.compile(rb'^x$', re.M), .fullmatch and comment '$' bytes patterns pass."""
        source = (
            "import re\n"
            're.match(rb"^x\\Z", t)\n'
            'P = re.compile(rb"^x$", re.M)\n'
            "P.match(t)\n"
            're.compile(rb"^x$").fullmatch(t)\n'
            're.match(rb"(?x)^x  # $", t)\n'
            're.match(rb"^x(?#price $)", t)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])

    def test_fstring_z_fullmatch_multiline_and_trailing_interpolation_are_clean(self) -> None:
        r"""rf'^{K}\Z', rf'^{K}$' via .fullmatch or re.M, and f-strings ending in '{k}' pass."""
        source = (
            "import re\n"
            'K = "a"\n'
            're.match(rf"^{K}\\Z", t)\n'
            're.fullmatch(rf"^{K}$", t)\n'
            'P = re.compile(rf"^{K}$")\n'
            "P.fullmatch(t)\n"
            'Q = re.compile(rf"^{K}$", re.M)\n'
            "Q.match(t)\n"
            're.match(rf"(?m)^{K}$", t)\n'
            're.match(rf"^{K}", t)\n'
            "def dynamic(k, t):\n"
            '    return re.match(rf"^{k}", t), re.fullmatch(rf"^{k}$", t)\n'
        )
        self.assertEqual(findings(source, "clean.py"), [])


class MayAnalysisTests(unittest.TestCase):
    """Pin reported calls where bindings may come from any scope or point in the file."""

    def test_conditional_reimport_preserves_identity_and_flags(self) -> None:
        """Review item 1. Conditional imports cannot hide re or make re.M unknown."""
        source = (
            'import re\nfrom re import match\ndef f(flag):\n'
            '    global re\n    if flag: import re\n'
            '    re.search("x$", "x\\n")\n    match("y$", "y\\n", re.M)\n'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:6: {FINDING_MESSAGE}"])

    def test_mixed_module_bindings_keep_calls_but_not_flags(self) -> None:
        """The module call is still checked when another binding makes its flags unknown."""
        source = (
            'import re\nfrom re import match\ndef shadow(re): pass\n'
            're.search("x$", "x\\n")\nmatch("x$", "x\\n", re.M)\n'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}" for line in (4, 5)])

    def test_bare_annotation_adds_no_write(self) -> None:
        """Review item 2. A bare annotation adds neither a pattern write nor flag uncertainty."""
        source = 'import re\np: str\np = "x$"\nre.search(p, "x\\n")\n'
        self.assertEqual(findings(source, "may.py"), [f"may.py:4: {FINDING_MESSAGE}"])
        flags = 'import re\nre: object\nre.search("x$", s, re.M)\n'
        self.assertEqual(findings(flags, "may.py"), [])

    def test_dotted_import_binds_root_module(self) -> None:
        """Review item 3. A bare dotted import binds the re module, with or without a prior import."""
        for prefix, line in (("import re\n", 3), ("", 2)):
            with self.subTest(prefix=prefix):
                source = prefix + 'import re._parser\nre.search("x$", "x\\n")\n'
                self.assertEqual(findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}"])

    def test_repeated_conflicting_bare_flags_are_unknown(self) -> None:
        """Different imported flag values under one name cannot establish MULTILINE."""
        source = 'import re\nfrom re import M as F\nfrom re import X as F\nre.search("x$", s, F)\n'
        self.assertEqual(findings(source, "may.py"), [f"may.py:4: {FINDING_MESSAGE}"])

    def test_star_import_makes_previously_known_flags_unknown(self) -> None:
        """A star import can hide known flag values while leaving possible re APIs."""
        source = (
            'import re\nfrom re import M\nfrom other import *\n'
            're.search("x$", s, M)\nre.search("x$", s, re.M)\n'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}" for line in (4, 5)])

    def test_safe_write_leaves_earlier_flagged_write(self) -> None:
        """Reported although safe. A later safe write cannot clear an earlier flagged write."""
        source = 'import re; p = re.compile("x$"); p = re.compile("x"); p.match("x")'
        self.assertEqual(findings(source, "may.py"), [f"may.py:1: {FINDING_MESSAGE}"])

    def test_reused_name_in_another_function_reports(self) -> None:
        """Reported although safe. Functions using the same name share its writes."""
        source = (
            'import re\ndef bad(s):\n    p = re.compile(r"^a$")\n    return p.match(s)\n'
            'def good(s):\n    p = re.compile(r"^a\\Z")\n    return p.match(s)\n'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}" for line in (4, 7)])

    def test_same_attribute_name_on_another_object_reports(self) -> None:
        """Reported although safe. Attribute owners with the same final key share writes."""
        source = (
            'from types import SimpleNamespace as N; import re; a, b = N(), N(); '
            'a.p = re.compile("x$"); b.p = re.compile("x"); b.p.match("x")'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:1: {FINDING_MESSAGE}"])

    def test_comprehensions_do_not_hide_possible_bindings(self) -> None:
        """Comprehension targets and later writes cannot hide re APIs or flagged patterns."""
        cases = (
            'import re; [re for re in ()]; re.search("x$", "x\\n")',
            'from re import search; [search("x$", "x\\n") for _ in (0,)]; search = str.endswith',
            'import re; p = re.compile("x$"); p = re.compile("x"); [p.match("x") for _ in (0,)]',
            'import re; p = re.compile("x$"); [p.match("x") for p in (re.compile("x"),)]',
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(findings(source, "may.py"), [f"may.py:1: {FINDING_MESSAGE}"])

    def test_later_class_write_does_not_hide_re(self) -> None:
        """A re import remains possible inside a class with a later same-named write."""
        source = 'import re\nclass C: hit = re.search("x$", "x\\n"); re = None'
        self.assertEqual(findings(source, "may.py"), [f"may.py:2: {FINDING_MESSAGE}"])

    def test_later_literal_write_does_not_hide_flagged_pattern(self) -> None:
        """A late safe literal does not remove a flagged literal pattern argument."""
        source = 'import re; p = "x$"; re.search(p, "x\\n"); p = "safe"'
        self.assertEqual(findings(source, "may.py"), [f"may.py:1: {FINDING_MESSAGE}"])

    def test_local_and_unresolved_fstring_keys_report(self) -> None:
        """A local f-string or an unresolved f-string with a literal suffix can flag a key."""
        local = 'import re\ndef f(): p = f"x$"; return re.search(p, "x\\n")'
        unresolved = 'import re; prefix = str("x"); p = f"{prefix}$"; re.search(p, "x\\n")'
        self.assertEqual(findings(local, "may.py"), [f"may.py:2: {FINDING_MESSAGE}"])
        self.assertEqual(findings(unresolved, "may.py"), [f"may.py:1: {FINDING_MESSAGE}"])

    def test_unpacking_matching_displays_carries_values(self) -> None:
        """Matching tuple and list displays supply values to the corresponding keys."""
        source = (
            'import re\np, n = re.compile("x$"), 0\nre.match(p, "x\\n")\n'
            '[q, [safe, r]] = ["y$", ["z", b"w$"]]\n'
            're.search(q, s)\nre.search(safe, s)\nre.search(r, s)\n'
            'first, *rest = ("x$", "y$")\nre.search(first, s)\n'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}" for line in (3, 5, 7, 9)])

    def test_attribute_writes_follow_keys_across_owners_and_safe_writes(self) -> None:
        """An aliased owner and a later safe attribute write both retain the flagged key."""
        shared = 'import re\nclass C: pass\na = C(); b = a; a.p = re.compile("x$"); b.p.search("x\\n")'
        mixed = 'import re\nclass C: pass\na = C(); a.p = re.compile("x$"); a.p = re.compile("x"); a.p.search("x")'
        for source in (shared, mixed):
            with self.subTest(source=source):
                self.assertEqual(findings(source, "may.py"), [f"may.py:3: {FINDING_MESSAGE}"])

    def test_callable_and_pattern_aliases_propagate(self) -> None:
        """Imported and assigned callable aliases and literal pattern aliases report."""
        source = (
            'import re\nsearch = re.search\nsearch("x$", "x\\n")\n'
            'p = "x$"\nq = p\nre.search(q, "x\\n")\n'
            'obj.p = "y$"\nalias = other.p\nre.match(alias, s)\n'
        )
        self.assertEqual(findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}" for line in (3, 6, 9)])

    def test_multi_kind_alias_and_compile_dependencies(self) -> None:
        """A callable can be both search and compile, and compile flags govern its result."""
        source = (
            'import re\nfrom re import search as fn\nfn = re.compile\nalias = fn\n'
            'pattern = "x$"\n'
            'alias(pattern, s)\n'
            'compiled = alias(pattern)\ncompiled.search(s)\n'
            'build = re.compile\nsafe = build(pattern, flags=re.M)\nsafe.match(s)\n'
            'build(pattern).match(s)\n'
            're.search(pattern=build(q), string=s)\n'
            'q = pattern\npattern = q\n'
        )
        self.assertEqual(
            findings(source, "may.py"), [f"may.py:{line}: {FINDING_MESSAGE}" for line in (6, 7, 8, 12, 13)]
        )

    def test_alias_cycle_without_flagged_seed_is_clean(self) -> None:
        """A pattern or callable alias cycle alone creates no regex value."""
        source = 'import re\na = b\nb = a\nre.search(a, s)\na("x$", s)\nb.match(s)\n'
        self.assertEqual(findings(source, "may.py"), [])


class KnownLimitTests(unittest.TestCase):
    """Pin the exact empty findings for each documented unchecked shape."""

    def test_unknown_pattern_sources(self) -> None:
        """Known limit: Unseen parameter, call, subscript and dynamic lookup values are unchecked."""
        cases = (
            'def f(p): return re.search(p, s)',
            're.search(make_pattern("x$"), s)',
            're.search(["x$"][0], s)',
            're.search(getattr(obj, "pattern"), s)',
            're.search(globals()["pattern"], s)',
        )
        for example in cases:
            with self.subTest(example=example):
                self.assertEqual(findings(f"import re\n{example}\n", "limit.py"), [])

    def test_dynamic_imports(self) -> None:
        """Known limit: A dynamic import does not identify a regex module or callable."""
        source = (
            'mod = __import__("re")\nmod.search("x$", s)\n'
            'search = __import__("re").search\nsearch("x$", s)\n'
        )
        self.assertEqual(findings(source, "limit.py"), [])

    def test_unpacking_unknown_values(self) -> None:
        """Known limit: Unpacking requires a matching display without starred values."""
        source = (
            'import re\nvalues = ("x$", "y$")\np, q = values\nre.search(p, s)\n'
            'r, t = ("x$",)\nre.search(r, s)\n'
            'u, v = (*parts, "x$")\nre.search(v, s)\n'
        )
        self.assertEqual(findings(source, "limit.py"), [])

    def test_unresolved_fstring_ends_in_interpolation(self) -> None:
        """Known limit: An unresolved final interpolation supplies no literal suffix."""
        source = 'import re\np = str("x$")\nre.search(f"x{p}", s)\n'
        self.assertEqual(findings(source, "limit.py"), [])


class BoundaryTests(unittest.TestCase):
    """Minimal patterns, whole-AST re-binding, file size cap and flag node cap boundaries."""

    def test_bare_dollar_is_flagged_and_empty_pattern_is_clean(self) -> None:
        """re.match(r'$', s) is flagged on its line while re.match(r'', s) is clean."""
        source = 'import re\nre.match(r"$", s)\nre.match(r"", s)\n'
        self.assertEqual(findings(source, "edge.py"), [f"edge.py:2: {FINDING_MESSAGE}"])

    def test_rebound_compiled_name_still_flags_dollar_binding_use(self) -> None:
        """A flagged binding is visible both before and after a safe write."""
        source = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "P.match(s)\n"
            'P = re.compile(r"^a\\Z")\n'
            "P.match(s)\n"
        )
        expected = [f"edge.py:{line}: {FINDING_MESSAGE}" for line in (3, 5)]
        self.assertEqual(findings(source, "edge.py"), expected)

    def test_nested_scope_compile_and_size_cap_boundary(self) -> None:
        """Function-scope compile is flagged; scan_paths reads at max_bytes and skips max_bytes + 1."""
        nested = 'import re\ndef check(s: str) -> object:\n    local = re.compile(r"^x$")\n    return local.match(s)\n'
        self.assertEqual(findings(nested, "nested.py"), [f"nested.py:4: {FINDING_MESSAGE}"])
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
        paths = read_tracked_paths(io.BytesIO(b"\xff.py\0"))
        self.assertEqual([os.fsencode(path) for path in paths], [b"\xff.py"])

    def test_tracked_output_byte_cap_boundary(self) -> None:
        """A complete path at the byte cap passes. One extra byte raises ValueError."""
        data = b"x.py\0"
        with mock.patch.dict(globals(), {"MAX_TRACKED_OUTPUT_BYTES": len(data)}):
            self.assertEqual(read_tracked_paths(io.BytesIO(data)), ["x.py"])
            with self.assertRaisesRegex(ValueError, rf"tracked Python path output exceeds {len(data)} bytes"):
                read_tracked_paths(io.BytesIO(data + b"\0"))

    def test_tracked_paths_stop_at_10001_without_decoding_remaining_output(self) -> None:
        """Finding 9 bound: entry 10,001 trips the limit before a malformed remainder is read."""
        at_cap = b"x.py\0" * MAX_TRACKED_FILES
        data = at_cap + b"y.py\0\xff.py\0"
        stream = io.BytesIO(data)
        with self.assertRaisesRegex(ValueError, "10001 tracked Python files exceed bound 10000"):
            read_tracked_paths(stream)
        self.assertEqual(stream.tell(), len(at_cap) + 1)
        self.assertEqual(len(read_tracked_paths(io.BytesIO(at_cap))), MAX_TRACKED_FILES)

    @staticmethod
    def _build_multiline_expr(target_nodes: int) -> str:
        """Build a MULTILINE flags expression with target_nodes ast.expr nodes via | re.M and ~~."""
        double_inverts = (2 * (target_nodes - 2)) % 3
        expr = ("~~" * double_inverts) + "re.M"
        steps = (target_nodes - 2 - 2 * double_inverts) // 3
        for _ in range(steps):
            expr = f"{expr} | re.M"
        return expr

    def test_flag_expression_node_cap_boundary(self) -> None:
        """Flags at MAX_FLAG_NODES with MULTILINE pass; MAX_FLAG_NODES + 1 is unknown and flagged."""
        at_expr = self._build_multiline_expr(MAX_FLAG_NODES)
        over_expr = self._build_multiline_expr(MAX_FLAG_NODES + 1)
        at_ast = ast.parse(at_expr, mode="eval").body
        over_ast = ast.parse(over_expr, mode="eval").body
        self.assertEqual(len(flag_expr_nodes(at_ast)), MAX_FLAG_NODES)
        self.assertEqual(len(flag_expr_nodes(over_ast)), MAX_FLAG_NODES + 1)
        clean_source = f'import re\nre.match(r"^x$", s, flags={at_expr})\n'
        over_source = f'import re\nre.match(r"^x$", s, flags={over_expr})\n'
        self.assertEqual(findings(clean_source, "edge.py"), [])
        self.assertEqual(findings(over_source, "edge.py"), [f"edge.py:2: {FINDING_MESSAGE}"])

    def test_python_source_decoding_bom_cookies_and_decode_errors(self) -> None:
        """decode_python_source and scan_paths handle BOM and PEP 263 cookies and report bad files."""
        bom_raw = b'\xef\xbb\xbfimport re\nre.match(r"^x$", s)\n'
        latin1_raw = b'# -*- coding: latin-1 -*-\nlabel = "\xe9"\nimport re\nre.match(r"^x$", s)\n'
        self.assertEqual(findings(decode_python_source(bom_raw), "bom.py"), [f"bom.py:2: {FINDING_MESSAGE}"])
        self.assertEqual(
            findings(decode_python_source(latin1_raw), "lat.py"), [f"lat.py:4: {FINDING_MESSAGE}"]
        )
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
            self.assertEqual(len(hits), 4)
            self.assertEqual(hits[0], f"latin1_hit.py:4: {FINDING_MESSAGE}")
            self.assertTrue(hits[1].startswith("bad_cookie.py: SyntaxError:"))
            self.assertTrue(hits[2].startswith("bad_utf8.py: UnicodeDecodeError:"))
            self.assertTrue(hits[3].startswith("bad_syntax.py: SyntaxError:"))

    def test_fstring_resolution_char_cap_boundary(self) -> None:
        """Resolved f-strings pass at MAX_FSTRING_CHARS (with (?m)) and fail closed at +1."""
        at_fill = "a" * (MAX_FSTRING_CHARS - len("(?m)$"))
        over_fill = at_fill + "a"
        at_exact = f'import re\nFILL = "{at_fill}"\nre.match(rf"(?m){{FILL}}$", s)\n'
        over_one = f'import re\nFILL = "{over_fill}"\nre.match(rf"(?m){{FILL}}$", s)\n'
        self.assertEqual(findings(at_exact, "cap.py"), [])
        self.assertEqual(findings(over_one, "cap.py"), [f"cap.py:3: {FINDING_MESSAGE}"])

    def test_alias_propagation_work_queue_scales_linearly(self) -> None:
        """Each 4,000-alias chain reports once and visits at most twice as many alias edges."""
        n = 4000
        rev_aliases = "".join(f"a{i} = a{i + 1}\n" for i in range(n))
        rev_src = f'import re\na{n} = re.compile(r"^x$")\n{rev_aliases}def f(t):\n    return a0.match(t)\n'
        fwd_aliases = "".join(f"a{i + 1} = a{i}\n" for i in range(n))
        fwd_src = f'import re\na0 = re.compile(r"^x$")\n{fwd_aliases}def f(t):\n    return a{n}.match(t)\n'
        for path, source in (("rev.py", rev_src), ("fwd.py", fwd_src)):
            with self.subTest(path=path):
                work = collections.Counter()
                with mock.patch.dict(globals(), {"_alias_work": work}):
                    self.assertEqual(findings(source, path), [f"{path}:{n + 4}: {FINDING_MESSAGE}"])
                self.assertGreaterEqual(work["patterns"], n)
                self.assertLessEqual(work["patterns"], 2 * n)


    def test_callable_alias_work_queue_visits_each_edge_once(self) -> None:
        """A reverse callable chain propagates through exactly one visit per edge."""
        n = 4000
        aliases = "".join(f"a{i} = a{i + 1}\n" for i in range(n))
        source = f'import re\na{n} = re.search\n{aliases}a0("x$", s)\n'
        work = collections.Counter()
        with mock.patch.dict(globals(), {"_alias_work": work}):
            self.assertEqual(findings(source, "edge.py"), [f"edge.py:{n + 3}: {FINDING_MESSAGE}"])
        self.assertEqual(work["callables"], n)


class ScanWorkerSupportTests(unittest.TestCase):
    """Check the platform predicate without starting a worker."""

    def test_process_group_support_requires_killpg(self) -> None:
        """The predicate reflects host support and rejects an OS without os.killpg."""
        self.assertEqual(supervised_scan_supported(), hasattr(os, "killpg"))
        with mock.patch.dict(globals(), {"os": types.ModuleType("os_without_killpg")}):
            self.assertFalse(supervised_scan_supported())


@unittest.skipUnless(supervised_scan_supported(), SUPERVISED_SCAN_SKIP_REASON)
class ScanWorkerTests(unittest.TestCase):
    """Cover worker output, the launch and wait deadline, and group cleanup."""

    @staticmethod
    def stub(code: str, *args: str) -> list[str]:
        """Run fixture source with the worker's isolated Python flags."""
        return [sys.executable, "-I", "-B", "-c", code, *args]

    @staticmethod
    def reap_fixture(process: subprocess.Popen[bytes]) -> int:
        """Kill a fixture that is still running and return its bounded wait status."""
        if process.poll() is None:
            process.kill()
        return process.wait(timeout=WORKER_REAP_SECONDS)

    def scan_fixture(self, output: bytes) -> tuple[list[str], list[str]]:
        """Run the repository scan with a worker that writes the supplied bytes."""
        worker = run_scan_worker
        argv = self.stub(f"import sys; sys.stdout.buffer.write({output!r})")
        with mock.patch.dict(globals(), {"run_scan_worker": lambda _argv: worker(argv)}):
            return scan_repository(ROOT)

    def test_normal_worker_returns_output(self) -> None:
        """A normally exited worker returns output from an unlinked regular file without a signal."""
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
                self.assertEqual(run_scan_worker(self.stub('print("worker result")')), b"worker result\n")
        kill_group.assert_not_called()

    def test_worker_rejects_output_above_cap(self) -> None:
        """One byte past the cap is rejected, with a path when progress is available."""
        with mock.patch.object(os, "killpg"), mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": 2}):
            self.assertEqual(run_scan_worker(self.stub('print("a")')), b"a\n")
            with self.assertRaises(AssertionError) as ctx:
                self.scan_fixture(b"ab\n")
        self.assertEqual(str(ctx.exception), "scan worker output exceeds 2 bytes at tracked path enumeration")

        limit = len(b'START "a.py"\n')
        with mock.patch.object(os, "killpg"), mock.patch.dict(globals(), {"MAX_WORKER_OUTPUT_BYTES": limit}):
            self.assertEqual(run_scan_worker(self.stub('print(\'START "a.py"\')')), b'START "a.py"\n')
            with self.assertRaises(AssertionError) as ctx:
                self.scan_fixture(b'START "a.py"\nx')
        self.assertEqual(str(ctx.exception), f"scan worker output exceeds {limit} bytes at 'a.py'")

    def test_worker_rejects_invalid_protocol_with_last_path(self) -> None:
        """Missing and malformed records report the last complete, valid progress path."""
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
        popen = subprocess.Popen
        wait = popen.wait

        def launch(argv: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
            """Finish the fixture inside the simulated launch delay."""
            nonlocal now
            self.assertEqual(float(argv[-1]), SCAN_DEADLINE_SECONDS)
            process = popen(argv, **kwargs)
            self.addCleanup(self.reap_fixture, process)
            self.assertEqual(wait(process, timeout=SCAN_DEADLINE_SECONDS), 0)
            now = float(SCAN_DEADLINE_SECONDS)
            return process

        argv = self.stub('print(\'START "a.py"\\n[[], []]\')')
        with mock.patch.object(popen, "wait", autospec=True, side_effect=wait) as final_wait:
            with mock.patch.object(subprocess, "Popen", side_effect=launch), mock.patch.object(os, "killpg") as kill_group:
                with self.assertRaises(AssertionError) as ctx:
                    run_scan_worker(argv, clock=lambda: now)
        final_wait.assert_called_once_with(mock.ANY, timeout=0)
        kill_group.assert_not_called()
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

    def test_deadline_rejects_complete_result_after_final_wait(self) -> None:
        """A successful final wait at the deadline fails without signalling the reaped leader's group."""
        now = 0.0
        wait = subprocess.Popen.wait

        def finish_wait(process: subprocess.Popen[bytes], timeout: float) -> int:
            """Reach the deadline after reaping the successful worker."""
            nonlocal now
            status = wait(process, timeout=timeout)
            self.assertEqual(status, 0)
            now = float(SCAN_DEADLINE_SECONDS)
            return status

        argv = self.stub('print(\'START "a.py"\\n[[], []]\')')
        with mock.patch.object(os, "killpg") as kill_group:
            with mock.patch.object(subprocess.Popen, "wait", autospec=True, side_effect=finish_wait):
                with self.assertRaises(AssertionError) as ctx:
                    run_scan_worker(argv, clock=lambda: now)
        kill_group.assert_not_called()
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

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
                    self.stub("import time; time.sleep(60)"),
                    stdout=stdout if share_stdout else subprocess.DEVNULL,
                    process_group=leader.pid,
                )
                self.addCleanup(self.reap_fixture, self.group_member)
            return leader

        self.enterContext(mock.patch.object(subprocess, "Popen", side_effect=launch))

    def group_leader(self, status: int) -> list[str]:
        """Wait for the launcher to close stdin, then report progress and exit."""
        return self.stub(
            "import select, sys; "
            f"assert select.select([sys.stdin], [], [], {SCAN_DEADLINE_SECONDS})[0]; "
            f"print('START \"a.py\"'); sys.exit({status})"
        )

    def assert_group_member_survived(self) -> None:
        """Check that the member is alive, then kill it and verify its exit status."""
        with self.assertRaises(subprocess.TimeoutExpired):
            self.group_member.wait(timeout=0)
        self.assertEqual(self.reap_fixture(self.group_member), -signal.SIGKILL)

    def test_failed_worker_reports_status_and_leaves_group_member(self) -> None:
        """A failed leader reports its status and leaves its surviving group member alone."""
        self.attach_group_member(share_stdout=False)
        with mock.patch.object(os, "killpg") as kill_group:
            with self.assertRaises(AssertionError) as ctx:
                run_scan_worker(self.group_leader(1))
        self.assert_group_member_survived()
        kill_group.assert_not_called()
        self.assertEqual(str(ctx.exception), "scan worker exited with status 1 at 'a.py'")

    def test_exited_worker_returns_with_group_member_holding_stdout(self) -> None:
        """A successful leader's output is readable while its group member holds stdout open."""
        self.attach_group_member(share_stdout=True)
        with mock.patch.object(os, "killpg") as kill_group:
            self.assertEqual(run_scan_worker(self.group_leader(0)), b'START "a.py"\n')
        self.assert_group_member_survived()
        kill_group.assert_not_called()

    def assert_deadline_after_progress(self, close_stdout: bool) -> None:
        """Expire after the progress marker and observe the leader's status at group signalling."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        marker = pathlib.Path(tmp.name) / "started"
        code = (
            "import os, pathlib, sys, time; "
            'print(\'START "prior.py"\', flush=True); print(\'START "a.py"\', flush=True); '
            + ("os.close(1); " if close_stdout else "")
            + "pathlib.Path(sys.argv[1]).touch(); time.sleep(60)"
        )
        popen = subprocess.Popen
        killpg = os.killpg
        leader = None
        statuses = []

        def launch(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            """Save the real leader for inspecting its wait status and fixture cleanup."""
            nonlocal leader
            leader = popen(*args, **kwargs)
            self.addCleanup(self.reap_fixture, leader)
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
            """Record status before forwarding a signal to the unreaped fixture group."""
            assert leader is not None
            self.assertEqual(group_id, leader.pid)
            self.assertEqual(sig, signal.SIGKILL)
            statuses.append(leader.returncode)
            if group_id > 1 and leader.returncode is None:
                killpg(group_id, sig)

        with mock.patch.object(subprocess, "Popen", side_effect=launch):
            with mock.patch.object(os, "killpg", side_effect=record_killpg):
                with self.assertRaises(AssertionError) as ctx:
                    run_scan_worker(self.stub(code, str(marker)), clock=clock)
        self.assertEqual(statuses, [None])
        assert leader is not None
        self.assertEqual(leader.returncode, -signal.SIGKILL)
        self.assertEqual(str(ctx.exception), f"scan deadline ({SCAN_DEADLINE_SECONDS} s) exceeded at 'a.py'")

    def test_deadline_reports_last_started_path(self) -> None:
        """A sleeping leader is signalled before reap and the timeout names its last path."""
        self.assert_deadline_after_progress(close_stdout=False)

    def test_deadline_reports_progress_after_stdout_closes(self) -> None:
        """Closing stdout preserves the last path and the deadline still supervises exit."""
        self.assert_deadline_after_progress(close_stdout=True)


class OracleTests(unittest.TestCase):
    """Verify the Python re '$' vs fullmatch / '\\Z' premise on the running interpreter."""

    def test_dollar_matches_before_trailing_newline_while_fullmatch_and_z_do_not(self) -> None:
        """Finding 10 weak oracle: the runtime witness also has to produce a lint finding."""
        dollar_anchored = r"^a$"
        self.assertIsNotNone(self.runtime_match(dollar_anchored, "a\n"))
        self.assertIsNone(re.compile(r"a").fullmatch("a\n"))
        self.assertIsNone(re.compile(r"a\Z").match("a\n"))
        source = f'import re\nre.match({dollar_anchored!r}, "a\\n")\n'
        self.assertEqual(findings(source, "oracle.py"), [f"oracle.py:2: {FINDING_MESSAGE}"])

    def test_dollar_in_negative_lookahead_is_reported(self) -> None:
        """A negative lookahead rejects the trailing newline but the lint reports it."""
        negative_lookahead = r"a(?!$)"
        self.assertIsNone(self.runtime_match(negative_lookahead, "a\n"))
        source = 'import re\nre.match(r"a(?!$)", "a\\n")\n'
        self.assertEqual(findings(source, "oracle.py"), [f"oracle.py:2: {FINDING_MESSAGE}"])

    def test_cleared_multiline_and_inline_compile_match_before_trailing_newline(self) -> None:
        """Both trailing-newline runtime witnesses also produce lint findings."""
        dollar_anchored = r"^x$"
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
            (r"(?m)(?-m:a$)", "0", 0, "", False),
            (r"(?-m:a$)", "re.M", re.M, "", False),
            (r"(?i:a$)", "0", 0, "", False),
            (r"(?m:a)$", "0", 0, "", False),
            (r"[(?m:]a$", "0", 0, "(", False),
            (r"\(?m:a$", "0", 0, "(m:", False),
            (r"(?m:(?-m:a$))", "0", 0, "", False),
            (r"(?-m:(?m:a$))", "0", 0, "", True),
            (r"(?i-m:a$)", "re.M", re.M, "", False),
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
            ("(?x)# (?m:\n^a$", "0", 0, "a", False),
            (r"^a$  # end", "re.X", re.X, "a", False),
            ("(?x:^a$  # end\n)", "0", 0, "a", False),
            (r"(?x)^a  # ends with $", "0", 0, "a", True),
            ("(?x)^a\\# (?m:\n$)", "0", 0, "a#", True),
            (r"(?x)^[#](?m:a$)", "0", 0, "#a", True),
            ("(?x:# (?m:\n)^a$", "0", 0, "a", False),
            (r"^a(?#price $)", "0", 0, "a", True),
            (r"^a(?#c)$", "0", 0, "a", False),
            (r"^a$(?#note)", "0", 0, "a", False),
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
        bytes_pat = b"^x$"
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
        """A similarly prefixed path keeps its own finding."""
        other_path = f"{self.entry.path}:other.py"
        other_hits = findings(self.flagged_source, other_path)
        self.assertEqual(other_hits, [f"{other_path}:{line}: {FINDING_MESSAGE}" for line in (2, 3)])
        hits = self.listed_hits + other_hits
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
        with self.assertRaisesRegex(AssertionError, "unused exception sites"):
            apply_scan_exceptions(diagnostics, (self.entry,), self.today)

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
        """The three tracked findings remain on the day before the exception begins."""
        entry, = TRACKED_SCAN_EXCEPTIONS
        hits = [f"{entry.path}:{line}: {FINDING_MESSAGE}" for line in entry.sites]
        self.assertEqual(len(hits), 3)
        self.assertEqual(apply_scan_exceptions(hits, (entry,), datetime.date(2026, 12, 1)), hits)
        self.assertEqual(apply_scan_exceptions(hits, (entry,), entry.entered), [])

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

    def test_tracked_python_files_have_no_unanchored_dollar_match_or_search(self) -> None:
        """All tracked '*.py' files fit within MAX_FILE_BYTES and produce no unexempted findings."""
        self.maxDiff = None
        with mock.patch.dict(globals(), {
            "scan_paths": mock.Mock(side_effect=AssertionError("parent attempted to scan paths")),
            "tracked_python_paths": mock.Mock(side_effect=AssertionError("parent attempted Git enumeration")),
        }):
            assert_scan_clean(self, ROOT, None, exceptions=TRACKED_SCAN_EXCEPTIONS)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--scan-worker":
        scan_worker_main(pathlib.Path(sys.argv[2]), float(sys.argv[3]))
    else:
        unittest.main()

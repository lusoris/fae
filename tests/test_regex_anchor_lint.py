# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint test for trailing '$' anchors in the match and search shapes listed below.

Use fullmatch without '$', or anchor with '\Z', when a match must reach the end of the string.
The lint reports a trailing unescaped '$' where it recognizes single-line matching or uses
the conservative flags or f-string checks described below. Bytes are scanned as latin-1,
one code point per byte, which preserves ASCII regex syntax.

Imports: module aliases and imported match, search and compile functions use the lint's
lexical binding model. Module-qualified flags use the same lookup. Bare flag names count
only when resolved to a single module-scope 'from re import <FLAG> [as <name>]' binding.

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

f-string patterns: module-scope string assignments are indexed in one bounded source-order
pass. Resolution accepts up to MAX_WALK_NODES parts and MAX_FSTRING_CHARS characters.
Every interpolation must be a plain '{NAME}' referencing an indexed module string.
Resolved text is scanned like a string literal.
For an unresolved f-string passed directly as the pattern argument, a final literal ending
in an unescaped '$' (after dropping trailing ')') triggers a finding regardless of flags.

Compiled-pattern binding model:
- Flagged Name bindings come from Assign, AnnAssign (with value), or NamedExpr whose value is a
  flagged compile call or a flagged alias. Both re.match/search pattern arguments and receivers
  of .match/.search use those bindings. Within one scope, repeated direct imports and simple
  name assignments can be ordered by statement end when they account for the binding's writes.
  For a global or nonlocal, the lint orders supported writes within the current function only.
  A direct write takes effect at statement end. A subsequent top-level statement containing a
  possible write restores the conservative lookup. Writes originating in another function
  are excluded from the destination scope's callable import lookup.
- Attribute paths include the lexical root owner. A class name and the distinct methods of
  that class can share a canonical owner for class attributes when the class and method
  receiver bindings are unique. A bounded work queue propagates flagged aliases.

Tracked regular files are decoded via importlib.util.decode_source (PEP 263 encoding declarations
and UTF-8 BOM). Decode and parse errors produce findings naming the path and error.

What the lint detects
- Direct re.match and re.search with constant str or bytes patterns or directly resolved f-strings.
- The same pattern arguments through re module aliases and from re imports of match, search, or compile.
- Inline re.compile calls used as match/search receivers or passed as patterns to re.match or re.search.
- Names and attributes used as match/search receivers or pattern arguments under the compiled-pattern binding model above.
- Names with a single str or bytes literal binding, or a single resolvable f-string assignment at module scope.
- An unresolved f-string passed directly as the pattern argument with a final literal ending in an unescaped '$'.

Shapes outside this list are unchecked, and misses there fall outside this lint's rule.
Runtime oracle tests and review provide the second barrier.

Examples of unchecked shapes
- Comprehension targets affect the enclosing scope's binding counts. The lint misses the call in `import re; [re for re in ()]; re.search("x$", "x\n")`.
- Eager comprehensions skip reaching outer writes. The lint misses `from re import search; [search("x$", "x\n") for _ in (0,)]; search = str.endswith` and reports `import re; p = re.compile("x$"); p = re.compile("x"); [p.match("x") for _ in (0,)]`.
- A later class-local write shadows an earlier read for the lint. It misses `class C: hit = re.search("x$", "x\n"); re = None` after `import re`.
- A later write discards the earlier literal. The lint misses `import re; p = "x$"; re.search(p, "x\n"); p = "safe"`.
- Function-local f-string pattern names are unresolved. The lint misses `def f(): p = f"x$"; return re.search(p, "x\n")` after `import re`.
- Tuple or list unpacking targets carry no values. The lint misses `p, n = re.compile("x$"), 0; re.match(p, "x\n")` after `import re`.
- Aliasing a variable leaves its attribute bindings with their original owner. The lint misses `b = a; a.p = re.compile("x$"); b.p.search("x\n")` after `import re` and defining `a`.
- Safe attribute writes leave earlier flagged writes in place. The lint reports `a.p = re.compile("x$"); a.p = re.compile("x"); a.p.search("x")` after `import re` and defining `a`.
- Unresolved f-string held in a name. The lint misses `import re; prefix = str("x"); p = f"{prefix}$"; re.search(p, "x\n")`.
- Callable alias. The lint misses `import re; search = re.search; search("x$", "x\n")`.
- String alias. The lint misses `import re; p = "x$"; q = p; re.search(q, "x\n")`.

Oracle (Python stdlib re documentation): '$' matches the end of the string OR just before
the newline at the end of the string in default single-line mode, so re.match(r"^a$", "a\n")
matches, whereas re.fullmatch(r"a", "a\n") and re.match(r"a\Z", "a\n") return None.
"""

from __future__ import annotations

import ast
import bisect
import collections
import concurrent.futures
import dataclasses
import datetime
import importlib.util
import io
import os
import pathlib
import re
import stat
import subprocess
import tempfile
import time
import unittest
from typing import BinaryIO
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRACKED_FILES = 10_000
MAX_TRACKED_OUTPUT_BYTES = 64 * 1024 * 1024
TRACKED_PATH_TIMEOUT = 30
SCAN_PATH_TIMEOUT = 30
MAX_FLAG_NODES = 64
MAX_WALK_NODES = 4096
MAX_FSTRING_CHARS = 65_536
# HISS-02: scalar upper bounds on whole-module iterative AST walks and linear pattern scans.
MAX_AST_NODES = 2 * MAX_FILE_BYTES
MAX_PATTERN_CHARS = MAX_FILE_BYTES
INLINE_FLAG_CHARS = frozenset("aiLmsux")
NEG_INLINE_FLAG_CHARS = frozenset("imsx")
VERBOSE_WHITESPACE = frozenset(" \t\n\r\f\v")
COMPREHENSION_TYPES = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
TYPE_ALIAS_NODE = getattr(ast, "TypeAlias", ())
CHECKED_METHODS = ("match", "search")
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
        rule="regex-dollar-anchor",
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

Position = tuple[int, int]


@dataclasses.dataclass(frozen=True)
class NameBinding:
    """One lexical name with an optional tracked assignment or import site."""

    scope: int
    name: str
    site: ast.AST | None = None


@dataclasses.dataclass(frozen=True)
class AttributeBinding:
    """An attribute path under a lexical name or its canonical class scope."""

    owner: NameBinding | int
    path: tuple[str, ...]


Binding = NameBinding | AttributeBinding


@dataclasses.dataclass
class ScopeInfo:
    """Lexical scope state for compiled-pattern bindings, flags, and f-string name resolution."""

    kind: str
    parent: int | None
    globals: set[str] = dataclasses.field(default_factory=set)
    nonlocals: set[str] = dataclasses.field(default_factory=set)
    raw_counts: dict[str, int] = dataclasses.field(default_factory=dict)
    raw_definite: set[str] = dataclasses.field(default_factory=set)
    definite: set[str] = dataclasses.field(default_factory=set)
    direct_body: set[ast.stmt] = dataclasses.field(default_factory=set)
    body_starts: list[Position] = dataclasses.field(default_factory=list)
    receiver_name: str | None = None


@dataclasses.dataclass
class ModuleIndex:
    """Facts gathered in one bounded iterative pass over a parsed Python module."""

    scopes: list[ScopeInfo]
    assign_pairs: list[tuple[int, ast.expr, ast.expr]] = dataclasses.field(default_factory=list)
    calls: list[tuple[int, ast.Call]] = dataclasses.field(default_factory=list)
    write_positions: dict[NameBinding, list[tuple[Position, ast.AST | None]]] = dataclasses.field(default_factory=dict)
    versioned_sites: set[ast.AST] = dataclasses.field(default_factory=set)
    binding_counts: dict[NameBinding, int] = dataclasses.field(default_factory=dict)
    re_symbols: dict[NameBinding, str] = dataclasses.field(default_factory=dict)
    flag_values: dict[str, int] = dataclasses.field(default_factory=dict)
    constants: dict[NameBinding, ast.Constant] = dataclasses.field(default_factory=dict)
    classes: dict[NameBinding, int] = dataclasses.field(default_factory=dict)
    module_strs: dict[str, str] = dataclasses.field(default_factory=dict)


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


@dataclasses.dataclass
class AliasGraph:
    """Indexed alias assignments and work queue for linear-time flagged-binding propagation."""

    watchers: dict[Binding, list[tuple[Binding, ...]]] = dataclasses.field(default_factory=dict)
    flagged: set[Binding] = dataclasses.field(default_factory=set)
    queue: collections.deque[Binding] = dataclasses.field(default_factory=collections.deque)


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


def non_comprehension_scope(scopes: list[ScopeInfo], scope_id: int) -> int:
    """Return the innermost enclosing non-comprehension scope ID for NamedExpr bindings."""
    cur = scope_id
    for _ in range(len(scopes) + 1):  # HISS-02: bounded by scope count + 1.
        if scopes[cur].kind != "comprehension" or scopes[cur].parent is None:
            return cur
        cur = scopes[cur].parent
    return 0


def nearest_enclosing_function_scope(scopes: list[ScopeInfo], scope_id: int, name: str) -> int:
    """Find the nearest enclosing function with the name, falling back to an enclosing function."""
    first_func: int | None = None
    cur = scopes[scope_id].parent
    for _ in range(len(scopes) + 1):  # HISS-02: bounded by scope depth <= len(scopes).
        if cur is None:
            break
        if scopes[cur].kind == "function":
            if first_func is None and name not in scopes[cur].nonlocals:
                first_func = cur
            if name in scopes[cur].definite:
                return cur
        cur = scopes[cur].parent
    return first_func if first_func is not None else scope_id


def target_scope(scopes: list[ScopeInfo], scope_id: int, name: str) -> int:
    """Return the destination scope ID for a binding of name written in scope_id."""
    base = non_comprehension_scope(scopes, scope_id)
    if name in scopes[base].globals:
        return 0
    if name in scopes[base].nonlocals:
        return nearest_enclosing_function_scope(scopes, base, name)
    return base


def check_scope_binding(
    name: str,
    cur: int,
    scope: ScopeInfo,
    saw_nonlocal: bool,
) -> tuple[bool, int | None, bool]:
    """Inspect one active scope during name lookup; return (done, resolved_scope, saw_nonlocal)."""
    if cur == 0 or name in scope.globals:
        return True, (None if saw_nonlocal else 0), saw_nonlocal
    if name in scope.definite:
        return True, cur, saw_nonlocal
    return False, None, (saw_nonlocal or name in scope.nonlocals)


def resolve_binding_scope(
    name: str,
    start_scope: int,
    scopes: list[ScopeInfo],
) -> int | None:
    """Apply the lint's lexical lookup, using whole-scope binding sets for shadowing."""
    saw_nonlocal = False
    cur: int | None = start_scope
    for _ in range(len(scopes) + 1):  # HISS-02: bounded by scope count + 1.
        if cur is None:
            return None
        scope = scopes[cur]
        if cur == start_scope or scope.kind != "class":
            done, resolved, saw_nonlocal = check_scope_binding(
                name, cur, scope, saw_nonlocal
            )
            if done:
                return resolved
        cur = scope.parent
    return None


def resolves_to_module_scope(name: str, start_scope: int, scopes: list[ScopeInfo]) -> bool:
    """Return True when bare identifier name in start_scope resolves to module scope."""
    return resolve_binding_scope(name, start_scope, scopes) == 0


def name_binding_at(node: ast.Name, use_scope: int, index: ModuleIndex) -> NameBinding | None:
    """Resolve a lexical name and select its latest completed straight-line write when tracked."""
    scope = resolve_binding_scope(node.id, use_scope, index.scopes)
    if scope is None:
        return None
    binding = NameBinding(scope, node.id)
    writes = index.write_positions.get(NameBinding(use_scope, node.id))
    if writes is None:
        return binding
    position = (node.lineno, node.col_offset)
    pos = bisect.bisect_right(writes, position, key=lambda write: write[0])
    if pos:
        site = writes[pos - 1][1]
        return binding if site is None else NameBinding(scope, node.id, site)
    return binding if scope != use_scope else None


def re_symbol_at(node: ast.Name, use_scope: int, index: ModuleIndex) -> str | None:
    """Resolve an imported re symbol, suppressing it after a possible write in this function."""
    binding = name_binding_at(node, use_scope, index)
    if binding is None:
        return None
    scope = index.scopes[use_scope]
    if binding.site is None and scope.kind == "function" and binding.scope != use_scope:
        if node.id in scope.raw_counts:
            writes = index.write_positions.get(NameBinding(use_scope, node.id))
            if not writes or writes[0][0] <= (node.lineno, node.col_offset):
                return None
    return index.re_symbols.get(binding)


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
    use_scope: int,
) -> bool:
    """Evaluate one post-order ast.expr node onto stack; return False when unknown.

    A bare ast.Name counts as a flag only when the lint resolves it to a single module-scope
    'from re import <FLAG> [as <name>]' binding. Star imports supply no known flag names.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, int) and not isinstance(node.value, bool):
            stack.append(int(node.value))
            return True
        return False
    if isinstance(node, ast.Name):
        if node.id in index.flag_values and resolves_to_module_scope(node.id, use_scope, index.scopes):
            stack.append(index.flag_values[node.id])
            return True
        if re_symbol_at(node, use_scope, index) == "re":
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


def eval_flag_expr(flags: ast.expr, use_scope: int, index: ModuleIndex) -> int | None:
    """Evaluate flags to an int via a bounded post-order stack, or None if unknown."""
    nodes = flag_expr_nodes(flags)
    if len(nodes) > MAX_FLAG_NODES:
        return None
    re_module = object()
    stack: list[object] = []
    for node in nodes:
        if not eval_flag_step(node, stack, re_module, index, use_scope):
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


def is_unanchored_dollar_pattern(
    pattern: str, flags_arg: ast.expr | None, use_scope: int, index: ModuleIndex
) -> bool:
    """Return True when resolved str/bytes pattern text has a non-MULTILINE trailing '$'."""
    if flags_arg is None:
        return scan_pattern_unanchored_dollar(pattern, ext_m=False, ext_x=False)
    flag_bits = eval_flag_expr(flags_arg, use_scope, index)
    if flag_bits is None:
        return scan_pattern_unanchored_dollar(
            pattern, ext_m=False, ext_x=False
        ) or scan_pattern_unanchored_dollar(pattern, ext_m=False, ext_x=True)
    ext_m = (flag_bits & int(re.MULTILINE)) != 0
    ext_x = (flag_bits & int(re.VERBOSE)) != 0
    return scan_pattern_unanchored_dollar(pattern, ext_m=ext_m, ext_x=ext_x)


def resolve_interpolation(
    part: ast.FormattedValue,
    use_scope: int,
    scopes: list[ScopeInfo],
    module_strs: dict[str, str],
) -> str | None:
    """Resolve a plain '{NAME}' FormattedValue against unique module-scope string bindings."""
    if part.conversion != -1 or part.format_spec is not None:
        return None
    if not isinstance(part.value, ast.Name):
        return None
    name = part.value.id
    if name not in module_strs or not resolves_to_module_scope(name, use_scope, scopes):
        return None
    return module_strs[name]


def resolve_joined_str(
    node: ast.JoinedStr,
    use_scope: int,
    scopes: list[ScopeInfo],
    module_strs: dict[str, str],
) -> str | None:
    """Resolve an f-string up to MAX_FSTRING_CHARS without recursion, or return None."""
    if len(node.values) > MAX_WALK_NODES:
        return None
    parts: list[str] = []
    total_chars = 0
    for part in node.values:  # HISS-02: bounded by MAX_WALK_NODES above.
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            piece: str | None = part.value
        elif isinstance(part, ast.FormattedValue):
            piece = resolve_interpolation(part, use_scope, scopes, module_strs)
        else:
            piece = None
        if piece is None or total_chars + len(piece) > MAX_FSTRING_CHARS:
            return None
        total_chars += len(piece)
        parts.append(piece)
    return "".join(parts)


def unresolved_joined_str_ends_in_dollar(node: ast.JoinedStr) -> bool:
    """Return True when an unresolved f-string's final part is a literal ending in '$'.

    Fail closed: neither inline flags nor the flags argument can exempt an unresolved
    f-string, because an interpolation may hold any construct.
    """
    if not node.values:
        return False
    last = node.values[-1]
    return (
        isinstance(last, ast.Constant)
        and isinstance(last.value, str)
        and pattern_ends_in_dollar(last.value)
    )


def record_import(node: ast.Import | ast.ImportFrom, scope_id: int, index: ModuleIndex) -> None:
    """Collect import bindings, including lexically scoped aliases for re and its APIs."""
    scope = index.scopes[scope_id]
    for alias in node.names:  # Bounded by MAX_AST_NODES.
        if alias.name == "*":
            continue
        name = alias.asname or alias.name.partition(".")[0]
        record_scope_names(scope, (name,))
        record_name_write(scope_id, node, name, alias, index)
        binding = NameBinding(scope_id, name, alias)
        if isinstance(node, ast.Import):
            if alias.name == "re":
                index.re_symbols[binding] = "re"
        elif node.module == "re" and node.level == 0:
            if alias.name in (*CHECKED_METHODS, "compile"):
                index.re_symbols[binding] = alias.name
            if scope_id == 0 and alias.name in re.RegexFlag.__members__:
                index.flag_values[name] = int(re.RegexFlag[alias.name])


def is_re_call(func: ast.expr, apis: tuple[str, ...], scope: int, index: ModuleIndex) -> bool:
    """Recognize re APIs through the lexically visible module or callable import."""
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.attr in apis and re_symbol_at(func.value, scope, index) == "re"
    if isinstance(func, ast.Name):
        return re_symbol_at(func, scope, index) in apis
    return False


def literal_pattern_argument(pattern: ast.expr | None, scope: int, index: ModuleIndex) -> ast.expr | None:
    """Resolve a single-binding literal referenced as a pattern argument."""
    if not isinstance(pattern, ast.Name):
        return pattern
    binding = name_binding_at(pattern, scope, index)
    literal = index.constants.get(binding)
    if literal is not None and binding is not None and binding.scope == scope:
        if (pattern.lineno, pattern.col_offset) < (literal.end_lineno, literal.end_col_offset):
            return None
    return literal


def is_dollar_regex_call(
    call: ast.Call, flags_index: int, use_scope: int, index: ModuleIndex
) -> bool:
    """Apply the trailing '$' checks to supported str, bytes or f-string pattern arguments.

    Bytes patterns are decoded with latin-1 to preserve ASCII regex syntax. The scanner
    treats resolved f-strings like str constants. An unresolved f-string passed directly
    as the pattern argument is flagged if its final literal ends in an unescaped '$' after
    dropping trailing ')', regardless of flags.
    """
    pattern_arg = literal_pattern_argument(extract_arg(call, 0, "pattern"), use_scope, index)
    flags_arg = extract_arg(call, flags_index, "flags")
    if isinstance(pattern_arg, ast.Constant):
        if isinstance(pattern_arg.value, str):
            return is_unanchored_dollar_pattern(pattern_arg.value, flags_arg, use_scope, index)
        if isinstance(pattern_arg.value, bytes):
            text = pattern_arg.value.decode("latin-1")
            return is_unanchored_dollar_pattern(text, flags_arg, use_scope, index)
        return False
    if isinstance(pattern_arg, ast.JoinedStr):
        resolved = resolve_joined_str(pattern_arg, use_scope, index.scopes, index.module_strs)
        if resolved is not None:
            return is_unanchored_dollar_pattern(resolved, flags_arg, use_scope, index)
        return unresolved_joined_str_ends_in_dollar(pattern_arg)
    return False


def record_scope_names(scope: ScopeInfo, names: list[str] | set[str] | tuple[str, ...]) -> None:
    """Record one binding site per identifier in scope for definite-binding and uniqueness checks."""
    for name in names:
        scope.raw_definite.add(name)
        scope.raw_counts[name] = scope.raw_counts.get(name, 0) + 1


def extract_target_names(target: ast.expr) -> list[str]:
    """Return Name identifiers bound by a target expression (unpacking Tuple/List/Starred)."""
    names: list[str] = []
    todo: list[ast.expr] = [target]
    for _ in range(MAX_WALK_NODES):  # HISS-02: bounded target-unpacking walk.
        if not todo:
            return names
        cur = todo.pop()
        if isinstance(cur, ast.Name):
            names.append(cur.id)
        elif isinstance(cur, (ast.Tuple, ast.List)):
            todo.extend(cur.elts)
        elif isinstance(cur, ast.Starred):
            todo.append(cur.value)
    return names


def all_param_names(args: ast.arguments) -> set[str]:
    """Return every parameter name declared by a function or lambda argument list."""
    params = {arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    if args.vararg is not None:
        params.add(args.vararg.arg)
    if args.kwarg is not None:
        params.add(args.kwarg.arg)
    return params


def type_param_names(node: ast.AST) -> list[str]:
    """Return PEP 695 type parameter names declared on a function or class node."""
    return [
        param.name
        for param in getattr(node, "type_params", ())
        if isinstance(getattr(param, "name", None), str)
    ]


def function_outer_nodes(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> list[ast.AST]:
    """Collect defaults, decorators, type parameters and annotations for the outer-scope scan."""
    outer: list[ast.AST] = [*node.args.defaults]
    outer.extend(default for default in node.args.kw_defaults if default is not None)
    if isinstance(node, ast.Lambda):
        return outer
    outer.extend(node.decorator_list)
    outer.extend(getattr(node, "type_params", ()))
    all_args = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg)
    for arg in all_args:
        if arg is not None and arg.annotation is not None:
            outer.append(arg.annotation)
    if node.returns is not None:
        outer.append(node.returns)
    return outer


def enter_comprehension_scope(
    node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp,
    scope_id: int,
    scopes: list[ScopeInfo],
) -> list[tuple[int, ast.AST]]:
    """Queue the first iterable in the parent and the remaining nodes in a child scope."""
    child_id = len(scopes)
    comp_scope = ScopeInfo(kind="comprehension", parent=scope_id)
    scopes.append(comp_scope)
    queued: list[tuple[int, ast.AST]] = []
    for gen_index, gen in enumerate(node.generators):
        record_scope_names(comp_scope, extract_target_names(gen.target))
        iter_scope = scope_id if gen_index == 0 else child_id
        queued.append((iter_scope, gen.iter))
        queued.append((child_id, gen.target))
        queued.extend((child_id, cond) for cond in gen.ifs)
    if isinstance(node, ast.DictComp):
        queued.append((child_id, node.key))
        queued.append((child_id, node.value))
    else:
        queued.append((child_id, node.elt))
    return queued


def enter_child_scope(
    node: ast.AST, scope_id: int, index: ModuleIndex
) -> list[tuple[int, ast.AST]] | None:
    """Open and index a function, class or comprehension scope when required."""
    scopes = index.scopes
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        return enter_function_scope(node, scope_id, scopes)
    if isinstance(node, ast.ClassDef):
        record_scope_names(scopes[scope_id], (node.name,))
        parent_for_class = scope_id
        tparams = type_param_names(node)
        if tparams:
            parent_for_class = len(scopes)
            tparam_scope = ScopeInfo(kind="function", parent=scope_id)
            record_scope_names(tparam_scope, tparams)
            scopes.append(tparam_scope)
        child_id = len(scopes)
        scopes.append(ScopeInfo(kind="class", parent=parent_for_class, direct_body=set(node.body)))
        index.classes[NameBinding(scope_id, node.name)] = child_id
        queued = [(scope_id, item) for item in node.decorator_list]
        outer_rest = (*getattr(node, "type_params", ()), *node.bases, *node.keywords)
        queued.extend((parent_for_class, item) for item in outer_rest)
        queued.extend((child_id, item) for item in node.body)
        return queued
    if isinstance(node, COMPREHENSION_TYPES):
        return enter_comprehension_scope(node, scope_id, scopes)
    return None


def enter_function_scope(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, scope_id: int, scopes: list[ScopeInfo]
) -> list[tuple[int, ast.AST]]:
    """Record function locals and queue signature expressions in their enclosing scope."""
    child_id = len(scopes)
    child_scope = ScopeInfo(kind="function", parent=scope_id)
    if isinstance(node, ast.Lambda):
        body = [node.body]
    else:
        body = node.body
        child_scope.direct_body = set(node.body)
        child_scope.body_starts = [(stmt.lineno, stmt.col_offset) for stmt in body]
        record_scope_names(scopes[scope_id], (node.name,))
        if scopes[scope_id].kind == "class":
            child_scope.receiver_name = method_receiver_name(node)
    record_scope_names(child_scope, all_param_names(node.args))
    record_scope_names(child_scope, type_param_names(node))
    scopes.append(child_scope)
    queued = [(scope_id, item) for item in function_outer_nodes(node)]
    queued.extend((child_id, item) for item in body)
    return queued


def method_receiver_name(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """Return the first argument of an instance or class method when recognizable."""
    positional = node.args.posonlyargs or node.args.args
    if not positional:
        return None
    for decorator in node.decorator_list:  # Bounded by MAX_AST_NODES.
        if isinstance(decorator, ast.Name) and decorator.id == "staticmethod":
            return None
        if isinstance(decorator, ast.Attribute) and decorator.attr == "staticmethod":
            return None
    return positional[0].arg


def record_name_write(
    scope_id: int, stmt: ast.stmt, name: str, site: ast.AST, index: ModuleIndex
) -> None:
    """Index completed direct writes and top-level statements containing possible writes."""
    scope = index.scopes[scope_id]
    binding = NameBinding(scope_id, name)
    if stmt in scope.direct_body:
        end = (stmt.end_lineno, stmt.end_col_offset)
        index.write_positions.setdefault(binding, []).append((end, site))
    elif scope.body_starts:
        # Keep the enclosing statement's position and treat its writes as possible.
        slot = bisect.bisect_right(scope.body_starts, (stmt.lineno, stmt.col_offset)) - 1
        index.write_positions.setdefault(binding, []).append((scope.body_starts[slot], None))


def record_assignment_node(node: ast.AST, scope_id: int, index: ModuleIndex) -> bool:
    """Index assignment targets, RHS expressions and unconditional name writes."""
    scope = index.scopes[scope_id]
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:  # Bounded by MAX_AST_NODES.
            record_scope_names(scope, extract_target_names(target))
            if node.value is None:
                continue
            if isinstance(target, (ast.Name, ast.Attribute)):
                index.assign_pairs.append((scope_id, target, node.value))
            if isinstance(target, ast.Name):
                record_name_write(scope_id, node, target.id, target, index)
        return True
    if isinstance(node, ast.NamedExpr):
        bind_scope = non_comprehension_scope(index.scopes, scope_id)
        record_scope_names(index.scopes[bind_scope], extract_target_names(node.target))
        index.assign_pairs.append((scope_id, node.target, node.value))
        return True
    if isinstance(node, ast.AugAssign):
        record_scope_names(scope, extract_target_names(node.target))
        return True
    return False


def record_stmt_binding(node: ast.AST, scope: ScopeInfo) -> bool:
    """Record Global, Nonlocal, For, With and Delete bindings in scope; return True if matched."""
    if isinstance(node, ast.Global):
        scope.globals.update(node.names)
        return True
    if isinstance(node, ast.Nonlocal):
        scope.nonlocals.update(node.names)
        return True
    if isinstance(node, (ast.For, ast.AsyncFor)):
        record_scope_names(scope, extract_target_names(node.target))
        return True
    if isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            if item.optional_vars is not None:
                record_scope_names(scope, extract_target_names(item.optional_vars))
        return True
    if isinstance(node, ast.Delete):
        for target in node.targets:
            record_scope_names(scope, extract_target_names(target))
        return True
    return False


def record_other_binding(node: ast.AST, scope: ScopeInfo) -> None:
    """Record non-assignment bindings (scope declarations, loops, imports, except, del, match)."""
    if record_stmt_binding(node, scope):
        return
    if isinstance(node, ast.ExceptHandler) and node.name is not None:
        record_scope_names(scope, (node.name,))
    elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name is not None:
        record_scope_names(scope, (node.name,))
    elif isinstance(node, ast.MatchMapping) and node.rest is not None:
        record_scope_names(scope, (node.rest,))
    elif TYPE_ALIAS_NODE and isinstance(node, TYPE_ALIAS_NODE):
        record_scope_names(scope, extract_target_names(node.name))


def finalize_binding_counts(index: ModuleIndex) -> collections.Counter[NameBinding]:
    """Count destination writes and keep usable histories within the tracked scope."""
    import_names = {NameBinding(binding.scope, binding.name) for binding in index.re_symbols}
    foreign_writes: collections.Counter[NameBinding] = collections.Counter()
    for scope in index.scopes:  # Bounded by MAX_AST_NODES.
        scope.definite = scope.raw_definite - scope.globals - scope.nonlocals
    for scope_id, scope in enumerate(index.scopes):  # Bounded by MAX_AST_NODES.
        for name, count in scope.raw_counts.items():  # Bounded by the AST binding sites.
            dest = target_scope(index.scopes, scope_id, name)
            binding = NameBinding(dest, name)
            index.binding_counts[binding] = index.binding_counts.get(binding, 0) + count
            if scope.kind == "function" and dest != scope_id:
                foreign_writes[binding] += count
    histories = {}
    for binding, writes in index.write_positions.items():  # At most one key per recorded write.
        scope = index.scopes[binding.scope]
        if scope.kind == "function" and (binding.name in scope.globals or binding.name in scope.nonlocals):
            # A same-function write can mask the outer binding for later uses in that function.
            if len(writes) != scope.raw_counts[binding.name]:
                continue
        else:
            count = index.binding_counts.get(binding, 0)
            if binding in import_names:
                count -= foreign_writes[binding]
            if len(writes) <= 1 or len(writes) != count or any(site is None for _, site in writes):
                continue
        histories[binding] = sorted(writes, key=lambda write: write[0])
        index.versioned_sites.update(site for _, site in writes if site is not None)
    index.write_positions = histories
    return foreign_writes


def finalize_imports(index: ModuleIndex, foreign_writes: collections.Counter[NameBinding]) -> None:
    """Keep unconditional import versions and imports having one identity across a scope."""
    scopes = index.scopes
    versions = {}
    totals: dict[NameBinding, collections.Counter[str]] = {}
    for binding, symbol in index.re_symbols.items():  # Bounded by MAX_AST_NODES.
        dest = target_scope(scopes, binding.scope, binding.name)
        base = NameBinding(dest, binding.name)
        if scopes[binding.scope].kind != "function" or binding.scope == dest:
            totals.setdefault(base, collections.Counter())[symbol] += 1
        if binding.site in index.versioned_sites:
            versions[NameBinding(dest, binding.name, binding.site)] = symbol
    for binding, symbols in totals.items():
        if len(symbols) == 1:
            symbol, count = next(iter(symbols.items()))
            if count == index.binding_counts[binding] - foreign_writes[binding]:
                versions[binding] = symbol
    index.re_symbols = versions
    index.flag_values = {
        name: value for name, value in index.flag_values.items()
        if index.binding_counts.get(NameBinding(0, name)) == 1
    }


def resolve_single_binding_constants(index: ModuleIndex) -> None:
    """Record literal patterns and resolve unique module-scope string interpolations in source order."""
    for use_scope, target, rhs in index.assign_pairs:  # Bounded by MAX_AST_NODES.
        if not isinstance(target, ast.Name) or not isinstance(rhs, (ast.Constant, ast.JoinedStr)):
            continue
        dest = target_scope(index.scopes, use_scope, target.id)
        binding = NameBinding(dest, target.id)
        if index.binding_counts.get(binding) != 1:
            continue
        if isinstance(rhs, ast.Constant):
            if isinstance(rhs.value, (str, bytes)):
                index.constants[binding] = rhs
        elif dest == 0 and use_scope == 0:
            text = resolve_joined_str(rhs, 0, index.scopes, index.module_strs)
            if text is not None:
                index.constants[binding] = ast.copy_location(ast.Constant(text), rhs)
        literal = index.constants.get(binding)
        if literal is not None and target in index.versioned_sites:
            index.constants[NameBinding(dest, target.id, target)] = literal
        if dest == 0 and use_scope == 0 and literal is not None:
            if isinstance(literal.value, str) and len(literal.value) <= MAX_FSTRING_CHARS:
                index.module_strs[target.id] = literal.value


def build_module_index(tree: ast.Module, path: str) -> ModuleIndex:
    """Walk tree iteratively in one bounded pass to collect imports, scopes, assignments and calls."""
    index = ModuleIndex([ScopeInfo(kind="module", parent=None, direct_body=set(tree.body))])
    stack: list[tuple[int, ast.AST]] = [(0, tree)]
    for _ in range(MAX_AST_NODES):  # HISS-02: bounded iterative AST traversal.
        if not stack:
            break
        scope_id, node = stack.pop()
        queued = enter_child_scope(node, scope_id, index)
        if queued is not None:
            stack.extend(reversed(queued))
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            record_import(node, scope_id, index)
        elif not record_assignment_node(node, scope_id, index):
            record_other_binding(node, index.scopes[scope_id])
        if isinstance(node, ast.Call):
            index.calls.append((scope_id, node))
        children = list(ast.iter_child_nodes(node))
        stack.extend((scope_id, child) for child in reversed(children))
    if stack:
        raise ValueError(f"{path}: AST exceeds {MAX_AST_NODES} nodes")
    foreign_writes = finalize_binding_counts(index)
    finalize_imports(index, foreign_writes)
    resolve_single_binding_constants(index)
    return index


def unwrap_named_expr(expr: ast.expr) -> ast.expr:
    """Strip outer NamedExpr nodes to reach the underlying assigned value expression."""
    cur = expr
    for _ in range(MAX_WALK_NODES):  # HISS-02: bounded NamedExpr unwrap.
        if not isinstance(cur, ast.NamedExpr):
            return cur
        cur = cur.value
    return cur


def class_owner(binding: NameBinding, index: ModuleIndex) -> int | None:
    """Identify a uniquely bound class name or the receiver of one of its methods."""
    if index.binding_counts.get(binding) != 1:
        return None
    scope = index.scopes[binding.scope]
    if binding.name == scope.receiver_name:
        return scope.parent
    return index.classes.get(binding)


def attribute_binding(node: ast.Attribute, scope: int, index: ModuleIndex) -> AttributeBinding | None:
    """Key an attribute by its full access path and its lexically resolved root owner."""
    path: list[str] = []
    current: ast.expr = node
    for _ in range(MAX_WALK_NODES):
        if not isinstance(current, ast.Attribute):
            break
        path.append(current.attr)
        current = current.value
    if not isinstance(current, ast.Name):
        return None
    binding = name_binding_at(current, scope, index)
    if binding is None:
        return None
    owner = class_owner(binding, index)
    return AttributeBinding(binding if owner is None else owner, tuple(reversed(path)))


def read_binding(node: ast.expr | None, scope: int, index: ModuleIndex) -> Binding | None:
    """Resolve a candidate pattern receiver or alias expression to its binding."""
    if isinstance(node, ast.NamedExpr):
        node = node.target
    if isinstance(node, ast.Name):
        return name_binding_at(node, scope, index)
    if isinstance(node, ast.Attribute):
        return attribute_binding(node, scope, index)
    return None


def write_bindings(target: ast.expr, scope: int, index: ModuleIndex) -> tuple[Binding, ...]:
    """Return the binding keys to flag for the assignment target."""
    if isinstance(target, ast.Name):
        dest = target_scope(index.scopes, scope, target.id)
        bindings: list[Binding] = [NameBinding(dest, target.id)]
        if target in index.versioned_sites:
            bindings.append(NameBinding(dest, target.id, target))
        if index.scopes[dest].kind == "class":
            bindings.append(AttributeBinding(dest, (target.id,)))
        return tuple(bindings)
    if isinstance(target, ast.Attribute):
        binding = attribute_binding(target, scope, index)
        if binding is not None:
            return (binding,)
    return ()


def enqueue_flagged(graph: AliasGraph, bindings: tuple[Binding, ...]) -> None:
    """Flag and enqueue each key at most once."""
    for binding in bindings:  # At most three keys per assignment.
        if binding not in graph.flagged:
            graph.flagged.add(binding)
            graph.queue.append(binding)


def is_dollar_compile(node: ast.expr | None, scope: int, index: ModuleIndex) -> bool:
    """Recognize re.compile calls with a non-MULTILINE trailing '$' pattern."""
    return (
        isinstance(node, ast.Call)
        and is_re_call(node.func, ("compile",), scope, index)
        and is_dollar_regex_call(node, 1, scope, index)
    )


def propagate_flagged_bindings(index: ModuleIndex) -> set[Binding]:
    """Propagate flagged compile bindings through a work queue indexed by the alias source."""
    graph = AliasGraph()
    for scope, target, rhs in index.assign_pairs:  # Bounded by MAX_AST_NODES.
        value = unwrap_named_expr(rhs)
        if is_dollar_compile(value, scope, index):
            enqueue_flagged(graph, write_bindings(target, scope, index))
        elif (source := read_binding(value, scope, index)) is not None:
            graph.watchers.setdefault(source, []).append(write_bindings(target, scope, index))
    for _ in range(3 * len(index.assign_pairs)):
        if not graph.queue:
            break
        source = graph.queue.popleft()
        for targets in graph.watchers.get(source, ()):  # Each alias watches one binding.
            if _alias_work is not None:
                _alias_work["visits"] += 1
            enqueue_flagged(graph, targets)
    return graph.flagged


def is_compiled_dollar_pattern(
    node: ast.expr | None, scope: int, index: ModuleIndex, flagged: set[Binding]
) -> bool:
    """Check a compiled pattern in argument or receiver position."""
    return read_binding(node, scope, index) in flagged or is_dollar_compile(node, scope, index)


def is_flagged_call(call: ast.Call, scope: int, index: ModuleIndex, flagged: set[Binding]) -> bool:
    """Check re.match/re.search arguments and compiled-pattern receivers."""
    if is_re_call(call.func, CHECKED_METHODS, scope, index):
        pattern = extract_arg(call, 0, "pattern")
        return is_dollar_regex_call(call, 2, scope, index) or is_compiled_dollar_pattern(
            pattern, scope, index, flagged
        )
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr in CHECKED_METHODS
        and is_compiled_dollar_pattern(call.func.value, scope, index, flagged)
    )


def findings(source: str, path: str) -> list[str]:
    """Return formatted findings for the lint's supported match/search call shapes."""
    tree = ast.parse(source, filename=path)
    index = build_module_index(tree, path)
    flagged = propagate_flagged_bindings(index)
    hits = [
        (call.lineno, call.col_offset, f"{path}:{call.lineno}: {FINDING_MESSAGE}")
        for call_scope, call in index.calls
        if is_flagged_call(call, call_scope, index, flagged)
    ]
    hits.sort()
    return [text for _, _, text in hits]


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


def tracked_python_paths() -> list[str]:
    """Read bounded git output with a shared timeout budget for reading and waiting."""
    command = ["git", "ls-files", "-z", "--", "*.py"]
    deadline = time.monotonic() + TRACKED_PATH_TIMEOUT
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE) as process:
        assert process.stdout is not None
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            read = executor.submit(read_tracked_paths, process.stdout)
            try:
                paths = read.result(timeout=max(0, deadline - time.monotonic()))
                status = process.wait(timeout=max(0, deadline - time.monotonic()))
            except TimeoutError as exc:
                raise subprocess.TimeoutExpired(command, TRACKED_PATH_TIMEOUT) from exc
            finally:
                if process.poll() is None:
                    process.kill()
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
    root: pathlib.Path, rel_paths: list[str], max_bytes: int = MAX_FILE_BYTES
) -> tuple[list[str], list[str]]:
    """Scan relative paths under root up to max_bytes each; return (findings, skip_reasons).

    Check one scan deadline before opening each file. Refusals and read, decode or parse
    errors produce findings naming the path.
    """
    all_findings: list[str] = []
    skipped: list[str] = []
    deadline = time.monotonic() + SCAN_PATH_TIMEOUT
    for rel_path in rel_paths:  # Bounded by the number of supplied paths.
        if time.monotonic() >= deadline:
            all_findings.append(f"{rel_path}: scan deadline exceeded")
            break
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


def apply_scan_exceptions(
    all_findings: list[str], exceptions: tuple[ScanException, ...], today: datetime.date
) -> list[str]:
    """Consume one finding per listed site and require every site to match."""
    remaining = all_findings
    for entry in exceptions:  # HISS-02: bounded by len(exceptions).
        name = f"{entry.path} ({entry.rule})"
        if today > entry.expires:
            raise AssertionError(f"{name}: exception expired on {entry.expires}")
        expected = collections.Counter(f"{entry.path}:{line}: {FINDING_MESSAGE}" for line in entry.sites)
        missing = expected - collections.Counter(remaining)
        if missing:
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
    paths: list[str],
    max_bytes: int = MAX_FILE_BYTES,
    *,
    exceptions: tuple[ScanException, ...] = (),
) -> None:
    """Require no oversized files or findings outside the supplied exception sites."""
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

    def test_compiled_alias_attribute_and_scope_repros_are_flagged(self) -> None:
        """Single alias Q = P, self.pattern across methods, and only the '$' scope of two locals report."""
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
        scope_src = (
            "import re\n"
            "def bad(s):\n"
            '    p = re.compile(r"^a$")\n'
            "    return p.match(s)\n"
            "def good(s):\n"
            '    p = re.compile(r"^a\\Z")\n'
            "    return p.match(s)\n"
        )
        self.assertEqual(findings(scope_src, "x.py"), [f"x.py:4: {FINDING_MESSAGE}"])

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
        """A tracked global write preserves a uniquely bound string pattern."""
        source = 'import re\ndef f():\n    global p\n    p = "x$"\n    return re.search(p, "x\\n")'
        self.assertEqual(findings(source, "x.py"), [f"x.py:5: {FINDING_MESSAGE}"])

    def test_foreign_global_write_does_not_mask_module_import(self) -> None:
        """The module and a sibling function still see the import after an uncalled reset."""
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
        self.assertEqual(findings(source, "x.py"), [f"x.py:{line}: {FINDING_MESSAGE}" for line in (6, 8)])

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
        """AnnAssign, NamedExpr, direct class-body calls, and class-skipped outer bindings report."""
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
        """Finding 6: class and chained attribute aliases report only on the matching owner."""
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
            're.match(r"(?x:^a$  # end)", t)\n'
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

    def test_non_constant_pattern_and_self_module_are_clean(self) -> None:
        """Non-constant re.match(name, s) and this test module itself produce no finding."""
        self.assertEqual(findings("import re\nre.match(name, s)\n", "clean.py"), [])
        path = pathlib.Path(__file__)
        assert_scan_clean(self, path.parent, [path.name])

    def test_global_and_nonlocal_direct_resets_are_clean(self) -> None:
        """A direct safe write masks the flagged outer binding in the same body."""
        global_src = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def reset_and_use(s):\n"
            "    global P\n"
            '    P = re.compile(r"^a\\Z")\n'
            "    return P.match(s)\n"
        )
        self.assertEqual(findings(global_src, "x.py"), [])
        nonlocal_src = (
            "import re\n"
            "def outer():\n"
            '    p = re.compile(r"^a$")\n'
            "    def reset_and_use(s):\n"
            "        nonlocal p\n"
            '        p = re.compile(r"^a\\Z")\n'
            "        return p.match(s)\n"
        )
        self.assertEqual(findings(nonlocal_src, "x.py"), [])

    def test_global_direct_write_masks_earlier_conditional_write(self) -> None:
        """An unconditional safe write supersedes an earlier possible flagged write."""
        source = (
            "import re\n"
            "def check(flag):\n"
            "    global p\n"
            "    if flag:\n"
            '        p = re.compile("x$")\n'
            '    p = re.compile("x")\n'
            '    return p.match("x")\n'
        )
        self.assertEqual(findings(source, "x.py"), [])

    def test_global_direct_write_leaves_earlier_reads_and_rhs_on_outer_binding(self) -> None:
        """The version applies after the write, including when both share one line."""
        source = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def reset_and_use(s):\n"
            "    global P\n"
            "    P.match(s)\n"
            '    P = re.compile(r"^a\\Z") if P.match(s) else None; P.match(s)\n'
        )
        self.assertEqual(findings(source, "x.py"), [f"x.py:5: {FINDING_MESSAGE}", f"x.py:6: {FINDING_MESSAGE}"])

    def test_shadowed_re_callable_is_clean(self) -> None:
        """Finding 5 false positive: lambda search shadows the imported callable."""
        source = 'from re import search; (lambda search: search("x$", "x"))(str.endswith)'
        self.assertEqual(findings(source, "t.py"), [])
        rebound = 'from re import search; search("x$", "x"); search = str.endswith; search("x$", "x")'
        self.assertEqual(findings(rebound, "t.py"), [f"t.py:1: {FINDING_MESSAGE}"])

    def test_function_local_re_import_stays_in_its_scope(self) -> None:
        """Finding 5 boundary: local imports report within their scope only."""
        source = (
            "def using_re():\n"
            "    from re import search\n"
            '    return search("x$", "x")\n'
            "def using_str(search):\n"
            '    return search("x$", "x")\n'
        )
        self.assertEqual(findings(source, "t.py"), [f"t.py:3: {FINDING_MESSAGE}"])

    def test_unrelated_attribute_owner_is_clean(self) -> None:
        """Finding 6 false positive: a.p does not taint b.p."""
        source = (
            'from types import SimpleNamespace as N; import re; a, b = N(), N(); '
            'a.p = re.compile("x$"); b.p = re.compile("x"); b.p.match("x")'
        )
        self.assertEqual(findings(source, "t.py"), [])

    def test_comprehension_target_shadows_compiled_receiver(self) -> None:
        """Finding 7 false positive: the comprehension's p is independent of the outer p."""
        source = 'import re; p = re.compile("x$"); [p.match("x") for p in (re.compile("x"),)]'
        self.assertEqual(findings(source, "t.py"), [])

    def test_unconditional_compiled_reassignment_is_clean(self) -> None:
        """Finding 8 false positive: the safe reassignment reaches the only call."""
        source = 'import re; p = re.compile("x$"); p = re.compile("x"); p.match("x")'
        self.assertEqual(findings(source, "t.py"), [])

    def test_alias_reads_the_compiled_binding_at_assignment_time(self) -> None:
        """Finding 8 boundary: aliases capture the value before or after a replacement."""
        source = (
            'import re\np = re.compile("x$")\nbefore = p\np = re.compile("x")\n'
            'after = p\nbefore.match("x")\nafter.match("x")\n'
        )
        self.assertEqual(findings(source, "t.py"), [f"t.py:6: {FINDING_MESSAGE}"])
        conditional = 'import re\np = re.compile("x$")\nif cond:\n    p = re.compile("x")\np.match("x")\n'
        self.assertEqual(findings(conditional, "t.py"), [f"t.py:5: {FINDING_MESSAGE}"])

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

    def test_shadowing_by_parameter_and_safe_scope_rebinding_are_clean(self) -> None:
        """Parameters, safe scope rebindings and local definite bindings stop the outward walk."""
        param_shadow = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def f(P):\n"
            "    return P.match(s)\n"
            "g = lambda P: P.match(s)\n"
        )
        self.assertEqual(findings(param_shadow, "clean.py"), [])
        alias_then_safe_scope = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "Q = P\n"
            "def safe_use(s):\n"
            '    Q = re.compile(r"^a\\Z")\n'
            "    return Q.match(s)\n"
            "def safe_rebind_then_alias(s):\n"
            '    P = re.compile(r"^a\\Z")\n'
            "    R = P\n"
            "    return R.match(s)\n"
        )
        self.assertEqual(findings(alias_then_safe_scope, "clean.py"), [])
        other_definite = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def via_for(items, s):\n"
            "    for P in items:\n"
            "        P.match(s)\n"
            "def via_with(ctx, s):\n"
            "    with ctx as P:\n"
            "        P.match(s)\n"
            "def via_except(s):\n"
            "    try:\n"
            "        pass\n"
            "    except Exception as P:\n"
            "        P.match(s)\n"
            "def via_import(s):\n"
            "    import custom as P\n"
            "    return P.match(s)\n"
            "def via_def(s):\n"
            "    def P():\n"
            "        return None\n"
            "    return P.match(s)\n"
        )
        self.assertEqual(findings(other_definite, "clean.py"), [])

    def test_bare_class_attribute_name_inside_method_is_clean(self) -> None:
        """Bare PATTERN.match in a method is clean when PATTERN is only a class attribute.

        In Python name resolution, the class scope is invisible to methods.
        """
        source = (
            "import re\n"
            "class Cls:\n"
            '    PATTERN = re.compile(r"^a$")\n'
            "    def check(self, s):\n"
            "        return PATTERN.match(s)\n"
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

    def test_unshadowed_and_global_imported_flag_names_are_clean(self) -> None:
        """Unshadowed 'from re import M', 'MULTILINE as ML', 'global M', and class-skipped M pass."""
        source = (
            "import re\n"
            "from re import M, MULTILINE as ML\n"
            're.match(r"^x$", s, M)\n'
            're.match(r"^x$", s, ML)\n'
            "def use_global(s):\n"
            "    global M\n"
            '    return re.match(r"^x$", s, M)\n'
            "def outer(s):\n"
            "    M = 0\n"
            "    def inner():\n"
            "        global M\n"
            '        return re.match(r"^x$", s, M)\n'
            "    return inner()\n"
            "class Holder:\n"
            "    M = 0\n"
            "    def method(self, s):\n"
            '        return re.match(r"^x$", s, M)\n'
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


class KnownLimitTests(unittest.TestCase):
    """Pin the observable results of the documented limitations."""

    def test_comprehension_target_counts_in_enclosing_scope(self) -> None:
        """Known limit (item 2): Comprehension targets count in the enclosing scope."""
        source = 'import re; [re for re in ()]; re.search("x$", "x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_eager_comprehension_skips_reaching_outer_write(self) -> None:
        """Known limit (item 3): Eager comprehensions skip reaching outer writes."""
        missed = 'from re import search; [search("x$", "x\\n") for _ in (0,)]; search = str.endswith'
        reported = 'import re; p = re.compile("x$"); p = re.compile("x"); [p.match("x") for _ in (0,)]'
        self.assertEqual(findings(missed, "limit.py"), [])
        self.assertEqual(findings(reported, "limit.py"), [f"limit.py:1: {FINDING_MESSAGE}"])

    def test_later_class_write_shadows_earlier_read(self) -> None:
        """Known limit (item 4): A later class-local write shadows an earlier read for the lint."""
        source = 'import re\nclass C: hit = re.search("x$", "x\\n"); re = None'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_later_literal_write_discards_earlier_literal(self) -> None:
        """Known limit (item 5): A later write discards the earlier literal."""
        source = 'import re; p = "x$"; re.search(p, "x\\n"); p = "safe"'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_function_local_fstring_pattern_name_is_unresolved(self) -> None:
        """Known limit (item 6): Function-local f-string pattern names are unresolved."""
        source = 'import re\ndef f(): p = f"x$"; return re.search(p, "x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_unpacking_targets_carry_no_values(self) -> None:
        """Known limit (item 7): Tuple or list unpacking targets carry no values."""
        source = 'import re; p, n = re.compile("x$"), 0; re.match(p, "x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_attribute_owner_uses_variable_name(self) -> None:
        """Known limit (item 8): Variable aliases leave attribute owners unchanged."""
        source = 'import re\nclass C: pass\na = C(); b = a; a.p = re.compile("x$"); b.p.search("x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_safe_attribute_write_does_not_clear_flagged_write(self) -> None:
        """Known limit (item 9): Safe attribute writes leave earlier flagged writes in place."""
        source = 'import re\nclass C: pass\na = C(); a.p = re.compile("x$"); a.p = re.compile("x"); a.p.search("x")'
        self.assertEqual(findings(source, "limit.py"), [f"limit.py:3: {FINDING_MESSAGE}"])

    def test_unresolved_fstring_in_name_is_unchecked(self) -> None:
        """Known limit: Unresolved f-strings held in names are unchecked."""
        source = 'import re; prefix = str("x"); p = f"{prefix}$"; re.search(p, "x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_callable_alias_is_unchecked(self) -> None:
        """Known limit: Assigning re.search to a name leaves calls through that alias unchecked."""
        source = 'import re; search = re.search; search("x$", "x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])

    def test_string_alias_is_unchecked(self) -> None:
        """Known limit: String literals are unresolved through assignments from another name."""
        source = 'import re; p = "x$"; q = p; re.search(q, "x\\n")'
        self.assertEqual(findings(source, "limit.py"), [])


class BoundaryTests(unittest.TestCase):
    """Minimal patterns, whole-AST re-binding, file size cap and flag node cap boundaries."""

    def test_bare_dollar_is_flagged_and_empty_pattern_is_clean(self) -> None:
        """re.match(r'$', s) is flagged on its line while re.match(r'', s) is clean."""
        source = 'import re\nre.match(r"$", s)\nre.match(r"", s)\n'
        self.assertEqual(findings(source, "edge.py"), [f"edge.py:2: {FINDING_MESSAGE}"])

    def test_rebound_compiled_name_still_flags_dollar_binding_use(self) -> None:
        """Finding 8: the '$' binding reaches the first call only."""
        source = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "P.match(s)\n"
            'P = re.compile(r"^a\\Z")\n'
            "P.match(s)\n"
        )
        expected = [f"edge.py:3: {FINDING_MESSAGE}"]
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

    def test_self_module_at_max_file_bytes_plus_one_is_rejected(self) -> None:
        """The self scan caps its read and rejects a module one byte over its cap."""
        stream = io.BytesIO(b"#" * (MAX_FILE_BYTES + 1))
        read = stream.read

        def bounded_read(size: int = -1) -> bytes:
            if not 0 <= size <= MAX_FILE_BYTES + 1:
                raise AssertionError(f"self scan requested an invalid read size: {size}")
            return read(size)

        with mock.patch.object(stream, "read", side_effect=bounded_read):
            with mock.patch.object(os, "fdopen", return_value=stream):
                with self.assertRaisesRegex(AssertionError, rf"exceeds {MAX_FILE_BYTES} bytes"):
                    PositiveTests().test_non_constant_pattern_and_self_module_are_clean()

    def _assert_fifo_is_refused(self, base: pathlib.Path, name: str) -> None:
        """Scan one path with open stubbed so a blocking-open regression fails, not hangs."""
        open_stub = mock.Mock(return_value=io.BytesIO())
        with mock.patch.dict(globals(), {"open": open_stub}), mock.patch.object(pathlib.Path, "open", open_stub):
            self.assertEqual(scan_paths(base, [name]), ([f"{name}: ValueError: not a regular file"], []))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is unavailable")
    def test_scan_refuses_fifo_without_writer(self) -> None:
        """A tracked FIFO with no writer is refused as not a regular file."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            os.mkfifo(base / "pipe.py")
            self._assert_fifo_is_refused(base, "pipe.py")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is unavailable")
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

    def test_scan_deadline_is_shared_and_names_first_unscanned_path(self) -> None:
        """One deadline covers all paths; the first path past it is named and the scan stops."""
        elapsed_times = [0, 0, SCAN_PATH_TIMEOUT]
        read_file = mock.Mock(return_value=b"")
        with mock.patch.object(time, "monotonic", side_effect=elapsed_times):
            with mock.patch.dict(globals(), {"read_regular_file": read_file}):
                hits, skipped = scan_paths(ROOT, ["first.py", "second.py", "third.py"])
        read_file.assert_called_once_with(ROOT / "first.py", MAX_FILE_BYTES)
        self.assertEqual(hits, ["second.py: scan deadline exceeded"])
        self.assertEqual(skipped, [])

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
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, data)):
            with mock.patch.object(subprocess, "Popen") as popen:
                process = popen.return_value.__enter__.return_value
                process.stdout = stream
                process.wait.return_value = 0
                process.poll.return_value = 0
                with self.assertRaisesRegex(ValueError, "10001 tracked Python files exceed bound 10000"):
                    tracked_python_paths()
                self.assertEqual(stream.tell(), len(at_cap) + 1)
                process.stdout = io.BytesIO(at_cap)
                self.assertEqual(len(tracked_python_paths()), MAX_TRACKED_FILES)

    def test_comprehension_target_stops_outward_scope_walk(self) -> None:
        """Finding 7: an unknown comprehension target does not inherit the module binding."""
        source = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def run(items, s):\n"
            "    return [P.match(s) for P in items]\n"
        )
        self.assertEqual(findings(source, "edge.py"), [])
        enclosing_iter = (
            'import re\nP = re.compile("x$")\n'
            '[P.match("y") for P in (P.match("x"),)]\n'
        )
        self.assertEqual(findings(enclosing_iter, "edge.py"), [f"edge.py:3: {FINDING_MESSAGE}"])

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
                self.assertGreaterEqual(work["visits"], n)
                self.assertLessEqual(work["visits"], 2 * n)


class OracleTests(unittest.TestCase):
    """Verify the Python re '$' vs fullmatch / '\\Z' premise on the running interpreter."""

    def test_dollar_matches_before_trailing_newline_while_fullmatch_and_z_do_not(self) -> None:
        """Finding 10 weak oracle: the runtime witness also has to produce a lint finding."""
        dollar_anchored = r"^a$"
        self.assertIsNotNone(self.runtime_match(dollar_anchored, "a\n"))
        self.assertIsNone(re.fullmatch(r"a", "a\n"))
        self.assertIsNone(re.match(r"a\Z", "a\n"))
        source = f'import re\nre.match({dollar_anchored!r}, "a\\n")\n'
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
        if compile_first:
            return re.compile(pattern, flags).match(sample)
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
            (r"(?x)^a  # ends with $", "0", 0, "a", True),
            ("(?x)^a\\# (?m:\n$)", "0", 0, "a# ", True),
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
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.today = datetime.date(2026, 12, 2)
        self.entry = ScanException(
            path=".config/agent/hooks/block_evasion.py",
            rule="regex-dollar-anchor",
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
        other_path = f"{self.entry.path}:other.py"
        other_hits = findings(self.flagged_source, other_path)
        self.assertEqual(other_hits, [f"{other_path}:{line}: {FINDING_MESSAGE}" for line in (2, 3)])
        hits = self.listed_hits + other_hits
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), other_hits)

    def test_syntax_error_on_exact_path_is_not_exempted(self) -> None:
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
        hits, skipped = scan_paths(self.root, [self.entry.path])
        self.assertEqual(skipped, [])
        self.assertEqual(hits, self.listed_hits)
        self.assertEqual(apply_scan_exceptions(hits, (self.entry,), self.today), [])

    def test_exception_expired_yesterday_fails(self) -> None:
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
        self.exempted_file.write_text('import re\nre.search(r"^x$", s)\nre.fullmatch(r"y", s)\n', encoding="utf-8")
        hits, skipped = scan_paths(self.root, [self.entry.path])
        self.assertEqual(skipped, [])
        self.assertEqual(hits, self.listed_hits[:1])
        with self.assertRaises(AssertionError) as ctx:
            apply_scan_exceptions(hits, (self.entry,), self.today)
        self.assertEqual(
            str(ctx.exception), f"{self.entry.path} ({self.entry.rule}): unused exception sites: {self.listed_hits[1]}"
        )


class RepoTests(unittest.TestCase):
    """Git-tracked Python files satisfy the '$' anchor rule with declared exceptions."""

    def test_tracked_python_files_have_no_unanchored_dollar_match_or_search(self) -> None:
        """All tracked '*.py' files fit within MAX_FILE_BYTES and produce no unexempted findings."""
        self.maxDiff = None
        assert_scan_clean(
            self, ROOT, tracked_python_paths(), MAX_FILE_BYTES, exceptions=TRACKED_SCAN_EXCEPTIONS
        )


if __name__ == "__main__":
    unittest.main()

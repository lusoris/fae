# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint test refusing unescaped trailing '$' in non-MULTILINE match and search regexes.

Rule: do not pass a regex ending in an unescaped '$' (including right before closing ')',
closed '(?#...)' comments, or re.VERBOSE whitespace and '#...\n' comments) to re.match,
re.search, or a compiled pattern's .match/.search unless MULTILINE is enabled; use fullmatch
without '$', or anchor with '\Z'. Both str and bytes patterns (decoded as latin-1, 1 byte per
code point; Python stdlib re documentation) and f-string patterns are checked.

Imports: module names are 're' plus every alias from 'import re as X'; function names per API
are collected from 'from re import match|search|compile [as X]' (level == 0). Bare flag names
count only when resolved (Python Language Reference, Execution model, 'Resolution of names')
to a single module-scope 'from re import <FLAG> [as <name>]' binding; 'from re import *' binds
no known flag names (fail closed).

Inline flags, comments and flags argument: a bounded linear scan over the pattern tracks '\'
escapes, '[...]' character classes (']' is literal right after '[' or '[^'), '(?#...)' comment
groups, global '(?<letters>)' groups, scoped '(?aiLmsux-imsx:...)' groups, and active
re.VERBOSE ('x') whitespace and '#...\n' comments (Python stdlib re documentation, 'Regular
Expression Syntax' and re.VERBOSE). Candidate '$' tokens inside '[...]', '(?#...)', or verbose
comments are not anchors; trailing ')', closed '(?#...)', and active verbose trivia after '$'
preserve the '$' anchor state. Flags expressions evaluate int constants (not bool),
<re_mod>.<NAME> and resolved bare imported flag names under |, &, ^, + and unary ~, up to
MAX_FLAG_NODES ast.expr nodes. Unknown flag expressions fail closed.

f-string patterns: resolved in one bounded source-order pass (no recursion, capped at
MAX_FSTRING_CHARS = 65536) when every interpolation is a plain '{NAME}' resolving to a unique
module-scope str or resolved-f-string plain assignment, then scanned like str constants. Any
unresolved f-string whose final part is a literal ending in unescaped '$' (after trailing ')')
is reported regardless of inline groups or flags, as interpolations may hold any construct.

Compiled-pattern binding model (Python Language Reference, Execution model, 'Resolution of names'):
- Scopes are module, FunctionDef/AsyncFunctionDef/Lambda (function), ClassDef (class), and
  ListComp/SetComp/GeneratorExp/DictComp (comprehension).
- Flagged Name bindings come from Assign, AnnAssign (with value), or NamedExpr whose value is a
  flagged compile call or an alias resolving to flagged. Aliases are indexed by watched bindings
  and propagated via a bounded work queue in O(seeds + aliases) steps.
- Tracked files are decoded via importlib.util.decode_source (PEP 263 encoding declarations and
  UTF-8 BOM; Python Language Reference, Lexical analysis, 'Encoding declarations'); decode or
  parse errors produce findings naming the path and error rather than crashing or skipping.

Oracle (Python stdlib re documentation): '$' matches the end of the string OR just before
the newline at the end of the string in default single-line mode, so re.match(r"^a$", "a\n")
matches, whereas re.fullmatch(r"a", "a\n") and re.match(r"a\Z", "a\n") return None.
"""

from __future__ import annotations

import ast
import collections
import dataclasses
import importlib.util
import pathlib
import re
import subprocess
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRACKED_FILES = 10_000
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

FlagEvent = tuple[tuple[int, str] | None, str | None]


@dataclasses.dataclass(frozen=True)
class ReImports:
    """Module-wide re aliases, API function aliases, and unique module-scope imported flags."""

    module_names: set[str]
    func_names: dict[str, set[str]]
    flag_values: dict[str, int] = dataclasses.field(default_factory=dict)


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
    flagged: set[str] = dataclasses.field(default_factory=set)


@dataclasses.dataclass
class ModuleIndex:
    """Facts gathered in one bounded iterative pass over a parsed Python module."""

    imports: ReImports
    scopes: list[ScopeInfo]
    assign_pairs: list[tuple[int, ast.expr, ast.expr]]
    calls: list[tuple[int, ast.Call]]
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

    aliases: list[tuple[int, ast.expr, ast.expr]] = dataclasses.field(default_factory=list)
    by_name: dict[tuple[int, str], list[int]] = dataclasses.field(default_factory=dict)
    by_attr: dict[str, list[int]] = dataclasses.field(default_factory=dict)
    queue: collections.deque[FlagEvent] = dataclasses.field(default_factory=collections.deque)
    seed_count: int = 0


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
    """Resolve a nonlocal identifier to its nearest enclosing function scope."""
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
    stop_on_comprehension: bool,
    saw_nonlocal: bool,
) -> tuple[bool, int | None, bool]:
    """Inspect one active scope during name lookup; return (done, resolved_scope, saw_nonlocal)."""
    if cur == 0 or name in scope.globals:
        return True, (None if saw_nonlocal else 0), saw_nonlocal
    if scope.kind != "comprehension" or stop_on_comprehension:
        if name in scope.flagged or name in scope.definite:
            return True, cur, saw_nonlocal
    return False, None, (saw_nonlocal or name in scope.nonlocals)


def resolve_binding_scope(
    name: str,
    start_scope: int,
    scopes: list[ScopeInfo],
    *,
    stop_on_comprehension: bool = True,
) -> int | None:
    """Resolve name outward from start_scope per Python's execution model ('Resolution of names')."""
    saw_nonlocal = False
    cur: int | None = start_scope
    for _ in range(len(scopes) + 1):  # HISS-02: bounded by scope count + 1.
        if cur is None:
            return None
        scope = scopes[cur]
        if cur == start_scope or scope.kind != "class":
            done, resolved, saw_nonlocal = check_scope_binding(
                name, cur, scope, stop_on_comprehension, saw_nonlocal
            )
            if done:
                return resolved
        cur = scope.parent
    return None


def resolves_to_module_scope(name: str, start_scope: int, scopes: list[ScopeInfo]) -> bool:
    """Return True when bare identifier name in start_scope resolves to module scope."""
    return resolve_binding_scope(name, start_scope, scopes, stop_on_comprehension=True) == 0


def resolve_name_flagged(name: str, start_scope: int, scopes: list[ScopeInfo]) -> bool:
    """Walk outward from start_scope (skipping outer class scopes) to resolve whether name is flagged."""
    resolved = resolve_binding_scope(name, start_scope, scopes, stop_on_comprehension=False)
    return resolved is not None and name in scopes[resolved].flagged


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
    imports: ReImports,
    use_scope: int,
    scopes: list[ScopeInfo],
) -> bool:
    """Evaluate one post-order ast.expr node onto stack; return False when unknown.

    A bare ast.Name counts as a flag only when it resolves (Python Language Reference,
    Execution model, 'Resolution of names') to a single module-scope 'from re import <FLAG>
    [as <name>]' binding; 'from re import *' binds no known flag names (fail closed).
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, int) and not isinstance(node.value, bool):
            stack.append(int(node.value))
            return True
        return False
    if isinstance(node, ast.Name):
        if node.id in imports.flag_values and resolves_to_module_scope(node.id, use_scope, scopes):
            stack.append(imports.flag_values[node.id])
            return True
        if node.id in imports.module_names:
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


def eval_flag_expr(
    flags: ast.expr,
    imports: ReImports,
    use_scope: int = 0,
    scopes: list[ScopeInfo] | None = None,
) -> int | None:
    """Evaluate flags to an int via a bounded post-order stack, or None if unknown."""
    nodes = flag_expr_nodes(flags)
    if len(nodes) > MAX_FLAG_NODES:
        return None
    active_scopes = scopes if scopes is not None else [ScopeInfo(kind="module", parent=None)]
    re_module = object()
    stack: list[object] = []
    for node in nodes:
        if not eval_flag_step(node, stack, re_module, imports, use_scope, active_scopes):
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
        newline = pattern.find("\n", state.pos + 1)
        state.pos = end if newline < 0 else newline + 1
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
    flag_bits = eval_flag_expr(flags_arg, index.imports, use_scope, index.scopes)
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


def record_re_import(
    node: ast.AST,
    scope_id: int,
    module_names: set[str],
    func_names: dict[str, set[str]],
    flag_candidates: dict[str, int],
) -> None:
    """Collect 'import re [as X]', API imports, and module-scope 'from re import <FLAG>' bindings."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name == "re":
                module_names.add(alias.asname or alias.name)
    elif isinstance(node, ast.ImportFrom) and node.module == "re" and node.level == 0:
        members = re.RegexFlag.__members__
        for alias in node.names:
            bound = alias.asname or alias.name
            if alias.name in func_names:
                func_names[alias.name].add(bound)
            if scope_id == 0 and alias.name in members:
                flag_candidates[bound] = int(re.RegexFlag[alias.name])


def is_re_call(func: ast.expr, apis: tuple[str, ...], imports: ReImports) -> bool:
    """Return True when func is <re_module>.<api> or an imported function alias for apis."""
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id in imports.module_names and func.attr in apis
    if isinstance(func, ast.Name):
        return any(func.id in imports.func_names[api] for api in apis)
    return False


def is_dollar_regex_call(
    call: ast.Call, flags_index: int, use_scope: int, index: ModuleIndex
) -> bool:
    """Return True when call's str, bytes or f-string pattern ends in '$' without MULTILINE.

    Bytes patterns are decoded with latin-1 (one character per byte, leaving ASCII regex syntax
    unchanged; Python stdlib re documentation). Resolved f-strings are scanned like str
    constants; unresolved f-strings fail closed when their final literal ends in unescaped '$'
    (no flag or inline group can exempt them, because an interpolation may hold any construct).
    """
    pattern_arg = extract_arg(call, 0, "pattern")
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
    """Return child AST nodes of a function or lambda evaluated in its enclosing scope."""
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
    """Open a comprehension scope; evaluate generators[0].iter in enclosing scope_id."""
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
    node: ast.AST, scope_id: int, scopes: list[ScopeInfo]
) -> tuple[list[tuple[int, ast.AST]], bool]:
    """Open a function, class or comprehension scope when node requires one."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        if not isinstance(node, ast.Lambda):
            record_scope_names(scopes[scope_id], (node.name,))
        child_id = len(scopes)
        child_scope = ScopeInfo(kind="function", parent=scope_id)
        record_scope_names(child_scope, all_param_names(node.args))
        record_scope_names(child_scope, type_param_names(node))
        scopes.append(child_scope)
        queued = [(scope_id, item) for item in function_outer_nodes(node)]
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        queued.extend((child_id, item) for item in body)
        return queued, True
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
        scopes.append(ScopeInfo(kind="class", parent=parent_for_class))
        queued = [(scope_id, item) for item in node.decorator_list]
        outer_rest = (*getattr(node, "type_params", ()), *node.bases, *node.keywords)
        queued.extend((parent_for_class, item) for item in outer_rest)
        queued.extend((child_id, item) for item in node.body)
        return queued, True
    if isinstance(node, COMPREHENSION_TYPES):
        return enter_comprehension_scope(node, scope_id, scopes), True
    return [], False


def record_import_definite(node: ast.Import | ast.ImportFrom, scope: ScopeInfo) -> None:
    """Record local identifier bindings introduced by Import or ImportFrom in scope."""
    for alias in node.names:
        if alias.name != "*":
            record_scope_names(scope, (alias.asname or alias.name.partition(".")[0],))


def maybe_record_module_str_assign(
    scope_id: int,
    target: ast.expr,
    value: ast.expr,
    module_str_assigns: list[tuple[str, ast.Constant | ast.JoinedStr]],
) -> None:
    """Record a module-scope plain Name assignment of a Constant or JoinedStr in source order."""
    if (
        scope_id == 0
        and isinstance(target, ast.Name)
        and isinstance(value, (ast.Constant, ast.JoinedStr))
    ):
        module_str_assigns.append((target.id, value))


def record_assignment_node(
    node: ast.AST,
    scope_id: int,
    scopes: list[ScopeInfo],
    assign_pairs: list[tuple[int, ast.expr, ast.expr]],
    module_str_assigns: list[tuple[str, ast.Constant | ast.JoinedStr]],
) -> bool:
    """Record definite, candidate-flagged and module-str bindings for assignment AST nodes."""
    if isinstance(node, ast.Assign):
        for target in node.targets:
            record_scope_names(scopes[scope_id], extract_target_names(target))
            if isinstance(target, (ast.Name, ast.Attribute)):
                assign_pairs.append((scope_id, target, node.value))
            maybe_record_module_str_assign(scope_id, target, node.value, module_str_assigns)
        return True
    if isinstance(node, ast.AnnAssign):
        record_scope_names(scopes[scope_id], extract_target_names(node.target))
        if node.value is not None and isinstance(node.target, (ast.Name, ast.Attribute)):
            assign_pairs.append((scope_id, node.target, node.value))
        return True
    if isinstance(node, ast.NamedExpr):
        bind_scope = non_comprehension_scope(scopes, scope_id)
        record_scope_names(scopes[bind_scope], extract_target_names(node.target))
        if isinstance(node.target, ast.Name):
            assign_pairs.append((scope_id, node.target, node.value))
        return True
    if isinstance(node, ast.AugAssign):
        record_scope_names(scopes[scope_id], extract_target_names(node.target))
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
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        record_import_definite(node, scope)
    elif isinstance(node, ast.ExceptHandler) and node.name is not None:
        record_scope_names(scope, (node.name,))
    elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name is not None:
        record_scope_names(scope, (node.name,))
    elif isinstance(node, ast.MatchMapping) and node.rest is not None:
        record_scope_names(scope, (node.rest,))
    elif TYPE_ALIAS_NODE and isinstance(node, TYPE_ALIAS_NODE):
        record_scope_names(scope, extract_target_names(node.name))


def compute_module_binding_counts(scopes: list[ScopeInfo]) -> dict[str, int]:
    """Count total binding sites targeting module scope (direct or via 'global' in inner scopes)."""
    counts = dict(scopes[0].raw_counts)
    for scope in scopes[1:]:
        for name in scope.globals:
            extra = scope.raw_counts.get(name, 0)
            if extra:
                counts[name] = counts.get(name, 0) + extra
    return counts


def resolve_module_strings(
    module_str_assigns: list[tuple[str, ast.Constant | ast.JoinedStr]],
    module_binding_counts: dict[str, int],
    scopes: list[ScopeInfo],
) -> dict[str, str]:
    """Resolve single-binding module-scope str/f-string plain assignments in one source-order pass."""
    resolved: dict[str, str] = {}
    for name, rhs in module_str_assigns:  # HISS-02: bounded by AST node count <= MAX_AST_NODES.
        if module_binding_counts.get(name, 0) != 1:
            continue
        if isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
            if len(rhs.value) <= MAX_FSTRING_CHARS:
                resolved[name] = rhs.value
        elif isinstance(rhs, ast.JoinedStr):
            text = resolve_joined_str(rhs, 0, scopes, resolved)
            if text is not None:
                resolved[name] = text
    return resolved


def build_module_index(tree: ast.AST, path: str) -> ModuleIndex:
    """Walk tree iteratively in one bounded pass to collect imports, scopes, assignments and calls."""
    module_names = {"re"}
    func_names: dict[str, set[str]] = {"match": set(), "search": set(), "compile": set()}
    flag_candidates: dict[str, int] = {}
    scopes = [ScopeInfo(kind="module", parent=None)]
    assign_pairs: list[tuple[int, ast.expr, ast.expr]] = []
    module_str_assigns: list[tuple[str, ast.Constant | ast.JoinedStr]] = []
    calls: list[tuple[int, ast.Call]] = []
    stack: list[tuple[int, ast.AST]] = [(0, tree)]
    for _ in range(MAX_AST_NODES):  # HISS-02: bounded iterative AST traversal.
        if not stack:
            break
        scope_id, node = stack.pop()
        queued, entered = enter_child_scope(node, scope_id, scopes)
        if entered:
            stack.extend(reversed(queued))
            continue
        record_re_import(node, scope_id, module_names, func_names, flag_candidates)
        if not record_assignment_node(node, scope_id, scopes, assign_pairs, module_str_assigns):
            record_other_binding(node, scopes[scope_id])
        if isinstance(node, ast.Call):
            calls.append((scope_id, node))
        children = list(ast.iter_child_nodes(node))
        stack.extend((scope_id, child) for child in reversed(children))
    if stack:
        raise ValueError(f"{path}: AST exceeds {MAX_AST_NODES} nodes")
    for scope in scopes:
        scope.definite = scope.raw_definite - scope.globals - scope.nonlocals
    module_counts = compute_module_binding_counts(scopes)
    flag_values = {
        name: value for name, value in flag_candidates.items() if module_counts.get(name, 0) == 1
    }
    imports = ReImports(module_names=module_names, func_names=func_names, flag_values=flag_values)
    module_strs = resolve_module_strings(module_str_assigns, module_counts, scopes)
    return ModuleIndex(
        imports=imports,
        scopes=scopes,
        assign_pairs=assign_pairs,
        calls=calls,
        module_strs=module_strs,
    )


def is_attribute_chain(expr: ast.expr) -> bool:
    """Return True when expr is one or more Attribute accesses rooted at a Name."""
    if not isinstance(expr, ast.Attribute):
        return False
    cur: ast.expr = expr.value
    for _ in range(MAX_WALK_NODES):  # HISS-02: bounded attribute chain walk.
        if isinstance(cur, ast.Name):
            return True
        if not isinstance(cur, ast.Attribute):
            return False
        cur = cur.value
    return False


def unwrap_named_expr(expr: ast.expr) -> ast.expr:
    """Strip outer NamedExpr nodes to reach the underlying assigned value expression."""
    cur = expr
    for _ in range(MAX_WALK_NODES):  # HISS-02: bounded NamedExpr unwrap.
        if not isinstance(cur, ast.NamedExpr):
            return cur
        cur = cur.value
    return cur


def mark_flagged_target(
    target: ast.expr, eval_scope: int, scopes: list[ScopeInfo], flagged_attrs: set[str]
) -> FlagEvent | None:
    """Mark a Name or Attribute target as flagged; return newly added keys or None."""
    name_key: tuple[int, str] | None = None
    attr_key: str | None = None
    if isinstance(target, ast.Name):
        dest = target_scope(scopes, eval_scope, target.id)
        if target.id not in scopes[dest].flagged:
            scopes[dest].flagged.add(target.id)
            name_key = (dest, target.id)
        if scopes[dest].kind == "class" and target.id not in flagged_attrs:
            flagged_attrs.add(target.id)
            attr_key = target.id
    elif isinstance(target, ast.Attribute) and target.attr not in flagged_attrs:
        flagged_attrs.add(target.attr)
        attr_key = target.attr
    if name_key is None and attr_key is None:
        return None
    return name_key, attr_key


def is_flagged_alias_value(
    value: ast.expr, eval_scope: int, scopes: list[ScopeInfo], flagged_attrs: set[str]
) -> bool:
    """Return True when an alias RHS (Name or attribute chain) resolves to flagged."""
    if isinstance(value, ast.Name):
        return resolve_name_flagged(value.id, eval_scope, scopes)
    if is_attribute_chain(value) and isinstance(value, ast.Attribute):
        return value.attr in flagged_attrs
    return False


def alias_name_watch_scopes(
    name: str, eval_scope: int, scopes: list[ScopeInfo]
) -> list[tuple[int, str]]:
    """Return (scope_id, name) keys whose .flagged set can make resolve_name_flagged True."""
    if name in scopes[eval_scope].globals:
        return [(0, name)]
    keys: list[tuple[int, str]] = []
    cur: int | None = eval_scope
    for _ in range(len(scopes) + 1):  # HISS-02: bounded by scope count + 1.
        if cur is None:
            break
        scope = scopes[cur]
        if cur == eval_scope or scope.kind != "class":
            keys.append((cur, name))
            if scope.kind != "comprehension" and name in scope.definite:
                break
            if name in scope.globals:
                keys.append((0, name))
                break
        cur = scope.parent
    return keys


def index_alias_entry(
    graph: AliasGraph, eval_scope: int, target: ast.expr, value: ast.expr, scopes: list[ScopeInfo]
) -> None:
    """Register one alias assignment in graph indexed by the name or attr keys it references."""
    alias_id = len(graph.aliases)
    graph.aliases.append((eval_scope, target, value))
    if isinstance(value, ast.Name):
        for key in alias_name_watch_scopes(value.id, eval_scope, scopes):
            graph.by_name.setdefault(key, []).append(alias_id)
    elif is_attribute_chain(value) and isinstance(value, ast.Attribute):
        graph.by_attr.setdefault(value.attr, []).append(alias_id)


def drain_alias_queue(
    graph: AliasGraph, scopes: list[ScopeInfo], flagged_attrs: set[str]
) -> None:
    """Drain graph.queue, flagging each dependent alias at most once."""
    fired = [False] * len(graph.aliases)
    # HISS-02: each seed and each alias enqueues at most one event.
    for _ in range(graph.seed_count + len(graph.aliases)):
        if not graph.queue:
            break
        name_key, attr_key = graph.queue.popleft()
        candidates: list[int] = []
        if name_key is not None:
            candidates.extend(graph.by_name.get(name_key, ()))
        if attr_key is not None:
            candidates.extend(graph.by_attr.get(attr_key, ()))
        for alias_id in candidates:
            if fired[alias_id]:
                continue
            eval_scope, target, value = graph.aliases[alias_id]
            if is_flagged_alias_value(value, eval_scope, scopes, flagged_attrs):
                fired[alias_id] = True
                event = mark_flagged_target(target, eval_scope, scopes, flagged_attrs)
                if event is not None:
                    graph.queue.append(event)


def propagate_flagged_bindings(index: ModuleIndex) -> set[str]:
    """Seed flagged compile bindings and propagate aliases via a bounded work queue."""
    flagged_attrs: set[str] = set()
    graph = AliasGraph()
    for eval_scope, target, raw_value in index.assign_pairs:
        value = unwrap_named_expr(raw_value)
        if (
            isinstance(value, ast.Call)
            and is_re_call(value.func, ("compile",), index.imports)
            and is_dollar_regex_call(value, 1, eval_scope, index)
        ):
            event = mark_flagged_target(target, eval_scope, index.scopes, flagged_attrs)
            if event is not None:
                graph.queue.append(event)
                graph.seed_count += 1
        elif isinstance(value, ast.Name) or is_attribute_chain(value):
            index_alias_entry(graph, eval_scope, target, value, index.scopes)
    drain_alias_queue(graph, index.scopes, flagged_attrs)
    return flagged_attrs


def is_flagged_receiver(
    receiver: ast.expr, call_scope: int, scopes: list[ScopeInfo], flagged_attrs: set[str]
) -> bool:
    """Return True when a .match/.search receiver Name or Attribute resolves to flagged."""
    if isinstance(receiver, ast.NamedExpr):
        receiver = receiver.target
    if isinstance(receiver, ast.Name):
        return resolve_name_flagged(receiver.id, call_scope, scopes)
    if isinstance(receiver, ast.Attribute):
        return receiver.attr in flagged_attrs
    return False


def is_inline_compiled_dollar_call(call: ast.Call, call_scope: int, index: ModuleIndex) -> bool:
    """Return True when call invokes .match/.search on an inline '$'-ending compile call."""
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr in CHECKED_METHODS
        and isinstance(call.func.value, ast.Call)
        and is_re_call(call.func.value.func, ("compile",), index.imports)
        and is_dollar_regex_call(call.func.value, 1, call_scope, index)
    )


def is_flagged_call(
    call: ast.Call, call_scope: int, index: ModuleIndex, flagged_attrs: set[str]
) -> bool:
    """Return True when call is a flagged direct, bound, attribute, or inline match/search call."""
    if is_re_call(call.func, CHECKED_METHODS, index.imports) and is_dollar_regex_call(
        call, 2, call_scope, index
    ):
        return True
    if isinstance(call.func, ast.Attribute) and call.func.attr in CHECKED_METHODS:
        if is_flagged_receiver(call.func.value, call_scope, index.scopes, flagged_attrs):
            return True
    return is_inline_compiled_dollar_call(call, call_scope, index)


def findings(source: str, path: str) -> list[str]:
    """Return formatted lint findings for '$'-anchored match/search calls in source."""
    tree = ast.parse(source, filename=path)
    index = build_module_index(tree, path)
    flagged_attrs = propagate_flagged_bindings(index)
    hits = [
        (call.lineno, call.col_offset, f"{path}:{call.lineno}: {FINDING_MESSAGE}")
        for call_scope, call in index.calls
        if is_flagged_call(call, call_scope, index, flagged_attrs)
    ]
    hits.sort()
    return [text for _, _, text in hits]


def decode_python_source(raw: bytes) -> str:
    """Decode Python source bytes per PEP 263 encoding declarations and UTF-8 BOM rules.

    Uses importlib.util.decode_source (Python stdlib importlib.util documentation;
    Python Language Reference, Lexical analysis, 'Encoding declarations').
    """
    return importlib.util.decode_source(raw)


def tracked_python_paths() -> list[str]:
    """Return sorted git-tracked '*.py' relative paths under ROOT."""
    completed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        cwd=ROOT,
        capture_output=True,
        timeout=30,
        check=True,
    )
    paths = sorted(entry for entry in completed.stdout.decode("utf-8").split("\0") if entry)
    if len(paths) > MAX_TRACKED_FILES:
        raise ValueError(f"{len(paths)} tracked Python files exceed bound {MAX_TRACKED_FILES}")
    return paths


def scan_paths(
    root: pathlib.Path, rel_paths: list[str], max_bytes: int = MAX_FILE_BYTES
) -> tuple[list[str], list[str]]:
    """Scan relative paths under root up to max_bytes each; return (findings, skip_reasons).

    Decodes each file via decode_python_source (importlib.util.decode_source; PEP 263 and BOM).
    Any decode or parse failure is recorded as a finding naming rel_path and the error.
    """
    all_findings: list[str] = []
    skipped: list[str] = []
    for rel_path in rel_paths:
        with (root / rel_path).open("rb") as handle:
            raw = handle.read(max_bytes + 1)
        if len(raw) > max_bytes:
            skipped.append(f"{rel_path}: skipped (exceeds {max_bytes} bytes)")
            continue
        try:
            source = decode_python_source(raw)
            file_findings = findings(source, rel_path)
        except (LookupError, RecursionError, SyntaxError, ValueError) as exc:
            all_findings.append(f"{rel_path}: {type(exc).__name__}: {exc}")
            continue
        all_findings.extend(file_findings)
    return all_findings, skipped


def assert_scan_clean(
    testcase: unittest.TestCase,
    root: pathlib.Path,
    paths: list[str],
    max_bytes: int = MAX_FILE_BYTES,
) -> None:
    """Assert that scanning paths under root produces neither skipped oversized files nor findings."""
    all_findings, skipped = scan_paths(root, paths, max_bytes)
    testcase.assertEqual(skipped, [], "; ".join(skipped))
    testcase.assertEqual(all_findings, [])


class NegativeTests(unittest.TestCase):
    """Calls that combine trailing '$' with match or search without MULTILINE are flagged."""

    def test_direct_re_match_with_dollar_is_flagged(self) -> None:
        """re.match(r'^a$', s) produces a finding on its call line."""
        source = 'import re\nre.match(r"^a$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_direct_re_search_with_dollar_is_flagged(self) -> None:
        """re.search('b$', s) produces a finding on its call line."""
        source = 'import re\nre.search("b$", s)\n'
        self.assertEqual(findings(source, "sample.py"), [f"sample.py:2: {FINDING_MESSAGE}"])

    def test_compiled_match_and_search_are_flagged(self) -> None:
        """P = re.compile(r'^a$') flags both P.match(s) and P.search(s) via pass 1."""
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
        """'global'/'nonlocal' flag target scopes and prevent safe rebinds from shadowing."""
        global_src = (
            "import re\n"
            "def setup():\n"
            "    global P\n"
            '    P = re.compile(r"^a$")\n'
            "P.match(s)\n"
        )
        self.assertEqual(findings(global_src, "x.py"), [f"x.py:5: {FINDING_MESSAGE}"])
        global_no_shadow = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def reset_and_use(s):\n"
            "    global P\n"
            '    P = re.compile(r"^a\\Z")\n'
            "    return P.match(s)\n"
        )
        self.assertEqual(findings(global_no_shadow, "x.py"), [f"x.py:6: {FINDING_MESSAGE}"])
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
        """Class-body PATTERN flags self.PATTERN and Cls.PATTERN; obj.a.b = ... flags x.b.match."""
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
        )
        expected = [
            f"x.py:5: {FINDING_MESSAGE}",
            f"x.py:7: {FINDING_MESSAGE}",
            f"x.py:10: {FINDING_MESSAGE}",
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
    """fullmatch, '\\Z', MULTILINE patterns, escaped '\\$' and dynamic patterns pass."""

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
        own_source = pathlib.Path(__file__).read_text(encoding="utf-8")
        self.assertEqual(findings(own_source, "tests/test_regex_anchor_lint.py"), [])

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


class BoundaryTests(unittest.TestCase):
    """Minimal patterns, whole-AST re-binding, file size cap and flag node cap boundaries."""

    def test_bare_dollar_is_flagged_and_empty_pattern_is_clean(self) -> None:
        """re.match(r'$', s) is flagged on its line while re.match(r'', s) is clean."""
        source = 'import re\nre.match(r"$", s)\nre.match(r"", s)\n'
        self.assertEqual(findings(source, "edge.py"), [f"edge.py:2: {FINDING_MESSAGE}"])

    def test_rebound_compiled_name_still_flags_dollar_binding_use(self) -> None:
        """Pass 1 is flow-insensitive across the AST: a '$' binding flags all .match/.search uses of that name."""
        source = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "P.match(s)\n"
            'P = re.compile(r"^a\\Z")\n'
            "P.match(s)\n"
        )
        expected = [f"edge.py:3: {FINDING_MESSAGE}", f"edge.py:5: {FINDING_MESSAGE}"]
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

    def test_comprehension_target_does_not_stop_outward_scope_walk(self) -> None:
        """Comprehension target P conservatively does not shadow a module-level flagged P."""
        source = (
            "import re\n"
            'P = re.compile(r"^a$")\n'
            "def run(items, s):\n"
            "    return [P.match(s) for P in items]\n"
        )
        self.assertEqual(findings(source, "edge.py"), [f"edge.py:4: {FINDING_MESSAGE}"])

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
        """Reverse and forward alias chains of n=4000 each report 1 finding in under 1.0 s of CPU time.

        process_time counts only this process's CPU time, so a busy runner that deschedules the
        process cannot fail the bound; the linear queue measured about 0.055 s, the old full sweep 4.0 s."""
        n = 4000
        rev_aliases = "".join(f"a{i} = a{i + 1}\n" for i in range(n))
        rev_src = f'import re\na{n} = re.compile(r"^x$")\n{rev_aliases}def f(t):\n    return a0.match(t)\n'
        t0 = time.process_time()
        rev_hits = findings(rev_src, "rev.py")
        rev_elapsed = time.process_time() - t0
        self.assertEqual(rev_hits, [f"rev.py:{n + 4}: {FINDING_MESSAGE}"])
        self.assertLess(rev_elapsed, 1.0)

        fwd_aliases = "".join(f"a{i + 1} = a{i}\n" for i in range(n))
        fwd_src = f'import re\na0 = re.compile(r"^x$")\n{fwd_aliases}def f(t):\n    return a{n}.match(t)\n'
        t1 = time.process_time()
        fwd_hits = findings(fwd_src, "fwd.py")
        fwd_elapsed = time.process_time() - t1
        self.assertEqual(fwd_hits, [f"fwd.py:{n + 4}: {FINDING_MESSAGE}"])
        self.assertLess(fwd_elapsed, 1.0)


class OracleTests(unittest.TestCase):
    """Verify the Python re '$' vs fullmatch / '\\Z' premise on the running interpreter."""

    def test_dollar_matches_before_trailing_newline_while_fullmatch_and_z_do_not(self) -> None:
        r"""re.match(r'^a$', 'a\n') is truthy; re.fullmatch(r'a', 'a\n') and re.match(r'a\Z', 'a\n') are None."""
        dollar_anchored = r"^a$"
        self.assertIsNotNone(re.match(dollar_anchored, "a\n"))
        self.assertIsNone(re.fullmatch(r"a", "a\n"))
        self.assertIsNone(re.match(r"a\Z", "a\n"))

    def test_cleared_multiline_and_inline_compile_match_before_trailing_newline(self) -> None:
        r"""re.match(r'^x$', 'x\n', flags=re.I & ~re.M) and re.compile(r'^x$').match('x\n') match."""
        dollar_anchored = r"^x$"
        self.assertIsNotNone(re.match(dollar_anchored, "x\n", flags=re.I & ~re.M))
        self.assertIsNotNone(re.compile(dollar_anchored).match("x\n"))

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
        self.assertIsNotNone(re.compile(bytes_pat).match(b"x\n"))
        self.assertIsNone(re.compile(bytes_pat).match(b"x\nb"))


class RepoTests(unittest.TestCase):
    """Every git-tracked Python file in the repository satisfies the '$' anchor rule."""

    def test_tracked_python_files_have_no_unanchored_dollar_match_or_search(self) -> None:
        """All tracked '*.py' files fit within MAX_FILE_BYTES and produce zero findings."""
        self.maxDiff = None
        assert_scan_clean(self, ROOT, tracked_python_paths(), MAX_FILE_BYTES)


if __name__ == "__main__":
    unittest.main()

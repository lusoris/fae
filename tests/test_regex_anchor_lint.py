# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint test refusing unescaped trailing '$' in non-MULTILINE match and search regexes.

Rule: do not pass a regex ending in an unescaped '$' (including right before closing ')')
to re.match, re.search, or a compiled pattern's .match/.search unless MULTILINE is enabled;
use fullmatch without '$', or anchor with '\Z'.

Imports (flow- and scope-insensitive per file): module names are 're' plus every alias from
'import re as X'; function names per API are collected from 'from re import match|search|compile
[as X]' (level == 0). Every collected module name behaves like 're' in calls and flag evaluation.

Inline flags and flags argument: a bounded linear scan up to the trailing '$' tracks '\' escapes,
'[...]' character classes (']' is literal right after '[' or '[^'), '(?#...)' comments, global
'(?<letters>)' groups (Python 3.10 global semantics anywhere; Python 3.11+ refuses non-start global
groups), and scoped '(?aiLmsux-imsx:...)' groups (Python stdlib re documentation, 'Regular
Expression Syntax'). If the active state at '$' sets 'm', the call is exempt; if an enclosing
scoped group removes 'm', the call is reported regardless of the flags argument; otherwise the
flags argument is evaluated to an int over int constants (not bool), <re_mod>.<NAME> and bare
<NAME> members of re.RegexFlag, binary |, &, ^, + and unary ~, up to MAX_FLAG_NODES ast.expr
nodes. Unknown flag expressions are NOT exempt.

Compiled-pattern binding model (Python Language Reference, Execution model, 'Resolution of names'):
- Scopes are the module, FunctionDef/AsyncFunctionDef/Lambda (function scopes), and ClassDef
  (class scope); comprehensions are not scopes.
- Flagged Name bindings come from Assign, AnnAssign (with value), or NamedExpr whose value is a
  '$'-ending non-MULTILINE compile call or an alias (Q = P or Q = <attribute chain>) resolving to
  flagged. Each binding belongs to its innermost enclosing scope unless declared 'global' (module
  scope) or 'nonlocal' (nearest enclosing function scope). Aliases propagate to a fixed point in
  at most len(aliases) + 1 rounds.
- Receiver N in N.match/N.search walks outward from the call's scope, skipping class scopes except
  when the call sits directly in that class body. At each scope, a flagged binding reports a
  finding (flow-insensitive within the scope); otherwise a definite binding (parameter, Name target
  of Assign/AnnAssign/AugAssign/For/AsyncFor/With/AsyncWith/NamedExpr, Import/ImportFrom alias,
  def/class name, or 'except ... as N', when not global/nonlocal there) stops the walk as clean.
  Comprehension targets do not stop the walk.
- Attribute targets of flagged values (self.pattern = ..., obj.a.b = ...) and flagged Name bindings
  in a class body flag the attribute name module-wide; any <expr>.<attr> receiver with a flagged
  attr is reported.
- Model limits: residual false positive when the same attribute name is reused for a safe pattern
  in one file; false negatives when patterns pass through containers, function returns, other
  modules, or importlib/__import__.

Oracle (Python stdlib re documentation): '$' matches the end of the string OR just before
the newline at the end of the string in default single-line mode, so re.match(r"^a$", "a\n")
matches, whereas re.fullmatch(r"a", "a\n") and re.match(r"a\Z", "a\n") return None.
"""

from __future__ import annotations

import ast
import dataclasses
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRACKED_FILES = 10_000
MAX_FLAG_NODES = 64
MAX_WALK_NODES = 4096
# HISS-02: scalar upper bounds on whole-module iterative AST walks and linear pattern scans.
MAX_AST_NODES = 2 * MAX_FILE_BYTES
MAX_PATTERN_CHARS = MAX_FILE_BYTES
INLINE_FLAG_CHARS = frozenset("aiLmsux")
NEG_INLINE_FLAG_CHARS = frozenset("imsx")
CHECKED_METHODS = ("match", "search")
FINDING_MESSAGE = (
    r"pattern ends in $, which also matches before a trailing newline; "
    r"use fullmatch without $, or \Z"
)


@dataclasses.dataclass(frozen=True)
class ReImports:
    """Flow- and scope-insensitive re module and API function aliases in one module."""

    module_names: set[str]
    func_names: dict[str, set[str]]


@dataclasses.dataclass
class ScopeInfo:
    """Lexical scope state for the compiled-pattern binding and shadowing model."""

    kind: str
    parent: int | None
    globals: set[str] = dataclasses.field(default_factory=set)
    nonlocals: set[str] = dataclasses.field(default_factory=set)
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
    node: ast.expr, stack: list[object], re_module: object, module_names: set[str]
) -> bool:
    """Evaluate one post-order ast.expr node onto stack; return False when unknown."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, int) and not isinstance(node.value, bool):
            stack.append(int(node.value))
            return True
        return False
    members = re.RegexFlag.__members__
    if isinstance(node, ast.Name):
        if node.id in members:
            stack.append(int(re.RegexFlag[node.id]))
            return True
        if node.id in module_names:
            stack.append(re_module)
            return True
        return False
    if isinstance(node, ast.Attribute):
        if stack and stack.pop() is re_module and node.attr in members:
            stack.append(int(re.RegexFlag[node.attr]))
            return True
        return False
    if isinstance(node, (ast.UnaryOp, ast.BinOp)):
        return eval_flag_operator(node, stack)
    return False


def eval_flag_expr(flags: ast.expr, module_names: set[str] | None = None) -> int | None:
    """Evaluate flags to an int via a bounded post-order stack, or None if unknown."""
    nodes = flag_expr_nodes(flags)
    if len(nodes) > MAX_FLAG_NODES:
        return None
    active_modules = module_names if module_names is not None else {"re"}
    re_module = object()
    stack: list[object] = []
    for node in nodes:
        if not eval_flag_step(node, stack, re_module, active_modules):
            return None
    if len(stack) == 1 and isinstance(stack[0], int):
        return stack[0]
    return None


def skip_comment_group(pattern: str, start: int, end: int) -> int:
    """Return the index past the unescaped closing ')' of '(?#...)', or end."""
    pos = start
    for _ in range(end - start + 1):  # HISS-02: bounded by remaining pattern slice.
        if pos >= end:
            return end
        if pattern[pos] == "\\":
            pos += 2
        elif pattern[pos] == ")":
            return pos + 1
        else:
            pos += 1
    return end


def read_flag_run(pattern: str, start: int, end: int, allowed: frozenset[str]) -> int:
    """Return the index after consecutive characters in allowed starting at start."""
    pos = start
    for index in range(start, end):  # HISS-02: bounded slice [start, end).
        if pattern[index] not in allowed:
            break
        pos = index + 1
    return pos


def scoped_m_state(add: str, rem: str, current: bool | None) -> bool | None:
    """Compute pushed MULTILINE state for a scoped '(?<add>-<rem>:...)' group."""
    if "m" in rem:
        return False
    if "m" in add:
        return True
    return current


def try_inline_flag_group(
    pattern: str, start: int, end: int, current: bool | None
) -> tuple[int, bool, bool | None] | None:
    """Parse '(?<letters>)' or '(?aiLmsux-imsx:...)' starting after '(?' at start."""
    add_end = read_flag_run(pattern, start, end, INLINE_FLAG_CHARS)
    if add_end >= end:
        return None
    add = pattern[start:add_end]
    delim = pattern[add_end]
    if delim == ")" and add:
        return add_end + 1, True, ("m" in add)
    if delim == ":" and add:
        return add_end + 1, False, scoped_m_state(add, "", current)
    if delim != "-":
        return None
    rem_end = read_flag_run(pattern, add_end + 1, end, NEG_INLINE_FLAG_CHARS)
    rem = pattern[add_end + 1 : rem_end]
    if not rem or rem_end >= end or pattern[rem_end] != ":":
        return None
    return rem_end + 1, False, scoped_m_state(add, rem, current)


def step_open_paren(
    pattern: str, pos: int, end: int, base: bool, stack: list[bool | None]
) -> tuple[int, bool]:
    """Advance past '(' or an inline comment/flag group header, updating base and stack."""
    if pos + 1 < end and pattern[pos + 1] == "?":
        if pos + 2 < end and pattern[pos + 2] == "#":
            return skip_comment_group(pattern, pos + 3, end), base
        parsed = try_inline_flag_group(pattern, pos + 2, end, stack[-1])
        if parsed is not None:
            next_pos, is_global, flag_val = parsed
            if is_global:
                # Non-initial (?<letters>) follows Python 3.10 (global); Python 3.11+ refuses it.
                return next_pos, (base or bool(flag_val))
            stack.append(flag_val)
            return next_pos, base
    stack.append(stack[-1])
    return pos + 1, base


def enter_char_class(pattern: str, pos: int, end: int) -> int:
    """Advance past '[' plus optional '^' and an immediately following literal ']'."""
    pos += 1
    if pos < end and pattern[pos] == "^":
        pos += 1
    if pos < end and pattern[pos] == "]":
        pos += 1
    return pos


def step_pattern_scan(
    pattern: str,
    pos: int,
    end: int,
    in_class: bool,
    base: bool,
    stack: list[bool | None],
) -> tuple[int, bool, bool]:
    """Advance one token before end in the bounded linear inline-flag scan."""
    ch = pattern[pos]
    if ch == "\\":
        return pos + 2, in_class, base
    if in_class:
        return pos + 1, (ch != "]"), base
    if ch == "[":
        return enter_char_class(pattern, pos, end), True, base
    if ch == "(":
        next_pos, next_base = step_open_paren(pattern, pos, end, base, stack)
        return next_pos, False, next_base
    if ch == ")" and len(stack) > 1:
        stack.pop()
    return pos + 1, False, base


def inline_multiline_state(pattern: str) -> bool | None:
    """Return True if inline flags set m at trailing '$', False if -m, or None to inherit."""
    dollar_index = len(pattern.rstrip(")")) - 1
    if dollar_index < 0 or dollar_index > MAX_PATTERN_CHARS:
        return False
    pos = 0
    in_class = False
    base = False
    stack: list[bool | None] = [None]
    for _ in range(MAX_PATTERN_CHARS):  # HISS-02: pos advances >= 1 per iteration up to dollar_index.
        if pos >= dollar_index:
            break
        pos, in_class, base = step_pattern_scan(pattern, pos, dollar_index, in_class, base, stack)
    if in_class:
        return False
    if stack[-1] is not None:
        return stack[-1]
    return True if base else None


def multiline(pattern: str, flags: ast.expr | None, module_names: set[str] | None = None) -> bool:
    """Return True when inline group state at '$' or known flags expression enables MULTILINE."""
    inline_state = inline_multiline_state(pattern)
    if inline_state is not None:
        return inline_state
    if flags is None:
        return False
    value = eval_flag_expr(flags, module_names)
    return value is not None and (value & int(re.MULTILINE)) != 0


def record_re_import(node: ast.AST, imports: ReImports) -> None:
    """Collect 'import re [as X]' and 'from re import match|search|compile [as X]' bindings."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name == "re":
                imports.module_names.add(alias.asname or alias.name)
    elif isinstance(node, ast.ImportFrom) and node.module == "re" and node.level == 0:
        for alias in node.names:
            if alias.name in imports.func_names:
                imports.func_names[alias.name].add(alias.asname or alias.name)


def is_re_call(func: ast.expr, apis: tuple[str, ...], imports: ReImports) -> bool:
    """Return True when func is <re_module>.<api> or an imported function alias for apis."""
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id in imports.module_names and func.attr in apis
    if isinstance(func, ast.Name):
        return any(func.id in imports.func_names[api] for api in apis)
    return False


def is_dollar_regex_call(call: ast.Call, flags_index: int, imports: ReImports) -> bool:
    """Return True when call's pattern is a string constant ending in '$' without MULTILINE."""
    pattern_arg = extract_arg(call, 0, "pattern")
    if not (isinstance(pattern_arg, ast.Constant) and isinstance(pattern_arg.value, str)):
        return False
    flags_arg = extract_arg(call, flags_index, "flags")
    return pattern_ends_in_dollar(pattern_arg.value) and not multiline(
        pattern_arg.value, flags_arg, imports.module_names
    )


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


def enter_child_scope(
    node: ast.AST, scope_id: int, scopes: list[ScopeInfo]
) -> tuple[list[tuple[int, ast.AST]], bool]:
    """Open a function or class scope when node requires one and return queued (scope, child) pairs."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        if not isinstance(node, ast.Lambda):
            scopes[scope_id].raw_definite.add(node.name)
        child_id = len(scopes)
        scopes.append(ScopeInfo(kind="function", parent=scope_id, raw_definite=all_param_names(node.args)))
        queued = [(scope_id, item) for item in function_outer_nodes(node)]
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        queued.extend((child_id, item) for item in body)
        return queued, True
    if isinstance(node, ast.ClassDef):
        scopes[scope_id].raw_definite.add(node.name)
        child_id = len(scopes)
        scopes.append(ScopeInfo(kind="class", parent=scope_id))
        outer = (*node.decorator_list, *getattr(node, "type_params", ()), *node.bases, *node.keywords)
        queued = [(scope_id, item) for item in outer]
        queued.extend((child_id, item) for item in node.body)
        return queued, True
    return [], False


def record_import_definite(node: ast.Import | ast.ImportFrom, scope: ScopeInfo) -> None:
    """Record local identifier bindings introduced by Import or ImportFrom in scope."""
    for alias in node.names:
        if alias.name != "*":
            scope.raw_definite.add(alias.asname or alias.name.partition(".")[0])


def record_assignment_node(
    node: ast.AST,
    scope_id: int,
    scope: ScopeInfo,
    assign_pairs: list[tuple[int, ast.expr, ast.expr]],
) -> bool:
    """Record definite and candidate-flagged targets for Assign, AnnAssign, NamedExpr and AugAssign."""
    if isinstance(node, ast.Assign):
        for target in node.targets:
            scope.raw_definite.update(extract_target_names(target))
            if isinstance(target, (ast.Name, ast.Attribute)):
                assign_pairs.append((scope_id, target, node.value))
        return True
    if isinstance(node, ast.AnnAssign):
        scope.raw_definite.update(extract_target_names(node.target))
        if node.value is not None and isinstance(node.target, (ast.Name, ast.Attribute)):
            assign_pairs.append((scope_id, node.target, node.value))
        return True
    if isinstance(node, ast.NamedExpr):
        scope.raw_definite.update(extract_target_names(node.target))
        if isinstance(node.target, ast.Name):
            assign_pairs.append((scope_id, node.target, node.value))
        return True
    if isinstance(node, ast.AugAssign):
        scope.raw_definite.update(extract_target_names(node.target))
        return True
    return False


def record_other_binding(node: ast.AST, scope: ScopeInfo) -> None:
    """Record Global, Nonlocal, For, With, Import and ExceptHandler bindings directly in scope."""
    if isinstance(node, ast.Global):
        scope.globals.update(node.names)
    elif isinstance(node, ast.Nonlocal):
        scope.nonlocals.update(node.names)
    elif isinstance(node, (ast.For, ast.AsyncFor)):
        scope.raw_definite.update(extract_target_names(node.target))
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            if item.optional_vars is not None:
                scope.raw_definite.update(extract_target_names(item.optional_vars))
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        record_import_definite(node, scope)
    elif isinstance(node, ast.ExceptHandler) and node.name is not None:
        scope.raw_definite.add(node.name)


def build_module_index(tree: ast.AST, path: str) -> ModuleIndex:
    """Walk tree iteratively in one bounded pass to collect imports, scopes, assignments and calls."""
    imports = ReImports(module_names={"re"}, func_names={"match": set(), "search": set(), "compile": set()})
    scopes = [ScopeInfo(kind="module", parent=None)]
    assign_pairs: list[tuple[int, ast.expr, ast.expr]] = []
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
        record_re_import(node, imports)
        if not record_assignment_node(node, scope_id, scopes[scope_id], assign_pairs):
            record_other_binding(node, scopes[scope_id])
        if isinstance(node, ast.Call):
            calls.append((scope_id, node))
        children = list(ast.iter_child_nodes(node))
        stack.extend((scope_id, child) for child in reversed(children))
    if stack:
        raise ValueError(f"{path}: AST exceeds {MAX_AST_NODES} nodes")
    for scope in scopes:
        scope.definite = scope.raw_definite - scope.globals - scope.nonlocals
    return ModuleIndex(imports=imports, scopes=scopes, assign_pairs=assign_pairs, calls=calls)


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
    if name in scopes[scope_id].globals:
        return 0
    if name in scopes[scope_id].nonlocals:
        return nearest_enclosing_function_scope(scopes, scope_id, name)
    return scope_id


def resolve_name_flagged(name: str, start_scope: int, scopes: list[ScopeInfo]) -> bool:
    """Walk outward from start_scope (skipping outer class scopes) to resolve whether name is flagged."""
    if name in scopes[start_scope].globals:
        return name in scopes[0].flagged
    cur: int | None = start_scope
    for _ in range(len(scopes) + 1):  # HISS-02: bounded by scope count + 1.
        if cur is None:
            return False
        scope = scopes[cur]
        if cur == start_scope or scope.kind != "class":
            if name in scope.flagged:
                return True
            if name in scope.definite:
                return False
            if name in scope.globals:
                return name in scopes[0].flagged
        cur = scope.parent
    return False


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
) -> bool:
    """Mark a Name or Attribute target as flagged; return True if new state was added."""
    changed = False
    if isinstance(target, ast.Name):
        dest = target_scope(scopes, eval_scope, target.id)
        if target.id not in scopes[dest].flagged:
            scopes[dest].flagged.add(target.id)
            changed = True
        if scopes[dest].kind == "class" and target.id not in flagged_attrs:
            flagged_attrs.add(target.id)
            changed = True
    elif isinstance(target, ast.Attribute) and target.attr not in flagged_attrs:
        flagged_attrs.add(target.attr)
        changed = True
    return changed


def is_flagged_alias_value(
    value: ast.expr, eval_scope: int, scopes: list[ScopeInfo], flagged_attrs: set[str]
) -> bool:
    """Return True when an alias RHS (Name or attribute chain) resolves to flagged."""
    if isinstance(value, ast.Name):
        return resolve_name_flagged(value.id, eval_scope, scopes)
    if is_attribute_chain(value) and isinstance(value, ast.Attribute):
        return value.attr in flagged_attrs
    return False


def propagate_flagged_bindings(index: ModuleIndex) -> set[str]:
    """Seed flagged compile bindings and propagate aliases to a fixed point; return flagged attrs."""
    flagged_attrs: set[str] = set()
    aliases: list[tuple[int, ast.expr, ast.expr]] = []
    for eval_scope, target, raw_value in index.assign_pairs:
        value = unwrap_named_expr(raw_value)
        if (
            isinstance(value, ast.Call)
            and is_re_call(value.func, ("compile",), index.imports)
            and is_dollar_regex_call(value, 1, index.imports)
        ):
            mark_flagged_target(target, eval_scope, index.scopes, flagged_attrs)
        elif isinstance(value, ast.Name) or is_attribute_chain(value):
            aliases.append((eval_scope, target, value))
    for _ in range(len(aliases) + 1):  # HISS-02: fixed point in at most len(aliases) + 1 rounds.
        changed = False
        for eval_scope, target, value in aliases:
            if is_flagged_alias_value(value, eval_scope, index.scopes, flagged_attrs):
                if mark_flagged_target(target, eval_scope, index.scopes, flagged_attrs):
                    changed = True
        if not changed:
            break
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


def is_inline_compiled_dollar_call(call: ast.Call, imports: ReImports) -> bool:
    """Return True when call invokes .match/.search on an inline '$'-ending compile call."""
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr in CHECKED_METHODS
        and isinstance(call.func.value, ast.Call)
        and is_re_call(call.func.value.func, ("compile",), imports)
        and is_dollar_regex_call(call.func.value, 1, imports)
    )


def is_flagged_call(
    call: ast.Call, call_scope: int, index: ModuleIndex, flagged_attrs: set[str]
) -> bool:
    """Return True when call is a flagged direct, bound, attribute, or inline match/search call."""
    if is_re_call(call.func, CHECKED_METHODS, index.imports) and is_dollar_regex_call(call, 2, index.imports):
        return True
    if isinstance(call.func, ast.Attribute) and call.func.attr in CHECKED_METHODS:
        if is_flagged_receiver(call.func.value, call_scope, index.scopes, flagged_attrs):
            return True
    return is_inline_compiled_dollar_call(call, index.imports)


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
    """Scan relative paths under root up to max_bytes each; return (findings, skip_reasons)."""
    all_findings: list[str] = []
    skipped: list[str] = []
    for rel_path in rel_paths:
        with (root / rel_path).open("rb") as handle:
            raw = handle.read(max_bytes + 1)
        if len(raw) > max_bytes:
            skipped.append(f"{rel_path}: skipped (exceeds {max_bytes} bytes)")
            continue
        all_findings.extend(findings(raw.decode("utf-8"), rel_path))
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


class RepoTests(unittest.TestCase):
    """Every git-tracked Python file in the repository satisfies the '$' anchor rule."""

    def test_tracked_python_files_have_no_unanchored_dollar_match_or_search(self) -> None:
        """All tracked '*.py' files fit within MAX_FILE_BYTES and produce zero findings."""
        self.maxDiff = None
        assert_scan_clean(self, ROOT, tracked_python_paths(), MAX_FILE_BYTES)


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan explicit cleanup calls in finally bodies and handlers containing a raise.

Callee names come from a bare call name or its final attribute.
A guard takes the cleanup call, or one `await` directly around it, as its sole expression statement.
The suppress spelling is a synchronous, one-item `with contextlib.suppress(N1, ...):`
with positional arguments and no as-target.
The capture spelling is a try with one ordinary `except N as e:` or
`except (N1, ...) as e:`, no else or finally, and only `v = e` in the handler.
The capture requires distinct `v` and `e`, and neither may match the name bound
by an enclosing exception handler whose body contains the try in the same scope.
Exception expressions must be bare builtin exception classes or `subprocess.TimeoutExpired`,
and the guard must name a superclass or exact class for every modelled error.
A guard is credited only when each qualifier it relies on has a plain unaliased import
directly in the module body (`import contextlib` for `contextlib.suppress`,
`import subprocess` for `subprocess.TimeoutExpired`); function-local and conditional
imports do not credit.
Receivers and argument values must be names, constants or attribute chains rooted at a name.
Argument unpacking is refused.

The binding check disables all guards if any scope has a bare-name store or delete,
function, async function, class or type parameter name, global or nonlocal declaration,
parameter, exception handler name or match capture for `contextlib`, `subprocess`, `os`,
`sys` or a bare builtin exception name used in a recognized guard.
Imports disable guards if they bind one of those names, import any of the four modules
by exact name under another binding, or use a star import.
Plain unaliased imports of the four modules are exempt.
The check also refuses attribute stores and deletes in chains rooted at `contextlib`,
`subprocess` or `builtins`, and bare or `builtins`-qualified `setattr` or `delattr`
calls with one of those three bare names as the first positional argument.
Any occurrence of the identifier `__builtins__`, including in an import path or alias,
disables guards. A subscript store on a bare or `builtins`-qualified `globals()`,
`vars()` or `locals()` call also disables guards.

The model covers OSError for close, unlink, rmdir, rmtree, kill, terminate,
killpg and _unlock. It covers OSError and subprocess.TimeoutExpired for
wait, OSError for os.remove, ValueError for sys.meta_path.remove, and
OSError, ValueError and KeyError for other remove calls.

The innermost risky boundary applies, and a guard outside that boundary cannot cover the cleanup.
A raise in a handler counts even when caught locally, including inside nested class bodies and for
enclosing handlers; function, async function (including method) and lambda bodies stop the raise walk.
Function, async function, lambda and class bodies stop the walk for enclosing handler names.
Definition headers and class bodies are scanned with the enclosing code, and function, async function
and lambda bodies are scanned separately when finding cleanup sites.

The model excludes following aliases of guarded modules, `__dict__` and other indirect writes,
local import shadowing and import control flow (function-local or conditional imports do not credit),
rebinding via `sys.modules` or `importlib`, and runtime rebinding including mock patching.
The model also excludes other callee names and callee behaviour beyond the modelled error families.
Attribute reads and argument evaluation are treated as non-raising for accepted shapes.
Implicit with and async-with exits and raises in helpers called by handlers are outside the model.
Interrupts between mkstemp returning and the flag update, or between the close and the flag clear,
are outside the model.

Repository discovery yields tracked `.py` files and tracked suffixless executables (Git index
mode `100755`) whose first line is a Python shebang (`python_word` directly or after `env`).
Dated exceptions identify sites by file, stripped line and occurrence.
Invalid metadata, expiry, stale entries, duplicate entries and entries for
protected sites are rejected.
"""

from __future__ import annotations

import ast
import builtins
import io
import os
import subprocess
import sys
import tempfile
import tokenize
import unittest
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from textwrap import dedent, indent
from typing import NamedTuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    from tools.checkout_scope.tree import shell_words, tracked_entries
    from tools.ge_mcp.pinlib import open_regular
    from tools.semgrep_scan.scan import python_word
finally:
    sys.path.pop(0)

CLEANUP_CALLS = frozenset({"close", "unlink", "rmdir", "remove", "rmtree", "kill", "terminate", "wait", "killpg",
                           "_unlock"})
RULE = "cleanup-first-error"
TRY_NODES = (ast.Try, ast.TryStar)
GUARD_MODULES = frozenset({"contextlib", "subprocess", "os", "sys"})
QUALIFIERS = frozenset({"contextlib", "subprocess", "builtins"})
BUILTINS_NAME = "__builtins__"
TYPE_PARAMETER_NODES = tuple(getattr(ast, name) for name in ("TypeVar", "TypeVarTuple", "ParamSpec")
                             if hasattr(ast, name))
MEL_DAYS = {"B": 3, "C": 10, "D": 120}
PRAETOR_REASON = "Praetor-adopted gate script; fix belongs in the engine template"
ENTRY_DATE = date(2026, 12, 12)
# Fixture text the suffixless scan test writes and stages but never launches, so that test needs no platform skip.
ENV_PYTHON_SHEBANG = "#!/usr/bin/env python3\n"
DIRECT_PYTHON_SHEBANG = "#!/usr/bin/python3\n"
SHELL_SCRIPT = "#!/bin/sh\nif [ \"$#\" -eq 0 ]; then exit 1; fi\n"


class ExceptionEntry(NamedTuple):
    """Identify a cleanup site by file, stripped line and one-based occurrence, with expiry metadata."""

    path: str
    source: str
    rule: str
    reason: str
    category: str
    entered: date
    occurrence: int = 1
    interval_days: int | None = None


EXCEPTIONS = (
    ExceptionEntry(".config/lefthook/scripts/checkpoint.py", "os.close(directory)", RULE,
                   PRAETOR_REASON, "D", ENTRY_DATE),
    ExceptionEntry(".config/lefthook/scripts/checkpoint.py", "os.close(descriptor)", RULE,
                   PRAETOR_REASON, "D", ENTRY_DATE, occurrence=1),
    ExceptionEntry(".config/lefthook/scripts/checkpoint.py", "os.close(descriptor)", RULE,
                   PRAETOR_REASON, "D", ENTRY_DATE, occurrence=2),
    ExceptionEntry("tests/test_ge_mcp_launch.py", "can_exit.wait(timeout=2)", RULE,
                   "Waiting on a fresh threading.Event with this timeout raises neither modelled error "
                   "(OSError or subprocess.TimeoutExpired).",
                   "D", ENTRY_DATE),
    ExceptionEntry("tools/ge_mcp/emit.py", "own.close()", RULE,
                   "The unnamed logging.StreamHandler inherits Handler.close, which raises no modelled OSError.",
                   "D", ENTRY_DATE),
)


class Site(NamedTuple):
    """Record an at-risk cleanup call and whether a fixed guard covers its modelled errors."""

    line: int
    callee: str
    protected: bool


def callee_name(node: ast.expr) -> str | None:
    """Return the called name of a plain name or attribute callee, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def attribute_root(node: ast.expr) -> ast.expr:
    """Return the expression at the root of a dotted attribute chain."""
    for _ in ast.walk(node):  # At most the number of nodes in the expression.
        if not isinstance(node, ast.Attribute):
            break
        node = node.value
    return node


def bound_names(node: ast.AST) -> Iterable[str]:
    """Return the names one node binds or declares: stores, deletes, definitions, captures, imports."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return (node.id,)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, *TYPE_PARAMETER_NODES)):
        return (node.name,)
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return node.names
    if isinstance(node, ast.arg):
        return (node.arg,)
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name is not None:
        return (node.name,)
    if isinstance(node, ast.MatchMapping) and node.rest is not None:
        return (node.rest,)
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return import_bindings(node)
    return ()


def import_bindings(node: ast.Import | ast.ImportFrom) -> Iterable[str]:
    """Yield the names an import binds; a plain guard-module import binds none, an aliased one adds it."""
    for alias in node.names:
        if isinstance(node, ast.Import) and alias.asname is None and alias.name in GUARD_MODULES:
            continue
        binding = alias.asname or alias.name.split(".", 1)[0]
        yield binding
        if alias.name in GUARD_MODULES and alias.name != binding:
            yield alias.name


def builtin_call_name(call: ast.Call) -> str | None:
    """Return the name of a call to a bare name or a builtins attribute, else None."""
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "builtins":
        return func.attr
    return None


def disrupts_bindings(node: ast.AST) -> bool:
    """Report whether a node names __builtins__ or rebinds through qualifiers, namespace dicts or setattr."""
    if isinstance(node, ast.Name):
        return node.id == BUILTINS_NAME
    if isinstance(node, ast.alias):
        return BUILTINS_NAME in node.name.split(".")
    if isinstance(node, ast.ImportFrom):
        return node.module is not None and BUILTINS_NAME in node.module.split(".")
    if isinstance(node, ast.keyword):
        return node.arg == BUILTINS_NAME
    if isinstance(node, ast.MatchClass):
        return BUILTINS_NAME in node.kwd_attrs
    if isinstance(node, ast.Attribute):
        if node.attr == BUILTINS_NAME:
            return True
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            root = attribute_root(node)
            return isinstance(root, ast.Name) and root.id in QUALIFIERS
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
        call = node.value
        return (isinstance(call, ast.Call) and builtin_call_name(call) in {"globals", "vars", "locals"})
    if isinstance(node, ast.Call) and builtin_call_name(node) in {"setattr", "delattr"}:
        return bool(node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in QUALIFIERS)
    return False


def module_allows_guards(nodes: list[ast.AST], used: set[str]) -> bool:
    """Report whether no node disrupts bindings or rebinds a guard module, used name, star or __builtins__."""
    forbidden = GUARD_MODULES | used | {"*", BUILTINS_NAME}
    return all(not disrupts_bindings(node) and forbidden.isdisjoint(bound_names(node)) for node in nodes)


def module_imports(module: ast.Module) -> set[str]:
    """Return guard qualifiers imported by plain unaliased import statements directly in the module body."""
    imported: set[str] = set()
    for statement in module.body:  # Bounded by len(module.body) top-level statements.
        if isinstance(statement, ast.Import):
            for alias in statement.names:  # Bounded by len(statement.names) aliases in the import.
                if alias.asname is None and alias.name in {"contextlib", "subprocess"}:
                    imported.add(alias.name)
    return imported


def exception_class(node: ast.expr, imported: Collection[str] = ("subprocess",)) -> type[BaseException] | None:
    """Resolve a bare builtin exception name, or subprocess.TimeoutExpired when subprocess is in imported."""
    if isinstance(node, ast.Name):
        candidate = getattr(builtins, node.id, None)
        if isinstance(candidate, type) and issubclass(candidate, BaseException):
            return candidate
    if ("subprocess" in imported and isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and (node.value.id, node.attr) == ("subprocess", "TimeoutExpired")):
        return subprocess.TimeoutExpired
    return None


def suppress_types(node: ast.With) -> list[ast.expr]:
    """Return the arguments of a lone contextlib suppress item without a target, else an empty list."""
    if len(node.items) != 1:
        return []
    item = node.items[0]
    expr = item.context_expr
    if (item.optional_vars is None and isinstance(expr, ast.Call) and not expr.keywords
            and isinstance(expr.func, ast.Attribute) and isinstance(expr.func.value, ast.Name)
            and (expr.func.value.id, expr.func.attr) == ("contextlib", "suppress")):
        return expr.args
    return []


def capture_name_conflicts(node: ast.Try, handler: str, target: str, parents: dict[ast.AST, ast.AST]) -> bool:
    """Report whether capture names repeat each other or an enclosing handler name in the same scope."""
    if handler == target:
        return True
    for child, parent in ancestors(node, parents):  # At most len(parents) pairs.
        if isinstance(parent, ast.ClassDef) and child in parent.body:
            break
        if isinstance(parent, ast.ExceptHandler) and child in parent.body and parent.name in {handler, target}:
            return True
    return False


def reraises(handler: ast.ExceptHandler) -> bool:
    """Report whether a handler ends in a bare raise and holds no return, other raise, break or continue."""
    last = handler.body[-1]
    exits = [node for node in ast.walk(handler)
             if isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue))]
    return isinstance(last, ast.Raise) and last.exc is None and exits == [last]


def capture_types(node: ast.Try, parents: dict[ast.AST, ast.AST]) -> list[ast.expr]:
    """Return the types of a try whose first handler saves the exception and whose later handlers re-raise."""
    if not node.handlers or node.orelse or node.finalbody or not all(map(reraises, node.handlers[1:])):
        return []
    handler = node.handlers[0]
    if handler.type is None or handler.name is None or len(handler.body) != 1:
        return []
    assignment = handler.body[0]
    if (isinstance(assignment, ast.Assign) and len(assignment.targets) == 1
            and isinstance(assignment.targets[0], ast.Name) and isinstance(assignment.value, ast.Name)
            and assignment.value.id == handler.name
            and not capture_name_conflicts(node, handler.name, assignment.targets[0].id, parents)):
        return handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return []


def call_statement(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> ast.Expr | None:
    """Return the enclosing ast.Expr when call, or one ast.Await around call, is its value, else None."""
    expr: ast.AST = call
    parent = parents.get(call)
    if isinstance(parent, ast.Await) and parent.value is call:
        expr = parent
        parent = parents.get(parent)
    return parent if isinstance(parent, ast.Expr) and parent.value is expr else None


def guard_types(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> tuple[set[str], list[ast.expr]]:
    """Return required module qualifiers and exception types for a lone guard around call or await call."""
    statement = call_statement(call, parents)
    if statement is None:
        return set(), []
    guard = parents.get(statement)
    if isinstance(guard, ast.With) and guard.body == [statement]:
        types = suppress_types(guard)
        return ({"contextlib"} if types else set()), types
    if isinstance(guard, ast.Try) and guard.body == [statement]:
        return set(), capture_types(guard, parents)
    return set(), []


def guard_covers(call: ast.Call, name: str, qualifiers: set[str], types: list[ast.expr],
                 imported: set[str]) -> bool:
    """Report whether module-body imports exist, guard types resolve, args are plain and errors are covered."""
    if not qualifiers <= imported:
        return False
    resolved = [kind for node in types if (kind := exception_class(node, imported)) is not None]
    if not resolved or len(resolved) != len(types):
        return False
    if any(keyword.arg is None for keyword in call.keywords):
        return False
    values = [*call.args, *(keyword.value for keyword in call.keywords)]
    if isinstance(call.func, ast.Attribute):
        values.append(call.func.value)
    return (all(isinstance(value, ast.Constant) or isinstance(attribute_root(value), ast.Name) for value in values)
            and all(any(issubclass(error, kind) for kind in resolved) for error in cleanup_errors(call, name)))


def cleanup_errors(call: ast.Call, name: str) -> tuple[type[BaseException], ...]:
    """Return modelled exception types for an explicit cleanup call."""
    if name == "wait":
        return OSError, subprocess.TimeoutExpired
    if name == "remove":
        receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
        if isinstance(receiver, ast.Name) and receiver.id == "os":
            return (OSError,)
        if (isinstance(receiver, ast.Attribute) and receiver.attr == "meta_path"
                and isinstance(receiver.value, ast.Name) and receiver.value.id == "sys"):
            return (ValueError,)
        return OSError, ValueError, KeyError
    return (OSError,)


def ancestors(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> Iterator[tuple[ast.AST, ast.AST]]:
    """Yield child and parent pairs, stopping at an edge into a function or lambda body."""
    for _ in range(len(parents)):
        parent = parents.get(node)
        if parent is None:
            return
        if isinstance(parent, ast.Lambda) and node is parent.body:
            return
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)) and node in parent.body:
            return
        yield node, parent
        node = parent


def raising_handlers(nodes: list[ast.AST], parents: dict[ast.AST, ast.AST]) -> set[ast.ExceptHandler]:
    """Return except handlers where a raise runs, counting class bodies and stopping at function or lambda bodies."""
    raising: set[ast.ExceptHandler] = set()
    for node in nodes:  # Bounded by len(nodes) AST nodes in the module.
        if not isinstance(node, ast.Raise):
            continue
        for child, parent in ancestors(node, parents):  # At most len(parents) pairs per raise.
            if isinstance(parent, ast.ExceptHandler) and child in parent.body:
                raising.add(parent)
    return raising


def call_site(call: ast.Call, name: str, parents: dict[ast.AST, ast.AST],
              raising: set[ast.ExceptHandler], guard: tuple[set[str], list[ast.expr]],
              imported: set[str]) -> Site | None:
    """Return the site of a call in a finally block or raising handler, crediting guards with module imports."""
    qualifiers, types = guard
    for child, parent in ancestors(call, parents):  # At most len(parents) pairs.
        if ((isinstance(parent, TRY_NODES) and child in parent.finalbody)
                or (isinstance(parent, ast.ExceptHandler) and child in parent.body and parent in raising)):
            return Site(call.lineno, name, guard_covers(call, name, qualifiers, types, imported))
    return None


def scan(source: str, path: str) -> list[Site]:
    """Find cleanup call sites in source order, crediting guards whose qualifiers have module-body imports."""
    module = ast.parse(source, filename=path)
    nodes = list(ast.walk(module))
    parents = {child: node for node in nodes for child in ast.iter_child_nodes(node)}
    calls = [(node, name) for node in nodes if isinstance(node, ast.Call)
             and (name := callee_name(node.func)) in CLEANUP_CALLS]
    imported = module_imports(module)
    guards = {call: guard_types(call, parents) for call, _ in calls}
    used = {node.id for _, types in guards.values() for node in types
            if isinstance(node, ast.Name) and exception_class(node) is not None}
    allow_guards = module_allows_guards(nodes, used)
    raising = raising_handlers(nodes, parents)
    sites = []
    calls.sort(key=lambda pair: (pair[0].lineno, pair[0].col_offset))
    empty_guard: tuple[set[str], list[ast.expr]] = (set(), [])
    for call, name in calls:  # Bounded by len(calls) cleanup call nodes.
        site = call_site(call, name, parents, raising, guards[call] if allow_guards else empty_guard, imported)
        if site is not None:
            sites.append(site)
    return sites


def exception_problem(entry: ExceptionEntry, today: date) -> str | None:
    """Validate an exception entry's metadata and lifetime on today, returning a fault reason or None.

    Return "invalid exception metadata" when the rule differs from RULE, the
    reason is blank, the MEL category has no positive day interval, or
    entry.entered is after today (a future entered date is invalid). Return the
    expired diagnostic on or after entry.entered + timedelta(days=days), else None.
    """
    days = entry.interval_days if entry.category == "A" else MEL_DAYS.get(entry.category)
    if entry.rule != RULE or not entry.reason.strip() or days is None or days < 1 or entry.entered > today:
        return "invalid exception metadata"
    expiry = entry.entered + timedelta(days=days)
    if today >= expiry:
        return f"expired exception (MEL {entry.category}, expired {expiry})"
    return None


def cleanup_findings(sources: Iterable[tuple[str, str]], entries: tuple[ExceptionEntry, ...], today: date) -> list[str]:
    """Report uncovered cleanup calls and invalid, expired, duplicate, stale or unnecessary exceptions."""
    exceptions: dict[tuple[str, str], set[int]] = {}
    occurrences: Counter[tuple[str, str]] = Counter()
    findings: list[str] = []
    for entry in entries:
        key = entry.path, entry.source
        indexes = exceptions.setdefault(key, set())
        location = f"{entry.path} {RULE}: {entry.source!r}, occurrence {entry.occurrence}"
        if entry.occurrence in indexes:
            findings.append(f"{location}: duplicate exception")
        indexes.add(entry.occurrence)
        if problem := exception_problem(entry, today):
            findings.append(f"{location}: {problem}")
    for path, source in sources:  # One source per tracked Python file or inline fixture.
        lines = source.split("\n")
        for site in scan(source, path):  # At most one site per AST call.
            key = path, lines[site.line - 1].strip()
            indexes = exceptions.get(key)
            if indexes is not None:
                occurrences[key] += 1
                if occurrences[key] in indexes:
                    if site.protected:
                        findings.append(f"{path} {RULE}: {key[1]!r}, occurrence {occurrences[key]}: "
                                        "protected cleanup site")
                    continue
            if not site.protected:
                findings.append(f"{path}:{site.line} {site.callee}: {RULE}")
    for (path, line), indexes in exceptions.items():
        for index in sorted(indexes):
            if not 1 <= index <= occurrences[path, line]:
                findings.append(f"{path} {RULE}: {line!r}, occurrence {index}: stale exception (no cleanup site)")
    return findings


def is_python_shebang(first: bytes) -> bool:
    """Report whether an executable's first line is a Python shebang directly or after env."""
    words = shell_words(os.fsdecode(first[2:])) if first.startswith(b"#!") else []
    if not words:
        return False
    head = words[0]
    if python_word(head):
        return True
    if head.rsplit("/", 1)[-1] != "env":
        return False
    return any(python_word(word) for word in words[1:])  # Bounded by len(words) shebang words.


def tracked_sources(root: Path) -> Iterator[tuple[str, str]]:
    """Yield the path and decoded text of each tracked .py file and suffixless 100755 Python-shebang executable."""
    entries = tracked_entries(root)
    # Each comprehension visits at most len(entries) Git index entries.
    executables = {path for mode, _, path in entries if mode == "100755"}
    candidates = sorted({
        path for _, _, path in entries
        if path.endswith(".py") or (path in executables and PurePosixPath(path).suffix in ("", "."))
    })
    for path in candidates:  # Bounded by len(candidates) tracked candidate files.
        with open_regular(root / path) as stream:
            if not path.endswith(".py") and not is_python_shebang(stream.readline()):
                continue
            stream.seek(0)
            encoding, _ = tokenize.detect_encoding(stream.readline)
            stream.seek(0)
            with io.TextIOWrapper(stream, encoding, line_buffering=True) as text:
                content = text.read()
        yield path, content


class CleanupFirstErrorTests(unittest.TestCase):
    """Verify cleanup-first-error scanning, guard binding rules, exception metadata and tracked discovery."""

    def assert_sites(self, source: str, expected: Iterable[tuple[int, str]]) -> None:
        """Assert the unprotected cleanup sites the scanner reports for a planted source."""
        sites = scan(dedent(source).lstrip("\n"), "<planted>")
        self.assertCountEqual([(site.line, site.callee) for site in sites if not site.protected], expected)

    def test_finally_cleanup(self) -> None:
        """Report a descriptor close in a finally block."""
        self.assert_sites("""
            try:
                write()
            finally:
                os.close(fd)
            """, {(4, "close")})

    def test_try_star_finally_cleanup(self) -> None:
        """Report a cleanup call in the finally block of a try with except*."""
        self.assert_sites("""
            try:
                work()
            except* ValueError:
                pass
            finally:
                f.close()
            """, {(6, "close")})

    def test_finally_cleanup_inside_method(self) -> None:
        """Report a cleanup call in a finally block inside a method."""
        self.assert_sites("""
            class Owner:
                def stop(self):
                    try:
                        execute()
                    finally:
                        process.kill()
            """, {(6, "kill")})

    def test_cleanup_followed_by_bare_raise(self) -> None:
        """Report a cleanup call that precedes a bare raise in a handler."""
        self.assert_sites("""
            try:
                write()
            except OSError:
                f.close()
                raise
            """, {(4, "close")})

    def test_handler_raise_inside_if(self) -> None:
        """Report a cleanup call in a handler that raises only under a condition."""
        self.assert_sites("""
            try:
                write()
            except OSError as error:
                f.close()
                if retry:
                    raise ValueError("could not write") from error
            """, {(4, "close")})

    def test_cleanup_in_non_raising_handler(self) -> None:
        """Leave handler cleanup unreported when the only raise is in a nested function."""
        self.assert_sites("""
            try:
                write()
            except OSError:
                f.close()
                def later():
                    raise ValueError("later")
            """, set())

    def test_cleanup_under_explicit_suppress(self) -> None:
        """Leave cleanup under an OSError suppress unreported in finally, handler and method."""
        self.assert_sites("""
            import contextlib
            try:
                write()
            finally:
                with contextlib.suppress(OSError):
                    os.close(fd)
            try:
                write()
            except OSError:
                with contextlib.suppress(OSError):
                    f.close()
                raise
            class Owner:
                def stop(self):
                    try:
                        execute()
                    finally:
                        with contextlib.suppress(OSError):
                            process.kill()
            """, set())

    def test_unrelated_context_manager_and_empty_suppress(self) -> None:
        """Report cleanup under an unrelated manager, an empty suppress and a string argument."""
        self.assert_sites("""
            import contextlib
            try:
                write()
            finally:
                with lock:
                    f.close()
                with contextlib.suppress():
                    os.close(fd)
                with contextlib.suppress("OSError"):
                    f.close()
            """, {(6, "close"), (8, "close"), (10, "close")})

    def test_suppress_requires_a_superclass_of_all_modelled_errors(self) -> None:
        """Protect cleanup only when resolved suppressed types cover every error modelled for the call."""
        self.assert_sites("""
            import contextlib
            class CleanupFault(builtins.OSError):
                pass
            class NarrowerFault(CleanupFault):
                pass
            try:
                work()
            finally:
                with contextlib.suppress(ValueError, NarrowerFault):
                    f.close()
                with contextlib.suppress(builtins.OSError):
                    os.close(fd)
                with contextlib.suppress(OSError):
                    process.wait(timeout=1)
                with contextlib.suppress(ValueError, Exception):
                    process.wait(timeout=1)
                with contextlib.suppress(BaseException):
                    _unlock(fd)
            """, {(10, "close"), (12, "close"), (14, "wait")})

    def test_suppress_does_not_confuse_a_local_class_with_its_builtin_namesake(self) -> None:
        """Report cleanup under a local OSError class and under the qualified builtins name."""
        self.assert_sites("""
            import contextlib
            class OSError(builtins.OSError):
                pass
            try:
                work()
            finally:
                with contextlib.suppress(OSError):
                    os.close(fd)
                with contextlib.suppress(builtins.OSError):
                    os.close(fd)
            """, {(8, "close"), (10, "close")})

    def test_nested_suppress_calls_cannot_combine_coverage(self) -> None:
        """Report wait under nested suppress calls that cover its errors only together, or one type alone."""
        self.assert_sites("""
            import contextlib
            import subprocess
            try:
                work()
            finally:
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    process.wait(timeout=1)
                with contextlib.suppress(OSError):
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        process.wait(timeout=1)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=1)
            """, {(10, "wait"), (12, "wait")})

    def test_explicit_unlock_in_finally_is_cleanup(self) -> None:
        """Report an explicit unlock call in a finally block."""
        self.assert_sites("""
            try:
                work()
            finally:
                _unlock(fd)
            """, {(4, "_unlock")})

    def test_suppress_models_missing_meta_path_finder_as_value_error(self) -> None:
        """Protect a meta_path finder removal under ValueError and report it under OSError."""
        self.assert_sites("""
            import contextlib
            try:
                work()
            finally:
                with contextlib.suppress(ValueError):
                    sys.meta_path.remove(finder)
                with contextlib.suppress(OSError):
                    sys.meta_path.remove(finder)
            """, {(8, "remove")})

    def test_generic_remove_guard_requires_key_error(self) -> None:
        """Leave a generic remove unprotected when its guard omits KeyError."""
        self.assert_guard("with contextlib.suppress(OSError, ValueError):\n    mapping.remove(key)",
                          protected=False, prefix="import contextlib\n")

    def assert_finally_sites(self, body: str, expected: Iterable[tuple[int, str]]) -> None:
        """Assert the sites reported when the planted body is the finally block of a try."""
        source = "try:\n    write()\nfinally:\n" + indent(dedent(body).strip(), "    ")
        self.assert_sites(source, expected)

    def test_nested_try_catches_cleanup_error(self) -> None:
        """Protect a cleanup call whose nested try saves the OSError."""
        self.assert_finally_sites("""
            try:
                os.close(fd)
            except OSError as exc:
                saved = exc
            """, set())

    def test_nested_try_must_handle_cleanup_error(self) -> None:
        """Report cleanup whose nested try catches only ValueError or turns the OSError into another raise."""
        self.assert_finally_sites("""
            try:
                os.close(fd)
            except ValueError:
                pass
            try:
                os.close(fd)
            except OSError:
                raise RuntimeError("close failed")
            """, {(5, "close"), (9, "close")})

    def test_outer_except_cannot_protect_finally_cleanup(self) -> None:
        """Report finally cleanup whatever handler an outer try adds."""
        for handler in (
            "except OSError:\n    pass",
            "except ValueError:\n    pass",
            "except OSError:\n    raise",
            "except OSError:\n    raise\nexcept Exception:\n    pass",
        ):
            with self.subTest(handler=handler):
                source = (
                    "try:\n    if enabled:\n        try:\n            work()\n"
                    "        finally:\n            os.close(fd)\n"
                )
                self.assert_sites(source + handler, {(6, "close")})

    def test_outer_suppress_cannot_protect_finally_cleanup(self) -> None:
        """Report finally cleanup inside an outer suppress block."""
        self.assert_sites("""
            import contextlib
            with contextlib.suppress(OSError):
                try:
                    work()
                finally:
                    f.close()
            """, {(6, "close")})

    def test_outer_except_cannot_protect_cleanup_in_reraising_handler(self) -> None:
        """Report cleanup in a re-raising handler even when an outer try catches OSError."""
        self.assert_sites("""
            try:
                try:
                    work()
                except ValueError:
                    f.close()
                    raise
            except OSError:
                pass
            """, {(5, "close")})

    def test_innermost_risky_boundary_wins(self) -> None:
        """Report cleanup in an inner finally even when an outer suppress encloses it."""
        self.assert_sites("""
            import contextlib
            try:
                work()
            finally:
                with contextlib.suppress(OSError):
                    try:
                        work()
                    finally:
                        f.close()
            """, {(9, "close")})

    def test_rebound_builtin_exception_name_does_not_protect_cleanup(self) -> None:
        """Report guarded cleanup once the module rebinds OSError in any binding form."""
        for binding in (
            "OSError = PermissionError",
            "import custom as OSError",
            "from custom import OSError",
            "def OSError(): pass",
            "class OSError(PermissionError): pass",
            "for OSError in errors: pass",
            "with manager as OSError: pass",
            "try: work()\nexcept Exception as OSError: pass",
            "def rebind():\n    global OSError",
            "(OSError := PermissionError)",
            "OSError += something",
            "del OSError",
            "lambda OSError: None",
            "def nested():\n    nonlocal OSError",
            "match value:\n    case [*OSError]: pass",
            "match value:\n    case {'error': OSError}: pass",
            "match value:\n    case {**OSError}: pass",
        ):
            with self.subTest(binding=binding):
                source = (
                    "import contextlib\ntry:\n    work()\nfinally:\n"
                    "    with contextlib.suppress(OSError):\n        f.close()\n"
                )
                self.assert_sites(source + binding, {(6, "close")})

    def test_rebound_qualified_names_do_not_protect_cleanup(self) -> None:
        """Report cleanup whose guards use builtins, contextlib or subprocess after those names are rebound."""
        self.assert_sites("""
            import builtins
            import contextlib
            import subprocess
            builtins = custom
            contextlib = custom
            subprocess = custom
            try:
                work()
            finally:
                with contextlib.suppress(OSError):
                    f.close()
                try:
                    f.close()
                except builtins.OSError:
                    pass
                try:
                    f.wait(timeout=1)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            """, {(11, "close"), (13, "close"), (17, "wait")})

    def test_class_shadow_in_another_scope_blocks_builtin_handler_resolution(self) -> None:
        """Report cleanup whose handlers name OSError when a class shadows that name in another scope."""
        self.assert_sites("""
            def other_scope():
                class OSError(PermissionError):
                    pass
            try:
                work()
            finally:
                try:
                    f.close()
                except OSError:
                    raise
                except IOError:
                    pass
            """, {(8, "close")})

    def test_unresolved_handler_blocks_later_matching_handler(self) -> None:
        """Report cleanup when an unresolved handler type precedes a matching handler."""
        self.assert_sites("""
            E = OSError
            try:
                work()
            finally:
                try:
                    f.close()
                except E:
                    raise
                except IOError:
                    pass
            """, {(6, "close")})

    def test_invalid_handler_tuple_does_not_protect_cleanup(self) -> None:
        """Report cleanup whose first handler tuple holds an entry that is not an exception class."""
        self.assert_sites("""
            try:
                work()
            finally:
                try:
                    f.close()
                except (OSError, None):
                    pass
                except IOError:
                    pass
            """, {(5, "close")})

    def test_suppress_refuses_tuple_arguments(self) -> None:
        """Report cleanup under suppress calls given a tuple of types."""
        self.assert_sites("""
            import contextlib
            try:
                work()
            finally:
                with contextlib.suppress((OSError, ValueError)):
                    f.close()
                with contextlib.suppress((OSError, ValueError), KeyError):
                    items.remove(key)
                with contextlib.suppress((ValueError, KeyError)):
                    f.close()
            """, {(6, "close"), (8, "remove"), (10, "close")})

    def test_raise_caught_inside_handler_still_makes_it_raising(self) -> None:
        """Treat a handler as raising even when its raise is caught inside it."""
        self.assert_sites("""
            try:
                work()
            except ValueError:
                f.close()
                try:
                    raise OSError('caught')
                except (OSError, ValueError):
                    pass
            """, {(4, "close")})

    def test_raise_escaping_nested_try_makes_handler_raising(self) -> None:
        """Treat a handler as raising when its nested try misses or re-raises the error."""
        for handler in ("except ValueError:\n        pass", "except OSError:\n        raise"):
            with self.subTest(handler=handler):
                source = (
                    "try:\n    work()\nexcept ValueError:\n"
                    "    f.close()\n    try:\n        raise OSError('escapes')\n"
                )
                self.assert_sites(source + "    " + handler, {(4, "close")})

    def test_definition_expressions_are_scanned_in_finally(self) -> None:
        """Report cleanup in decorators, defaults and annotations in a finally block, not in bodies."""
        self.assert_sites("""
            try:
                work()
            finally:
                @decorate(f.close())
                def later(pos=f.close(), *, kw=f.close()) -> f.close():
                    f.close()
                @decorate(f.close())
                async def later_async(pos=f.close()):
                    f.close()
                delayed = lambda pos=f.close(), *, kw=f.close(): f.close()
            """, [(4, "close"), (5, "close"), (5, "close"), (5, "close"),
                  (7, "close"), (8, "close"), (10, "close"), (10, "close")])

    def test_definition_expressions_are_scanned_in_reraising_handler(self) -> None:
        """Report cleanup in decorators, defaults and annotations inside a re-raising handler."""
        self.assert_sites("""
            try:
                work()
            except ValueError:
                @decorate(f.close())
                def later(pos=f.close()) -> f.close():
                    f.close()
                raise
            """, [(4, "close"), (5, "close"), (5, "close")])

    def test_handlers_do_not_protect_their_own_finally(self) -> None:
        """Report finally cleanup even when the same try catches OSError."""
        self.assert_sites("""
            try:
                work()
            except OSError:
                pass
            finally:
                os.close(fd)
            """, {(6, "close")})

    def test_implicit_exits_and_handler_helpers_are_outside_scan(self) -> None:
        """Report only the explicit close; context exits and helpers called from a handler are not scanned."""
        self.assert_sites("""
            def cleanup():
                handle.close()
                raise OSError()

            async def owner():
                try:
                    work()
                except ValueError:
                    cleanup()
                    raise
                finally:
                    with handle:
                        pass
                    async with connection:
                        pass
                    handle.close()
            """, {(16, "close")})

    def test_except_star_does_not_establish_cleanup_protection(self) -> None:
        """Report wait guarded by except* handlers and protect it under a saving except."""
        self.assert_sites("""
            import subprocess
            try:
                work()
            finally:
                try:
                    process.wait(timeout=1)
                except* OSError:
                    pass
                try:
                    process.wait(timeout=1)
                except* (OSError, subprocess.TimeoutExpired):
                    pass
                try:
                    process.wait(timeout=1)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    saved = exc
            """, {(6, "wait"), (10, "wait")})

    def test_function_and_lambda_in_finally_are_separate(self) -> None:
        """Leave cleanup in a function or lambda body defined in a finally block unreported."""
        self.assert_sites("""
            try:
                write()
            finally:
                def later():
                    os.close(fd)
                stop = lambda: process.kill()
            """, set())

    def test_exception_follows_source_line_after_three_line_insertion(self) -> None:
        """Match an exception entry by its source text after three lines are inserted above the site."""
        path = "shifted.py"
        entry = ExceptionEntry(path, "os.close(fd)", RULE, "planted exception", "D", ENTRY_DATE)
        source = "try:\n    work()\nfinally:\n    os.close(fd)\n"
        for prefix in ("", "# Added\n\n# context\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cleanup_findings([(path, prefix + source)], (entry,), ENTRY_DATE), [])

    def test_missing_exception_line_is_stale(self) -> None:
        """Report an exception entry as stale when its cleanup site is gone."""
        path = "missing.py"
        entry = ExceptionEntry(path, "os.close(fd)", RULE, "planted exception", "D", ENTRY_DATE)
        source = "try:\n    work()\nfinally:\n    log()\n"
        self.assertEqual(cleanup_findings([(path, source)], (entry,), ENTRY_DATE), [
            f"{path} {RULE}: 'os.close(fd)', occurrence 1: stale exception (no cleanup site)",
        ])

    def test_matching_unexpired_exception_requires_reason(self) -> None:
        """Report an exception entry with a blank reason as invalid metadata."""
        path = "blank-reason.py"
        entry = ExceptionEntry(path, "os.close(fd)", RULE, "", "D", ENTRY_DATE)
        source = "try:\n    work()\nfinally:\n    os.close(fd)\n"
        self.assertEqual(cleanup_findings([(path, source)], (entry,), ENTRY_DATE), [
            f"{path} {RULE}: 'os.close(fd)', occurrence 1: invalid exception metadata",
        ])

    def test_exception_occurrences_follow_file_order(self) -> None:
        """Number repeated cleanup sites in file order so each entry waives its own occurrence."""
        path = "duplicate.py"
        first = ExceptionEntry(path, "os.close(fd)", RULE, "planted exception", "D", ENTRY_DATE)
        second = first._replace(occurrence=2)
        source = dedent("""\
            if enabled:
                try:
                    work()
                finally:
                    os.close(fd)
            try:
                work()
            finally:
                os.close(fd)
            """)
        for entries, expected in (
            ((first,), [f"{path}:9 close: {RULE}"]),
            ((second,), [f"{path}:5 close: {RULE}"]),
            ((first, second), []),
        ):
            with self.subTest(entries=entries):
                self.assertEqual(cleanup_findings([(path, source)], entries, ENTRY_DATE), expected)

    def test_duplicate_exception_entries_are_invalid(self) -> None:
        """Report two entries for the same site and occurrence as a duplicate exception."""
        path = "duplicate.py"
        entry = ExceptionEntry(path, "os.close(fd)", RULE, "planted exception", "D", ENTRY_DATE)
        duplicate = entry._replace(reason="different reason for the same site")
        source = "try:\n    work()\nfinally:\n    os.close(fd)\n"
        self.assertEqual(cleanup_findings([(path, source)], (entry, duplicate), ENTRY_DATE), [
            f"{path} {RULE}: 'os.close(fd)', occurrence 1: duplicate exception",
        ])

    def test_exception_for_protected_occurrence_is_invalid(self) -> None:
        """Report an entry that waives a protected occurrence of the cleanup text."""
        path = "protected.py"
        entry = ExceptionEntry(path, "os.close(fd)", RULE, "planted exception", "D", ENTRY_DATE)
        source = dedent("""\
            try:
                work()
            finally:
                try:
                    os.close(fd)
                except OSError as exc:
                    saved = exc
                os.close(fd)
            """)
        self.assertEqual(cleanup_findings([(path, source)], (entry, entry._replace(occurrence=2)), ENTRY_DATE), [
            f"{path} {RULE}: 'os.close(fd)', occurrence 1: protected cleanup site",
        ])
        self.assertEqual(cleanup_findings([(path, source)], (entry._replace(occurrence=2),), ENTRY_DATE), [])

    def assert_guard(self, body: str, *, protected: bool, prefix: str = "", suffix: str = "") -> None:
        """Assert that a planted body in a finally block yields one site with the given protection."""
        source = prefix + "try:\n    work()\nfinally:\n" + indent(dedent(body).strip(), "    ") + "\n" + suffix
        sites = scan(source, "<planted>")
        self.assertEqual(len(sites), 1, sites)
        self.assertEqual(sites[0].protected, protected, sites)

    def test_fixed_guard_spellings(self) -> None:
        """Protect cleanup under each accepted suppress and capture guard spelling."""
        for guard in (
            "with contextlib.suppress(OSError):\n    f.close()",
            "with contextlib.suppress(ValueError, OSError):\n    f.close(handles.active, flush=False)",
            "with contextlib.suppress(OSError, subprocess.TimeoutExpired):\n    process.wait(timeout=limits.stop)",
            "try:\n    f.close()\nexcept OSError as exc:\n    failure = exc",
            "try:\n    process.wait(timeout=1)\nexcept (OSError, subprocess.TimeoutExpired) as exc:\n    failure = exc",
        ):
            with self.subTest(guard=guard):
                imports = "import contextlib\nimport subprocess\nimport contextlib\n"
                self.assert_guard(guard, protected=True, prefix=imports)

    def test_earlier_handler_can_intercept_a_subtype(self) -> None:
        """Leave cleanup unprotected when an earlier handler re-raises an OSError subtype."""
        handler = "try:\n    f.close()\nexcept {}:\n    raise\nexcept OSError:\n    pass"
        for name, prefix, suffix in (
            ("PermissionError", "", ""),
            ("LocalError", "class LocalError(OSError): pass\n", ""),
            ("LateError", "", "class LateError(OSError): pass\n"),
        ):
            with self.subTest(name=name):
                self.assert_guard(handler.format(name), protected=False, prefix=prefix, suffix=suffix)

    def test_suppress_rejects_decorated_exception_binding(self) -> None:
        """Leave cleanup unprotected when a suppress names a decorated local exception class."""
        prefix = "import contextlib\n\ndef erase(cls): return None\n\n@erase\nclass LocalError(OSError): pass\n"
        self.assert_guard("with contextlib.suppress(LocalError, OSError):\n    f.close()",
                          protected=False, prefix=prefix)

    def test_reassigned_suppress_does_not_protect_cleanup(self) -> None:
        """Leave cleanup unprotected after the contextlib suppress attribute is reassigned."""
        prefix = "import contextlib\ncontextlib.suppress = contextlib.nullcontext\n"
        self.assert_guard("with contextlib.suppress(OSError):\n    f.close()", protected=False, prefix=prefix)

    def test_rebound_remove_receivers_disable_every_guard(self) -> None:
        """Report the remove and the suppressed close once os or sys is rebound."""
        for binding, receiver, error in (
            ("os = []", "os", "OSError"),
            ("del sys", "sys.meta_path", "ValueError"),
            ("sys = None", "sys.meta_path", "ValueError"),
        ):
            with self.subTest(binding=binding):
                self.assert_sites(f"""
                    import contextlib, os, sys
                    {binding}
                    try:
                        work()
                    finally:
                        try:
                            {receiver}.remove("missing")
                        except {error} as cleanup:
                            saved = cleanup
                        with contextlib.suppress(OSError):
                            handle.close()
                    """, [(7, "remove"), (11, "close")])

    def test_invalid_module_bindings_disable_all_guards(self) -> None:
        """Disable every guard when the module rebinds qualifiers, namespace dicts, imports or OSError."""
        guard = "try:\n    f.close()\nexcept Exception as exc:\n    cleanup = exc"
        other_guard = "with contextlib.suppress(OSError):\n    f.close()"
        for binding in (
            "contextlib.suppress = contextlib.nullcontext",
            "del contextlib.suppress",
            "subprocess.extra.member = None",
            "builtins.OSError += extra",
            "setattr(contextlib, 'suppress', contextlib.nullcontext)",
            "builtins.delattr(subprocess, 'TimeoutExpired')",
            "look_at(__builtins__)",
            "globals()['OSError'] = None",
            "vars()['OSError'] = None",
            "locals()['OSError'] = None",
            "import contextlib as contextlib",
            "import subprocess as alternate",
            "from other import contextlib as alternate",
            "from other import *",
            "def unrelated(OSError): pass",
        ):
            with self.subTest(binding=binding):
                self.assert_guard(guard, prefix=binding + "\n",
                                  suffix=other_guard + "\n", protected=False)

    def test_unrelated_builtin_binding_keeps_guard_valid(self) -> None:
        """Keep an OSError suppress guard valid when only ValueError is rebound."""
        guard = "with contextlib.suppress(OSError):\n    f.close()"
        self.assert_guard(guard, prefix="import contextlib\nValueError = object\n", protected=True)

    def test_builtins_identifier_disables_guards(self) -> None:
        """Disable the guard for each identifier form naming __builtins__."""
        guard = "with contextlib.suppress(OSError):\n    f.close()"
        mentions = (
            "import builtins as __builtins__",
            "from example import __builtins__ as alternate",
            "import example.__builtins__ as alternate",
            "from example.__builtins__ import alternate",
            "def unrelated(__builtins__): pass",
            "state.__builtins__",
            "look_at(__builtins__=None)",
            "match value:\n    case kind(__builtins__=None): pass",
        )
        for mention in mentions:  # One iteration per planted identifier form.
            with self.subTest(mention=mention):
                self.assert_guard(guard, prefix=f"import contextlib\n{mention}\n", protected=False)

    def test_builtins_text_without_identifier_keeps_guard_valid(self) -> None:
        """Keep the guard valid when __builtins__ appears only in a string and a comment."""
        guard = "with contextlib.suppress(OSError):\n    f.close()"
        prefix = "import contextlib\nlook_at('__builtins__')  # __builtins__\n"
        self.assert_guard(guard, prefix=prefix, protected=True)

    def test_suppress_shape_must_be_exact(self) -> None:
        """Leave cleanup unprotected for each suppress shape other than one exact item around one call."""
        cases = {
            "alias": "with ignored(OSError):\n    f.close()",
            "several items": "with contextlib.suppress(OSError), manager:\n    f.close()",
            "as target": "with contextlib.suppress(OSError) as value:\n    f.close()",
            "two statements": "with contextlib.suppress(OSError):\n    f.close()\n    log()",
            "inner manager": "with contextlib.suppress(OSError):\n    with manager:\n        f.close()",
            "inner finally": ("with contextlib.suppress(OSError):\n    try:\n        f.close()\n"
                              "    finally:\n        raise RuntimeError()"),
            "call argument": "with contextlib.suppress(OSError):\n    f.close(make_arg())",
            "nested keyword call": "with contextlib.suppress(OSError):\n    f.close(handler=make_arg())",
            "call receiver": "with contextlib.suppress(OSError):\n    make_handle().close()",
            "attribute rooted at constant": "with contextlib.suppress(OSError):\n    f.close(None.attr)",
            "keyword unpacking": "with contextlib.suppress(OSError):\n    f.close(**options)",
            "non-statement call": "with contextlib.suppress(OSError):\n    log(f.close())",
        }
        imports = "import contextlib\nfrom contextlib import suppress as ignored\n"
        for name, body in cases.items():
            with self.subTest(name=name):
                self.assert_guard(body, protected=False, prefix=imports)

    def test_async_with_does_not_protect_cleanup(self) -> None:
        """Report synchronous and awaited cleanup under an async with suppress block."""
        self.assert_sites("""
            import contextlib
            import subprocess
            async def owner():
                try:
                    work()
                finally:
                    async with contextlib.suppress(OSError):
                        f.close()
                    async with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                        await process.wait()
            """, [(8, "close"), (10, "wait")])

    def test_capture_shape_must_be_exact(self) -> None:
        """Leave cleanup unprotected for each capture shape other than a first handler saving the exception."""
        cases = {
            "other value": "except OSError as exc:\n    saved = other",
            "multiple targets": "except OSError as exc:\n    saved = other = exc",
            "attribute target": "except OSError as exc:\n    state.saved = exc",
            "handler second statement": "except OSError as exc:\n    saved = exc\n    log()",
            "else": "except OSError as exc:\n    saved = exc\nelse:\n    log()",
            "finally": "except OSError as exc:\n    saved = exc\nfinally:\n    log()",
        }
        for name, handler in cases.items():
            with self.subTest(name=name):
                self.assert_guard("try:\n    f.close()\n" + handler, protected=False)

    def test_first_handler_capture_allows_later_handlers(self) -> None:
        """Protect cleanup whose first handler saves every modelled error before a later handler re-raises."""
        later = "\nexcept BaseException as interrupt:\n    if failure is not None:\n        note(interrupt)\n    raise"
        self.assert_guard("try:\n    process.wait(timeout=limit)\nexcept (OSError, subprocess.TimeoutExpired) as exc:\n"
                          "    saved = exc" + later, protected=True, prefix="import subprocess\n")
        cases = {
            "first handler too narrow": "except subprocess.TimeoutExpired as exc:\n    saved = exc" + later,
            "capture only in second handler": ("except subprocess.TimeoutExpired:\n    pass\n"
                                               "except (OSError, subprocess.TimeoutExpired) as exc:\n    saved = exc"),
            "types split over two handlers": ("except subprocess.TimeoutExpired as exc:\n    saved = exc\n"
                                              "except OSError as exc:\n    saved = exc"),
        }
        capture = "except (OSError, subprocess.TimeoutExpired) as exc:\n    saved = exc\n"
        for name, body in {
            "later handler passes": "pass",
            "later handler returns": "return None",
            "later handler raises another error": "raise RuntimeError('x')",
            "later handler may return before its raise": "if saved:\n        return None\n    raise",
            "later handler may replace the error before its raise": "if saved:\n        raise saved\n    raise",
        }.items():  # Bounded by the literal cases.
            cases[name] = f"{capture}except BaseException:\n    {body}"
        for name, handlers in cases.items():
            with self.subTest(name=name):
                self.assert_guard("try:\n    process.wait(timeout=limit)\n" + handlers, protected=False,
                                  prefix="import subprocess\n")

    def test_returning_handler_does_not_protect_cleanup(self) -> None:
        """Report cleanup whose handler returns instead of saving the exception."""
        self.assert_sites(
            "def owner():\n    try:\n        work()\n    finally:\n        try:\n"
            "            f.close()\n        except OSError as exc:\n            return", [(6, "close")],
        )

    def test_intervening_except_cannot_protect_innermost_finally(self) -> None:
        """Report innermost finally cleanup even when an intervening try catches OSError."""
        self.assert_sites(
            "try:\n    work()\nfinally:\n    try:\n        try:\n            work()\n"
            "        finally:\n            f.close()\n    except OSError:\n        pass", [(8, "close")],
        )

    def test_capture_requires_cleanup_to_be_entire_try_body(self) -> None:
        """Leave cleanup unprotected when the capturing try body holds another statement."""
        self.assert_guard("try:\n    f.close()\n    log()\nexcept OSError as exc:\n    saved = exc", protected=False)

    def test_capture_names_cannot_reuse_enclosing_handler_name(self) -> None:
        """Report cleanup whose capture reuses an enclosing handler name as handler or target."""
        for handler, target in (("cleanup", "first"), ("first", "saved")):
            with self.subTest(handler=handler, target=target):
                self.assert_sites(f"""
                    def work():
                        try:
                            raise ValueError()
                        except ValueError as first:
                            try:
                                f.close()
                            except OSError as {handler}:
                                {target} = {handler}
                            raise first
                    """, [(6, "close")])

    def test_capture_target_must_outlive_handler(self) -> None:
        """Leave cleanup unprotected when the capture assigns the handler name to itself."""
        self.assert_guard("try:\n    f.close()\nexcept OSError as exc:\n    exc = exc", protected=False)

    def test_capture_names_can_reuse_names_from_another_scope(self) -> None:
        """Protect cleanup whose capture reuses a handler name from an enclosing function scope."""
        self.assert_sites("""
            try:
                work()
            except ValueError as first:
                def release():
                    try:
                        work()
                    finally:
                        try:
                            f.close()
                        except OSError as cleanup:
                            first = cleanup
                raise first
            """, [])

    def test_guard_qualifiers_require_module_level_plain_import(self) -> None:
        """Credit guards only when contextlib and subprocess have plain module-body imports."""
        suppress_close = "with contextlib.suppress(OSError):\n    f.close()"
        suppress_extra = "with contextlib.suppress(OSError, subprocess.TimeoutExpired):\n    f.close()"
        suppress_wait = "with contextlib.suppress(OSError, subprocess.TimeoutExpired):\n    process.wait(timeout=1)"
        capture_wait = ("try:\n    process.wait(timeout=1)\n"
                        "except (OSError, subprocess.TimeoutExpired) as exc:\n    saved = exc")
        cases = (
            ("module contextlib", suppress_close, "import contextlib\n", True),
            ("missing contextlib", suppress_close, "", False),
            ("conditional contextlib", suppress_close, "if enabled:\n    import contextlib\n", False),
            ("module both", suppress_wait, "import contextlib, subprocess\n", True),
            ("suppress missing subprocess", suppress_wait, "import contextlib\n", False),
            ("extra type missing subprocess", suppress_extra, "import contextlib\n", False),
            ("module subprocess", capture_wait, "import subprocess\n", True),
            ("capture missing subprocess", capture_wait, "", False),
            ("conditional subprocess", capture_wait, "if enabled:\n    import subprocess\n", False),
        )
        for label, body, prefix, protected in cases:  # Nine qualifier import cases.
            with self.subTest(case=label):
                self.assert_guard(body, protected=protected, prefix=prefix)
        for module, guard, expected in (  # Two function-local import cases.
            ("contextlib", suppress_close, [(7, "close")]),
            ("subprocess", capture_wait, [(7, "wait")]),
        ):
            with self.subTest(local_import=module):
                head = f"def release():\n    import {module}\n    try:\n        work()\n    finally:\n"
                self.assert_sites(head + indent(guard, " " * 8), expected)

    def test_awaited_cleanup_call_requires_lone_await_statement(self) -> None:
        """Protect one awaited cleanup call statement under a guard and reject larger expressions."""
        header = "import contextlib, subprocess\nasync def stop():\n    try:\n        await work()\n    finally:\n"
        capture = "try:\n    await process.wait()\nexcept (OSError, subprocess.TimeoutExpired) as exc:\n    saved = exc"
        self.assert_sites(header + indent(capture, " " * 8), [])
        suppress = "        with contextlib.suppress(OSError, subprocess.TimeoutExpired):\n            {}\n"
        cases = (
            ("await process.wait()", []),
            ("await wrap(process.wait())", [(7, "wait")]),
            ("await process.wait() or other()", [(7, "wait")]),
            ("code = await process.wait()", [(7, "wait")]),
            ("await (await process.wait())", [(7, "wait")]),
        )
        for statement, expected in cases:  # One protected shape and four rejected awaited shapes.
            with self.subTest(statement=statement):
                self.assert_sites(header + suppress.format(statement), expected)

    def test_raise_inside_nested_class_body_makes_handler_raising(self) -> None:
        """Report handler cleanup when a nested class body raises, not when a method body raises."""
        head = "try:\n    work()\nexcept ValueError:\n    f.close()\n    class C:\n"
        cases = (
            ("raise", [(4, "close")]),
            ("raise RuntimeError()", [(4, "close")]),
            ("def m(self):\n    raise", []),
            ("async def m(self):\n    raise", []),
        )
        for member, expected in cases:  # Two class-body raises and two method-body raises.
            with self.subTest(member=member):
                self.assert_sites(head + indent(member, " " * 8), expected)

    def test_tracked_sources_scans_suffixless_python_executables(self) -> None:
        """Scan tracked .py files and 100755 suffixless Python-shebang files, skipping shell and 100644 files."""
        body = "try:\n    work()\nfinally:\n    f.close()\n"
        # At most len(os.environ) inherited environment variables.
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)
            (repo / "tool.py").write_text(body, encoding="utf-8")
            (repo / "tool").write_text(ENV_PYTHON_SHEBANG + body, encoding="utf-8")
            (repo / "tool2").write_text(DIRECT_PYTHON_SHEBANG + body, encoding="utf-8")
            (repo / "run").write_text(SHELL_SCRIPT, encoding="utf-8")
            (repo / "no_shebang").write_text(body, encoding="utf-8")
            (repo / "not_exec").write_text(ENV_PYTHON_SHEBANG + body, encoding="utf-8")
            subprocess.run(["git", "init", "-q", "--template="], cwd=repo, env=env,
                           capture_output=True, timeout=30, check=True)
            subprocess.run(["git", "add", "--chmod=+x", "--", "tool", "tool2", "run", "no_shebang"],
                           cwd=repo, env=env, capture_output=True, timeout=30, check=True)
            subprocess.run(["git", "add", "--chmod=-x", "--", "tool.py", "not_exec"],
                           cwd=repo, env=env, capture_output=True, timeout=30, check=True)
            modes = {path: mode for mode, _, path in tracked_entries(repo, env=env)}  # Six staged fixture entries.
            with mock.patch("tools.checkout_scope.tree.git_environment", return_value=env):
                sources = list(tracked_sources(repo))
        self.assertEqual(modes, {
            "no_shebang": "100755", "not_exec": "100644", "run": "100755",
            "tool": "100755", "tool.py": "100644", "tool2": "100755",
        })
        self.assertEqual(cleanup_findings(sources, (), ENTRY_DATE), [
            f"tool:5 close: {RULE}",
            f"tool.py:4 close: {RULE}",
            f"tool2:5 close: {RULE}",
        ])
        self.assertEqual([path for path, _ in sources], ["tool", "tool.py", "tool2"])  # At most 6 fixture files.

    def test_expired_exception_is_invalid(self) -> None:
        """Accept a category C entry on its entry date and report it expired ten days later."""
        path = "expired.py"
        entry = ExceptionEntry(path, "f.close()", RULE, "planted expiry", "C", ENTRY_DATE)
        source = "try:\n    work()\nfinally:\n    f.close()\n"
        self.assertEqual(cleanup_findings([(path, source)], (entry,), ENTRY_DATE), [])
        expiry = ENTRY_DATE + timedelta(days=10)
        self.assertEqual(cleanup_findings([(path, source)], (entry,), expiry), [
            f"{path} {RULE}: 'f.close()', occurrence 1: expired exception (MEL C, expired {expiry})",
        ])

    def test_future_entered_exception_is_invalid_metadata(self) -> None:
        """Reject an entry entered tomorrow as invalid metadata while accepting one entered today until expiry."""
        path = "future.py"
        source = "try:\n    work()\nfinally:\n    f.close()\n"
        today = ENTRY_DATE
        future = ExceptionEntry(path, "f.close()", RULE, "planted future", "C", today + timedelta(days=1))
        self.assertEqual(cleanup_findings([(path, source)], (future,), today), [
            f"{path} {RULE}: 'f.close()', occurrence 1: invalid exception metadata",
        ])
        current = future._replace(reason="planted today", entered=today)
        expiry = today + timedelta(days=MEL_DAYS["C"])
        for active_day in (today, expiry - timedelta(days=1)):  # Today and the final day before expiry.
            with self.subTest(day=active_day):
                self.assertEqual(cleanup_findings([(path, source)], (current,), active_day), [])
        self.assertEqual(cleanup_findings([(path, source)], (current,), expiry), [
            f"{path} {RULE}: 'f.close()', occurrence 1: expired exception (MEL C, expired {expiry})",
        ])

    def test_tracked_python_preserves_first_error(self) -> None:
        """Fail when any tracked Python file has an unprotected cleanup site without a valid exception."""
        findings = cleanup_findings(tracked_sources(ROOT), EXCEPTIONS, date.today())
        if findings:
            self.fail("\n".join(findings))

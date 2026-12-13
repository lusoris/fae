# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Require a POSIX guard for shebang literals in tracked top-level tests/*.py.

A shebang literal is a str or bytes constant starting with #!, or an f-string
whose first literal part starts with #!.
Format specifier text is ignored.
Scan the body, decorators, defaults and annotations, including type parameters,
of sync and async functions named with a test prefix at module scope or in a
class, including classes nested in other classes or functions.
Findings give the enclosing function and class names in lexical order.

Only the first decorator on the test or on its defining class can qualify,
because the standard test framework does not carry a class skip into a nested class.
Accept unittest.skipUnless with os.name == "posix" or sys.platform != "win32",
or unittest.skipIf with os.name == "nt", os.name != "posix" or sys.platform == "win32".
The call takes exactly two positional arguments, the listed single comparison
using == or != and a non-empty str constant reason.
A bare decorator can name a single-target assignment of such a call directly
in the module body before use, and both modules must be imported before the call.

Check bindings across the whole module for unittest, os, sys and names that
appear as bare decorators and are single targets of module-body assignments
whose values match the listed guard call syntax.
Inspect Name.id, arg.arg, alias.name and alias.asname, function and class names,
ExceptHandler.name, Global and Nonlocal names, MatchAs and MatchStar names,
MatchMapping.rest, keyword.arg, ImportFrom.module, type parameter names and
Attribute.attr for exact identifier matches.
Allow a guarded module name in an unaliased plain import directly in the module
body or as a Name load used as the value of an Attribute load with a public name
(one that does not start with an underscore).
Allow a guarded decorator name only as that one plain assignment target or as
a Name load in the first decorator position.
Any other guarded identifier occurrence disables all guards in the module.
So does any __unittest_skip__ or __unittest_skip_why__ attribute, exact str
constant, or bare Name store or deletion, including an override in a subclass body.
Other constant values do not count as identifier occurrences.

A guard inherited from a base class does not qualify.
The model excludes external rebinding, including wildcard imports from unguarded
modules, rebinding via sys.modules or importlib, and run-time rebinding such as
mock.patch with a qualified string.
Shebangs built at run time and literals outside test functions, including in
nested helper scopes, are outside the model.
Findings are independent of whether the fixture is launched.
"""

from __future__ import annotations

import ast
import textwrap
import unittest
from collections import deque
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from tool_loader import ROOT, load_tool

tree = load_tool("tools/checkout_scope/tree.py")

GUARD_MODULES = {"unittest", "os", "sys"}
GUARD_COMPARISONS = {
    "skipUnless": {("os", "name", ast.Eq, "posix"), ("sys", "platform", ast.NotEq, "win32")},
    "skipIf": {
        ("os", "name", ast.Eq, "nt"),
        ("os", "name", ast.NotEq, "posix"),
        ("sys", "platform", ast.Eq, "win32"),
    },
}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
LEXICAL_SCOPES = (*FUNCTIONS, ast.Lambda, ast.ClassDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)
Function = ast.FunctionDef | ast.AsyncFunctionDef
Definition = Function | ast.ClassDef
SKIP_MARKERS = {"__unittest_skip__", "__unittest_skip_why__"}
IDENTIFIER_FIELDS = {
    "Name": ("id",),
    "arg": ("arg",),
    "alias": ("name", "asname"),
    "FunctionDef": ("name",),
    "AsyncFunctionDef": ("name",),
    "ClassDef": ("name",),
    "ExceptHandler": ("name",),
    "Global": ("names",),
    "Nonlocal": ("names",),
    "MatchAs": ("name",),
    "MatchStar": ("name",),
    "MatchMapping": ("rest",),
    "keyword": ("arg",),
    "ImportFrom": ("module",),
    "TypeVar": ("name",),
    "TypeVarTuple": ("name",),
    "ParamSpec": ("name",),
    "Attribute": ("attr",),
}
SHEBANG = "#!/bin/sh"


def scope_nodes(body: list[ast.AST]) -> Iterator[ast.AST]:
    """Visit nodes in one scope, stopping at nested scope boundaries."""
    pending = deque(body)
    # The full number of AST nodes in the body bounds this traversal.
    for _ in range(sum(1 for statement in body for _ in ast.walk(statement))):
        if not pending:
            break
        node = pending.popleft()
        yield node
        if not isinstance(node, LEXICAL_SCOPES):
            pending.extend(ast.iter_child_nodes(node))


def starts_with_shebang(node: ast.AST) -> bool:
    """Match a str or bytes prefix, including the first literal part of an f-string."""
    if isinstance(node, ast.JoinedStr):
        node = next((part for part in node.values if isinstance(part, ast.Constant)), node)
    if not isinstance(node, ast.Constant):
        return False
    value = node.value
    if isinstance(value, bytes):
        return value.startswith(b"#!")
    return isinstance(value, str) and value.startswith("#!")


def has_shebang(test: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Check a test's own body and signature, including its decorators."""
    roots: list[ast.AST] = [*test.body, *test.decorator_list, test.args, *getattr(test, "type_params", ())]
    if test.returns is not None:
        roots.append(test.returns)
    nodes = tuple(scope_nodes(roots))
    fstring_parts = {part for node in nodes if isinstance(node, ast.JoinedStr) for part in node.values}
    # Exclude format-specifier wrappers, at most one per scoped node.
    fstring_parts.update(
        node.format_spec for node in nodes if isinstance(node, ast.FormattedValue) and node.format_spec is not None
    )
    return any(starts_with_shebang(node) for node in nodes if node not in fstring_parts)


def attribute_name(node: ast.AST) -> tuple[str, str] | None:
    """Return the owner and attribute of a direct name.attribute expression."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.value.id, node.attr
    return None


def guard_condition_module(node: ast.AST) -> str | None:
    """Return the platform module used by an allow-listed unittest skip call."""
    if not isinstance(node, ast.Call) or len(node.args) != 2 or node.keywords:
        return None
    target = attribute_name(node.func)
    if target is None or target[0] != "unittest" or target[1] not in GUARD_COMPARISONS:
        return None
    condition, reason = node.args
    if not isinstance(reason, ast.Constant) or not isinstance(reason.value, str) or not reason.value:
        return None
    if not isinstance(condition, ast.Compare) or len(condition.ops) != 1:
        return None
    attribute = attribute_name(condition.left)
    value = condition.comparators[0]
    if attribute is None or not isinstance(value, ast.Constant) or not isinstance(value.value, str):
        return None
    comparison = (*attribute, type(condition.ops[0]), value.value)
    if comparison in GUARD_COMPARISONS[target[1]]:
        return attribute[0]
    return None


def identifier_names(node: ast.AST) -> Iterator[str]:
    """Yield only AST fields that hold identifiers."""
    for field in IDENTIFIER_FIELDS.get(type(node).__name__, ()):
        value = getattr(node, field)
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            yield from value


def uses_skip_marker(node: ast.AST) -> bool:
    """Match marker attributes, string constants and bare name stores or deletions."""
    if isinstance(node, ast.Attribute):
        return node.attr in SKIP_MARKERS
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and node.value in SKIP_MARKERS
    return isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and node.id in SKIP_MARKERS


def precedes(binding: ast.stmt, use: ast.expr) -> bool:
    """Check whether a statement ends before a decorator expression starts."""
    return (binding.end_lineno, binding.end_col_offset) <= (use.lineno, use.col_offset)


def guard_call_available(node: ast.expr, imports: dict[str, ast.Import]) -> bool:
    """Require the unittest and platform imports before the guard call."""
    platform_module = guard_condition_module(node)
    return platform_module is not None and all(
        name in imports and precedes(imports[name], node) for name in ("unittest", platform_module)
    )


def module_guards(
    module: ast.Module, nodes: tuple[ast.AST, ...],
) -> tuple[dict[str, ast.Import], dict[str, ast.Assign]]:
    """Collect module imports and guard assignments if all guarded occurrences are allowed."""
    bare_decorators = {
        decorator: index
        for node in nodes if isinstance(node, DEFINITIONS)
        for index, decorator in enumerate(node.decorator_list)
        if isinstance(decorator, ast.Name)
    }
    used_names = {decorator.id for decorator in bare_decorators} - GUARD_MODULES
    allowed: set[ast.AST] = set()
    imports: dict[str, ast.Import] = {}
    aliases: dict[str, ast.Assign] = {}
    for statement in module.body:
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                if alias.name in GUARD_MODULES and alias.asname is None:
                    allowed.add(alias)
                    imports.setdefault(alias.name, statement)
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in used_names and target.id not in aliases:
                if guard_condition_module(statement.value) is not None:
                    aliases[target.id] = statement
                    allowed.add(target)

    guarded_names = GUARD_MODULES | aliases.keys()
    allowed.update(decorator for decorator, index in bare_decorators.items() if index == 0 and decorator.id in aliases)
    allowed.update(
        node.value for node in nodes
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and not node.attr.startswith("_")
        and isinstance(node.value, ast.Name) and isinstance(node.value.ctx, ast.Load) and node.value.id in GUARD_MODULES
    )
    for node in nodes:
        if uses_skip_marker(node) or (node not in allowed and not guarded_names.isdisjoint(identifier_names(node))):
            return {}, {}
    return imports, aliases


def has_guard(
    decorators: list[ast.expr], imports: dict[str, ast.Import], aliases: dict[str, ast.Assign],
) -> bool:
    """Check the outermost decorator and any earlier guard assignment it names."""
    for node in decorators[:1]:
        if guard_call_available(node, imports):
            return True
        if isinstance(node, ast.Name) and node.id in aliases:
            assignment = aliases[node.id]
            if precedes(assignment, node) and guard_call_available(assignment.value, imports):
                return True
    return False


def qualified_tests(
    module: ast.Module, node_count: int,
) -> Iterator[tuple[Function, tuple[Definition, ...]]]:
    """Yield module functions and class methods with their enclosing definitions."""
    pending = deque((node, ()) for node in module.body)
    # Each iteration consumes one of at most node_count nodes in the module.
    for _ in range(node_count):
        if not pending:
            break
        node, enclosing = pending.popleft()
        if isinstance(node, DEFINITIONS):
            if isinstance(node, FUNCTIONS) and node.name.startswith("test"):
                if not enclosing or isinstance(enclosing[-1], ast.ClassDef):
                    yield node, enclosing
            pending.extend((child, (*enclosing, node)) for child in node.body)
        else:
            pending.extend((child, enclosing) for child in ast.iter_child_nodes(node))


def source_findings(source: str | bytes, path: str) -> list[str]:
    """Report each unguarded shebang fixture by path and qualified test name."""
    module = ast.parse(source, filename=path)
    nodes = tuple(ast.walk(module))
    imports, aliases = module_guards(module, nodes)
    findings = []
    tests = sorted(qualified_tests(module, len(nodes)), key=lambda entry: entry[0].lineno)
    # Visit at most len(tests) qualified test definitions in source order.
    for test, enclosing in tests:
        if not has_shebang(test):
            continue
        # Check at most two decorator lists: the test and its defining class.
        if any(has_guard(node.decorator_list, imports, aliases) for node in (test, *enclosing[-1:])):
            continue
        name = ".".join(node.name for node in (*enclosing, test))
        findings.append(f"{path}:{test.lineno} {name}: shebang fixture without a platform guard")
    return findings


def repository_findings(root: Path) -> tuple[set[str], list[str]]:
    """Return the tracked top-level Python test paths and their findings."""
    paths = {
        path for _, _, path in tree.tracked_entries(root)
        if path.endswith(".py") and PurePosixPath(path).parent == PurePosixPath("tests")
    }
    findings = []
    for path in sorted(paths):
        findings.extend(source_findings((root / path).read_bytes(), path))
    return paths, findings


class ShebangFixturePlatformTests(unittest.TestCase):
    """Exercise exact guard syntax, module bindings and the tracked test scan."""

    def assert_reported(self, source: str, *expected: str) -> None:
        """Require findings in order, naming the source path and each qualified test."""
        findings = source_findings(source, "fixture.py")
        names = [finding.split(" ", 2)[1].removesuffix(":") for finding in findings]
        self.assertEqual(names, list(expected), findings)
        self.assertTrue(all(finding.startswith("fixture.py:") for finding in findings), findings)

    def test_repository_shebang_fixtures_have_platform_guards(self) -> None:
        """Scan every tracked top-level Python test and require an empty finding list."""
        paths, findings = repository_findings(ROOT)
        tracked_tests = {
            path for _, _, path in tree.tracked_entries(ROOT)
            if len(path.split("/")) == 2 and path.startswith("tests/") and path.endswith(".py")
        }
        self.assertEqual(paths, tracked_tests)
        self.assertEqual(findings, [], "\n".join(findings))

    def test_each_skip_spelling_on_function_and_class(self) -> None:
        """Accept each allow-listed comparison on a test or its immediate class."""
        calls = (
            'unittest.skipUnless(os.name == "posix", "shell fixture")',
            'unittest.skipUnless(sys.platform != "win32", "shell fixture")',
            'unittest.skipIf(os.name == "nt", "shell fixture")',
            'unittest.skipIf(os.name != "posix", "shell fixture")',
            'unittest.skipIf(sys.platform == "win32", "shell fixture")',
        )
        test = f"def test_script():\n    payload = {SHEBANG!r}\n"
        for call in calls:
            decorator = f"@{call}\n"
            for body in (decorator + test, decorator + "class Suite:\n" + textwrap.indent(test, "    ")):
                with self.subTest(call=call, body=body):
                    self.assert_reported("import os, sys, unittest\n" + body)

    def test_plain_assignment_to_skip_call(self) -> None:
        """Accept a uniquely bound decorator name on a test or class."""
        for body in (f"@posix\n{self.fixture()}", f"@posix\nclass Suite:\n{self.fixture_in_class()}"):
            with self.subTest(body=body):
                self.assert_reported(self.alias_source() + body)

    def test_outermost_decorator_controls_guard(self) -> None:
        """A skip guard below another decorator is reported; the same guard as the outermost decorator passes."""
        for definition in (self.fixture(), "class Suite:\n" + self.fixture_in_class()):
            name = "Suite.test_script" if definition.startswith("class") else "test_script"
            direct = f"@{self.skip_call}\n"
            with self.subTest(definition=name):
                self.assert_reported(self.imports + "import inspect\n@inspect.unwrap\n" + direct + definition, name)
                self.assert_reported(self.imports + "import inspect\n" + direct + "@inspect.unwrap\n" + definition)

    def test_subclass_skip_flag_disables_all_guards(self) -> None:
        """A subclass assigning __unittest_skip__ disables the base class guard, so its test is reported."""
        method = self.fixture_in_class()
        source = (
            self.imports + f"@{self.skip_call}\nclass Suite(unittest.TestCase):\n{method}"
            "class Derived(Suite):\n    __unittest_skip__ = False\n"
        )
        self.assert_reported(source, "Suite.test_script")

    def test_skip_marker_attribute_and_string_disable_all_guards(self) -> None:
        """A setattr, attribute load or del naming either unittest skip marker disables every guard in the module."""
        guarded = self.imports + f"@{self.skip_call}\n" + self.fixture()
        for marker in ("__unittest_skip__", "__unittest_skip_why__"):
            for use in (f"setattr(test_script, {marker!r}, False)", f"other.{marker}", f"del {marker}"):
                with self.subTest(use=use):
                    self.assert_reported(guarded + use + "\n", "test_script")

    def test_framework_load_as_alias_disables_all_guards(self) -> None:
        """Binding the test framework module to another name disables both the aliased and the direct guard."""
        aliased_call = self.skip_call.replace("unittest.", "ut.")
        source = self.imports + "ut = unittest\n" + f"@{aliased_call}\n" + self.fixture("test_alias")
        source += f"@{self.skip_call}\n" + self.fixture("test_direct")
        self.assert_reported(source, "test_alias", "test_direct")

    def test_framework_skip_function_cannot_be_replaced(self) -> None:
        """Assigning a lambda to unittest.skipUnless disables the guard that calls it."""
        source = self.imports + "unittest.skipUnless = lambda *a: (lambda f: f)\n"
        self.assert_reported(source + f"@{self.skip_call}\n" + self.fixture(), "test_script")

    def test_local_import_disables_all_guards(self) -> None:
        """An import of os inside a helper function disables the module's guards."""
        source = self.imports + "def helper():\n    import os\n" + f"@{self.skip_call}\n" + self.fixture()
        self.assert_reported(source, "test_script")

    def test_identity_operator_is_not_a_platform_comparison(self) -> None:
        """A guard comparing os.name with `is` instead of `==` does not count, so its test is reported."""
        call = self.skip_call.replace("==", "is")
        self.assert_reported(self.imports + f"@{call}\n" + self.fixture(), "test_script")

    def test_factory_test_class_is_scanned(self) -> None:
        """Test classes built inside a factory function, and classes nested in them, are scanned and reported."""
        nested_class = "class Nested:\n" + self.fixture_in_class()
        factory = (
            "def make_suite():\n    class Suite(unittest.TestCase):\n"
            + textwrap.indent(self.fixture_in_class(), "    ")
            + textwrap.indent(nested_class, "        ")
            + "    return Suite\nExportedSuite = make_suite()\n"
        )
        self.assert_reported(
            "import unittest\n" + factory, "make_suite.Suite.test_script", "make_suite.Suite.Nested.test_script",
        )

    def test_only_defining_class_can_guard_nested_test(self) -> None:
        """Report an outer-class guard on module or factory nested classes, and accept an inner-class guard."""
        nested_class = "class Inner:\n" + self.fixture_in_class()
        guard = f"@{self.skip_call}\n"
        shapes = (
            ("", "Outer.Inner.test_script"),
            ("def factory():\n", "factory.Outer.Inner.test_script"),
        )
        # Cover both module-level and factory-function nested class shapes.
        for header, qualified in shapes:
            # Check an outer-class guard (reported) and a defining inner-class guard (accepted).
            for outer, inner, expected in ((guard, "", (qualified,)), ("", guard, ())):
                with self.subTest(factory=bool(header), outer=bool(outer), inner=bool(inner)):
                    outer_class = outer + "class Outer:\n" + textwrap.indent(inner + nested_class, "    ")
                    body = header + textwrap.indent(outer_class, "    ") if header else outer_class
                    self.assert_reported(self.imports + body, *expected)

    def test_inherited_guard_does_not_count(self) -> None:
        """A guard on a base class does not cover a test defined in an unguarded subclass."""
        source = self.imports + f"@{self.skip_call}\nclass Base:\n    pass\n"
        self.assert_reported(source + "class Child(Base):\n" + self.fixture_in_class(), "Child.test_script")

    def test_only_exact_decorator_calls_qualify(self) -> None:
        """Reject different operands, operators, call targets and nonliteral reasons."""
        calls = {
            "wrong platform": 'unittest.skipUnless(os.name == "darwin", "shell fixture")',
            "wrong polarity": 'unittest.skipIf(os.name == "posix", "shell fixture")',
            "reversed": 'unittest.skipUnless("posix" == os.name, "shell fixture")',
            "identity inequality": 'unittest.skipUnless(sys.platform is not "win32", "shell fixture")',
            "chained": 'unittest.skipUnless(os.name == "posix" == "nt", "shell fixture")',
            "variable": 'unittest.skipUnless(os.name == platform, "shell fixture")',
            "compound": 'unittest.skipUnless(os.name == "posix" and ready, "shell fixture")',
            "different test framework target": 'unittest.skip(os.name == "posix", "shell fixture")',
            "bare call target": 'skipUnless(os.name == "posix", "shell fixture")',
            "empty reason": 'unittest.skipUnless(os.name == "posix", "")',
            "bytes reason": 'unittest.skipUnless(os.name == "posix", b"fixture")',
            "named reason": 'unittest.skipUnless(os.name == "posix", reason)',
            "keyword reason": 'unittest.skipUnless(os.name == "posix", reason="shell fixture")',
        }
        for label, call in calls.items():
            with self.subTest(case=label):
                self.assert_reported(self.imports + f"@{call}\n" + self.fixture(), "test_script")

    def test_only_decorators_guard_the_fixture(self) -> None:
        """Report class and body comparisons, setUp skips, and skips in the test body."""
        cases = {
            "class comparison": ("    supported = os.name == 'posix'\n", ""),
            "class decorator attribute": (f"    posix = {self.skip_call}\n", "    @posix\n"),
            "setUp skip": (
                "    def setUp(self):\n        if os.name == 'nt':\n            self.skipTest('stub')\n", "",
            ),
            "body skip": ("", ""),
        }
        for label, (class_body, decorator) in cases.items():
            with self.subTest(case=label):
                source = self.imports + "class Suite:\n" + class_body + decorator + self.fixture_in_class()
                if label == "body skip":
                    source += "        if os.name == 'nt':\n            self.skipTest('stub')\n"
                self.assert_reported(source, "Suite.test_script")

    def test_decorator_binding_must_be_an_earlier_plain_assignment(self) -> None:
        """Reject annotated, chained, function and later bindings of the decorator."""
        cases = {
            "annotated": self.imports + f"posix: object = {self.skip_call}\n",
            "chained": self.imports + f"posix = other = {self.skip_call}\n",
            "def": self.imports + f"def posix(test):\n    return {self.skip_call}(test)\n",
            "later": self.imports,
        }
        for label, prefix in cases.items():
            with self.subTest(case=label):
                source = prefix + "@posix\n" + self.fixture()
                if label == "later":
                    source += f"posix = {self.skip_call}\n"
                self.assert_reported(source, "test_script")

    def test_disallowed_guard_name_occurrences_invalidate_module_guards(self) -> None:
        """Reject all guards for a disallowed occurrence of a named guard."""
        cases = {
            "lambda": "posix = lambda test: test\n",
            "twice": f"posix = {self.skip_call}\n",
            "load": "other = posix\n",
            "augmented": "posix += other\n",
            "unpacking": "posix, other = pair\n",
            "annotated": "posix: object\n",
            "walrus": "(posix := other)\n",
            "for": "for posix in values:\n    pass\n",
            "with": "with manager() as posix:\n    pass\n",
            "except": "try:\n    pass\nexcept Exception as posix:\n    pass\n",
            "def": "def posix():\n    pass\n",
            "class": "class posix:\n    pass\n",
            "function parameter": "def helper(*, posix):\n    pass\n",
            "lambda parameter": "helper = lambda posix: posix\n",
            "import alias": "import other as posix\n",
            "from import alias": "from other import name as posix\n",
            "from import module": "from posix import other\n",
            "attribute": "other.posix\n",
            "keyword": "other(posix=True)\n",
            "match capture": "match value:\n    case [posix]:\n        pass\n",
            "match star": "match value:\n    case [*posix]:\n        pass\n",
            "match rest": "match value:\n    case {**posix}:\n        pass\n",
            "global": "def helper():\n    global posix\n",
            "nonlocal": "def helper():\n    def nested():\n        nonlocal posix\n",
            "del": "del posix\n",
        }
        for label, rebind in cases.items():
            with self.subTest(case=label):
                named = "@posix\n" + self.fixture("test_named")
                direct = f"@{self.skip_call}\n" + self.fixture("test_direct")
                self.assert_reported(self.alias_source() + rebind + named + direct, "test_named", "test_direct")

    def test_named_guard_in_inner_decorator_position_disables_all_guards(self) -> None:
        """A named guard used below another decorator disables every guard, the direct one included."""
        named = "@other\n@posix\n" + self.fixture("test_named")
        direct = f"@{self.skip_call}\n" + self.fixture("test_direct")
        self.assert_reported(self.alias_source() + named + direct, "test_named", "test_direct")

    def test_unused_assignment_name_is_outside_the_binding_check(self) -> None:
        """Reassigning the guard name after its one binding, without using it, leaves the direct guard valid."""
        self.assert_reported(self.alias_source() + "posix = other\n" + f"@{self.skip_call}\n" + self.fixture())

    def test_framework_and_platform_bindings_are_checked_module_wide(self) -> None:
        """Reject all guards when a protected module name is used outside the allow-list."""
        cases = {
            "aliased test framework": "import unittest as ut\n",
            "aliased platform module": "import os as platform\n",
            "protected import target": "import other as sys\n",
            "from import": "from other import os as platform\n",
            "wildcard import from guarded module": "from os import *\n",
            "assignment": "sys = other\n",
            "class assignment": "class Other:\n    unittest = other\n",
            "parameter": "def helper(os):\n    pass\n",
            "attribute store": "unittest.skipUnless = lambda *args: lambda test: test\n",
            "attribute delete": "del os.name\n",
            "private attribute load": "unittest.__dict__\n",
            "protected attribute spelling": "other.os\n",
            "protected keyword spelling": "other(os=True)\n",
        }
        for label, binding in cases.items():
            with self.subTest(case=label):
                self.assert_reported(self.imports + binding + f"@{self.skip_call}\n" + self.fixture(), "test_script")

        aliased_call = self.skip_call.replace("unittest.", "ut.")
        aliased = f"import os\nimport unittest as ut\n@{aliased_call}\n"
        self.assert_reported(aliased + self.fixture(), "test_script")

    def test_type_parameter_names_are_guarded(self) -> None:
        """A type parameter named os, *os or **os rebinds a protected name and disables the module's guards."""
        if not hasattr(ast, "TypeVar"):
            self.skipTest("Type parameters require Python 3.12")
        for parameter in ("os", "*os", "**os"):
            with self.subTest(parameter=parameter):
                source = self.imports + f"def helper[{parameter}]():\n    pass\n"
                self.assert_reported(source + f"@{self.skip_call}\n" + self.fixture(), "test_script")

    def test_out_of_model_rebinding_and_other_constants(self) -> None:
        """Out-of-model rebinding, a star import and protected names in constants leave the guard valid."""
        source = (
            self.imports + "import sys, importlib\nfrom other import *\n"
            "sys.modules['os'] = other\n"
            "importlib.import_module('unittest').skipUnless = other\n"
            "mock.patch('unittest.skipUnless', other)\n"
            "labels = ('os', 'unittest', 'posix', b'__unittest_skip__')\n"
        )
        self.assert_reported(source + f"@{self.skip_call}\n" + self.fixture())

    def test_guard_imports_must_precede_use(self) -> None:
        """Require earlier direct imports of unittest and the platform module in use."""
        body = f"@{self.skip_call}\n" + self.fixture()
        for source in (body, "import unittest\n" + body, body + self.imports):
            with self.subTest(source=source):
                self.assert_reported(source, "test_script")

    def test_platform_import_must_precede_named_guard_assignment(self) -> None:
        """Report a test whose named guard is assigned before the os module is imported."""
        source = f"import unittest\nposix = {self.skip_call}\nimport os\n@posix\n"
        self.assert_reported(source + self.fixture(), "test_script")

    def test_process_call_spellings_do_not_affect_findings(self) -> None:
        """Report an unguarded literal with a helper, asyncio alias, or imported os launcher."""
        cases = (
            ("def helper(path):\n    subprocess.run([path], timeout=1)\n", "    helper(payload)\n"),
            ("import asyncio as a\n", "    a.wait_for(a.create_subprocess_exec(payload), timeout=1)\n"),
            ("from os import spawnv as launch\n", "    launch(0, payload, [payload])\n"),
        )
        for prefix, call in cases:
            with self.subTest(call=call):
                suite = "class Suite:\n" + textwrap.indent(self.fixture() + call, "    ")
                self.assert_reported(prefix + suite, "Suite.test_script")

    def test_literals_in_body_defaults_annotations_and_decorators(self) -> None:
        """Report each literal form and each checked part of a test definition."""
        cases = {
            "str": self.fixture(),
            "bytes": f"def test_script():\n    payload = {SHEBANG.encode()!r}\n",
            "f-string": f"def test_script():\n    payload = f'{SHEBANG}{{exe}}'\n",
            "f-string first literal part": f"def test_script():\n    payload = f'{{prefix}}{SHEBANG}'\n",
            "argument default": f"def test_script(payload={SHEBANG!r}):\n    pass\n",
            "keyword default": f"def test_script(*, payload={SHEBANG!r}):\n    pass\n",
            "argument annotation": f"def test_script(payload: {SHEBANG!r}):\n    pass\n",
            "return annotation": f"def test_script() -> {SHEBANG!r}:\n    pass\n",
            "decorator": f"@other({SHEBANG!r})\ndef test_script():\n    pass\n",
            "test prefix": self.fixture("testScript"),
        }
        for label, source in cases.items():
            with self.subTest(case=label):
                self.assert_reported(source, "testScript" if label == "test prefix" else "test_script")
        if hasattr(ast, "TypeVar"):
            self.assert_reported(f"def test_script[T: {SHEBANG!r}]():\n    pass\n", "test_script")

    def test_async_method_is_reported(self) -> None:
        """Report a shebang in an async test method."""
        source = "class Suite:\n" + textwrap.indent("async " + self.fixture(), "    ")
        self.assert_reported(source, "Suite.test_script")

    def test_fstring_format_specifier_text_is_ignored(self) -> None:
        """Ignore #! in format specifier text; report the outer first literal part and a spec expression literal."""
        source = (
            'def test_specifier_text():\n    x = f"{1:#!}"\n'
            f'def test_outer_literal():\n    x = f"{{1:#!}}{SHEBANG}"\n'
            f'def test_specifier_expression():\n    x = f"{{1:{{{SHEBANG!r}}}}}"\n'
        )
        self.assert_reported(source, "test_outer_literal", "test_specifier_expression")

    def test_same_method_name_in_two_classes_is_qualified(self) -> None:
        """Keep a class guard local to the class carrying it."""
        method = self.fixture_in_class()
        source = self.imports + f"@{self.skip_call}\nclass Guarded:\n{method}class Unguarded:\n{method}"
        self.assert_reported(source, "Unguarded.test_script")

    def test_literals_outside_test_scope_are_ignored(self) -> None:
        """Ignore unrelated scopes, later literal parts and prefixes composed at runtime."""
        source = (
            f"payload = {SHEBANG!r}\n"
            f"def helper():\n    subprocess.run([{SHEBANG!r}], timeout=1)\n"
            f"class Suite:\n    payload = {SHEBANG!r}\n"
            f"    def setUp(self):\n        self.script = {SHEBANG!r}\n"
            "    def test_script(self):\n"
            f"        def test_nested_function():\n            return {SHEBANG!r}\n"
            f"        late = f'prefix {{value}}{SHEBANG}'\n"
            f"        built = '#' + {SHEBANG[1:]!r}\n"
        )
        self.assert_reported(source)

    def test_literal_inside_lambda_is_outside_outer_test_scope(self) -> None:
        """Do not report an outer test whose only shebang literal is inside a lambda."""
        self.assert_reported(f"def test_outer():\n    build = lambda: {SHEBANG!r}\n")

    def test_literal_inside_nested_class_is_outside_outer_test_scope(self) -> None:
        """Do not report an outer test whose only shebang literal is inside a nested class."""
        self.assert_reported(f"def test_outer():\n    class Fixture:\n        payload = {SHEBANG!r}\n")

    imports = "import os, unittest\n"
    skip_call = 'unittest.skipUnless(os.name == "posix", "shell fixture")'

    def alias_source(self) -> str:
        """Build a fixture module prefix with a single named guard binding."""
        return self.imports + f"posix = {self.skip_call}\n"

    def fixture(self, name: str = "test_script") -> str:
        """Create a test with a literal shell fixture in its body."""
        return f"def {name}():\n    payload = {SHEBANG!r}\n"

    def fixture_in_class(self) -> str:
        """Indent the test fixture for use as a class method."""
        return textwrap.indent(self.fixture(), "    ")

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint test refusing unescaped trailing '$' in non-MULTILINE match and search regexes.

Rule: do not pass a regex ending in an unescaped '$' (including right before closing ')')
to re.match, re.search, or a compiled pattern's .match/.search unless MULTILINE is enabled;
use fullmatch without '$', or anchor with '\Z'.

Flags evaluation: a flags expression is evaluated to an int over int constants (not bool),
re.<NAME> and bare <NAME> members of re.RegexFlag, binary |, &, ^, + and unary ~, up to
MAX_FLAG_NODES ast.expr nodes (operators, attributes and leaves count as one node each;
ast.Load and operator tokens do not). Anything else (a variable, a call, a subscript, an
unsupported operator, or more than MAX_FLAG_NODES nodes) makes the expression unknown, and
an unknown expression is NOT exempt: the call is reported.

Oracle (Python stdlib re documentation): '$' matches the end of the string OR just before
the newline at the end of the string in default single-line mode, so re.match(r"^a$", "a\n")
matches, whereas re.fullmatch(r"a", "a\n") and re.match(r"a\Z", "a\n") return None.
"""

from __future__ import annotations

import ast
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
INLINE_FLAG_PREFIX = re.compile(r"\A(?:\(\?[aiLmsux]+\))+")
CHECKED_METHODS = ("match", "search")
FINDING_MESSAGE = (
    r"pattern ends in $, which also matches before a trailing newline; "
    r"use fullmatch without $, or \Z"
)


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
    for _ in range(MAX_WALK_NODES):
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


def eval_flag_step(node: ast.expr, stack: list[object], re_module: object) -> bool:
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
        if node.id == "re":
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


def eval_flag_expr(flags: ast.expr) -> int | None:
    """Evaluate flags to an int via a bounded post-order stack, or None if unknown."""
    nodes = flag_expr_nodes(flags)
    if len(nodes) > MAX_FLAG_NODES:
        return None
    re_module = object()
    stack: list[object] = []
    for node in nodes:
        if not eval_flag_step(node, stack, re_module):
            return None
    if len(stack) == 1 and isinstance(stack[0], int):
        return stack[0]
    return None


def multiline(pattern: str, flags: ast.expr | None) -> bool:
    """Return True when an inline flag group or known flags expression sets re.MULTILINE."""
    inline = INLINE_FLAG_PREFIX.match(pattern)
    if inline is not None and "m" in inline.group(0):
        return True
    if flags is None:
        return False
    value = eval_flag_expr(flags)
    return value is not None and (value & int(re.MULTILINE)) != 0


def is_re_attr(func: ast.expr, attrs: tuple[str, ...]) -> bool:
    """Return True when func is an attribute access re.<name> with name in attrs."""
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "re"
        and func.attr in attrs
    )


def is_dollar_regex_call(call: ast.Call, flags_index: int) -> bool:
    """Return True when call's pattern is a string constant ending in '$' without MULTILINE."""
    pattern_arg = extract_arg(call, 0, "pattern")
    if not (isinstance(pattern_arg, ast.Constant) and isinstance(pattern_arg.value, str)):
        return False
    flags_arg = extract_arg(call, flags_index, "flags")
    return pattern_ends_in_dollar(pattern_arg.value) and not multiline(pattern_arg.value, flags_arg)


def assign_targets_and_call(node: ast.AST) -> tuple[list[ast.expr], ast.Call | None]:
    """Return (targets, call) when node binds a Call via Assign or AnnAssign."""
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
        return node.targets, node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.value, ast.Call):
        return [node.target], node.value
    return [], None


def compiled_dollar_names(tree: ast.AST) -> set[str]:
    """Return variable names bound in any scope to a non-MULTILINE '$'-ending re.compile."""
    names: set[str] = set()
    for node in ast.walk(tree):
        targets, call = assign_targets_and_call(node)
        if call is not None and is_re_attr(call.func, ("compile",)) and is_dollar_regex_call(call, 1):
            names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def is_inline_compiled_dollar_call(call: ast.Call) -> bool:
    """Return True when call invokes .match/.search on an inline '$'-ending re.compile."""
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr in CHECKED_METHODS
        and isinstance(call.func.value, ast.Call)
        and is_re_attr(call.func.value.func, ("compile",))
        and is_dollar_regex_call(call.func.value, 1)
    )


def findings(source: str, path: str) -> list[str]:
    """Return formatted lint findings for '$'-anchored match/search calls in source."""
    tree = ast.parse(source, filename=path)
    flagged_names = compiled_dollar_names(tree)
    hits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        r1 = is_re_attr(node.func, CHECKED_METHODS) and is_dollar_regex_call(node, 2)
        r2 = (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in flagged_names
            and node.func.attr in CHECKED_METHODS
        )
        r3 = is_inline_compiled_dollar_call(node)
        if r1 or r2 or r3:
            hits.append((node.lineno, node.col_offset, f"{path}:{node.lineno}: {FINDING_MESSAGE}"))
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


class RepoTests(unittest.TestCase):
    """Every git-tracked Python file in the repository satisfies the '$' anchor rule."""

    def test_tracked_python_files_have_no_unanchored_dollar_match_or_search(self) -> None:
        """All tracked '*.py' files within the 2 MiB cap produce zero findings."""
        self.maxDiff = None
        paths = tracked_python_paths()
        all_findings, skipped = scan_paths(ROOT, paths, MAX_FILE_BYTES)
        msg = "; ".join(skipped) if skipped else None
        self.assertEqual(all_findings, [], msg)


if __name__ == "__main__":
    unittest.main()

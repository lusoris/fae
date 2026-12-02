# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Lint test refusing unescaped trailing '$' in non-MULTILINE match and search regexes.

Rule: do not pass a regex ending in an unescaped '$' (including right before closing ')')
to re.match, re.search, or a compiled pattern's .match/.search unless MULTILINE is enabled;
use fullmatch without '$', or anchor with '\Z'.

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
INLINE_FLAG_PREFIX = re.compile(r"\A(?:\(\?[aiLmsux]+\))+")
MULTILINE_FLAG_NAMES = frozenset({"M", "MULTILINE"})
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


def multiline(pattern: str, flags: ast.expr | None) -> bool:
    """Return True when an inline flag group or flags AST expression enables MULTILINE."""
    inline = INLINE_FLAG_PREFIX.match(pattern)
    if inline is not None and "m" in inline.group(0):
        return True
    if flags is None:
        return False
    for node in ast.walk(flags):
        if isinstance(node, ast.Attribute) and node.attr in MULTILINE_FLAG_NAMES:
            return True
        if isinstance(node, ast.Name) and node.id in MULTILINE_FLAG_NAMES:
            return True
    return False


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
        if r1 or r2:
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


class BoundaryTests(unittest.TestCase):
    """Minimal patterns, whole-AST re-binding semantics and file size cap boundaries."""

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


class OracleTests(unittest.TestCase):
    """Verify the Python re '$' vs fullmatch / '\\Z' premise on the running interpreter."""

    def test_dollar_matches_before_trailing_newline_while_fullmatch_and_z_do_not(self) -> None:
        r"""re.match(r'^a$', 'a\n') is truthy; re.fullmatch(r'a', 'a\n') and re.match(r'a\Z', 'a\n') are None."""
        dollar_anchored = r"^a$"
        self.assertIsNotNone(re.match(dollar_anchored, "a\n"))
        self.assertIsNone(re.fullmatch(r"a", "a\n"))
        self.assertIsNone(re.match(r"a\Z", "a\n"))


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

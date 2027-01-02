# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check each Semgrep file exclusion against its exact path, lifetime and findings."""

import ast
import contextlib
import datetime as dt
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock as mock
from typing import Callable, NoReturn

import scope_helpers
import tool_loader

scan = tool_loader.load_tool("tools/semgrep_scan/scan.py")
IMPORT_SETTINGS = tuple(sorted(scan.tree.PYTHON_IMPORT_SETTINGS))
# The comprehension visits at most len(os.environ) inherited variables.
FIXTURE_ENV = {
    key: value for key, value in os.environ.items()
    if not key.startswith("GIT_") and key not in scan.tree.PYTHON_IMPORT_SETTINGS
}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
ROOT = pathlib.Path(__file__).resolve().parent.parent
EXCEPTIONS = ROOT / ".config" / "semgrep" / "exceptions.json"
INLINE_EXCEPTIONS = ROOT / ".config" / "semgrep" / "inline-exceptions.json"
OVERRIDES = ROOT / ".config" / "semgrep" / "overrides.txt"
SEMGREP_VERSION = re.compile(
    r"\bsemgrep(?:\[[\w., -]{1,64}\]|)[^\w\r\n]{0,8}v?[0-9]{1,16}\.[0-9]{1,16}",
    re.IGNORECASE,
)
MAX_FINDINGS = 65_536
MAX_AST_NODES = 32_768
posix_stub = unittest.skipUnless(
    os.name == "posix",
    "the stub executable is a shebang script that only POSIX launches, "
    "and the step it stands in for runs on the Linux runner",
)
TODAY = dt.date(2026, 12, 3)
# A workflow whose block run value starts on line 6 after a commented line.
RUN_INDENT = " " * 10
WORKFLOW_RUN_HEAD = "# python3 tools/check.txt\njobs:\n  j:\n    steps:\n      - run: |\n" + RUN_INDENT
PLANTED_PATH = "tools/fs25_census/census.py"
PLANTED_RULE = "use-defused-xml"
PYTHON_SHEBANG = "#!/usr/bin/env python3\n"
MCP_CONFLICT = "semgrep 1.188.0 has requirement mcp==1.29.0, but you have mcp 1.30.0."
WCMATCH_CONFLICT = "semgrep 1.188.0 has requirement wcmatch~=8.3, but you have wcmatch 13.0."
DEFAULT_INSTALLED_PACKAGES = (
    {"name": "semgrep", "version": "1.188.0"},
    {"name": "mcp", "version": "1.30.0"},
    {"name": "wcmatch", "version": "13.0"},
)
EXPECTED_SUFFIXLESS_TEXT = (
    ".agents/skills/adhd-format/LICENSE",
    ".agents/skills/caveman/LICENSE",
    ".agents/skills/social-text/LICENSE",
    ".clang-tidy",
    ".claude/skills/adhd-format/LICENSE",
    ".claude/skills/caveman/LICENSE",
    ".claude/skills/social-text/LICENSE",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    ".windsurfrules",
    "LICENSE",
    "Makefile",
    "handoff/evidence/recent/FAE-v0.43-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.44-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.45-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.46-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.47-delta/SHA256SUMS",
)


def tracked_paths(cwd: pathlib.Path = ROOT) -> set[str]:
    """Return the paths recorded in the index through the shared reader."""
    with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV):
        entries = scan.tree.tracked_entries(cwd)
    # The comprehension visits at most len(entries) index entries.
    return {path for _, _, path in entries}


def stage_fixture(root: pathlib.Path, paths: list[str]) -> None:
    """Create an isolated Git index containing the requested fixture files."""
    subprocess.run(
        ["git", "init", "-q", "--template="], cwd=root, env=FIXTURE_ENV, timeout=30, check=True,
    )
    subprocess.run(
        ["git", "add", "--", *paths], cwd=root, env=FIXTURE_ENV, timeout=30, check=True,
    )


def rules_fault(path: str, documented: set[str], observed: set[str]) -> list[str]:
    """Compare the documented rule IDs with all findings on a single path."""
    if not observed:
        return [f"{path}: remove this exception because the pinned rules report no findings"]
    if documented != observed:
        return [f"{path}: listed rules {sorted(documented)} differ from findings {sorted(observed)}"]
    return []


def findings_by_path(rows: list[dict]) -> dict[str, set[str]]:
    """Group the reported rule IDs by target within a fixed row limit."""
    if len(rows) > MAX_FINDINGS:
        raise ValueError(f"Semgrep report exceeds {MAX_FINDINGS} findings")
    by_path: dict[str, set[str]] = {}
    # The report contains at most MAX_FINDINGS rows.
    for row in rows:
        by_path.setdefault(row["path"], set()).add(row["check_id"])
    return by_path


def valid_entry() -> dict:
    """Return a sample exception with a 120-day duration."""
    return {
        "path": PLANTED_PATH,
        "rules": [PLANTED_RULE],
        "reason": "Fixture for exception scope.",
        "category": "D",
        "entered": "2026-12-03",
        "expires": "2027-04-02",
    }


def install_step() -> str:
    """Return the Semgrep install step block from the workflow file."""
    workflow = (ROOT / ".github/workflows/semgrep.yml").read_text(encoding="utf-8")
    install = workflow.split("- name: Install Semgrep from the hash-locked requirements", 1)[1]
    return install.split("- name:", 1)[0]


def install_pip_check_script() -> str:
    """Extract the dedented inline Python script from the Semgrep install step."""
    after_open = install_step().split('python3 -I - "$venv_python" <<\'PY\'\n', 1)[1]
    raw_body = after_open.split(f"\n{RUN_INDENT}PY\n", 1)[0]
    return textwrap.dedent(raw_body) + "\n"


def step_expected_requirements() -> list[tuple[str, str]]:
    """Extract the literal (package, requirement) pairs from EXPECTED_REQUIREMENTS in the install step."""
    script = install_pip_check_script()
    block = re.search(r"EXPECTED_REQUIREMENTS = \((.+?)\)\n", script)
    if block is None:
        raise AssertionError("EXPECTED_REQUIREMENTS tuple is missing from install step script")
    matches = re.findall(r'\("([a-z0-9]+)", "([^"\n]+)"\)', block.group(1))
    if not matches or len(matches) > 16:
        raise AssertionError(f"unexpected expected-requirement matches: {matches!r}")
    return matches


def run_install_pip_check(
    returncode: int,
    lines: list[str],
    packages: list[dict[str, str]] | None = None,
    overrides_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the install step's inline Python against a POSIX #! venv-python stub and fixture overrides.txt.

    The stub refuses inherited GIT_ variables, a second pip list call, and unknown argv. Requires POSIX
    (os.name == 'posix') because the inline script launches venv-python directly as an executable.
    """
    script = install_pip_check_script()
    installed = list(DEFAULT_INSTALLED_PACKAGES) if packages is None else packages
    overrides = OVERRIDES.read_text(encoding="utf-8") if overrides_text is None else overrides_text
    with tempfile.TemporaryDirectory() as temp:
        directory = pathlib.Path(temp)
        overrides_file = directory / ".config" / "semgrep" / "overrides.txt"
        overrides_file.parent.mkdir(parents=True)
        overrides_file.write_text(overrides, encoding="utf-8")
        (directory / "outcome.json").write_text(
            json.dumps({"returncode": returncode, "lines": lines, "packages": installed}),
            encoding="utf-8",
        )
        venv_python = directory / "venv-python"
        venv_python.write_text(
            f"#!{sys.executable} -I\n"
            "import json, os, pathlib, sys\n"
            "# The comprehension visits at most len(os.environ) inherited variables.\n"
            "if [key for key in os.environ if key.startswith('GIT_')]:\n"
            "    raise SystemExit('inherited GIT_ variable reached venv python')\n"
            "root = pathlib.Path(__file__).parent\n"
            "payload = json.loads((root / 'outcome.json').read_text(encoding='utf-8'))\n"
            "pip_list_argv = ['-I', '-m', 'pip', 'list', '--format=json', '--disable-pip-version-check']\n"
            "if sys.argv[1:] == pip_list_argv:\n"
            "    marker = root / 'pip-list.called'\n"
            "    if marker.exists():\n"
            "        raise SystemExit('pip list called more than once')\n"
            "    marker.write_text('1', encoding='utf-8')\n"
            "    sys.stdout.write(json.dumps(payload['packages']) + '\\n')\n"
            "    sys.stdout.flush()\n"
            "    raise SystemExit(0)\n"
            "if sys.argv[1:] != ['-I', '-m', 'pip', 'check']:\n"
            "    raise SystemExit(f'unexpected argv: {sys.argv[1:]!r}')\n"
            "# The fixture supplies len(payload['lines']) output lines.\n"
            "for line in payload['lines']:\n"
            "    sys.stdout.write(line + '\\n')\n"
            "sys.stdout.flush()\n"
            "raise SystemExit(payload['returncode'])\n",
            encoding="utf-8",
        )
        venv_python.chmod(0o755)
        return subprocess.run(
            [sys.executable, "-I", "-", str(venv_python)], input=script, cwd=directory, env=FIXTURE_ENV,
            capture_output=True, text=True, timeout=30, check=False,
        )


def call_name(node: ast.AST) -> str:
    """Return the called identifier or attribute name for an AST Call node, else ''."""
    if not isinstance(node, ast.Call):
        return ""
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def bounded_ast_nodes(root: ast.AST, limit: int = MAX_AST_NODES) -> list[ast.AST]:
    """Return all syntax nodes at or under root in pre-order within a fixed node cap."""
    stack: list[ast.AST] = [root]
    nodes: list[ast.AST] = []
    # Pop at most limit syntax nodes before rejecting an oversized AST.
    for _ in range(limit):
        if not stack:
            return nodes
        node = stack.pop()
        nodes.append(node)
        stack.extend(reversed(list(ast.iter_child_nodes(node))))
    if stack:
        raise ValueError(f"AST exceeds {limit} nodes")
    return nodes


def is_shebang_constant(node: ast.AST) -> bool:
    """Return whether node is a str or bytes literal starting with #!."""
    if not isinstance(node, ast.Constant):
        return False
    return (
        (isinstance(node.value, str) and node.value.startswith("#!"))
        or (isinstance(node.value, bytes) and node.value.startswith(b"#!"))
    )


def is_stub_launcher_ref(node: ast.AST) -> bool:
    """Return whether node names PATH (as a string literal or keyword) or subprocess."""
    if isinstance(node, ast.Constant) and node.value == "PATH":
        return True
    if isinstance(node, ast.keyword) and node.arg == "PATH":
        return True
    return isinstance(node, ast.Name) and node.id == "subprocess"


def launches_shebang_stub(func: ast.FunctionDef | ast.AsyncFunctionDef, limit: int = MAX_AST_NODES) -> bool:
    """Return whether func calls run_install_pip_check or pairs a chmod #! literal with PATH or subprocess."""
    has_shebang = False
    has_chmod = False
    has_launcher = False
    # Scan at most limit syntax nodes in func for stub creation and execution.
    for node in bounded_ast_nodes(func, limit=limit):
        name = call_name(node)
        if name == "run_install_pip_check":
            return True
        has_shebang = has_shebang or is_shebang_constant(node)
        has_chmod = has_chmod or name == "chmod"
        has_launcher = has_launcher or is_stub_launcher_ref(node)
    return has_shebang and has_chmod and has_launcher


def has_posix_stub_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    """Return whether node carries @posix_stub in its decorator list."""
    # Check at most len(node.decorator_list) decorators on node.
    return any(isinstance(dec, ast.Name) and dec.id == "posix_stub" for dec in node.decorator_list)


def audit_shebang_stub_decorators(source: str, limit: int = MAX_AST_NODES) -> tuple[list[str], list[str]]:
    """Return (marked_tests, faults) checking @posix_stub placement across classes and functions within limit."""
    nodes = bounded_ast_nodes(ast.parse(source), limit=limit)
    marked: list[str] = []
    faults: list[str] = []
    # Visit at most limit syntax nodes in pre-order to inspect every class and function.
    for node in nodes:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        decorated = has_posix_stub_decorator(node)
        needs_decorator = (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
            and launches_shebang_stub(node, limit=limit)
        )
        if needs_decorator and not decorated:
            faults.append(f"{node.name}: missing @posix_stub")
        elif decorated and not needs_decorator:
            faults.append(f"{node.name}: unexpected @posix_stub")
        elif decorated:
            marked.append(node.name)
    return marked, faults


class SemgrepScopeTests(unittest.TestCase):
    """Check live exceptions and exercise malformed, stale and boundary cases."""

    def setUp(self) -> None:
        """Remove inherited Python import settings via scope_helpers.clear_import_settings."""
        scope_helpers.clear_import_settings(self, IMPORT_SETTINGS)

    def test_setup_clears_every_import_setting_and_cleanup_restores_them(self) -> None:
        """Every setting in IMPORT_SETTINGS is removed for the case, restored on cleanup, and bounded."""
        planted = {name: f"planted-{name}" for name in IMPORT_SETTINGS}
        with mock.patch.dict(os.environ, {**planted, "BULLSHIFT_KEEP_VAR": "kept"}):
            probe = unittest.FunctionTestCase(lambda: None)
            scope_helpers.clear_import_settings(probe, IMPORT_SETTINGS)
            self.assertEqual(set(IMPORT_SETTINGS) & set(os.environ), set())
            self.assertEqual(os.environ["BULLSHIFT_KEEP_VAR"], "kept")
            probe.doCleanups()
            self.assertEqual({name: os.environ[name] for name in IMPORT_SETTINGS}, planted)
        over_limit = tuple(f"V_{idx}" for idx in range(scope_helpers.MAX_SETTINGS + 1))
        with self.assertRaises(ValueError):
            scope_helpers.clear_import_settings(unittest.FunctionTestCase(lambda: None), over_limit)

    def test_repository_exceptions_have_valid_scope(self) -> None:
        """Every configured exception names one tracked file and is currently valid."""
        today = dt.date.today()
        tracked = tracked_paths()
        # There are two repository exception lists.
        for manifest in (EXCEPTIONS, INLINE_EXCEPTIONS):
            with self.subTest(manifest=manifest.name):
                entries = json.loads(manifest.read_text(encoding="utf-8"))
                self.assertEqual(scan.scope_faults(entries, today, tracked, ROOT), [])

    def test_inline_exceptions_require_both_path_and_rule(self) -> None:
        """Only findings with an exact listed path and rule can be suppressed."""
        allowed = {"path": PLANTED_PATH, "check_id": PLANTED_RULE}
        other_path = dict(allowed, path="p.py")
        other_rule = dict(allowed, check_id="eval-detected")
        entries = [valid_entry()]
        self.assertEqual(scan.unlisted_inline_findings([allowed], entries), [])
        self.assertEqual(
            scan.unlisted_inline_findings([allowed, other_path, other_rule], entries),
            [other_path, other_rule],
        )
        self.assertEqual(scan.unlisted_inline_findings([], entries), [])

    def test_missing_and_empty_fields_are_refused(self) -> None:
        """Every missing or empty field produces an exact diagnostic."""
        tracked = {PLANTED_PATH}
        schema_fault = "exceptions[0]: expected exactly path, rules, reason, category, entered and expires"
        # FIELDS has six members.
        for field in scan.FIELDS:
            with self.subTest(field=field):
                entry = valid_entry()
                del entry[field]
                self.assertEqual(scan.scope_faults([entry], TODAY, tracked, ROOT), [schema_fault])
                entry = valid_entry()
                entry[field] = [] if field == "rules" else " "
                suffix = (
                    "expected 1 to 32 distinct literal rule IDs" if field == "rules"
                    else "expected a non-blank string"
                )
                self.assertEqual(scan.scope_faults([entry], TODAY, tracked, ROOT), [f"exceptions[0].{field}: {suffix}"])

    def test_globs_directories_and_untracked_paths_are_refused(self) -> None:
        """Tracked globs and directories still fail, as does a regular file absent from the index."""
        cases = (
            ("tools/*.py", {"tools/*.py"}, "expected one literal repository-relative file path"),
            ("tools/../README.md", {"tools/../README.md"}, "expected one literal repository-relative file path"),
            ("tools", {"tools"}, "not a tracked regular file: tools"),
            (PLANTED_PATH, set(), f"not a tracked regular file: {PLANTED_PATH}"),
        )
        # There are four invalid path cases.
        for path, tracked, fault in cases:
            with self.subTest(path=path):
                self.assertEqual(
                    scan.scope_faults([dict(valid_entry(), path=path)], TODAY, tracked, ROOT),
                    [f"exceptions[0].path: {fault}"],
                )

    def test_duplicate_paths_and_rule_ids_are_refused(self) -> None:
        """Repeated files and repeated rule identifiers produce separate diagnostics."""
        entry = valid_entry()
        tracked = {PLANTED_PATH}
        self.assertEqual(scan.scope_faults([entry], TODAY, tracked, ROOT), [])
        self.assertEqual(
            scan.scope_faults([entry, entry], TODAY, tracked, ROOT),
            [f"exceptions[1].path: repeated file: {PLANTED_PATH}"],
        )
        duplicate = dict(entry, rules=[PLANTED_RULE, PLANTED_RULE])
        self.assertEqual(
            scan.scope_faults([duplicate], TODAY, tracked, ROOT),
            ["exceptions[0].rules: expected 1 to 32 distinct literal rule IDs"],
        )

    def test_exception_path_count_boundary(self) -> None:
        """Accept 64 distinct tracked exception paths and refuse 65."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            # The fixture contains exactly 65 distinct files.
            paths = [f"source-{index}.py" for index in range(65)]
            # There are 65 fixture paths to write.
            for path in paths:
                (root / path).touch()
            # There are 65 paths, with one exception entry per path.
            entries = [dict(valid_entry(), path=path) for path in paths]
            self.assertEqual(scan.scope_faults(entries[:64], TODAY, set(paths), root), [])
            self.assertEqual(scan.scope_faults(entries, TODAY, set(paths), root), [
                "exceptions: expected a list of at most 64 entries",
            ])

    def test_exception_rule_count_boundary(self) -> None:
        """Accept 32 distinct rule IDs in an exception and refuse 33."""
        # The fixture contains exactly 33 distinct rule IDs.
        rules = [f"rule-{index}" for index in range(33)]
        tracked = {PLANTED_PATH}
        self.assertEqual(scan.scope_faults([dict(valid_entry(), rules=rules[:32])], TODAY, tracked, ROOT), [])
        self.assertEqual(scan.scope_faults([dict(valid_entry(), rules=rules)], TODAY, tracked, ROOT), [
            "exceptions[0].rules: expected 1 to 32 distinct literal rule IDs",
        ])

    def test_category_intervals_and_expiry_boundaries(self) -> None:
        """Exact B, C and D intervals pass and A accepts any later stated date."""
        tracked = {PLANTED_PATH}
        cases = (("A", 1), ("B", 3), ("C", 10), ("D", 120))
        # There are four MEL categories.
        for category, days in cases:
            with self.subTest(category=category):
                expiry = TODAY + dt.timedelta(days=days)
                entry = dict(valid_entry(), category=category, expires=expiry.isoformat())
                self.assertEqual(scan.scope_faults([entry], TODAY, tracked, ROOT), [])
                self.assertEqual(scan.scope_faults([entry], expiry, tracked, ROOT), [])
                tomorrow = expiry + dt.timedelta(days=1)
                self.assertEqual(
                    scan.scope_faults([entry], tomorrow, tracked, ROOT),
                    [f"exceptions[0].expires: expired on {expiry} (today is {tomorrow})"],
                )
                short = dict(entry, expires=(expiry - dt.timedelta(days=1)).isoformat())
                reason = (
                    f"category {category} requires {days} days" if category != "A"
                    else "category A requires a later date than entered"
                )
                self.assertEqual(scan.scope_faults([short], TODAY, tracked, ROOT), [f"exceptions[0].expires: {reason}"])

    def test_unknown_category_and_future_date_are_refused(self) -> None:
        """An unknown interval, future start and impossible date each fail."""
        tracked = {PLANTED_PATH}
        unknown = dict(valid_entry(), category="E")
        self.assertEqual(
            scan.scope_faults([unknown], TODAY, tracked, ROOT), ["exceptions[0].category: expected A, B, C or D"],
        )
        future = dict(valid_entry(), entered="2026-12-04", expires="2027-04-03")
        self.assertEqual(
            scan.scope_faults([future], TODAY, tracked, ROOT),
            ["exceptions[0].entered: 2026-12-04 is after today 2026-12-03"],
        )
        impossible = dict(valid_entry(), entered="2026-12-32")
        self.assertEqual(
            scan.scope_faults([impossible], TODAY, tracked, ROOT),
            ["exceptions[0]: entered and expires must be YYYY-MM-DD calendar dates"],
        )

    def test_stale_and_unlisted_rule_findings_are_refused(self) -> None:
        """A clean file or a different rule set cannot keep the exception active."""
        self.assertEqual(rules_fault(PLANTED_PATH, {PLANTED_RULE}, {PLANTED_RULE}), [])
        self.assertEqual(
            rules_fault(PLANTED_PATH, {PLANTED_RULE}, set()),
            [f"{PLANTED_PATH}: remove this exception because the pinned rules report no findings"],
        )
        self.assertEqual(
            rules_fault(PLANTED_PATH, {PLANTED_RULE}, {PLANTED_RULE, "another-rule"}),
            [
                f"{PLANTED_PATH}: listed rules ['use-defused-xml'] differ from findings "
                "['another-rule', 'use-defused-xml']",
            ],
        )

    def test_findings_group_exactly_at_the_row_limit(self) -> None:
        """The row limit includes its endpoint and findings stay on their own target paths."""
        first = {"path": PLANTED_PATH, "check_id": PLANTED_RULE}
        second = {"path": "another.py", "check_id": "another-rule"}
        with mock.patch(f"{__name__}.MAX_FINDINGS", 3):
            self.assertEqual(
                findings_by_path([first, second, first]),
                {PLANTED_PATH: {PLANTED_RULE}, "another.py": {"another-rule"}},
            )
            with self.assertRaises(ValueError) as error:
                findings_by_path([first] * 4)
        self.assertEqual(str(error.exception), "Semgrep report exceeds 3 findings")

    def test_rule_configs_use_the_configured_path(self) -> None:
        """Return the absolute rules root when both pinned directories exist."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            python_rules = root / "python"
            actions_rules = root / "yaml" / "github-actions"
            python_rules.mkdir()
            actions_rules.mkdir(parents=True)
            setting = {"BULLSHIFT_SEMGREP_RULES": temp}
            with mock.patch.object(os.environ, "get", setting.get):
                self.assertEqual(self.semgrep_rules_dir(), root.resolve())

    def test_unset_or_empty_rules_setting_is_only_optional_outside_ci(self) -> None:
        """An unset or empty rules setting skips locally and fails in CI."""
        message = "Set BULLSHIFT_SEMGREP_RULES to the pinned Semgrep rules directory"
        # There are two cases without a configured path.
        for setting in ({}, {"BULLSHIFT_SEMGREP_RULES": ""}):
            with self.subTest(setting=setting), mock.patch.object(os.environ, "get", setting.get):
                with self.assertRaisesRegex(unittest.SkipTest, message):
                    self.semgrep_rules_dir()
                with mock.patch.object(os.environ, "get", dict(setting, BULLSHIFT_REQUIRE_SEMGREP="1").get):
                    with self.assertRaises((AssertionError, unittest.SkipTest)) as raised:
                        self.semgrep_rules_dir()
                    self.assertEqual((type(raised.exception), str(raised.exception)), (AssertionError, message))

    def test_configured_rules_path_with_missing_directories_fails_locally(self) -> None:
        """A missing or incomplete configured directory fails even in local mode."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            python_only = root / "python-only"
            actions_only = root / "actions-only"
            (python_only / "python").mkdir(parents=True)
            (actions_only / "yaml" / "github-actions").mkdir(parents=True)
            directory_fault = "BULLSHIFT_SEMGREP_RULES must contain the python and yaml/github-actions directories"
            # There are three invalid configured roots.
            for value in (root / "missing", python_only, actions_only):
                setting = {"BULLSHIFT_SEMGREP_RULES": str(value), "BULLSHIFT_REQUIRE_SEMGREP": "0"}
                with self.subTest(value=value), mock.patch.object(os.environ, "get", setting.get):
                    with self.assertRaises((AssertionError, unittest.SkipTest)) as raised:
                        self.semgrep_rules_dir()
                    self.assertEqual((type(raised.exception), str(raised.exception)), (AssertionError, directory_fault))

    def test_exclude_args_anchor_paths_in_order(self) -> None:
        """Root both single-segment and nested paths in their configured order."""
        self.assertEqual(
            scan.exclude_args(["p.py", "nested/p.py"]),
            ["--exclude", "/p.py", "--exclude", "/nested/p.py"],
        )

    def test_no_exceptions_add_no_arguments(self) -> None:
        """An empty exception list leaves the base scan arguments intact."""
        self.assertEqual(scan.exclude_args([]), [])

    def test_checkout_validates_both_exception_lists_before_scanning(self) -> None:
        """A malformed or oversize list cannot change either scan."""
        cases = ({}, "", [{"path": 1}], ["p.py"], [{"path": "p.py"}])
        with mock.patch.object(scan, "checkout_paths", return_value=({PLANTED_PATH}, [])):
            with mock.patch.object(scan, "run_semgrep") as runner:
                # There are five malformed lists, each checked in both manifest placements.
                for entries in cases:
                    with self.subTest(entries=entries):
                        with self.assertRaisesRegex(ValueError, "exceptions"):
                            scan.scan_checkout(pathlib.Path("rules"), entries, [])
                        with self.assertRaisesRegex(ValueError, "exceptions"):
                            scan.scan_checkout(pathlib.Path("rules"), [], entries)
                oversize = [valid_entry()] * 65
                with self.assertRaisesRegex(ValueError, "at most 64 entries"):
                    scan.scan_checkout(pathlib.Path("rules"), oversize, [])
                runner.assert_not_called()

    def test_missing_scanner_is_only_optional_outside_ci(self) -> None:
        """A missing dependency raises a skip locally and fails explicitly in CI."""
        reason = "Semgrep executable is missing"
        with mock.patch.dict(os.environ, {"BULLSHIFT_REQUIRE_SEMGREP": "0"}):
            with self.assertRaises(unittest.SkipTest) as skipped:
                self.missing_semgrep(reason)
        with mock.patch.dict(os.environ, {"BULLSHIFT_REQUIRE_SEMGREP": "1"}):
            with self.assertRaises(AssertionError) as failed:
                self.missing_semgrep(reason)
        self.assertEqual(str(skipped.exception), reason)
        self.assertEqual(str(failed.exception), reason)

    def test_tracked_semgrepignore_is_refused_at_any_depth(self) -> None:
        """The exact basename makes both root and nested ignore files invalid."""
        # There are two placements for the tracked ignore file.
        for path in (".semgrepignore", "sub/.semgrepignore"):
            with self.subTest(path=path):
                self.assertEqual(scan.tracked_ignore_file(["p.py", path]), path)

    def test_similar_tracked_names_are_allowed(self) -> None:
        """Ordinary paths and lookalike names can stay in the scan."""
        self.assertIsNone(scan.tracked_ignore_file(["p.py", "sub/p.py"]))
        self.assertIsNone(scan.tracked_ignore_file(["x.semgrepignore", "sub/.semgrepignore.bak"]))

    def test_coverage_accepts_only_top_level_tests_and_exact_exceptions(self) -> None:
        """Report missing paths outside the top-level tests and exact exclusions."""
        allowed = {"tests/a.py", "tests/a/b.py", "excluded.py"}
        refused = {
            "tools/tests/a.py", "vendor/a.py", "a/build/x.py", "node_modules/x.py",
            "testsx/a.py", "x_test.go", "sub/excluded.py",
        }
        kept = {"tools/kept.py"}
        self.assertEqual(scan.missing_tracked_paths(allowed | refused | kept, kept, ["excluded.py"]), refused)
        self.assertEqual(scan.missing_tracked_paths(allowed, [], ["excluded.py"]), set())
        self.assertEqual(scan.missing_tracked_paths(kept, [], []), kept)

    def test_missing_path_diagnostics_are_deduplicated_and_capped(self) -> None:
        """Both reports can omit a path, and the total includes paths beyond the cap."""
        count = scan.MAX_MISSING_DIAGNOSTICS + 1
        # The fixture contains exactly count distinct missing paths.
        tracked = {f"x{i}.py" for i in range(count)}
        report = {"paths": {"scanned": []}}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertFalse(scan.coverage_ok(tracked, report, report, []))
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), count)
        self.assertTrue(lines[0].startswith("::error::Semgrep did not scan tracked path "))
        self.assertEqual(lines[-1], f"Semgrep missed {count} tracked path(s) across both reports.")

    def test_checkout_refuses_inherited_semgrep_settings(self) -> None:
        """The refusal names the offending variable and leaves its value private."""
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"SEMGREP_EXAMPLE": "fixture-value"}):
            with mock.patch.object(scan, "checkout_paths") as paths, contextlib.redirect_stdout(output):
                self.assertEqual(scan.scan_checkout(pathlib.Path("rules"), [], []), 1)
                paths.assert_not_called()
        self.assertEqual(output.getvalue(), "::error::Inherited Semgrep setting is forbidden: 'SEMGREP_EXAMPLE'\n")

    def test_environment_accepts_unrelated_names_and_prefix_lookalikes(self) -> None:
        """Unrelated names and lookalikes of blocked names are accepted."""
        self.assertTrue(scan.semgrep_environment_ok(["PATH", "PYTHONPATH_EXTRA"]))
        self.assertTrue(scan.semgrep_environment_ok(["SEMGREP", "XSEMGREP_A"]))

    def test_checkout_refuses_python_import_settings(self) -> None:
        """Refuse each Python import setting before invoking Semgrep."""
        # The three Python variables can change the interpreter's import paths.
        for name in sorted(scan.tree.PYTHON_IMPORT_SETTINGS):
            output = io.StringIO()
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "fixture-value"}):
                with mock.patch.object(scan, "run_semgrep") as runner, contextlib.redirect_stdout(output):
                    self.assertEqual(scan.scan_checkout(pathlib.Path("rules"), [], []), 1)
                runner.assert_not_called()
            self.assertEqual(output.getvalue(), f"::error::Inherited Semgrep setting is forbidden: {name!r}\n")

    @posix_stub
    def test_checkout_passes_only_allow_listed_environment_to_semgrep(self) -> None:
        """Both checkout scans keep runtime settings and Git fixture isolation only."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            stub = root / "semgrep"
            stub.write_text(
                f"#!{sys.executable} -I\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "with Path('environment.jsonl').open('a') as log:\n"
                "    log.write(json.dumps(sorted(os.environ)) + '\\n')\n"
                "report = {'paths': {'scanned': ['p.py']}, 'errors': [], 'results': []}\n"
                "Path(sys.argv[2].split('=', 1)[1]).write_text(json.dumps(report))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            runtime = {"PATH": temp, "HOME": temp, "LANG": "C", "LC_ALL": "C", "TMPDIR": temp, "NO_COLOR": "1"}
            with mock.patch.dict(os.environ, dict(runtime, GIT_DIR="unwanted", BULLSHIFT_EXTRA="unwanted")):
                with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV):
                    with mock.patch.object(scan, "checkout_paths", return_value=({"p.py"}, [])):
                        with contextlib.redirect_stdout(io.StringIO()):
                            self.assertEqual(scan.scan_checkout(root, [], [], cwd=root), 0)
            expected = sorted([*runtime, "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"])
            self.assertEqual((root / "environment.jsonl").read_text().splitlines(), [json.dumps(expected)] * 2)

    def test_install_step_uses_isolated_python(self) -> None:
        """The venv, pip install, pip list and child pip check all use Python isolated mode."""
        step = install_step()
        self.assertIn('python3 -I -m venv "$RUNNER_TEMP/bullshift-semgrep"', step)
        self.assertIn('"$venv_python" -I -m pip install', step)
        self.assertIn(
            '[sys.argv[1], "-I", "-m", "pip", "list", "--format=json", "--disable-pip-version-check"]',
            step,
        )
        self.assertIn('[sys.argv[1], "-I", "-m", "pip", "check"]', step)

    @posix_stub
    def test_install_pip_check_accepts_measured_override_conflicts(self) -> None:
        """Exit 0 with empty stdout and stderr when pip check exits 1 with both override conflicts in order."""
        completed = run_install_pip_check(1, [MCP_CONFLICT, WCMATCH_CONFLICT])
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (0, "", ""))

    @posix_stub
    def test_install_pip_check_accepts_swapped_conflict_order(self) -> None:
        """Exit 0 with empty stdout and stderr when pip check prints the two expected conflicts in reverse order."""
        completed = run_install_pip_check(1, [WCMATCH_CONFLICT, MCP_CONFLICT])
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (0, "", ""))

    @posix_stub
    def test_install_pip_check_rejects_clean_environment_naming_both_overrides(self) -> None:
        """With both pins installed, exit 1 naming both overrides when pip check reports no broken requirements."""
        completed = run_install_pip_check(0, ["No broken requirements found."])
        expected = (
            "The mcp and wcmatch overrides are no longer needed. Remove .config/semgrep/overrides.txt "
            "and this check, and install without --no-deps.\n"
        )
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, "", expected))

    @posix_stub
    def test_install_pip_check_rejects_single_conflict_naming_other_override(self) -> None:
        """With both pins installed, each single conflict line exits 1 naming the other override for removal."""
        cases = (
            ([MCP_CONFLICT], "wcmatch"),
            ([WCMATCH_CONFLICT], "mcp"),
        )
        # There are two single-override boundary cases.
        for lines, obsolete in cases:
            with self.subTest(obsolete=obsolete):
                completed = run_install_pip_check(1, lines)
                expected = (
                    f"The {obsolete} override is no longer needed. Remove it from .config/semgrep/overrides.txt "
                    "and this check.\n"
                )
                self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, "", expected))

    @posix_stub
    def test_install_pip_check_rejects_lock_regression_and_absent_override(self) -> None:
        """Fail as a lock regression before pip check when an override package regressed or is absent."""
        cases = (
            (
                [{"name": "semgrep", "version": "1.188.0"}, {"name": "mcp", "version": "1.30.0"},
                 {"name": "wcmatch", "version": "8.5.2"}],
                1,
                [MCP_CONFLICT],
                "wcmatch 13.0, found 8.5.2",
            ),
            (
                [{"name": "semgrep", "version": "1.188.0"}, {"name": "mcp", "version": "1.29.0"},
                 {"name": "wcmatch", "version": "13.0"}],
                1,
                [WCMATCH_CONFLICT],
                "mcp 1.30.0, found 1.29.0",
            ),
            (
                [{"name": "semgrep", "version": "1.188.0"}, {"name": "mcp", "version": "1.30.0"}],
                1,
                [MCP_CONFLICT],
                "wcmatch 13.0, found not installed",
            ),
        )
        # The fixture matrix covers wcmatch regression, mcp regression and an absent override package.
        for packages, status, lines, detail in cases:
            with self.subTest(detail=detail):
                completed = run_install_pip_check(status, lines, packages=packages)
                expected = (
                    f"Semgrep lock regressed: .config/semgrep/overrides.txt pins {detail}. "
                    "Regenerate .config/semgrep/requirements.txt with --override .config/semgrep/overrides.txt.\n"
                )
                self.assertNotIn("no longer needed", completed.stderr)
                self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, "", expected))

    @posix_stub
    def test_install_pip_check_rejects_unexpected_lines_and_duplicates(self) -> None:
        """Exit 1 as unexpected on extra, unknown or duplicate lines, empty exit 1 or conflict exit 0."""
        unknown = "semgrep 1.188.0 requires click~=8.4.2, which is not installed."
        cases = (
            (1, [MCP_CONFLICT, WCMATCH_CONFLICT, unknown]),
            (1, [unknown]),
            (1, [MCP_CONFLICT, MCP_CONFLICT, WCMATCH_CONFLICT]),
            (1, [MCP_CONFLICT, MCP_CONFLICT]),
            (1, []),
            (0, [MCP_CONFLICT, WCMATCH_CONFLICT]),
        )
        # The fixture matrix contains six unexpected pip check outcomes.
        for status, lines in cases:
            with self.subTest(status=status, lines=lines):
                completed = run_install_pip_check(status, lines)
                # Each case contains at most three output lines.
                raw_lines = [line.encode("utf-8") for line in lines]
                expected = f"Unexpected pip check result (exit {status}): {raw_lines!r}\n"
                self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, "", expected))

    @posix_stub
    def test_install_pip_check_rejects_override_drift_and_malformed_lines(self) -> None:
        """Reject missing or extra override names, malformed override lines and duplicate pins."""
        cases = (
            (
                "mcp==1.30.0\n",
                ".config/semgrep/overrides.txt overrides do not match expected packages (missing wcmatch).\n",
            ),
            (
                "mcp==1.30.0\nwcmatch==13.0\nclick==8.4.2\n",
                ".config/semgrep/overrides.txt overrides do not match expected packages (unexpected click).\n",
            ),
            (
                "mcp==1.30.0\nwcmatch==13.0\nwcmatch~=8.3\n",
                "Malformed override in .config/semgrep/overrides.txt (expected name==version): 'wcmatch~=8.3'\n",
            ),
            (
                "mcp==1.30.0\nmcp==1.29.0\nwcmatch==13.0\n",
                "Duplicate override for mcp in .config/semgrep/overrides.txt: 'mcp==1.29.0'\n",
            ),
        )
        # The fixture matrix covers missing, extra, malformed and duplicate override lines.
        for overrides_text, expected in cases:
            with self.subTest(expected=expected):
                completed = run_install_pip_check(
                    1, [MCP_CONFLICT, WCMATCH_CONFLICT], overrides_text=overrides_text,
                )
                self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, "", expected))

    @posix_stub
    def test_install_pip_check_accepts_updated_semgrep_version(self) -> None:
        """Exit 0 with empty output when pip list and both conflict lines name 1.189.0 in either order."""
        packages = [
            {"name": "semgrep", "version": "1.189.0"},
            {"name": "mcp", "version": "1.30.0"},
            {"name": "wcmatch", "version": "13.0"},
        ]
        conflicts = [
            "semgrep 1.189.0 has requirement mcp==1.29.0, but you have mcp 1.30.0.",
            "semgrep 1.189.0 has requirement wcmatch~=8.3, but you have wcmatch 13.0.",
        ]
        # Check both conflict orderings for the updated Semgrep version.
        for lines in (conflicts, list(reversed(conflicts))):
            with self.subTest(lines=lines):
                completed = run_install_pip_check(1, lines, packages=packages)
                self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (0, "", ""))

    @posix_stub
    def test_install_pip_check_rejects_mismatched_semgrep_version_or_requirement(self) -> None:
        """Exit 1 as unexpected when conflict lines name a different Semgrep version or requirement."""
        installed_189 = [
            {"name": "semgrep", "version": "1.189.0"},
            {"name": "mcp", "version": "1.30.0"},
            {"name": "wcmatch", "version": "13.0"},
        ]
        mcp_189 = "semgrep 1.189.0 has requirement mcp==1.29.0, but you have mcp 1.30.0."
        wcmatch_189 = "semgrep 1.189.0 has requirement wcmatch~=8.3, but you have wcmatch 13.0."
        cases = (
            (installed_189, [MCP_CONFLICT, WCMATCH_CONFLICT]),
            (list(DEFAULT_INSTALLED_PACKAGES), [mcp_189, wcmatch_189]),
            (installed_189, [MCP_CONFLICT]),
            (installed_189, ["semgrep 1.189.0 has requirement mcp==1.29.1, but you have mcp 1.30.0.", wcmatch_189]),
            (installed_189, [mcp_189, "semgrep 1.189.0 has requirement wcmatch~=8.4, but you have wcmatch 13.0."]),
        )
        # The fixture matrix covers three version-mismatch cases and two changed-requirement cases.
        for packages, lines in cases:
            with self.subTest(lines=lines):
                completed = run_install_pip_check(1, lines, packages=packages)
                # Each fixture case supplies at most two conflict lines.
                raw_lines = [line.encode("utf-8") for line in lines]
                expected = f"Unexpected pip check result (exit 1): {raw_lines!r}\n"
                self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, "", expected))

    @posix_stub
    def test_install_pip_check_rejects_absent_or_empty_semgrep_in_pip_list(self) -> None:
        """Exit 1 naming absent semgrep when omitted from pip list, and reject blank semgrep versions."""
        overrides_only = [{"name": "mcp", "version": "1.30.0"}, {"name": "wcmatch", "version": "13.0"}]
        absent = run_install_pip_check(1, [MCP_CONFLICT, WCMATCH_CONFLICT], packages=overrides_only)
        self.assertEqual(
            (absent.returncode, absent.stdout, absent.stderr),
            (1, "", "Package semgrep is absent from pip list.\n"),
        )
        # Check both empty and whitespace-only semgrep version entries in pip list.
        for bad_version in ("", " "):
            bad_row = {"name": "semgrep", "version": bad_version}
            with self.subTest(bad_version=bad_version):
                completed = run_install_pip_check(
                    1, [MCP_CONFLICT, WCMATCH_CONFLICT], packages=[bad_row, *overrides_only],
                )
                self.assertEqual(
                    (completed.returncode, completed.stdout, completed.stderr),
                    (1, "", f"Unexpected pip list entry: {bad_row!r}\n"),
                )

    def test_repository_overrides_match_install_step_expectations(self) -> None:
        """Real overrides.txt pins match the step's expected packages and literal specs without a Semgrep version."""
        overrides_text = OVERRIDES.read_text(encoding="utf-8")
        raw_lines = overrides_text.splitlines()
        self.assertLessEqual(len(raw_lines), 64)
        # Filter the at most 64 lines in overrides.txt to non-blank non-comment pins.
        pin_lines = [s for line in raw_lines if (s := line.strip()) and not s.startswith("#")]
        # Split each active pin line in overrides.txt on its exact == operator.
        pins = [tuple(line.split("==")) for line in pin_lines]
        expected_requirements = step_expected_requirements()
        self.assertEqual(expected_requirements, [("mcp", "mcp==1.29.0"), ("wcmatch", "wcmatch~=8.3")])
        # Pair each parsed override with its conflict suffix.
        observed = [(name, f"you have {name} {version}.") for name, version in pins]
        # Pair each of the two expected requirements with its default-fixture trailing pin clause.
        declared = [
            (name, conflict.rsplit(", but ", 1)[1])
            for (name, _), conflict in zip(expected_requirements, (MCP_CONFLICT, WCMATCH_CONFLICT), strict=True)
        ]
        self.assertEqual(observed, declared)
        self.assertIsNone(SEMGREP_VERSION.search(overrides_text))
        self.assertIsNone(SEMGREP_VERSION.search(install_step()))

    def test_semgrep_version_literals(self) -> None:
        """Detect same-line Semgrep versions across pin, archive and quoted forms."""
        # Check the fixed set of version forms through the eight-character separator limit.
        for literal in (
            "Semgrep 1.188.0", "semgrep==1.188.0", "semgrep~=1.2", "semgrep>=1.2",
            "semgrep-1.188.0", "semgrep@1.2", "semgrep:1.2", "semgrep=1.2",
            "semgrep'1.2'", 'semgrep"1.2"', "semgrep v1.2", "semgrep[x]==1.2",
            "semgrep" + " " * 8 + "1.2",
        ):
            with self.subTest(literal=literal):
                self.assertRegex(literal, SEMGREP_VERSION)
        # Check bare names, other packages, line breaks and the first over-limit separator.
        for text in (
            "semgrep", "semgrep\nwcmatch~=8.3", "mcp==1.29.0", "semgrep\n1.2",
            "semgrep" + " " * 9 + "1.2",
        ):
            with self.subTest(text=text):
                self.assertNotRegex(text, SEMGREP_VERSION)

    def test_shebang_stub_tests_use_posix_stub(self) -> None:
        """Match @posix_stub to bounded test_* ASTs: run_install_pip_check, or chmod with #! and PATH or subprocess."""
        source = pathlib.Path(__file__).read_text(encoding="utf-8")
        marked, faults = audit_shebang_stub_decorators(source)
        self.assertEqual(faults, [], "\n".join(faults))
        self.assertGreaterEqual(len(marked), 8)
        planted = (
            "def test_mode_only():\n    s.write_text('#!/usr/bin/env python3\\n'); s.chmod(0o755)\n"
            "@posix_stub\ndef test_marked_helper():\n    run_install_pip_check(0, [])\n"
            "@posix_stub\ndef test_marked_path():\n    s.write_text(f'#!{exe}\\n'); s.chmod(0o755); {'PATH': d}\n"
            "def test_missing_helper():\n    run_install_pip_check(0, [])\n"
            "def test_missing_path():\n    s.write_text('#!/bin/sh\\n'); s.chmod(0o755); dict(PATH=d)\n"
            "def test_missing_subproc():\n    s.write_bytes(b'#!/bin/sh\\n'); os.chmod(s, 0o755); subprocess.run([s])\n"
            "@posix_stub\ndef test_extra():\n    return None\n"
            "@posix_stub\ndef helper():\n    run_install_pip_check(0, [])\n"
            "@posix_stub\nclass ExtraSuite:\n    pass\n"
        )
        self.assertEqual(
            audit_shebang_stub_decorators(planted),
            (
                ["test_marked_helper", "test_marked_path"],
                [
                    "test_missing_helper: missing @posix_stub",
                    "test_missing_path: missing @posix_stub",
                    "test_missing_subproc: missing @posix_stub",
                    "test_extra: unexpected @posix_stub",
                    "helper: unexpected @posix_stub",
                    "ExtraSuite: unexpected @posix_stub",
                ],
            ),
        )
        tiny = "def test_ok():\n    return None\n"
        exact = len(bounded_ast_nodes(ast.parse(tiny)))
        self.assertEqual(audit_shebang_stub_decorators(tiny, limit=exact), ([], []))
        with self.assertRaises(ValueError) as error:
            audit_shebang_stub_decorators(tiny, limit=exact - 1)
        self.assertEqual(str(error.exception), f"AST exceeds {exact - 1} nodes")

    def test_checkout_refuses_unlisted_inline_findings(self) -> None:
        """A clean primary run fails when the second scan finds an unlisted suppression."""
        finding = {"path": "p.py", "start": {"line": 2}, "check_id": "eval-detected"}
        output = io.StringIO()
        run = self.checkout_run([finding])
        with mock.patch.object(scan, "run_semgrep", side_effect=run), contextlib.redirect_stdout(output):
            with mock.patch.object(scan, "checkout_paths", return_value=({"p.py"}, [])):
                self.assertEqual(scan.scan_checkout(pathlib.Path("rules"), [], []), 1)
        self.assertEqual(output.getvalue(), "::error::p.py:2: unlisted inline suppression for eval-detected\n")

    def test_inline_audit_refuses_unused_declarations(self) -> None:
        """Reject a missing rule even when another finding uses the same path."""
        first = {"path": "p.py", "check_id": "first"}
        entry = dict(valid_entry(), path="p.py", rules=["first", "second"])
        cases = (
            ([], [
                "::error::p.py: unused inline suppression for first",
                "::error::p.py: unused inline suppression for second",
            ]),
            ([first], ["::error::p.py: unused inline suppression for second"]),
            ([first, dict(first, check_id="second")], []),
        )
        # The three reports omit both pairs, omit one pair or match both.
        for results, expected in cases:
            output = io.StringIO()
            with self.subTest(results=results), contextlib.redirect_stdout(output):
                self.assertEqual(scan.inline_scope_ok(results, [entry]), not expected)
            self.assertEqual(output.getvalue().splitlines(), expected)

    def test_checkout_refuses_incomplete_reports(self) -> None:
        """Either scan can fail the checkout if its report shows an incomplete scan."""
        errors = {"errors": [{"type": "Timeout"}]}
        cases = (
            (False, errors, "primary.json must have an empty errors list"),
            (True, errors, "inline.json must have an empty errors list"),
            (True, {"paths": {"scanned": None}}, "inline.json must list paths.scanned"),
            (True, {"results": None}, "inline.json findings do not match"),
        )
        with mock.patch.object(scan, "checkout_paths", return_value=({"p.py"}, [])):
            # There are four invalid report cases.
            for inline, fields, message in cases:
                run = self.checkout_run([], {inline: fields})
                with self.subTest(message=message), mock.patch.object(scan, "run_semgrep", side_effect=run):
                    with self.assertRaisesRegex(ValueError, message):
                        scan.scan_checkout(pathlib.Path("rules"), [], [])

    def test_checkout_requires_coverage_in_each_report(self) -> None:
        """An otherwise clean scan fails if either report lacks a tracked path."""
        with mock.patch.object(scan, "checkout_paths", return_value=({"p.py"}, [])):
            # Either the primary report or the inline report can omit the path.
            for inline in (False, True):
                run = self.checkout_run([], {inline: {"paths": {"scanned": []}}})
                output = io.StringIO()
                with self.subTest(inline=inline), mock.patch.object(scan, "run_semgrep", side_effect=run):
                    with contextlib.redirect_stdout(output):
                        self.assertEqual(scan.scan_checkout(pathlib.Path("rules"), [], []), 1)
                self.assertIn("::error::Semgrep did not scan tracked path 'p.py'", output.getvalue())

    def checkout_run(
        self, inline_findings: list[dict], reports: dict[bool, dict] | None = None,
    ) -> Callable[..., int]:
        """Write fixture JSON reports at the scanner's output path."""
        overrides = reports or {}

        def run(arguments: list[str], output: pathlib.Path, *_args: object, **_kwargs: object) -> int:
            """Write one mock primary or inline scan report."""
            inline = "--disable-nosem" in arguments
            results = inline_findings if inline else []
            report = {
                "paths": {"scanned": ["p.py"]},
                "errors": [],
                "results": results,
                **overrides.get(inline, {}),
            }
            output.write_text(json.dumps(report), encoding="utf-8")
            return int(bool(results))

        return run

    def test_base_command_disables_target_size_limit(self) -> None:
        """The base command includes targets above Semgrep's default size limit."""
        self.assertIn("--max-target-bytes=0", scan.base_argv("semgrep", pathlib.Path("rules")))

    def test_reviewed_suffixless_text_is_exact(self) -> None:
        """Only these eighteen unique paths appear in the sorted exemption tuple."""
        self.assertEqual(scan.REVIEWED_SUFFIXLESS_TEXT, EXPECTED_SUFFIXLESS_TEXT)

    def test_reviewed_suffixless_paths_exist_in_this_checkout(self) -> None:
        """Every exemption names a regular file here, so a rename cannot change both lists to a path that is gone."""
        missing = [path for path in scan.REVIEWED_SUFFIXLESS_TEXT if not (ROOT / path).is_file()]
        self.assertEqual(missing, [])

    def test_suffixless_pass_requires_each_explicit_path_in_its_report(self) -> None:
        """Reject an omitted suffixless path even when every normal report is clean."""
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            with mock.patch.object(scan, "run_semgrep", side_effect=self.checkout_run([])):
                with contextlib.redirect_stdout(output):
                    self.assertFalse(
                        scan.scan_suffixless_python(root, ["check"], root, root / "extra.json", FIXTURE_ENV),
                    )
        self.assertEqual(output.getvalue(), "::error::Semgrep Python rules did not scan suffixless path 'check'\n")

    def failed_pass_output(self, report: object, targets: list[str]) -> str:
        """Run the suffixless pass with status 123 and return stdout; None writes no report file."""
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            report_path = root / "extra.json"
            if isinstance(report, str):
                report_path.write_text(report, encoding="utf-8")
            elif report is not None:
                report_path.write_text(json.dumps(report), encoding="utf-8")
            with mock.patch.object(scan, "run_semgrep", return_value=123), contextlib.redirect_stdout(output):
                self.assertFalse(scan.scan_suffixless_python(root, targets, root, report_path, FIXTURE_ENV))
        return output.getvalue()

    def test_suffixless_pass_names_failed_targets_once(self) -> None:
        """Report scanner status, then errored targets with advice, then omitted targets without it."""
        report = {
            "paths": {"scanned": ["clean", "parse-error"]},
            "errors": [{"path": "parse-error"}, {"path": "parse-error"}, {"path": "unrelated"}],
        }
        self.assertEqual(self.failed_pass_output(report, ["clean", "omitted", "parse-error"]), (
            "::error::Semgrep suffixless Python scan exited 123\n"
            "::error::Suffixless path 'parse-error' failed the forced Python scan. "
            "Use a file suffix or add a reviewed entry in REVIEWED_SUFFIXLESS_TEXT.\n"
            "::error::Semgrep Python rules did not scan suffixless path 'omitted'\n"
        ))

    def test_suffixless_pass_reports_unusable_report_once(self) -> None:
        """A missing, invalid or incomplete report yields the status and one report line, no rename advice."""
        expected = (
            "::error::Semgrep suffixless Python scan exited 123\n"
            "::error::Semgrep suffixless Python scan report is missing or unreadable\n"
        )
        reports = (None, "{not json", [], {"paths": {}}, {"paths": {"scanned": "a"}}, {"errors": []})
        # The fixture matrix contains six unusable report shapes.
        for report in reports:
            with self.subTest(report=report):
                self.assertEqual(self.failed_pass_output(report, ["a", "b"]), expected)

    def test_suffixless_pass_with_complete_report_names_only_the_status(self) -> None:
        """A status failure with every target scanned and no errors prints only the status line."""
        report = {"paths": {"scanned": ["a", "b"]}, "errors": []}
        self.assertEqual(
            self.failed_pass_output(report, ["a", "b"]),
            "::error::Semgrep suffixless Python scan exited 123\n",
        )

    def test_checkout_refuses_a_worktree_symlink_at_a_reviewed_suffixless_path(self) -> None:
        """A symlink replacing a regular index entry cannot inherit its exemption."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            makefile = root / "Makefile"
            makefile.write_text("all:\n", encoding="utf-8")
            (root / "plain.py").write_text("pass\n", encoding="utf-8")
            stage_fixture(root, ["Makefile", "plain.py"])
            makefile.unlink()
            makefile.symlink_to("plain.py")
            with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV), mock.patch.object(
                scan, "REVIEWED_SUFFIXLESS_TEXT", ("Makefile",),
            ):
                with mock.patch.object(scan, "run_semgrep", side_effect=self.checkout_run([])) as runner:
                    with self.assertRaisesRegex(ValueError, r"'Makefile': stale suffixless exemption"):
                        scan.scan_checkout(root, [], [], cwd=root)
                    runner.assert_not_called()

    def test_checkout_refuses_missing_reviewed_index_entry(self) -> None:
        """A tracked child cannot keep an exemption active for its parent directory."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "Makefile").mkdir()
            (root / "Makefile/child.py").write_text("pass\n", encoding="utf-8")
            stage_fixture(root, ["Makefile/child.py"])
            with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV), mock.patch.object(
                scan, "REVIEWED_SUFFIXLESS_TEXT", ("Makefile",),
            ):
                with self.assertRaisesRegex(ValueError, r"'Makefile': stale suffixless exemption"):
                    scan.checkout_paths(root)

    def test_checkout_checks_literal_python_consumers(self) -> None:
        """Refuse an ordinary Python script suffix, a reviewed script and unsupported options."""
        cases = (
            ("python3 tools/check.txt", "'tools/check.txt' a .py suffix"),
            ('"/usr/bin/python3.10" "${GITHUB_WORKSPACE}/tools/check.txt"', "'tools/check.txt' a .py suffix"),
            ('python3 "$GITHUB_WORKSPACE/tools/check.txt"', "'tools/check.txt' a .py suffix"),
            ("python3 " + "\\" + "\n    ./tools/check.txt", "'tools/check.txt' a .py suffix"),
            ("python3 Makefile", "'Makefile' a .py suffix"),
            ("python3 --unknown tools/x.py", "unsupported Python option '--unknown'"),
            ("python3 -I -B tools/x.py", None),
            ("python3 -I -- tools/x.py", None),
            ('python3 -I -- "${GITHUB_WORKSPACE}/tools/check.txt"', "'tools/check.txt' a .py suffix"),
            ("python3 -I --", None),
            ("python -IBOO -W ignore -X dev tools/check", None),
            ('python3 -m tools/check.txt; python3 -c "tools/check.txt"; python3 - tools/check.txt', None),
            ('python3 "$@"; python3 absent.txt', None),
        )
        workflow = ".github/workflows/check.yaml"
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / workflow).parent.mkdir(parents=True)
            (root / "tools").mkdir()
            files = ("Makefile", "tools/check", "tools/check.txt", "tools/x.py")
            # The fixture contains four script paths, including the reviewed Makefile.
            for path in files:
                (root / path).write_text("pass\n", encoding="utf-8")
            (root / workflow).touch()
            stage_fixture(root, [workflow, *files])
            # The fixture matrix contains len(cases) Python invocation forms.
            for command, diagnostic in cases:
                with self.subTest(command=command):
                    (root / workflow).write_text(
                        WORKFLOW_RUN_HEAD + command.replace("\n", "\n" + RUN_INDENT) + "\n",
                        encoding="utf-8",
                    )
                    with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV), mock.patch.object(
                        scan, "REVIEWED_SUFFIXLESS_TEXT", ("Makefile",),
                    ):
                        if diagnostic is None:
                            self.assertEqual(scan.checkout_paths(root)[1], ["tools/check"])
                        else:
                            with self.assertRaises(ValueError) as fault:
                                scan.checkout_paths(root)
                            self.assertIn(f"{workflow}:6:", str(fault.exception))
                            self.assertIn(diagnostic, str(fault.exception))

    def consumer_verdict(self, consumer: str, text: str) -> str | None:
        """Run the Python consumer check on one tracked consumer next to tracked tools/example.txt."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / consumer).parent.mkdir(parents=True, exist_ok=True)
            (root / consumer).write_text(text, encoding="utf-8")
            (root / "tools").mkdir(exist_ok=True)
            (root / "tools/example.txt").write_text("pass\n", encoding="utf-8")
            try:
                scan.check_python_consumers(root, {consumer, "tools/example.txt"}, [])
            except ValueError as fault:
                return str(fault)
        return None

    def test_python_consumer_check_ignores_workflow_names_and_print_only_commands(self) -> None:
        """A step name and echo or printf arguments run nothing; the same words as a command still fail."""
        head = "jobs:\n  j:\n    steps:\n"
        suffix = "give Python script 'tools/example.txt' a .py suffix"
        self.assertIsNone(self.consumer_verdict(
            ".github/workflows/w.yml", head + "      - name: Show python3 tools/example.txt\n        run: echo\n"))
        self.assertIn(suffix, self.consumer_verdict(
            ".github/workflows/w.yml", head + "      - run: python3 tools/example.txt\n"))
        self.assertIsNone(self.consumer_verdict("run.sh", "echo python3 tools/example.txt\n"))
        self.assertIsNone(self.consumer_verdict("run.sh", "printf '%s' python3 tools/example.txt\n"))
        self.assertIn(suffix, self.consumer_verdict("run.sh", "python3 tools/example.txt\n"))
        self.assertIn(suffix, self.consumer_verdict("run.sh", "echo x; python3 tools/example.txt\n"))
        self.assertIn(suffix, self.consumer_verdict("run.sh", "xargs python3 tools/example.txt\n"))
        self.assertIn(suffix, self.consumer_verdict("run.sh", "echo python3 tools/example.txt | sh\n"))
        self.assertIsNone(self.consumer_verdict(
            ".github/workflows/w.yml", head + "      - run: echo python3 tools/example.txt\n"))
        self.assertIn(suffix, self.consumer_verdict(
            ".github/workflows/w.yml", head + "      - run: echo python3 tools/example.txt | sh\n"))

    def test_python_consumer_check_reads_substituted_and_replaced_print_commands(self) -> None:
        """A backtick substitution or a redefined echo runs the script, so it faults like the bare command."""
        bare = self.consumer_verdict("run.sh", "python3 tools/example.txt\n")
        self.assertIsNotNone(bare)
        self.assertEqual(self.consumer_verdict("run.sh", "echo ` python3 tools/example.txt `\n"), bare)
        second = self.consumer_verdict("run.sh", 'echo() { "$@"; }\necho python3 tools/example.txt\n')
        self.assertEqual(second, bare.replace("run.sh:1:", "run.sh:2:"))
        split = self.consumer_verdict("run.sh", 'ec\\\nho() { "$@"; }\necho python3 tools/example.txt\n')
        self.assertIn("a .py suffix", split)
        self.assertIsNone(self.consumer_verdict("run.sh", "echo python3 tools/example.txt\n"))

    @unittest.skipUnless(
        os.name == "posix", "the Python shebang fixture uses POSIX executable mode before Git stages it",
    )
    def test_checkout_refuses_executable_python_with_ordinary_suffix(self) -> None:
        """An executable Python shebang requires coverage even without a tracked caller."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            script = root / "tools/run.txt"
            script.parent.mkdir()
            script.write_text("#!/usr/bin/env python3\npass\n", encoding="utf-8")
            script.chmod(0o755)
            stage_fixture(root, ["tools/run.txt"])
            with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV), mock.patch.object(
                scan, "REVIEWED_SUFFIXLESS_TEXT", (),
            ):
                with self.assertRaisesRegex(ValueError, r"tools/run\.txt:1: .* 'tools/run\.txt' a \.py suffix"):
                    scan.checkout_paths(root)

    def test_unlisted_suffixless_targets_are_forced(self) -> None:
        """Exact path membership keeps an unlisted suffixless path in the Python pass."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "Makefile").write_text("all:\n", encoding="utf-8")
            (root / "check").write_text("pass\n", encoding="utf-8")
            with mock.patch.object(scan, "REVIEWED_SUFFIXLESS_TEXT", ("Makefile",)):
                self.assertEqual(scan.suffixless_targets(root, {"Makefile", "check"}), ["check"])

    def run_failing_checkout_scan(self, rules_dir: pathlib.Path, root: pathlib.Path) -> str:
        """Run scan_checkout in root with isolated Git env and no suffixless exemptions, asserting exit 1."""
        output = io.StringIO()
        with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV), mock.patch.object(
            scan, "REVIEWED_SUFFIXLESS_TEXT", (),
        ):
            with contextlib.redirect_stdout(output):
                self.assertEqual(scan.scan_checkout(rules_dir, [], [], cwd=root), 1)
        return output.getvalue()

    @unittest.skipIf(
        os.name == "nt",
        "check and check. collide on Windows because it strips the trailing period; "
        "only this colliding case is skipped because the shebang case scans one file without launching it",
    )
    def test_live_checkout_scans_suffixless_python(self) -> None:
        """Find the pinned Python rule in suffixless check and check. files without a shebang."""
        _, rules_dir = self.live_semgrep()
        paths = ("check", "check.")
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            # Write both colliding suffixless fixture files.
            for path in paths:
                (root / path).write_text("eval(input())\n", encoding="utf-8")
            stage_fixture(root, list(paths))
            captured = self.run_failing_checkout_scan(rules_dir, root)
            # Check the finding reported for each of the two suffixless files.
            for path in paths:
                self.assertIn(f"::error::{path!r}: suffixless Python finding eval-detected", captured)

    def test_live_checkout_scans_suffixless_python_shebang(self) -> None:
        """Find the pinned Python rule in a suffixless file with PYTHON_SHEBANG and chmod 0o755."""
        _, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            script = root / "script"
            script.write_text(PYTHON_SHEBANG + "eval(input())\n", encoding="utf-8")
            script.chmod(0o755)
            stage_fixture(root, ["script"])
            captured = self.run_failing_checkout_scan(rules_dir, root)
            self.assertIn("::error::'script': suffixless Python finding eval-detected", captured)

    def test_live_checkout_rejects_unreviewed_suffixless_text(self) -> None:
        """The forced Python pass names an unreviewed suffixless file with invalid syntax."""
        _, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            path = "NOTES"
            (root / path).write_text("This is an unreviewed text file.\n", encoding="utf-8")
            stage_fixture(root, [path])
            captured = self.run_failing_checkout_scan(rules_dir, root)
            self.assertIn(
                "::error::Suffixless path 'NOTES' failed the forced Python scan. "
                "Use a file suffix or add a reviewed entry in REVIEWED_SUFFIXLESS_TEXT.",
                captured.splitlines(),
            )

    def test_live_checkout_accepts_edited_reviewed_suffixless_text(self) -> None:
        """All eighteen reviewed paths stay covered after their contents change."""
        _, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            # The fixture copies exactly eighteen reviewed Git paths.
            for path in EXPECTED_SUFFIXLESS_TEXT:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / path, target)
                with target.open("ab") as stream:
                    stream.write(b"\n# Reviewed text fixture edit.\n")
            stage_fixture(root, list(EXPECTED_SUFFIXLESS_TEXT))
            output = io.StringIO()
            with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV):
                with contextlib.redirect_stdout(output):
                    self.assertEqual(scan.scan_checkout(rules_dir, [], [], cwd=root), 0)
            self.assertIn("Semgrep scanned 18 files.", output.getvalue())

    def test_python_version_and_help_options_end_the_scan_of_one_invocation(self) -> None:
        """Version and help options print and exit, so they name no script; `--` and clusters keep their meaning."""
        terminal = ("--version", "-V", "-VV", "--help", "-h", "-?", "--help-env", "--help-xoptions", "--help-all")
        # The fixture contains len(terminal) CPython version and help spellings.
        for option in terminal:
            with self.subTest(option=option):
                self.assertIsNone(scan.python_script([option], "w:1"))
                self.assertIsNone(scan.python_script(["-I", option, "tools/x.py"], "w:1"))
        self.assertEqual(scan.PYTHON_TERMINAL_OPTIONS, frozenset(terminal))
        self.assertEqual(scan.python_script(["--", "-V"], "w:1"), "-V")
        self.assertEqual(scan.python_script(["-I", "--", "--version"], "w:1"), "--version")
        self.assertEqual(scan.python_script(["tools/x.py", "-V"], "w:1"), "tools/x.py")
        # Each unlisted spelling is refused with the existing text.
        for option in ("-IV", "--versions", "-Vx", "-VVV", "--help-all=x"):
            with self.subTest(option=option):
                with self.assertRaises(ValueError) as caught:
                    scan.python_script([option], "w:1")
                self.assertEqual(str(caught.exception), f"w:1: unsupported Python option {option!r}")

    def test_live_rules_reject_workflow_expression_interpolation(self) -> None:
        """The pinned GitHub Actions rules still find a planted shell interpolation."""
        semgrep, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            path = ".github/workflows/unsafe.yml"
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text(
                "name: Fixture\n'on': issues\njobs:\n  issue:\n    runs-on: ubuntu-26.04\n    steps:\n"
                "      - run: echo '" + chr(0x24) + "{{ github.event.issue.title }}'\n", encoding="utf-8",
            )
            command = [*scan.base_argv(semgrep, rules_dir), "--json", "--", path]
            self.assertEqual(findings_by_path(self.run_semgrep(command, root)), {path: {"run-shell-injection"}})

    def test_live_checkout_refuses_a_tracked_nested_ignore(self) -> None:
        """The scanner first sees the finding, then refuses the tracked nested ignore."""
        semgrep, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "sub").mkdir()
            (root / "sub/p.py").write_text("eval(input())\n", encoding="utf-8")
            stage_fixture(root, ["sub/p.py"])
            command = [*scan.base_argv(semgrep, rules_dir), "--json"]
            self.assertEqual(findings_by_path(self.run_semgrep(command, root)), {"sub/p.py": {"eval-detected"}})
            (root / "sub/.semgrepignore").write_text("*\n", encoding="utf-8")
            stage_fixture(root, ["sub/.semgrepignore"])
            with mock.patch.object(scan.tree, "git_environment", return_value=FIXTURE_ENV):
                with self.assertRaisesRegex(ValueError, r"Tracked \.semgrepignore.*sub/\.semgrepignore"):
                    scan.scan_checkout(rules_dir, [], [], cwd=root)

    def test_live_checkout_refuses_a_tracked_vendor_path(self) -> None:
        """The default vendor exclusion hides a finding and triggers the coverage check."""
        semgrep, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "vendor").mkdir()
            (root / "vendor/v.py").write_text("eval(input())\n", encoding="utf-8")
            stage_fixture(root, ["vendor/v.py"])
            command = [*scan.base_argv(semgrep, rules_dir), "--json"]
            self.assertEqual(self.run_semgrep(command, root), [])
            captured = self.run_failing_checkout_scan(rules_dir, root)
            self.assertIn("::error::Semgrep did not scan tracked path 'vendor/v.py'", captured)

    def test_rules_still_flag_each_excluded_file(self) -> None:
        """Run the pinned configs on the exceptions and require exactly their documented rule IDs."""
        self.check_exception_findings(EXCEPTIONS)

    def test_rules_still_flag_each_inline_exception(self) -> None:
        """Every listed rule still finds the target and is suppressed by its comment."""
        self.check_exception_findings(INLINE_EXCEPTIONS)

    def test_file_exception_audit_sees_a_suppressed_extra_rule(self) -> None:
        """A whole-file exception cannot use nosemgrep to hide a second rule."""
        self.live_semgrep()
        today = dt.date.today()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source = "from xml.etree import ElementTree\neval(input())  # nosemgrep\n"
            (root / "f.py").write_text(source, encoding="utf-8")
            stage_fixture(root, ["f.py"])
            entry = dict(
                valid_entry(), path="f.py", entered=today.isoformat(),
                expires=(today + dt.timedelta(days=120)).isoformat(),
            )
            manifest = root / EXCEPTIONS.name
            manifest.write_text(json.dumps([entry]), encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, r"f\.py:.*eval-detected"):
                self.check_exception_findings(manifest, root)

    def check_exception_findings(self, manifest: pathlib.Path, cwd: pathlib.Path = ROOT) -> None:
        """Compare live findings with the manifest and verify any inline suppressions."""
        semgrep, rules_dir = self.live_semgrep()
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(scan.scope_faults(entries, dt.date.today(), tracked_paths(cwd), cwd), [])
        if not entries:
            return
        command = [*scan.base_argv(semgrep, rules_dir), "--json"]
        # The validated list contains at most MAX_EXCEPTIONS exact paths.
        targets = ["--", *(entry["path"] for entry in entries)]
        with_suppressions = {}
        if manifest.name == INLINE_EXCEPTIONS.name:
            with_suppressions = findings_by_path(self.run_semgrep([*command, *targets], cwd))
        found = findings_by_path(self.run_semgrep([*command, "--disable-nosem", *targets], cwd))
        # The validated list contains at most MAX_EXCEPTIONS paths.
        for entry in entries:
            path = entry["path"]
            rules = set(entry["rules"])
            self.assertEqual(rules_fault(path, rules, found.get(path, set())), [])
            self.assertEqual(rules & with_suppressions.get(path, set()), set())

    def test_live_scan_detects_unlisted_inline_suppressions(self) -> None:
        """A second scan reveals findings suppressed on the same or previous line."""
        semgrep, rules_dir = self.live_semgrep()
        command = [*scan.base_argv(semgrep, rules_dir), "--json"]
        cases = ("eval(input())  # nosemgrep\n", "# nosemgrep\neval(input())\n")
        # There are two placements for the suppression comment.
        for source in cases:
            with self.subTest(source=source), tempfile.TemporaryDirectory() as temp:
                root = pathlib.Path(temp)
                (root / "p.py").write_text(source, encoding="utf-8")
                stage_fixture(root, ["p.py"])
                self.assertEqual(self.run_semgrep(command, root), [])
                findings = self.run_semgrep([*command, "--disable-nosem"], root)
                self.assertEqual(findings_by_path(findings), {"p.py": {"eval-detected"}})
                self.assertEqual(scan.unlisted_inline_findings(findings, []), findings)

    def test_live_scan_finds_a_large_tracked_file(self) -> None:
        """The normal scan reports findings from a tracked file over 1,000,000 bytes."""
        semgrep, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source = "eval(input())\n" + ("#" + "x" * 100 + "\n") * 10_000
            (root / "big.py").write_text(source, encoding="utf-8")
            stage_fixture(root, ["big.py"])
            command = [*scan.base_argv(semgrep, rules_dir), "--json"]
            self.assertEqual(findings_by_path(self.run_semgrep(command, root)), {"big.py": {"eval-detected"}})

    def test_scan_excludes_only_the_exact_path(self) -> None:
        """Keep the other flagged file when excluding either copy of p.py."""
        semgrep, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "nested").mkdir()
            source = "eval(input())\n"
            (root / "p.py").write_text(source, encoding="utf-8")
            (root / "nested" / "p.py").write_text(source, encoding="utf-8")
            stage_fixture(root, ["p.py", "nested/p.py"])
            # The two cases exclude one flagged file each.
            for excluded, remaining in (("p.py", "nested/p.py"), ("nested/p.py", "p.py")):
                with self.subTest(excluded=excluded):
                    command = [
                        *scan.base_argv(semgrep, rules_dir), *scan.exclude_args([excluded]), "--json",
                    ]
                    self.assertEqual(set(findings_by_path(self.run_semgrep(command, root))), {remaining})

    def semgrep_rules_dir(self) -> pathlib.Path:
        """Require both pinned directories when a rules path is configured."""
        configured = os.getenv("BULLSHIFT_SEMGREP_RULES")
        if not configured:
            self.missing_semgrep("Set BULLSHIFT_SEMGREP_RULES to the pinned Semgrep rules directory")
        rules_dir = pathlib.Path(configured).resolve()
        # RULE_DIRS contains two pinned config directories.
        if not all((rules_dir / directory).is_dir() for directory in scan.RULE_DIRS):
            self.fail("BULLSHIFT_SEMGREP_RULES must contain the python and yaml/github-actions directories")
        return rules_dir

    def live_semgrep(self) -> tuple[str, pathlib.Path]:
        """Resolve the live rules and scanner using the same policy for all tests."""
        rules_dir = self.semgrep_rules_dir()
        semgrep = shutil.which("semgrep")
        if semgrep is None:
            self.missing_semgrep("Semgrep executable is missing")
        return os.path.abspath(semgrep), rules_dir

    def run_scanner(self, command: list[str], cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
        """Run Semgrep with the same Git isolation used to stage the fixtures."""
        self.assertTrue(scan.semgrep_environment_ok(os.environ))
        try:
            return subprocess.run(
                [*command], cwd=cwd, env=scan.tree.scanner_environment(FIXTURE_ENV),
                capture_output=True, text=True, timeout=180, check=False,
            )
        except FileNotFoundError:
            self.missing_semgrep("Semgrep executable or its interpreter is missing")

    def run_semgrep(self, command: list[str], cwd: pathlib.Path) -> list[dict]:
        """Check scanner status and report consistency before returning findings."""
        completed = self.run_scanner(command, cwd)
        self.assertIn(completed.returncode, (0, 1), completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(report["errors"], [])
        self.assertEqual(completed.returncode, int(bool(report["results"])))
        return report["results"]

    def missing_semgrep(self, reason: str) -> NoReturn:
        """Require the scanner in CI and give a skip reason on an incomplete local setup."""
        if os.environ.get("BULLSHIFT_REQUIRE_SEMGREP") == "1":
            self.fail(reason)
        self.skipTest(reason)

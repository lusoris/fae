# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check each Semgrep file exclusion against its exact path, lifetime and findings."""

import contextlib
import datetime as dt
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
from typing import Callable, NoReturn
from unittest import mock

import tool_loader

scan = tool_loader.load_tool("tools/semgrep_scan/scan.py")
# The comprehension visits at most len(os.environ) inherited variables.
FIXTURE_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
ROOT = pathlib.Path(__file__).resolve().parent.parent
EXCEPTIONS = ROOT / ".config" / "semgrep" / "exceptions.json"
INLINE_EXCEPTIONS = ROOT / ".config" / "semgrep" / "inline-exceptions.json"
INTERVALS = {"B": 3, "C": 10, "D": 120}
FIELDS = ("path", "rules", "reason", "category", "entered", "expires")
MAX_EXCEPTIONS = scan.MAX_EXCEPTIONS
MAX_RULES = 32
MAX_FINDINGS = 65_536
FILE_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
RULE_ID = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
TODAY = dt.date(2026, 12, 3)
PLANTED_PATH = "tools/fs25_census/census.py"
PLANTED_RULE = "use-defused-xml"


def nonblank(value: object) -> bool:
    """Return whether the value is a string with at least one non-whitespace character."""
    return isinstance(value, str) and bool(value.strip())


def exact_path(path: str) -> bool:
    """Accept only literal, relative paths without special path components."""
    parts = pathlib.PurePosixPath(path)
    return FILE_PATH.fullmatch(path) is not None and parts.as_posix() == path and ".." not in parts.parts


def date_faults(entry: dict, today: dt.date, label: str) -> list[str]:
    """Check calendar dates, category duration and the active date range."""
    category = entry["category"]
    if category != "A" and category not in INTERVALS:
        return [f"{label}.category: expected A, B, C or D"]
    try:
        entered = dt.date.fromisoformat(entry["entered"])
        expires = dt.date.fromisoformat(entry["expires"])
    except ValueError:
        return [f"{label}: entered and expires must be YYYY-MM-DD calendar dates"]
    if (entered.isoformat(), expires.isoformat()) != (entry["entered"], entry["expires"]):
        return [f"{label}: entered and expires must be YYYY-MM-DD calendar dates"]
    faults = []
    if category == "A" and expires <= entered:
        faults.append(f"{label}.expires: category A requires a later date than entered")
    if category in INTERVALS and (expires - entered).days != INTERVALS[category]:
        faults.append(f"{label}.expires: category {category} requires {INTERVALS[category]} days")
    if entered > today:
        faults.append(f"{label}.entered: {entered} is after today {today}")
    if expires < today:
        faults.append(f"{label}.expires: expired on {expires} (today is {today})")
    return faults


def valid_rules(rules: object) -> bool:
    """Check that the list contains distinct, literal rule IDs within its size bound."""
    if not isinstance(rules, list) or not 1 <= len(rules) <= MAX_RULES:
        return False
    # The validated list contains at most MAX_RULES members.
    return all(isinstance(rule, str) and RULE_ID.fullmatch(rule) for rule in rules) and len(set(rules)) == len(rules)


def entry_faults(entry: object, label: str, today: dt.date, tracked: set[str]) -> list[str]:
    """Check the fields and tracked-file scope of one exception."""
    if not isinstance(entry, dict) or set(entry) != set(FIELDS):
        return [f"{label}: expected exactly path, rules, reason, category, entered and expires"]
    # FIELDS has six members. Rules has its own list validation.
    faults = [f"{label}.{key}: expected a non-blank string" for key in FIELDS if key != "rules" and not nonblank(entry[key])]
    if not valid_rules(entry["rules"]):
        faults.append(f"{label}.rules: expected 1 to {MAX_RULES} distinct literal rule IDs")
    if faults:
        return faults
    path = entry["path"]
    if not exact_path(path):
        return [f"{label}.path: expected one literal repository-relative file path"]
    file = ROOT / path
    if path not in tracked or not file.is_file() or file.is_symlink():
        return [f"{label}.path: not a tracked regular file: {path}"]
    return date_faults(entry, today, label)


def scope_faults(entries: object, today: dt.date, tracked: set[str]) -> list[str]:
    """Check the exception list and reject repeated file paths."""
    if not isinstance(entries, list) or len(entries) > MAX_EXCEPTIONS:
        return [f"exceptions: expected a list of at most {MAX_EXCEPTIONS} entries"]
    faults = []
    paths = set()
    # The validated list contains at most MAX_EXCEPTIONS entries.
    for index, entry in enumerate(entries):
        label = f"exceptions[{index}]"
        entry_errors = entry_faults(entry, label, today, tracked)
        faults.extend(entry_errors)
        if not entry_errors:
            path = entry["path"]
            if path in paths:
                faults.append(f"{label}.path: repeated file: {path}")
            paths.add(path)
    return faults


def tracked_paths() -> set[str]:
    """Return the file paths recorded in the Git index."""
    completed = subprocess.run(
        ["git", "ls-files", "--cached", "-z"], cwd=ROOT, env=FIXTURE_ENV,
        check=True, capture_output=True, timeout=30,
    )
    return set(os.fsdecode(completed.stdout).split("\0")) - {""}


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


class SemgrepScopeTests(unittest.TestCase):
    """Check live exceptions and exercise malformed, stale and boundary cases."""

    def test_repository_exceptions_have_valid_scope(self) -> None:
        """Every configured exception names one tracked file and is currently valid."""
        today = dt.date.today()
        tracked = tracked_paths()
        # There are two repository exception lists.
        for manifest in (EXCEPTIONS, INLINE_EXCEPTIONS):
            with self.subTest(manifest=manifest.name):
                entries = json.loads(manifest.read_text(encoding="utf-8"))
                self.assertEqual(scope_faults(entries, today, tracked), [])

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

    def test_inline_exceptions_reject_malformed_lists(self) -> None:
        """A malformed list fails even when the report has no findings."""
        cases = (
            {}, "", [{"path": 1}], ["p.py"], [{"path": "p.py"}],
            [{"path": "p.py", "rules": "eval-detected"}], [{"path": "p.py", "rules": [1]}],
        )
        # There are seven malformed inline exception lists.
        for entries in cases:
            with self.subTest(entries=entries):
                with self.assertRaisesRegex(ValueError, "exceptions:"):
                    scan.unlisted_inline_findings([], entries)
        with self.assertRaisesRegex(ValueError, f"at most {MAX_EXCEPTIONS} entries"):
            scan.unlisted_inline_findings([], [valid_entry()] * (MAX_EXCEPTIONS + 1))

    def test_missing_and_empty_fields_are_refused(self) -> None:
        """Every missing or empty field produces an exact diagnostic."""
        tracked = {PLANTED_PATH}
        schema_fault = "exceptions[0]: expected exactly path, rules, reason, category, entered and expires"
        # FIELDS has six members.
        for field in FIELDS:
            with self.subTest(field=field):
                entry = valid_entry()
                del entry[field]
                self.assertEqual(scope_faults([entry], TODAY, tracked), [schema_fault])
                entry = valid_entry()
                entry[field] = [] if field == "rules" else " "
                suffix = "expected 1 to 32 distinct literal rule IDs" if field == "rules" else "expected a non-blank string"
                self.assertEqual(scope_faults([entry], TODAY, tracked), [f"exceptions[0].{field}: {suffix}"])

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
                self.assertEqual(scope_faults([dict(valid_entry(), path=path)], TODAY, tracked), [f"exceptions[0].path: {fault}"])

    def test_duplicate_paths_and_rule_ids_are_refused(self) -> None:
        """Repeated files and repeated rule identifiers produce separate diagnostics."""
        entry = valid_entry()
        tracked = {PLANTED_PATH}
        self.assertEqual(scope_faults([entry], TODAY, tracked), [])
        self.assertEqual(scope_faults([entry, entry], TODAY, tracked), [f"exceptions[1].path: repeated file: {PLANTED_PATH}"])
        duplicate = dict(entry, rules=[PLANTED_RULE, PLANTED_RULE])
        self.assertEqual(scope_faults([duplicate], TODAY, tracked), ["exceptions[0].rules: expected 1 to 32 distinct literal rule IDs"])

    def test_category_intervals_and_expiry_boundaries(self) -> None:
        """Exact B, C and D intervals pass and A accepts any later stated date."""
        tracked = {PLANTED_PATH}
        cases = (("A", 1), ("B", 3), ("C", 10), ("D", 120))
        # There are four MEL categories.
        for category, days in cases:
            with self.subTest(category=category):
                expiry = TODAY + dt.timedelta(days=days)
                entry = dict(valid_entry(), category=category, expires=expiry.isoformat())
                self.assertEqual(scope_faults([entry], TODAY, tracked), [])
                self.assertEqual(scope_faults([entry], expiry, tracked), [])
                tomorrow = expiry + dt.timedelta(days=1)
                self.assertEqual(scope_faults([entry], tomorrow, tracked), [f"exceptions[0].expires: expired on {expiry} (today is {tomorrow})"])
                short = dict(entry, expires=(expiry - dt.timedelta(days=1)).isoformat())
                reason = f"category {category} requires {days} days" if category != "A" else "category A requires a later date than entered"
                self.assertEqual(scope_faults([short], TODAY, tracked), [f"exceptions[0].expires: {reason}"])

    def test_unknown_category_and_future_date_are_refused(self) -> None:
        """An unknown interval, future start and impossible date each fail."""
        tracked = {PLANTED_PATH}
        unknown = dict(valid_entry(), category="E")
        self.assertEqual(scope_faults([unknown], TODAY, tracked), ["exceptions[0].category: expected A, B, C or D"])
        future = dict(valid_entry(), entered="2026-12-04", expires="2027-04-03")
        self.assertEqual(scope_faults([future], TODAY, tracked), ["exceptions[0].entered: 2026-12-04 is after today 2026-12-03"])
        impossible = dict(valid_entry(), entered="2026-12-32")
        self.assertEqual(scope_faults([impossible], TODAY, tracked), ["exceptions[0]: entered and expires must be YYYY-MM-DD calendar dates"])

    def test_stale_and_unlisted_rule_findings_are_refused(self) -> None:
        """A clean file or a different rule set cannot keep the exception active."""
        self.assertEqual(rules_fault(PLANTED_PATH, {PLANTED_RULE}, {PLANTED_RULE}), [])
        self.assertEqual(rules_fault(PLANTED_PATH, {PLANTED_RULE}, set()), [f"{PLANTED_PATH}: remove this exception because the pinned rules report no findings"])
        self.assertEqual(
            rules_fault(PLANTED_PATH, {PLANTED_RULE}, {PLANTED_RULE, "another-rule"}),
            [f"{PLANTED_PATH}: listed rules ['use-defused-xml'] differ from findings ['another-rule', 'use-defused-xml']"],
        )

    def test_findings_group_exactly_at_the_row_limit(self) -> None:
        """The row limit includes its endpoint and findings stay on their own target paths."""
        first = {"path": PLANTED_PATH, "check_id": PLANTED_RULE}
        second = {"path": "another.py", "check_id": "another-rule"}
        with mock.patch(f"{__name__}.MAX_FINDINGS", 3):
            self.assertEqual(findings_by_path([first, second, first]), {PLANTED_PATH: {PLANTED_RULE}, "another.py": {"another-rule"}})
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
            setting = {"FAE_SEMGREP_RULES": temp}
            with mock.patch.object(os.environ, "get", setting.get):
                self.assertEqual(self.semgrep_rules_dir(), root.resolve())

    def test_unset_or_empty_rules_setting_is_only_optional_outside_ci(self) -> None:
        """An unset or empty rules setting skips locally and fails in CI."""
        message = "Set FAE_SEMGREP_RULES to the pinned Semgrep rules directory"
        # There are two cases without a configured path.
        for setting in ({}, {"FAE_SEMGREP_RULES": ""}):
            with self.subTest(setting=setting), mock.patch.object(os.environ, "get", setting.get):
                with self.assertRaisesRegex(unittest.SkipTest, message):
                    self.semgrep_rules_dir()
                with mock.patch.object(os.environ, "get", dict(setting, FAE_REQUIRE_SEMGREP="1").get):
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
            directory_fault = "FAE_SEMGREP_RULES must contain the python and yaml/github-actions directories"
            # There are three invalid configured roots.
            for value in (root / "missing", python_only, actions_only):
                setting = {"FAE_SEMGREP_RULES": str(value), "FAE_REQUIRE_SEMGREP": "0"}
                with self.subTest(value=value), mock.patch.object(os.environ, "get", setting.get):
                    with self.assertRaises((AssertionError, unittest.SkipTest)) as raised:
                        self.semgrep_rules_dir()
                    self.assertEqual((type(raised.exception), str(raised.exception)), (AssertionError, directory_fault))

    def test_exclude_args_anchor_paths_in_order(self) -> None:
        """Root both single-segment and nested paths in their configured order."""
        self.assertEqual(
            scan.exclude_args([{"path": "p.py"}, {"path": "nested/p.py"}]),
            ["--exclude", "/p.py", "--exclude", "/nested/p.py"],
        )

    def test_no_exceptions_add_no_arguments(self) -> None:
        """An empty exception list leaves the base scan arguments intact."""
        self.assertEqual(scan.exclude_args([]), [])

    def test_exclude_args_reject_malformed_entries(self) -> None:
        """Only lists of objects with string paths can generate exclusions."""
        cases = ({}, "", [{"path": 1}], ["p.py"])
        # There are four malformed exception lists.
        for entries in cases:
            with self.subTest(entries=entries):
                with self.assertRaisesRegex(ValueError, "exceptions:"):
                    scan.exclude_args(entries)

    def test_exclude_args_respect_the_entry_limit(self) -> None:
        """Accept exactly the maximum and reject any larger list."""
        entries = [{"path": "p.py"}] * MAX_EXCEPTIONS
        self.assertEqual(len(scan.exclude_args(entries)), 2 * MAX_EXCEPTIONS)
        with self.assertRaisesRegex(ValueError, f"at most {MAX_EXCEPTIONS} entries"):
            scan.exclude_args([*entries, {"path": "nested/p.py"}])

    def test_missing_scanner_is_only_optional_outside_ci(self) -> None:
        """A missing dependency raises a skip locally and fails explicitly in CI."""
        reason = "Semgrep executable is missing"
        with mock.patch.dict(os.environ, {"FAE_REQUIRE_SEMGREP": "0"}):
            with self.assertRaises(unittest.SkipTest) as skipped:
                self.missing_semgrep(reason)
        with mock.patch.dict(os.environ, {"FAE_REQUIRE_SEMGREP": "1"}):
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

    def test_scan_report_requires_the_checkout_canary(self) -> None:
        """An empty, missing or unrelated scan cannot pass the required check."""
        self.assertFalse(scan.scanned_checkout({"paths": {"scanned": []}}))
        self.assertFalse(scan.scanned_checkout({}))
        self.assertFalse(scan.scanned_checkout({"paths": {"scanned": ["p.py"]}}))
        self.assertFalse(scan.scanned_checkout({"paths": {"scanned": "tools/semgrep_scan/scan.py"}}))
        self.assertTrue(scan.scanned_checkout({"paths": {"scanned": ["p.py", "tools/semgrep_scan/scan.py"]}}))

    def test_checkout_refuses_unlisted_inline_findings(self) -> None:
        """A clean primary run fails when the second scan finds an unlisted suppression."""
        finding = {"path": "p.py", "start": {"line": 2}, "check_id": "eval-detected"}
        output = io.StringIO()
        run = self.checkout_run([finding])
        with mock.patch.object(scan.subprocess, "run", side_effect=run), contextlib.redirect_stdout(output):
            self.assertEqual(scan.scan_checkout(pathlib.Path("rules"), [], []), 1)
        self.assertEqual(output.getvalue(), "::error::p.py:2: unlisted inline suppression for eval-detected\n")

    def test_checkout_refuses_incomplete_reports(self) -> None:
        """Either scan can fail the checkout if its report shows an incomplete scan."""
        errors = {"errors": [{"type": "Timeout"}]}
        cases = (
            (False, errors, "primary.json must have an empty errors list"),
            (True, errors, "inline.json must have an empty errors list"),
            (True, {"paths": {"scanned": []}}, "inline.json must list"),
            (True, {"results": None}, "inline.json findings do not match"),
        )
        # There are four invalid report cases.
        for inline, fields, message in cases:
            reports = {inline: fields}
            run = self.checkout_run([], reports)
            with self.subTest(message=message), mock.patch.object(scan.subprocess, "run", side_effect=run):
                with self.assertRaisesRegex(ValueError, message):
                    scan.scan_checkout(pathlib.Path("rules"), [], [])

    def checkout_run(
        self, inline_findings: list[dict], reports: dict[bool, dict] | None = None,
    ) -> Callable[..., subprocess.CompletedProcess[bytes]]:
        """Stub Git and Semgrep while writing reports through the scanner's output path."""
        overrides = reports or {}

        def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
            if command[0] == "git":
                return subprocess.CompletedProcess(command, 0, stdout=os.fsencode(scan.SCAN_PATH) + b"\0")
            inline = "--disable-nosem" in command
            results = inline_findings if inline else []
            report = {
                "paths": {"scanned": [scan.SCAN_PATH]},
                "errors": [],
                "results": results,
                **overrides.get(inline, {}),
            }
            # The stub checks at most len(command) arguments for the JSON output path.
            output = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--json-output="))
            pathlib.Path(output).write_text(json.dumps(report), encoding="utf-8")
            return subprocess.CompletedProcess(command, int(bool(results)))

        return run

    def test_base_command_disables_target_size_limit(self) -> None:
        """The base command includes targets above Semgrep's default size limit."""
        self.assertIn("--max-target-bytes=0", scan.base_argv("semgrep", pathlib.Path("rules")))

    def test_live_scan_report_refuses_an_ignored_checkout(self) -> None:
        """A tracked ignore file suppresses a planted finding and leaves no scanned paths."""
        semgrep, rules_dir = self.live_semgrep()
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp) / "checkout"
            root.mkdir()
            (root / "p.py").write_text("eval(input())\n", encoding="utf-8")
            (root / ".semgrepignore").write_text("*\n", encoding="utf-8")
            stage_fixture(root, ["p.py", ".semgrepignore"])
            report_path = root.parent / "report.json"
            command = [*scan.base_argv(semgrep, rules_dir), f"--json-output={report_path}"]
            completed = self.run_scanner(command, root)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["paths"]["scanned"], [])
            self.assertFalse(scan.scanned_checkout(report))

    def test_rules_still_flag_each_excluded_file(self) -> None:
        """Run the pinned configs on the exceptions and require exactly their documented rule IDs."""
        self.check_exception_findings(EXCEPTIONS)

    def test_rules_still_flag_each_inline_exception(self) -> None:
        """Every listed rule still finds the target and is suppressed by its comment."""
        self.check_exception_findings(INLINE_EXCEPTIONS)

    def check_exception_findings(self, manifest: pathlib.Path) -> None:
        """Compare live findings with the manifest and verify any inline suppressions."""
        semgrep, rules_dir = self.live_semgrep()
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(scope_faults(entries, dt.date.today(), tracked_paths()), [])
        if not entries:
            return
        command = [*scan.base_argv(semgrep, rules_dir), "--json"]
        # The validated list contains at most MAX_EXCEPTIONS exact paths.
        targets = ["--", *(entry["path"] for entry in entries)]
        if manifest == INLINE_EXCEPTIONS:
            with_suppressions = findings_by_path(self.run_semgrep([*command, *targets], ROOT))
            command.append("--disable-nosem")
        else:
            with_suppressions = {}
        found = findings_by_path(self.run_semgrep([*command, *targets], ROOT))
        # The validated list contains at most MAX_EXCEPTIONS paths.
        for entry in entries:
            path = entry["path"]
            with self.subTest(path=path):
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
                        *scan.base_argv(semgrep, rules_dir), *scan.exclude_args([{"path": excluded}]), "--json",
                    ]
                    self.assertEqual(set(findings_by_path(self.run_semgrep(command, root))), {remaining})

    def semgrep_rules_dir(self) -> pathlib.Path:
        """Require both pinned directories when a rules path is configured."""
        configured = os.getenv("FAE_SEMGREP_RULES")
        if not configured:
            self.missing_semgrep("Set FAE_SEMGREP_RULES to the pinned Semgrep rules directory")
        rules_dir = pathlib.Path(configured).resolve()
        # RULE_DIRS contains two pinned config directories.
        if not all((rules_dir / directory).is_dir() for directory in scan.RULE_DIRS):
            self.fail("FAE_SEMGREP_RULES must contain the python and yaml/github-actions directories")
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
        try:
            return subprocess.run(
                [*command], cwd=cwd, env=FIXTURE_ENV, capture_output=True, text=True, timeout=180, check=False,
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
        if os.environ.get("FAE_REQUIRE_SEMGREP") == "1":
            self.fail(reason)
        self.skipTest(reason)

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check each Semgrep file exclusion against its exact path, lifetime and findings."""

import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
from typing import NoReturn
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXCEPTIONS = ROOT / ".config" / "semgrep" / "exceptions.json"
INTERVALS = {"B": 3, "C": 10, "D": 120}
FIELDS = ("path", "rules", "reason", "category", "entered", "expires")
MAX_EXCEPTIONS = 64
MAX_RULES = 32
MAX_FINDINGS = 65_536
FILE_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
RULE_ID = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
RULE_DIRS = ("python", "yaml/github-actions")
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
        ["git", "ls-files", "--cached", "-z"], cwd=ROOT, check=True, capture_output=True, timeout=30,
    )
    return set(os.fsdecode(completed.stdout).split("\0")) - {""}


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


def semgrep_rule_configs() -> list[pathlib.Path]:
    """Return both rule directories from the configured path or report what is missing."""
    configured = os.getenv("FAE_SEMGREP_RULES")
    if not configured:
        raise ValueError("Set FAE_SEMGREP_RULES to the pinned Semgrep rules directory")
    rules_dir = pathlib.Path(configured)
    # RULE_DIRS contains the two pinned config directories.
    configs = [rules_dir / directory for directory in RULE_DIRS]
    # There are two config directories to check.
    if not all(config.is_dir() for config in configs):
        raise ValueError("FAE_SEMGREP_RULES must contain the python and yaml/github-actions directories")
    return configs


class SemgrepScopeTests(unittest.TestCase):
    """Check live exceptions and exercise malformed, stale and boundary cases."""

    def test_repository_exceptions_have_valid_scope(self) -> None:
        """Every configured exception names one tracked file and is currently valid."""
        entries = json.loads(EXCEPTIONS.read_text(encoding="utf-8"))
        self.assertEqual(scope_faults(entries, dt.date.today(), tracked_paths()), [])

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
        """Return both rule directories under the explicit root in scan order."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            python_rules = root / "python"
            actions_rules = root / "yaml" / "github-actions"
            python_rules.mkdir()
            actions_rules.mkdir(parents=True)
            setting = {"FAE_SEMGREP_RULES": temp}
            with mock.patch.object(os.environ, "get", setting.get):
                self.assertEqual(semgrep_rule_configs(), [python_rules, actions_rules])

    def test_rule_configs_reject_missing_setting_or_directories(self) -> None:
        """Report an unset or empty setting and either missing rule directory exactly."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            python_only = root / "python-only"
            actions_only = root / "actions-only"
            (python_only / "python").mkdir(parents=True)
            (actions_only / "yaml" / "github-actions").mkdir(parents=True)
            setting_fault = "Set FAE_SEMGREP_RULES to the pinned Semgrep rules directory"
            directory_fault = "FAE_SEMGREP_RULES must contain the python and yaml/github-actions directories"
            cases = ((None, setting_fault), ("", setting_fault),
                     (str(python_only), directory_fault), (str(actions_only), directory_fault))
            # There are four invalid configuration cases.
            for value, expected in cases:
                setting = {} if value is None else {"FAE_SEMGREP_RULES": value}
                with self.subTest(value=value), mock.patch.object(os.environ, "get", setting.get):
                    with self.assertRaises(ValueError) as error:
                        semgrep_rule_configs()
                    self.assertEqual(str(error.exception), expected)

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

    def test_rules_still_flag_each_excluded_file(self) -> None:
        """Run the pinned configs on the exceptions and require exactly their documented rule IDs."""
        semgrep = shutil.which("semgrep")
        if semgrep is None:
            self.missing_semgrep("Semgrep executable is missing")
        try:
            configs = semgrep_rule_configs()
        except ValueError as error:
            self.missing_semgrep(str(error))
        entries = json.loads(EXCEPTIONS.read_text(encoding="utf-8"))
        self.assertEqual(scope_faults(entries, dt.date.today(), tracked_paths()), [])
        if not entries:
            return
        command = [semgrep, "scan", "--metrics=off", "--disable-version-check", "--error", "--strict",
                   "--no-rewrite-rule-ids", "--config", str(configs[0]), "--config", str(configs[1]), "--json", "--"]
        # The validated list contains at most MAX_EXCEPTIONS exact paths.
        command.extend(entry["path"] for entry in entries)
        try:
            completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=180, check=False)
        except FileNotFoundError:
            self.missing_semgrep("Semgrep executable or its interpreter is missing")
        self.assertEqual(completed.returncode in (0, 1), True, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(report["errors"], [])
        self.assertEqual(completed.returncode, int(bool(report["results"])))
        found = findings_by_path(report["results"])
        # The validated list contains at most MAX_EXCEPTIONS paths.
        for entry in entries:
            path = entry["path"]
            self.assertEqual(rules_fault(path, set(entry["rules"]), found.get(path, set())), [])

    def missing_semgrep(self, reason: str) -> NoReturn:
        """Require the scanner in CI and give a skip reason on an incomplete local setup."""
        if os.environ.get("FAE_REQUIRE_SEMGREP") == "1":
            self.fail(reason)
        self.skipTest(reason)

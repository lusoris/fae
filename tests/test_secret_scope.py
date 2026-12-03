# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that secret-scan exceptions live in .gitleaks.toml allowlists scoped by exact value, path, rule and expiry.

A HISS-12 entry in .standards.yaml matches on path and rule id only (or on a commit-bound fingerprint that a squash
merge invalidates), excusing every finding of that rule in the file instead of one known non-secret digest (PR 12,
Sourcery review 6111260304). Every secret exception therefore lives in .gitleaks.toml under [[allowlists]] with
[extend] useDefault = true, condition = "AND", single-entry targetRules, anchored literal paths and anchored 64-hex
sha256 value regexes, plus a MEL category, non-future entry date and non-expired expiry date in description;
.standards.yaml carries no HISS-12 text. Temporary replay fixtures verify gitleaks dir behavior, and workflow checks
verify .github/workflows/secrets.yml scans Git history before running these checks.
"""

import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from unittest import mock

from test_required_triggers import RULESET, group_faults, ruleset_targets, trigger_faults
from test_workflow_pins import MAX_LINES, pin_faults

ROOT = pathlib.Path(__file__).resolve().parent.parent
GITLEAKS_PATH = ROOT / ".gitleaks.toml"
STANDARDS_PATH = ROOT / ".standards.yaml"
SECRETS_WORKFLOW_PATH = ROOT / ".github" / "workflows" / "secrets.yml"

INTERVALS = {"B": 3, "C": 10, "D": 120}
ALLOWED_TOP_KEYS = frozenset({"title", "extend", "allowlists"})
ALLOWED_ITEM_KEYS = ("description", "condition", "targetRules", "paths", "regexes")
ESCAPED_CHAR = re.compile(r"\\(.)")
SHA256_REGEX = re.compile(r"\^[0-9a-f]{64}\$")
DESCRIPTION = re.compile(
    r"(?P<reason>.+\S) \| category: (?P<category>[ABCD])"
    r" \| entered: (?P<entered>\d{4}-\d{2}-\d{2})"
    r" \| expires: (?P<expires>\d{4}-\d{2}-\d{2})"
)
STANDARDS_HISS12_FAULT = (
    "secret exceptions live in .gitleaks.toml [[allowlists]] scoped by value with category and expiry "
    "(tests/test_secret_scope.py); a HISS-12 entry excuses every finding of its rule in its path, and a "
    "fingerprint entry binds one commit"
)
MAX_ALLOWLISTS = 64
MAX_KEYS = 32

PLANTED_DIGEST = "a" * 64
VALID_PATH = r"^research/v0\.48/manifest\.json$"
VALID_DESCRIPTION = "manifest sha256 digest | category: D | entered: 2026-11-30 | expires: 2027-03-30"
TODAY_SAMPLE = datetime.date(2026, 12, 1)
MANIFEST_REL_PATH = "research/v0.48/manifest.json"
OTHER_REL_PATH = "research/v0.48/other.json"
MANIFEST_MEMBER_PARTS = ("research", "18-runtime-" + "api-evidence.md")
KNOWN_DIGEST_PARTS = (
    "400aea6836fece0546df03877029e5c4",
    "6b3d50b651f77e05c89afd76be67f508",
)
OTHER_DIGEST_PARTS = (
    "500aea6836fece0546df03877029e5c4",
    "6b3d50b651f77e05c89afd76be67f508",
)
PLANTED_VALUE_CHUNKS = ("zx9Qm7Lp", "4vBn8kRt", "2wYc6hJf", "3gDs5pWz")
GITLEAKS_TIMEOUT_S = 120
GERMAN_LOCALE = {"LANG": "de_DE.UTF-8", "LC_ALL": "de_DE.UTF-8", "LANGUAGE": "de"}
GITLEAKS_INSTALL_HINT = (
    "gitleaks not on PATH; install with mise use --global gitleaks@8.30.1 "
    "or the gitleaks v8.30.1 release archive binary"
)
HEX64_VALUE = re.compile(r"\b[0-9a-f]{64}\b")
SCOPE_STEP_CMD = "python3 -I -B -m unittest discover -s tests -p 'test_secret_*.py'"
SCAN_STEP_CMD = "python3 -I -B tools/secret_scan/scan_history.py"
RUN_STEP_BODY = re.compile(r"^        run: \|[+-]?(?:[ \t]+#[^\n]*)?\n((?: {10}[^\n]*(?:\n|\Z)|\n)*)", re.MULTILINE)
DRAFT_STOP_HEADER = (
    "      - name: Stop on a draft pull request\n"
    "        if: github.event.pull_request.draft == true\n"
)
DRAFT_STOP_RUN_EXIT = re.compile(
    r"^        run: \|[+-]?(?:\s+#.*)?\n(?:          [^\n]*\n|\n)*          exit 1\n*\Z",
    re.MULTILINE,
)
NON_DRAFT_STEP_HEADER = re.compile(
    r"\A      - name: [A-Za-z0-9][A-Za-z0-9 ._-]*\n"
    r"        if: github\.event\.pull_request\.draft != true(?:\n|\Z)"
)
STEP_IF_KEY = re.compile(
    r"^(?:      -\s+|        )(?:(?:[!&]\S*\s+)*(?:if|'if'|\"(?:if|[^\"\n]*\\[^\"\n]*)\")\s*:|\{[^}\n]*\bif\b\s*:)",
    re.MULTILINE,
)
INSTALL_STEP_MARKERS = (
    "gitleaks_8.30.1_linux_x64.tar.gz",
    "gitleaks_8.30.1_checksums.txt",
    "sha256sum -c",
    "GITHUB_PATH",
)
DELETED_HISS12_ENTRY = (
    "  - rule: HISS-12\n"
    "    path: research/v0.48/manifest.json\n"
    "    tool: generic-api-key\n"
    "    reason: line 293 is the sha256 the byte-exact v0.48 research record lists for "
    "research/18-runtime-api-evidence.md, equal to that file's hash (tools/research_import/check_tree.py against "
    'docs/research/v048-members.tsv); gitleaks reads a hex digest beside a key name holding "api" as a key; '
    "editing the file breaks the receipt, so the finding is excused here; category D\n"
    '    expires: "2027-03-30"\n'
    "    category: D\n"
)


def is_rule_id(value: str) -> bool:
    """Return True when value is a non-empty trimmed rule identifier."""
    return bool(value) and value == value.strip()


def is_literal_path(pattern: str) -> bool:
    """Return True when pattern equals '^' + re.escape(literal) + '$' for its own non-empty literal."""
    if len(pattern) < 3 or not pattern.startswith("^") or not pattern.endswith("$"):
        return False
    literal = ESCAPED_CHAR.sub(r"\1", pattern[1:-1])
    return bool(literal) and pattern == f"^{re.escape(literal)}$"


def is_sha256_regex(pattern: str) -> bool:
    """Return True when pattern matches one anchored 64-character lowercase hex sha256 value."""
    return SHA256_REGEX.fullmatch(pattern) is not None


def string_list_faults(item: dict, index: int, key: str, check, requirement: str) -> list[str]:
    """Return the faults of a required single-entry string list on allowlists[index]."""
    where = f"allowlists[{index}].{key}"
    values = item.get(key)
    if not isinstance(values, list):
        return [f"{where}: must be a single-entry list ({requirement}), got {type(values).__name__}"]
    if len(values) != 1:
        return [f"{where}: must hold exactly 1 entry ({requirement}), got {len(values)}"]
    entry = values[0]
    if not isinstance(entry, str) or not check(entry):
        return [f"{where}: invalid entry {entry!r} ({requirement})"]
    return []


def description_faults(value: object, index: int, today: datetime.date) -> list[str]:
    """Return the faults of allowlists[index].description against MEL category, interval and expiry."""
    where = f"allowlists[{index}].description"
    if not isinstance(value, str):
        return [f"{where}: missing or non-string description"]
    match = DESCRIPTION.fullmatch(value)
    if match is None:
        return [f"{where}: must match '<reason> | category: <A-D> | entered: YYYY-MM-DD | expires: YYYY-MM-DD'"]
    try:
        entered = datetime.date.fromisoformat(match["entered"])
        expires = datetime.date.fromisoformat(match["expires"])
    except ValueError as error:
        return [f"{where}: invalid calendar date ({error})"]
    faults: list[str] = []
    category = match["category"]
    if category in INTERVALS:
        expected = entered + datetime.timedelta(days=INTERVALS[category])
        if expires != expected:
            faults.append(
                f"{where}: category {category} expires {expires} != entered {entered} + "
                f"{INTERVALS[category]} days ({expected})"
            )
    elif expires <= entered:
        faults.append(f"{where}: category A expires {expires} must be after entered {entered}")
    if entered > today:
        faults.append(f"{where}: entered {entered} is after today {today}")
    if expires < today:
        faults.append(f"{where}: expired on {expires} (today is {today})")
    return faults


def item_faults(item: object, index: int, today: datetime.date) -> list[str]:
    """Return all allow-list faults of allowlists[index]."""
    if not isinstance(item, dict):
        return [f"allowlists[{index}]: expected table, got {type(item).__name__}"]
    if len(item) > MAX_KEYS:
        return [f"allowlists[{index}]: {len(item)} keys exceed bound of {MAX_KEYS}"]
    faults = [
        f"allowlists[{index}].{key}: unexpected key; allowed keys are {', '.join(ALLOWED_ITEM_KEYS)}"
        for key in sorted(set(item) - set(ALLOWED_ITEM_KEYS))
    ]
    faults.extend(description_faults(item.get("description"), index, today))
    if item.get("condition") != "AND":
        faults.append(f"allowlists[{index}].condition: must be 'AND', got {item.get('condition')!r}")
    faults.extend(string_list_faults(item, index, "targetRules", is_rule_id, "non-empty rule id string"))
    faults.extend(string_list_faults(item, index, "paths", is_literal_path, "anchored re.escape(literal) path"))
    faults.extend(string_list_faults(item, index, "regexes", is_sha256_regex, "anchored 64-hex sha256 value"))
    return faults


def top_level_faults(config: dict) -> list[str]:
    """Return top-level and [extend] faults of a parsed gitleaks configuration."""
    if len(config) > MAX_KEYS:
        return [f"config: {len(config)} keys exceed bound of {MAX_KEYS}"]
    faults: list[str] = []
    if "allowlist" in config:
        faults.append("allowlist: legacy singular [allowlist] table is forbidden; use [[allowlists]]")
    for key in sorted(set(config) - ALLOWED_TOP_KEYS - {"allowlist"}):
        faults.append(f"{key}: unexpected top-level key; allowed keys are title, extend, allowlists")
    if "title" in config and not isinstance(config["title"], str):
        faults.append("title: must be a string")
    extend = config.get("extend")
    if not isinstance(extend, dict):
        faults.append("extend.useDefault: [extend] table with useDefault = true is required")
    elif len(extend) > MAX_KEYS:
        faults.append(f"extend: {len(extend)} keys exceed bound of {MAX_KEYS}")
    else:
        if extend.get("useDefault") is not True:
            faults.append(f"extend.useDefault: must be true, got {extend.get('useDefault')!r}")
        for key in sorted(set(extend) - {"useDefault"}):
            faults.append(f"extend.{key}: unexpected key in [extend]; only useDefault is permitted")
    return faults


def allowlist_faults(config: dict, today: datetime.date) -> list[str]:
    """Return policy faults of a parsed .gitleaks.toml dict evaluated on today."""
    if not isinstance(today, datetime.date) or isinstance(today, datetime.datetime):
        raise TypeError("today must be a datetime.date")
    if not isinstance(config, dict):
        return ["config: expected top-level table"]
    faults = top_level_faults(config)
    allowlists = config.get("allowlists", [])
    if not isinstance(allowlists, list):
        faults.append("allowlists: must be a list of tables")
    elif len(allowlists) > MAX_ALLOWLISTS:
        faults.append(f"allowlists: {len(allowlists)} entries exceed bound of {MAX_ALLOWLISTS}")
    else:
        for index, item in enumerate(allowlists):
            faults.extend(item_faults(item, index, today))
    return faults


def standards_faults(text: str) -> list[str]:
    """Return a fault when .standards.yaml text contains any HISS-12 substring."""
    if "HISS-12" in text:
        return [STANDARDS_HISS12_FAULT]
    return []


def valid_item(**overrides: object) -> dict:
    """Return one valid [[allowlists]] item dict with optional field overrides."""
    item: dict[str, object] = {
        "description": VALID_DESCRIPTION,
        "condition": "AND",
        "targetRules": ["generic-api-key"],
        "paths": [VALID_PATH],
        "regexes": [f"^{PLANTED_DIGEST}$"],
    }
    item.update(overrides)
    return item


def valid_config(items: list[dict] | None = None, **top_overrides: object) -> dict:
    """Return a valid parsed .gitleaks.toml dict with optional item list and top-level overrides."""
    config: dict[str, object] = {
        "title": "fae gitleaks policy",
        "extend": {"useDefault": True},
        "allowlists": [valid_item()] if items is None else items,
    }
    config.update(top_overrides)
    return config


class SecretScopeTests(unittest.TestCase):
    """Positive, negative and boundary checks for .gitleaks.toml and .standards.yaml secret scoping."""

    def test_repository_gitleaks_toml_passes_today(self) -> None:
        """The repository .gitleaks.toml parses with tomllib, holds allowlists and has zero faults today."""
        config = tomllib.loads(GITLEAKS_PATH.read_text(encoding="utf-8"))
        self.assertTrue(config.get("allowlists"), ".gitleaks.toml holds no [[allowlists]] entries")
        self.assertEqual(allowlist_faults(config, datetime.date.today()), [])

    def test_repository_standards_yaml_has_no_hiss12(self) -> None:
        """The repository .standards.yaml carries no HISS-12 entry."""
        text = STANDARDS_PATH.read_text(encoding="utf-8")
        self.assertEqual(standards_faults(text), [])

    def test_deleted_hiss12_entry_gives_one_fault(self) -> None:
        """The pre-fix HISS-12 entry removed from .standards.yaml produces exactly one fault."""
        self.assertEqual(standards_faults(DELETED_HISS12_ENTRY), [STANDARDS_HISS12_FAULT])

    def test_paths_only_and_rule_only_items_are_refused(self) -> None:
        """A paths-only item and a rule-only item are both refused with per-key faults."""
        paths_only = {"description": VALID_DESCRIPTION, "condition": "AND", "paths": [VALID_PATH]}
        rule_only = {"description": VALID_DESCRIPTION, "condition": "AND", "targetRules": ["generic-api-key"]}
        paths_faults = allowlist_faults(valid_config([paths_only]), TODAY_SAMPLE)
        rule_faults = allowlist_faults(valid_config([rule_only]), TODAY_SAMPLE)
        self.assertEqual(len(paths_faults), 2, paths_faults)
        self.assertTrue(any("allowlists[0].targetRules" in fault for fault in paths_faults))
        self.assertTrue(any("allowlists[0].regexes" in fault for fault in paths_faults))
        self.assertEqual(len(rule_faults), 2, rule_faults)
        self.assertTrue(any("allowlists[0].paths" in fault for fault in rule_faults))
        self.assertTrue(any("allowlists[0].regexes" in fault for fault in rule_faults))

    def test_condition_or_and_missing_condition_are_refused(self) -> None:
        """condition = 'OR' and a missing condition key each produce a condition fault."""
        or_faults = allowlist_faults(valid_config([valid_item(condition="OR")]), TODAY_SAMPLE)
        without_condition = valid_item()
        del without_condition["condition"]
        missing_faults = allowlist_faults(valid_config([without_condition]), TODAY_SAMPLE)
        self.assertEqual(len(or_faults), 1, or_faults)
        self.assertIn("allowlists[0].condition", or_faults[0])
        self.assertEqual(len(missing_faults), 1, missing_faults)
        self.assertIn("allowlists[0].condition", missing_faults[0])

    def test_unanchored_or_non_literal_paths_are_refused(self) -> None:
        """Paths missing ^ or $, wildcard paths and unescaped metacharacters are refused."""
        bad_paths = (
            r"research/v0\.48/manifest\.json$",
            r"^research/v0\.48/manifest\.json",
            r"research/v0\.48/manifest\.json",
            r"^research/.*$",
            r"^research/v0.48/manifest.json$",
            r"^research/foo\$",
            r"^research/foo\\\$",
            r"^$",
            "^research/a\nb$",
            "^research/a\\\nb$",
        )
        for bad_path in bad_paths:
            with self.subTest(path=bad_path):
                faults = allowlist_faults(valid_config([valid_item(paths=[bad_path])]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("allowlists[0].paths", faults[0])

    def test_non_value_regexes_are_refused(self) -> None:
        """Wildcard regexes and sha256 character-class patterns (not one digest value) are refused."""
        bad_regexes = (
            ".*",
            "^[0-9a-f]{64}$",
            PLANTED_DIGEST,
            f"^{PLANTED_DIGEST[:63]}$",
            f"^{PLANTED_DIGEST.upper()}$",
        )
        for bad_regex in bad_regexes:
            with self.subTest(regex=bad_regex):
                faults = allowlist_faults(valid_config([valid_item(regexes=[bad_regex])]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("allowlists[0].regexes", faults[0])

    def test_extra_item_keys_are_refused(self) -> None:
        """Extra [[allowlists]] keys such as commits and regexTarget are refused by name."""
        for extra_key, extra_val in (("commits", ["abc"]), ("regexTarget", "line"), ("stopwords", ["key"])):
            with self.subTest(key=extra_key):
                faults = allowlist_faults(valid_config([valid_item(**{extra_key: extra_val})]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(f"allowlists[0].{extra_key}", faults[0])

    def test_legacy_allowlist_and_non_default_extend_are_refused(self) -> None:
        """A legacy singular [allowlist] table and [extend] useDefault = false are both refused."""
        legacy = tomllib.loads('[extend]\nuseDefault = true\n\n[allowlist]\npaths = ["^a$"]\n')
        legacy_faults = allowlist_faults(legacy, TODAY_SAMPLE)
        self.assertEqual(len(legacy_faults), 1, legacy_faults)
        self.assertIn("allowlist", legacy_faults[0])

        no_default = tomllib.loads("[extend]\nuseDefault = false\n")
        extend_faults = allowlist_faults(no_default, TODAY_SAMPLE)
        self.assertEqual(len(extend_faults), 1, extend_faults)
        self.assertIn("extend.useDefault", extend_faults[0])

        disabled = valid_config(extend={"useDefault": True, "disabledRules": ["generic-api-key"]})
        disabled_faults = allowlist_faults(disabled, TODAY_SAMPLE)
        self.assertEqual(len(disabled_faults), 1, disabled_faults)
        self.assertIn("extend.disabledRules", disabled_faults[0])

    def test_description_missing_fields_and_wrong_intervals_are_refused(self) -> None:
        """Descriptions missing category or expires, or with wrong MEL interval math, are refused."""
        bad_descriptions = (
            "manifest sha256 digest | entered: 2026-11-30 | expires: 2027-03-30",
            "manifest sha256 digest | category: D | entered: 2026-11-30",
            "manifest sha256 digest | category: D | entered: 2026-11-30 | expires: 2027-03-31",
            "manifest sha256 digest | category: A | entered: 2026-12-01 | expires: 2026-12-01",
            "manifest sha256 digest | category: D | entered: 2026-02-29 | expires: 2026-06-29",
        )
        for desc in bad_descriptions:
            with self.subTest(description=desc):
                faults = allowlist_faults(valid_config([valid_item(description=desc)]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("allowlists[0].description", faults[0])

    def test_expired_entry_and_real_file_at_expiry_are_refused(self) -> None:
        """An entry expired on 2026-01-01 fails on 2026-12-01, and real .gitleaks.toml fails on 2027-03-31."""
        expired_desc = "manifest sha256 digest | category: D | entered: 2025-09-03 | expires: 2026-01-01"
        expired_item = valid_item(description=expired_desc)
        self.assertEqual(allowlist_faults(valid_config([expired_item]), datetime.date(2026, 1, 1)), [])
        expired_faults = allowlist_faults(valid_config([expired_item]), datetime.date(2026, 12, 1))
        self.assertEqual(len(expired_faults), 1, expired_faults)
        self.assertIn("allowlists[0].description", expired_faults[0])

        real_config = tomllib.loads(GITLEAKS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(allowlist_faults(real_config, datetime.date(2027, 3, 30)), [])
        real_expired = allowlist_faults(real_config, datetime.date(2027, 3, 31))
        self.assertEqual(len(real_expired), 1, real_expired)
        self.assertIn("allowlists[0].description", real_expired[0])

    def test_mel_categories_a_b_c_and_escaped_paths_pass(self) -> None:
        """MEL categories A, B (+3d) and C (+10d) and re.escape literals with metacharacters pass."""
        cases = (
            ("reason | category: A | entered: 2026-11-30 | expires: 2026-12-01", "docs/research/v048-members.tsv"),
            ("reason | category: B | entered: 2026-11-30 | expires: 2026-12-03", "dir/c++_[1].json"),
            ("reason | category: C | entered: 2026-11-30 | expires: 2026-12-10", "a/b.txt"),
        )
        for desc, literal in cases:
            with self.subTest(description=desc):
                escaped = f"^{re.escape(literal)}$"
                self.assertEqual(allowlist_faults(valid_config([valid_item(description=desc, paths=[escaped])]),
                                                  TODAY_SAMPLE), [])

    def test_single_entry_scope_lists_pass(self) -> None:
        """An allow-list item with exactly one targetRules, one paths and one regexes entry passes."""
        item = valid_item()
        self.assertEqual(len(item["targetRules"]), 1)
        self.assertEqual(len(item["paths"]), 1)
        self.assertEqual(len(item["regexes"]), 1)
        self.assertEqual(allowlist_faults(valid_config([item]), TODAY_SAMPLE), [])

    def test_empty_scope_lists_are_refused(self) -> None:
        """An empty or non-list paths, targetRules or regexes field gives one fault naming the key."""
        for key in ("paths", "targetRules", "regexes"):
            with self.subTest(key=key):
                faults = allowlist_faults(valid_config([valid_item(**{key: []})]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(f"allowlists[0].{key}", faults[0])
                self.assertIn("got 0", faults[0])
        scalar_faults = allowlist_faults(valid_config([valid_item(paths=VALID_PATH)]), TODAY_SAMPLE)
        self.assertEqual(len(scalar_faults), 1, scalar_faults)
        self.assertIn("allowlists[0].paths", scalar_faults[0])

    def test_multiple_paths_rules_or_regexes_are_refused(self) -> None:
        """Two paths, two targetRules or two regexes each produce one fault naming the key and count 2."""
        second_path = f"^{re.escape('docs/research/v048-members.tsv')}$"
        cases = (
            ("paths", [VALID_PATH, second_path]),
            ("targetRules", ["generic-api-key", "github-pat"]),
            ("regexes", [f"^{PLANTED_DIGEST}$", f"^{'b' * 64}$"]),
        )
        for key, values in cases:
            with self.subTest(key=key):
                faults = allowlist_faults(valid_config([valid_item(**{key: values})]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(f"allowlists[0].{key}", faults[0])
                self.assertIn("got 2", faults[0])

    def test_entered_equal_to_today_passes(self) -> None:
        """An entry whose entered date equals today passes at the boundary."""
        desc_d = "manifest sha256 digest | category: D | entered: 2026-12-01 | expires: 2027-03-31"
        desc_a = "manifest sha256 digest | category: A | entered: 2026-12-01 | expires: 2026-12-02"
        for desc in (desc_d, desc_a):
            with self.subTest(description=desc):
                self.assertEqual(allowlist_faults(valid_config([valid_item(description=desc)]), TODAY_SAMPLE), [])

    def test_future_entered_date_is_refused(self) -> None:
        """An entered date one day after today produces one fault naming the item index and both dates."""
        future_d = "manifest sha256 digest | category: D | entered: 2026-12-02 | expires: 2027-04-01"
        faults = allowlist_faults(valid_config([valid_item(description=future_d)]), TODAY_SAMPLE)
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("allowlists[0].description", faults[0])
        self.assertIn("2026-12-02", faults[0])
        self.assertIn("2026-12-01", faults[0])

        second_faults = allowlist_faults(valid_config([valid_item(), valid_item(description=future_d)]), TODAY_SAMPLE)
        self.assertEqual(len(second_faults), 1, second_faults)
        self.assertIn("allowlists[1].description", second_faults[0])


def manifest_fixture_text(digest: str) -> str:
    """Build a minimal JSON object holding the v0.48 manifest line 293 key shape for digest."""
    member = "/".join(MANIFEST_MEMBER_PARTS)
    return '{\n    "' + member + '": "' + digest + '"\n}\n'


def workflow_steps(lines: list[str]) -> list[str]:
    """Return the step blocks under `    steps:` of a single-job workflow."""
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow line count {len(lines)} exceeds {MAX_LINES}")
    steps: list[list[str]] = []
    in_steps = False
    for line in lines:
        if line == "    steps:":
            in_steps = True
        elif in_steps and line and not line.startswith("      ") and not line.startswith("#"):
            break
        elif in_steps and line.startswith("      - "):
            steps.append([line])
        elif in_steps and steps:
            steps[-1].append(line)
    return ["\n".join(step) for step in steps]


def step_index(steps: list[str], needle: str) -> int | None:
    """Return the single step index containing needle, or None when absent or duplicated."""
    if len(steps) > MAX_KEYS:
        raise ValueError(f"workflow step count {len(steps)} exceeds {MAX_KEYS}")
    matches = [idx for idx, step in enumerate(steps) if needle in step]
    return matches[0] if len(matches) == 1 else None


def has_all_markers(text: str, markers: tuple[str, ...]) -> bool:
    """Return True when every marker substring appears in text."""
    return all(marker in text for marker in markers)


def executable_run_lines(step: str) -> list[str]:
    """Return the non-comment commands in the step's literal run block."""
    run = RUN_STEP_BODY.search(step)
    if run is None:
        return []
    lines = run[1].splitlines()
    # The comprehension examines at most len(lines) lines in the run block.
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def secrets_step_faults(steps: list[str]) -> list[str]:
    """Return step-content and step-ordering faults for the secrets.yml job steps."""
    checkout = step_index(steps, "uses: actions/checkout@")
    install = step_index(steps, "gitleaks_8.30.1_linux_x64.tar.gz")
    scope = step_index(steps, SCOPE_STEP_CMD)
    # The comprehension visits at most MAX_KEYS steps, as checked by step_index.
    scans = [index for index, step in enumerate(steps) if executable_run_lines(step) == [SCAN_STEP_CMD]]
    scan = scans[0] if len(scans) == 1 else None
    faults: list[str] = []
    if checkout is None or not has_all_markers(steps[checkout], ("fetch-depth: 0", "persist-credentials: false")):
        faults.append("secrets.yml: checkout step must set fetch-depth: 0 and persist-credentials: false")
    if install is None or not has_all_markers(steps[install], INSTALL_STEP_MARKERS):
        faults.append("secrets.yml: install step must fetch v8.30.1 archive and checksums, verify sha256sum -c and set PATH")
    elif HEX64_VALUE.search(steps[install]) is None:
        faults.append("secrets.yml: install step must carry the expected 64-hex archive sha256")
    if scope is None or "FAE_REQUIRE_GITLEAKS: '1'" not in steps[scope]:
        faults.append("secrets.yml: scope step must run test_secret_*.py with FAE_REQUIRE_GITLEAKS: '1'")
    if scan is None:
        faults.append("secrets.yml: missing full-history gitleaks git step")
    order = (checkout, install, scan, scope)
    if install is not None and scan is not None and scope is not None and checkout is not None:
        if not (checkout < install and scan == install + 1 and scan < scope):
            faults.append(f"secrets.yml: step order must be checkout < install < scan < scope, got {order}")
    return faults


def draft_step_faults(steps: list[str]) -> list[str]:
    """Return faults when step 0 is not the draft stop step or any later step lacks the non-draft guard."""
    step_count = len(steps)
    if step_count > MAX_KEYS:
        raise ValueError(f"workflow step count {step_count} exceeds {MAX_KEYS}")
    if step_count == 0:
        return ["secrets.yml: missing draft pull request stop step at steps[0]"]
    faults: list[str] = []
    first = steps[0]
    if (
        not first.startswith(DRAFT_STOP_HEADER)
        or DRAFT_STOP_RUN_EXIT.search(first) is None
        or len(STEP_IF_KEY.findall(first)) != 1
    ):
        faults.append(
            "secrets.yml: steps[0] must be 'Stop on a draft pull request' with "
            "`if: github.event.pull_request.draft == true` and `exit 1`"
        )
    for index in range(1, step_count):
        step = steps[index]
        if NON_DRAFT_STEP_HEADER.match(step) is None or len(STEP_IF_KEY.findall(step)) != 1:
            faults.append(
                f"secrets.yml: steps[{index}] must carry `if: github.event.pull_request.draft != true` after `- name:`"
            )
    return faults


def secrets_workflow_faults(text: str, branches: list[str]) -> list[str]:
    """Return faults when secrets.yml misses triggers, pins, draft guards, checksums or scope checks."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"secrets.yml: {len(lines)} lines exceed bound of {MAX_LINES}"]
    faults = trigger_faults(text, branches, "secrets.yml") + group_faults(text, "secrets.yml")
    pins, pin_count = pin_faults(text, ".github/workflows/secrets.yml")
    faults.extend(pins)
    if pin_count < 1:
        faults.append("secrets.yml: holds no pinned uses: line")
    for required in ("permissions: {}", "    runs-on: ubuntu-26.04", "      contents: read"):
        if required not in lines:
            faults.append(f"secrets.yml: missing `{required.strip()}`")
    steps = workflow_steps(lines)
    faults.extend(draft_step_faults(steps))
    faults.extend(secrets_step_faults(steps))
    return faults


def gitleaks_dir_args(binary: str, report_path: pathlib.Path) -> list[str]:
    """Return the redacted gitleaks dir argument list used by scan_fixture."""
    return [
        binary,
        "dir",
        "--config",
        str(GITLEAKS_PATH),
        "--no-banner",
        "--redact",
        "--report-format",
        "json",
        "--report-path",
        str(report_path),
        "--exit-code",
        "1",
        ".",
    ]


def isolated_git_env() -> dict[str, str]:
    """Build the isolated C locale environment shared by the directory and Git replays."""
    # The comprehension examines at most len(os.environ) inherited entries.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    return env


class GitleaksReplayTests(unittest.TestCase):
    """Replay tests that run gitleaks dir against temporary fixtures with the repository .gitleaks.toml."""

    def resolve_gitleaks(self) -> str:
        """Return the gitleaks binary on PATH, skipping unless FAE_REQUIRE_GITLEAKS=1 demands failure."""
        binary = shutil.which("gitleaks", path=os.environ.get("PATH", ""))
        if binary is not None:
            return binary
        if os.environ.get("FAE_REQUIRE_GITLEAKS") == "1":
            self.fail(f"{GITLEAKS_INSTALL_HINT} (FAE_REQUIRE_GITLEAKS=1)")
        self.skipTest(GITLEAKS_INSTALL_HINT)

    def scan_fixture(self, files: dict[str, str]) -> tuple[int, list[dict]]:
        """Write files into a TemporaryDirectory and run gitleaks dir with cwd set to the fixture root."""
        binary = self.resolve_gitleaks()
        if len(files) > MAX_KEYS:
            raise ValueError(f"fixture file count {len(files)} exceeds {MAX_KEYS}")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = pathlib.Path(tmp)
            fixture_dir = tmp_root / "fixture"
            fixture_dir.mkdir()
            # The loop writes at most MAX_KEYS fixture files.
            for rel_path, content in files.items():
                target = fixture_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            report_path = tmp_root / "r.json"
            proc = subprocess.run(
                gitleaks_dir_args(binary, report_path),
                cwd=fixture_dir,
                env=isolated_git_env(),
                capture_output=True,
                text=True,
                timeout=GITLEAKS_TIMEOUT_S,
                check=False,
            )
            self.assertTrue(report_path.is_file(), f"gitleaks wrote no report (rc={proc.returncode}): {proc.stderr}")
            return proc.returncode, json.loads(report_path.read_text(encoding="utf-8"))

    def test_scan_fixture_args_pass_bare_redact_once(self) -> None:
        """The scan_fixture argument list holds bare --redact once without a percent value."""
        args = gitleaks_dir_args("gitleaks", pathlib.Path("r.json"))
        self.assertLessEqual(len(args), MAX_KEYS)
        redact_args = [arg for arg in args[:MAX_KEYS] if arg.startswith("-") and "redact" in arg.lower()]
        self.assertEqual(args.count("--redact"), 1, args)
        self.assertEqual(redact_args, ["--redact"], args)

    def test_scan_fixture_passes_git_isolation_to_gitleaks(self) -> None:
        """The directory replay uses the isolated Git environment and the C locale."""
        with (
            mock.patch.dict(os.environ, {"GIT_DIR": "fixture-git-dir", **GERMAN_LOCALE}),
            mock.patch.object(subprocess, "run", wraps=subprocess.run) as run,
        ):
            self.assertEqual(self.scan_fixture({"README.md": "Ordinary data.\n"}), (0, []))
            run.assert_called_once()
            env = run.call_args.kwargs["env"]
            self.assertTrue(env == isolated_git_env(), "Unexpected fixture environment")
        self.assertFalse("GIT_DIR" in env, "GIT_DIR reached gitleaks")
        self.assertEqual(env.get("LC_ALL"), "C")
        self.assertFalse("LANGUAGE" in env, "LANGUAGE reached gitleaks")

    def test_known_digest_at_allowlisted_path_is_allowed(self) -> None:
        """The known v0.48 manifest sha256 at research/v0.48/manifest.json exits 0 with an empty report."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        rc, findings = self.scan_fixture({MANIFEST_REL_PATH: manifest_fixture_text(digest)})
        self.assertEqual(rc, 0, findings)
        self.assertEqual(findings, [])

    def test_different_digest_at_allowlisted_path_is_reported(self) -> None:
        """A different 64-hex value at research/v0.48/manifest.json with the same key shape is reported."""
        digest = "".join(OTHER_DIGEST_PARTS)
        rc, findings = self.scan_fixture({MANIFEST_REL_PATH: manifest_fixture_text(digest)})
        self.assertEqual(rc, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0]["RuleID"], "generic-api-key")
        self.assertEqual(findings[0]["File"], MANIFEST_REL_PATH)

    def test_known_digest_at_other_path_is_reported(self) -> None:
        """The known sha256 value at research/v0.48/other.json is reported as generic-api-key."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        rc, findings = self.scan_fixture({OTHER_REL_PATH: manifest_fixture_text(digest)})
        self.assertEqual(rc, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0]["RuleID"], "generic-api-key")
        self.assertEqual(findings[0]["File"], OTHER_REL_PATH)

    def test_planted_generic_api_key_assignment_is_reported(self) -> None:
        """An assignment assembled at run time is reported as generic-api-key with Secret redacted."""
        lhs = "_".join(("api", "key"))
        value = "".join(PLANTED_VALUE_CHUNKS)
        rc, findings = self.scan_fixture({"settings.toml": f'{lhs} = "{value}"\n'})
        self.assertEqual(rc, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0]["RuleID"], "generic-api-key")
        self.assertEqual(findings[0]["File"], "settings.toml")
        self.assertNotIn(value, json.dumps(findings))
        self.assertEqual(findings[0]["Secret"], "REDACTED")

    def test_secrets_workflow_file_has_no_gitleaks_findings(self) -> None:
        """The repository .github/workflows/secrets.yml produces zero gitleaks findings."""
        workflow_text = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        rc, findings = self.scan_fixture({".github/workflows/secrets.yml": workflow_text})
        self.assertEqual(rc, 0, findings)
        self.assertEqual(findings, [])

    def test_missing_gitleaks_skips_without_require_env(self) -> None:
        """With PATH patched to an empty directory and FAE_REQUIRE_GITLEAKS unset, replay skips with hint."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        with tempfile.TemporaryDirectory() as empty_dir, mock.patch.dict(os.environ, {"PATH": empty_dir}):
            os.environ.pop("FAE_REQUIRE_GITLEAKS", None)
            try:
                self.scan_fixture({MANIFEST_REL_PATH: manifest_fixture_text(digest)})
            except unittest.SkipTest as skipped:
                self.assertIn("gitleaks not on PATH;", str(skipped))
            else:
                self.fail("expected SkipTest when gitleaks is absent and FAE_REQUIRE_GITLEAKS is unset")

    def test_missing_gitleaks_fails_when_require_env_is_set(self) -> None:
        """With PATH patched to an empty directory and FAE_REQUIRE_GITLEAKS=1, replay fails instead of skipping."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        env_patch = {"PATH": "", "FAE_REQUIRE_GITLEAKS": "1"}
        with tempfile.TemporaryDirectory() as empty_dir:
            env_patch["PATH"] = empty_dir
            with mock.patch.dict(os.environ, env_patch):
                try:
                    self.scan_fixture({MANIFEST_REL_PATH: manifest_fixture_text(digest)})
                except unittest.SkipTest as skipped:
                    self.fail(f"FAE_REQUIRE_GITLEAKS=1 skipped instead of failing: {skipped}")
                except AssertionError as error:
                    self.assertIn("gitleaks not on PATH;", str(error))
                else:
                    self.fail("expected failure when gitleaks is absent and FAE_REQUIRE_GITLEAKS=1")


class SecretsWorkflowTests(unittest.TestCase):
    """Check draft guards, the runner and the ordering of scan and scope steps in secrets.yml."""

    def _assert_planted_faults(self, base: str, branches: list[str], cases) -> None:
        """Assert each case changes the workflow and reports the expected fault count and tokens."""
        for label, mutated, tokens in cases:
            with self.subTest(case=label):
                self.assertNotEqual(mutated, base)
                faults = secrets_workflow_faults(mutated, branches)
                self.assertEqual(len(faults), len(tokens), faults)
                for token in tokens:
                    self.assertTrue(any(token in fault for fault in faults), faults)

    def test_repository_secrets_workflow_scans_before_scope_tests(self) -> None:
        """The repository secrets.yml passes trigger, pin, runner, draft-stop, checksum and step-ordering checks."""
        branches, _ = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        text = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(text, branches), [])
        self.assertIn("        # yamllint disable-line rule:line-length\n        uses: actions/checkout@", text)
        self.assertNotIn("          # yamllint", text)

    def test_secrets_workflow_refuses_missing_or_misordered_steps(self) -> None:
        """Removing the scope check, FAE_REQUIRE_GITLEAKS, fetch-depth or sha256sum, or swapping steps, fails."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        scope_block = (
            "      - name: Check secret exception scope and expiry\n"
            "        if: github.event.pull_request.draft != true\n"
            "        shell: bash\n"
            "        env:\n"
            "          FAE_REQUIRE_GITLEAKS: '1'\n"
            "        run: |\n"
            f"          {SCOPE_STEP_CMD}\n"
        )
        scan_block = (
            "      - name: Scan git history with gitleaks\n"
            "        if: github.event.pull_request.draft != true\n"
            "        shell: bash\n"
            "        run: |\n"
            f"          {SCAN_STEP_CMD}\n"
        )
        swapped = base.replace(scan_block + "\n" + scope_block, scope_block + "\n" + scan_block)
        self.assertNotEqual(swapped, base)
        scope_fault = "scope step must run test_secret_*.py with FAE_REQUIRE_GITLEAKS: '1'"
        checkout_fault = "checkout step must set fetch-depth: 0 and persist-credentials: false"
        install_fault = "install step must fetch v8.30.1 archive and checksums, verify sha256sum -c and set PATH"
        mutations = (
            ("missing_scope_step", base.replace(scope_block, ""), (scope_fault,)),
            ("disabled_require_env", base.replace("FAE_REQUIRE_GITLEAKS: '1'", "FAE_REQUIRE_GITLEAKS: '0'"),
             (scope_fault,)),
            ("shallow_checkout", base.replace("fetch-depth: 0", "fetch-depth: 1"), (checkout_fault,)),
            ("persisted_credentials", base.replace("persist-credentials: false", "persist-credentials: true"),
             (checkout_fault,)),
            ("missing_sha256sum", base.replace("sha256sum -c", "true"), (install_fault,)),
            ("scan_after_scope", swapped, ("step order must be checkout < install < scan < scope, got (1, 2, 4, 3)",)),
            ("commented_scan", base.replace(f"          {SCAN_STEP_CMD}", f"          # {SCAN_STEP_CMD}"),
             ("missing full-history gitleaks git step",)),
        )
        self._assert_planted_faults(base, branches, mutations)
        steps = workflow_steps(base.splitlines())
        self.assertEqual(len(steps), 5)
        self.assertEqual(
            secrets_step_faults([steps[0], steps[1], steps[3], steps[2], steps[4]]),
            ["secrets.yml: step order must be checkout < install < scan < scope, got (1, 3, 2, 4)"],
        )

    def test_secrets_workflow_refuses_missing_or_malformed_archive_sha256(self) -> None:
        """Install step copies with the archive sha256 removed, 63-hex or 65-hex each give one 64-hex sha256 fault."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        steps = workflow_steps(base.splitlines())
        self.assertEqual(step_index(steps, "gitleaks_8.30.1_linux_x64.tar.gz"), 2)
        digest = HEX64_VALUE.search(steps[2]).group(0)
        self.assertEqual(base.count(digest), 1)
        expected = ["secrets.yml: install step must carry the expected 64-hex archive sha256"]
        for label, replacement in (
            ("digest_removed", ""),
            ("boundary_63_hex", digest[:-1]),
            ("boundary_65_hex", digest + "0"),
        ):
            with self.subTest(case=label):
                planted = base.replace(digest, replacement, 1)
                self.assertNotEqual(planted, base)
                self.assertEqual(secrets_workflow_faults(planted, branches), expected)

    def test_secrets_workflow_refuses_draft_and_runner_regressions(self) -> None:
        """Planted copies missing the stop step, exit 1, non-draft guards or ubuntu-26.04, or misordered, fail."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        steps = workflow_steps(base.splitlines())
        self.assertEqual(len(steps), 5)
        stop_block = steps[0] + "\n"
        checkout_block = steps[1] + "\n"
        moved_after_checkout = base.replace(stop_block + checkout_block, checkout_block + stop_block, 1)
        later_names = (
            (1, "Check out the source"),
            (2, "Install gitleaks v8.30.1"),
            (3, "Scan git history with gitleaks"),
            (4, "Check secret exception scope and expiry"),
        )
        cases: list[tuple[str, str, tuple[str, ...]]] = [
            ("missing_stop_step", base.replace(stop_block, "", 1), ("steps[0]",)),
            ("stop_after_checkout", moved_after_checkout, ("steps[0]", "steps[1]")),
            ("stop_without_exit_1", base.replace("          exit 1\n", "", 1), ("steps[0]",)),
            ("runner_ubuntu_24_04", base.replace("    runs-on: ubuntu-26.04\n", "    runs-on: ubuntu-24.04\n", 1),
             ("runs-on: ubuntu-26.04",)),
        ]
        for index, name in later_names:
            guarded = f"      - name: {name}\n        if: github.event.pull_request.draft != true\n"
            cases.append((f"missing_guard_step_{index}", base.replace(guarded, f"      - name: {name}\n", 1),
                          (f"steps[{index}]",)))
        self._assert_planted_faults(base, branches, cases)

    def test_secrets_workflow_refuses_inverted_or_bypassed_draft_conditions(self) -> None:
        """An inverted `draft != true` stop condition, empty/excess steps or duplicate/commented tokens fail."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        inverted = base.replace(
            DRAFT_STOP_HEADER,
            "      - name: Stop on a draft pull request\n"
            "        if: github.event.pull_request.draft != true\n",
            1,
        )
        self.assertNotEqual(inverted, base)
        inverted_faults = secrets_workflow_faults(inverted, branches)
        self.assertEqual(len(inverted_faults), 1, inverted_faults)
        self.assertIn("steps[0]", inverted_faults[0])

        dup_stop_if = base.replace("        shell: bash\n", "        if: false\n        shell: bash\n", 1)
        dup_later_if = base.replace(
            "      - name: Scan git history with gitleaks\n"
            "        if: github.event.pull_request.draft != true\n",
            "      - name: Scan git history with gitleaks\n"
            "        if: github.event.pull_request.draft != true\n"
            "        if: always()\n",
            1,
        )
        commented_exit = base.replace("          exit 1\n", "          # exit 1\n", 1)
        stop_token = "steps[0] must be 'Stop on a draft pull request'"
        cases = (
            ("dup_stop_if", dup_stop_if, (stop_token,)),
            ("dup_later_if", dup_later_if, ("steps[3] must carry",)),
            ("commented_exit", commented_exit, (stop_token,)),
        )
        self._assert_planted_faults(base, branches, cases)
        self.assertEqual(draft_step_faults([]), ["secrets.yml: missing draft pull request stop step at steps[0]"])
        with self.assertRaises(ValueError):
            draft_step_faults(["      - name: x"] * (MAX_KEYS + 1))


if __name__ == "__main__":
    unittest.main()

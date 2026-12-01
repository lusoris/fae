# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that secret-scan exceptions live in .gitleaks.toml allowlists scoped by exact value, path, rule and expiry.

A HISS-12 entry in .standards.yaml matches on path and rule id only (or on a commit-bound fingerprint that a squash
merge invalidates), excusing every finding of that rule in the file instead of one known non-secret digest (PR 12,
Sourcery review 6111260304). Every secret exception therefore lives in .gitleaks.toml under [[allowlists]] with
[extend] useDefault = true, condition = "AND", targetRules, anchored literal paths, anchored 64-hex sha256 value
regexes, and a MEL category, entry date and non-expired expiry date in description; .standards.yaml carries no
HISS-12 text. Planted configurations and the pre-fix HISS-12 block verify each refusal.
"""

import datetime
import pathlib
import re
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
GITLEAKS_PATH = ROOT / ".gitleaks.toml"
STANDARDS_PATH = ROOT / ".standards.yaml"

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
MAX_PATTERNS = 64
MAX_KEYS = 32

PLANTED_DIGEST = "a" * 64
VALID_PATH = r"^research/v0\.48/manifest\.json$"
VALID_DESCRIPTION = "manifest sha256 digest | category: D | entered: 2026-11-30 | expires: 2027-03-30"
TODAY_SAMPLE = datetime.date(2026, 12, 1)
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
    """Return the faults of a required non-empty list of strings on allowlists[index]."""
    where = f"allowlists[{index}].{key}"
    values = item.get(key)
    if not isinstance(values, list) or not values:
        return [f"{where}: must be a non-empty list ({requirement})"]
    if len(values) > MAX_PATTERNS:
        return [f"{where}: {len(values)} entries exceed bound of {MAX_PATTERNS}"]
    return [
        f"{where}: invalid entry {entry!r} ({requirement})"
        for entry in values
        if not isinstance(entry, str) or not check(entry)
    ]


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


if __name__ == "__main__":
    unittest.main()

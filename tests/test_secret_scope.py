# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that secret-scan exceptions live in .gitleaks.toml allowlists scoped by exact value, path, rule and expiry.

A HISS-12 entry in .standards.yaml matches on path and rule id only (or on a commit-bound fingerprint that a squash
merge invalidates), excusing every finding of that rule in the file instead of one known non-secret digest (PR 12,
Sourcery review 6111260304). Every secret exception therefore lives in .gitleaks.toml under [[allowlists]] with
[extend] useDefault = true, condition = "AND", single-entry targetRules, anchored literal paths and anchored 64-hex
sha256 value regexes, plus a MEL category, non-future entry date and non-expired expiry date in description;
.standards.yaml carries no HISS-12 text. Temporary fixtures replay gitleaks dir.

The workflow check compares the entire parsed secrets.yml with the expected model below.
It checks trigger and concurrency policy on a rendering of the model, with the input used for diagnostics on YAML
errors. The model accepts any checkout commit with 40 lowercase hex digits. The repository pin assertion separately
checks the version comment and the pin's source spelling. Text edits use the test-owned workflow fixture.
Update the expected model in the same change whenever the fixed parsed values in secrets.yml change.
"""

from __future__ import annotations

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
from test_workflow_pins import (
    MAX_LINES,
    MAX_NODES,
    SCALAR_KEY_TAGS,
    YAML_TAG,
    _yaml_fault,
    compose_workflow,
    guard_numeric_scalar,
    pin_faults,
    yaml,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
GITLEAKS_PATH = ROOT / ".gitleaks.toml"
STANDARDS_PATH = ROOT / ".standards.yaml"
SECRETS_WORKFLOW_PATH = ROOT / ".github" / "workflows" / "secrets.yml"
SECRETS_WORKFLOW_NAME = ".github/workflows/secrets.yml"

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
GITLEAKS_INSTALL_HINT = (
    "gitleaks not on PATH; install with mise use --global gitleaks@8.30.1 "
    "or the gitleaks v8.30.1 release archive binary"
)
SCOPE_STEP_NAME = "Check secret exception scope and expiry"
SCAN_STEP_NAME = "Scan git history with gitleaks"
NON_DRAFT_IF = "github.event.pull_request.draft != true"
SCOPE_DISCOVERY_ARGS = "-I -B -m unittest discover -s tests -p 'test_secret_scope.py'"
SCOPE_STEP_RUN = (
    'python3 -m venv "$RUNNER_TEMP/fae-test"\n'
    '"$RUNNER_TEMP/fae-test/bin/python" -m pip install --require-hashes -r requirements-test.txt\n'
    f'"$RUNNER_TEMP/fae-test/bin/python" {SCOPE_DISCOVERY_ARGS}\n'
)
SCAN_STEP_CMD = "gitleaks git --config .gitleaks.toml --redact --exit-code 1 --no-banner ."
DRAFT_STEP_NAME = "Stop on a draft pull request"
DRAFT_STEP_IF = "github.event.pull_request.draft == true"
DRAFT_STEP_ENV = {
    "TITLE": "Gate not run on a draft",
    "MESSAGE": (
        "The gate did not run because the pull request is a draft. "
        "It runs when the pull request is marked ready for review."
    ),
}
DRAFT_STEP_RUN = (
    'echo "::error title=$TITLE::$MESSAGE"\n'
    'echo "$MESSAGE" >> "$GITHUB_STEP_SUMMARY"\n'
    "exit 1\n"
)
CHECKOUT_STEP_NAME = "Check out the source"
CHECKOUT_PIN = re.compile(r"actions/checkout@[0-9a-f]{40}")
INSTALL_STEP_NAME = "Install gitleaks v8.30.1"
INSTALL_ARCHIVE_SHA256 = "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
INSTALL_STEP_RUN = r"""set -euo pipefail
archive="gitleaks_8.30.1_linux_x64.tar.gz"
checksums="gitleaks_8.30.1_checksums.txt"
base="https://github.com/gitleaks/gitleaks/releases/download/v8.30.1"
work_dir="$(mktemp -d "${RUNNER_TEMP}/gitleaks.XXXXXX")"
bin_dir="${work_dir}/bin"
mkdir -p "${bin_dir}"
curl --proto '=https' --tlsv1.2 -fsSL \
  --connect-timeout 15 --max-time 120 \
  -o "${work_dir}/${archive}" "${base}/${archive}"
curl --proto '=https' --tlsv1.2 -fsSL \
  --connect-timeout 15 --max-time 120 \
  -o "${work_dir}/${checksums}" "${base}/${checksums}"
grep -Fx -- "${ARCHIVE_SHA256}  ${archive}" \
  "${work_dir}/${checksums}" >/dev/null
(
  cd "${work_dir}"
  printf '%s  %s\n' "${ARCHIVE_SHA256}" "${archive}" | sha256sum -c -
)
tar --no-same-owner -xzf "${work_dir}/${archive}" \
  -C "${bin_dir}" gitleaks
chmod 0755 "${bin_dir}/gitleaks"
"${bin_dir}/gitleaks" version
printf '%s\n' "${bin_dir}" >> "${GITHUB_PATH}"
"""
MAX_WORKFLOW_FAULTS = 16
WORKFLOW_SCALAR_TAGS = SCALAR_KEY_TAGS | {f"{YAML_TAG}binary", f"{YAML_TAG}timestamp"}
EXPECTED_WORKFLOW = {
    "name": "Secret scan",
    "on": {
        "pull_request": {"types": ["opened", "synchronize", "reopened", "ready_for_review", "edited"]},
        "push": {"branches": ["main"]},
        "merge_group": None,
    },
    "permissions": {},
    "concurrency": {
        "group": (
            "${{ github.workflow }}-${{ github.event.pull_request.number }}-${{ "
            "github.event.pull_request.head.sha || github.run_id }}"
        ),
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    },
    "jobs": {
        "secrets": {
            "name": "Secret scan",
            "runs-on": "ubuntu-26.04",
            "timeout-minutes": 10,
            "permissions": {"contents": "read"},
            "steps": [
                {"name": DRAFT_STEP_NAME, "if": DRAFT_STEP_IF, "shell": "bash",
                 "env": DRAFT_STEP_ENV, "run": DRAFT_STEP_RUN},
                {"name": CHECKOUT_STEP_NAME, "if": NON_DRAFT_IF, "uses": CHECKOUT_PIN,
                 "with": {"fetch-depth": 0, "persist-credentials": False}},
                {"name": INSTALL_STEP_NAME, "if": NON_DRAFT_IF, "shell": "bash",
                 "env": {"ARCHIVE_SHA256": INSTALL_ARCHIVE_SHA256}, "run": INSTALL_STEP_RUN},
                {"name": SCOPE_STEP_NAME, "if": NON_DRAFT_IF, "shell": "bash",
                 "env": {"FAE_REQUIRE_GITLEAKS": "1"}, "run": SCOPE_STEP_RUN},
                {"name": SCAN_STEP_NAME, "if": NON_DRAFT_IF, "shell": "bash", "run": SCAN_STEP_CMD + "\n"},
            ],
        },
    },
}
# Independent source text for mutation tests. The live workflow may use different YAML spelling.
SECRETS_WORKFLOW_FIXTURE = r"""# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
---
# Enforces .gitleaks.toml allow-list expiry and scope before scanning history.
name: Secret scan

'on':
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review, edited]
  push:
    branches: ['main']
  merge_group:

permissions: {}

concurrency:
  # One group per pull request number and head commit: an event for an older
  # head cannot cancel the run of a newer one, and two pull requests from one
  # head commit keep their own runs (tests/test_required_triggers.py).
  group: >-
    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{
    github.event.pull_request.head.sha || github.run_id }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  secrets:
    name: Secret scan
    runs-on: ubuntu-26.04
    timeout-minutes: 10
    permissions:
      contents: read
    steps:
      - name: Stop on a draft pull request
        if: github.event.pull_request.draft == true
        shell: bash
        env:
          TITLE: Gate not run on a draft
          MESSAGE: >-
            The gate did not run because the pull request is a draft.
            It runs when the pull request is marked ready for review.
        run: |
          echo "::error title=$TITLE::$MESSAGE"
          echo "$MESSAGE" >> "$GITHUB_STEP_SUMMARY"
          exit 1

      - name: Check out the source
        if: github.event.pull_request.draft != true
        # yamllint disable-line rule:line-length
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false

      - name: Install gitleaks v8.30.1
        if: github.event.pull_request.draft != true
        shell: bash
        env:
          ARCHIVE_SHA256: >-
            551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
        run: |
          set -euo pipefail
          archive="gitleaks_8.30.1_linux_x64.tar.gz"
          checksums="gitleaks_8.30.1_checksums.txt"
          base="https://github.com/gitleaks/gitleaks/releases/download/v8.30.1"
          work_dir="$(mktemp -d "${RUNNER_TEMP}/gitleaks.XXXXXX")"
          bin_dir="${work_dir}/bin"
          mkdir -p "${bin_dir}"
          curl --proto '=https' --tlsv1.2 -fsSL \
            --connect-timeout 15 --max-time 120 \
            -o "${work_dir}/${archive}" "${base}/${archive}"
          curl --proto '=https' --tlsv1.2 -fsSL \
            --connect-timeout 15 --max-time 120 \
            -o "${work_dir}/${checksums}" "${base}/${checksums}"
          grep -Fx -- "${ARCHIVE_SHA256}  ${archive}" \
            "${work_dir}/${checksums}" >/dev/null
          (
            cd "${work_dir}"
            printf '%s  %s\n' "${ARCHIVE_SHA256}" "${archive}" | sha256sum -c -
          )
          tar --no-same-owner -xzf "${work_dir}/${archive}" \
            -C "${bin_dir}" gitleaks
          chmod 0755 "${bin_dir}/gitleaks"
          "${bin_dir}/gitleaks" version
          printf '%s\n' "${bin_dir}" >> "${GITHUB_PATH}"

      - name: Check secret exception scope and expiry
        if: github.event.pull_request.draft != true
        shell: bash
        env:
          FAE_REQUIRE_GITLEAKS: '1'
        run: |
          python3 -m venv "$RUNNER_TEMP/fae-test"
          "$RUNNER_TEMP/fae-test/bin/python" -m pip install --require-hashes -r requirements-test.txt
          "$RUNNER_TEMP/fae-test/bin/python" -I -B -m unittest discover -s tests -p 'test_secret_scope.py'

      - name: Scan git history with gitleaks
        if: github.event.pull_request.draft != true
        shell: bash
        run: |
          gitleaks git --config .gitleaks.toml --redact --exit-code 1 --no-banner .
"""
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


def workflow_key(key: yaml.Node, at_root: bool) -> str:
    """Read string keys and preserve an implicit bare root on key under PyYAML's YAML 1.1 resolver."""
    if isinstance(key, yaml.ScalarNode):
        if key.tag == f"{YAML_TAG}str":
            return key.value
        if (at_root and key.tag == f"{YAML_TAG}bool" and key.value == "on"
                and key.end_mark.index - key.start_mark.index == 2):
            return "on"
    raise yaml.constructor.ConstructorError(None, None, "expected a string key", key.start_mark)


def workflow_scalar(node: yaml.ScalarNode, constructor: yaml.constructor.SafeConstructor) -> object:
    """Construct a supported scalar within the numeric bound, reporting errors at its source line."""
    if node.tag not in WORKFLOW_SCALAR_TAGS:
        raise yaml.constructor.ConstructorError(None, None, f"unsupported scalar tag {node.tag!r}", node.start_mark)
    guard_numeric_scalar(node, role="value")
    try:
        return constructor.construct_object(node)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
        raise yaml.constructor.ConstructorError(None, None, str(exc), node.start_mark) from exc


def workflow_value(root: yaml.Node) -> object:
    """Convert the bounded node tree to plain values using PyYAML only to construct scalars."""
    constructor = yaml.constructor.SafeConstructor()
    result = [None]
    pending = [(root, result, 0)]
    for _ in range(MAX_NODES):
        if not pending:
            break
        node, parent, index = pending.pop()
        if isinstance(node, yaml.MappingNode):
            mapping = {}
            parent[index] = mapping
            for key, child in reversed(node.value):
                pending.append((child, mapping, workflow_key(key, node is root)))
        elif isinstance(node, yaml.SequenceNode):
            sequence = [None] * len(node.value)
            parent[index] = sequence
            for position in range(len(node.value) - 1, -1, -1):
                pending.append((node.value[position], sequence, position))
        else:
            parent[index] = workflow_scalar(node, constructor)
    if pending:
        raise yaml.constructor.ConstructorError(
            None, None, f"workflow value exceeds {MAX_NODES} node visits", pending[-1][0].start_mark,
        )
    return result[0]


def short_value(value: object) -> str:
    """Render a compact, single-line scalar or collection description."""
    if isinstance(value, dict):
        return f"mapping with {len(value)} keys"
    if isinstance(value, list):
        return f"sequence with {len(value)} items"
    try:
        shown = repr(value)
    except ValueError:
        return f"<{type(value).__name__} outside display range>"
    return shown if len(shown) <= 128 else shown[:100] + "..." + shown[-25:]


def value_difference(expected: object, found: object) -> str:
    """Show the first differing line of a multiline string or the differing values."""
    if isinstance(expected, str) and isinstance(found, str) and ("\n" in expected or "\n" in found):
        wanted = expected.splitlines(keepends=True)
        got = found.splitlines(keepends=True)
        # One side comes from the fixed model, so the first difference can be at most one line past it.
        for index in range(len(wanted) + 1):
            left = wanted[index] if index < len(wanted) else None
            right = got[index] if index < len(got) else None
            if left != right:
                return f"line {index + 1}: expected {short_value(left)}, found {short_value(right)}"
    return f"expected {short_value(expected)}, found {short_value(found)}"


def compare_mapping(
    expected: dict, found: dict, path: str, pending: list, faults: list[str],
) -> None:
    """Report extra keys in source order and missing and shared keys in model order."""
    for key in found:
        if key in expected:
            continue
        name = key if len(key) <= 80 and re.fullmatch(r"[A-Za-z0-9_-]+", key) else short_value(key)
        faults.append(f"secrets.yml: {path}: unexpected key {name}")
    for key in expected:
        if key not in found:
            faults.append(f"secrets.yml: {path}: missing key {key}")
    for key in reversed(expected):
        if key in found:
            child_path = key if path == "workflow" else f"{path}.{key}"
            pending.append((expected[key], found[key], child_path))


def workflow_model_faults(value: object) -> list[str]:
    """Compare the parsed workflow with the complete model in a bounded, iterative walk."""
    pending = [(EXPECTED_WORKFLOW, value, "workflow")]
    faults: list[str] = []
    for _ in range(MAX_NODES):
        if not pending:
            break
        expected, found, path = pending.pop()
        prefix = f"secrets.yml: {path}: "
        if expected is CHECKOUT_PIN:
            if not isinstance(found, str) or expected.fullmatch(found) is None:
                faults.append(prefix + f"expected actions/checkout@<40 lowercase hex digits>, found {short_value(found)}")
        elif type(expected) is not type(found):
            faults.append(prefix + value_difference(expected, found))
        elif isinstance(expected, dict):
            compare_mapping(expected, found, path, pending, faults)
        elif isinstance(expected, list):
            if len(expected) != len(found):
                noun = "steps" if path == "jobs.secrets.steps" else "items"
                faults.append(prefix + f"expected {len(expected)} {noun}, found {len(found)}")
            for index in range(min(len(expected), len(found)) - 1, -1, -1):
                pending.append((expected[index], found[index], f"{path}[{index}]"))
        elif expected != found:
            faults.append(prefix + value_difference(expected, found))
    if pending:
        faults.append(f"secrets.yml: model comparison exceeds {MAX_NODES} node visits")
    return faults


def workflow_policy_text() -> str:
    """Render the model's triggers and concurrency in the layout accepted by the policy readers."""
    lines = ["'on':"]
    for event, filters in EXPECTED_WORKFLOW["on"].items():
        lines.append(f"  {event}:")
        if filters is not None:
            for key, items in filters.items():
                values = ", ".join(json.dumps(item) for item in items)
                lines.append(f"    {key}: [{values}]")
    lines.append("concurrency:")
    for key, value in EXPECTED_WORKFLOW["concurrency"].items():
        lines.append(f"  {key}: {value}")
    return "\n".join(lines) + "\n"


def secrets_workflow_faults(text: str, branches: list[str]) -> list[str]:
    """Compare bounded YAML with the model and check policy on its rendering or on invalid input."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"secrets.yml: {len(lines)} lines exceed bound of {MAX_LINES}"]
    name = "secrets.yml"
    faults, documents = compose_workflow(text, SECRETS_WORKFLOW_NAME)
    if documents is not None:
        if len(documents) != 1:
            faults.append(f"{name}: workflow: expected one YAML document")
        else:
            try:
                value = workflow_value(documents[0])
            except yaml.YAMLError as exc:
                faults.append(_yaml_fault(text, SECRETS_WORKFLOW_NAME, exc))
                documents = None
            else:
                faults.extend(workflow_model_faults(value))
    policy_text = text if documents is None else workflow_policy_text()
    faults.extend(trigger_faults(policy_text, branches, name))
    faults.extend(group_faults(policy_text, name))
    if len(faults) > MAX_WORKFLOW_FAULTS:
        return faults[:MAX_WORKFLOW_FAULTS] + [f"{name}: {len(faults) - MAX_WORKFLOW_FAULTS} more faults omitted"]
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
            for rel_path, content in files.items():
                target = fixture_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            report_path = tmp_root / "r.json"
            proc = subprocess.run(
                gitleaks_dir_args(binary, report_path),
                cwd=fixture_dir,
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


def _quote_fixture_scalar(node: yaml.ScalarNode) -> tuple[int, int, str]:
    """Make a single-quoted replacement over the scalar's source span."""
    return node.start_mark.index, node.end_mark.index, "'" + node.value.replace("'", "''") + "'"


def _has_fixture_block_header(node: yaml.Node) -> bool:
    """Identify a block collection or folded scalar that starts at a mapping entry."""
    if isinstance(node, (yaml.MappingNode, yaml.SequenceNode)):
        return not node.flow_style
    return isinstance(node, yaml.ScalarNode) and node.style == ">"


def _fixture_reformats(text: str, root: yaml.Node) -> dict[str, str]:
    """Build independent comment, key-quote, and value-quote rewrites of the fixture."""
    edits: dict[str, list[tuple[int, int, str]]] = {
        "comments on block headers": [],
        "quoted mapping keys": [],
        "quoted string values": [],
    }
    pending = [root]
    for _ in range(MAX_NODES):
        if not pending:
            break
        node = pending.pop()
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                if key.style is None:
                    edits["quoted mapping keys"].append(_quote_fixture_scalar(key))
                if _has_fixture_block_header(value):
                    end = text.index("\n", key.end_mark.index)
                    edits["comments on block headers"].append((end, end, " # layout comment"))
                pending.append(value)
        elif isinstance(node, yaml.SequenceNode):
            pending.extend(node.value)
        elif node.tag == f"{YAML_TAG}str" and node.style is None and node.start_mark.line == node.end_mark.line:
            edits["quoted string values"].append(_quote_fixture_scalar(node))
    if pending:
        raise ValueError(f"fixture reformat exceeds {MAX_NODES} node visits")
    rewritten = {}
    for name, changes in edits.items():
        result = text
        for start, end, replacement in sorted(changes, reverse=True):
            result = result[:start] + replacement + result[end:]
        rewritten[name] = result
    return rewritten


class SecretsWorkflowTests(unittest.TestCase):
    """Test the live workflow and exercise the model with edits to a test-owned fixture."""

    def test_repository_secrets_workflow_enforces_expiry_before_scan(self) -> None:
        """Check the live workflow's triggers, pins, runner, draft guards, checksum, provisioning, and step order."""
        branches, _ = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        text = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(text, branches), [])
        self.assertEqual(workflow_model_faults(workflow_value(self._workflow_document(text))), [])
        self.assertEqual(pin_faults(text, SECRETS_WORKFLOW_NAME)[0], [])
        self.assertIn("        # yamllint disable-line rule:line-length\n        uses: actions/checkout@", text)
        self.assertNotIn("          # yamllint", text)

    def _workflow_document(self, text: str) -> yaml.Node:
        """Return the sole composed document of a workflow fixture or repository file."""
        faults, documents = compose_workflow(text, SECRETS_WORKFLOW_NAME)
        self.assertEqual(faults, [])
        if documents is None:
            self.fail("expected a composed workflow")
        self.assertEqual(len(documents), 1)
        return documents[0]

    def _assert_workflow_edit(self, original: str, replacement: str, expected: list[str]) -> None:
        """Edit one occurrence in the test fixture and assert the exact fault list."""
        base = SECRETS_WORKFLOW_FIXTURE
        self.assertEqual(base.count(original), 1)
        planted = base.replace(original, replacement, 1)
        self.assertNotEqual(base, planted)
        self.assertEqual(secrets_workflow_faults(planted, ["main", "lts-*"]), expected)

    def _step_fixture(self, name: str, following: str | None = None) -> str:
        """Slice one step of the test-owned fixture for a text edit."""
        base = SECRETS_WORKFLOW_FIXTURE
        start = base.index(f"      - name: {name}\n")
        end = base.index(f"      - name: {following}\n", start + 1) if following else len(base)
        return base[start:end].rstrip("\n") + "\n"

    def _checkout_ref(self) -> tuple[str, int]:
        """Find the reference and line number used in checkout pin fixtures."""
        lines = SECRETS_WORKFLOW_FIXTURE.splitlines()
        for number in range(min(len(lines), MAX_LINES)):
            match = re.fullmatch(r"        uses: (actions/checkout@[0-9a-f]{40})[ \t]+# v\S+", lines[number])
            if match is not None:
                return match[1], number + 1
        self.fail("the workflow fixture holds no checkout pin to replace")

    def test_secrets_workflow_fixture_passes(self) -> None:
        """Accept the test-owned fixture under the repository ruleset and pin policy."""
        branches, _ = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        self.assertEqual(secrets_workflow_faults(SECRETS_WORKFLOW_FIXTURE, branches), [])
        self.assertEqual(pin_faults(SECRETS_WORKFLOW_FIXTURE, SECRETS_WORKFLOW_NAME)[0], [])

    def test_secrets_workflow_accepts_comment_after_group_indicator(self) -> None:
        """Accept an inline comment after the folded concurrency group indicator."""
        self._assert_workflow_edit("  group: >-\n", "  group: >- # One group per PR head\n", [])

    def test_secrets_workflow_accepts_quoted_pull_request_key(self) -> None:
        """Accept a quoted spelling of the pull request event key."""
        self._assert_workflow_edit("  pull_request:\n", "  'pull_request':\n", [])

    def test_secrets_workflow_accepts_bare_root_on(self) -> None:
        """Treat the YAML 1.1 boolean spelling on as a string key at the root."""
        self._assert_workflow_edit("'on':\n", "on:\n", [])

    def test_secrets_workflow_refuses_nested_boolean_key(self) -> None:
        """Report a boolean-resolved on key inside the job at its source line."""
        original = "    timeout-minutes: 10\n"
        line = SECRETS_WORKFLOW_FIXTURE[:SECRETS_WORKFLOW_FIXTURE.index(original)].count("\n") + 1
        self._assert_workflow_edit(original, "    on: true\n" + original, [
            f"{SECRETS_WORKFLOW_NAME}:{line}: YAML error: expected a string key",
        ])

    def test_secrets_workflow_accepts_semantic_reformats(self) -> None:
        """Prove each layout rewrite preserves the parsed value and produces no workflow faults."""
        text = SECRETS_WORKFLOW_FIXTURE
        root = self._workflow_document(text)
        value = workflow_value(root)
        reformats = _fixture_reformats(text, root)
        reformats["bare root on"] = text.replace("'on':\n", "on:\n", 1)
        filters = value["on"]["pull_request"]["types"]
        flow = f"    types: [{', '.join(filters)}]\n"
        block = "    types:\n" + "".join(f"      - {event}\n" for event in filters)
        reformats["block types list"] = text.replace(flow, block, 1)
        for name, reformatted in reformats.items():
            with self.subTest(reformat=name):
                self.assertNotEqual(reformatted, text)
                self.assertEqual(workflow_value(self._workflow_document(reformatted)), value)
                self.assertEqual(secrets_workflow_faults(reformatted, ["main", "lts-*"]), [])

    def test_secrets_workflow_rendered_policy_passes_repository_ruleset(self) -> None:
        """Pass both existing policy readers on the model rendering using the repository ruleset."""
        branches, _ = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        text = workflow_policy_text()
        self.assertEqual(trigger_faults(text, branches, "secrets.yml"), [])
        self.assertEqual(group_faults(text, "secrets.yml"), [])

    def test_secrets_workflow_checks_rendered_policy_against_branches(self) -> None:
        """Report a missing ruleset branch even when the workflow matches the restricted model."""
        events = EXPECTED_WORKFLOW["on"]
        filtered = {**events, "pull_request": {"branches": ["main"], **events["pull_request"]}}
        with mock.patch.dict(EXPECTED_WORKFLOW, {"on": filtered}):
            self._assert_workflow_edit("  pull_request:\n", "  'pull_request':\n    branches: ['main']\n", [
                "secrets.yml:3: pull_request branches miss lts-*",
            ])

    def test_secrets_workflow_bounds_numeric_values(self) -> None:
        """Construct a 64-character sexagesimal value and refuse a 65-character one at its source line."""
        original = "timeout-minutes: 10"
        at_bound = "1" + ":02" * 21
        over_bound = "1" + at_bound
        self.assertEqual((len(at_bound), len(over_bound)), (64, 65))
        line = SECRETS_WORKFLOW_FIXTURE[:SECRETS_WORKFLOW_FIXTURE.index(original)].count("\n") + 1
        self._assert_workflow_edit(original, f"timeout-minutes: {at_bound}", [
            "secrets.yml: jobs.secrets.timeout-minutes: expected 10, found 22680576085814393491525423728813559322",
        ])
        self._assert_workflow_edit(original, f"timeout-minutes: {over_bound}", [
            f"{SECRETS_WORKFLOW_NAME}:{line}: YAML error: numeric value exceeds 64 characters",
        ])

    def test_secrets_workflow_reports_extra_keys_in_source_order(self) -> None:
        """Report unexpected permission keys in the order they occur in the workflow."""
        self._assert_workflow_edit("permissions: {}\n", "permissions:\n  z: read\n  a: read\n  m: read\n", [
            "secrets.yml: permissions: unexpected key z",
            "secrets.yml: permissions: unexpected key a",
            "secrets.yml: permissions: unexpected key m",
        ])

    def test_secrets_workflow_compares_shared_steps_after_length_fault(self) -> None:
        """Report a missing final step and a fault in an earlier step in path order."""
        fixture = SECRETS_WORKFLOW_FIXTURE
        scan = self._step_fixture(SCAN_STEP_NAME)
        self.assertTrue(fixture.endswith(scan))
        planted = fixture.removesuffix(scan).replace("fetch-depth: 0", "fetch-depth: 1", 1)
        self.assertEqual(secrets_workflow_faults(planted, ["main", "lts-*"]), [
            "secrets.yml: jobs.secrets.steps: expected 5 steps, found 4",
            "secrets.yml: jobs.secrets.steps[1].with.fetch-depth: expected 0, found 1",
        ])

    def test_secrets_workflow_accepts_checkout_pin_rotation(self) -> None:
        """Accept a different 40-hex commit when the action is still actions/checkout."""
        ref, _ = self._checkout_ref()
        replacement = "actions/checkout@" + ("b" if ref.endswith("a" * 40) else "a") * 40
        self._assert_workflow_edit(ref, replacement, [])

    def test_secrets_workflow_refuses_other_checkout_uses(self) -> None:
        """Reject an unpinned tag and a pinned but different action."""
        ref, line = self._checkout_ref()
        tag = "actions/checkout@v7"
        other = "actions/setup-python@" + "a" * 40
        slot = "secrets.yml: jobs.secrets.steps[1].uses: expected actions/checkout@<40 lowercase hex digits>"
        cases = (
            (tag, [f".github/workflows/secrets.yml:{line}: {tag} is not pinned to a full commit id"]),
            (other, []),
        )
        for replacement, expected_pins in cases:
            with self.subTest(ref=replacement):
                self._assert_workflow_edit(ref, replacement, [f"{slot}, found {replacement!r}"])
                planted = SECRETS_WORKFLOW_FIXTURE.replace(ref, replacement, 1)
                self.assertEqual(pin_faults(planted, SECRETS_WORKFLOW_NAME)[0], expected_pins)

    def test_secrets_workflow_refuses_checkout_ref(self) -> None:
        """Reject checkout of a different ref before the scope check."""
        line = "          fetch-depth: 0\n"
        self._assert_workflow_edit(line, line + "          ref: main\n", [
            "secrets.yml: jobs.secrets.steps[1].with: unexpected key ref",
        ])

    def test_secrets_workflow_requires_merge_group(self) -> None:
        """Reject removal of the merge-group trigger."""
        self._assert_workflow_edit("  merge_group:\n", "", ["secrets.yml: on: missing key merge_group"])

    def test_secrets_workflow_requires_main_push_branch(self) -> None:
        """Reject a wildcard push branch in place of main."""
        self._assert_workflow_edit("branches: ['main']", "branches: ['*']", [
            "secrets.yml: on.push.branches[0]: expected 'main', found '*'",
        ])

    def test_secrets_workflow_refuses_inserted_step(self) -> None:
        """Reject a step that writes to the environment before scope and scan."""
        scope_header = f"      - name: {SCOPE_STEP_NAME}\n"
        extra_step = (
            "      - name: Set locale\n"
            f"        if: {NON_DRAFT_IF}\n"
            '        run: echo LC_ALL=C >> "$GITHUB_ENV"\n\n'
        )
        scope_start = 'python3 -m venv "$RUNNER_TEMP/fae-test"\n'
        extra_run = 'echo LC_ALL=C >> "$GITHUB_ENV"'
        scan_start = SCAN_STEP_CMD + "\n"
        scope = "secrets.yml: jobs.secrets.steps[3]"
        scan = "secrets.yml: jobs.secrets.steps[4]"
        self._assert_workflow_edit(scope_header, extra_step + scope_header, [
            "secrets.yml: jobs.secrets.steps: expected 5 steps, found 6",
            f"{scope}: missing key shell",
            f"{scope}: missing key env",
            f"{scope}.name: expected {SCOPE_STEP_NAME!r}, found 'Set locale'",
            f"{scope}.run: line 1: expected {scope_start!r}, found {extra_run!r}",
            f"{scan}: unexpected key env",
            f"{scan}.name: expected {SCAN_STEP_NAME!r}, found {SCOPE_STEP_NAME!r}",
            f"{scan}.run: line 1: expected {scan_start!r}, found {scope_start!r}",
        ])

    def test_secrets_workflow_accepts_quoted_draft_step_name(self) -> None:
        """Accept a single-quoted spelling of the draft step name."""
        name = "Stop on a draft pull request"
        self._assert_workflow_edit(f"- name: {name}\n", f"- name: '{name}'\n", [])

    def test_secrets_workflow_refuses_extra_scope_environment(self) -> None:
        """Reject a pip dry-run override in the scope step environment."""
        env = "          FAE_REQUIRE_GITLEAKS: '1'\n"
        self._assert_workflow_edit(env, env + "          PIP_DRY_RUN: '1'\n", [
            "secrets.yml: jobs.secrets.steps[3].env: unexpected key PIP_DRY_RUN",
        ])

    def test_secrets_workflow_refuses_workflow_environment(self) -> None:
        """Reject a workflow-wide pip index override."""
        self._assert_workflow_edit("\njobs:\n", "\nenv:\n  PIP_INDEX_URL: https://example.invalid\n\njobs:\n", [
            "secrets.yml: workflow: unexpected key env",
        ])

    def test_secrets_workflow_refuses_job_defaults(self) -> None:
        """Reject job defaults that change the working directory."""
        self._assert_workflow_edit("    timeout-minutes: 10\n",
                                   "    timeout-minutes: 10\n    defaults: {run: {working-directory: x}}\n", [
            "secrets.yml: jobs.secrets: unexpected key defaults",
        ])

    def test_secrets_workflow_requires_exact_workflow_and_job_keys(self) -> None:
        """Reject missing workflow or job fields and a second job."""
        extra_job = (
            "jobs:\n"
            "  extra:\n"
            "    runs-on: ubuntu-26.04\n"
            "    steps:\n"
            "      - name: Extra step\n"
            "        run: echo extra\n"
        )
        cases = (
            ("\nname: Secret scan\n", "\n", "workflow: missing key name"),
            ("    timeout-minutes: 10\n", "", "jobs.secrets: missing key timeout-minutes"),
            ("jobs:\n", extra_job, "jobs: unexpected key extra"),
        )
        for original, replacement, fault in cases:
            with self.subTest(fault=fault):
                self._assert_workflow_edit(original, replacement, [f"secrets.yml: {fault}"])

    def test_secrets_workflow_requires_exact_scope_values(self) -> None:
        """Reject non-string environment values and a changed scope interpreter."""
        scope_header = (
            f"      - name: {SCOPE_STEP_NAME}\n"
            "        if: github.event.pull_request.draft != true\n"
            "        shell: bash\n"
        )
        cases = (
            ("FAE_REQUIRE_GITLEAKS: '1'", "FAE_REQUIRE_GITLEAKS: 1", "env.FAE_REQUIRE_GITLEAKS: expected '1', found 1"),
            (scope_header, scope_header.replace("shell: bash", "shell: sh"), "shell: expected 'bash', found 'sh'"),
        )
        for original, replacement, fault in cases:
            with self.subTest(fault=fault):
                self._assert_workflow_edit(original, replacement, [
                    f"secrets.yml: jobs.secrets.steps[3].{fault}",
                ])

    def test_secrets_workflow_refuses_continue_on_error(self) -> None:
        """Reject a step setting that would let scope or scan fail without failing the job."""
        for index, name in ((3, SCOPE_STEP_NAME), (4, SCAN_STEP_NAME)):
            with self.subTest(step=index):
                header = f"      - name: {name}\n        if: github.event.pull_request.draft != true\n"
                self._assert_workflow_edit(header, header + "        continue-on-error: true\n", [
                    f"secrets.yml: jobs.secrets.steps[{index}]: unexpected key continue-on-error",
                ])

    def test_secrets_workflow_refuses_forbidden_keys_on_other_steps(self) -> None:
        """Reject the three forbidden keys even outside the scope and scan steps."""
        cases = (
            (0, "Stop on a draft pull request", "continue-on-error", "true"),
            (1, "Check out the source", "working-directory", "x"),
            (2, "Install gitleaks v8.30.1", "timeout-minutes", "1"),
        )
        for index, name, key, value in cases:
            with self.subTest(key=key):
                header = f"      - name: {name}\n"
                guard = "        if: github.event.pull_request.draft " + ("== true\n" if index == 0 else "!= true\n")
                self._assert_workflow_edit(header + guard, header + guard + f"        {key}: {value}\n", [
                    f"secrets.yml: jobs.secrets.steps[{index}]: unexpected key {key}",
                ])

    def test_secrets_workflow_refuses_extra_scan_commands(self) -> None:
        """Reject an additional command in the scan step even when the expected scan is present."""
        command = f"          {SCAN_STEP_CMD}\n"
        self._assert_workflow_edit(command, command + "          echo extra\n", [
            "secrets.yml: jobs.secrets.steps[4].run: line 2: expected None, found 'echo extra\\n'",
        ])

    def test_secrets_workflow_refuses_extra_scope_commands(self) -> None:
        """Reject a command appended to or prepended before the scope script."""
        extra = "          echo extra\n"
        first = '          python3 -m venv "$RUNNER_TEMP/fae-test"\n'
        last = f'          "$RUNNER_TEMP/fae-test/bin/python" {SCOPE_DISCOVERY_ARGS}\n'
        path = "secrets.yml: jobs.secrets.steps[3].run"
        self._assert_workflow_edit(first, extra + first, [
            f"{path}: line 1: expected {first.lstrip()!r}, found 'echo extra\\n'",
        ])
        self._assert_workflow_edit(last, last + extra, [
            f"{path}: line 4: expected None, found 'echo extra\\n'",
        ])

    def test_secrets_workflow_accepts_scope_shell_after_run(self) -> None:
        """Accept the scope step with its shell key moved below the unchanged script."""
        scope = self._step_fixture(SCOPE_STEP_NAME, SCAN_STEP_NAME)
        shell = "        shell: bash\n"
        self.assertEqual(scope.count(shell), 1)
        self._assert_workflow_edit(scope, scope.replace(shell, "", 1) + shell, [])

    def test_secrets_workflow_accepts_scope_and_scan_names_after_run(self) -> None:
        """Accept protected step mappings with their names after the scripts."""
        for name, following in ((SCOPE_STEP_NAME, SCAN_STEP_NAME), (SCAN_STEP_NAME, None)):
            with self.subTest(step=name):
                step = self._step_fixture(name, following)
                header, guard, body = step.split("\n", 2)
                moved = "      - " + guard.strip() + "\n" + body + "        " + header.split("- ", 1)[1] + "\n"
                self._assert_workflow_edit(step, moved, [])

    def test_secrets_workflow_requires_venv_provisioning_for_scope(self) -> None:
        """Reject plain python3 and a virtual environment without the hash-checked install."""
        venv, pip, discovery = SCOPE_STEP_RUN.splitlines(keepends=True)
        old = "".join(f"          {line}" for line in (venv, pip, discovery))
        plain = f"python3 {SCOPE_DISCOVERY_ARGS}\n"
        path = "secrets.yml: jobs.secrets.steps[3].run"
        self._assert_workflow_edit(old, f"          {plain}", [
            f"{path}: line 1: expected {venv!r}, found {plain!r}",
        ])
        self._assert_workflow_edit(f"          {pip}", "", [
            f"{path}: line 2: expected {pip!r}, found {discovery!r}",
        ])

    def test_secrets_workflow_requires_full_checkout_history(self) -> None:
        """Reject a shallow checkout and keep checkout credential persistence disabled."""
        self._assert_workflow_edit("fetch-depth: 0", "fetch-depth: 1", [
            "secrets.yml: jobs.secrets.steps[1].with.fetch-depth: expected 0, found 1",
        ])
        self._assert_workflow_edit("persist-credentials: false", "persist-credentials: true", [
            "secrets.yml: jobs.secrets.steps[1].with.persist-credentials: expected False, found True",
        ])

    def test_secrets_workflow_refuses_missing_scope(self) -> None:
        """Reject a missing scope step or an environment that no longer demands gitleaks."""
        scope = self._step_fixture(SCOPE_STEP_NAME, SCAN_STEP_NAME)
        scope_start = 'python3 -m venv "$RUNNER_TEMP/fae-test"\n'
        scan_start = SCAN_STEP_CMD + "\n"
        path = "secrets.yml: jobs.secrets.steps[3]"
        self._assert_workflow_edit(scope + "\n", "", [
            "secrets.yml: jobs.secrets.steps: expected 5 steps, found 4",
            f"{path}: missing key env",
            f"{path}.name: expected {SCOPE_STEP_NAME!r}, found {SCAN_STEP_NAME!r}",
            f"{path}.run: line 1: expected {scope_start!r}, found {scan_start!r}",
        ])
        self._assert_workflow_edit("FAE_REQUIRE_GITLEAKS: '1'", "FAE_REQUIRE_GITLEAKS: '0'", [
            "secrets.yml: jobs.secrets.steps[3].env.FAE_REQUIRE_GITLEAKS: expected '1', found '0'",
        ])

    def test_secrets_workflow_requires_scope_before_scan(self) -> None:
        """Reject a scan and scope swap even when both step mappings are unchanged."""
        scope = self._step_fixture(SCOPE_STEP_NAME, SCAN_STEP_NAME)
        scan = self._step_fixture(SCAN_STEP_NAME)
        scope_start = 'python3 -m venv "$RUNNER_TEMP/fae-test"\n'
        scan_start = SCAN_STEP_CMD + "\n"
        third = "secrets.yml: jobs.secrets.steps[3]"
        fourth = "secrets.yml: jobs.secrets.steps[4]"
        self._assert_workflow_edit(scope + "\n" + scan, scan + "\n" + scope, [
            f"{third}: missing key env",
            f"{third}.name: expected {SCOPE_STEP_NAME!r}, found {SCAN_STEP_NAME!r}",
            f"{third}.run: line 1: expected {scope_start!r}, found {scan_start!r}",
            f"{fourth}: unexpected key env",
            f"{fourth}.name: expected {SCAN_STEP_NAME!r}, found {SCOPE_STEP_NAME!r}",
            f"{fourth}.run: line 1: expected {scan_start!r}, found {scope_start!r}",
        ])

    def test_secrets_workflow_requires_install_before_scope(self) -> None:
        """Reject a scope and install swap even when both step mappings are unchanged."""
        install = self._step_fixture(INSTALL_STEP_NAME, SCOPE_STEP_NAME)
        scope = self._step_fixture(SCOPE_STEP_NAME, SCAN_STEP_NAME)
        install_start = "set -euo pipefail\n"
        scope_start = 'python3 -m venv "$RUNNER_TEMP/fae-test"\n'
        second = "secrets.yml: jobs.secrets.steps[2]"
        third = "secrets.yml: jobs.secrets.steps[3]"
        self._assert_workflow_edit(install + "\n" + scope, scope + "\n" + install, [
            f"{second}.name: expected {INSTALL_STEP_NAME!r}, found {SCOPE_STEP_NAME!r}",
            f"{second}.env: unexpected key FAE_REQUIRE_GITLEAKS",
            f"{second}.env: missing key ARCHIVE_SHA256",
            f"{second}.run: line 1: expected {install_start!r}, found {scope_start!r}",
            f"{third}.name: expected {SCOPE_STEP_NAME!r}, found {INSTALL_STEP_NAME!r}",
            f"{third}.env: unexpected key ARCHIVE_SHA256",
            f"{third}.env: missing key FAE_REQUIRE_GITLEAKS",
            f"{third}.run: line 1: expected {scope_start!r}, found {install_start!r}",
        ])

    def test_secrets_workflow_requires_archive_verification(self) -> None:
        """Reject a script that omits sha256sum verification."""
        original = INSTALL_STEP_RUN.splitlines(keepends=True)[17]
        mutated = original.replace("sha256sum -c", "true")
        self._assert_workflow_edit(original, mutated, [
            f"secrets.yml: jobs.secrets.steps[2].run: line 18: expected {original!r}, found {mutated!r}",
        ])

    def test_secrets_workflow_refuses_missing_or_malformed_archive_sha256(self) -> None:
        """Reject an empty, short, long, or different 64-hex archive digest."""
        digest = INSTALL_ARCHIVE_SHA256
        for replacement in ("", digest[:-1], digest + "0", "a" * 64):
            with self.subTest(digest=replacement):
                self._assert_workflow_edit(digest, replacement, [
                    f"secrets.yml: jobs.secrets.steps[2].env.ARCHIVE_SHA256: expected {digest!r}, found {replacement!r}",
                ])

    def test_secrets_workflow_requires_draft_stop_first(self) -> None:
        """Reject the draft stop step after checkout and reject removing it outright."""
        stop = self._step_fixture(DRAFT_STEP_NAME, CHECKOUT_STEP_NAME)
        checkout = self._step_fixture(CHECKOUT_STEP_NAME, INSTALL_STEP_NAME)
        first = "secrets.yml: jobs.secrets.steps[0]"
        second = "secrets.yml: jobs.secrets.steps[1]"
        third = "secrets.yml: jobs.secrets.steps[2]"
        checkout_first = [
            f"{first}: unexpected key uses",
            f"{first}: unexpected key with",
            f"{first}: missing key shell",
            f"{first}: missing key env",
            f"{first}: missing key run",
            f"{first}.name: expected {DRAFT_STEP_NAME!r}, found {CHECKOUT_STEP_NAME!r}",
            f"{first}.if: expected {DRAFT_STEP_IF!r}, found {NON_DRAFT_IF!r}",
        ]
        self._assert_workflow_edit(stop + "\n", "", [
            "secrets.yml: jobs.secrets.steps: expected 5 steps, found 4",
            *checkout_first,
            f"{second}: unexpected key shell",
            f"{second}: unexpected key env",
            f"{second}: unexpected key run",
            f"{second}: missing key uses",
            f"{second}: missing key with",
            f"{second}.name: expected {CHECKOUT_STEP_NAME!r}, found {INSTALL_STEP_NAME!r}",
            f"{third}.name: expected {INSTALL_STEP_NAME!r}, found {SCOPE_STEP_NAME!r}",
            f"{third}.env: unexpected key FAE_REQUIRE_GITLEAKS",
            "secrets.yml: 5 more faults omitted",
        ])
        self._assert_workflow_edit(stop + "\n" + checkout, checkout + "\n" + stop, [
            *checkout_first,
            f"{second}: unexpected key shell",
            f"{second}: unexpected key env",
            f"{second}: unexpected key run",
            f"{second}: missing key uses",
            f"{second}: missing key with",
            f"{second}.name: expected {CHECKOUT_STEP_NAME!r}, found {DRAFT_STEP_NAME!r}",
            f"{second}.if: expected {NON_DRAFT_IF!r}, found {DRAFT_STEP_IF!r}",
        ])

    def test_secrets_workflow_requires_draft_exit_and_runner(self) -> None:
        """Reject removing or commenting the draft exit and changing the job runner."""
        for replacement, found in (("", None), ("          # exit 1\n", "# exit 1\n")):
            with self.subTest(replacement=replacement):
                self._assert_workflow_edit("          exit 1\n", replacement, [
                    "secrets.yml: jobs.secrets.steps[0].run: line 3: expected 'exit 1\\n', "
                    f"found {found!r}",
                ])
        self._assert_workflow_edit("runs-on: ubuntu-26.04", "runs-on: ubuntu-24.04", [
            "secrets.yml: jobs.secrets.runs-on: expected 'ubuntu-26.04', found 'ubuntu-24.04'",
        ])

    def test_secrets_workflow_requires_exact_draft_guards(self) -> None:
        """Reject an inverted draft guard or a missing non-draft guard on any later step."""
        self._assert_workflow_edit(DRAFT_STEP_IF, NON_DRAFT_IF, [
            f"secrets.yml: jobs.secrets.steps[0].if: expected {DRAFT_STEP_IF!r}, found {NON_DRAFT_IF!r}",
        ])
        names = (CHECKOUT_STEP_NAME, INSTALL_STEP_NAME, SCOPE_STEP_NAME, SCAN_STEP_NAME)
        for index, name in enumerate(names, 1):
            with self.subTest(step=name):
                header = f"      - name: {name}\n"
                self._assert_workflow_edit(header + f"        if: {NON_DRAFT_IF}\n", header, [
                    f"secrets.yml: jobs.secrets.steps[{index}]: missing key if",
                ])

    def test_secrets_workflow_refuses_duplicate_guards(self) -> None:
        """Keep the marked parser fault for a duplicate draft or non-draft guard."""
        base = SECRETS_WORKFLOW_FIXTURE
        for name, guard, duplicate in (
            (DRAFT_STEP_NAME, DRAFT_STEP_IF, "false"),
            (SCAN_STEP_NAME, NON_DRAFT_IF, "always()"),
        ):
            with self.subTest(step=name):
                header = f"      - name: {name}\n        if: {guard}\n"
                duplicate_line = base.count("\n", 0, base.index(header)) + 3
                self._assert_workflow_edit(header, header + f"        if: {duplicate}\n", [
                    f".github/workflows/secrets.yml:{duplicate_line}: YAML error: duplicate scalar key 'if'",
                ])

    def test_secrets_workflow_refuses_empty_or_excess_steps(self) -> None:
        """Reject zero steps and an oversized step list through the same model check."""
        base = SECRETS_WORKFLOW_FIXTURE
        original = base[base.index("    steps:\n"):]
        oversized = 33
        extras = "      - name: x\n" * (oversized - len(EXPECTED_WORKFLOW["jobs"]["secrets"]["steps"]))
        for count, replacement in ((0, "    steps: []\n"), (oversized, original + extras)):
            with self.subTest(count=count):
                self._assert_workflow_edit(original, replacement, [
                    f"secrets.yml: jobs.secrets.steps: expected 5 steps, found {count}",
                ])

    def test_secrets_workflow_caps_diagnostics(self) -> None:
        """Limit the displayed faults and count all omitted paths."""
        fields = "".join(f"  extra_{i:02}: read\n" for i in range(18))
        self._assert_workflow_edit("permissions: {}\n", f"permissions:\n{fields}", [
            *(f"secrets.yml: permissions: unexpected key extra_{i:02}" for i in range(16)),
            "secrets.yml: 2 more faults omitted",
        ])


if __name__ == "__main__":
    unittest.main()

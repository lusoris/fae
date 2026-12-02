# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check that workflows holding required checks run for every ruleset branch.

Read each workflow within the byte and time limits and parse it with the shared
PyYAML loader. It refuses duplicate mapping keys and YAML merge keys, and
resolves plain `on` as a string. Match required checks against decoded job IDs
and names. Require pull_request triggers to cover the ruleset branches and all
required event types, including edits and transitions out of draft. Require
each concurrency group to reference both the pull request number and head SHA
so separate pull requests from one commit can keep their required runs.
"""

from __future__ import annotations

import json
import pathlib
import re
import time
import unittest
from collections.abc import Iterator
from unittest import mock

try:
    from bounded_read import read_text_within
    from unique_yaml import MAX_NODES, DuplicateKeyError, YAMLError, load_unique_yaml, yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests.bounded_read import read_text_within  # type: ignore[no-redef]
    from tests.unique_yaml import MAX_NODES, DuplicateKeyError, YAMLError, load_unique_yaml, yaml  # type: ignore[no-redef]

try:
    from test_workflow_pins import MAX_LINES, ROOT, workflow_files
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_workflow_pins import MAX_LINES, ROOT, workflow_files  # type: ignore[no-redef]

RULESET = ROOT / ".github" / "rulesets" / "main.json"
INCLUDE = re.compile(r"^refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)$")
GROUP_KEYS = ("github.event.pull_request.number", "github.event.pull_request.head.sha")
LITERAL = re.compile(r"'(?:[^']|'')*'")
DOUBLE_QUOTED = re.compile(r'"[^"]*"')
REQUIRED_TYPES = ("opened", "synchronize", "reopened", "ready_for_review", "edited")
UNTYPED = "pull_request lists no types; the default types miss ready_for_review, edited"
MAX_RULES = 64
READ_DEADLINE_S = 10.0
MAX_WORKFLOW_BYTES = 1024 * 1024

# The secrets workflow tests also look for this duplicate-key diagnostic.
WORKFLOW_LAYOUT = "duplicate YAML mapping key"


def ruleset_targets(data: dict) -> tuple[list[str], list[str]]:
    """Return the branches and the required check names of a parsed ruleset."""
    includes = data["conditions"]["ref_name"]["include"]
    rules = data["rules"]
    if len(includes) > MAX_RULES or len(rules) > MAX_RULES:
        raise ValueError(f"ruleset holds more than {MAX_RULES} includes or rules")
    branches = []
    for ref in includes:
        match = INCLUDE.match(ref)
        if match is None:
            raise ValueError(f"ruleset include {ref!r} is not a refs/heads/<branch> pattern")
        branches.append(match["branch"])
    contexts = []
    for rule in rules:
        if rule.get("type") == "required_status_checks":
            checks = rule["parameters"]["required_status_checks"]
            if len(checks) > MAX_RULES:
                raise ValueError(f"ruleset requires more than {MAX_RULES} checks")
            contexts.extend(check["context"] for check in checks)
    return branches, contexts


def expression_spans(text: str) -> Iterator[tuple[int, int]]:
    """Yield the bounds of complete Actions expressions, skipping their single-quoted literals."""
    end = len(text)
    offset = 0
    start = None
    quoted = False
    while offset < end:
        if start is None:
            if text.startswith("${{", offset):
                start = offset
                offset += 3
                continue
        elif text[offset] == "'":
            if quoted and text.startswith("''", offset):
                offset += 2
                continue
            quoted = not quoted
        elif not quoted and text.startswith("}}", offset):
            yield start, offset + 2
            start = None
            offset += 2
            continue
        offset += 1


def name_pattern(name: str) -> re.Pattern[str]:
    """Return a regex for a job name in which each ${{ ... }} expression stands for any text."""
    offset = 0
    parts = []
    for start, end in expression_spans(name):
        parts.append(re.escape(name[offset:start]))
        offset = end
    parts.append(re.escape(name[offset:]))
    return re.compile(r"\A" + ".+".join(parts) + r"\Z")


def job_names(document: object) -> list[str]:
    """Return decoded string job IDs and job names from the top-level jobs mapping."""
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict):
        return []
    names = []
    for job_id, job in jobs.items():
        if isinstance(job_id, str):
            names.append(job_id)
        if isinstance(job, dict) and isinstance(job.get("name"), str):
            names.append(job["name"])
    return names


def _parse_workflow(text: str, name: str) -> tuple[object, list[str]]:
    """Parse bounded workflow text and turn parser failures into one named diagnostic."""
    line_count = len(text.splitlines())
    if line_count > MAX_LINES:
        return None, [f"{name}: {line_count} lines, more than the bound of {MAX_LINES}"]
    try:
        return load_unique_yaml(text), []
    except DuplicateKeyError as error:
        return None, [f"{name}: {WORKFLOW_LAYOUT}: {error.problem}"]
    except RecursionError:
        return None, [f"{name}: invalid YAML: nesting exceeds the parser limit"]
    except (YAMLError, ValueError, LookupError, AttributeError, OverflowError) as error:
        # PyYAML's scalar constructors can raise built-in exceptions for invalid explicit tags.
        reason = getattr(error, "problem", None) or str(error)
        return None, [f"{name}: invalid YAML: {reason}"]


def _filter_fault(key: object, items: object, branches: list[str], name: str) -> str | None:
    """Check that one pull_request filter covers all required branches or event types."""
    if key not in ("branches", "types"):
        return f"{name}: pull_request filter {key} may skip pull requests to ruleset branches"
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        return f"{name}: pull_request {key} must be a list of strings"
    if key == "branches" and any(item.startswith("!") for item in items):
        return f"{name}: a negated pattern in pull_request {key} may skip pull requests"
    listed = set(items)
    if key == "branches":
        if "**" in listed:
            return None
        # GitHub's single star covers slash-free branch names, including the ruleset's lts-* family.
        missing = [branch for branch in branches if branch not in listed and not ("*" in listed and "/" not in branch)]
    else:
        missing = [item for item in REQUIRED_TYPES if item not in listed]
    return f"{name}: pull_request {key} miss {', '.join(missing)}" if missing else None


def _trigger_faults(document: object, branches: list[str], name: str) -> list[str]:
    """Check the parsed on mapping and its pull_request filters."""
    triggers = document.get("on") if isinstance(document, dict) else None
    if not isinstance(triggers, dict):
        return [f"{name}: write the triggers as a mapping under on:"]
    faults = []
    if "pull_request_target" in triggers:
        faults.append(f"{name}: pull_request_target is not pull_request; required checks need pull_request")
    if "pull_request" not in triggers:
        return faults + [f"{name}: no pull_request trigger"]
    filters = triggers["pull_request"]
    if filters is None:
        return faults + [f"{name}: {UNTYPED}"]
    if not isinstance(filters, dict):
        return faults + [f"{name}: pull_request must be null or a mapping of filters"]
    for key, items in filters.items():
        fault = _filter_fault(key, items, branches, name)
        if fault is not None:
            faults.append(fault)
    if "types" not in filters:
        faults.append(f"{name}: {UNTYPED}")
    return faults


def trigger_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Return why a workflow may miss pull requests to a ruleset branch."""
    document, faults = _parse_workflow(text, name)
    return faults or _trigger_faults(document, branches, name)


def group_expression_faults(group: str, name: str) -> list[str]:
    """Return why a decoded concurrency `group` string fails the required expression check.

    Each key counts only as a whole name inside a `${{ }}` expression, outside its string literals: literal text
    outside an expression is the same for every pull request. GitHub expressions quote strings with single quotes
    and throw an error on a double-quoted one (Actions expressions reference, Literals), so that is a fault too.
    """
    spans = [LITERAL.sub("''", group[start:end]) for start, end in expression_spans(group)]
    double = f"{name}: concurrency group expression holds a double-quoted string, which GitHub refuses"
    faults = [double] if any('"' in span for span in spans) else []
    refs = " ".join(DOUBLE_QUOTED.sub('""', span) for span in spans)
    return faults + [f"{name}: concurrency group misses {key}" for key in GROUP_KEYS
                     if not re.search(rf"(?<![\w.-]){re.escape(key)}(?![\w.-])", refs)]


def _read_workflow_text(path: pathlib.Path) -> str:
    """Read `path` within `READ_DEADLINE_S` seconds and at most `MAX_WORKFLOW_BYTES` bytes."""
    return read_text_within(path, deadline_s=READ_DEADLINE_S, max_bytes=MAX_WORKFLOW_BYTES)


def _group_faults(document: object, name: str) -> list[str]:
    """Check that a parsed concurrency mapping holds a string group with the required references."""
    concurrency = document.get("concurrency") if isinstance(document, dict) else None
    if not isinstance(concurrency, dict):
        return [f"{name}: missing top-level concurrency mapping"]
    if "group" not in concurrency:
        return [f"{name}: missing concurrency group"]
    group = concurrency["group"]
    if not isinstance(group, str):
        return [f"{name}: concurrency group is not a string"]
    return group_expression_faults(group, name)


def group_faults(text: str, name: str) -> list[str]:
    """Return why a workflow's concurrency group may let one pull request cancel another's run."""
    document, faults = _parse_workflow(text, name)
    return faults or _group_faults(document, name)


def trigger_and_group_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Parse once and report either a parse fault or the trigger and group faults."""
    document, faults = _parse_workflow(text, name)
    return faults or (_trigger_faults(document, branches, name) + _group_faults(document, name))


TYPES = "    types: [opened, synchronize, reopened, ready_for_review, edited]"
K = "${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"
GOOD = """'on':
  pull_request:
    branches: ['main', 'lts-*']
    types: [opened, synchronize, reopened, ready_for_review, edited]
  schedule:
    - cron: '41 4 * * 3'
  merge_group:
jobs:
  analyze:
    name: CodeQL (${{ matrix.language }})
"""


class RequiredTriggerTest(unittest.TestCase):
    """Trigger rules for the workflows that hold required checks."""

    def test_required_check_workflows_cover_branches_and_group_pull_requests(self) -> None:
        """Repository jobs hold every required check with full triggers and pull-request-specific groups."""
        branches, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        self.assertTrue(branches and contexts, "the ruleset names no branch or no required check")
        held: set[str] = set()
        faults: list[str] = []
        for path in workflow_files():
            try:
                text = _read_workflow_text(path)
            except (OSError, ValueError) as error:
                faults.append(f"{path.name}: {error}")
                continue
            document, parse_faults = _parse_workflow(text, path.name)
            if parse_faults:
                faults.extend(parse_faults)
                continue
            patterns = [name_pattern(name) for name in job_names(document)]
            found = {context for context in contexts if any(pattern.match(context) for pattern in patterns)}
            if found:
                held |= found
                faults.extend(_trigger_faults(document, branches, path.name))
                faults.extend(_group_faults(document, path.name))
        self.assertEqual(faults, [])
        self.assertEqual(sorted(set(contexts) - held), [], "required checks no workflow holds")

    def test_combined_check_reports_a_duplicate_key_once(self) -> None:
        """Reject a repeated group key with exactly one parse fault."""
        text = f"{GOOD}concurrency:\n  group: {K}\n  group: x\n"
        self.assertEqual(
            trigger_and_group_faults(text, ["main", "lts-*"], "bad.yml"),
            [f"bad.yml: {WORKFLOW_LAYOUT}: found duplicate key 'group'"],
        )

    def test_combined_check_accepts_a_valid_workflow_after_one_parse(self) -> None:
        """Accept complete triggers and a valid group after one YAML parse."""
        text = f"{GOOD}concurrency:\n  group: {K}\n"
        with mock.patch(f"{__name__}.load_unique_yaml", wraps=load_unique_yaml) as load:
            self.assertEqual(trigger_and_group_faults(text, ["main", "lts-*"], "ok.yml"), [])
        load.assert_called_once_with(text)

    def test_combined_check_reports_both_semantic_faults_once(self) -> None:
        """Reject both incomplete branch coverage and a missing head SHA reference once each."""
        group = "${{ github.event.pull_request.number }}"
        text = GOOD.replace("['main', 'lts-*']", "['main']") + f"concurrency:\n  group: {group}\n"
        self.assertEqual(
            trigger_and_group_faults(text, ["main", "lts-*"], "bad.yml"),
            ["bad.yml: pull_request branches miss lts-*", f"bad.yml: concurrency group misses {GROUP_KEYS[1]}"],
        )

    def test_full_filters_pass(self) -> None:
        """A full type list passes with a branch list naming every ruleset branch and with no branch list."""
        self.assertEqual(trigger_faults(GOOD, ["main", "lts-*"], "ok.yml"), [])
        bare = f"'on':\n  pull_request:\n{TYPES}\n  push:\n"
        self.assertEqual(trigger_faults(bare, ["main", "lts-*"], "ok.yml"), [])

    def test_branch_wildcards_cover_ruleset_patterns(self) -> None:
        """Double star covers slash-bearing branches; single star covers slash-free branches."""
        branches = ["main", "lts-*"]
        old = "['main', 'lts-*']"
        broad = GOOD.replace(old, "['**']")
        single = GOOD.replace(old, "['*']")
        self.assertEqual(trigger_faults(broad, branches + ["release/*"], "ok.yml"), [])
        self.assertEqual(trigger_faults(single, branches, "ok.yml"), [])
        self.assertEqual(trigger_faults(single, branches + ["release/*"], "bad.yml"),
                         ["bad.yml: pull_request branches miss release/*"])
        self.assertEqual(trigger_faults(GOOD.replace(old, "['**', '!main']"), branches, "bad.yml"),
                         ["bad.yml: a negated pattern in pull_request branches may skip pull requests"])

    def test_missing_type_list_is_refused(self) -> None:
        """A pull_request trigger without a type list is a fault: the default types miss ready_for_review, edited."""
        for text in ("'on':\n  pull_request:\n", "'on':\n  pull_request:\n    branches: ['main']\n"):
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main"], "bad.yml"), [f"bad.yml: {UNTYPED}"])

    def test_main_only_filter_is_refused(self) -> None:
        """A pull_request branch list without lts-* is a fault while the ruleset includes lts-*."""
        text = GOOD.replace("    branches: ['main', 'lts-*']", "    branches: ['main']")
        self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"),
                         ["bad.yml: pull_request branches miss lts-*"])

    def test_skipping_filters_are_refused(self) -> None:
        """Replay path, ignore, negated, null and incomplete filters and require one fault each."""
        cases = [("    branches: ['main', 'lts-*']", line) for line in (
            "    paths: ['tools/**']", "    paths-ignore: ['docs/**']", "    branches-ignore: ['lts-old']",
            "    branches: ['main', 'lts-*', '!lts-old']", "    branches:", "    tags: ['v*']")]
        cases += [(TYPES, line) for line in (
            "    types: [opened]", "    types: [closed]", "    types: [opened, synchronize, reopened]",
            "    types: [opened, synchronize, reopened, ready_for_review]")]
        for old, line in cases:
            with self.subTest(line=line):
                faults = trigger_faults(GOOD.replace(old, line), ["main", "lts-*"], "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith("bad.yml: "), faults)

    def test_branch_lists_use_decoded_yaml_values(self) -> None:
        """Replay quoted, escaped and malformed items; refuse missing branches, negation and invalid YAML."""
        old = "    branches: ['main', 'lts-*']"
        cases = (
            ("    branches: ['main, lts-*']", "pull_request branches miss main, lts-*"),
            ("    branches: ['main', 'lts-*', \"\\u0021main\"]", "a negated pattern in pull_request branches"),
            ("    branches: ['main', 'lts-*]", "invalid YAML"),
        )
        for line, reason in cases:
            with self.subTest(line=line):
                faults = trigger_faults(GOOD.replace(old, line), ["main", "lts-*"], "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith(f"bad.yml: {reason}"), faults)
        accepted = (
            ('    branches: [main, "lts-*"]', ["main", "lts-*"]),
            ("    branches: ['main', 'lts-*', 'it''s']", ["main", "lts-*", "it's"]),
            ('    branches: ["\\x6dain", "lts-*"]', ["main", "lts-*"]),
        )
        for line, decoded in accepted:
            with self.subTest(line=line):
                text = GOOD.replace(old, line)
                self.assertEqual(load_unique_yaml(text)["on"]["pull_request"]["branches"], decoded)
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "ok.yml"), [])

    def test_concurrency_group_shapes(self) -> None:
        """A folded or one-line group naming both keys passes; a head-only group or no group is a fault."""
        both = ("concurrency:\n  # one group per pull request and head\n  group: >-\n"
                "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                "    github.event.pull_request.head.sha || github.run_id }}\n  cancel-in-progress: true\n")
        self.assertEqual(group_faults(GOOD + both, "ok.yml"), [])
        inline = ("concurrency:\n  group: ${{ github.event.pull_request.number }}-"
                  "${{ github.event.pull_request.head.sha }}\n")
        self.assertEqual(group_faults(GOOD + inline, "ok.yml"), [])
        head = ("concurrency:\n  group: >-\n    ${{ github.workflow }}-${{ github.event.pull_request.head.sha ||\n"
                "    github.run_id }}\n")
        self.assertEqual(group_faults(GOOD + head, "bad.yml"),
                         ["bad.yml: concurrency group misses github.event.pull_request.number"])
        self.assertEqual(len(group_faults(GOOD, "bad.yml")), 1)

    def test_group_keys_must_sit_in_expressions(self) -> None:
        """A key named as literal text, in a string literal or as part of a longer name is a fault; an expression
        reference passes."""
        number = "bad.yml: concurrency group misses github.event.pull_request.number"
        sha = "bad.yml: concurrency group misses github.event.pull_request.head.sha"
        cases = (("github.event.pull_request.number-github.event.pull_request.head.sha", [number, sha]),
                 ("${{ 'github.event.pull_request.number' }}-${{ 'github.event.pull_request.head.sha' }}",
                  [number, sha]),
                 ("${{ github.workflow }}-github.event.pull_request.number-github.event.pull_request.head.sha",
                  [number, sha]),
                 ("${{ github.event.pull_request.number }}-github.event.pull_request.head.sha", [sha]),
                 ("${{ github.event.pull_request.numbers }}-${{ github.event.pull_request.head.sha }}", [number]),
                 ("${{ github.workflow }}-${{ format('{0}-{1}', github.event.pull_request.number, "
                  "github.event.pull_request.head.sha) }}", []))
        for group, want in cases:
            with self.subTest(group=group):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"), want)

    def test_group_expression_ignores_closing_braces_in_literals(self) -> None:
        """Braces and doubled quotes inside a literal hide its references and preserve later real ones."""
        constant = "${{ 'github.event.pull_request.number github.event.pull_request.head.sha }}' }}"
        escaped = "${{ 'it''s github.event.pull_request.number github.event.pull_request.head.sha }}' }}"
        live = (
            "${{ format('it''s }} {0}-{1}', github.event.pull_request.number, "
            "github.event.pull_request.head.sha) }}"
        )
        missing = [f"bad.yml: concurrency group misses {key}" for key in GROUP_KEYS]
        for group, want in ((constant, missing), (escaped, missing), (live, []), (f"{constant}-{K}", [])):
            with self.subTest(group=group):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"), want)

    def test_double_quoted_strings_in_group_expressions_are_refused(self) -> None:
        """GitHub throws an error on a double-quoted string inside an expression, so the group check faults it and
        counts no key inside it; a double quote inside a single-quoted literal or outside the expression passes."""
        quoted = "bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"
        number = "bad.yml: concurrency group misses github.event.pull_request.number"
        cases = (('${{ "github.event.pull_request.number" }}-${{ github.event.pull_request.head.sha }}',
                  [quoted, number]),
                 ('${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}-${{ "x" }}',
                  [quoted]),
                 ("${{ format('\"{0}\"-{1}', github.event.pull_request.number, "
                  "github.event.pull_request.head.sha) }}", []),
                 ('"${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"', []))
        for group, want in cases:
            with self.subTest(group=group):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"), want)

    def test_filter_indentation_follows_yaml(self) -> None:
        """Replay three inconsistent indents as faults and accept consistently indented block and flow lists."""
        branch_line = "    branches: ['main', 'lts-*']"
        cases = ((branch_line, "      branches: ['main']"),
                 (TYPES, f"{TYPES}\n     paths: ['tools/**']"),
                 (TYPES, f"  {TYPES}"))
        for old, new in cases:
            with self.subTest(new=new):
                faults = trigger_faults(GOOD.replace(old, new), ["main", "lts-*"], "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith("bad.yml: invalid YAML"), faults)
        text = GOOD.replace(branch_line, "      branches:\n        - main\n        - 'lts-*'").replace(TYPES, f"  {TYPES}")
        self.assertEqual(load_unique_yaml(text)["on"]["pull_request"]["branches"], ["main", "lts-*"])
        self.assertEqual(trigger_faults(text, ["main", "lts-*"], "ok.yml"), [])

    def test_other_trigger_shapes_are_refused(self) -> None:
        """Replay short trigger forms and verify mapping, pull_request and event type requirements."""
        mapping = "write the triggers as a mapping under on:"
        cases = (
            ("on: [push, pull_request]\n", mapping),
            ("on: [pull_request]\n", mapping),
            ("on: pull_request\n", mapping),
            ("'on':\n  pull_request: {branches: [main]}\n", UNTYPED),
            ("'on':\n  pull_request_target:\n", "pull_request_target is not pull_request"),
            ("'on':\n  - pull_request\n", mapping),
            ("'on':\n  push:\n", "no pull_request trigger"),
            ("jobs:\n  a:\n", mapping),
            (GOOD.replace("'on':", "true:", 1), mapping),
            ("on: {pull_request: push}\n", "pull_request must be null or a mapping"),
            (GOOD + "'on': {push: null}\n", WORKFLOW_LAYOUT),
            (GOOD.replace("'on':", "on:", 1) + "'on': {push: null}\n", WORKFLOW_LAYOUT),
            (GOOD.replace("  schedule:", "  pull_request_target:\n  schedule:"), "pull_request_target is not pull_request"),
            (GOOD.replace("['main', 'lts-*']", "[main, false]"), "pull_request branches must be a list of strings"),
            (GOOD.replace(TYPES, "    types: [opened, true]"), "pull_request types must be a list of strings"),
        )
        for text, reason in cases:
            with self.subTest(text=text):
                self.assertIn(reason, "\n".join(trigger_faults(text, ["main"], "bad.yml")))

    def test_on_and_pull_request_mappings_accept_plain_and_flow_forms(self) -> None:
        """Accept plain and quoted on keys equally, including a complete inline mapping."""
        quoted = trigger_faults(GOOD, ["main", "lts-*"], "ok.yml")
        self.assertEqual(quoted, [])
        self.assertEqual(trigger_faults(GOOD.replace("'on':", "on:", 1), ["main", "lts-*"], "ok.yml"), quoted)
        flow = "on: {pull_request: {branches: [main, 'lts-*'], " + TYPES.strip() + "}}\n"
        self.assertEqual(trigger_faults(flow, ["main", "lts-*"], "ok.yml"), [])

    def test_job_names_with_expressions_match_their_checks(self) -> None:
        """An expression in a job name stands for any non-empty text; a plain name and a job id match exactly."""
        text = GOOD + "  reuse:\n    name: REUSE lint\n  plain:\n    runs-on: x\n"
        patterns = [name_pattern(name) for name in job_names(load_unique_yaml(text))]
        for context, matches in (("CodeQL (python)", True), ("CodeQL ()", False),
                                 ("REUSE lint", True), ("REUSE lint (extra)", False),
                                 ("plain", True), ("push", False)):
            with self.subTest(context=context):
                self.assertEqual(any(pattern.match(context) for pattern in patterns), matches)

    def test_job_names_follow_decoded_mappings(self) -> None:
        """Accept quoted IDs and escaped names, ignoring non-string names and non-mapping jobs."""
        text = '"jobs": {"build": {"name": "Build\\x20code"}, plain: {name: 42}}\n'
        self.assertEqual(job_names(load_unique_yaml(text)), ["build", "Build code", "plain"])
        self.assertEqual(job_names(load_unique_yaml("jobs: [build]\n")), [])

    def test_job_name_keeps_literal_quotes_and_spacing(self) -> None:
        """Quotes and spaces remaining after YAML decoding belong to the check name."""
        text = """jobs:
  reuse: {name: '"REUSE lint"'}
  spaced: {name: ' build '}
"""
        names = job_names(load_unique_yaml(text))
        self.assertEqual(names, ["reuse", '"REUSE lint"', "spaced", " build "])
        for name, stripped in ((names[1], "REUSE lint"), (names[3], "build")):
            with self.subTest(name=name):
                pattern = name_pattern(name)
                self.assertIsNotNone(pattern.match(name))
                self.assertIsNone(pattern.match(stripped))
        with_expression = "Build ${{ format('}}{0}', matrix.language) }}"
        self.assertIsNotNone(name_pattern(with_expression).match("Build }}python"))

    def test_scalar_tags_reject_collections_before_construction(self) -> None:
        """Scalar tags reject mappings and sequences and use the workflow's YAML diagnostic."""
        for tag, value in (("str", "kept"), ("int", "1"), ("timestamp", "x"),
                           ("bool", "true"), ("float", "1.5"), ("null", "null"), ("binary", "YQ==")):
            for kind, body in (("mapping", f"{{=: {value}, A: one, A: two}}"), ("sequence", f"[{value}]")):
                with self.subTest(tag=tag, kind=kind):
                    text = f"v: !!{tag} {body}"
                    reason = f"expected a scalar node, but found {kind}"
                    with self.assertRaisesRegex(YAMLError, reason):
                        load_unique_yaml(text)
                    self.assertEqual(group_faults(text, "bad.yml"), [f"bad.yml: invalid YAML: {reason}"])
        self.assertEqual(load_unique_yaml("v: !!str kept"), {"v": "kept"})
        self.assertEqual(group_faults("v: !!timestamp {=: x}", "bad.yml"),
                         ["bad.yml: invalid YAML: expected a scalar node, but found mapping"])

    def test_boolean_tags_and_plain_values_use_yaml_12_spellings(self) -> None:
        """Only six plain and explicitly tagged boolean spellings resolve as booleans."""
        for value in ("true", "True", "TRUE", "false", "False", "FALSE"):
            for tag in ("", "!!bool "):
                with self.subTest(value=value, tag=tag):
                    self.assertIs(load_unique_yaml(f"v: {tag}{value}")["v"], value.lower() == "true")
        for value in ("yes", "on", "no", "off", "TrUe", "0"):
            with self.subTest(value=value):
                self.assertEqual(load_unique_yaml(f"v: {value!r}"), {"v": value})
                if value != "0":
                    self.assertEqual(load_unique_yaml(f"v: {value}"), {"v": value})
                with self.assertRaisesRegex(YAMLError, "invalid YAML 1.2 boolean"):
                    load_unique_yaml(f"v: !!bool {value}")
        self.assertEqual(yaml.safe_load("v: !!bool yes"), {"v": True})

    def test_equal_keys_with_different_types_are_duplicates(self) -> None:
        """Python-equal keys cannot overwrite one another in the constructed mapping."""
        for source, duplicate in (("{true: a, 1: b}", "1"), ("{1: a, 1.0: b}", "1.0")):
            with self.subTest(source=source):
                with self.assertRaises(DuplicateKeyError) as raised:
                    load_unique_yaml(source)
                self.assertEqual(raised.exception.problem, f"found duplicate key {duplicate}")
        self.assertEqual(load_unique_yaml("{a: 1, b: 2}"), {"a": 1, "b": 2})

    def test_flow_sequence_item_bound(self) -> None:
        """A one-line types list at the item cap passes, and one item beyond it fails parsing."""
        padding = ", opened" * (MAX_NODES - len(REQUIRED_TYPES))
        items = ", ".join(REQUIRED_TYPES) + padding
        at_bound = GOOD.replace(TYPES, f"    types: [{items}]")
        over_bound = GOOD.replace(TYPES, f"    types: [{items}, opened]")
        self.assertEqual(trigger_faults(at_bound, ["main", "lts-*"], "edge.yml"), [])
        self.assertEqual(trigger_faults(over_bound, ["main", "lts-*"], "edge.yml"),
                         [f"edge.yml: invalid YAML: sequence exceeds {MAX_NODES} entries"])

    def test_ruleset_bounds_and_include_shapes(self) -> None:
        """Ruleset includes other than refs/heads/<pattern>, and more includes than the bound, are errors."""
        rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "c"}]}}]
        ok = {"conditions": {"ref_name": {"include": ["refs/heads/main", "refs/heads/lts-*"]}}, "rules": rules}
        self.assertEqual(ruleset_targets(ok), (["main", "lts-*"], ["c"]))
        for include in (["~DEFAULT_BRANCH"], ["refs/tags/v1"], ["refs/heads/main"] * (MAX_RULES + 1)):
            with self.subTest(include=include[:2]):
                with self.assertRaises(ValueError):
                    ruleset_targets({"conditions": {"ref_name": {"include": include}}, "rules": rules})

    def test_line_bound(self) -> None:
        """A workflow at the line bound is read; one line more is a fault, not a silent cut."""
        at_bound = GOOD + "\n" * (MAX_LINES - GOOD.count("\n"))
        self.assertEqual(trigger_faults(at_bound, ["main", "lts-*"], "edge.yml"), [])
        faults = trigger_faults(at_bound + "\n", ["main", "lts-*"], "edge.yml")
        self.assertEqual(len(faults), 1)
        self.assertIn("more than the bound", faults[0])
        group_over = group_faults(at_bound + "\n", "edge.yml")
        self.assertEqual(len(group_over), 1)
        self.assertIn("more than the bound", group_over[0])

    def test_concurrency_comments_quotes_and_unsupported_layouts(self) -> None:
        """Comments, `#` folded content, single-quoted `''`, and duplicate or malformed layouts behave per YAML."""
        both = "${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: >- # note\n    {both}\n", "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: >-\n    # {both}\n", "ok.yml"), [])
        self.assertEqual(
            group_faults(f"{GOOD}concurrency:\n  group: x # {both}\n", "bad.yml"),
            [f"bad.yml: concurrency group misses {key}" for key in GROUP_KEYS],
        )
        self.assertEqual(
            group_faults(
                f"{GOOD}concurrency:\n  group: '${{{{ ''github.event.pull_request.number'' }}}}-"
                "${{ github.event.pull_request.head.sha }}'\n",
                "bad.yml",
            ),
            ["bad.yml: concurrency group misses github.event.pull_request.number"],
        )
        self.assertEqual(
            group_faults(f"{GOOD}concurrency:\n  group: {both}\n  group: x\n", "bad.yml"),
            [f"bad.yml: {WORKFLOW_LAYOUT}: found duplicate key 'group'"],
        )

    def test_workflow_yaml_errors_outside_concurrency(self) -> None:
        """Replay malformed constructs and duplicates anywhere in the workflow; block scalar content passes."""
        cases = (
            (f'{GOOD}run-name: "\nconcurrency:\n  group: {K}\nname: "\n', "missing top-level concurrency mapping"),
            (f"{GOOD}name: a\nname: b\nconcurrency:\n  group: {K}\n", WORKFLOW_LAYOUT),
            (f"{GOOD}name: a\n'name': b\nconcurrency:\n  group: {K}\n", WORKFLOW_LAYOUT),
            (f"{GOOD}env:\n  A: 1\n  A: 2\nconcurrency:\n  group: {K}\n", WORKFLOW_LAYOUT),
            (f"{GOOD}name: a: b\nconcurrency:\n  group: {K}\n", "invalid YAML"),
            (f"{GOOD}env:\n  A: [x\nconcurrency:\n  group: {K}\n", "invalid YAML"),
            (f'{GOOD}env:\n  A: "\nconcurrency:\n  group: {K}\n  B: "\n', "missing top-level concurrency mapping"),
            (f"{GOOD}env:\n  <<: {{A: 1}}\nconcurrency:\n  group: {K}\n", "merge key"),
            (f"{GOOD}env:\n  A: x\n    y: 1\nconcurrency:\n  group: {K}\n", "invalid YAML"),
        )
        for text, reason in cases:
            with self.subTest(text=text):
                faults = group_faults(text, "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(reason, faults[0])
        accepted = f"---\n{GOOD}env:\n  SCRIPT: |2-\n    concurrency:\n      group: x\nconcurrency:\n  group: {K}\n"
        self.assertEqual(group_faults(accepted, "ok.yml"), [])

    def test_workflow_characters_follow_yaml(self) -> None:
        """Replay invalid controls and broken lines as faults; a literal BOM and quoted CRLF text pass."""
        for bad in ("\x01", "\x07", "\v", "\r", "\x85", "\u2028", "\u2029"):
            with self.subTest(code=f"U+{ord(bad):04X}"):
                faults = group_faults(f"{GOOD}concurrency:\n  group: {K}{bad}z\n", "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith("bad.yml: invalid YAML"), faults)
        bom = f"{GOOD}concurrency:\n  group: {K}\ufeffz\n"
        self.assertEqual(load_unique_yaml(bom)["concurrency"]["group"], f"{K}\ufeffz")
        self.assertEqual(group_faults(bom, "ok.yml"), [])
        crlf = (f"{GOOD}concurrency:\n  group: '{K}\t\U0001f600'\n").replace("\n", "\r\n")
        self.assertEqual(group_faults(crlf, "ok.yml"), [])

    def test_folded_group_blank_indented_and_chomped_lines(self) -> None:
        """Accept folded groups with YAML's decoded whitespace; refuse a double-quoted expression."""
        cases = (
            (f"  group: >-\n    x\n\n    {K}\n", f"x\n{K}"),
            (f"  group: >-\n    {K}\n    \tz\n", f"{K}\n\tz"),
            (f"  group: >-\n    {K}\n      \n", f"{K}\n  "),
            (f"  group: >\n    {K}\n", f"{K}\n"),
            (f"  group: >\n    {K}", K),
            (f"  group: >-\n    x\n      {K}\n", f"x\n  {K}"),
        )
        for body, decoded in cases:
            with self.subTest(body=body):
                text = f"{GOOD}concurrency:\n{body}"
                self.assertEqual(load_unique_yaml(text)["concurrency"]["group"], decoded)
                self.assertEqual(group_faults(text, "ok.yml"), [])
        self.assertEqual(
            group_faults(f'{GOOD}concurrency:\n  group: >-\n    {K}\n\n    # ${{{{ "x" }}}}\n', "bad.yml"),
            ["bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"],
        )

    def test_review_workflow_text_and_yaml_faults(self) -> None:
        """Accept 4771179642 and refuse 4771179654, 4771179665a/b and 4771179717 for their YAML reasons."""
        good = f"{GOOD}concurrency:\n  group: {K}\n"
        flag = good + "env:\n  FLAGS: --verbose\n"
        self.assertEqual(load_unique_yaml(flag)["env"]["FLAGS"], "--verbose")
        self.assertEqual(group_faults(flag, "ok.yml"), [])
        self.assertEqual(trigger_faults(flag, ["main", "lts-*"], "ok.yml"), [])
        cases = (
            ("4771179654", good.replace("['main', 'lts-*']", "[main,, release]"), "invalid YAML"),
            ("4771179665a", good + "env: {<<: {MODE: safe}}\n", "merge key"),
            ("4771179665b", good + "env: {MODE: fast, MODE: safe}\n", WORKFLOW_LAYOUT),
            ("4771179717", good + "env:\n  SCRIPT: |4\n    echo hello\n", "invalid YAML"),
            ("invalid scalar tag", good + "env: {FLAG: !!bool invalid}\n", "invalid YAML"),
        )
        for review, text, reason in cases:
            with self.subTest(review=review):
                faults = group_faults(text, "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith("bad.yml: "), faults)
                self.assertIn(reason, faults[0])
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"), faults)

    def test_review_deep_sequences_return_promptly(self) -> None:
        """Replay 4771179686; each deeply nested value passes or gives one named YAML fault within ten seconds."""
        good = f"{GOOD}concurrency:\n  group: {K}\n"
        for label, sequence in (("block", "- " * 50_000 + "value"), ("flow", "[" * 5_000 + "value" + "]" * 5_000)):
            with self.subTest(style=label):
                start = time.monotonic()
                faults = group_faults(f"{good}env:\n  VALUE:\n    {sequence}\n", "deep.yml")
                self.assertLess(time.monotonic() - start, 10.0)
                if faults:
                    self.assertEqual(len(faults), 1, faults)
                    self.assertTrue(faults[0].startswith("deep.yml: invalid YAML"), faults)

    def test_review_group_expression_crosses_preserved_newline(self) -> None:
        """Accept 4771179726 with both required references inside one expression spanning a preserved newline."""
        text = (
            f"{GOOD}concurrency:\n  group: >-\n"
            "    ${{ format('{0}-{1}', github.event.pull_request.number,\n"
            "      github.event.pull_request.head.sha) }}\n"
        )
        decoded = "${{ format('{0}-{1}', github.event.pull_request.number,\n  github.event.pull_request.head.sha) }}"
        self.assertEqual(load_unique_yaml(text)["concurrency"]["group"], decoded)
        self.assertEqual(group_faults(text, "ok.yml"), [])


if __name__ == "__main__":
    unittest.main()

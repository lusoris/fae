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

The only accepted operator form is `<context path> || github.run_id`, with a
different path on the left. The checker credits only that left path. An empty
string is falsy, and `||` returns the first truthy operand or the last operand.
A truthy left path contributes its own value. A falsy left path contributes
the run ID, which is unique per workflow run in the repository, so two distinct
runs that both fall back get different values for this expression.
https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#operators
https://github.com/actions/runner/blob/main/src/Sdk/DTExpressions2/Expressions2/Sdk/Operators/Or.cs#L29-L43
https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context

Known limits. The group checker refuses bracket-index paths, other operator
forms, standalone literals and functions other than format. Job names support literal
matrix axes and include entries, with no exclusions or dynamic values. Branch
coverage credits exact ruleset patterns, a slash-free star, and a double star,
so a different glob such as `ma*` receives no credit for `main`.
"""

from __future__ import annotations

import itertools
import json
import math
import pathlib
import re
import unittest
from unittest import mock

try:
    from bounded_read import read_text_within
    from unique_yaml import MAX_DEPTH, MAX_NODES, DuplicateKeyError, YAMLError, load_unique_yaml, yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests.bounded_read import read_text_within  # type: ignore[no-redef]
    from tests.unique_yaml import MAX_DEPTH, MAX_NODES, DuplicateKeyError, YAMLError, load_unique_yaml, yaml  # type: ignore[no-redef]

try:
    from test_workflow_pins import MAX_LINES, ROOT, workflow_files
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_workflow_pins import MAX_LINES, ROOT, workflow_files  # type: ignore[no-redef]

RULESET = ROOT / ".github" / "rulesets" / "main.json"
INCLUDE = re.compile(r"^refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)$")
GROUP_KEYS = ("github.event.pull_request.number", "github.event.pull_request.head.sha")
IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_-]*"
CONTEXT_PATH = rf"{IDENTIFIER}(?:\.{IDENTIFIER})+"
PATH = re.compile(CONTEXT_PATH)
RUN_ID = "github.run_id"
MATRIX_REF = re.compile(rf"matrix\.({IDENTIFIER})", re.IGNORECASE | re.ASCII)
LITERAL = r"'(?:[^']|'')*'"
FORMAT_START = re.compile(rf"format\s*\(\s*(?P<template>{LITERAL})\s*,", re.IGNORECASE | re.ASCII)
FORMAT_ARG = re.compile(rf"\s*(?:(?P<path>{CONTEXT_PATH})|{LITERAL})\s*(?P<end>[,)])")
FORMAT_BRACE = re.compile(r"\{\{|\}\}|\{([0-9]+)\}|[{}]")
MAX_FORMAT_ARGS = 254
MAX_MATRIX_JOBS = 256
UNSUPPORTED_GROUP = "unsupported concurrency group expression"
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


def expression_spans(text: str) -> list[tuple[int, int]]:
    """Return all Actions expression spans or raise for an unterminated expression or literal."""
    end = len(text)
    offset = 0
    start = None
    quoted = False
    spans = []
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
            spans.append((start, offset + 2))
            start = None
            offset += 2
            continue
        offset += 1
    if start is not None:
        reason = "unterminated string literal in expression" if quoted else "unterminated expression"
        raise ValueError(reason)
    return spans


def _matrix_scalar(value: object) -> tuple[type, str | float]:
    """Return the scalar kind and its Actions string conversion, or refuse a dynamic value."""
    if isinstance(value, str) and "${{" not in value:
        return str, value
    if value is None:
        return type(None), ""
    if isinstance(value, bool):
        return bool, "true" if value else "false"
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            return float, number
    raise ValueError("matrix values must be finite literal scalars")


def _matrix_key(key: object) -> str:
    """Return a literal matrix key normalized for Actions' case-insensitive lookup."""
    if not isinstance(key, str) or re.fullmatch(IDENTIFIER, key) is None:
        raise ValueError("matrix keys must be identifiers")
    return key.lower()


def _matrix_inputs(matrix: object) -> tuple[dict, list[dict]]:
    """Decode literal axes and include rows, rejecting exclude and dynamic values."""
    if not isinstance(matrix, dict):
        raise ValueError("matrix must be a mapping")
    axes = {}
    includes = []
    keys = set()
    for key, items in matrix.items():
        key = _matrix_key(key)
        if key in keys or key == "exclude" or not isinstance(items, list):
            raise ValueError("matrix must have unique axes and no exclusions")
        keys.add(key)
        if key == "include":
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError("matrix include entries must be mappings")
                row = {_matrix_key(key): _matrix_scalar(value) for key, value in item.items()}
                if len(row) != len(item):
                    raise ValueError("matrix include keys must be unique")
                includes.append(row)
        else:
            if not items:
                raise ValueError("matrix axes must be nonempty")
            axes[key] = [_matrix_scalar(value) for value in items]
    return axes, includes


def _matrix_rows(matrix: object) -> list[dict]:
    """Return at most 256 literal rows, applying each include against the original axes."""
    axes, includes = _matrix_inputs(matrix)
    if math.prod(map(len, axes.values())) > MAX_MATRIX_JOBS or len(includes) > MAX_MATRIX_JOBS:
        raise ValueError("matrix exceeds the job limit")
    base = [dict(zip(axes, values)) for values in itertools.product(*axes.values())] if axes else []
    rows = [row.copy() for row in base]
    for include in includes:
        matches = [index for index, row in enumerate(base)
                   if all(key not in row or row[key] == value for key, value in include.items())]
        if matches:
            for index in matches:
                rows[index].update(include)
        else:
            if len(rows) == MAX_MATRIX_JOBS:
                raise ValueError("matrix exceeds the job limit")
            rows.append(include)
    return rows


def _matrix_display(value: str | float) -> str:
    """Render a normalized scalar using the runner's invariant-culture G15 for numbers."""
    return format(value, ".15G") if isinstance(value, float) else value


def name_pattern(name: str, rows: list[dict]) -> re.Pattern[str]:
    """Compile literal job names or names rendered from supported matrix rows."""
    spans = expression_spans(name)
    if not spans:
        return re.compile(r"\A" + re.escape(name) + r"\Z")
    keys = []
    literals = []
    offset = 0
    for start, end in spans:
        match = MATRIX_REF.fullmatch(name[start + 3:end - 2].strip())
        if match is None:
            raise ValueError("unsupported job name expression")
        keys.append(match[1].lower())
        literals.append(name[offset:start])
        offset = end
    candidates = set()
    for row in rows:
        if all(key in row for key in keys):
            values = (_matrix_display(row[key][1]) for key in keys)
            candidates.add("".join(literal + value for literal, value in zip(literals, values, strict=True))
                           + name[offset:])
    if not candidates:
        raise ValueError("job name has no literal matrix values")
    return re.compile(r"\A(?:" + "|".join(re.escape(candidate) for candidate in sorted(candidates)) + r")\Z")


def job_patterns(document: object) -> list[re.Pattern[str]]:
    """Return patterns for job IDs and job names with a supported strategy and name."""
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict):
        return []
    patterns = []
    for job_id, job in jobs.items():
        if not isinstance(job_id, str) or not isinstance(job, dict):
            continue
        strategy = job.get("strategy")
        name = job.get("name")
        try:
            rows = _matrix_rows(strategy["matrix"]) if isinstance(strategy, dict) and "matrix" in strategy else []
            if isinstance(name, str):
                patterns.append(name_pattern(name, rows))
        except (ValueError, OverflowError):
            continue
        patterns.append(re.compile(r"\A" + re.escape(job_id) + r"\Z"))
    return patterns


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


def _format_paths(template: str, paths: list[str | None]) -> set[str]:
    """Count only paths used by unescaped positional placeholders."""
    used = set()
    for match in FORMAT_BRACE.finditer(template):
        if match[0] in ("{{", "}}"):
            continue
        index = (match[1] or "").lstrip("0") or "0"
        if match[1] is None or len(index) > 3 or int(index) >= len(paths):
            raise ValueError(UNSUPPORTED_GROUP)
        path = paths[int(index)]
        if path is not None:
            used.add(path)
    return used


def _group_paths(expression: str) -> set[str]:
    """Credit a dotted reference, the left path of a run-ID fallback or rendered format arguments."""
    if PATH.fullmatch(expression):
        return {expression.lower()}
    left, _, right = expression.partition("||")
    path = left.rstrip()
    if PATH.fullmatch(path):
        path = path.lower()
        if path != RUN_ID and right.lstrip().lower() == RUN_ID:
            return {path}
    start = FORMAT_START.match(expression)
    if start is not None:
        paths = []
        offset = start.end()
        for _ in range(MAX_FORMAT_ARGS):
            argument = FORMAT_ARG.match(expression, offset)
            if argument is None:
                break
            path = argument["path"]
            paths.append(path.lower() if path is not None else None)
            offset = argument.end()
            if argument["end"] == ")":
                if offset == len(expression):
                    return _format_paths(start["template"], paths)
                break
    if '"' in re.sub(LITERAL, "", expression):
        raise ValueError("concurrency group expression holds a double-quoted string, which GitHub refuses")
    raise ValueError(UNSUPPORTED_GROUP)


def group_expression_faults(group: str, name: str) -> list[str]:
    """Report one unsupported expression or each required path absent from an allowed expression."""
    refs: set[str] = set()
    try:
        for start, end in expression_spans(group):
            refs.update(_group_paths(group[start + 3:end - 2].strip()))
    except ValueError as error:
        return [f"{name}: {error}"]
    return [f"{name}: concurrency group misses {key}" for key in GROUP_KEYS if key not in refs]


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
    """Load one YAML document and report either a parse fault or the trigger and group faults."""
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
    strategy:
      matrix:
        include: [{language: actions}, {language: python}]
"""


class RequiredTriggerTest(unittest.TestCase):
    """Trigger rules for the workflows that hold required checks."""

    def test_required_check_workflows_cover_branches_and_group_pull_requests(self) -> None:
        """Require every required check to have a workflow and check each such workflow's triggers and group."""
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
            patterns = job_patterns(document)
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

    def test_combined_check_accepts_a_valid_workflow_with_one_loader_call(self) -> None:
        """Accept complete triggers and a valid group using one shared loader call."""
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

    def test_subsuming_branch_glob_is_refused(self) -> None:
        """Known limit: The valid ma* pattern receives no credit for main."""
        text = GOOD.replace("['main', 'lts-*']", "['ma*', 'lts-*']")
        self.assertEqual(trigger_faults(text, ["main", "lts-*"], "glob.yml"),
                         ["glob.yml: pull_request branches miss main"])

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
                "    github.event.pull_request.head.sha }}\n  cancel-in-progress: true\n")
        self.assertEqual(group_faults(GOOD + both, "ok.yml"), [])
        inline = ("concurrency:\n  group: ${{ github.event.pull_request.number }}-"
                  "${{ github.event.pull_request.head.sha }}\n")
        self.assertEqual(group_faults(GOOD + inline, "ok.yml"), [])
        head = "concurrency:\n  group: >-\n    ${{ github.workflow }}-${{ github.event.pull_request.head.sha }}\n"
        self.assertEqual(group_faults(GOOD + head, "bad.yml"),
                         ["bad.yml: concurrency group misses github.event.pull_request.number"])
        self.assertEqual(len(group_faults(GOOD, "bad.yml")), 1)

    def test_group_keys_must_sit_in_expressions(self) -> None:
        """A key named as literal text, in a string literal or as part of a longer name is a fault; an expression
        reference passes."""
        number = "bad.yml: concurrency group misses github.event.pull_request.number"
        sha = "bad.yml: concurrency group misses github.event.pull_request.head.sha"
        unsupported = [f"bad.yml: {UNSUPPORTED_GROUP}"]
        cases = (("github.event.pull_request.number-github.event.pull_request.head.sha", [number, sha]),
                 ("${{ 'github.event.pull_request.number' }}-${{ 'github.event.pull_request.head.sha' }}",
                  unsupported),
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
        template = "${{ format('it''s }} {0}-{1}',"
        live = template + "github.event.pull_request.number, github.event.pull_request.head.sha) }}"
        literal = template + "'github.event.pull_request.number', github.event.pull_request.head.sha) }}"
        missing = [f"bad.yml: concurrency group misses {GROUP_KEYS[0]}"]
        for group, want in ((literal, missing), (live, []), (f"{literal}-{K}", [])):
            with self.subTest(group=group):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"), want)

    def test_group_operator_and_function_forms_are_refused(self) -> None:
        """Reject expressions that can evaluate without including both required values."""
        number, sha = GROUP_KEYS
        for expression in (f"{number} || {sha}", f"{number} && {sha}", f"!{number}",
                           f"{number} == {sha}", f"{number} > {sha}", f"join({number}, {sha})",
                           f"format('{{0}}', {number} || {sha})"):
            with self.subTest(expression=expression):
                group = "${{ " + expression + " }}"
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"),
                                 ["bad.yml: unsupported concurrency group expression"])

    def test_group_run_id_fallback_is_accepted(self) -> None:
        """Accept the live folded group, an adjacent operator, a line break and uppercase fallback."""
        live = ("concurrency:\n  group: >-\n"
                "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                "    github.event.pull_request.head.sha || github.run_id }}\n")
        self.assertEqual(group_faults(GOOD + live, "live.yml"), [])
        sha = GROUP_KEYS[1]
        for expression in (f"{sha}||github.run_id", f"{sha}\n||\tgithub.run_id", f"{sha} || GITHUB.RUN_ID"):
            with self.subTest(expression=expression):
                self.assertEqual(group_expression_faults(K.replace(sha, expression), "ok.yml"), [])

    def test_group_run_id_fallback_refuses_other_operands_and_nesting(self) -> None:
        """Reject other right operands, a run ID on the left, chaining, nesting and conjunction."""
        number, sha = GROUP_KEYS
        expressions = (
            f"{sha} || {number}", f"{sha} || github.run_number", f"{sha} || 'x'",
            f"github.run_id || {sha}", "github.run_id || GITHUB.RUN_ID",
            f"{number} || {sha} || github.run_id", f"format('{{0}}', {sha} || github.run_id)",
            f"({sha} || github.run_id)", f"{sha} && github.run_id",
        )
        for expression in expressions:
            with self.subTest(expression=expression):
                group = "${{ " + expression + " }}"
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {UNSUPPORTED_GROUP}"])

    def test_group_run_id_fallback_credits_only_its_left_path(self) -> None:
        """Credit either required path on the left without crediting the run ID or a missing key."""
        number, sha = GROUP_KEYS
        sha_fallback = f"{sha} || github.run_id"
        self.assertEqual(_group_paths(sha_fallback), {sha})
        self.assertEqual(group_expression_faults("${{ " + sha_fallback + " }}", "bad.yml"),
                         [f"bad.yml: concurrency group misses {number}"])
        self.assertEqual(group_expression_faults(K.replace(number, f"{number} || github.run_id"), "ok.yml"), [])

    def test_group_bracket_index_is_refused(self) -> None:
        """Known limit: A valid bracket-index path receives no credit for the PR number."""
        group = K.replace("pull_request.number", "pull_request['number']")
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "index.yml"),
                         ["index.yml: unsupported concurrency group expression"])

    def test_group_format_counts_only_rendered_arguments(self) -> None:
        """An unused argument or an escaped placeholder contributes no path to the rendered group."""
        for template in ("{0}", "{0}-{{1}}"):
            with self.subTest(template=template):
                group = "${{ format('" + template + "', " + ", ".join(GROUP_KEYS) + ") }}"
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"),
                                 [f"bad.yml: concurrency group misses {GROUP_KEYS[1]}"])
        invalid = "${{ format('{0}-{2}', " + ", ".join(GROUP_KEYS) + ") }}"
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {invalid}\n", "bad.yml"),
                         ["bad.yml: unsupported concurrency group expression"])

    def test_group_unterminated_expression_or_literal_is_refused(self) -> None:
        """An open expression is a named fault even after both keys have been credited."""
        for suffix, fault in (("-${{ github.workflow", "unterminated expression"),
                              ("-${{ 'unfinished", "unterminated string literal in expression")):
            with self.subTest(suffix=suffix):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}{suffix}\n", "bad.yml"),
                                 [f"bad.yml: {fault}"])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K} trailing }}}}\n", "ok.yml"), [])

    def test_double_quoted_strings_in_group_expressions_are_refused(self) -> None:
        """GitHub throws an error on a double-quoted string inside an expression, so the group check faults it and
        counts no key inside it; a double quote inside a single-quoted literal or outside the expression passes."""
        quoted = "bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"
        cases = (('${{ "github.event.pull_request.number" }}-${{ github.event.pull_request.head.sha }}', [quoted]),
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
        """A declared matrix value, plain name or job ID can hold a check with the same spelling."""
        text = GOOD + "  reuse:\n    name: REUSE lint\n  plain:\n    runs-on: x\n"
        patterns = job_patterns(load_unique_yaml(text))
        for context, matches in (("CodeQL (python)", True), ("CodeQL (actions)", True), ("CodeQL ()", False),
                                 ("REUSE lint", True), ("REUSE lint (extra)", False),
                                 ("plain", True), ("push", False)):
            with self.subTest(context=context):
                self.assertEqual(any(pattern.fullmatch(context) for pattern in patterns), matches)

    def test_job_names_credit_only_declared_matrix_values(self) -> None:
        """Refuse an undeclared value even if another literal matrix row exists."""
        text = GOOD.replace(", {language: python}", "")
        patterns = job_patterns(load_unique_yaml(text))
        self.assertTrue(any(pattern.fullmatch("CodeQL (actions)") for pattern in patterns))
        self.assertFalse(any(pattern.fullmatch("CodeQL (python)") for pattern in patterns))

    def test_job_names_refuse_dynamic_matrices_and_exclusions(self) -> None:
        """Known limit: Exclusions, dynamic matrices, and nonliteral matrix entries receive no credit."""
        old = "matrix:\n        include: [{language: actions}, {language: python}]"
        for matrix in ("matrix: {language: [python], exclude: [{language: python}]}",
                       "matrix: ${{ fromJSON(needs.make.outputs.matrix) }}",
                       "matrix: {language: ['${{ inputs.language }}', python]}",
                       "matrix: {language: [python], include: [{other: '${{ inputs.other }}'}]}",
                       "matrix: {language: [python], nested: [{name: complex}]}"):
            with self.subTest(matrix=matrix):
                self.assertEqual(job_patterns(load_unique_yaml(GOOD.replace(old, matrix))), [])

    def test_job_names_use_literal_axes_and_include_rows(self) -> None:
        """Match complete rows, escaping literals and using both axes and include entries."""
        text = """jobs:
  build:
    name: Build ${{ matrix.tool }} / ${{ matrix.version }}
    strategy:
      matrix:
        tool: ['a+']
        version: [1.5]
        include: [{tool: 'b.', version: 3}]
"""
        patterns = job_patterns(load_unique_yaml(text))
        for name, credited in (("Build a+ / 1.5", True), ("Build b. / 3", True),
                               ("Build b. / 1.5", False), ("Build ba / 3", False)):
            with self.subTest(name=name):
                self.assertEqual(any(pattern.fullmatch(name) for pattern in patterns), credited)

    def test_job_name_uses_the_final_include_value(self) -> None:
        """A later include overwrites an added property on compatible original rows."""
        text = """jobs:
  build:
    name: Build ${{ matrix.tool }}
    strategy:
      matrix:
        version: [1, 2]
        include: [{tool: first}, {tool: second}]
"""
        patterns = job_patterns(load_unique_yaml(text))
        self.assertTrue(any(pattern.fullmatch("Build second") for pattern in patterns))
        self.assertFalse(any(pattern.fullmatch("Build first") for pattern in patterns))

    def test_job_name_matrix_at_and_above_job_limit(self) -> None:
        """Credit a matrix at the job limit and reject one over it after expanding include."""
        text = """jobs:
  build:
    name: Build ${{ matrix.version }}
    strategy:
      matrix:
        version: [1, 2]
"""
        with mock.patch(f"{__name__}.MAX_MATRIX_JOBS", 2):
            self.assertTrue(any(pattern.fullmatch("Build 2") for pattern in job_patterns(load_unique_yaml(text))))
            self.assertEqual(job_patterns(load_unique_yaml(text + "        include: [{version: 3}]\n")), [])

    def test_job_names_follow_decoded_mappings(self) -> None:
        """Match decoded string names and IDs, ignoring non-string names."""
        text = '"jobs": {"build": {"name": "Build\\x20code"}, plain: {name: 42}}\n'
        patterns = job_patterns(load_unique_yaml(text))
        for name in ("build", "Build code", "plain"):
            self.assertTrue(any(pattern.fullmatch(name) for pattern in patterns), name)
        self.assertEqual(job_patterns(load_unique_yaml("jobs: [build]\n")), [])

    def test_job_name_keeps_literal_quotes_and_spacing(self) -> None:
        """Quotes and spaces remaining after YAML decoding belong to the check name."""
        for name, stripped in (('"REUSE lint"', "REUSE lint"), (" build ", "build")):
            with self.subTest(name=name):
                pattern = name_pattern(name, [])
                self.assertIsNotNone(pattern.fullmatch(name))
                self.assertIsNone(pattern.fullmatch(stripped))

    def test_job_names_refuse_non_matrix_expressions(self) -> None:
        """Known limit: A job name using a function or another context receives no credit."""
        for expression in ("format('}}{0}', matrix.language)", "github.event_name", "matrix.language"):
            with self.subTest(expression=expression):
                text = "jobs:\n  build:\n    name: Build ${{ " + expression + " }}\n"
                self.assertEqual(job_patterns(load_unique_yaml(text)), [])

    def test_scalar_tags_reject_collections_before_construction(self) -> None:
        """Scalar tags reject mappings and sequences and use the workflow's YAML diagnostic."""
        for tag, value in (("str", "kept"), ("int", "1"), ("bool", "true"), ("float", "1.5"), ("null", "null")):
            for kind, body in (("mapping", f"{{=: {value}, A: one, A: two}}"), ("sequence", f"[{value}]")):
                with self.subTest(tag=tag, kind=kind):
                    text = f"v: !!{tag} {body}"
                    reason = f"expected a scalar node, but found {kind}"
                    with self.assertRaisesRegex(YAMLError, reason):
                        load_unique_yaml(text)
                    self.assertEqual(group_faults(text, "bad.yml"), [f"bad.yml: invalid YAML: {reason}"])
        self.assertEqual(load_unique_yaml("v: !!str kept"), {"v": "kept"})
        for tag, value, reason in (("map", "[x]", "expected a mapping node, but found sequence"),
                                   ("seq", "{x: y}", "expected a sequence node, but found mapping")):
            with self.subTest(tag=tag):
                self.assertEqual(group_faults(f"v: !!{tag} {value}", "bad.yml"), [f"bad.yml: invalid YAML: {reason}"])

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
                f"{GOOD}concurrency:\n  group: '${{{{ format(''{{0}}'', ''github.event.pull_request.number'') }}}}-"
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

    def test_yaml_collection_depth_boundary(self) -> None:
        """Block and flow collections pass at MAX_DEPTH and fault once at MAX_DEPTH + 1."""
        good = f"{GOOD}concurrency:\n  group: {K}\nenv:\n  VALUE:\n    "
        for style in ("block", "flow"):
            for depth in (MAX_DEPTH, MAX_DEPTH + 1):
                with self.subTest(style=style, depth=depth):
                    # The root and env mappings contribute two levels.
                    levels = depth - 2
                    sequence = "- " * levels + "value" if style == "block" else "[" * levels + "value" + "]" * levels
                    expected = [] if depth == MAX_DEPTH else [
                        f"deep.yml: invalid YAML: YAML collection depth exceeds {MAX_DEPTH}"
                    ]
                    self.assertEqual(group_faults(f"{good}{sequence}\n", "deep.yml"), expected)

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

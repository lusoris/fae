# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check that workflows holding required checks run for every ruleset branch.

Read each workflow with a byte limit and read deadline, then parse it with the shared
PyYAML loader. It refuses duplicate mapping keys and YAML merge keys, and
resolves plain `on` as a string. Match required checks against rendered job
names, using the job ID only for a job with no name key and no matrix.
Require pull_request triggers to cover the ruleset branches and required event types,
including edits and transitions out of draft. Read scalar branch and type
filters as one-item lists.

Require the following decoded workflow-level group template:
${{ github.workflow }}-${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha || github.run_id }}
The checker compares context paths case-insensitively and ignores whitespace
at the edges of each span's inner text and around `||`. A `concurrency` key
on any job is a fault for workflows holding required checks. Among workflows
using the template, compare effective workflow names with casefold. The effective
name is the top-level string name or the repository-relative workflow path.

Known limits. The group checker fails closed for every other shape, including
scalar concurrency shorthand, another literal separator, literal prefixes
or suffixes, a bare head SHA, a fallback outside the head SHA span, and
different span orders or counts. It also refuses other contexts, bracket-index
paths, whitespace inside dotted paths, other operators, expression literals
and functions such as `format(...)`. A job can receive credit only if its ID
is a string, its value is a mapping with no `uses` key, its `strategy`
is absent or a mapping, its `strategy.matrix` is absent or a mapping, and
its `name` is absent or a string. Matrix jobs need an explicit name key.
Job names support literal matrix axes and include entries, with no exclusions
or dynamic values. Names with matrix references require at least one row,
and every row must supply every referenced key. Branch coverage credits
exact ruleset patterns, a slash-free star, and a double star, so a different
glob such as `ma*` receives no credit for `main`. Branch and type filter
entries must decode as strings. The checker tells the author to quote non-string
entries. The YAML loader can also reject ambiguous plain scalars before filter
validation.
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
    from test_workflow_pins import MAX_FILES, MAX_LINES, ROOT, WORKFLOWS, workflow_files
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_workflow_pins import MAX_FILES, MAX_LINES, ROOT, WORKFLOWS, workflow_files  # type: ignore[no-redef]

RULESET = ROOT / ".github" / "rulesets" / "main.json"
INCLUDE = re.compile(r"refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)")
GROUP_KEYS = ("github.event.pull_request.number", "github.event.pull_request.head.sha")
WORKFLOW_REF = "github.workflow"
RUN_ID = "github.run_id"
GROUP_TEMPLATE = "${{ " + " }}-${{ ".join((WORKFLOW_REF, GROUP_KEYS[0], f"{GROUP_KEYS[1]} || {RUN_ID}")) + " }}"
GROUP_TEMPLATE_FAULT = f"concurrency group must use {GROUP_TEMPLATE}"
IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_-]*"
MATRIX_REF = re.compile(rf"matrix\.({IDENTIFIER})", re.IGNORECASE | re.ASCII)
MAX_MATRIX_JOBS = 256
REQUIRED_TYPES = ("opened", "synchronize", "reopened", "ready_for_review", "edited")
UNTYPED = "pull_request lists no types; the default types miss ready_for_review, edited"
MAX_RULES = 64
READ_DEADLINE_S = 10.0
MAX_WORKFLOW_BYTES = 1024 * 1024

# The secrets workflow tests also look for this duplicate-key diagnostic.
WORKFLOW_LAYOUT = "duplicate YAML mapping key"


class MissingMatrixKeyError(ValueError):
    """A job name references a matrix key missing from one or more rows or from an empty matrix."""


def ruleset_targets(data: dict) -> tuple[list[str], list[str]]:
    """Return the branches and the required check names of a parsed ruleset."""
    includes = data["conditions"]["ref_name"]["include"]
    rules = data["rules"]
    if len(includes) > MAX_RULES or len(rules) > MAX_RULES:
        raise ValueError(f"ruleset holds more than {MAX_RULES} includes or rules")
    branches = []
    for ref in includes:
        match = INCLUDE.fullmatch(ref)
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
    """Return a literal scalar's kind and display value, keeping numbers for later formatting."""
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


def _matrix_inputs(matrix: dict) -> tuple[dict, list[dict]]:
    """Decode literal axes and include rows, rejecting exclude and dynamic values."""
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


def _matrix_rows(matrix: dict) -> list[dict]:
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
    for key in keys:
        if not rows or any(key not in row for row in rows):
            raise MissingMatrixKeyError(f"the job name names a matrix key the job matrix does not declare: {key}")
    candidates = set()
    for row in rows:
        values = (_matrix_display(row[key][1]) for key in keys)
        candidates.add("".join(literal + value for literal, value in zip(literals, values, strict=True)) + name[offset:])
    return re.compile(r"\A(?:" + "|".join(re.escape(candidate) for candidate in sorted(candidates)) + r")\Z")


def _job_shape_fault(workflow: str, job_id: object, job: object) -> str | None:
    """Return the first fault that prevents credit, naming the workflow and job."""
    location = f"{workflow}: jobs.{job_id}"
    if not isinstance(job_id, str):
        return f"{location}: job ID must be a string"
    if not isinstance(job, dict):
        return f"{location}: job must be a mapping"
    if "uses" in job:
        return f"{location}: a reusable workflow's published name includes the called job, which this check cannot resolve"
    strategy = job.get("strategy", {})
    if not isinstance(strategy, dict):
        return f"{location}: strategy must be a mapping to inspect it"
    if "matrix" in strategy and not isinstance(strategy["matrix"], dict):
        return f"{location}: strategy.matrix must be a mapping to inspect it"
    if "name" in job and not isinstance(job["name"], str):
        return f"{location}: name must be a string. Quote it"
    if "matrix" in strategy and "name" not in job:
        return f"{location}: a matrix job needs an explicit name"
    return None


def _job_patterns_and_faults(document: object, name: str = "<workflow>") -> tuple[list[re.Pattern[str]], list[str]]:
    """Return patterns from eligible jobs and one diagnostic per unsupported job shape."""
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict):
        return [], []
    patterns = []
    faults = []
    for job_id, job in jobs.items():
        fault = _job_shape_fault(name, job_id, job)
        if fault is not None:
            faults.append(fault)
            continue
        try:
            if "name" in job:
                matrix = job.get("strategy", {}).get("matrix")
                rows = _matrix_rows(matrix) if matrix is not None else []
                patterns.append(name_pattern(job["name"], rows))
            else:
                patterns.append(re.compile(r"\A" + re.escape(job_id) + r"\Z"))
        except MissingMatrixKeyError as error:
            raise MissingMatrixKeyError(f"job {job_id}: {error}") from error
        except (ValueError, OverflowError):
            continue
    return patterns, faults


def job_patterns(document: object) -> list[re.Pattern[str]]:
    """Match supported names and unnamed non-matrix job IDs."""
    patterns, _ = _job_patterns_and_faults(document)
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


def _uncovered_branches(branches: list[str], patterns: set[str]) -> list[str]:
    """Return branches missed by exact patterns, a slash-free star, or a double star."""
    if "**" in patterns:
        return []
    return [branch for branch in branches if branch not in patterns and not ("*" in patterns and "/" not in branch)]


def _filter_faults(key: object, items: object, branches: list[str], name: str) -> list[str]:
    """Require string entries and check coverage of all required branches or event types."""
    if key not in ("branches", "types"):
        return [f"{name}: pull_request filter {key} may skip pull requests to ruleset branches"]
    if isinstance(items, (str, int, float)):
        items = [items]
    if not isinstance(items, list):
        return [f"{name}: pull_request {key} must be a string or a list of strings"]
    label = "branch" if key == "branches" else "type"
    faults = [f"{name}: {label} filter entry {item!r} is not a string; quote it"
              for item in items if not isinstance(item, str)]
    if faults:
        return faults
    if key == "branches" and any(item.startswith("!") for item in items):
        return [f"{name}: a negated pattern in pull_request {key} may skip pull requests"]
    listed = set(items)
    if key == "branches":
        missing = _uncovered_branches(branches, listed)
    else:
        missing = [item for item in REQUIRED_TYPES if item not in listed]
    return [f"{name}: pull_request {key} miss {', '.join(missing)}"] if missing else []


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
        faults.extend(_filter_faults(key, items, branches, name))
    if "types" not in filters:
        faults.append(f"{name}: {UNTYPED}")
    return faults


def trigger_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Return why a workflow may miss pull requests to a ruleset branch."""
    document, faults = _parse_workflow(text, name)
    return faults or _trigger_faults(document, branches, name)


def _normalize_group_span(expression: str) -> str:
    """Normalize whitespace and case, rejecting double quotes outside single-quoted literals."""
    quoted = False
    for char in expression:
        if char == "'":
            # A doubled quote inside a literal toggles twice, preserving its state.
            quoted = not quoted
        elif char == '"' and not quoted:
            raise ValueError("concurrency group expression holds a double-quoted string, which GitHub refuses")
    return " || ".join(operand.strip() for operand in expression.lower().split("||"))


def group_expression_faults(group: str, name: str) -> list[str]:
    """Compare the literal text and normalized spans to the sole accepted template."""
    try:
        spans = expression_spans(group)
    except ValueError as error:
        return [f"{name}: {GROUP_TEMPLATE_FAULT}: {error}"]
    parts = []
    offset = 0
    try:
        for start, end in spans:
            parts.append(group[offset:start])
            expression = _normalize_group_span(group[start + 3:end - 2])
            parts.append("${{ " + expression + " }}")
            offset = end
    except ValueError as error:
        return [f"{name}: {error}"]
    parts.append(group[offset:])
    return [] if "".join(parts) == GROUP_TEMPLATE else [f"{name}: {GROUP_TEMPLATE_FAULT}"]


def _read_workflow_text(path: pathlib.Path) -> str:
    """Read at most `MAX_WORKFLOW_BYTES` with `READ_DEADLINE_S` for admission and reading."""
    return read_text_within(path, deadline_s=READ_DEADLINE_S, max_bytes=MAX_WORKFLOW_BYTES)


def _concurrency_faults(concurrency: object, name: str) -> list[str]:
    """Check a concurrency declaration and its decoded string group."""
    if not isinstance(concurrency, dict):
        return [f"{name}: concurrency must be a mapping with a group key"]
    if "group" not in concurrency:
        return [f"{name}: missing concurrency group"]
    group = concurrency["group"]
    if not isinstance(group, str):
        return [f"{name}: concurrency group is not a string"]
    return group_expression_faults(group, name)


def _group_faults(document: object, name: str) -> list[str]:
    """Require workflow concurrency and refuse a concurrency key on any job."""
    if not isinstance(document, dict):
        return [f"{name}: missing top-level concurrency mapping"]
    faults = (
        _concurrency_faults(document["concurrency"], name)
        if "concurrency" in document else [f"{name}: missing top-level concurrency mapping"]
    )
    jobs = document.get("jobs")
    if isinstance(jobs, dict):
        for job_id, job in jobs.items():
            if isinstance(job, dict) and "concurrency" in job:
                faults.append(f"{name}: jobs.{job_id}: job-level concurrency is not allowed; use the workflow-level group")
    return faults


def group_faults(text: str, name: str) -> list[str]:
    """Return a YAML parsing fault or the workflow's concurrency faults."""
    document, faults = _parse_workflow(text, name)
    return faults or _group_faults(document, name)


def trigger_and_group_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Load one YAML document and report either a parse fault or the trigger and group faults."""
    document, faults = _parse_workflow(text, name)
    return faults or (_trigger_faults(document, branches, name) + _group_faults(document, name))


def _workflow_group_name(document: object, filename: str) -> str | None:
    """Return the casefolded workflow name if its top-level group uses the template."""
    if not isinstance(document, dict) or _concurrency_faults(document.get("concurrency"), filename):
        return None
    name = document.get("name")
    if not isinstance(name, str):
        name = (WORKFLOWS.relative_to(ROOT) / filename).as_posix()
    return name.casefold()


def required_workflow_faults(workflows: dict[str, str], branches: list[str], contexts: list[str]) -> list[str]:
    """Check workflow texts keyed by filename for required check coverage and group collisions."""
    if len(workflows) > MAX_FILES:
        raise ValueError(f"{len(workflows)} workflow files, more than the bound of {MAX_FILES}")
    held: set[str] = set()
    faults: list[str] = []
    group_owners: dict[str, list[str]] = {}
    for filename, text in sorted(workflows.items()):
        document, parse_faults = _parse_workflow(text, filename)
        if parse_faults:
            faults.extend(parse_faults)
            continue
        group_name = _workflow_group_name(document, filename)
        if group_name is not None:
            owners = group_owners.setdefault(group_name, [])
            for other in owners:
                faults.append(f"{other} and {filename}: concurrency groups collide for github.workflow {group_name!r}")
            owners.append(filename)
        try:
            patterns, job_faults = _job_patterns_and_faults(document, filename)
        except MissingMatrixKeyError as error:
            faults.append(f"{filename}: {error}")
            continue
        faults.extend(job_faults)
        found = {context for context in contexts if any(pattern.fullmatch(context) for pattern in patterns)}
        if found:
            held.update(found)
            faults.extend(_trigger_faults(document, branches, filename))
            faults.extend(_group_faults(document, filename))
    missing = sorted(set(contexts) - held)
    if missing:
        faults.append(f"required checks no workflow holds: {', '.join(missing)}")
    return faults


TYPES = "    types: [opened, synchronize, reopened, ready_for_review, edited]"
K = GROUP_TEMPLATE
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
        """Check required coverage and group isolation in the live repository workflows."""
        branches, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        self.assertTrue(branches and contexts, "the ruleset names no branch or no required check")
        workflows = {}
        faults: list[str] = []
        for path in workflow_files():
            try:
                workflows[path.name] = _read_workflow_text(path)
            except (OSError, ValueError) as error:
                faults.append(f"{path.name}: {error}")
        faults.extend(required_workflow_faults(workflows, branches, contexts))
        if faults:
            self.fail("\n".join(faults))

    def test_codeql_rename_to_reuse_collides_in_repository_check(self) -> None:
        """Rename only CodeQL and expect the repository check to name both colliding files."""
        read_workflow = _read_workflow_text

        def renamed(path: pathlib.Path) -> str:
            """Keep the live workflows intact except for CodeQL's workflow name."""
            text = read_workflow(path)
            if path.name == "codeql.yml":
                self.assertIn("\nname: Code scanning\n", text)
                return text.replace("\nname: Code scanning\n", "\nname: REUSE\n", 1)
            return text

        with mock.patch(f"{__name__}._read_workflow_text", side_effect=renamed), self.assertRaises(AssertionError) as raised:
            self.test_required_check_workflows_cover_branches_and_group_pull_requests()
        reason = "codeql.yml and reuse.yml: concurrency groups collide for github.workflow 'reuse'"
        self.assertEqual(str(raised.exception), reason)

    def test_group_collision_uses_casefold_and_reports_each_pair(self) -> None:
        """Report each matching pair, ignore other groups and check the file limit."""
        group = f"concurrency:\n  group: {K}\n"
        workflows = {"a.yml": "name: REUSE\n" + group, "b.yml": "name: Other\n" + group}
        self.assertEqual(required_workflow_faults(workflows, [], []), [])
        workflows["b.yml"] = "name: reuse\n" + group
        workflows["c.yml"] = "name: Reuse\n" + group
        workflows["d.yml"] = "name: REUSE\nconcurrency: {group: another}\n"
        self.assertEqual(required_workflow_faults(workflows, [], []), [
            "a.yml and b.yml: concurrency groups collide for github.workflow 'reuse'",
            "a.yml and c.yml: concurrency groups collide for github.workflow 'reuse'",
            "b.yml and c.yml: concurrency groups collide for github.workflow 'reuse'",
        ])
        with mock.patch(f"{__name__}.MAX_FILES", 4):
            self.assertEqual(len(required_workflow_faults(workflows, [], [])), 3)
            workflows["e.yml"] = "name: Untouched\n" + group
            with self.assertRaises(ValueError) as raised:
                required_workflow_faults(workflows, [], [])
        self.assertEqual(str(raised.exception), "5 workflow files, more than the bound of 4")

    def test_group_collision_uses_paths_for_missing_and_non_string_names(self) -> None:
        """Missing and non-string names use their own repository-relative path."""
        group = f"concurrency:\n  group: {K}\n"
        workflows = {"a.yml": group, "b.yml": "name: 42\n" + group, "c.yml": "name: a.yml\n" + group}
        self.assertEqual(required_workflow_faults(workflows, [], []), [])
        workflows["c.yml"] = "name: .github/workflows/a.yml\n" + group
        workflows["d.yml"] = "name: .github/workflows/b.yml\n" + group
        self.assertEqual(required_workflow_faults(workflows, [], []), [
            "a.yml and c.yml: concurrency groups collide for github.workflow '.github/workflows/a.yml'",
            "b.yml and d.yml: concurrency groups collide for github.workflow '.github/workflows/b.yml'",
        ])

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
        """Report incomplete branch coverage and a noncanonical group once each."""
        group = "${{ github.event.pull_request.number }}"
        text = GOOD.replace("['main', 'lts-*']", "['main']") + f"concurrency:\n  group: {group}\n"
        self.assertEqual(
            trigger_and_group_faults(text, ["main", "lts-*"], "bad.yml"),
            ["bad.yml: pull_request branches miss lts-*", f"bad.yml: {GROUP_TEMPLATE_FAULT}"],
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

    def test_scalar_pull_request_filters_use_the_same_coverage_rules(self) -> None:
        """Accept a scalar wildcard, refuse a scalar negation, and check a lone activity type."""
        branches = ["main", "lts-*", "release/*"]
        old = "['main', 'lts-*']"
        broad = GOOD.replace(old, "'**'")
        self.assertEqual(trigger_faults(broad, branches, "ok.yml"), [])
        self.assertEqual(
            trigger_faults(GOOD.replace(old, "'!main'"), branches, "bad.yml"),
            ["bad.yml: a negated pattern in pull_request branches may skip pull requests"],
        )
        self.assertEqual(
            trigger_faults(broad.replace(TYPES, "    types: opened"), branches, "bad.yml"),
            ["bad.yml: pull_request types miss synchronize, reopened, ready_for_review, edited"],
        )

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

    def test_numeric_filter_entries_must_be_strings(self) -> None:
        """Report decoded non-string entries and accept quoted numeric branch names."""
        old = "['main', 'lts-*']"
        branches = ["main", "lts-*", "42"]
        bare = GOOD.replace(old, "[main, 'lts-*', 42]")
        self.assertEqual(trigger_faults(bare, branches, "bad.yml"),
                         ["bad.yml: branch filter entry 42 is not a string; quote it"])
        quoted = GOOD.replace(old, "[main, 'lts-*', '42']")
        self.assertEqual(load_unique_yaml(quoted)["on"]["pull_request"]["branches"], branches)
        self.assertEqual(trigger_faults(quoted, branches, "ok.yml"), [])
        self.assertEqual(trigger_faults(GOOD.replace(TYPES, TYPES[:-1] + ", 42]"), branches[:2], "bad.yml"),
                         ["bad.yml: type filter entry 42 is not a string; quote it"])
        for token in ("010", "1_0"):
            with self.subTest(token=token):
                text = GOOD.replace(old, f"[main, 'lts-*', {token}]")
                self.assertEqual(trigger_faults(text, branches[:2], "bad.yml"), [
                    f"bad.yml: invalid YAML: plain YAML scalar {token!r} disagrees with YAML 1.2 core at line 3",
                ])
        text = GOOD.replace(old, "[main, 'lts-*', 0x10]")
        self.assertEqual(trigger_faults(text, branches[:2], "bad.yml"),
                         ["bad.yml: branch filter entry 16 is not a string; quote it"])

    def test_concurrency_group_shapes(self) -> None:
        """Accept the folded or inline template, and refuse a missing number, workflow, or group."""
        folded = ("concurrency:\n  # one group per pull request and head\n  group: >-\n"
                  "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                  "    github.event.pull_request.head.sha || github.run_id }}\n  cancel-in-progress: true\n")
        self.assertEqual(group_faults(GOOD + folded, "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}\n", "ok.yml"), [])
        no_workflow = f"{GOOD}concurrency:\n  group: {K.split('-', 1)[1]}\n"
        self.assertEqual(group_faults(no_workflow, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        head = "concurrency:\n  group: >-\n    ${{ github.workflow }}-${{ github.event.pull_request.head.sha }}\n"
        self.assertEqual(group_faults(GOOD + head, "bad.yml"),
                         [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        self.assertEqual(len(group_faults(GOOD, "bad.yml")), 1)

    def test_group_keys_must_sit_in_expressions(self) -> None:
        """Refuse required paths copied as text, quoted as literals, or embedded in longer names."""
        cases = ("github.event.pull_request.number-github.event.pull_request.head.sha",
                 "${{ 'github.event.pull_request.number' }}-${{ 'github.event.pull_request.head.sha' }}",
                 "${{ github.workflow }}-github.event.pull_request.number-github.event.pull_request.head.sha",
                 "${{ github.event.pull_request.number }}-github.event.pull_request.head.sha",
                 "${{ github.event.pull_request.numbers }}-${{ github.event.pull_request.head.sha }}")
        for group in cases:
            with self.subTest(group=group):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_template_literal_boundaries(self) -> None:
        """Accept the template and refuse adjacent spans or one added character in any literal."""
        self.assertEqual(group_expression_faults(K, "ok.yml"), [])
        workflow, number, sha = K.split("-")
        cases = (f"{workflow}{number}-{sha}", f"{workflow}-{number}{sha}", f"x{K}",
                 f"{workflow}-x{number}-{sha}", f"{workflow}-{number}-x{sha}", f"{K}x")
        for group in cases:
            with self.subTest(group=group):
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_digit_separator_refuses_both_colliding_workflow_runs(self) -> None:
        """Reject the digit separator that gives two workflow and PR pairs the same group."""
        workflow, number, sha = K.split("-")
        group = f"{workflow}1{number}-{sha}"
        head = "a" * 40
        for workflow_name, pr_number in (("Build", "112"), ("Build11", "2")):
            with self.subTest(workflow=workflow_name, pr=pr_number):
                rendered = group.replace(workflow, workflow_name).replace(number, pr_number).replace(sha, head)
                self.assertEqual(rendered, f"Build1112-{head}")
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_head_sha_ends_the_decoded_group(self) -> None:
        """Accept the final fallback span and refuse one trailing character or one later span."""
        self.assertEqual(group_expression_faults(K, "ok.yml"), [])
        for suffix in ("x", "-${{ github.workflow }}"):
            with self.subTest(suffix=suffix):
                self.assertEqual(group_expression_faults(K + suffix, "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_refuses_reordered_or_repeated_spans(self) -> None:
        """Refuse out-of-order spans and a repeated workflow, number, or head SHA span."""
        workflow, number, sha = K.split("-")
        cases = (f"{number}-{workflow}-{sha}", f"{workflow}-{K}", f"{number}-{K}", f"{K}-{sha}")
        for group in cases:
            with self.subTest(group=group):
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_additional_context_cannot_join_required_fields(self) -> None:
        """Refuse the review's extra PR fields, even when all spans have separators."""
        workflow, number, sha = K.split("-")
        title = "${{ github.event.pull_request.title }}"
        body = "${{ github.event.pull_request.body }}"
        for group in (f"{workflow}-{number}-{title}{sha}{body}", f"{workflow}-{number}-{title}-{sha}"):
            with self.subTest(group=group):
                self.assertEqual(group_expression_faults(group, "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_format_call_is_unsupported(self) -> None:
        """Refuse format even when its arguments render the same group as the supported spans."""
        refs = ", ".join((WORKFLOW_REF, GROUP_KEYS[0], f"{GROUP_KEYS[1]} || {RUN_ID}"))
        group = "${{ format('{0}-{1}-{2}', " + refs + ") }}"
        self.assertEqual(group_expression_faults(K, "ok.yml"), [])
        self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_job_concurrency_is_checked_for_every_declared_job(self) -> None:
        """Accept absent job concurrency and report each declared job key regardless of its group."""
        top = f"concurrency:\n  group: {K}\n"
        matching = f"    concurrency:\n      group: {K}\n"
        different = "    concurrency:\n      group: reuse\n      cancel-in-progress: true\n"
        reason = "job-level concurrency is not allowed; use the workflow-level group"
        self.assertEqual(group_faults(GOOD + top, "ok.yml"), [])
        self.assertEqual(group_faults(GOOD + matching + top, "bad.yml"), [f"bad.yml: jobs.analyze: {reason}"])
        self.assertEqual(group_faults(GOOD + "    concurrency: null\n" + top, "bad.yml"),
                         [f"bad.yml: jobs.analyze: {reason}"])
        text = GOOD + matching + "  other:\n" + different + top
        self.assertEqual(
            trigger_and_group_faults(text, ["main", "lts-*"], "bad.yml"),
            [f"bad.yml: jobs.analyze: {reason}", f"bad.yml: jobs.other: {reason}"],
        )

    def test_concurrency_scalar_shorthand_is_refused_at_both_levels(self) -> None:
        """Report scalar workflow concurrency and job-level concurrency with their distinct faults."""
        top = f"concurrency:\n  group: {K}\n"
        reason = "concurrency must be a mapping with a group key"
        self.assertEqual(group_faults(GOOD + top, "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency: {K}\n", "bad.yml"), [f"bad.yml: {reason}"])
        self.assertEqual(group_faults(f"{GOOD}    concurrency: {K}\n{top}", "bad.yml"),
                         ["bad.yml: jobs.analyze: job-level concurrency is not allowed; use the workflow-level group"])

    def test_group_operator_and_function_forms_are_refused(self) -> None:
        """Refuse operators and functions outside the supported fallback form."""
        number, sha = GROUP_KEYS
        for expression in (f"{number} || {sha}", f"{number} && {sha}", f"!{number}",
                           f"{number} == {sha}", f"{number} > {sha}", f"join({number}, {sha})"):
            with self.subTest(expression=expression):
                group = K.replace(f"{sha} || {RUN_ID}", expression)
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_run_id_fallback_is_accepted(self) -> None:
        """Accept folded groups, space-free operators, line breaks and uppercase paths."""
        live = ("concurrency:\n  group: >-\n"
                "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                "    github.event.pull_request.head.sha || github.run_id }}\n")
        self.assertEqual(group_faults(GOOD + live, "live.yml"), [])
        sha = GROUP_KEYS[1]
        for expression in (f"{sha}||github.run_id", f"{sha}\n||\tgithub.run_id", f"{sha} || GITHUB.RUN_ID"):
            with self.subTest(expression=expression):
                self.assertEqual(group_expression_faults(K.replace(f"{sha} || {RUN_ID}", expression), "ok.yml"), [])
        self.assertEqual(group_expression_faults(K.upper(), "ok.yml"), [])

    def test_group_run_id_fallback_refuses_other_operands_and_nesting(self) -> None:
        """Reject other operands, nesting, chaining, conjunction and whitespace inside either dotted path."""
        number, sha = GROUP_KEYS
        expressions = (
            f"{sha} || {number}", f"{sha} || github.run_number", f"{sha} || 'x'",
            f"github.run_id || {sha}", "github.run_id || GITHUB.RUN_ID",
            f"{number} || {sha} || github.run_id", f"({sha} || github.run_id)", f"{sha} && github.run_id",
            f"{sha} || github . run_id", f"{sha.replace('.', '. ', 1)} || github.run_id",
            f"{WORKFLOW_REF} || github.run_id",
        )
        for expression in expressions:
            with self.subTest(expression=expression):
                group = K.replace(f"{sha} || {RUN_ID}", expression)
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_run_id_fallback_is_allowed_only_in_the_last_span(self) -> None:
        """Require the run-ID fallback on the head SHA span alone."""
        template = ("${{ github.workflow }}-${{ github.event.pull_request.number }}-"
                    "${{ github.event.pull_request.head.sha || github.run_id }}")
        fault = [f"bad.yml: concurrency group must use {template}"]
        bare_sha = template.replace(" || github.run_id", "")
        self.assertEqual(group_expression_faults(template, "ok.yml"), [])
        self.assertEqual(group_expression_faults(bare_sha, "bad.yml"), fault)
        self.assertEqual(group_expression_faults(template.rsplit("-", 1)[1], "bad.yml"), fault)
        for ref in (WORKFLOW_REF, GROUP_KEYS[0]):
            with self.subTest(ref=ref):
                self.assertEqual(group_expression_faults(template.replace(ref, f"{ref} || {RUN_ID}"), "bad.yml"), fault)

    def test_group_bracket_index_is_refused(self) -> None:
        """Known limit: A valid bracket-index path receives no credit for the PR number."""
        group = K.replace("pull_request.number", "pull_request['number']")
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {group}\n", "index.yml"),
                         [f"index.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_unterminated_expression_or_literal_is_refused(self) -> None:
        """Refuse an unterminated expression or literal appended to the required spans."""
        for suffix, fault in (("-${{ github.workflow", "unterminated expression"),
                              ("-${{ 'unfinished", "unterminated string literal in expression")):
            with self.subTest(suffix=suffix):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}{suffix}\n", "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}: {fault}"])

    def test_double_quoted_strings_in_group_expressions_are_refused(self) -> None:
        """Distinguish a double-quoted expression string from YAML quoting and a quote inside a literal."""
        quoted = "bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"
        cases = (('${{ "github.event.pull_request.number" }}-${{ github.event.pull_request.head.sha }}', [quoted]),
                 ('${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}-${{ "x" }}',
                  [quoted]),
                 ("${{ 'it''s }} \"x\"' }}", [f"bad.yml: {GROUP_TEMPLATE_FAULT}"]),
                 (f'"{K}"', []))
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
        )
        for text, reason in cases:
            with self.subTest(text=text):
                self.assertIn(reason, "\n".join(trigger_faults(text, ["main"], "bad.yml")))
        self.assertEqual(trigger_faults(GOOD.replace("['main', 'lts-*']", "[main, false]"), ["main"], "bad.yml"),
                         ["bad.yml: branch filter entry False is not a string; quote it"])
        self.assertEqual(trigger_faults(GOOD.replace(TYPES, "    types: [opened, true]"), ["main"], "bad.yml"),
                         ["bad.yml: type filter entry True is not a string; quote it"])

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

    def test_matrix_requires_a_name_and_plain_jobs_keep_their_ids(self) -> None:
        """Refuse the bare ID for a matrix job and credit explicit matrix names and plain IDs."""
        source = ("jobs:\n  build: {runs-on: ubuntu-latest, strategy: {matrix: {version: [17, 21]}}, "
                  "steps: [{run: echo ok}]}\n")
        patterns, faults = _job_patterns_and_faults(load_unique_yaml(source), "matrix.yml")
        self.assertEqual(faults, ["matrix.yml: jobs.build: a matrix job needs an explicit name"])
        self.assertEqual(patterns, [])
        named = source.replace("{runs-on:", "{name: 'Build ${{ matrix.version }}', runs-on:", 1)
        patterns, faults = _job_patterns_and_faults(load_unique_yaml(named), "matrix.yml")
        self.assertEqual(faults, [])
        for context, expected in (("Build 17", True), ("Build 21", True), ("Build 22", False), ("build", False)):
            with self.subTest(context=context):
                self.assertEqual(any(pattern.fullmatch(context) for pattern in patterns), expected)
        plain = source.replace("strategy: {matrix: {version: [17, 21]}}", "strategy: {fail-fast: false}")
        patterns, faults = _job_patterns_and_faults(load_unique_yaml(plain), "plain.yml")
        self.assertEqual(faults, [])
        self.assertTrue(any(pattern.fullmatch("build") for pattern in patterns))
        mixed = source + "  plain: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}\n"
        patterns, faults = _job_patterns_and_faults(load_unique_yaml(mixed), "matrix.yml")
        self.assertEqual(faults, ["matrix.yml: jobs.build: a matrix job needs an explicit name"])
        self.assertTrue(any(pattern.fullmatch("plain") for pattern in patterns))
        self.assertFalse(any(pattern.fullmatch("build") for pattern in patterns))
        empty_matrix = source.replace("{version: [17, 21]}", "null")
        self.assertEqual(_job_patterns_and_faults(load_unique_yaml(empty_matrix), "matrix.yml"),
                         ([], ["matrix.yml: jobs.build: strategy.matrix must be a mapping to inspect it"]))

    def test_job_shape_refuses_expression_or_non_mapping_strategy(self) -> None:
        """An uninspectable strategy supplies neither a job ID nor a job name for credit."""
        expression = '${{ fromJSON(\'{"matrix":{"v":[1,2]}}\') }}'
        for value in (expression, "null", "[]"):
            for name in ("", "    name: Build\n"):
                with self.subTest(value=value, name=name):
                    source = f"jobs:\n  build:\n{name}    strategy: {value}\n"
                    self.assertEqual(_job_patterns_and_faults(load_unique_yaml(source), "shape.yml"),
                                     ([], ["shape.yml: jobs.build: strategy must be a mapping to inspect it"]))

    def test_job_shape_refuses_expression_or_non_mapping_matrix(self) -> None:
        """Matrix shape is checked before name rendering or the unnamed-matrix rule."""
        for value in ("${{ fromJSON(needs.make.outputs.matrix) }}", "null", "[]"):
            for name in ("", "    name: Build\n"):
                with self.subTest(value=value, name=name):
                    source = f"jobs:\n  build:\n{name}    strategy:\n      matrix: {value}\n"
                    self.assertEqual(_job_patterns_and_faults(load_unique_yaml(source), "shape.yml"),
                                     ([], ["shape.yml: jobs.build: strategy.matrix must be a mapping to inspect it"]))

    def test_job_shape_refuses_named_and_unnamed_reusable_calls(self) -> None:
        """Any job-level uses key blocks credit, including an explicit null."""
        for uses in ("./.github/workflows/lint.yml", "null"):
            for name in ("", "name: REUSE lint, "):
                with self.subTest(uses=uses, name=name):
                    source = f"jobs: {{reuse: {{{name}uses: {uses}}}}}"
                    reason = ("shape.yml: jobs.reuse: a reusable workflow's published name includes the called job, "
                              "which this check cannot resolve")
                    self.assertEqual(_job_patterns_and_faults(load_unique_yaml(source), "shape.yml"), ([], [reason]))

    def test_job_shape_refuses_non_string_names_and_accepts_quoted_names(self) -> None:
        """Reject number, boolean, collection and null names and credit the same quoted text."""
        for value in ("42", "true", "[a]", "null"):
            with self.subTest(value=value):
                source = f"jobs: {{build: {{name: {value}, runs-on: x}}}}"
                self.assertEqual(_job_patterns_and_faults(load_unique_yaml(source), "shape.yml"),
                                 ([], ["shape.yml: jobs.build: name must be a string. Quote it"]))
                quoted = source.replace(f"name: {value}", f"name: {value!r}")
                patterns, faults = _job_patterns_and_faults(load_unique_yaml(quoted), "shape.yml")
                self.assertEqual(faults, [])
                self.assertEqual(len(patterns), 1)
                self.assertIsNotNone(patterns[0].fullmatch(value))

    def test_job_shape_refuses_non_string_ids_and_non_mapping_jobs(self) -> None:
        """Report malformed jobs individually and still credit a sibling with no name or strategy."""
        source = "jobs: {42: {name: Build}, broken: [x], plain: {runs-on: x}}"
        patterns, faults = _job_patterns_and_faults(load_unique_yaml(source), "shape.yml")
        self.assertEqual(faults, ["shape.yml: jobs.42: job ID must be a string", "shape.yml: jobs.broken: job must be a mapping"])
        self.assertEqual(len(patterns), 1)
        self.assertIsNotNone(patterns[0].fullmatch("plain"))

    def test_job_names_credit_only_declared_matrix_values(self) -> None:
        """Refuse an undeclared value even if another literal matrix row exists."""
        text = GOOD.replace(", {language: python}", "")
        patterns = job_patterns(load_unique_yaml(text))
        self.assertTrue(any(pattern.fullmatch("CodeQL (actions)") for pattern in patterns))
        self.assertFalse(any(pattern.fullmatch("CodeQL (python)") for pattern in patterns))

    def test_job_name_reports_missing_matrix_key(self) -> None:
        """Require referenced keys in every rendered row, allowing an explicit empty suffix."""
        source = GOOD.replace("matrix.language }}", "matrix.language }}${{ matrix.suffix }}")
        reason = "job analyze: the job name names a matrix key the job matrix does not declare: suffix"
        for text in (source, source.replace("language: python", "language: python, suffix: ''")):
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as raised:
                    job_patterns(load_unique_yaml(text))
                self.assertEqual(str(raised.exception), reason)
        document = load_unique_yaml(source.replace("language: ", "suffix: '', language: "))
        self.assertTrue(any(pattern.fullmatch("CodeQL (python)") for pattern in job_patterns(document)))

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
        """Credit a decoded job name and an unnamed ID, refusing the IDs of jobs with a name key."""
        text = '"jobs": {"build": {"name": "Build\\x20code"}, plain: {}, invalid: {name: 42}, empty: {name: null}}\n'
        patterns = job_patterns(load_unique_yaml(text))
        for name in ("Build code", "plain"):
            self.assertTrue(any(pattern.fullmatch(name) for pattern in patterns), name)
        for name in ("build", "invalid", "empty"):
            self.assertFalse(any(pattern.fullmatch(name) for pattern in patterns), name)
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
        for expression in ("format('}}{0}', matrix.language)", "github.event_name"):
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
                    with self.assertRaises(YAMLError) as raised:
                        load_unique_yaml(text)
                    self.assertEqual(str(raised.exception).splitlines()[0], reason)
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
                with self.assertRaises(YAMLError) as raised:
                    load_unique_yaml(f"v: !!bool {value}")
                self.assertEqual(str(raised.exception).splitlines()[0], f"invalid YAML 1.2 boolean {value!r}")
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
        with self.assertRaises(ValueError) as raised:
            ruleset_targets({"conditions": {"ref_name": {"include": ["refs/heads/main\n"]}}, "rules": rules})
        self.assertEqual(str(raised.exception), "ruleset include 'refs/heads/main\\n' is not a refs/heads/<branch> pattern")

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
        """Accept a YAML comment and refuse literal comment markers, quoted prefixes and duplicate groups."""
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: >- # note\n    {K}\n", "ok.yml"), [])
        for content in (f">-\n    # {K}", f"x # {K}", f"'it''s {K}'"):
            with self.subTest(content=content):
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {content}\n", "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        self.assertEqual(
            group_faults(f"{GOOD}concurrency:\n  group: {K}\n  group: x\n", "bad.yml"),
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
        """Refuse invalid YAML controls and broken lines, refuse literal prefixes, and accept CRLF."""
        for bad in ("\x01", "\x07", "\v", "\r", "\x85", "\u2028", "\u2029"):
            with self.subTest(code=f"U+{ord(bad):04X}"):
                faults = group_faults(f"{GOOD}concurrency:\n  group: {K}{bad}z\n", "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith("bad.yml: invalid YAML"), faults)
        bom = f"{GOOD}concurrency:\n  group: z\ufeff{K}\n"
        self.assertEqual(load_unique_yaml(bom)["concurrency"]["group"], f"z\ufeff{K}")
        self.assertEqual(group_faults(bom, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        emoji = f"{GOOD}concurrency:\n  group: '\U0001f600\t{K}'\n"
        self.assertEqual(group_faults(emoji, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        crlf = (f"{GOOD}concurrency:\n  group: '{K}'\n").replace("\n", "\r\n")
        self.assertEqual(group_faults(crlf, "ok.yml"), [])

    def test_folded_group_blank_indented_and_chomped_lines(self) -> None:
        """Check decoded whitespace around folded groups and quotes inside their expressions."""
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
                expected = [] if decoded == K else [f"test.yml: {GROUP_TEMPLATE_FAULT}"]
                self.assertEqual(group_faults(text, "test.yml"), expected)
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


if __name__ == "__main__":
    unittest.main()

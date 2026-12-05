# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check required trigger coverage and workflow concurrency after actionlint.

`required_workflow_faults` stages the supplied workflow texts in a temporary
.github/workflows directory and runs the digest-pinned actionlint binary from
PATH once on each nonempty set. Actionlint checks workflow syntax, structure,
runner labels and expressions. It uses the repository runner-label configuration, with
shellcheck and pyflakes disabled. The staged tree contains the supplied workflow
texts and an empty `.git` marker so actionlint resolves local reusable calls
against that tree. A workflow with any actionlint finding cannot contribute a
required context.

The Python policy reads the live texts within a byte limit and deadline.
It uses the shared YAML loader with a line limit.
The loader resolves plain `on` as a string and refuses duplicate mapping
keys and merge keys. The standalone trigger and group helpers use the same
loader and their respective policies. Required-context holders must cover the
ruleset branches and required pull_request event types, including edits and
leaving draft.
Trigger coverage treats scalar filters as one-item lists. Branch coverage
recognizes exact patterns, a slash-free star and a double star. Filter
entries must decode as strings. The loader can reject ambiguous plain
scalars before that check.

Workflow concurrency is required. The group policy reads scalar declarations
and mappings and requires the template below after YAML decoding.
${{ github.workflow }}-${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha || github.run_id }}
Context paths are compared case-insensitively, with whitespace ignored at
span edges and around `||`. Job-level concurrency is prohibited. Effective
workflow names are literal strings or, when absent, repository-relative
paths. Compare names with casefold and report every colliding pair.

Required context names match the complete decoded job name after rendering.
Job IDs must decode as strings and match `[A-Za-z_][A-Za-z0-9_-]*` in full.
Only unnamed non-matrix jobs fall back to their IDs. Reusable calls earn no
credit. Matrix jobs need explicit names and a supported literal matrix.
The name renderer supports axes and include rows with string keys and literal
scalars with finite numbers. Each matrix supports at most 256 axis
combinations, include entries and resolved rows, with dynamic values and
exclusions outside the rendering policy.
Name expressions must be `${{ matrix.<key> }}` for a key present in every row.
Each rendered name is at most 4096 characters, measured before it is built.
An unrenderable job earns no credit. Supported siblings remain eligible
when the workflow passes the allow-list below.

A workflow with a matching eligible job and valid workflow name and group
must pass a closed key schema on the strictly decoded document, even when
actionlint reports a finding. If strict decoding fails, source inspection
can identify a candidate and report explicit tags. Other strict YAML faults
are reported for lint-clean workflows. The group collision check also
registers strictly decoded names and string groups from workflows with
actionlint findings.

The root allows string `name` and mappings `on`, `permissions`,
`concurrency` and `jobs`. The `on` mapping allows `pull_request` with
string sequences `branches` and `types`, `push` with a string sequence
`branches`, null or mapped `merge_group` with a string sequence `types`,
and `schedule` as a sequence of mappings with string `cron`.
Workflow and job permissions allow string `contents` and `security-events`.
Concurrency allows string `group` and `cancel-in-progress`.
Jobs use identifier keys. A job allows string `name` and `runs-on`,
mapped `permissions` and `strategy`, sequenced `steps` and integer
`timeout-minutes`. Only `runs-on` and `steps` are required by the schema.
Strategy allows boolean `fail-fast` and mapped `matrix`, which allows
only the `include` sequence. Its rows allow string `language` and
`build-mode`. A step allows string `name`, `if`, `shell`, `run` and
`uses`, and mappings `with` and `env`. Step inputs allow string
`build-mode`, `category` and `languages`, integer `fetch-depth` and
boolean `persist-credentials`. Step environment keys allow string
`ARCHIVE_SHA256`, `FAE_REQUIRE_GITLEAKS`, `MESSAGE` and `TITLE`.

The schema compares decoded types exactly. Its diagnostics are
`key is outside the required-workflow allow-list`,
`<actual> is outside the required-workflow allow-list; the schema lists <expected>`
and `required key <name> is missing`. Each includes a file, source line
and path. Paths use dots for identifier key spellings, bracketed Python
string reprs for other key spellings, brackets for sequence indices and
`$` for the root. Key faults use the key's line, and type, missing-key
and value faults use the value's line. Adding a key is a reviewed schema
change with tests.

A runner label must fully match `[A-Za-z0-9][A-Za-z0-9._-]*`.
A step `uses` must be `owner/repo[/path]@sha`. The owner fully matches
`[A-Za-z0-9][A-Za-z0-9-]*`. The repository and each slash-delimited path
component fully match `[A-Za-z0-9_.-]+`, excluding `.` and `..`. The entire
reference must also fully match `PINNED` from `test_workflow_pins`, including
a 40-character lowercase hexadecimal commit SHA.
Matrices must follow the literal limits above. Explicit YAML tags, including
`!`, are refused using parser events and source marks. A schema or explicit-tag
fault removes the entire workflow's required credit.
"""

from __future__ import annotations

import ast
import itertools
import json
import math
import pathlib
import re
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator
from functools import partial
from typing import NamedTuple
from unittest import mock

try:
    from actionlint_gate import lint_workflows
    from bounded_read import read_text_within
    from unique_yaml import (MAX_DEPTH, MAX_NODES, DuplicateKeyError, YamlSource, YAMLError,
                             construct_strict_yaml, load_unique_yaml, render_decoded_key, yaml)
except ModuleNotFoundError:  # pragma: no cover
    from tests.actionlint_gate import lint_workflows  # type: ignore[no-redef]
    from tests.bounded_read import read_text_within  # type: ignore[no-redef]
    from tests.unique_yaml import (  # type: ignore[no-redef]
        MAX_DEPTH, MAX_NODES, DuplicateKeyError, YamlSource, YAMLError, construct_strict_yaml, load_unique_yaml,
        render_decoded_key, yaml,
    )

try:
    from test_workflow_pins import MAX_FILES, MAX_LINES, PINNED, ROOT, WORKFLOWS, workflow_files
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_workflow_pins import (  # type: ignore[no-redef]
        MAX_FILES, MAX_LINES, PINNED, ROOT, WORKFLOWS, workflow_files,
    )

RULESET = ROOT / ".github" / "rulesets" / "main.json"
ACTIONLINT_CONFIG = ROOT / ".github" / "actionlint.yaml"
INCLUDE = re.compile(r"refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)")
GROUP_KEYS = ("github.event.pull_request.number", "github.event.pull_request.head.sha")
WORKFLOW_REF = "github.workflow"
RUN_ID = "github.run_id"
GROUP_TEMPLATE = "${{ " + " }}-${{ ".join((WORKFLOW_REF, GROUP_KEYS[0], f"{GROUP_KEYS[1]} || {RUN_ID}")) + " }}"
GROUP_TEMPLATE_FAULT = f"concurrency group must use {GROUP_TEMPLATE}"
IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_-]*"
JOB_ID = re.compile(IDENTIFIER)
MATRIX_REF = re.compile(rf"matrix\.({IDENTIFIER})", re.IGNORECASE | re.ASCII)
RUNNER_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
ACTION_OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
ACTION_COMPONENT = re.compile(r"[A-Za-z0-9_.-]+")
OUTSIDE_ALLOW_LIST = "outside the required-workflow allow-list"
# The root of a YAML path in diagnostics. The regex anchor lint reads literals only,
# so the dollar sign is built at runtime (tests/test_regex_anchor_lint.py, DOLLAR).
ROOT_PATH = chr(0x24)
MAX_MATRIX_JOBS = 256
MAX_RENDERED_NAME_CHARS = 4096
REQUIRED_TYPES = ("opened", "synchronize", "reopened", "ready_for_review", "edited")
UNTYPED = "pull_request lists no types; the default types miss ready_for_review, edited"
MAX_RULES = 64
READ_DEADLINE_S = 10.0
MAX_WORKFLOW_BYTES = 1024 * 1024
_TYPE_NAMES = {dict: "mapping", list: "sequence", str: "string", int: "integer",
               float: "float", bool: "boolean", type(None): "null"}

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


def _literal_matrix_key(key: object) -> str:
    """Normalize a matrix key that the shared loader decodes as a string."""
    if not isinstance(key, str):
        raise ValueError("matrix keys must decode as strings to render the job name")
    return key.lower()


def _matrix_inputs(matrix: dict) -> tuple[dict, list[dict]]:
    """Collect literal axes and include rows, refusing exclusions and dynamic values."""
    axes = {}
    includes = []
    for key, items in matrix.items():
        key = _literal_matrix_key(key)
        if key == "exclude" or not isinstance(items, list):
            raise ValueError("matrix must use literal lists and no exclusions")
        if key == "include":
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError("matrix include rows must be literal mappings")
                includes.append({_literal_matrix_key(key): _matrix_scalar(value) for key, value in item.items()})
        else:
            axes[key] = [_matrix_scalar(value) for value in items]
    return axes, includes


def _matrix_rows(matrix: object) -> list[dict]:
    """Return at most 256 literal rows, applying each include against the original axes."""
    if not isinstance(matrix, dict):
        raise ValueError("matrix must be a literal mapping to render its job name")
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
    """Compile literal job names or names rendered from supported matrix rows.

    A rendered row longer than MAX_RENDERED_NAME_CHARS raises ValueError before
    its candidate is built; literal names without expressions are not rendered.
    """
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
    fixed = sum(map(len, literals)) + len(name) - offset
    candidates = set()
    for row in rows:
        values = [_matrix_display(row[key][1]) for key in keys]
        if fixed + sum(map(len, values)) > MAX_RENDERED_NAME_CHARS:
            raise ValueError(f"rendered job name exceeds {MAX_RENDERED_NAME_CHARS} characters")
        candidates.add("".join(literal + value for literal, value in zip(literals, values, strict=True)) + name[offset:])
    return re.compile(r"\A(?:" + "|".join(re.escape(candidate) for candidate in sorted(candidates)) + r")\Z")


def _job_location(workflow: str, job_id: object) -> str:
    """Name a job in a diagnostic, quoting empty IDs and escaping nonprintable IDs."""
    label = job_id if isinstance(job_id, str) and job_id and job_id.isprintable() else render_decoded_key(job_id)
    return f"{workflow}: jobs.{label}"


def _job_concurrency_fault(workflow: str, job_id: str) -> str:
    """Name the job that declares its own concurrency."""
    return f"{_job_location(workflow, job_id)}: job-level concurrency is not allowed; use the workflow-level group"


def _job_pattern_or_fault(workflow: str, job_id: object, job: dict) -> re.Pattern[str] | str | None:
    """Validate the decoded job ID before checking policy or rendering its check name."""
    if not isinstance(job_id, str):
        return f"{_job_location(workflow, job_id)}: job ID is not a string; quote it"
    if JOB_ID.fullmatch(job_id) is None:
        return f"{_job_location(workflow, job_id)}: job ID must match {IDENTIFIER}"
    if "concurrency" in job:
        return _job_concurrency_fault(workflow, job_id)
    if "uses" in job:
        return None
    strategy = job.get("strategy", {})
    if not isinstance(strategy, dict):
        return None  # Actionlint reports a malformed strategy.
    try:
        matrix = strategy.get("matrix")
        if "matrix" in strategy and not isinstance(matrix, dict):
            raise ValueError("matrix must be a literal mapping to render its job name")
        if "name" not in job:
            if matrix is not None:
                raise ValueError("a matrix job needs an explicit name")
            return name_pattern(job_id, [])
        if not isinstance(job["name"], str):
            raise ValueError("name must be a string to render it; quote it")
        return name_pattern(job["name"], _matrix_rows(matrix) if matrix is not None else [])
    except (ValueError, OverflowError) as error:
        return f"{_job_location(workflow, job_id)}: {error}"


def _job_patterns_and_faults(document: object, name: str = "<workflow>") -> tuple[list[re.Pattern[str]], list[str]]:
    """Return patterns from eligible jobs and the first diagnostic for each unrenderable job."""
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict):
        return [], []
    patterns = []
    faults = []
    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            continue  # Actionlint reports a malformed job.
        result = _job_pattern_or_fault(name, job_id, job)
        if isinstance(result, str):
            faults.append(result)
        elif result is not None:
            patterns.append(result)
    return patterns, faults


def job_patterns(document: object) -> list[re.Pattern[str]]:
    """Match supported names and unnamed non-matrix job IDs."""
    patterns, _ = _job_patterns_and_faults(document)
    return patterns


def _workflow_yaml(load: Callable[[], object], name: str) -> tuple[object, list[str]]:
    """Return the decoded document or a named YAML diagnostic."""
    try:
        return load(), []
    except DuplicateKeyError as error:
        return None, [f"{name}: {WORKFLOW_LAYOUT}: {error.problem}"]
    except RecursionError:
        return None, [f"{name}: invalid YAML: nesting exceeds the parser limit"]
    except (YAMLError, ValueError, LookupError, AttributeError, OverflowError) as error:
        # PyYAML's scalar constructors can raise built-in exceptions for invalid explicit tags.
        reason = getattr(error, "problem", None) or str(error)
        return None, [f"{name}: invalid YAML: {reason}"]


def _parse_workflow(text: str, name: str, source: YamlSource | None = None) -> tuple[object, list[str]]:
    """Parse workflow text within the line limit and optionally retain its source marks."""
    line_count = len(text.splitlines())
    if line_count > MAX_LINES:
        return None, [f"{name}: {line_count} lines, more than the bound of {MAX_LINES}"]
    load = partial(load_unique_yaml, text) if source is None else partial(load_unique_yaml, text, source=source)
    return _workflow_yaml(load, name)


def _uncovered_branches(branches: list[str], patterns: set[str]) -> list[str]:
    """Return branches missed by exact patterns, a slash-free star, or a double star."""
    if "**" in patterns:
        return []
    return [branch for branch in branches if branch not in patterns and not ("*" in patterns and "/" not in branch)]


def _filter_faults(key: object, items: object, branches: list[str], name: str) -> list[str]:
    """Require string entries and check coverage of all required branches or event types."""
    if key not in ("branches", "types"):
        return [f"{name}: pull_request filter {render_decoded_key(key)} may skip pull requests to ruleset branches"]
    if isinstance(items, (str, int, float)):
        items = [items]
    if not isinstance(items, list):
        return [f"{name}: pull_request {key} must be a string or a list of strings"]
    label = "branch" if key == "branches" else "type"
    faults = [f"{name}: {label} filter entry {render_decoded_key(item)} is not a string; quote it"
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
    """Check the group template in scalar or mapping concurrency."""
    if isinstance(concurrency, str):
        return group_expression_faults(concurrency, name)
    if not isinstance(concurrency, dict):
        return [f"{name}: concurrency must be a group string or a mapping with a group key"]
    if "group" not in concurrency:
        return [f"{name}: missing concurrency group"]
    group = concurrency["group"]
    if not isinstance(group, str):
        return [f"{name}: concurrency group is not a string"]
    return group_expression_faults(group, name)


def _top_level_group_faults(document: dict, name: str) -> list[str]:
    """Require a concurrency declaration and validate it."""
    if "concurrency" not in document:
        return [f"{name}: missing top-level concurrency"]
    return _concurrency_faults(document["concurrency"], name)


def _group_faults(document: object, name: str) -> list[str]:
    """Require workflow concurrency and refuse a concurrency key on any job."""
    if not isinstance(document, dict):
        return [f"{name}: missing top-level concurrency"]
    faults = _top_level_group_faults(document, name)
    jobs = document.get("jobs")
    if isinstance(jobs, dict):
        for job_id, job in jobs.items():
            if isinstance(job, dict) and "concurrency" in job:
                faults.append(_job_concurrency_fault(name, job_id))
    return faults


def group_faults(text: str, name: str) -> list[str]:
    """Return a YAML parsing fault or the workflow's concurrency faults."""
    document, faults = _parse_workflow(text, name)
    return faults or _group_faults(document, name)


def trigger_and_group_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Load one YAML document and report either a parse fault or the trigger and group faults."""
    document, faults = _parse_workflow(text, name)
    return faults or (_trigger_faults(document, branches, name) + _group_faults(document, name))


def _workflow_group_policy(document: dict, filename: str) -> tuple[list[str], str | None]:
    """Check workflow concurrency and derive its casefolded group owner."""
    fallback = (WORKFLOWS.relative_to(ROOT) / filename).as_posix()
    name = document.get("name", fallback)
    faults = _top_level_group_faults(document, filename)
    if not isinstance(name, str) or "${{" in name:
        return [f"{filename}: workflow name must be a string without expressions", *faults], None
    concurrency = document.get("concurrency")
    group = concurrency.get("group") if isinstance(concurrency, dict) else concurrency
    return faults, name.casefold() if isinstance(group, str) else None


def _staged_workflow_findings(workflows: dict[str, str]) -> dict[str, list[str]]:
    """Lint workflow texts in one temporary project with the live runner-label config."""
    with tempfile.TemporaryDirectory() as directory:
        root = pathlib.Path(directory)
        (root / ".git").mkdir()
        folder = root / ".github" / "workflows"
        folder.mkdir(parents=True)
        files = []
        for filename, text in sorted(workflows.items()):
            path = folder / filename
            if (path.name != filename or filename in ("", ".", "..")
                    or any(character in filename for character in "\\:\0") or path.exists()):
                raise ValueError(f"{filename!r}: expected a unique workflow basename")
            path.write_text(text, encoding="utf-8", newline="")
            files.append(path)
        return lint_workflows(folder, files, ACTIONLINT_CONFIG)


_SourcePath = tuple["yaml.ScalarNode | int", ...]


def _source_nodes(source: YamlSource) -> Iterator[tuple[_SourcePath, yaml.ScalarNode | None, yaml.Node]]:
    """Walk nodes in source order within the loader's parse-event bound."""
    if source.root is None:
        return
    pending = [((), None, source.root)]
    for _ in range(source.node_count):
        if not pending:
            break
        path, key, node = pending.pop()
        yield path, key, node
        if isinstance(node, yaml.MappingNode):
            pending.extend(((*path, k), k, value) for k, value in reversed(node.value))
        elif isinstance(node, yaml.SequenceNode):
            pending.extend(((*path, i), None, node.value[i]) for i in reversed(range(len(node.value))))


def _source_location(path: _SourcePath) -> str:
    """Render marked scalar key spellings and sequence indices as a path."""
    location = []
    for part in path:
        if isinstance(part, int):
            location.append(f"[{part}]")
        else:
            spelling = part.value
            location.append(f".{spelling}" if JOB_ID.fullmatch(spelling) else f"[{spelling!r}]")
    return "".join(location).removeprefix(".") or ROOT_PATH


def _shape_fault(filename: str, path: _SourcePath, node: yaml.Node, reason: str) -> str:
    """Format the YAML path and marked source line of a refused shape."""
    return f"{filename}:{node.start_mark.line + 1}: {_source_location(path)}: {reason}"


def _is_pinned_remote_action(value: str) -> bool:
    """Check the remote-reference grammar before checking the shared SHA pin pattern."""
    reference, _, _ = value.partition("@")
    owner, *components = reference.split("/")
    return (ACTION_OWNER.fullmatch(owner) is not None and bool(components)
            and all(part not in (".", "..") and ACTION_COMPONENT.fullmatch(part) for part in components)
            and PINNED.fullmatch(value) is not None)


def _runner_value_fault(value: str) -> str | None:
    """Require a literal label after the schema has checked the string type."""
    if RUNNER_LABEL.fullmatch(value) is None:
        return "only a literal runner label is in the required-workflow allow-list"
    return None


def _action_value_fault(value: str) -> str | None:
    """Require a remote, SHA-pinned action after the string type check."""
    if not _is_pinned_remote_action(value):
        return "only remote actions are in the required-workflow allow-list"
    return None


def _matrix_value_fault(value: dict) -> str | None:
    """Retain the literal rendering limits, including for nonmatching sibling jobs."""
    try:
        _matrix_rows(value)
    except (ValueError, OverflowError) as error:
        return f"matrix is {OUTSIDE_ALLOW_LIST} ({error})"
    return None


class _Schema(NamedTuple):
    """Declare decoded types, child keys or items, required keys and an optional value check."""

    types: tuple[type, ...]
    keys: dict[str, _Schema] | None = None
    item: _Schema | None = None
    required: tuple[str, ...] = ()
    job: _Schema | None = None
    check: Callable[[object], str | None] | None = None


_STRING = _Schema((str,))
_STRINGS = _Schema((list,), item=_STRING)
_PERMISSIONS = _Schema((dict,), keys={"contents": _STRING, "security-events": _STRING})
REQUIRED_WORKFLOW_SCHEMA = _Schema((dict,), keys={
    "name": _STRING,
    "on": _Schema((dict,), keys={
        "pull_request": _Schema((dict,), keys={"branches": _STRINGS, "types": _STRINGS}),
        "push": _Schema((dict,), keys={"branches": _STRINGS}),
        "merge_group": _Schema((type(None), dict), keys={"types": _STRINGS}),
        "schedule": _Schema((list,), item=_Schema((dict,), keys={"cron": _STRING})),
    }),
    "permissions": _PERMISSIONS,
    "concurrency": _Schema((dict,), keys={"group": _STRING, "cancel-in-progress": _STRING}),
    "jobs": _Schema((dict,), job=_Schema((dict,), required=("runs-on", "steps"), keys={
        "name": _STRING,
        "permissions": _PERMISSIONS,
        "runs-on": _Schema((str,), check=_runner_value_fault),
        "steps": _Schema((list,), item=_Schema((dict,), keys={
            "name": _STRING,
            "if": _STRING,
            "shell": _STRING,
            "run": _STRING,
            "uses": _Schema((str,), check=_action_value_fault),
            "with": _Schema((dict,), keys={
                "build-mode": _STRING, "category": _STRING, "fetch-depth": _Schema((int,)),
                "languages": _STRING, "persist-credentials": _Schema((bool,)),
            }),
            "env": _Schema((dict,), keys={
                "ARCHIVE_SHA256": _STRING, "FAE_REQUIRE_GITLEAKS": _STRING, "MESSAGE": _STRING, "TITLE": _STRING,
            }),
        })),
        "strategy": _Schema((dict,), keys={
            "fail-fast": _Schema((bool,)),
            "matrix": _Schema((dict,), check=_matrix_value_fault, keys={
                "include": _Schema((list,), item=_Schema((dict,), keys={"language": _STRING, "build-mode": _STRING})),
            }),
        }),
        "timeout-minutes": _Schema((int,)),
    })),
})


def _child_schema(parent: _Schema, key: object) -> _Schema | None:
    """Find a listed mapping key or accept a string job ID that fully matches the identifier."""
    if type(key) is not str:
        return None
    if parent.job is not None and JOB_ID.fullmatch(key):
        return parent.job
    return parent.keys.get(key) if parent.keys is not None else None


def _schema_value_faults(schema: _Schema, value: object) -> Iterator[str]:
    """Report missing keys and the value-rule fault for a value of an accepted type."""
    for name in schema.required:
        if name not in value:
            yield f"required key {name} is missing"
    if schema.check is not None and (fault := schema.check(value)) is not None:
        yield fault


def _walk_schema(
    document: dict | None, source: YamlSource, filename: str,
) -> list[str]:
    """Check decoded values in source order and report explicit tags even below rejected keys."""
    faults = []
    accepted = {}
    for path, key, node in _source_nodes(source):
        for tagged_node in (key, node):
            if tagged_node in source.tags:
                faults.append(_shape_fault(filename, path, tagged_node, f"explicit YAML tags are {OUTSIDE_ALLOW_LIST}"))
        if document is None:
            continue
        if not path:
            schema, value = REQUIRED_WORKFLOW_SCHEMA, document
        elif path[:-1] in accepted:
            parent_schema, parent = accepted[path[:-1]]
            index = source.keys[key] if key is not None else path[-1]
            schema = parent_schema.item if key is None else _child_schema(parent_schema, index)
            if schema is None:
                faults.append(_shape_fault(filename, path, key, f"key is {OUTSIDE_ALLOW_LIST}"))
                continue
            value = parent[index]
        else:
            continue
        actual = type(value)
        if not any(actual is kind for kind in schema.types):
            expected = " or ".join(_TYPE_NAMES[kind] for kind in schema.types)
            faults.append(_shape_fault(
                filename, path, node, f"{_TYPE_NAMES[actual]} is {OUTSIDE_ALLOW_LIST}; the schema lists {expected}",
            ))
            continue
        for reason in _schema_value_faults(schema, value):
            faults.append(_shape_fault(filename, path, node, reason))
        accepted[path] = schema, value
    return faults


def _add_group_owner(owners: dict[str, list[str]], name: str, filename: str, faults: list[str]) -> None:
    """Report all existing owners of the group before registering this workflow."""
    existing = owners.setdefault(name, [])
    for other in existing:
        faults.append(f"{other} and {filename}: concurrency groups collide for github.workflow {name!r}")
    existing.append(filename)


def _workflow_match(
    document: object, source: YamlSource, filename: str, contexts: list[str], *, strict: bool
) -> tuple[str | None, set[str], list[str], list[str], list[str]]:
    """Return the group owner, matching contexts and the workflow, job and shape faults."""
    if not isinstance(document, dict):
        return None, set(), [], [], []  # Actionlint reports a malformed workflow root.
    workflow_faults, group_name = _workflow_group_policy(document, filename)
    patterns, job_faults = _job_patterns_and_faults(document, filename)
    found = set() if workflow_faults else {
        context for context in contexts if any(pattern.fullmatch(context) for pattern in patterns)
    }
    shape_faults = _walk_schema(document if strict else None, source, filename) if found else []
    return group_name if strict else None, found, workflow_faults, job_faults, shape_faults


def _inspect_workflow(
    text: str, filename: str, contexts: list[str]
) -> tuple[object, list[str], str | None, set[str], list[str], list[str], list[str]]:
    """Prefer strict candidacy and retain source shape diagnostics when strict decoding fails."""
    source = YamlSource()
    document, parse_faults = _parse_workflow(text, filename, source)
    strict_needed = source.strict_tag_error is not None or (source.root is not None and bool(source.tags))
    strict_faults = []
    if strict_needed:
        strict_document, strict_faults = _workflow_yaml(partial(construct_strict_yaml, source), filename)
        if not strict_faults:
            document, parse_faults = strict_document, []
    match = _workflow_match(document, source, filename, contexts, strict=not strict_faults)
    if strict_faults and not match[-1]:
        return None, strict_faults, None, set(), [], [], []
    return document, parse_faults, *match


def required_workflow_faults(workflows: dict[str, str], branches: list[str], contexts: list[str]) -> list[str]:
    """Lint all workflows, refuse unsupported candidates and check coverage and group collisions."""
    if len(workflows) > MAX_FILES:
        raise ValueError(f"{len(workflows)} workflow files, more than the bound of {MAX_FILES}")
    findings = _staged_workflow_findings(workflows)
    held: set[str] = set()
    faults: list[str] = []
    group_owners: dict[str, list[str]] = {}
    for filename, text in sorted(workflows.items()):
        lint_faults = findings.get(filename, [])
        faults.extend(lint_faults)
        document, parse_faults, group_name, found, workflow_faults, job_faults, shape_faults = _inspect_workflow(
            text, filename, contexts,
        )
        if not lint_faults:
            faults.extend(parse_faults)
            faults.extend(workflow_faults)
        if group_name is not None:
            _add_group_owner(group_owners, group_name, filename, faults)
        if lint_faults:
            faults.extend(shape_faults)
            continue
        faults.extend(job_faults)
        faults.extend(shape_faults)
        if found:
            faults.extend(_trigger_faults(document, branches, filename))
            if not shape_faults:
                held.update(found)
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
    runs-on: ubuntu-latest
    steps: [{run: echo ok}]
    strategy:
      matrix:
        include: [{language: actions}, {language: python}]
"""

FIXTURE_JOB = {"runs-on": "ubuntu-latest", "steps": [{"run": "echo ok"}]}
REQUIRED_PR = f"""on:
  pull_request:
{TYPES}
concurrency:
  group: '{K}'
jobs:
"""
REUSE_FIXTURE = "name: REUSE\n" + REQUIRED_PR + """  reuse:
    name: REUSE lint
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: echo ok
"""
SECRETS_FIXTURE = "name: Secret scan\n" + REQUIRED_PR + f"""  secrets:
    name: Secret scan
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{'a' * 40}
        with:
          fetch-depth: 0
          persist-credentials: false
"""


def _workflow_source(**fields: object) -> str:
    """Encode a workflow fixture with valid triggers and group unless explicitly overridden."""
    baseline = {
        "on": {"pull_request": {"types": list(REQUIRED_TYPES)}},
        "concurrency": {"group": K},
        "jobs": {"build": FIXTURE_JOB},
    }
    return json.dumps(baseline | fields)


def _replace_workflow_name(text: str, original: str, replacement: str) -> str:
    """Replace the workflow name scalar at the decoded YAML node's source offsets."""
    document = yaml.compose(text, Loader=yaml.BaseLoader)
    for key, value in document.value:
        if key.value == "name" and value.value == original:
            return text[:value.start_mark.index] + replacement + text[value.end_mark.index:]
    raise AssertionError(f"workflow has no name scalar with value {original!r}")


_NON_KEY_REPRS = {
    "unique_yaml.py": {
        ("_check_tag_kind", "tag"),
        ("construct_object", "node.value"),
        ("_construct_bool", "value"),
    },
    "test_required_triggers.py": {
        ("ruleset_targets", "ref"),
        ("_staged_workflow_findings", "filename"),
        ("_source_location", "spelling"),
        ("_add_group_owner", "name"),
        ("_replace_workflow_name", "original"),
        ("_assert_codeql_rename_collision", "peer_name.casefold()"),
        ("test_numeric_filter_entries_must_be_strings", "token"),
        ("test_hexadecimal_branch_filter_exceeds_decimal_display_limit", "key"),
        ("test_boolean_tags_and_plain_values_use_yaml_12_spellings", "value"),
    },
}


def _repr_operand(node: ast.AST) -> ast.expr | None:
    """Find the operand of an f-string repr conversion or a repr call."""
    if isinstance(node, ast.FormattedValue) and node.conversion == ord("r"):
        return node.value
    if isinstance(node, ast.Call) and node.args:
        target = node.func
        if isinstance(target, ast.Name) and target.id == "repr":
            return node.args[0]
        if isinstance(target, ast.Attribute) and target.attr == "repr":
            return node.args[0]
    return None


def _decoded_key_repr_faults(filename: str, text: str) -> list[str]:
    """Reject repr uses outside the renderer and listed non-key expressions."""
    pending = [(ast.parse(text), "")]
    faults = []
    # AST nodes include operator and context markers without separate source text.
    for _ in range(4 * len(text) + 1):
        if not pending:
            return sorted(faults)
        node, owner = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        operand = _repr_operand(node)
        if operand is not None and (filename, owner) != ("unique_yaml.py", "render_decoded_key"):
            spelling = ast.unparse(operand)
            if (owner, spelling) not in _NON_KEY_REPRS[filename]:
                faults.append(f"{filename}:{operand.lineno}: render {spelling} with render_decoded_key")
        pending.extend((child, owner) for child in ast.iter_child_nodes(node))
    raise AssertionError(f"{filename}: source AST exceeds the inspection bound")


class RequiredTriggerTest(unittest.TestCase):
    """Replay workflow grammar, group isolation and required trigger coverage."""

    def test_decoded_key_repr_has_one_implementation(self) -> None:
        """Check both modules and reject both forms of raw repr on a planted key."""
        for filename, planted in (
            ("unique_yaml.py", "def construct_mapping(key):\n    return f'{key!r}'\n"),
            ("test_required_triggers.py", "def _filter_faults(key):\n    return repr(key)\n"),
        ):
            with self.subTest(filename=filename):
                source = _read_workflow_text(ROOT / "tests" / filename)
                self.assertEqual(_decoded_key_repr_faults(filename, source), [])
                self.assertEqual(_decoded_key_repr_faults(filename, planted),
                                 [f"{filename}:2: render key with render_decoded_key"])

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_large_duplicate_key_keeps_its_duplicate_diagnostic(self) -> None:
        """Render the review key in hexadecimal after hitting the decimal limit."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        sys.set_int_max_str_digits(sys.int_info.default_max_str_digits)
        key = "0x" + "f" * 4_000
        with self.assertRaises(DuplicateKeyError) as raised:
            load_unique_yaml(f"? {key}\n: a\n? {key}\n: b\n")
        self.assertEqual(raised.exception.problem, f"found duplicate key {key}")

    def test_decoded_key_renderer_preserves_small_keys_and_names_collection_kinds(self) -> None:
        """Render small integers in decimal and describe decoded collections by kind."""
        with self.assertRaises(DuplicateKeyError) as raised:
            load_unique_yaml("? 0x10\n: a\n? 0x10\n: b\n")
        self.assertEqual(raised.exception.problem, "found duplicate key 16")
        mapping, sequence = load_unique_yaml("[{foo: 16}, [16]]")
        self.assertEqual(render_decoded_key(mapping), "mapping")
        self.assertEqual(render_decoded_key(sequence), "sequence")
        with self.assertRaises(YAMLError) as raised:
            load_unique_yaml("? {foo: 16}\n: a\n? {foo: 16}\n: b\n")
        self.assertEqual(raised.exception.problem, "found unhashable key")

    def test_job_id_policy_matches_the_whole_string(self) -> None:
        """Accept valid boundary IDs and refuse empty, invalid leading and invalid trailing characters."""
        valid = ("_", "A-0_b")
        invalid = (("", "''"), ("0job", "0job"), ("-job", "-job"), ("job\n", "'job\\n'"))
        jobs = dict.fromkeys((*valid, *(job_id for job_id, _ in invalid)), FIXTURE_JOB)
        patterns, faults = _job_patterns_and_faults({"jobs": jobs}, "pr.yml")
        self.assertEqual(len(patterns), len(valid))
        for pattern, job_id in zip(patterns, valid, strict=True):
            self.assertIsNotNone(pattern.fullmatch(job_id))
        self.assertEqual(faults, [
            f"pr.yml: jobs.{label}: job ID must match [A-Za-z_][A-Za-z0-9_-]*" for _, label in invalid
        ])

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

    def test_live_required_workflows_pass_the_decoded_schema(self) -> None:
        """Require each live workflow to pass the schema and hold its own checks."""
        for filename, contexts in (
            ("codeql.yml", ["CodeQL (actions)", "CodeQL (python)"]),
            ("reuse.yml", ["REUSE lint"]),
            ("secrets.yml", ["Secret scan"]),
        ):
            with self.subTest(filename=filename):
                source = YamlSource()
                text = _read_workflow_text(WORKFLOWS / filename)
                self.assertEqual(_parse_workflow(text, filename, source)[1], [])
                self.assertEqual(_walk_schema(construct_strict_yaml(source), source, filename), [])
                self.assertEqual(required_workflow_faults({filename: text}, ["main"], contexts), [])

    def test_live_reuse_workflow_keeps_credit_after_a_comment(self) -> None:
        """Keep the live workflow's credit when a comment shifts every following line."""
        text = _read_workflow_text(WORKFLOWS / "reuse.yml")
        first, newline, rest = text.partition("\n")
        shifted = f"{first}{newline}# Licensing workflow\n{rest}"
        self.assertEqual(required_workflow_faults({"reuse.yml": shifted}, ["main"], ["REUSE lint"]), [])

    def test_unlisted_job_fields_refuse_required_but_not_optional_workflows(self) -> None:
        """Refuse unlisted job guards and continue-on-error only on a required candidate."""
        baseline = REUSE_FIXTURE
        contexts = ["REUSE lint"]
        self.assertEqual(required_workflow_faults({"fixture.yml": baseline}, [], contexts), [])
        for key, value in (("if", "github.event_name == 'push'"), ("continue-on-error", "true")):
            with self.subTest(key=key):
                text = baseline.replace("    runs-on:", f"    {key}: {value}\n    runs-on:", 1)
                self.assertEqual(required_workflow_faults({"fixture.yml": text}, [], contexts), [
                    f"fixture.yml:10: jobs.reuse.{key}: key is outside the required-workflow allow-list",
                    "required checks no workflow holds: REUSE lint",
                ])
                optional = text.replace("name: REUSE\n", "name: Optional\n").replace("name: REUSE lint", "name: Extra")
                self.assertEqual(required_workflow_faults({"optional.yml": optional, "fixture.yml": baseline},
                                                          [], contexts), [])

    def test_required_job_must_have_steps_and_an_integer_timeout(self) -> None:
        """Refuse absent steps and boolean timeouts while accepting an integer timeout."""
        baseline = REUSE_FIXTURE
        contexts = ["REUSE lint"]
        missing = "required checks no workflow holds: REUSE lint"
        no_steps = baseline.partition("    steps:")[0]
        self.assertEqual(required_workflow_faults({"fixture.yml": no_steps}, [], contexts), [
            'fixture.yml:8:3: "steps" section is missing in job "reuse" [syntax-check]',
            "fixture.yml:9: jobs.reuse: required key steps is missing",
            missing,
        ])
        boolean = baseline.replace("timeout-minutes: 10", "timeout-minutes: true")
        self.assertEqual(required_workflow_faults({"fixture.yml": boolean}, [], contexts), [
            'fixture.yml:11:22: expected scalar node for float value but found scalar node with "!!bool" tag '
            '[syntax-check]',
            "fixture.yml:11: jobs.reuse.timeout-minutes: boolean is outside the required-workflow allow-list; "
            "the schema lists integer",
            missing,
        ])
        self.assertEqual(required_workflow_faults({"fixture.yml": baseline}, [], contexts), [])

    def test_required_checkout_fetch_depth_must_decode_as_an_integer(self) -> None:
        """Credit an integer fetch-depth and name the step input for string and boolean faults."""
        contexts = ["Secret scan"]
        for value, expected in (
            ("0", []),
            ("'0'", [
                "fixture.yml:14: jobs.secrets.steps[0].with.fetch-depth: string is outside the required-workflow "
                "allow-list; the schema lists integer",
                "required checks no workflow holds: Secret scan",
            ]),
            ("true", [
                "fixture.yml:14: jobs.secrets.steps[0].with.fetch-depth: boolean is outside the required-workflow "
                "allow-list; the schema lists integer",
                "required checks no workflow holds: Secret scan",
            ]),
        ):
            with self.subTest(value=value):
                text = SECRETS_FIXTURE.replace("fetch-depth: 0", f"fetch-depth: {value}")
                self.assertEqual(required_workflow_faults({"fixture.yml": text}, ["main"], contexts), expected)

    def test_required_schema_fault_does_not_render_a_large_integer_value(self) -> None:
        """Report the numeric kind even when the value cannot be formatted in decimal."""
        baseline = f"{GOOD}concurrency:\n  group: {K}\n"
        spelling = "0x" + "f" * 4_000
        edited = baseline.replace("ubuntu-latest", f"\n      {spelling}")
        contexts = ["CodeQL (actions)"]
        with mock.patch(f"{__name__}._staged_workflow_findings", return_value={}):
            self.assertEqual(required_workflow_faults({"pr.yml": baseline}, [], contexts), [])
            self.assertEqual(required_workflow_faults({"pr.yml": edited}, [], contexts), [
                "pr.yml:12: jobs.analyze.runs-on: integer is outside the required-workflow allow-list; "
                "the schema lists string",
                "required checks no workflow holds: CodeQL (actions)",
            ])

    def _assert_codeql_rename_collision(self, source: str, peer_source: str) -> None:
        """Rename the parsed CodeQL name and expect only the repository collision."""
        original = load_unique_yaml(source)["name"]
        peer_name = load_unique_yaml(peer_source)["name"]
        renamed_codeql = _replace_workflow_name(source, original, json.dumps(peer_name, ensure_ascii=False))
        read_workflow = _read_workflow_text

        def renamed(path: pathlib.Path) -> str:
            """Read the repository fixture with the two supplied workflow texts."""
            if path.name == "codeql.yml":
                return renamed_codeql
            if path.name == "reuse.yml":
                return peer_source
            return read_workflow(path)

        with mock.patch(f"{__name__}._read_workflow_text", side_effect=renamed):
            with self.assertRaises(AssertionError) as raised:
                self.test_required_check_workflows_cover_branches_and_group_pull_requests()
        self.assertEqual(str(raised.exception),
                         f"codeql.yml and reuse.yml: concurrency groups collide for github.workflow {peer_name.casefold()!r}")

    def test_codeql_rename_to_reuse_collides_in_repository_check(self) -> None:
        """Plant a collision even when the checkout's CodeQL name has already changed."""
        codeql = _read_workflow_text(WORKFLOWS / "codeql.yml")
        reuse = _read_workflow_text(WORKFLOWS / "reuse.yml")
        self._assert_codeql_rename_collision(codeql, reuse)
        changed = _replace_workflow_name(codeql, load_unique_yaml(codeql)["name"], "Static analysis")
        with tempfile.TemporaryDirectory() as directory:
            copy = pathlib.Path(directory) / "codeql.yml"
            copy.write_text(changed, encoding="utf-8")
            copied = _read_workflow_text(copy)
            workflows = {path.name: _read_workflow_text(path) for path in workflow_files()}
            workflows[copy.name] = copied
            branches, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
            self.assertEqual(required_workflow_faults(workflows, branches, contexts), [])
            self._assert_codeql_rename_collision(copied, reuse)

    def test_codeql_rename_follows_the_renamed_peer_workflow(self) -> None:
        """Plant the collision with a different workflow name and its original required job."""
        codeql = _read_workflow_text(WORKFLOWS / "codeql.yml")
        reuse = _read_workflow_text(WORKFLOWS / "reuse.yml")
        original = load_unique_yaml(reuse)["name"]
        for name in ("Licensing", "Licensing: source files"):
            with self.subTest(name=name):
                licensing = _replace_workflow_name(reuse, original, json.dumps(name))
                self._assert_codeql_rename_collision(codeql, licensing)

    def test_replace_workflow_name_keeps_surrounding_yaml_in_each_scalar_style(self) -> None:
        """Find the exact name node with plain or quoted fixture scalars of varying lengths."""
        for spelling in ("Fixture", "'Fixture'", '"Fixture"'):
            with self.subTest(spelling=spelling):
                source = f"name: {spelling} # Keep this comment\nrun-name: Fixture\n"
                self.assertEqual(_replace_workflow_name(source, "Fixture", "Another"),
                                 "name: Another # Keep this comment\nrun-name: Fixture\n")

    def test_workflow_names_require_literal_strings_for_collisions(self) -> None:
        """Actionlint accepts scalar names and constant expressions; policy needs literal strings."""
        for value in ("${{ 'REUSE' }}", 42, None, False):
            with self.subTest(value=value):
                workflows = {"a.yml": _workflow_source(name=value), "b.yml": _workflow_source(name="42")}
                self.assertEqual(required_workflow_faults(workflows, [], []),
                                 ["a.yml: workflow name must be a string without expressions"])
        self.assertEqual(required_workflow_faults({"a.yml": _workflow_source(name="42")}, [], []), [])

    def test_scalar_concurrency_collides_even_for_an_optional_workflow(self) -> None:
        """A valid scalar group participates in all workflow-name collisions."""
        workflows = {"reuse.yml": _workflow_source(name="REUSE")}
        workflows["audit.yml"] = _workflow_source(name="Audit", concurrency=K)
        self.assertEqual(required_workflow_faults(workflows, [], []), [])
        workflows["audit.yml"] = _workflow_source(name="reuse", concurrency=K)
        self.assertEqual(required_workflow_faults(workflows, [], []), [
            "audit.yml and reuse.yml: concurrency groups collide for github.workflow 'reuse'",
        ])

    def test_optional_workflows_must_follow_the_concurrency_policy(self) -> None:
        """Check groups even when no job name holds a required context."""
        cases = (
            (_workflow_source(concurrency=f"{K}-extra"), GROUP_TEMPLATE_FAULT),
            (_workflow_source(concurrency={"group": None}), "concurrency group is not a string"),
            ("on: push\njobs: {build: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}}",
             "missing top-level concurrency"),
        )
        for source, fault in cases:
            with self.subTest(fault=fault):
                self.assertEqual(required_workflow_faults({"optional.yml": source}, [], []), [f"optional.yml: {fault}"])
        source = _workflow_source(concurrency="invalid")
        self.assertEqual(required_workflow_faults({"required.yml": source}, [], ["build"]), [
            f"required.yml: {GROUP_TEMPLATE_FAULT}", "required checks no workflow holds: build",
        ])

    def test_optional_workflows_report_job_rendering_errors(self) -> None:
        """Report unsupported expressions and overflow beside an already-held required check."""
        valid = FIXTURE_JOB | {"name": "REUSE lint"}
        workflows = {"reuse.yml": _workflow_source(name="REUSE", jobs={"reuse": valid})}
        for update, fault in (
            ({"name": "${{ 'REUSE lint' }}"}, "unsupported job name expression"),
            ({"strategy": {"matrix": {"version": [10**400]}}}, "int too large to convert to float"),
        ):
            with self.subTest(fault=fault):
                workflows["audit.yml"] = _workflow_source(name="Audit", on="push", jobs={"lint": valid | update})
                self.assertEqual(required_workflow_faults(workflows, [], ["REUSE lint"]), [f"audit.yml: jobs.lint: {fault}"])
        workflows["audit.yml"] = _workflow_source(name="Audit", on="push", jobs={"lint": valid | {"name": "Optional lint"}})
        self.assertEqual(required_workflow_faults(workflows, [], ["REUSE lint"]), [])

    def test_missing_matrix_key_preserves_sibling_credit(self) -> None:
        """Report a missing key in a later row and still credit a sibling in either job order."""
        test = FIXTURE_JOB | {"name": "Test ${{ matrix.language }}"}
        build = FIXTURE_JOB | {"name": "Build"}
        matrix = {"include": [{"language": "Linux"}, {"build-mode": "none"}]}
        for ids in (("test", "build"), ("build", "test")):
            with self.subTest(ids=ids):
                jobs = {"test": test | {"strategy": {"matrix": matrix}}, "build": build}
                source = _workflow_source(jobs={job_id: jobs[job_id] for job_id in ids})
                self.assertEqual(required_workflow_faults({"t.yml": source}, [], ["Build"]), [
                    "t.yml: jobs.test: the job name names a matrix key the job matrix does not declare: language",
                ])
        matrix = {"include": [{"language": "Linux"}]}
        source = _workflow_source(jobs={"build": build, "test": test | {"strategy": {"matrix": matrix}}})
        self.assertEqual(required_workflow_faults({"t.yml": source}, [], ["Build", "Test Linux"]), [])

    def test_group_collision_uses_casefold_and_reports_each_pair(self) -> None:
        """Report each matching pair and check the file limit."""
        workflows = {"a.yml": _workflow_source(name="REUSE"), "b.yml": _workflow_source(name="Other")}
        self.assertEqual(required_workflow_faults(workflows, [], []), [])
        workflows["b.yml"] = _workflow_source(name="reuse")
        workflows["c.yml"] = _workflow_source(name="Reuse")
        workflows["d.yml"] = _workflow_source(name="Other")
        self.assertEqual(required_workflow_faults(workflows, [], []), [
            "a.yml and b.yml: concurrency groups collide for github.workflow 'reuse'",
            "a.yml and c.yml: concurrency groups collide for github.workflow 'reuse'",
            "b.yml and c.yml: concurrency groups collide for github.workflow 'reuse'",
        ])
        with mock.patch(f"{__name__}.MAX_FILES", 4):
            self.assertEqual(len(required_workflow_faults(workflows, [], [])), 3)
            workflows["e.yml"] = _workflow_source(name="Untouched")
            with self.assertRaises(ValueError) as raised:
                required_workflow_faults(workflows, [], [])
        self.assertEqual(str(raised.exception), "5 workflow files, more than the bound of 4")
        self.assertEqual(required_workflow_faults({
            "a.yml": _workflow_source(name="reuse"),
            "b.yml": _workflow_source(name="Reuse", concurrency="bad"),
        }, [], []), [
            f"b.yml: {GROUP_TEMPLATE_FAULT}",
            "a.yml and b.yml: concurrency groups collide for github.workflow 'reuse'",
        ])

    def test_group_collision_uses_paths_for_missing_names(self) -> None:
        """Use the full path only when the name key is absent."""
        group = _workflow_source()
        workflows = {"a.yml": group, "b.yml": group, "c.yml": _workflow_source(name="a.yml")}
        self.assertEqual(required_workflow_faults(workflows, [], []), [])
        workflows["c.yml"] = _workflow_source(name=".github/workflows/a.yml")
        workflows["d.yml"] = _workflow_source(name=".github/workflows/b.yml")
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

    def test_hexadecimal_branch_filter_exceeds_decimal_display_limit(self) -> None:
        """Quote a large non-string branch in the diagnostic even when decimal repr fails."""
        key = "0x" + "f" * 4_000
        old = "['main', 'lts-*']"
        branches = ["main", "lts-*"]
        text = GOOD.replace(old, f"[main, 'lts-*', {key}]")
        self.assertEqual(trigger_faults(text, branches, "bad.yml"),
                         [f"bad.yml: branch filter entry {key} is not a string; quote it"])
        self.assertEqual(trigger_faults(text.replace(key, repr(key)), branches, "ok.yml"), [])

    def test_collection_filter_entries_report_kinds_and_keep_inspecting_workflows(self) -> None:
        """Report each collection kind without formatting contents and preserve the peer's fault."""
        oversized = "0x" + "f" * 4_000
        _, group_key, job = REUSE_FIXTURE.partition("concurrency:\n")
        peer = "on: push\nconcurrency: bad\n"
        for entry, kind in ((f"[{oversized}]", "sequence"), ("{a: 1}", "mapping")):
            text = f"on:\n  pull_request:\n    branches: [{entry}]\n"
            trigger = [
                f"a.yml: branch filter entry {kind} is not a string; quote it",
                "a.yml: pull_request lists no types; the default types miss ready_for_review, edited",
            ]
            with self.subTest(kind=kind, entrypoint="trigger_faults"):
                self.assertEqual(trigger_faults(text, ["main"], "a.yml"), trigger)
            workflows = {"a.yml": text + group_key + job, "z.yml": peer}
            with (self.subTest(kind=kind, entrypoint="required_workflow_faults"),
                  mock.patch(f"{__name__}._staged_workflow_findings", return_value={})):
                self.assertEqual(required_workflow_faults(workflows, ["main"], ["REUSE lint"]), [
                    f"a.yml:3: on.pull_request.branches[0]: {kind} is outside the required-workflow allow-list; "
                    "the schema lists string",
                    *trigger,
                    f"z.yml: {GROUP_TEMPLATE_FAULT}",
                    "required checks no workflow holds: REUSE lint",
                ])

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

    def test_concurrency_scalar_shorthand_is_allowed_only_at_workflow_level(self) -> None:
        """Check the scalar workflow group and refuse a job-level scalar group."""
        top = f"concurrency:\n  group: {K}\n"
        self.assertEqual(group_faults(GOOD + top, "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency: {K}\n", "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency: extra-{K}\n", "bad.yml"),
                         [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        self.assertEqual(group_faults(f"{GOOD}concurrency: null\n", "bad.yml"),
                         ["bad.yml: concurrency must be a group string or a mapping with a group key"])
        self.assertEqual(group_faults(f"{GOOD}    concurrency: {K}\n{top}", "bad.yml"),
                         ["bad.yml: jobs.analyze: job-level concurrency is not allowed; use the workflow-level group"])
        self.assertEqual(required_workflow_faults({"bad.yml": f"{GOOD}    concurrency: {K}\n{top}"}, [], []),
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
        text = GOOD + "  reuse:\n    name: REUSE lint\n    runs-on: x\n  plain:\n    runs-on: x\n"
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
    def test_job_names_credit_only_declared_matrix_values(self) -> None:
        """Refuse an undeclared value even if another literal matrix row exists."""
        text = GOOD.replace(", {language: python}", "")
        patterns = job_patterns(load_unique_yaml(text))
        self.assertTrue(any(pattern.fullmatch("CodeQL (actions)") for pattern in patterns))
        self.assertFalse(any(pattern.fullmatch("CodeQL (python)") for pattern in patterns))

    def test_job_name_reports_missing_matrix_key(self) -> None:
        """Require referenced keys in every rendered row, allowing an explicit empty suffix."""
        source = GOOD.replace("matrix.language }}", "matrix.language }}${{ matrix.suffix }}")
        reason = "matrix.yml: jobs.analyze: the job name names a matrix key the job matrix does not declare: suffix"
        for text in (source, source.replace("language: python", "language: python, suffix: ''")):
            with self.subTest(text=text):
                self.assertEqual(_job_patterns_and_faults(load_unique_yaml(text), "matrix.yml"), ([], [reason]))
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

    def test_actionlint_clean_dynamic_or_excluded_jobs_earn_no_literal_name_credit(self) -> None:
        """Reject a literal name when the matrix is dynamic or includes exclusions."""
        job = FIXTURE_JOB | {"name": "Build"}
        cases = (
            ("${{ fromJSON('{\"os\":[\"Linux\"]}') }}", "matrix must be a literal mapping to render its job name"),
            ({"os": "${{ fromJSON('[\"Linux\"]') }}"}, "matrix must use literal lists and no exclusions"),
            ({"os": ["Linux"], "exclude": [{"os": "Linux"}]}, "matrix must use literal lists and no exclusions"),
        )
        for matrix, fault in cases:
            with self.subTest(matrix=matrix):
                source = _workflow_source(jobs={"build": job | {"strategy": {"matrix": matrix}}})
                self.assertEqual(required_workflow_faults({"t.yml": source}, [], ["Build"]), [
                    f"t.yml: jobs.build: {fault}", "required checks no workflow holds: Build",
                ])

    def test_actionlint_clean_reusable_job_does_not_hold_the_caller_name(self) -> None:
        """Do not credit a valid reusable call's display name as a complete check name."""
        source = _workflow_source(jobs={
            "build": {"name": "Build", "uses": "example/example/.github/workflows/test.yml@main"},
        })
        self.assertEqual(required_workflow_faults({"t.yml": source}, [], ["Build"]),
                         ["required checks no workflow holds: Build"])

    def test_job_names_use_literal_axes_and_include_rows(self) -> None:
        """Match complete rows, escaping literals and using both axes and include entries."""
        text = """jobs:
  build:
    name: Build ${{ matrix.tool }} / ${{ matrix.version }}
    runs-on: x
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
    runs-on: x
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
    runs-on: x
    strategy:
      matrix:
        version: [1, 2]
"""
        with mock.patch(f"{__name__}.MAX_MATRIX_JOBS", 2):
            self.assertTrue(any(pattern.fullmatch("Build 2") for pattern in job_patterns(load_unique_yaml(text))))
            self.assertEqual(job_patterns(load_unique_yaml(text + "        include: [{version: 3}]\n")), [])

    def test_job_names_follow_decoded_mappings(self) -> None:
        """Credit a decoded job name and an unnamed ID, refusing the IDs of jobs with a name key."""
        text = ('"jobs": {"build": {"name": "Build\\x20code", "runs-on": x}, plain: {runs-on: x}, '
                'invalid: {name: 42, runs-on: x}, empty: {name: null, runs-on: x}}\n')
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
        """Actionlint-clean functions and other contexts earn no required context."""
        for expression, context in (("format('}}{0}', matrix.language)", "Build }python"),
                                    ("github.event_name", "Build pull_request")):
            with self.subTest(expression=expression):
                job = FIXTURE_JOB | {
                    "name": "Build ${{ " + expression + " }}",
                    "strategy": {"matrix": {"language": ["python"]}},
                }
                source = _workflow_source(jobs={"build": job})
                self.assertEqual(required_workflow_faults({"t.yml": source}, [], [context]), [
                    "t.yml: jobs.build: unsupported job name expression",
                    f"required checks no workflow holds: {context}",
                ])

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
            (f'{GOOD}run-name: "\nconcurrency:\n  group: {K}\nname: "\n', "missing top-level concurrency"),
            (f"{GOOD}name: a\nname: b\nconcurrency:\n  group: {K}\n", WORKFLOW_LAYOUT),
            (f"{GOOD}name: a\n'name': b\nconcurrency:\n  group: {K}\n", WORKFLOW_LAYOUT),
            (f"{GOOD}env:\n  A: 1\n  A: 2\nconcurrency:\n  group: {K}\n", WORKFLOW_LAYOUT),
            (f"{GOOD}name: a: b\nconcurrency:\n  group: {K}\n", "invalid YAML"),
            (f"{GOOD}env:\n  A: [x\nconcurrency:\n  group: {K}\n", "invalid YAML"),
            (f'{GOOD}env:\n  A: "\nconcurrency:\n  group: {K}\n  B: "\n', "missing top-level concurrency"),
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


class RenderedNameLimitTest(unittest.TestCase):
    """Bound the length of every rendered job name before its candidate is built."""

    def _rows(self, value: str, count: int = 1) -> list[dict]:
        """Return count matrix rows whose v key holds value."""
        return [{"v": (str, value + str(index))} for index in range(count)]

    def test_rendered_name_under_the_limit_matches(self) -> None:
        """Render a short name and match it exactly."""
        pattern = name_pattern("build ${{ matrix.v }}", self._rows("x"))
        self.assertIsNotNone(pattern.fullmatch("build x0"))

    def test_rendered_name_of_exactly_the_limit_matches(self) -> None:
        """Accept a rendered name of exactly MAX_RENDERED_NAME_CHARS characters."""
        value = "y" * (MAX_RENDERED_NAME_CHARS - len("build ") - 1)
        pattern = name_pattern("build ${{ matrix.v }}", self._rows(value))
        rendered = "build " + value + "0"
        self.assertEqual(len(rendered), MAX_RENDERED_NAME_CHARS)
        self.assertIsNotNone(pattern.fullmatch(rendered))

    def test_rendered_name_one_over_the_limit_is_refused(self) -> None:
        """Refuse a rendered name of MAX_RENDERED_NAME_CHARS + 1 characters with the exact text."""
        value = "y" * (MAX_RENDERED_NAME_CHARS - len("build "))
        with self.assertRaises(ValueError) as raised:
            name_pattern("build ${{ matrix.v }}", self._rows(value))
        self.assertEqual(str(raised.exception), "rendered job name exceeds 4096 characters")

    def test_job_fault_names_the_job_and_the_limit(self) -> None:
        """Report the per-job fault text through the job checker."""
        job = {"name": "build ${{ matrix.v }}", "strategy": {"matrix": {"v": ["y" * MAX_RENDERED_NAME_CHARS]}}}
        self.assertEqual(
            _job_pattern_or_fault("t.yml", "build", job),
            "t.yml: jobs.build: rendered job name exceeds 4096 characters",
        )

    def test_many_references_to_a_huge_value_fault_before_any_candidate_is_built(self) -> None:
        """A 128 KiB value referenced 4,096 times faults without escaping or compiling it."""
        name = "${{ matrix.v }}" * 4096
        rows = self._rows("z" * (128 * 1024))
        with mock.patch("re.escape", side_effect=AssertionError("candidate built")), \
                mock.patch("re.compile", side_effect=AssertionError("candidate compiled")):
            with self.assertRaises(ValueError) as raised:
                name_pattern(name, rows)
        self.assertEqual(str(raised.exception), "rendered job name exceeds 4096 characters")

    def test_the_length_check_counts_every_row(self) -> None:
        """Refuse when only the last row is too long."""
        rows = self._rows("a") + self._rows("b" * MAX_RENDERED_NAME_CHARS)
        with self.assertRaises(ValueError):
            name_pattern("${{ matrix.v }}", rows)

    def test_ruleset_include_with_trailing_newline_is_refused(self) -> None:
        """A ruleset include ending in a newline raises ValueError with the exact refusal message."""
        rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "c"}]}}]
        bad = {"conditions": {"ref_name": {"include": ["refs/heads/main\n"]}}, "rules": rules}
        with self.assertRaises(ValueError) as caught:
            ruleset_targets(bad)
        self.assertEqual(
            str(caught.exception),
            "ruleset include 'refs/heads/main\\n' is not a refs/heads/<branch> pattern",
        )

    def test_check_context_with_trailing_newline_is_not_held(self) -> None:
        """A required check context ending in a newline is not held, while the exact job name is."""
        workflow = ("jobs:\n  build:\n    name: CI\n  matrix:\n    name: CI (${{ matrix.os }})\n"
                    "    strategy:\n      matrix:\n        os: [linux]\n")
        patterns, faults = _job_patterns_and_faults(load_unique_yaml(workflow), "ci.yml")
        self.assertEqual(faults, [])
        for context, held in (("CI\n", False), ("CI", True), ("CI (linux)\n", False), ("CI (linux)", True)):
            with self.subTest(context=context):
                self.assertEqual(any(pattern.fullmatch(context) for pattern in patterns), held)


if __name__ == "__main__":
    unittest.main()

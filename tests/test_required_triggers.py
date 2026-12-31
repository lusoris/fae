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

Workflow concurrency is required, except that a workflow whose sole trigger
is `workflow_call` (`on: workflow_call`, `on: [workflow_call]` or a one-key
`on: {workflow_call: ...}` mapping with a null or mapping value) may omit
top-level `concurrency` because it runs inside its caller's group. When a
`workflow_call`-only workflow declares `concurrency`, it is checked against
the same group template and collision policy; omitting `concurrency` registers
no group owner while still checking workflow `name` and refusing job-level
`concurrency`. The group policy reads scalar declarations
and mappings and requires one exact template after YAML decoding, built from
the group keys by `group_template`: the workflow span, then each extra key,
then the pull request number, draft state and head commit, with the run ID as
the head commit's fallback. The default keys give
${{ github.workflow }}-${{ github.event.pull_request.number }}-${{ github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha || github.run_id }}
except that pages.yml uses `github.ref` as fallback to serialize pushes to main before checkout,
and secrets.yml adds `github.event_name` after the workflow span
(`GROUP_KEYS_BY_WORKFLOW`). The number, draft state and head commit keep runs
for different pull requests, draft states or heads in separate groups, and
the workflow span keeps two workflows apart.
Context paths are compared case-insensitively, with whitespace ignored at
span edges and around `||`. Job-level concurrency is prohibited except on
non-required sibling jobs in a required workflow. Effective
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
`concurrency` and `jobs`. The `on` mapping allows `pull_request` and
`pull_request_target`, each with string sequences `branches` and `types`,
`push` with a string sequence `branches`, null or mapped `merge_group`
with a string sequence `types`, and `schedule` as a sequence of mappings
with string `cron`.
Workflow and job permissions allow string `contents` and `security-events`.
Concurrency allows string `group` and `cancel-in-progress`.
Jobs use identifier keys. A job allows string `name` and `runs-on`,
mapped `permissions` and `strategy`, sequenced `steps` and integer
`timeout-minutes`. Only `runs-on` and `steps` are required by the schema.
Strategy allows boolean `fail-fast` and mapped `matrix`, which allows
only the `include` sequence. Its rows allow string `language` and
`build-mode`. A step allows string `name`, `if`, `shell`, `run`,
`working-directory` and `uses`, and mappings `with` and `env`. Step inputs
allow string `build-mode`, `category`, `languages`, `path`, `python-version`,
`ref` and `repository`, integer `fetch-depth` and boolean
`allow-unsafe-pr-checkout` and `persist-credentials`. Step environment keys
allow string `ARCHIVE_SHA256`, `BULLSHIFT_LUA_REQUIRED`, `BULLSHIFT_REQUIRE_GITLEAKS`,
`BULLSHIFT_REQUIRE_SEMGREP`, `BULLSHIFT_REQUIRE_TRIVY`, `BULLSHIFT_SCOPE_BASE`,
`BULLSHIFT_SECRET_SCAN_ROOT`, `BULLSHIFT_TRIVY_CACHE`, `MESSAGE`, `RULES_COMMIT`,
`RULES_SHA256`, `SCAN_REFS`, `SITE_REVISION` and `TITLE`. In a required
workflow, a sibling job whose rendered name matches no required check also
allows job string `if`, string or string-sequence `needs`, mapped `outputs`
(only string `current`), mapped `concurrency` (required string `group`, which
must be a literal without `${{`, and optional boolean `cancel-in-progress`,
which must not be `true`, so a sibling group cannot match and cancel a required
run's group), string or mapped `environment` (`name`, `url`), job permissions
`id-token` and `pages`, and step string `id`, except that the required Pages build
also accepts a step ID and a string output named `revision`. Only siblings
with an environment and explicit `pages: write` may use job concurrency.
A sibling that declares `environment`, has effective write access, or omits
permissions at both job and workflow level requires the workflow's
`on.push` to equal `{"branches": ["main"]}`. The sibling must carry
`if` equal to the exact string `github.event_name == 'push'` or
`github.event_name == 'push' && needs.newest.outputs.current == 'true'`.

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

The declared branch ruleset (.github/rulesets/main.json) requires named checks
on pull requests to the branches it includes. A workflow that holds such a
check but filters its pull_request trigger to fewer branches, by changed paths
or to fewer event types never starts for some of those pull requests, and they
wait for the check forever. `_trigger_faults` reads the parsed top-level `on:`
mapping of the watched event: a `pull_request_target` trigger outside `TARGET_WORKFLOWS` and
`ADVISORY_TARGET_WORKFLOWS`, a `pull_request` trigger inside either set, a watched event that is missing or neither null
nor a mapping, any filter other than `branches` or `types`, a non-string filter entry, a negated branch pattern, a
branch list that misses a ruleset branch, a missing type list or a type list that misses one of opened, synchronize,
reopened, ready_for_review and edited is a fault, named with the watched event. A pull request marked ready for review
must start the check that its draft run stopped, and a base change must check the new base, so the list names those two
types beside the three default types. Planted texts show each refusal.

Two workflows start on `pull_request_target` only: secrets.yml (TARGET_WORKFLOWS) and branch-policy.yml
(ADVISORY_TARGET_WORKFLOWS). The code that judges a head must not be supplied by that head, and GitHub runs the
workflow file of the default branch on `pull_request_target`, whereas `pull_request` takes the workflow file and
configs from the head. In both sets `pull_request` is a fault, a missing `pull_request_target` trigger is a fault, and
`pull_request_target` takes the same filter and type-list rules as `pull_request`. In trigger coverage every other
workflow refuses `pull_request_target` and requires `pull_request`.

The check of an advisory workflow is not required. `advisory_check_faults` returns `[]` outside
`ADVISORY_TARGET_WORKFLOWS`, the line-bound or loader fault for a text it cannot read, and otherwise one fault per job
check name (the job id for an unnamed job) that holds `${{`, or per list (`.github/rulesets/main.json`,
`.standards.yaml` `overrides.branch_protection.status_contexts`) that names it, saying to move the file to
TARGET_WORKFLOWS when the check becomes required.

On `pull_request_target`, `actions/checkout` at `3d3c42e5aac5ba805825da76410c181273ba90b1` (v7.0.1,
`input-helper.ts` and `unsafe-pr-checkout-helper.ts`) runs `assertSafePrCheckout` whenever a step is not the default
self-checkout (the workflow repository with no `ref` input) and throws on a fork pull request whose `repository`, `ref`
or resolved `commit` matches the pull request head unless `allow-unsafe-pr-checkout: true` is set.
`target_checkout_faults` checks the document the shared loader decodes (files above `MAX_LINES` return the line-bound
fault, a refused text returns the loader fault, and a top-level `on` mapping without `pull_request_target` returns
`[]`): each step of every job whose `uses` names `actions/checkout` and whose `with` sets `repository` or `ref`, or is
not a mapping, must set `allow-unsafe-pr-checkout` to true, while a default self-checkout with neither key needs no
flag. Any other key or value naming `actions/checkout` faults once per source line, while obfuscated `uses` keys and
quoted or unpinned references are refused by `test_workflow_pins.pin_faults`. `numbered_steps` and `workflow_steps`
cut the step blocks other checks compare as text from the composed tree: a block runs from its item's first line to
the next item, or for the last step to the next token after the sequence, so comment and blank lines after a step's
keys join that step; `with_lines` returns the source line of each `with` key.

Praetor derives required status checks from `pull_request` workflows only and appends
`.standards.yaml` `overrides.branch_protection.status_contexts`, so deleting that entry and syncing drops a
`TARGET_WORKFLOWS` check from `.github/rulesets/main.json` while policy and ruleset still agree.
`declared_status_contexts` decodes `.standards.yaml` with `load_unique_yaml` (raising `ValueError` above
`MAX_LINES` and, naming the line, on a YAML or duplicate-key fault) and returns the
`overrides.branch_protection.status_contexts` sequence: a missing or non-mapping parent, a missing key or a null value
return `[]`, and a scalar value or an item that is not a `CHECK_NAME` string (no `${{`, no whitespace but inner
spaces) raises `ValueError` naming its line. `target_check_faults` returns the line-bound fault above `MAX_LINES`,
`[]` outside `TARGET_WORKFLOWS`, the shared loader's fault for a text it refuses, a missing-name fault when no job in
the decoded `jobs` mapping has a string `name`, otherwise one fault per job without one (found by `unnamed_jobs`,
since that check would carry the job id), the unexpandable-expression fault when a job `name` contains `${{`, and
exact faults when a plain job `name` is missing from `.github/rulesets/main.json` or `.standards.yaml`
`overrides.branch_protection.status_contexts` (ruleset fault first).
"""

from __future__ import annotations

import ast
import itertools
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from typing import NamedTuple
from unittest import mock

try:
    from actionlint_gate import lint_workflows
    from test_renovate_preset import read_config
    from unique_yaml import (MAX_DEPTH, MAX_NODES, DuplicateKeyError, YamlSource, YAMLError,
                             construct_strict_yaml, load_unique_yaml, render_decoded_key, yaml)
except ModuleNotFoundError:  # pragma: no cover
    from tests.actionlint_gate import lint_workflows  # type: ignore[no-redef]
    from tests.test_renovate_preset import read_config  # type: ignore[no-redef]
    from tests.unique_yaml import (  # type: ignore[no-redef]
        MAX_DEPTH, MAX_NODES, DuplicateKeyError, YamlSource, YAMLError, construct_strict_yaml, load_unique_yaml,
        render_decoded_key, yaml,
    )

try:
    from test_workflow_pins import (
        MAX_FILES, MAX_LINES, PIN, PINNED, ROOT, WORKFLOWS, workflow_files,
    )
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_workflow_pins import (  # type: ignore[no-redef]
        MAX_FILES, MAX_LINES, PIN, PINNED, ROOT, WORKFLOWS, workflow_files,
    )

RULESET = ROOT / ".github" / "rulesets" / "main.json"
SECRETS_WORKFLOW = ROOT / ".github" / "workflows" / "secrets.yml"
STANDARDS = ROOT / ".standards.yaml"
ACTIONLINT_CONFIG = ROOT / ".github" / "actionlint.yaml"
INCLUDE = re.compile(r"refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)")
GROUP_KEYS = (
    "github.event.pull_request.number", "github.event.pull_request.draft", "github.event.pull_request.head.sha",
)
WORKFLOW_REF = "github.workflow"
RUN_ID = "github.run_id"
# secrets.yml runs on pull_request_target, push and merge_group, so its group also names the event.
EVENT_NAME_KEY = "github.event_name"
GROUP_KEYS_BY_WORKFLOW = {"secrets.yml": GROUP_KEYS + (EVENT_NAME_KEY,)}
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
UNTYPED_TARGET = "pull_request_target lists no types; the default types miss ready_for_review, edited"
UNTYPED_BY_EVENT = (("pull_request", UNTYPED), ("pull_request_target", UNTYPED_TARGET))
HEAD_CONTROLLED_PR = (
    "the pull_request run takes the workflow file and configs from the head, "
    "so this workflow starts on pull_request_target only"
)
TARGET_WORKFLOWS = frozenset({"secrets.yml"})
# Start on pull_request_target like TARGET_WORKFLOWS, but no ruleset may require their checks.
ADVISORY_TARGET_WORKFLOWS = frozenset({"branch-policy.yml"})
MAX_RULES = 64
READ_DEADLINE_S = 10.0
_TYPE_NAMES = {dict: "mapping", list: "sequence", str: "string", int: "integer",
               float: "float", bool: "boolean", type(None): "null"}

# The secrets workflow tests also look for this duplicate-key diagnostic.
WORKFLOW_LAYOUT = "duplicate YAML mapping key"


class MissingMatrixKeyError(ValueError):
    """A job name references a matrix key missing from one or more rows or from an empty matrix."""

CHECKOUT_ACTION = "actions/checkout"
UNSAFE_CHECKOUT_KEY = "allow-unsafe-pr-checkout"
UNSAFE_CHECKOUT_LINE = f"          {UNSAFE_CHECKOUT_KEY}: true"
CUSTOM_CHECKOUT_KEYS = frozenset({"repository", "ref"})
STANDARDS_PATH = ("overrides", "branch_protection", "status_contexts")
# A declared check name: no expression, no whitespace but inner spaces.
CHECK_NAME = re.compile(r"(?!.*\$\{\{)\S(?: *\S)*\Z")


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


def group_template(keys: tuple[str, ...] = GROUP_KEYS) -> str:
    """Return the one accepted group for keys: the workflow, the keys outside GROUP_KEYS, then GROUP_KEYS.

    The last GROUP_KEYS span, the head commit, falls back to the run ID for push and scheduled runs."""
    extra = tuple(key for key in keys if key not in GROUP_KEYS)
    pieces = (WORKFLOW_REF, *extra, *GROUP_KEYS[:-1], f"{GROUP_KEYS[-1]} || {RUN_ID}")
    return "${{ " + " }}-${{ ".join(pieces) + " }}"


def group_template_fault(keys: tuple[str, ...] = GROUP_KEYS) -> str:
    """Return the fault text that names the accepted group for keys."""
    return f"concurrency group must use {group_template(keys)}"


GROUP_TEMPLATE = group_template()
GROUP_TEMPLATE_FAULT = group_template_fault()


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

def _loaded_jobs(lines: list[str]) -> dict:
    """Return the decoded top-level `jobs` mapping of workflow lines, `{}` when absent or not a mapping.

    Raises ValueError when `lines` exceeds `MAX_LINES`, or with the shared loader's fault when the text does not parse."""
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow line count {len(lines)} exceeds {MAX_LINES}")
    document, faults = _parse_workflow("\n".join(lines), "workflow")
    if faults:
        raise ValueError(faults[0])
    jobs = document.get("jobs") if isinstance(document, dict) else None
    return jobs if isinstance(jobs, dict) else {}


def _string_name(job: object) -> str | None:
    """Return a decoded job mapping's string `name`, else None."""
    name = job.get("name") if isinstance(job, dict) else None
    return name if isinstance(name, str) else None


def _job_id_text(job_id: object) -> str:
    """Return a string job id as written and any other decoded id through `render_decoded_key`.

    A decoded integer whose decimal form is past the conversion limit (one written in hexadecimal, for example) comes
    back in hexadecimal instead of raising `ValueError`."""
    return job_id if isinstance(job_id, str) else render_decoded_key(job_id)


def job_names(lines: list[str], *, include_ids: bool = True) -> list[str]:
    """Return, in document order, each job id (when include_ids is True) and string job `name` under top-level `jobs`.

    Ids go through `_job_id_text`, so a decoded integer id whose decimal form is past the conversion limit comes back
    in hexadecimal instead of raising. Raises ValueError when `lines` exceeds `MAX_LINES` or does not parse, as with a
    decimal integer literal past the conversion limit, which the loader cannot decode."""
    names = []
    for job_id, job in _loaded_jobs(lines).items():  # bound: MAX_NODES decoded jobs
        if include_ids:
            names.append(_job_id_text(job_id))
        name = _string_name(job)
        if name is not None:
            names.append(name)
    return names


def unnamed_jobs(lines: list[str]) -> list[str]:
    """Return, in document order, the ids of jobs under top-level `jobs` without a string `name`.

    Ids go through `_job_id_text`, so a decoded integer id whose decimal form is past the conversion limit comes back
    in hexadecimal instead of raising. Raises ValueError when `lines` exceeds `MAX_LINES` or does not parse, as with a
    decimal integer literal past the conversion limit, which the loader cannot decode."""
    return [_job_id_text(job_id)
            for job_id, job in _loaded_jobs(lines).items() if _string_name(job) is None]


def holds_check(text: str, context: str) -> bool:
    """Return whether a workflow's `job_patterns` give the required check name.

    Raises ValueError with the shared loader's fault when the text does not parse."""
    document, faults = _parse_workflow(text, "workflow")
    if faults:
        raise ValueError(faults[0])
    return any(pattern.fullmatch(context) for pattern in job_patterns(document))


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


def _job_pattern_or_fault(
    workflow: str, job_id: object, job: dict, *, allow_concurrency: bool = False,
) -> re.Pattern[str] | str | None:
    """Validate the decoded job ID before checking policy or rendering its check name."""
    if not isinstance(job_id, str):
        return f"{_job_location(workflow, job_id)}: job ID is not a string; quote it"
    if JOB_ID.fullmatch(job_id) is None:
        return f"{_job_location(workflow, job_id)}: job ID must match {IDENTIFIER}"
    if "concurrency" in job and not allow_concurrency:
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


def _strict_needed(source: YamlSource) -> bool:
    """Return whether a source load kept explicit tags or a strict tag error, so only the strict decode is exact."""
    return source.strict_tag_error is not None or (source.root is not None and bool(source.tags))


def _strict_policy_document(document: object, source: YamlSource, name: str) -> tuple[object, list[str]]:
    """Return the strict decode of a source load that kept explicit tags, else `document` unchanged.

    A source load returns tagged scalars as their text (`!!bool true` as "true"); policy decisions read the strict
    decode, and a strict decoding error becomes the named YAML fault."""
    if not _strict_needed(source):
        return document, []
    return _workflow_yaml(partial(construct_strict_yaml, source), name)


def _uncovered_branches(branches: list[str], patterns: set[str]) -> list[str]:
    """Return branches missed by exact patterns, a slash-free star, or a double star."""
    if "**" in patterns:
        return []
    return [branch for branch in branches if branch not in patterns and not ("*" in patterns and "/" not in branch)]


def _filter_faults(key: object, items: object, branches: list[str], name: str, event: str = "pull_request") -> list[str]:
    """Require string entries and check coverage of all required branches or event types for the watched event."""
    if key not in ("branches", "types"):
        return [f"{name}: {event} filter {render_decoded_key(key)} may skip pull requests to ruleset branches"]
    if isinstance(items, (str, int, float)):
        items = [items]
    if not isinstance(items, list):
        return [f"{name}: {event} {key} must be a string or a list of strings"]
    label = "branch" if key == "branches" else "type"
    faults = [f"{name}: {label} filter entry {render_decoded_key(item)} is not a string; quote it"
              for item in items if not isinstance(item, str)]
    if faults:
        return faults
    if key == "branches" and any(item.startswith("!") for item in items):
        return [f"{name}: a negated pattern in {event} {key} may skip pull requests"]
    listed = set(items)
    if key == "branches":
        missing = _uncovered_branches(branches, listed)
    else:
        missing = [item for item in REQUIRED_TYPES if item not in listed]
    return [f"{name}: {event} {key} miss {', '.join(missing)}"] if missing else []


def _trigger_faults(document: object, branches: list[str], name: str) -> list[str]:
    """Check the parsed on mapping and the filters of the workflow's watched pull-request event.

    A workflow in TARGET_WORKFLOWS or ADVISORY_TARGET_WORKFLOWS watches pull_request_target and refuses pull_request;
    every other workflow watches pull_request and refuses pull_request_target."""
    triggers = document.get("on") if isinstance(document, dict) else None
    if not isinstance(triggers, dict):
        return [f"{name}: write the triggers as a mapping under on:"]
    event = "pull_request_target" if name in TARGET_WORKFLOWS | ADVISORY_TARGET_WORKFLOWS else "pull_request"
    faults = []
    if event == "pull_request" and "pull_request_target" in triggers:
        faults.append(f"{name}: pull_request_target is not pull_request; required checks need pull_request")
    if event == "pull_request_target" and "pull_request" in triggers:
        faults.append(f"{name}: {HEAD_CONTROLLED_PR}")
    if event not in triggers:
        return faults + [f"{name}: no {event} trigger"]
    untyped = dict(UNTYPED_BY_EVENT)[event]
    filters = triggers[event]
    if filters is None:
        return faults + [f"{name}: {untyped}"]
    if not isinstance(filters, dict):
        return faults + [f"{name}: {event} must be null or a mapping of filters"]
    for key, items in filters.items():
        faults.extend(_filter_faults(key, items, branches, name, event))
    if "types" not in filters:
        faults.append(f"{name}: {untyped}")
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


def group_expression_faults(group: str, name: str, keys: tuple[str, ...] = GROUP_KEYS) -> list[str]:
    """Compare the literal text and normalized spans to the one template that keys give."""
    fault = group_template_fault(keys)
    try:
        spans = expression_spans(group)
    except ValueError as error:
        return [f"{name}: {fault}: {error}"]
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
    expected = group_template(keys)
    if name == "pages.yml":
        expected = expected.replace(RUN_ID, "github.ref")
        fault = fault.replace(RUN_ID, "github.ref")
    return [] if "".join(parts) == expected else [f"{name}: {fault}"]


def _read_workflow_text(path: pathlib.Path) -> str:
    """Read a workflow or ruleset through the shared bounded reader `read_config` within `READ_DEADLINE_S`."""
    return read_config(path, deadline_s=READ_DEADLINE_S)


def _concurrency_faults(concurrency: object, name: str, keys: tuple[str, ...] = GROUP_KEYS) -> list[str]:
    """Check the group template and protect Pages pushes from in-progress cancellation."""
    if name == "pages.yml" and (
        not isinstance(concurrency, dict)
        or concurrency.get("cancel-in-progress") != "${{ github.event_name == 'pull_request' }}"
    ):
        return ["pages.yml: only pull requests may cancel an in-progress run"]
    if isinstance(concurrency, str):
        return group_expression_faults(concurrency, name, keys)
    if not isinstance(concurrency, dict):
        return [f"{name}: concurrency must be a group string or a mapping with a group key"]
    if "group" not in concurrency:
        return [f"{name}: missing concurrency group"]
    group = concurrency["group"]
    if not isinstance(group, str):
        return [f"{name}: concurrency group is not a string"]
    return group_expression_faults(group, name, keys)


def _is_workflow_call_only(document: dict) -> bool:
    """Return whether top-level `on` names `workflow_call` as the workflow's sole trigger.

    Accepts `on: workflow_call`, `on: [workflow_call]` and a one-key `on: {workflow_call: ...}` mapping whose value
    is null or a mapping."""
    triggers = document.get("on")
    if triggers == "workflow_call":
        return True
    if isinstance(triggers, list):
        return len(triggers) == 1 and triggers[0] == "workflow_call"
    if isinstance(triggers, dict) and len(triggers) == 1 and "workflow_call" in triggers:
        config = triggers["workflow_call"]
        return config is None or isinstance(config, dict)
    return False


def _top_level_group_faults(document: dict, name: str, keys: tuple[str, ...] = GROUP_KEYS) -> list[str]:
    """Require and validate top-level concurrency, allowing workflow_call-only workflows to omit it."""
    if "concurrency" not in document:
        return [] if _is_workflow_call_only(document) else [f"{name}: missing top-level concurrency"]
    return _concurrency_faults(document["concurrency"], name, keys)


def _group_faults(
    document: object,
    name: str,
    keys: tuple[str, ...] = GROUP_KEYS,
    contexts: Sequence[str] = (),
) -> list[str]:
    """Check top-level concurrency policy and refuse job concurrency outside required-workflow siblings."""
    if not isinstance(document, dict):
        return [f"{name}: missing top-level concurrency"]
    faults = _top_level_group_faults(document, name, keys)
    jobs = document.get("jobs")
    if isinstance(jobs, dict):
        matched = _matching_job_ids(document, name, contexts, allow_concurrency=True) if contexts else frozenset()
        for job_id, job in jobs.items():  # bound: MAX_NODES jobs
            if isinstance(job, dict) and "concurrency" in job:
                if not (matched and isinstance(job_id, str) and job_id not in matched):
                    faults.append(_job_concurrency_fault(name, job_id))
    return faults


def group_faults(
    text: str, name: str, keys: tuple[str, ...] = GROUP_KEYS, *, contexts: Sequence[str] = (),
) -> list[str]:
    """Return a YAML parsing fault or the workflow's concurrency faults against the template for keys."""
    document, faults = _parse_workflow(text, name)
    return faults or _group_faults(document, name, keys, contexts)


def trigger_and_group_faults(
    text: str, branches: list[str], name: str, keys: tuple[str, ...] = GROUP_KEYS,
) -> list[str]:
    """Load one YAML document and report either a parse fault or the trigger and group faults for keys."""
    document, faults = _parse_workflow(text, name)
    return faults or (_trigger_faults(document, branches, name) + _group_faults(document, name, keys))


def _workflow_group_policy(document: dict, filename: str) -> tuple[list[str], str | None]:
    """Check top-level workflow concurrency and name, returning faults and the casefolded group owner if declared."""
    fallback = (WORKFLOWS.relative_to(ROOT) / filename).as_posix()
    name = document.get("name", fallback)
    faults = _top_level_group_faults(document, filename, GROUP_KEYS_BY_WORKFLOW.get(filename, GROUP_KEYS))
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
    sibling_job: _Schema | None = None
    check: Callable[[object], str | None] | None = None


_STRING = _Schema((str,))
_STRINGS = _Schema((list,), item=_STRING)
_PERMISSIONS = _Schema((dict,), keys={"contents": _STRING, "security-events": _STRING})
_SIBLING_PERMISSIONS = _Schema(
    (dict,),
    keys={"contents": _STRING, "id-token": _STRING, "pages": _STRING, "security-events": _STRING},
)
_STEP_KEYS: dict[str, _Schema] = {
    "name": _STRING,
    "if": _STRING,
    "shell": _STRING,
    "run": _STRING,
    "working-directory": _STRING,
    "uses": _Schema((str,), check=_action_value_fault),
    "with": _Schema((dict,), keys={
        "allow-unsafe-pr-checkout": _Schema((bool,)), "build-mode": _STRING, "category": _STRING,
        "fetch-depth": _Schema((int,)), "languages": _STRING, "path": _STRING,
        "persist-credentials": _Schema((bool,)), "python-version": _STRING, "ref": _STRING,
        "repository": _STRING,
    }),
    "env": _Schema((dict,), keys={
        "ARCHIVE_SHA256": _STRING, "BULLSHIFT_LUA_REQUIRED": _STRING, "BULLSHIFT_REQUIRE_GITLEAKS": _STRING,
        "BULLSHIFT_REQUIRE_SEMGREP": _STRING, "BULLSHIFT_REQUIRE_TRIVY": _STRING, "BULLSHIFT_SCOPE_BASE": _STRING,
        "BULLSHIFT_SECRET_SCAN_ROOT": _STRING, "BULLSHIFT_TRIVY_CACHE": _STRING,
        "MESSAGE": _STRING, "RULES_COMMIT": _STRING, "RULES_SHA256": _STRING, "SCAN_REFS": _STRING,
        "TITLE": _STRING, "SITE_REVISION": _STRING,
    }),
}
_REQUIRED_JOB_KEYS: dict[str, _Schema] = {
    "name": _STRING,
    "permissions": _PERMISSIONS,
    "runs-on": _Schema((str,), check=_runner_value_fault),
    "steps": _Schema((list,), item=_Schema((dict,), keys=dict(_STEP_KEYS))),
    "strategy": _Schema((dict,), keys={
        "fail-fast": _Schema((bool,)),
        "matrix": _Schema((dict,), check=_matrix_value_fault, keys={
            "include": _Schema((list,), item=_Schema((dict,), keys={"language": _STRING, "build-mode": _STRING})),
        }),
    }),
    "timeout-minutes": _Schema((int,)),
}
PUSH_ONLY_IF = "github.event_name == 'push'"
CURRENT_PUSH_ONLY_IF = "github.event_name == 'push' && needs.newest.outputs.current == 'true'"
ALLOWED_SIBLING_IFS = (PUSH_ONLY_IF, CURRENT_PUSH_ONLY_IF)
# The leading newline keeps a test edit off the deeper step-level `if` of the build job.
JOB_PUSH_ONLY_LINE = f"\n    if: {PUSH_ONLY_IF}\n"
JOB_CURRENT_PUSH_ONLY_LINE = f"\n    if: {CURRENT_PUSH_ONLY_IF}\n"
SIBLING_PUSH_ONLY_FAULT = (
    "sibling job with environment or write permission must set if to "
    f"{PUSH_ONLY_IF} or {CURRENT_PUSH_ONLY_IF}"
)
SIBLING_GROUP_FAULT = "sibling concurrency group must be a literal without ${{"
SIBLING_CANCEL_FAULT = "sibling cancel-in-progress must not be true"


def _sibling_group_value_fault(value: str) -> str | None:
    """Refuse Actions expressions in a sibling job's concurrency group."""
    if "${{" in value:
        return SIBLING_GROUP_FAULT
    return None


def _sibling_cancel_value_fault(value: bool) -> str | None:
    """Refuse cancel-in-progress: true on a sibling job's concurrency block."""
    if value is True:
        return SIBLING_CANCEL_FAULT
    return None


_SIBLING_OUTPUTS = _Schema((dict,), keys={"current": _STRING})
_SIBLING_CONCURRENCY = _Schema(
    (dict,),
    required=("group",),
    keys={
        "group": _Schema((str,), check=_sibling_group_value_fault),
        "cancel-in-progress": _Schema((bool,), check=_sibling_cancel_value_fault),
    },
)
_SIBLING_JOB_SCHEMA = _Schema((dict,), required=("runs-on", "steps"), keys={
    **_REQUIRED_JOB_KEYS,
    "concurrency": _SIBLING_CONCURRENCY,
    "environment": _Schema((str, dict), keys={"name": _STRING, "url": _STRING}),
    "if": _STRING,
    "needs": _Schema((str, list), item=_STRING),
    "outputs": _SIBLING_OUTPUTS,
    "permissions": _SIBLING_PERMISSIONS,
    "steps": _Schema((list,), item=_Schema((dict,), keys={**_STEP_KEYS, "id": _STRING})),
})
REQUIRED_WORKFLOW_SCHEMA = _Schema((dict,), keys={
    "name": _STRING,
    "on": _Schema((dict,), keys={
        "pull_request": _Schema((dict,), keys={"branches": _STRINGS, "types": _STRINGS}),
        "pull_request_target": _Schema((dict,), keys={"branches": _STRINGS, "types": _STRINGS}),
        "push": _Schema((dict,), keys={"branches": _STRINGS}),
        "merge_group": _Schema((type(None), dict), keys={"types": _STRINGS}),
        "schedule": _Schema((list,), item=_Schema((dict,), keys={"cron": _STRING})),
    }),
    "permissions": _PERMISSIONS,
    "concurrency": _Schema((dict,), keys={"group": _STRING, "cancel-in-progress": _STRING}),
    "jobs": _Schema(
        (dict,),
        job=_Schema((dict,), required=("runs-on", "steps"), keys=_REQUIRED_JOB_KEYS),
        sibling_job=_SIBLING_JOB_SCHEMA,
    ),
})


def _child_schema(parent: _Schema, key: object, required_jobs: frozenset[str] | None = None) -> _Schema | None:
    """Find a listed mapping key or accept a string job ID that fully matches the identifier."""
    if type(key) is not str:
        return None
    if parent.job is not None and JOB_ID.fullmatch(key):
        if required_jobs is not None and key not in required_jobs and parent.sibling_job is not None:
            return parent.sibling_job
        return parent.job
    return parent.keys.get(key) if parent.keys is not None else None


def _schema_value_faults(schema: _Schema, value: object) -> Iterator[str]:
    """Report missing keys and the value-rule fault for a value of an accepted type."""
    for name in schema.required:
        if name not in value:
            yield f"required key {name} is missing"
    if schema.check is not None and (fault := schema.check(value)) is not None:
        yield fault


def _has_write_permission(permissions: object) -> bool:
    """Return True when permissions grants write access in a mapping or write-all shorthand."""
    if isinstance(permissions, str):
        return permissions.strip().lower() == "write-all"
    if not isinstance(permissions, dict):
        return False
    for value in permissions.values():  # bound: MAX_NODES permission entries
        if isinstance(value, str) and value.strip().lower() == "write":
            return True
    return False


def _sibling_push_only_fault(job: dict, workflow_permissions: object) -> str | None:
    """Require an allowed exact push-only if when a sibling deploys or its permissions may allow writes."""
    effective_perms = job["permissions"] if "permissions" in job else workflow_permissions
    if "concurrency" in job and (
        "environment" not in job or not isinstance(effective_perms, dict) or effective_perms.get("pages") != "write"
    ):
        return SIBLING_PUSH_ONLY_FAULT
    if effective_perms is not None and "environment" not in job and not _has_write_permission(effective_perms):
        return None
    job_if = job.get("if")
    if type(job_if) is str and job_if in ALLOWED_SIBLING_IFS:
        return None
    return SIBLING_PUSH_ONLY_FAULT


def _sibling_policy(job: dict, document: dict) -> str | None:
    """Restrict deployment and write-capable siblings to explicit pushes on main."""
    inherited = document.get("permissions")
    fault = _sibling_push_only_fault(job, inherited)
    if fault:
        return fault
    perms = job.get("permissions", inherited)
    if "environment" in job or perms is None or _has_write_permission(perms):
        events = document.get("on")
        if not isinstance(events, dict) or events.get("push") != {"branches": ["main"]}:
            return "deployment requires a push filter for main alone"
    return None


def _walk_schema(
    document: dict | None,
    source: YamlSource,
    filename: str,
    required_jobs: frozenset[str] | None = None,
) -> list[str]:
    """Check decoded values in source order and report explicit tags even below rejected keys."""
    faults = []
    accepted = {}
    for path, key, node in _source_nodes(source):  # bound: source.node_count nodes
        for tagged_node in (key, node):  # bound: two nodes per entry
            if tagged_node in source.tags:
                faults.append(_shape_fault(filename, path, tagged_node, f"explicit YAML tags are {OUTSIDE_ALLOW_LIST}"))
        if document is None:
            continue
        if not path:
            schema, value = REQUIRED_WORKFLOW_SCHEMA, document
        elif path[:-1] in accepted:
            parent_schema, parent = accepted[path[:-1]]
            index = source.keys[key] if key is not None else path[-1]
            schema = (
                parent_schema.item if key is None else _child_schema(parent_schema, index, required_jobs)
            )
            if filename == "pages.yml" and len(path) == 3:
                if _source_location(path) == "jobs.build.outputs":
                    schema = _Schema((dict,), keys={"revision": _STRING})
                elif _source_location(path) == "jobs.build.steps":
                    schema = _Schema((list,), item=_Schema((dict,), keys={**_STEP_KEYS, "id": _STRING}))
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
        for reason in _schema_value_faults(schema, value):  # bound: required keys + one check
            faults.append(_shape_fault(filename, path, node, reason))
        if schema is _SIBLING_JOB_SCHEMA and isinstance(document, dict):
            sibling_fault = _sibling_policy(value, document)
            if sibling_fault is not None:
                faults.append(_shape_fault(filename, path, node, sibling_fault))
        accepted[path] = schema, value
    return faults


def _add_group_owner(owners: dict[str, list[str]], name: str, filename: str, faults: list[str]) -> None:
    """Report all existing owners of the group before registering this workflow."""
    existing = owners.setdefault(name, [])
    for other in existing:
        faults.append(f"{other} and {filename}: concurrency groups collide for github.workflow {name!r}")
    existing.append(filename)


def _matching_job_ids(
    document: dict, filename: str, contexts: Sequence[str], *, allow_concurrency: bool = False,
) -> frozenset[str]:
    """Return the string IDs of jobs in document whose rendered names match at least one required context."""
    jobs = document.get("jobs")
    if not isinstance(jobs, dict):
        return frozenset()
    matched: set[str] = set()
    for job_id, job in jobs.items():  # bound: MAX_NODES jobs
        if not isinstance(job, dict) or not isinstance(job_id, str):
            continue
        result = _job_pattern_or_fault(filename, job_id, job, allow_concurrency=allow_concurrency)
        if isinstance(result, re.Pattern) and any(result.fullmatch(ctx) for ctx in contexts):
            matched.add(job_id)
    return frozenset(matched)


def _workflow_job_patterns_and_faults(
    document: dict, filename: str, sibling_ids: frozenset[str],
) -> tuple[list[re.Pattern[str]], list[str]]:
    """Render job patterns and faults, allowing job-level concurrency only on sibling_ids."""
    jobs = document.get("jobs")
    if not isinstance(jobs, dict):
        return [], []
    patterns: list[re.Pattern[str]] = []
    faults: list[str] = []
    for job_id, job in jobs.items():  # bound: MAX_NODES jobs
        if not isinstance(job, dict):
            continue
        allow_conc = isinstance(job_id, str) and job_id in sibling_ids
        result = _job_pattern_or_fault(filename, job_id, job, allow_concurrency=allow_conc)
        if isinstance(result, str):
            faults.append(result)
        elif result is not None:
            patterns.append(result)
    return patterns, faults


def _workflow_match(
    document: object, source: YamlSource, filename: str, contexts: list[str], *, strict: bool
) -> tuple[str | None, set[str], list[str], list[str], list[str]]:
    """Return the group owner, matching contexts and the workflow, job and shape faults."""
    if not isinstance(document, dict):
        return None, set(), [], [], []  # Actionlint reports a malformed workflow root.
    workflow_faults, group_name = _workflow_group_policy(document, filename)
    all_matched_ids = (
        _matching_job_ids(document, filename, contexts, allow_concurrency=True)
        if not workflow_faults
        else frozenset()
    )
    jobs_map = document.get("jobs")
    sibling_ids = (
        frozenset(jid for jid in jobs_map if isinstance(jid, str) and jid not in all_matched_ids)
        if all_matched_ids and isinstance(jobs_map, dict)
        else frozenset()
    )
    patterns, job_faults = _workflow_job_patterns_and_faults(document, filename, sibling_ids)
    found = set() if workflow_faults else {
        context for context in contexts if any(pattern.fullmatch(context) for pattern in patterns)
    }
    inspect_schema = bool(all_matched_ids)
    matched_ids = all_matched_ids if inspect_schema and strict else None
    shape_faults = _walk_schema(document if strict else None, source, filename, matched_ids) if inspect_schema else []
    return group_name if strict else None, found, workflow_faults, job_faults, shape_faults


def _inspect_workflow(
    text: str, filename: str, contexts: list[str]
) -> tuple[object, list[str], str | None, set[str], list[str], list[str], list[str]]:
    """Prefer strict candidacy and retain source shape diagnostics when strict decoding fails."""
    source = YamlSource()
    document, parse_faults = _parse_workflow(text, filename, source)
    strict_faults = []
    if _strict_needed(source):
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


def _composed_root(text: str) -> yaml.Node | None:
    """Return the shared loader's composed tree of text, or None when the loader cannot compose it.

    The tree survives a construction fault such as a duplicate key, so step blocks stay readable for the checks that
    report that fault themselves; a scanner, parser, anchor or bound fault leaves no tree."""
    source = YamlSource()
    try:
        load_unique_yaml(text, source=source)
    except (YAMLError, RecursionError, ValueError, LookupError, AttributeError, OverflowError):
        # The workflow checks report the loader fault; this reader needs only the composed tree.
        return source.root
    return source.root


def _step_sequences(root: yaml.Node | None, *, all_jobs: bool) -> list[yaml.SequenceNode]:
    """Return the composed `jobs.<id>.steps` sequences in document order, only the first one unless all_jobs."""
    jobs = _mapping_child(root, "jobs")
    found: list[yaml.SequenceNode] = []
    for _key, job in jobs.value if isinstance(jobs, yaml.MappingNode) else []:  # bound: MAX_NODES jobs
        steps = _mapping_child(job, "steps")
        if isinstance(steps, yaml.SequenceNode):
            found.append(steps)
            if not all_jobs:
                break
    return found


def _end_line(lines: list[str], mark: yaml.Mark) -> int:
    """Return the 0-based exclusive end line of a node: its end mark's line when only indentation precedes the mark
    (the mark is the next token's start), else the line after it."""
    before = lines[mark.line][:mark.column] if mark.line < len(lines) else ""
    return mark.line if before.strip() == "" else mark.line + 1


def numbered_steps(lines: list[str], *, all_jobs: bool = False) -> list[list[tuple[int, str]]]:
    """Return `(line_number, line)` step blocks of the first job's `steps` sequence, or of every job's with all_jobs.

    The blocks come from the shared loader's composed tree (`_composed_root`: kept through a duplicate key, none when
    the text does not compose). A step block runs from its item's first line to the line before the next item, and the
    last block to the line before the next token after the sequence, so comment and blank lines after a step's keys
    join that step. An empty sequence (`steps: []`) gives no block. Raises ValueError when `lines` exceeds
    `MAX_LINES`."""
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow line count {len(lines)} exceeds {MAX_LINES}")
    blocks: list[list[tuple[int, str]]] = []
    for sequence in _step_sequences(_composed_root("\n".join(lines)), all_jobs=all_jobs):  # bound: MAX_NODES lists
        if not sequence.value:
            continue
        starts = [item.start_mark.line for item in sequence.value]  # bound: MAX_NODES items
        ends = [*starts[1:], _end_line(lines, sequence.end_mark)]
        blocks.extend(
            [(number + 1, lines[number]) for number in range(start, min(max(end, start + 1), len(lines)))]
            for start, end in zip(starts, ends, strict=True)  # bound: MAX_NODES items
        )
    return blocks


def workflow_steps(lines: list[str], *, all_jobs: bool = False) -> list[str]:
    """Return the `numbered_steps` blocks as text, one string per step with its lines joined by newlines."""
    return [
        "\n".join(line for _number, line in step)  # bound: MAX_LINES lines
        for step in numbered_steps(lines, all_jobs=all_jobs)  # bound: MAX_NODES steps
    ]


def with_lines(step: str) -> list[str]:
    """Return the source line of each key of a step block's `with` mapping, in order; comment lines are no keys.

    The block is composed alone by the shared loader; a block it cannot compose, a block that is not a one-step
    sequence of a mapping, or a `with` value that is not a mapping returns `[]`. Raises ValueError when the block
    exceeds `MAX_LINES`."""
    lines = step.splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow step line count {len(lines)} exceeds {MAX_LINES}")
    root = _composed_root(step)
    item = root.value[0] if isinstance(root, yaml.SequenceNode) and len(root.value) == 1 else None
    inputs = _mapping_child(item, "with")
    if not isinstance(inputs, yaml.MappingNode):
        return []
    return [lines[key.start_mark.line] for key, _value in inputs.value]  # bound: MAX_NODES keys


def _is_checkout(step: object) -> bool:
    """Return whether a decoded step's string `uses` names `actions/checkout` before `@`."""
    uses = step.get("uses") if isinstance(step, dict) else None
    return isinstance(uses, str) and uses.split("@", 1)[0] == CHECKOUT_ACTION


def step_label(step: object, index: int) -> str:
    """Return `steps[index] (<name>)` when the decoded step has a string `name`, else `steps[index]`."""
    name = step.get("name") if isinstance(step, dict) else None
    return f"steps[{index}] ({name})" if isinstance(name, str) else f"steps[{index}]"


def is_default_checkout(inputs: object) -> bool:
    """Return True when decoded checkout inputs are absent or a mapping without `repository` and `ref`.

    Any other `with` value is not a default self-checkout, so it needs the opt-in flag (fails closed)."""
    if inputs is None:
        return True
    return isinstance(inputs, dict) and not CUSTOM_CHECKOUT_KEYS & inputs.keys()


def _step_pairs(document: object, root: yaml.Node | None) -> list[tuple[object, yaml.Node]]:
    """Pair each decoded `jobs.<id>.steps` item of every job with its composed node, in document order."""
    jobs = document.get("jobs") if isinstance(document, dict) else None
    decoded = [
        job["steps"]
        for job in (jobs.values() if isinstance(jobs, dict) else [])  # bound: MAX_NODES jobs
        if isinstance(job, dict) and isinstance(job.get("steps"), list)
    ]
    sequences = _step_sequences(root, all_jobs=True)
    return [
        pair
        for steps, sequence in zip(decoded, sequences, strict=True)  # bound: MAX_NODES jobs
        for pair in zip(steps, sequence.value, strict=True)  # bound: MAX_NODES steps
    ]


def stray_checkout_faults(source: YamlSource, uses_nodes: set[yaml.Node], name: str) -> list[str]:
    """Return one fault per source line holding a key or value naming `actions/checkout` outside `uses_nodes`."""
    numbers = sorted({
        scalar.start_mark.line + 1
        for _path, key, node in _source_nodes(source)  # bound: source.node_count nodes
        for scalar in (key, node)
        if isinstance(scalar, yaml.ScalarNode) and CHECKOUT_ACTION in scalar.value and scalar not in uses_nodes
    })
    return [
        f"{name}:{number}: {CHECKOUT_ACTION} outside a step uses: line; "
        "place checkout steps under `    steps:` with `      - ` items"
        for number in numbers  # bound: MAX_LINES lines
    ]


def starts_on_pull_request_target(lines: list[str], name: str) -> bool:
    """Return whether the parsed top-level `on:` mapping of lines declares `pull_request_target`.

    Text that does not parse, or has no `on:` mapping, starts on no pull_request_target trigger here; the trigger
    check reports why."""
    document, faults = _parse_workflow("\n".join(lines), name)
    triggers = document.get("on") if not faults and isinstance(document, dict) else None
    return isinstance(triggers, dict) and "pull_request_target" in triggers


def target_checkout_faults(text: str, name: str) -> list[str]:
    """Return stray-reference and missing-opt-in checkout faults for a `pull_request_target` workflow.

    Texts above `MAX_LINES` return the line-bound fault, a text the shared loader refuses returns its fault, and a
    decoded document whose top-level `on` mapping has no `pull_request_target` returns `[]`. Decisions read the strict
    decode when the text holds explicit tags (`_strict_policy_document`: `!!bool true` is True, a quoted or `!!str`
    "true" stays a string), and source nodes give the lines. Each step of every job
    whose `uses` names `actions/checkout` and whose `with` is not a default self-checkout (`is_default_checkout`) must
    set `allow-unsafe-pr-checkout` to true, else one fault names the step (`step_label`); `stray_checkout_faults`
    then faults every other key or value naming `actions/checkout`, once per source line."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    source = YamlSource()
    document, faults = _parse_workflow(text, name, source)
    if not faults:
        document, faults = _strict_policy_document(document, source, name)
    if faults:
        return faults
    triggers = document.get("on") if isinstance(document, dict) else None
    if not (isinstance(triggers, dict) and "pull_request_target" in triggers):
        return []
    uses_nodes: set[yaml.Node] = set()
    for index, (step, node) in enumerate(_step_pairs(document, source.root)):  # bound: MAX_NODES steps
        if not _is_checkout(step):
            continue
        uses_nodes.add(_mapping_child(node, "uses"))
        inputs = step.get("with")
        opted_in = isinstance(inputs, dict) and inputs.get(UNSAFE_CHECKOUT_KEY) is True
        if not is_default_checkout(inputs) and not opted_in:
            faults.append(
                f"{name}: {step_label(step, index)} sets repository or ref without {UNSAFE_CHECKOUT_KEY}: true; "
                "actions/checkout refuses a fork pull request head under pull_request_target without that flag"
            )
    return faults + stray_checkout_faults(source, uses_nodes, name)


def _standards_fault(error: Exception) -> ValueError:
    """Name the 1-based `.standards.yaml` line of a loader error's problem mark."""
    mark = getattr(error, "problem_mark", None)
    where = f":{mark.line + 1}" if mark is not None else ""
    return ValueError(f".standards.yaml{where}: {getattr(error, 'problem', None) or error}")


def _mapping_child(node: object, key: str) -> yaml.Node | None:
    """Return the value node of a composed mapping node's scalar key that decodes to `key`."""
    if not isinstance(node, yaml.MappingNode):
        return None
    for key_node, value_node in node.value:  # bound: MAX_NODES composed pairs
        if isinstance(key_node, yaml.ScalarNode) and key_node.value == key:
            return value_node
    return None


def declared_status_contexts(lines: list[str]) -> list[str]:
    """Return the check names of `overrides.branch_protection.status_contexts` from `.standards.yaml` lines.

    The text is decoded by `load_unique_yaml`, strictly when it holds explicit tags (`construct_strict_yaml`, so
    `!!int 42` stays an integer while a quoted or `!!str` 42 is the name "42"), and source nodes give the lines; above
    `MAX_LINES`, a YAML or duplicate-key fault raises `ValueError` naming the 1-based line. A missing or non-mapping
    parent, a missing key or a null value return `[]`. Any other value must be a sequence of `CHECK_NAME` strings (no
    `${{`, no whitespace but inner spaces); else `ValueError` names the value or item line."""
    if len(lines) > MAX_LINES:
        raise ValueError(f".standards.yaml line count {len(lines)} exceeds {MAX_LINES}")
    source = YamlSource()
    try:
        value = load_unique_yaml("\n".join(lines), source=source)
        if _strict_needed(source):
            value = construct_strict_yaml(source)
    except (YAMLError, RecursionError, ValueError, LookupError, AttributeError, OverflowError) as error:
        raise _standards_fault(error) from error
    node = source.root
    for key in STANDARDS_PATH:  # bound: three path keys
        if not isinstance(value, dict) or key not in value:
            return []
        node, value = _mapping_child(node, key), value[key]
    if value is None:
        return []
    if not isinstance(value, list) or not isinstance(node, yaml.SequenceNode):
        raise ValueError(f".standards.yaml:{node.start_mark.line + 1}: write status_contexts as a list of check names")
    for item, item_node in zip(value, node.value, strict=True):  # bound: MAX_NODES items
        if not isinstance(item, str) or CHECK_NAME.fullmatch(item) is None:
            raise ValueError(
                f".standards.yaml:{item_node.start_mark.line + 1}: unsupported status_contexts item; "
                "write a check name without ${{, tabs or surrounding spaces"
            )
    return value


def target_check_faults(
    name: str, workflow_text: str, contexts: list[str], declared: list[str]
) -> list[str]:
    """Return missing-ruleset, undeclared and expression-name faults for a `TARGET_WORKFLOWS` workflow.

    Texts above `MAX_LINES` return the line-bound fault, workflows outside `TARGET_WORKFLOWS` return `[]`, a text the
    shared loader refuses returns its fault, and a target workflow whose `jobs` hold no string `name` returns a
    missing-name fault. Otherwise each job without a string `name` faults first, since its check would carry the job
    id; each job `name` containing `${{` faults as unexpandable; every other job `name` must appear in `contexts`
    (`.github/rulesets/main.json`) and in `declared` (`.standards.yaml` `overrides.branch_protection.status_contexts`),
    ruleset fault first."""
    lines = workflow_text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    if name not in TARGET_WORKFLOWS:
        return []
    try:
        checks = job_names(lines, include_ids=False)
    except ValueError as error:
        return [f"{name}: {error}"]
    if not checks:
        return [f"{name}: no job name: under jobs:"]
    faults = [
        f'{name}: job "{job_id}" has no name:; its required check would be the job id'
        for job_id in unnamed_jobs(lines)
    ]
    for check in checks:  # bound: MAX_NODES job names
        if "${{" in check:
            faults.append(f'{name}: job name "{check}" contains ${{{{; expression check names cannot be declared')
            continue
        if check not in contexts:
            faults.append(f'{name}: required check "{check}" missing from .github/rulesets/main.json')
        if check not in declared:
            faults.append(
                f'{name}: required check "{check}" not declared in '
                ".standards.yaml overrides.branch_protection.status_contexts"
            )
    return faults


def advisory_check_faults(name: str, workflow_text: str, contexts: list[str], declared: list[str]) -> list[str]:
    """Return faults for an `ADVISORY_TARGET_WORKFLOWS` job whose check name is, or could render to, a required one.

    Other workflows return `[]`; a text above `MAX_LINES` or refused by the loader returns that fault. An unnamed job
    is judged by its id, which its check carries. `contexts` are the ruleset's checks and `declared` those of
    `.standards.yaml`."""
    if name not in ADVISORY_TARGET_WORKFLOWS:
        return []
    lines = workflow_text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    try:
        checks = job_names(lines, include_ids=False) + unnamed_jobs(lines)
    except ValueError as error:
        return [f"{name}: {error}"]
    faults = []
    for check in checks:  # bound: MAX_NODES jobs
        if "${{" in check:
            faults.append(f'{name}: advisory job name "{check}" contains ${{{{; write a literal name')
            continue
        for names, place in ((contexts, ".github/rulesets/main.json"), (declared, ".standards.yaml")):  # bound: two
            if check in names:
                faults.append(
                    f'{name}: advisory job "{check}" is in {place}; '
                    f"move {name} to TARGET_WORKFLOWS when the check becomes required"
                )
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

# Every key main's pull_request_target, scan and checkout workflows added to the schema, at its place.
SCHEMA_KEYS_FIXTURE = f"""name: Scan
'on':
  pull_request_target:
    branches: [main]
    types: [opened]
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{'a' * 40}
        with:
          repository: owner/data
          ref: {'b' * 40}
          path: data
          allow-unsafe-pr-checkout: true
      - run: echo scan
        working-directory: data
        env:
          BULLSHIFT_SECRET_SCAN_ROOT: data
          BULLSHIFT_TRIVY_CACHE: cache
          SCAN_REFS: main
          RULES_COMMIT: c
          RULES_SHA256: d
          BULLSHIFT_REQUIRE_SEMGREP: '1'
          BULLSHIFT_REQUIRE_TRIVY: '1'
"""


def _schema_walk_faults(text: str, filename: str = "fixture.yml") -> list[str]:
    """Return the parse faults of text, else the schema faults of its strictly decoded document."""
    source = YamlSource()
    faults = _parse_workflow(text, filename, source)[1]
    return faults or _walk_schema(construct_strict_yaml(source), source, filename)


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


requires_pages_replay = unittest.skipUnless(
    os.name == "posix" and all(shutil.which(tool) for tool in ("bash", "git", "timeout")),
    "Pages script replay requires POSIX bash, git and timeout",
)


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

    def test_lua_required_environment_scope_and_type(self) -> None:
        """Check the live Lua workflow and refuse job env and integer step flags."""
        job = FIXTURE_JOB | {"env": {"BULLSHIFT_LUA_REQUIRED": "1"}}
        self.assertEqual(_schema_walk_faults(_workflow_source(jobs={"lua": job})), [
            f"fixture.yml:1: jobs.lua.env: key is {OUTSIDE_ALLOW_LIST}",
        ])
        step = {"run": "make test", "env": {"BULLSHIFT_LUA_REQUIRED": 1}}
        job = FIXTURE_JOB | {"steps": [step]}
        self.assertEqual(_schema_walk_faults(_workflow_source(jobs={"lua": job})), [
            f"fixture.yml:1: jobs.lua.steps[0].env.BULLSHIFT_LUA_REQUIRED: integer is {OUTSIDE_ALLOW_LIST}; "
            "the schema lists string",
        ])
        self.assertEqual(_schema_walk_faults(_read_workflow_text(WORKFLOWS / "lua.yml"), "lua.yml"), [])

    def test_live_semgrep_and_trivy_workflows_pass_the_decoded_schema(self) -> None:
        """Require the scan workflows main added to pass the schema with their environment and directory keys."""
        for filename in ("semgrep.yml", "trivy.yml"):
            with self.subTest(filename=filename):
                source = YamlSource()
                self.assertEqual(_parse_workflow(_read_workflow_text(WORKFLOWS / filename), filename, source)[1], [])
                self.assertEqual(_walk_schema(construct_strict_yaml(source), source, filename), [])

    def test_live_pages_workflow_passes_schema_and_keeps_deploy_keys_off_build(self) -> None:
        """Require pages.yml to pass with Site build required while refusing sibling-only keys on build."""
        text = _read_workflow_text(WORKFLOWS / "pages.yml")
        source = YamlSource()
        self.assertEqual(_parse_workflow(text, "pages.yml", source)[1], [])
        doc = construct_strict_yaml(source)
        self.assertEqual(_walk_schema(doc, source, "pages.yml", frozenset({"build"})), [])
        self.assertEqual(required_workflow_faults({"pages.yml": text}, ["main", "lts-*"], ["Site build"]), [])
        with mock.patch(f"{__name__}._staged_workflow_findings", return_value={}):
            float_py, count = re.subn("(?m)^( +python-version: )['\"]([0-9]+\\.[0-9]+)['\"]$", r"\1\2", text)
            self.assertEqual(count, 1)
            self.assertEqual(
                required_workflow_faults({"pages.yml": float_py}, ["main"], ["Site build"]),
                [
                    f"pages.yml:59: jobs.build.steps[2].with.python-version: float is {OUTSIDE_ALLOW_LIST}; "
                    "the schema lists string",
                    "required checks no workflow holds: Site build",
                ],
            )
            guarded_build = text.replace("    name: Site build\n", "    name: Site build\n    if: true\n", 1)
            self.assertIn(
                f"pages.yml:27: jobs.build.if: key is {OUTSIDE_ALLOW_LIST}",
                required_workflow_faults({"pages.yml": guarded_build}, ["main"], ["Site build"]),
            )
            outputs_on_build = text.replace("      revision: ", "      current: ", 1)
            self.assertIn(
                f"pages.yml:97: jobs.build.outputs.current: key is {OUTSIDE_ALLOW_LIST}",
                required_workflow_faults({"pages.yml": outputs_on_build}, ["main"], ["Site build"]),
            )
            unlisted_output = text.replace(
                "      current: ${{ steps.newest.outputs.current }}\n",
                "      other: ${{ steps.newest.outputs.current }}\n",
                1,
            )
            self.assertIn(
                f"pages.yml:107: jobs.newest.outputs.other: key is {OUTSIDE_ALLOW_LIST}",
                required_workflow_faults({"pages.yml": unlisted_output}, ["main"], ["Site build"]),
            )
            sibling_coe = text.replace("    name: Deploy to GitHub Pages\n",
                                       "    name: Deploy to GitHub Pages\n    continue-on-error: true\n", 1)
            self.assertIn(
                f"pages.yml:137: jobs.deploy.continue-on-error: key is {OUTSIDE_ALLOW_LIST}",
                required_workflow_faults({"pages.yml": sibling_coe}, ["main"], ["Site build"]),
            )

    def test_pages_queue_only_cancels_pull_requests(self) -> None:
        """Reject a stale checkout, per-run push groups and cancelling a deployment in progress."""
        doc = load_unique_yaml(_read_workflow_text(WORKFLOWS / "pages.yml"))
        queue = doc["concurrency"]
        self.assertEqual(_concurrency_faults(queue, "pages.yml"), [])
        for bad in (True, "${{ true }}", "${{ github.event_name == 'push' }}"):
            with self.subTest(cancel=bad):
                self.assertTrue(_concurrency_faults({**queue, "cancel-in-progress": bad}, "pages.yml"))
        self.assertTrue(group_expression_faults(queue["group"].replace("github.ref", "github.run_id"), "pages.yml"))
        source = next(step for step in doc["jobs"]["build"]["steps"] if step.get("id") == "source")
        self.assertEqual(source["with"]["ref"], "${{ github.sha }}")

    def test_pages_deploy_requires_only_main(self) -> None:
        """A push-only job with write authority needs an exact main branch filter."""
        text = _read_workflow_text(WORKFLOWS / "pages.yml")
        push = "  push:\n    branches: ['main']\n"
        for rule in (
            "", "  push: {}\n", "  push:\n    branches: ['**']\n", "  push:\n    branches: ['main', 'topic']\n",
        ):
            with self.subTest(rule=rule):
                modified = text.replace(push, rule, 1)
                line = modified.splitlines().index("    name: Deploy to GitHub Pages") + 1
                self.assertEqual(required_workflow_faults({"pages.yml": modified}, ["main"], ["Site build"]), [
                    f"pages.yml:{line}: jobs.deploy: deployment requires a push filter for main alone",
                    "required checks no workflow holds: Site build",
                ])

    def test_sibling_main_filter_follows_effective_permissions(self) -> None:
        """Each trigger needs main independently. A read-only sibling does not."""
        read = {"contents": "read"}
        write = {"pages": "write"}
        for job, workflow in (
            ({"environment": "github-pages"}, {"permissions": read}),
            ({"permissions": write}, {"permissions": read}),
            ({}, {"permissions": write}),
            ({}, {}),
        ):
            with self.subTest(job=job, workflow=workflow):
                guarded = {**job, "if": PUSH_ONLY_IF}
                self.assertEqual(_sibling_policy(guarded, workflow), "deployment requires a push filter for main alone")
                self.assertIsNone(_sibling_policy(guarded, {**workflow, "on": {"push": {"branches": ["main"]}}}))
        self.assertIsNone(_sibling_policy({}, {"permissions": read}))
        self.assertIsNone(_sibling_policy({"permissions": read}, {"permissions": write}))

    def test_pages_build_uses_selected_revision_before_upload(self) -> None:
        """A delayed push must select the revision before building the artifact it names."""
        doc = load_unique_yaml(_read_workflow_text(WORKFLOWS / "pages.yml"))
        steps = doc["jobs"]["build"]["steps"]
        keys = (("id", "source"), ("id", "publish_source"), ("name", "Build and check the site"),
                ("name", "Upload Pages artifact"))
        previous = -1
        for key, value in keys:
            matches = [i for i, step in enumerate(steps) if step.get(key) == value]
            self.assertEqual(len(matches), 1, value)
            self.assertGreater(matches[0], previous, value)
            previous = matches[0]

    @requires_pages_replay
    def test_pages_delayed_push_builds_newest_compatible_tree(self) -> None:
        """A delayed push must publish the latest main with the same workflow or fail visibly."""
        doc = load_unique_yaml(_read_workflow_text(WORKFLOWS / "pages.yml"))
        steps = doc["jobs"]["build"]["steps"]
        step = next(s for s in steps if s.get("id") == "publish_source")
        self.assertEqual(step["if"], PUSH_ONLY_IF)
        env = self._pages_git_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            repo = root / "bullshift"
            old, new = self._init_pages_repo(repo, env, "main")
            out = root / "output"
            env.update(GITHUB_OUTPUT=str(out), GITHUB_SERVER_URL=root.as_uri(), GITHUB_REPOSITORY="bullshift")
            for changed in (False, True):
                work = root / str(changed)
                for args in (["clone", "-q", str(repo), str(work)], ["-C", str(work), "switch", "--detach", old]):
                    subprocess.run(["git", *args], env=env, timeout=30, check=True, capture_output=True)
                if changed:
                    workflow = repo / ".github/workflows/pages.yml"
                    workflow.parent.mkdir(parents=True)
                    workflow.write_text("changed", encoding="utf-8")
                    for args in (["add", "."], ["commit", "--no-gpg-sign", "-qm", "workflow change"]):
                        subprocess.run(["git", *args], cwd=repo, env=env, timeout=30, check=True, capture_output=True)
                out.write_text("", encoding="utf-8")
                run = subprocess.run(["bash", "-c", step["run"]], cwd=work, env=env, timeout=30, capture_output=True)
                self.assertEqual(run.returncode == 0, not changed, run.stderr)
                if changed:
                    self.assertIn(b"::error::", run.stdout)
                self.assertEqual(read_config(out), "" if changed else f"revision={new}\n")
                self.assertEqual(read_config(work / "index.md"), "v1\n" if changed else "v2\n")

    def test_pages_sibling_push_guard_permissions_and_build_concurrency(self) -> None:
        """Refuse missing or non-push deploy if, unknown sibling permissions and concurrency on build."""
        text = _read_workflow_text(WORKFLOWS / "pages.yml")
        missing = "required checks no workflow holds: Site build"
        no_if = text.replace(JOB_CURRENT_PUSH_ONLY_LINE, "\n", 1)
        self.assertNotEqual(no_if, text)
        self.assertEqual(
            required_workflow_faults({"pages.yml": no_if}, ["main"], ["Site build"]),
            [f"pages.yml:136: jobs.deploy: {SIBLING_PUSH_ONLY_FAULT}", missing],
        )
        always_if = text.replace(JOB_CURRENT_PUSH_ONLY_LINE, "\n    if: always()\n", 1)
        self.assertNotEqual(always_if, text)
        self.assertEqual(
            required_workflow_faults({"pages.yml": always_if}, ["main"], ["Site build"]),
            [f"pages.yml:136: jobs.deploy: {SIBLING_PUSH_ONLY_FAULT}", missing],
        )
        unknown_perm = text.replace("      pages: write\n", "      deployments: write\n", 1)
        self.assertNotEqual(unknown_perm, text)
        self.assertEqual(
            required_workflow_faults({"pages.yml": unknown_perm}, ["main"], ["Site build"]),
            [f"pages.yml:136: jobs.deploy: {SIBLING_PUSH_ONLY_FAULT}",
             f"pages.yml:142: jobs.deploy.permissions.deployments: key is {OUTSIDE_ALLOW_LIST}", missing],
        )
        build_conc = text.replace(
            "    name: Site build\n",
            "    name: Site build\n    concurrency:\n      group: pages-build\n      cancel-in-progress: false\n",
            1,
        )
        self.assertNotEqual(build_conc, text)
        self.assertEqual(
            required_workflow_faults({"pages.yml": build_conc}, ["main"], ["Site build"]),
            [
                "pages.yml: jobs.build: job-level concurrency is not allowed; use the workflow-level group",
                f"pages.yml:27: jobs.build.concurrency: key is {OUTSIDE_ALLOW_LIST}",
                missing,
            ],
        )
        bad_sibling_conc = text.replace("      cancel-in-progress: false\n", "      cancel-in-progress: 'false'\n", 1)
        with mock.patch(f"{__name__}._staged_workflow_findings", return_value={}):
            self.assertEqual(
                required_workflow_faults({"pages.yml": bad_sibling_conc}, ["main"], ["Site build"]),
                [
                    f"pages.yml:149: jobs.deploy.concurrency.cancel-in-progress: string is {OUTSIDE_ALLOW_LIST}; "
                    "the schema lists boolean",
                    missing,
                ],
            )

    def test_pages_sibling_if_allows_only_the_two_exact_strings(self) -> None:
        """Accept both exact push-only sibling if strings and refuse a prefix match with || always()."""
        text = _read_workflow_text(WORKFLOWS / "pages.yml")
        missing = "required checks no workflow holds: Site build"
        plain_push_if = text.replace(JOB_CURRENT_PUSH_ONLY_LINE, JOB_PUSH_ONLY_LINE, 1)
        self.assertNotEqual(plain_push_if, text)
        self.assertEqual(required_workflow_faults({"pages.yml": plain_push_if}, ["main"], ["Site build"]), [])
        prefix_bypass_if = text.replace(
            JOB_CURRENT_PUSH_ONLY_LINE, "\n    if: github.event_name == 'push' && x || always()\n", 1,
        )
        self.assertNotEqual(prefix_bypass_if, text)
        with mock.patch(f"{__name__}._staged_workflow_findings", return_value={}):
            self.assertEqual(
                required_workflow_faults({"pages.yml": prefix_bypass_if}, ["main"], ["Site build"]),
                [f"pages.yml:136: jobs.deploy: {SIBLING_PUSH_ONLY_FAULT}", missing],
            )

    def test_sibling_concurrency_refuses_expressions_and_cancel_in_progress(self) -> None:
        """Refuse ${{ in a sibling concurrency.group and cancel-in-progress: true while passing live pages.yml."""
        text = _read_workflow_text(WORKFLOWS / "pages.yml")
        missing = "required checks no workflow holds: Site build"
        self.assertEqual(required_workflow_faults({"pages.yml": text}, ["main"], ["Site build"]), [])
        expr_group = text.replace("      group: pages-deploy\n", "      group: pages-${{ github.sha }}\n", 1)
        self.assertNotEqual(expr_group, text)
        self.assertEqual(
            required_workflow_faults({"pages.yml": expr_group}, ["main"], ["Site build"]),
            [f"pages.yml:148: jobs.deploy.concurrency.group: {SIBLING_GROUP_FAULT}", missing],
        )
        cancel_true = text.replace("      cancel-in-progress: false\n", "      cancel-in-progress: true\n", 1)
        self.assertNotEqual(cancel_true, text)
        self.assertEqual(
            required_workflow_faults({"pages.yml": cancel_true}, ["main"], ["Site build"]),
            [f"pages.yml:149: jobs.deploy.concurrency.cancel-in-progress: {SIBLING_CANCEL_FAULT}", missing],
        )

    def test_deploy_queue_requires_authority(self) -> None:
        """A read-only sibling must never displace a Pages deployment."""
        job = {"permissions": {"contents": "read"}, "concurrency": {"group": "pages-deploy"}}
        self.assertIsNotNone(_sibling_push_only_fault(job, {}))
        job["if"] = "github.event_name == 'push'"
        self.assertIsNotNone(_sibling_push_only_fault(job, {}))

    def test_sibling_with_unspecified_permissions_needs_push_guard(self) -> None:
        """Repository defaults can grant writes when neither scope specifies permissions."""
        self.assertEqual(_sibling_push_only_fault({}, None), SIBLING_PUSH_ONLY_FAULT)
        self.assertIsNone(_sibling_push_only_fault({}, {}))
        self.assertIsNone(_sibling_push_only_fault({"permissions": {}}, None))

    def test_sibling_push_only_rule_triggers_on_environment_or_write_alone(self) -> None:
        """Exercise each trigger independently of the deploy concurrency guard."""
        read = {"contents": "read"}
        write = {"pages": "write"}
        for job in (
            {"permissions": write},
            {"environment": "github-pages", "permissions": read},
            {"permissions": "write-all"},
        ):
            with self.subTest(job=job):
                self.assertEqual(_sibling_push_only_fault(job, read), SIBLING_PUSH_ONLY_FAULT)
                self.assertIsNone(_sibling_push_only_fault({**job, "if": PUSH_ONLY_IF}, read))
        self.assertIsNone(_sibling_push_only_fault({"permissions": read}, write))
        self.assertEqual(_sibling_push_only_fault({}, write), SIBLING_PUSH_ONLY_FAULT)
        self.assertIsNone(_sibling_push_only_fault({}, read))

    @staticmethod
    def _pages_git_env() -> dict[str, str]:
        """Build an isolated Git environment with identity in env and global/system config disabled."""
        # bound: len(os.environ) inherited environment variables
        isolated = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
        isolated.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Pages Fixture",
            GIT_AUTHOR_EMAIL="pages@example.invalid",
            GIT_COMMITTER_NAME="Pages Fixture",
            GIT_COMMITTER_EMAIL="pages@example.invalid",
        )
        return isolated

    @staticmethod
    def _init_pages_repo(repo_dir: pathlib.Path, git_env: dict[str, str], branch: str) -> tuple[str, str]:
        """Create a two-commit local Git repository on branch without global config or commit signing."""
        repo_dir.mkdir(parents=True)
        init_commands = (
            ["git", "init", "-q", "--template="],
            ["git", "symbolic-ref", "HEAD", f"refs/heads/{branch}"],
        )
        for cmd in init_commands:  # bound: 2 init commands
            subprocess.run(cmd, cwd=repo_dir, env=git_env, check=True, timeout=30, capture_output=True, text=True)
        shas: list[str] = []
        for idx in (1, 2):  # bound: 2 fixture commits
            (repo_dir / "index.md").write_text(f"v{idx}\n", encoding="utf-8")
            subprocess.run(
                ["git", "add", "--", "index.md"],
                cwd=repo_dir, env=git_env, check=True, timeout=30, capture_output=True, text=True,
            )
            subprocess.run(
                ["git", "commit", "--no-gpg-sign", "-q", "-m", f"Commit {idx}"],
                cwd=repo_dir, env=git_env, check=True, timeout=30, capture_output=True, text=True,
            )
            rev = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=repo_dir, env=git_env, check=True, timeout=30, capture_output=True, text=True,
            )
            shas.append(rev.stdout.strip())
        return shas[0], shas[1]

    def _replay_pages_newest_script(
        self,
        run_script: str,
        parent: pathlib.Path,
        git_env: dict[str, str],
        case_row: tuple[str, str, str, bool, str, bool],
    ) -> None:
        """Run one pages.yml newest-merge script case against a local file:// repository and check outputs."""
        label, repo_rel, sha, ok, expected_out, expect_summary = case_row
        out_path = parent / f"{label}.out"
        sum_path = parent / f"{label}.sum"
        out_path.write_text("", encoding="utf-8")
        sum_path.write_text("", encoding="utf-8")
        env = {
            **git_env,
            "GITHUB_SERVER_URL": parent.as_uri(),
            "GITHUB_REPOSITORY": repo_rel,
            "SITE_REVISION": sha,
            "GITHUB_OUTPUT": str(out_path),
            "GITHUB_STEP_SUMMARY": str(sum_path),
        }
        proc = subprocess.run(
            ["bash", "-c", run_script],
            cwd=parent, env=env, timeout=30, check=False, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        self.assertEqual(read_config(out_path), expected_out)
        self.assertEqual(bool(read_config(sum_path).strip()), expect_summary)
        if not ok:
            self.assertIn("::error::", proc.stdout)

    @requires_pages_replay
    def test_pages_newest_merge_script_matches_deploy_and_checks_main_head(self) -> None:
        """Extract newest run text from pages.yml, assert deploy matches, and replay head/old/missing cases."""
        doc = load_unique_yaml(_read_workflow_text(WORKFLOWS / "pages.yml"))
        jobs = doc["jobs"]
        push = "github.event_name == 'push'"
        self.assertEqual(doc["on"]["push"]["branches"], ["main"])
        self.assertEqual(jobs["newest"]["if"], push)
        self.assertEqual(jobs["newest"]["outputs"]["current"], "${{ steps.newest.outputs.current }}")
        self.assertEqual(jobs["deploy"]["if"], push + " && needs.newest.outputs.current == 'true'")
        self.assertEqual(jobs["deploy"]["concurrency"], {"group": "pages-deploy", "cancel-in-progress": False})
        steps = jobs["build"]["steps"]
        self.assertEqual([s.get("if") for s in steps if s.get("name") == "Upload Pages artifact"], [push])
        builds = [step["run"] for step in steps if step.get("name") == "Build and check the site"]
        self.assertEqual(len(builds), 1)
        install = [line.strip() for line in builds[0].replace("\\\n", "").splitlines() if "pip install" in line]
        self.assertEqual([" ".join(line.split()) for line in install], [
            '"$venv/bin/python" -I -m pip install --require-hashes --only-binary=:all: -r .config/docs/requirements.txt',
        ])
        newest_step = doc["jobs"]["newest"]["steps"][0]
        deploy_step = doc["jobs"]["deploy"]["steps"][0]
        self.assertEqual(newest_step["id"], "newest")
        self.assertEqual(deploy_step["id"], "newest")
        run_script = newest_step["run"]
        self.assertIsInstance(run_script, str)
        self.assertEqual(run_script, deploy_step["run"])
        gate = "steps.newest.outputs.current == 'true'"
        self.assertEqual([step.get("if") for step in doc["jobs"]["deploy"]["steps"]], [None, gate])
        self.assertEqual(doc["jobs"]["newest"]["needs"], "build")
        self.assertEqual(doc["jobs"]["deploy"]["needs"], ["build", "newest"])
        self.assertIn("github.event.pull_request.head.sha || github.ref", doc["concurrency"]["group"])
        checkout = next(step for step in steps if step.get("id") == "source")
        self.assertEqual(checkout["with"]["ref"], "${{ github.sha }}")
        self.assertEqual(jobs["build"]["outputs"]["revision"], "${{ steps.publish_source.outputs.revision }}")
        for step in (newest_step, deploy_step):
            self.assertEqual(step["env"]["SITE_REVISION"], "${{ needs.build.outputs.revision }}")
        git_env = self._pages_git_env()
        with tempfile.TemporaryDirectory() as tmp:
            parent = pathlib.Path(tmp).resolve()
            older_sha, head_sha = self._init_pages_repo(parent / "owner" / "bullshift", git_env, "main")
            self._init_pages_repo(parent / "owner" / "no-main", git_env, "other")
            for repo in ("bullshift", "no-main"):
                subprocess.run(
                    ["git", "branch", "a/refs/heads/main", "HEAD~1"],
                    cwd=parent / "owner" / repo, env=git_env, check=True, timeout=30, capture_output=True,
                )
            cases = (
                ("head", "owner/bullshift", head_sha, True, "current=true\n", False),
                ("older", "owner/bullshift", older_sha, True, "current=false\n", True),
                ("missing_repo", "owner/missing", head_sha, False, "", False),
                ("missing_main", "owner/no-main", head_sha, False, "", False),
            )
            for row in cases:  # bound: 4 script replay cases
                with self.subTest(case=row[0]):
                    self._replay_pages_newest_script(run_script, parent, git_env, row)

    def test_schema_accepts_target_trigger_checkout_inputs_and_scan_keys(self) -> None:
        """Accept every key main's scan workflows added, at its place and with its decoded type."""
        self.assertEqual(_schema_walk_faults(SCHEMA_KEYS_FIXTURE), [])

    def test_schema_refuses_wrong_types_and_near_miss_keys_for_added_keys(self) -> None:
        """Refuse a wrong decoded type and a near-miss spelling of each added key group."""
        steps = "jobs.scan.steps"
        cases = (
            ("    types: [opened]\n", "    types: opened\n",
             f"fixture.yml:5: on.pull_request_target.types: string is {OUTSIDE_ALLOW_LIST}; the schema lists sequence"),
            ("  pull_request_target:\n", "  pull_request_targets:\n",
             f"fixture.yml:3: on.pull_request_targets: key is {OUTSIDE_ALLOW_LIST}"),
            ("allow-unsafe-pr-checkout: true", "allow-unsafe-pr-checkout: 'true'",
             f"fixture.yml:15: {steps}[0].with.allow-unsafe-pr-checkout: string is {OUTSIDE_ALLOW_LIST}; "
             "the schema lists boolean"),
            ("allow-unsafe-pr-checkout: true", "allow-unsafe-pr-checkouts: true",
             f"fixture.yml:15: {steps}[0].with.allow-unsafe-pr-checkouts: key is {OUTSIDE_ALLOW_LIST}"),
            ("repository: owner/data", "repository: [owner/data]",
             f"fixture.yml:12: {steps}[0].with.repository: sequence is {OUTSIDE_ALLOW_LIST}; the schema lists string"),
            ("working-directory: data", "working-directory: 1",
             f"fixture.yml:17: {steps}[1].working-directory: integer is {OUTSIDE_ALLOW_LIST}; "
             "the schema lists string"),
            ("working-directory: data", "working-dir: data",
             f"fixture.yml:17: {steps}[1].working-dir: key is {OUTSIDE_ALLOW_LIST}"),
            ("SCAN_REFS: main", "SCAN_REFS: [main]",
             f"fixture.yml:21: {steps}[1].env.SCAN_REFS: sequence is {OUTSIDE_ALLOW_LIST}; the schema lists string"),
            ("SCAN_REFS: main", "SCAN_REF: main",
             f"fixture.yml:21: {steps}[1].env.SCAN_REF: key is {OUTSIDE_ALLOW_LIST}"),
        )
        for old, new, fault in cases:
            with self.subTest(new=new):
                edited = SCHEMA_KEYS_FIXTURE.replace(old, new, 1)
                self.assertNotEqual(edited, SCHEMA_KEYS_FIXTURE)
                self.assertEqual(_schema_walk_faults(edited), [fault])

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
        for key, value in (("if", "github.event_name == 'push'"), ("if", "github.event.pull_request.draft != true"),
                           ("continue-on-error", "true")):
            with self.subTest(key=key, value=value):
                text = baseline.replace("    runs-on:", f"    {key}: {value}\n    runs-on:", 1)
                self.assertEqual(required_workflow_faults({"fixture.yml": text}, [], contexts), [
                    f"fixture.yml:10: jobs.reuse.{key}: key is outside the required-workflow allow-list",
                    "required checks no workflow holds: REUSE lint",
                ])
                optional = text.replace("name: REUSE\n", "name: Optional\n").replace("name: REUSE lint", "name: Extra")
                self.assertEqual(required_workflow_faults({"optional.yml": optional, "fixture.yml": baseline},
                                                          [], contexts), [])

    def test_continue_on_error_refused_on_required_steps_and_jobs(self) -> None:
        """A required gate must fail its job when a step fails.

        Refuse the continue-on-error key on both the step and the job for every
        value, including false, true and ${{ true }}. Optional workflows may use it.
        The preceding test covers true on the job.
        """
        contexts = ["REUSE lint"]
        for path, line, anchor, indent, values in (
            ("jobs.reuse.steps[0]", 13, "run:", "        ", ("true", "false", "${{ true }}")),
            ("jobs.reuse", 10, "runs-on:", "    ", ("false", "${{ true }}")),
        ):
            for value in values:
                with self.subTest(path=path, value=value):
                    text = REUSE_FIXTURE.replace(anchor, f"continue-on-error: {value}\n{indent}{anchor}", 1)
                    self.assertEqual(required_workflow_faults({"fixture.yml": text}, [], contexts), [
                        f"fixture.yml:{line}: {path}.continue-on-error: "
                        "key is outside the required-workflow allow-list",
                        "required checks no workflow holds: REUSE lint",
                    ])
                    optional = text.replace("name: REUSE\n", "name: Optional\n")
                    optional = optional.replace("name: REUSE lint", "name: Extra")
                    workflows = {"optional.yml": optional, "fixture.yml": REUSE_FIXTURE}
                    self.assertEqual(required_workflow_faults(workflows, [], contexts), [])

    def test_listing_continue_on_error_restores_required_step_credit(self) -> None:
        """Allow true, false and ${{ true }} on a required job's step by extending only the step schema."""
        job = REQUIRED_WORKFLOW_SCHEMA.keys["jobs"].job
        steps = job.keys["steps"]
        step = steps.item._replace(keys={**steps.item.keys, "continue-on-error": _Schema((bool, str))})
        with mock.patch.dict(job.keys, {"steps": steps._replace(item=step)}):
            for value in ("true", "false", "${{ true }}"):
                with self.subTest(value=value):
                    text = REUSE_FIXTURE.replace("run:", f"continue-on-error: {value}\n        run:", 1)
                    self.assertNotEqual(text, REUSE_FIXTURE)
                    self.assertEqual(required_workflow_faults({"fixture.yml": text}, [], ["REUSE lint"]), [])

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
        """Check groups even when no job name holds a required context, allowing workflow_call-only to omit it."""
        job_tail = "jobs: {build: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}}"
        cases = (
            ("push", _workflow_source(concurrency=f"{K}-extra"), GROUP_TEMPLATE_FAULT),
            ("null_group", _workflow_source(concurrency={"group": None}), "concurrency group is not a string"),
            ("push_no_group", f"on: push\n{job_tail}", "missing top-level concurrency"),
            ("pr_no_group", f"on: pull_request\n{job_tail}", "missing top-level concurrency"),
        )
        for label, source, fault in cases:
            with self.subTest(case=label):
                self.assertEqual(required_workflow_faults({"optional.yml": source}, [], []), [f"optional.yml: {fault}"])
        self.assertEqual(required_workflow_faults({"called.yml": f"on: workflow_call\n{job_tail}"}, [], []), [])
        source = _workflow_source(concurrency="invalid")
        self.assertEqual(required_workflow_faults({"required.yml": source}, [], ["build"]), [
            f"required.yml: {GROUP_TEMPLATE_FAULT}", "required checks no workflow holds: build",
        ])

    def test_workflow_call_only_may_omit_concurrency(self) -> None:
        """Allow omitting top-level concurrency only when workflow_call is the sole trigger; check it when present."""
        job_tail = "jobs: {build: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}}\n"
        release_build = _read_workflow_text(WORKFLOWS / "release-build.yml")
        accepted = (
            f"on: workflow_call\n{job_tail}",
            f"on: [workflow_call]\n{job_tail}",
            f"'on':\n  workflow_call:\n{job_tail}",
            f"on:\n  workflow_call:\n    inputs:\n      tag:\n        type: string\n{job_tail}",
            release_build,
        )
        refused = (
            f"on: push\n{job_tail}",
            f"on:\n  pull_request:\n{TYPES}\n{job_tail}",
            f"on: [workflow_call, push]\n{job_tail}",
            f"on:\n  workflow_call:\n  push:\n{job_tail}",
            f"on:\n  workflow_call: invalid\n{job_tail}",
        )
        with mock.patch(f"{__name__}._staged_workflow_findings", return_value={}):
            for source in accepted:  # bound: five workflow_call-only layouts
                with self.subTest(accepted=source[:24]):
                    self.assertEqual(group_faults(source, "called.yml"), [])
                    self.assertEqual(required_workflow_faults({"called.yml": source}, [], []), [])
            for source in refused:  # bound: five non-workflow_call-only or malformed layouts
                with self.subTest(refused=source[:24]):
                    want = ["other.yml: missing top-level concurrency"]
                    self.assertEqual(group_faults(source, "other.yml"), want)
                    self.assertEqual(required_workflow_faults({"other.yml": source}, [], []), want)
            declared_ok = f"name: Shared\non: workflow_call\nconcurrency: '{K}'\n{job_tail}"
            declared_bad = f"on: workflow_call\nconcurrency: invalid\n{job_tail}"
            job_level = (
                "on: workflow_call\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
                "    concurrency: build-only\n    steps: [{run: echo ok}]\n"
            )
            self.assertEqual(group_faults(declared_ok, "called.yml"), [])
            self.assertEqual(required_workflow_faults({
                "a.yml": declared_ok, "b.yml": _workflow_source(name="shared"),
            }, [], []), ["a.yml and b.yml: concurrency groups collide for github.workflow 'shared'"])
            self.assertEqual(group_faults(declared_bad, "called.yml"), [f"called.yml: {GROUP_TEMPLATE_FAULT}"])
            self.assertEqual(required_workflow_faults({"called.yml": declared_bad}, [], []),
                             [f"called.yml: {GROUP_TEMPLATE_FAULT}"])
            job_fault = ["called.yml: jobs.build: job-level concurrency is not allowed; use the workflow-level group"]
            self.assertEqual(group_faults(job_level, "called.yml"), job_fault)
            self.assertEqual(required_workflow_faults({"called.yml": job_level}, [], []), job_fault)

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
        test = FIXTURE_JOB | {"permissions": {}, "name": "Test ${{ matrix.language }}"}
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
        folded = ("concurrency:\n  # one group per pull request, draft state and head\n  group: >-\n"
                  "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                  "    github.event.pull_request.draft }}-${{\n"
                  "    github.event.pull_request.head.sha || github.run_id }}\n  cancel-in-progress: true\n")
        self.assertEqual(group_faults(GOOD + folded, "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}\n", "ok.yml"), [])
        no_workflow = f"{GOOD}concurrency:\n  group: {K.split('-', 1)[1]}\n"
        self.assertEqual(group_faults(no_workflow, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        head = "concurrency:\n  group: >-\n    ${{ github.workflow }}-${{ github.event.pull_request.head.sha }}\n"
        self.assertEqual(group_faults(GOOD + head, "bad.yml"),
                         [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_concurrency_groups_name_pull_request_and_head(self) -> None:
        """Each required-check workflow's group is the exact template for its keys (secrets.yml adds the event)."""
        _, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        faults: list[str] = []
        held: set[str] = set()
        workflows = workflow_files()
        # Discovery supplies len(workflows) workflow paths, each checked against len(contexts) required contexts.
        for path in workflows:
            text = _read_workflow_text(path)
            holding = {context for context in contexts if holds_check(text, context)}
            held |= holding
            if holding:
                faults.extend(
                    group_faults(
                        text, path.name, GROUP_KEYS_BY_WORKFLOW.get(path.name, GROUP_KEYS), contexts=contexts,
                    )
                )
        # Every required check is held by a workflow, so no group goes unchecked because no workflow matched.
        self.assertEqual(held, set(contexts))
        self.assertEqual(faults, [])

    def test_holds_check_matches_job_patterns(self) -> None:
        """A job name or an unnamed job id gives the check; another name does not; unparsable text raises."""
        named = "jobs:\n  lint:\n    name: Lint\n    runs-on: ubuntu-latest\n"
        unnamed = "jobs:\n  lint:\n    runs-on: ubuntu-latest\n"
        self.assertTrue(holds_check(named, "Lint"))
        self.assertFalse(holds_check(named, "Lint (linux)"))
        self.assertTrue(holds_check(unnamed, "lint"))
        self.assertFalse(holds_check(unnamed, "Lint"))
        with self.assertRaises(ValueError):
            holds_check(named + "  lint:\n    name: Again\n", "Lint")

    def test_concurrency_group_shapes_with_draft(self) -> None:
        """The folded template passes; an inline group without the workflow span, a missing key or group is a fault."""
        folded = ("concurrency:\n  group: >-\n"
                  "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                  "    github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha || github.run_id }}\n"
                  "  cancel-in-progress: true\n")
        self.assertEqual(group_faults(GOOD + folded, "ok.yml"), [])
        draft = "${{ github.event.pull_request.draft }}-"
        inline = ("concurrency:\n  group: ${{ github.event.pull_request.number }}-"
                  + draft + "${{ github.event.pull_request.head.sha }}\n")
        self.assertEqual(group_faults(GOOD + inline, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        head = ("concurrency:\n  group: >-\n    ${{ github.workflow }}-${{ github.event.pull_request.head.sha ||\n"
                "    github.run_id }}\n")
        self.assertEqual(group_faults(GOOD + head, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        self.assertEqual(len(group_faults(GOOD, "bad.yml")), 1)
        self.assertEqual(group_faults(GOOD + inline.replace(draft, ""), "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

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
        workflow, number, draft, sha = K.split("-")
        cases = (f"{workflow}{number}-{draft}-{sha}", f"{workflow}-{number}{draft}-{sha}",
                 f"{workflow}-{number}-{draft}{sha}", f"x{K}", f"{workflow}-x{number}-{draft}-{sha}",
                 f"{workflow}-{number}-x{draft}-{sha}", f"{workflow}-{number}-{draft}-x{sha}", f"{K}x")
        for group in cases:
            with self.subTest(group=group):
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_digit_separator_refuses_both_colliding_workflow_runs(self) -> None:
        """Reject the digit separator that gives two workflow and PR pairs the same group."""
        workflow, number, draft, sha = K.split("-")
        group = f"{workflow}1{number}-{draft}-{sha}"
        head = "a" * 40
        for workflow_name, pr_number in (("Build", "112"), ("Build11", "2")):
            with self.subTest(workflow=workflow_name, pr=pr_number):
                rendered = (group.replace(workflow, workflow_name).replace(number, pr_number)
                            .replace(draft, "false").replace(sha, head))
                self.assertEqual(rendered, f"Build1112-false-{head}")
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_head_sha_ends_the_decoded_group(self) -> None:
        """Accept the final fallback span and refuse one trailing character or one later span."""
        self.assertEqual(group_expression_faults(K, "ok.yml"), [])
        for suffix in ("x", "-${{ github.workflow }}"):
            with self.subTest(suffix=suffix):
                self.assertEqual(group_expression_faults(K + suffix, "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_refuses_reordered_or_repeated_spans(self) -> None:
        """Refuse out-of-order spans and a repeated workflow, number, draft or head SHA span."""
        workflow, number, draft, sha = K.split("-")
        cases = (f"{number}-{workflow}-{draft}-{sha}", f"{workflow}-{draft}-{number}-{sha}", f"{workflow}-{K}",
                 f"{number}-{K}", f"{draft}-{K}", f"{K}-{sha}")
        for group in cases:
            with self.subTest(group=group):
                self.assertEqual(group_expression_faults(group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_additional_context_cannot_join_required_fields(self) -> None:
        """Refuse the review's extra PR fields, even when all spans have separators."""
        workflow, number, draft, sha = K.split("-")
        title = "${{ github.event.pull_request.title }}"
        body = "${{ github.event.pull_request.body }}"
        for group in (f"{workflow}-{number}-{draft}-{title}{sha}{body}", f"{workflow}-{number}-{draft}-{title}-{sha}"):
            with self.subTest(group=group):
                self.assertEqual(group_expression_faults(group, "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_group_format_call_is_unsupported(self) -> None:
        """Refuse format even when its arguments render the same group as the supported spans."""
        refs = ", ".join((WORKFLOW_REF, *GROUP_KEYS[:-1], f"{GROUP_KEYS[-1]} || {RUN_ID}"))
        group = "${{ format('{0}-{1}-{2}-{3}', " + refs + ") }}"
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
        number, sha = GROUP_KEYS[0], GROUP_KEYS[-1]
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
                "    github.event.pull_request.draft }}-${{\n"
                "    github.event.pull_request.head.sha || github.run_id }}\n")
        self.assertEqual(group_faults(GOOD + live, "live.yml"), [])
        sha = GROUP_KEYS[-1]
        for expression in (f"{sha}||github.run_id", f"{sha}\n||\tgithub.run_id", f"{sha} || GITHUB.RUN_ID"):
            with self.subTest(expression=expression):
                self.assertEqual(group_expression_faults(K.replace(f"{sha} || {RUN_ID}", expression), "ok.yml"), [])
        self.assertEqual(group_expression_faults(K.upper(), "ok.yml"), [])

    def test_group_run_id_fallback_refuses_other_operands_and_nesting(self) -> None:
        """Reject other operands, nesting, chaining, conjunction and whitespace inside either dotted path."""
        number, sha = GROUP_KEYS[0], GROUP_KEYS[-1]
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
                    "${{ github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha || github.run_id }}")
        fault = [f"bad.yml: concurrency group must use {template}"]
        bare_sha = template.replace(" || github.run_id", "")
        self.assertEqual(group_expression_faults(template, "ok.yml"), [])
        self.assertEqual(group_expression_faults(bare_sha, "bad.yml"), fault)
        self.assertEqual(group_expression_faults(template.rsplit("-", 1)[1], "bad.yml"), fault)
        for ref in (WORKFLOW_REF, *GROUP_KEYS[:-1]):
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

    def test_group_keys_must_sit_in_expressions_with_draft(self) -> None:
        """A key named as literal text, in a string literal, as part of a longer name or inside a format call is
        the template fault under the exact template."""
        fault = [f"bad.yml: {GROUP_TEMPLATE_FAULT}"]
        prefix = GOOD + "concurrency:\n  group: ${{ github.event.pull_request.draft }}-"
        cases = (("github.event.pull_request.number-github.event.pull_request.head.sha", fault),
                 ("${{ 'github.event.pull_request.number' }}-${{ 'github.event.pull_request.head.sha' }}", fault),
                 ("${{ github.workflow }}-github.event.pull_request.number-github.event.pull_request.head.sha", fault),
                 ("${{ github.event.pull_request.number }}-github.event.pull_request.head.sha", fault),
                 ("${{ github.event.pull_request.numbers }}-${{ github.event.pull_request.head.sha }}", fault),
                 ("${{ github.workflow }}-${{ format('{0}-{1}', github.event.pull_request.number, "
                  "github.event.pull_request.head.sha) }}", fault))
        # The fixture contains len(cases) group expressions.
        for group, want in cases:
            with self.subTest(group=group):
                self.assertEqual(group_faults(prefix + group + "\n", "bad.yml"), want)

    def test_double_quoted_strings_in_group_expressions_are_refused(self) -> None:
        """Distinguish a double-quoted expression string from YAML quoting and a quote inside a literal."""
        quoted = "bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"
        template = f"bad.yml: {GROUP_TEMPLATE_FAULT}"
        # A double quote inside an expression is refused before the template comparison; a double quote in a
        # single-quoted literal or YAML double quotes around the value leave the template comparison alone.
        cases = (('${{ "github.event.pull_request.number" }}-${{ github.event.pull_request.head.sha }}', [quoted]),
                 ('${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}-${{ "x" }}',
                  [quoted]),
                 ("${{ format('\"{0}\"-{1}', github.event.pull_request.number, "
                  "github.event.pull_request.head.sha) }}", [template]),
                 ('"${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"', [template]),
                 ("${{ 'it''s }} \"x\"' }}", [template]),
                 (f'"{K}"', []))
        # The fixture contains len(cases) placements of double quotes.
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

    def test_target_workflow_reads_pull_request_target_like_pull_request(self) -> None:
        """In secrets.yml pull_request_target alone with its type list passes, and pull_request is refused."""
        both = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n{TYPES}\n  push:\n"
        only = f"'on':\n  pull_request_target:\n{TYPES}\n  push:\n"
        self.assertEqual(
            trigger_faults(both, ["main", "lts-*"], "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}"],
        )
        self.assertEqual(trigger_faults(only, ["main", "lts-*"], "secrets.yml"), [])
        branched = only.replace(TYPES, f"    branches: ['main', 'lts-*']\n{TYPES}")
        self.assertEqual(trigger_faults(branched, ["main", "lts-*"], "secrets.yml"), [])

    def test_target_workflow_needs_a_type_list_per_event(self) -> None:
        """In secrets.yml pull_request_target without its own type list faults, and pull_request is refused."""
        bare = "'on':\n  pull_request_target:\n"
        self.assertEqual(trigger_faults(bare, ["main"], "secrets.yml"), [f"secrets.yml: {UNTYPED_TARGET}"])
        typed_request = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n"
        self.assertEqual(
            trigger_faults(typed_request, ["main"], "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}", f"secrets.yml: {UNTYPED_TARGET}"],
        )
        typed_target = f"'on':\n  pull_request:\n  pull_request_target:\n{TYPES}\n"
        self.assertEqual(
            trigger_faults(typed_target, ["main"], "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}"],
        )
        neither = "'on':\n  pull_request:\n  pull_request_target:\n"
        self.assertEqual(
            trigger_faults(neither, ["main"], "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}", f"secrets.yml: {UNTYPED_TARGET}"],
        )

    def test_secrets_workflow_starts_on_pull_request_target_only(self) -> None:
        """Real secrets.yml passes; adding pull_request or dropping pull_request_target gives the exact single fault."""
        branches, _ = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        base = _read_workflow_text(SECRETS_WORKFLOW)
        self.assertEqual(trigger_faults(base, branches, "secrets.yml"), [])
        prt_block = f"  pull_request_target:\n{TYPES}\n"
        pr_block = f"  pull_request:\n{TYPES}\n"
        with_pr = base.replace(prt_block, pr_block + prt_block, 1)
        self.assertNotEqual(with_pr, base)
        self.assertEqual(
            trigger_faults(with_pr, branches, "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}"],
        )
        without_prt = base.replace(prt_block, "", 1)
        self.assertNotEqual(without_prt, base)
        self.assertEqual(
            trigger_faults(without_prt, branches, "secrets.yml"),
            ["secrets.yml: no pull_request_target trigger"],
        )
        only_pr = base.replace(prt_block, pr_block, 1)
        self.assertEqual(
            trigger_faults(only_pr, branches, "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}", "secrets.yml: no pull_request_target trigger"],
        )

    def test_target_workflow_filters_name_pull_request_target(self) -> None:
        """Path, negated, empty and short-type filters under pull_request_target give faults naming it.

        The path and negated plants replace the type list, so they also miss it.

        YAML reads the layout: a deeper-indented filter stays in the same mapping and passes, and an inline
        mapping value is read like the block one, so it misses its type list."""
        base = f"'on':\n  pull_request_target:\n{TYPES}\n"
        cases = (
            (TYPES, "    paths: ['tools/**']",
             ["secrets.yml: pull_request_target filter 'paths' may skip pull requests to ruleset branches",
              f"secrets.yml: {UNTYPED_TARGET}"]),
            (TYPES, "    branches: ['main', '!lts-old']",
             ["secrets.yml: a negated pattern in pull_request_target branches may skip pull requests",
              f"secrets.yml: {UNTYPED_TARGET}"]),
            (TYPES, "    types:",
             ["secrets.yml: pull_request_target types must be a string or a list of strings"]),
            (TYPES, "    types: [opened]",
             ["secrets.yml: pull_request_target types miss synchronize, reopened, ready_for_review, edited"]),
            (TYPES, f"  {TYPES}", []),
        )
        for old, line, want in cases:
            with self.subTest(line=line):
                self.assertEqual(trigger_faults(base.replace(old, line), ["main", "lts-*"], "secrets.yml"), want)
        inline = "'on':\n  pull_request_target: {branches: [main]}\n"
        self.assertEqual(trigger_faults(inline, ["main"], "secrets.yml"), [f"secrets.yml: {UNTYPED_TARGET}"])

    def test_other_workflows_refuse_pull_request_target(self) -> None:
        """Outside TARGET_WORKFLOWS pull_request alone passes and pull_request_target keeps the existing fault."""
        self.assertEqual(TARGET_WORKFLOWS, frozenset({"secrets.yml"}))
        refused = "other.yml: pull_request_target is not pull_request; required checks need pull_request"
        pr_only = f"'on':\n  pull_request:\n{TYPES}\n"
        self.assertEqual(trigger_faults(pr_only, ["main"], "other.yml"), [])
        only = f"'on':\n  pull_request_target:\n{TYPES}\n"
        self.assertEqual(trigger_faults(only, ["main"], "other.yml"),
                         ["other.yml: pull_request_target is not pull_request; required checks need pull_request",
                          "other.yml: no pull_request trigger"])
        both = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n"
        self.assertEqual(trigger_faults(both, ["main"], "other.yml"), [refused])
        self.assertEqual(
            trigger_faults(both, ["main"], "secrets.yml"),
            [f"secrets.yml: {HEAD_CONTROLLED_PR}", f"secrets.yml: {UNTYPED_TARGET}"],
        )

    def test_group_keys_parameter_adds_required_names(self) -> None:
        """group_faults builds the template from the keys it is given and keeps GROUP_KEYS as the default.

        Extra keys sit after the workflow span; a group without the workflow span fails for every key set."""
        group = ("concurrency:\n  group: ${{ github.event.pull_request.number }}-"
                 "${{ github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha }}\n")
        extra = GROUP_KEYS + (EVENT_NAME_KEY,)
        self.assertEqual(group_faults(GOOD + group, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        self.assertEqual(group_faults(GOOD + group, "bad.yml", extra), [f"bad.yml: {group_template_fault(extra)}"])
        named = group.replace("group: ", "group: ${{ github.event_name }}-")
        self.assertEqual(group_faults(GOOD + named, "bad.yml", extra), [f"bad.yml: {group_template_fault(extra)}"])
        with_event = f"concurrency:\n  group: {group_template(extra)}\n"
        self.assertEqual(group_template(extra), K.replace("}}-", "}}-${{ github.event_name }}-", 1))
        self.assertEqual(group_faults(GOOD + with_event, "ok.yml", extra), [])
        self.assertEqual(group_faults(GOOD + with_event, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}\n", "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}\n", "bad.yml", extra),
                         [f"bad.yml: {group_template_fault(extra)}"])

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
        """Block and flow collections pass at depth 64 and report the sequence line at depth 65."""
        good = f"{GOOD}concurrency:\n  group: {K}\nenv:\n  VALUE:\n    "
        for style in ("block", "flow"):  # bound: two collection styles
            for depth in (MAX_DEPTH, MAX_DEPTH + 1):  # bound: two depths per style
                with self.subTest(style=style, depth=depth):
                    # The root and env mappings contribute two levels.
                    levels = depth - 2
                    sequence = "- " * levels + "value" if style == "block" else "[" * levels + "value" + "]" * levels
                    expected = [] if depth == MAX_DEPTH else [
                        f"deep.yml: invalid YAML: YAML collection depth exceeds {MAX_DEPTH} "
                        f"at line {good.count(chr(10)) + 1}"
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
        workflow = ("concurrency:\n  group: '" + K + "'\n"
                    "jobs:\n  build:\n    name: CI\n  matrix:\n    name: CI (${{ matrix.os }})\n"
                    "    strategy:\n      matrix:\n        os: [linux]\n")
        contexts = ["CI\n", "CI", "CI (linux)\n", "CI (linux)"]
        _, parse_faults, _, found, workflow_faults, job_faults, _ = _inspect_workflow(workflow, "ci.yml", contexts)
        self.assertEqual((parse_faults, workflow_faults, job_faults), ([], [], []))
        self.assertEqual(found, {"CI", "CI (linux)"})

    def test_pull_request_target_workflows_opt_in_non_default_checkouts(self) -> None:
        """Every workflow passes target_checkout_faults; secrets.yml and branch-policy.yml use pull_request_target."""
        target_names: list[str] = []
        faults: list[str] = []
        for path in workflow_files():  # bound: MAX_FILES workflows
            text = _read_workflow_text(path)
            if starts_on_pull_request_target(text.splitlines(), path.name):
                target_names.append(path.name)
            faults.extend(target_checkout_faults(text, path.name))
        self.assertEqual(target_names, ["branch-policy.yml", "secrets.yml"])
        self.assertEqual(faults, [])

    def test_secrets_workflow_requires_unsafe_flag_on_data_checkout(self) -> None:
        """Real secrets.yml gives no fault; removing the flag line or setting it false gives the exact step fault."""
        base = _read_workflow_text(SECRETS_WORKFLOW)
        self.assertEqual(target_checkout_faults(base, "secrets.yml"), [])
        expected = [
            "secrets.yml: steps[2] (Check out the scanned commit as data) sets repository or ref without "
            "allow-unsafe-pr-checkout: true; actions/checkout refuses a fork pull request head under "
            "pull_request_target without that flag"
        ]
        without_flag = base.replace(UNSAFE_CHECKOUT_LINE + "\n", "", 1)
        self.assertNotEqual(without_flag, base)
        self.assertEqual(target_checkout_faults(without_flag, "secrets.yml"), expected)
        false_flag = base.replace(UNSAFE_CHECKOUT_LINE, f"          {UNSAFE_CHECKOUT_KEY}: false", 1)
        self.assertNotEqual(false_flag, base)
        self.assertEqual(target_checkout_faults(false_flag, "secrets.yml"), expected)

    def test_target_checkout_faults_cover_ref_repository_default_and_events(self) -> None:
        """Planted workflows check ref-only, repository-only, default self-checkouts and non-target triggers."""
        uses_line = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        prt_head = f"'on':\n  pull_request_target:\n{TYPES}\njobs:\n  scan:\n    steps:\n"
        tail = (
            " sets repository or ref without allow-unsafe-pr-checkout: true; "
            "actions/checkout refuses a fork pull request head under pull_request_target without that flag"
        )
        ref_only = (
            prt_head + "      - name: Head ref\n" + uses_line + "        with:\n          ref: refs/pull/1/head\n"
        )
        repo_only = (
            prt_head
            + f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
            + "        with:\n          repository: o/r\n"
        )
        opted_in = ref_only + UNSAFE_CHECKOUT_LINE + "\n"
        default_with = prt_head + "      - name: Self\n" + uses_line + "        with:\n          fetch-depth: 1\n"
        default_bare = prt_head + f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        non_target = (
            GOOD + "  scan:\n    steps:\n      - name: Head ref\n" + uses_line + "        with:\n          ref: main\n"
        )
        self.assertEqual(target_checkout_faults(ref_only, "prt.yml"), ["prt.yml: steps[0] (Head ref)" + tail])
        self.assertEqual(target_checkout_faults(repo_only, "prt.yml"), ["prt.yml: steps[0]" + tail])
        self.assertEqual(target_checkout_faults(opted_in, "prt.yml"), [])
        self.assertEqual(target_checkout_faults(default_with, "prt.yml"), [])
        self.assertEqual(target_checkout_faults(default_bare, "prt.yml"), [])
        self.assertEqual(target_checkout_faults(non_target, "pr.yml"), [])
        over_bound = "\n" * (MAX_LINES + 1)
        self.assertEqual(
            target_checkout_faults(over_bound, "big.yml"),
            [f"big.yml: {MAX_LINES + 1} lines, more than the bound of {MAX_LINES}"],
        )

    def _prt_checkout(self, step_body: str, preamble: str = "") -> str:
        """Build a six-line `pull_request_target` workflow header (plus optional preamble) and `step_body`."""
        return f"'on':\n  pull_request_target:\n{TYPES}\n{preamble}jobs:\n  scan:\n    steps:\n{step_body}"

    @staticmethod
    def _missing_flag(label: str = "steps[0] (Head)") -> list[str]:
        """Build the exact missing-opt-in fault list for `prt.yml` and `label`."""
        return [
            f"prt.yml: {label} sets repository or ref without allow-unsafe-pr-checkout: true; "
            "actions/checkout refuses a fork pull request head under pull_request_target without that flag"
        ]

    def test_target_checkout_refuses_non_plain_keys_indentation_inline_and_merges(self) -> None:
        """Quoted, tagged, more-indented and inline checkout inputs miss the flag; anchors and merges are invalid YAML.

        YAML now reads the layouts the line reader refused, so a `ref` in any of them is the missing-flag fault; the
        shared loader refuses every anchor (a `<<` merge needs one) at its line."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        cases = (
            ("quoted_ref", f'      - name: Head\n{uses}        with:\n          "ref": x\n', "", self._missing_flag()),
            ("quoted_repository", f"      - name: Head\n{uses}        with:\n          'repository': o/r\n", "",
             self._missing_flag()),
            ("twelve_space_ref", f"      - name: Head\n{uses}        with:\n            ref: x\n", "",
             self._missing_flag()),
            ("inline_with", f"      - name: Head\n{uses}        with: {{ref: x}}\n", "", self._missing_flag()),
            ("with_anchor", f"      - name: Head\n{uses}        with: &w\n          ref: x\n", "",
             ["prt.yml: invalid YAML: YAML anchors are unsupported at line 9"]),
            ("with_merge", f"      - name: Head\n{uses}        with:\n          <<: *w\n", "x-w: &w\n  ref: x\n",
             ["prt.yml: invalid YAML: YAML anchors are unsupported at line 4"]),
            (
                "with_merge_override",
                f"      - name: Head\n{uses}        with:\n          <<: *w\n{UNSAFE_CHECKOUT_LINE}\n",
                "x-w: &w\n  ref: x\n",
                ["prt.yml: invalid YAML: YAML anchors are unsupported at line 4"],
            ),
            (
                "step_merge",
                f"      - name: Head\n        <<: *s\n{uses}",
                "x-s: &s\n  with:\n    ref: x\n",
                ["prt.yml: invalid YAML: YAML anchors are unsupported at line 4"],
            ),
            ("tagged_ref", f"      - name: Head\n{uses}        with:\n          !!str ref: x\n", "",
             self._missing_flag()),
        )
        for label, step_body, preamble, want in cases:  # bound: nine planted checkout shapes
            with self.subTest(case=label):
                workflow = self._prt_checkout(step_body, preamble)
                self.assertEqual(target_checkout_faults(workflow, "prt.yml"), want)

    def test_target_checkout_reads_the_opt_in_flag_strictly(self) -> None:
        """A `!!bool true` opt-in decodes to True and passes; a quoted or `!!str` true stays a string and faults."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        head = f"      - name: Head\n{uses}        with:\n          ref: x\n"
        cases = (
            ("bool_tag", "allow-unsafe-pr-checkout: !!bool true", []),
            ("plain", "allow-unsafe-pr-checkout: true", []),
            ("quoted", "allow-unsafe-pr-checkout: 'true'", self._missing_flag()),
            ("str_tag", "allow-unsafe-pr-checkout: !!str true", self._missing_flag()),
        )
        for label, flag, want in cases:  # bound: four flag spellings
            with self.subTest(case=label):
                workflow = self._prt_checkout(head + f"          {flag}\n")
                self.assertEqual(target_checkout_faults(workflow, "prt.yml"), want)

    def test_target_checkout_comments_keep_with_open_and_empty_with_passes(self) -> None:
        """Comments inside `with:` keep later `ref:` entries visible; comment-only `with:`, plain opt-in and
        `fetch-depth: 1` pass."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        missing_flag = [
            "prt.yml: steps[0] (Head) sets repository or ref without allow-unsafe-pr-checkout: true; "
            "actions/checkout refuses a fork pull request head under pull_request_target without that flag"
        ]
        comments = ("        # eight-space comment", "          # ten-space comment", "# column-zero comment")
        for comment in comments:  # bound: three comment depths
            with self.subTest(comment=comment):
                planted = self._prt_checkout(
                    f"      - name: Head\n{uses}        with:  # header note\n{comment}\n          ref: main\n"
                )
                self.assertEqual(target_checkout_faults(planted, "prt.yml"), missing_flag)
        plain_opted_in = self._prt_checkout(
            f"      - name: Head\n        if: true\n{uses}        with:  # inputs\n"
            "          repository: o/r\n          # keep with open\n          ref: refs/pull/1/head\n"
            f"          fetch-depth: 0\n{UNSAFE_CHECKOUT_LINE}\n\n"
        )
        comments_only_with = self._prt_checkout(
            f"      - name: Self\n{uses}        with:\n          # no entries\n        # still comment\n"
        )
        default_depth = self._prt_checkout(f"      - name: Self\n{uses}        with:\n          fetch-depth: 1\n")
        self.assertEqual(target_checkout_faults(_read_workflow_text(SECRETS_WORKFLOW), "secrets.yml"), [])
        self.assertEqual(target_checkout_faults(plain_opted_in, "prt.yml"), [])
        self.assertEqual(target_checkout_faults(comments_only_with, "prt.yml"), [])
        self.assertEqual(with_lines(f"      - name: Self\n{uses}        with:\n          # c\n"), [])
        self.assertEqual(target_checkout_faults(default_depth, "prt.yml"), [])

    def test_target_checkout_refuses_nested_non_with_duplicates_and_unclosed_values(self) -> None:
        """Duplicate keys, anchors and invalid YAML give the loader fault; inputs YAML reads elsewhere get YAML verdicts.

        YAML reads the layouts the line reader refused: a default checkout with `env` passes, a `with` before `uses`,
        a blank line inside `with` and a multi-line quoted `path` (which swallows the flag line) miss the flag, and a
        checkout reference nested inside `with` is a stray reference."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        cases = (
            ("nested_under_env", f"      - name: Head\n{uses}        env:\n          A: 1\n          B: 2\n", []),
            (
                "ten_space_after_step_key_closes_with",
                f"      - name: Head\n{uses}        with:\n          fetch-depth: 1\n"
                "        if: true\n          ref: x\n",
                ["prt.yml: invalid YAML: mapping values are not allowed here"],
            ),
            ("opening_with_key", f"      - with:\n          ref: x\n{uses}", self._missing_flag("steps[0]")),
            ("duplicate_with_header", f"      - name: Head\n{uses}        with:\n        with:\n",
             [f"prt.yml: {WORKFLOW_LAYOUT}: found duplicate key 'with'"]),
            (
                "duplicate_unsafe_flag",
                f"      - name: Head\n{uses}        with:\n          ref: x\n"
                f"{UNSAFE_CHECKOUT_LINE}\n          {UNSAFE_CHECKOUT_KEY}: false\n",
                [f"prt.yml: {WORKFLOW_LAYOUT}: found duplicate key '{UNSAFE_CHECKOUT_KEY}'"],
            ),
            (
                "unclosed_quote_in_with",
                f'      - name: Head\n{uses}        with:\n          ref: x\n          path: "scan\n'
                f'{UNSAFE_CHECKOUT_LINE}\n          end: x"\n',
                self._missing_flag(),
            ),
            ("blank_inside_with", f"      - name: Head\n{uses}        with:\n\n          ref: x\n", self._missing_flag()),
            (
                "key_anchor_and_alias",
                f"      - name: Head\n{uses}        with:\n          &k ref: x\n          *k: y\n",
                ["prt.yml: invalid YAML: YAML anchors are unsupported at line 10"],
            ),
            ("uses_nested_in_with", f"      - name: Head\n        with:\n  {uses}",
             ["prt.yml:9: actions/checkout outside a step uses: line; "
              "place checkout steps under `    steps:` with `      - ` items"]),
        )
        for label, step_body, want in cases:  # bound: nine step-shape edge cases
            with self.subTest(case=label):
                self.assertEqual(target_checkout_faults(self._prt_checkout(step_body), "prt.yml"), want)

    def test_target_checkout_refuses_checkout_references_outside_returned_step_uses(self) -> None:
        """A key or value naming `actions/checkout` outside a step's checkout `uses` faults once per line; comments pass.

        YAML reads a four-space step list, a commented `steps:` header and a flow step as steps, so their checkout
        `uses` is no stray reference and their `ref` misses the flag."""
        stray_tail = (
            "actions/checkout outside a step uses: line; place checkout steps under `    steps:` with `      - ` items"
        )
        four_space = self._prt_checkout(f"    - uses: actions/checkout@{PIN}  # v7.0.1\n      with:\n        ref: x\n")
        commented_steps = (
            f"'on':\n  pull_request_target:\n{TYPES}\njobs:\n  scan:\n    steps:  # hidden\n"
            f"      - uses: actions/checkout@{PIN}  # v7.0.1\n        with:\n          ref: x\n"
        )
        flow_step = self._prt_checkout(f"      - {{uses: actions/checkout@{PIN}, with: {{ref: x}}}}\n")
        comment_only = self._prt_checkout(f"      # uses: actions/checkout@{PIN}  # v7.0.1\n      - run: echo ok\n")
        self.assertEqual(target_checkout_faults(four_space, "prt.yml"), self._missing_flag("steps[0]"))
        self.assertEqual(target_checkout_faults(commented_steps, "prt.yml"), self._missing_flag("steps[0]"))
        self.assertEqual(target_checkout_faults(flow_step, "prt.yml"), self._missing_flag("steps[0]"))
        self.assertEqual(target_checkout_faults(comment_only, "prt.yml"), [])
        job_reference = self._prt_checkout(f"      - run: echo ok\n  call:\n    uses: actions/checkout@{PIN}\n")
        self.assertEqual(target_checkout_faults(job_reference, "prt.yml"), [f"prt.yml:9: {stray_tail}"])
        key_reference = self._prt_checkout("      - run: echo ok\n        env:\n          actions/checkout: x\n")
        self.assertEqual(target_checkout_faults(key_reference, "prt.yml"), [f"prt.yml:9: {stray_tail}"])

    def test_is_default_checkout_reads_decoded_inputs(self) -> None:
        """No inputs or inputs without repository and ref are default; those keys or a non-mapping value are not."""
        for inputs in (None, {}, {"fetch-depth": 1}, {"path": "data", UNSAFE_CHECKOUT_KEY: True}):
            with self.subTest(inputs=inputs):
                self.assertTrue(is_default_checkout(inputs))
        for inputs in ({"ref": "x"}, {"repository": "o/r"}, "ref: x", [], 0):
            with self.subTest(inputs=inputs):
                self.assertFalse(is_default_checkout(inputs))

    def test_workflow_steps_read_first_or_every_job(self) -> None:
        """Steps come from the first job, or every job with all_jobs; checkout faults count steps across jobs."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        text = self._prt_checkout(
            "      - run: echo one\n"
            f"  second:\n    steps:\n      - name: Head\n{uses}        with:\n          ref: x\n"
        )
        lines = text.splitlines()
        self.assertEqual(workflow_steps(lines), ["      - run: echo one"])
        self.assertEqual(
            workflow_steps(lines, all_jobs=True),
            ["      - run: echo one", f"      - name: Head\n{uses}        with:\n          ref: x"],
        )
        self.assertEqual([number for number, _line in numbered_steps(lines, all_jobs=True)[1]], [10, 11, 12, 13])
        self.assertEqual(target_checkout_faults(text, "prt.yml"), self._missing_flag("steps[1] (Head)"))
        self.assertEqual(workflow_steps(["jobs: ["]), [])

    def test_empty_step_sequences_give_no_step_blocks(self) -> None:
        """An empty `steps: []` gives no block and leaves the other jobs' blocks, instead of raising ValueError."""
        empty = "jobs:\n  first:\n    steps: []\n"
        self.assertEqual(numbered_steps(empty.splitlines()), [])
        self.assertEqual(workflow_steps(empty.splitlines()), [])
        both = empty + "  second:\n    steps:\n      - run: echo two\n"
        self.assertEqual(workflow_steps(both.splitlines(), all_jobs=True), ["      - run: echo two"])
        self.assertEqual(numbered_steps(both.splitlines(), all_jobs=True), [[(6, "      - run: echo two")]])

    def test_target_workflow_checks_stay_declared_required(self) -> None:
        """Every TARGET_WORKFLOWS file keeps its job check names in main.json and .standards.yaml."""
        _, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        declared = declared_status_contexts(_read_workflow_text(STANDARDS).splitlines())
        seen: set[str] = set()
        faults: list[str] = []
        for path in workflow_files():  # bound: MAX_FILES workflows
            if path.name in TARGET_WORKFLOWS:
                seen.add(path.name)
                faults.extend(target_check_faults(path.name, _read_workflow_text(path), contexts, declared))
        self.assertEqual(seen, TARGET_WORKFLOWS)
        self.assertEqual(faults, [])

    def test_advisory_target_workflows_stay_advisory(self) -> None:
        """Every advisory file passes the target trigger and checkout rules and no required list names its jobs."""
        branches, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        declared = declared_status_contexts(_read_workflow_text(STANDARDS).splitlines())
        self.assertEqual(ADVISORY_TARGET_WORKFLOWS & TARGET_WORKFLOWS, frozenset())
        seen: set[str] = set()
        faults: list[str] = []
        for path in workflow_files():  # bound: MAX_FILES workflows
            if path.name in ADVISORY_TARGET_WORKFLOWS:
                seen.add(path.name)
                text = _read_workflow_text(path)
                faults.extend(trigger_faults(text, branches, path.name))
                faults.extend(target_checkout_faults(text, path.name))
                faults.extend(advisory_check_faults(path.name, text, contexts, declared))
        self.assertEqual(seen, ADVISORY_TARGET_WORKFLOWS)
        self.assertEqual(faults, [])

    def test_advisory_check_faults_refuse_required_and_dynamic_names(self) -> None:
        """A listed name, an unnamed job's listed id and an expression name fault; other workflows are not judged."""
        name = "branch-policy.yml"
        move = f"move {name} to TARGET_WORKFLOWS when the check becomes required"
        named = "jobs:\n  a:\n    name: Branch policy\n"
        self.assertEqual(advisory_check_faults(name, named, ["Secret scan"], []), [])
        self.assertEqual(advisory_check_faults("other.yml", named, ["Branch policy"], ["Branch policy"]), [])
        self.assertEqual(
            advisory_check_faults(name, named, ["Branch policy"], ["Branch policy"]),
            [f'{name}: advisory job "Branch policy" is in .github/rulesets/main.json; {move}',
             f'{name}: advisory job "Branch policy" is in .standards.yaml; {move}'],
        )
        self.assertEqual(advisory_check_faults(name, "jobs:\n  lint:\n    runs-on: x\n", ["lint"], []),
                         [f'{name}: advisory job "lint" is in .github/rulesets/main.json; {move}'])
        dynamic = "jobs:\n  a:\n    name: Policy ${{ matrix.x }}\n"
        self.assertEqual(
            advisory_check_faults(name, dynamic, [], []),
            [f'{name}: advisory job name "Policy ${{{{ matrix.x }}}}" contains ${{{{; write a literal name'],
        )
        both = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n{TYPES}\n"
        self.assertEqual(trigger_faults(both, ["main"], name), [f"{name}: {HEAD_CONTROLLED_PR}"])

    def test_target_check_faults_missing_declarations_and_ruleset_entries(self) -> None:
        """Planted .standards.yaml texts and ruleset contexts without Secret scan give exact ordered faults."""
        workflow = _read_workflow_text(SECRETS_WORKFLOW)
        missing_ruleset = 'secrets.yml: required check "Secret scan" missing from .github/rulesets/main.json'
        not_declared = (
            'secrets.yml: required check "Secret scan" not declared in '
            ".standards.yaml overrides.branch_protection.status_contexts"
        )
        planted_full = (
            "overrides:\n  branch_protection:\n    review_mode: single_maintainer\n"
            "    status_contexts:\n      - Secret scan\nexceptions:\n  - rule: HISS-11\n"
        )
        without_item = planted_full.replace("      - Secret scan\n", "", 1)
        without_key = planted_full.replace("    status_contexts:\n      - Secret scan\n", "", 1)
        contexts = ["CodeQL (python)", "Secret scan"]
        trimmed = ["CodeQL (python)"]
        declared = declared_status_contexts(planted_full.splitlines())
        self.assertEqual(declared, ["Secret scan"])
        self.assertEqual(declared_status_contexts(without_item.splitlines()), [])
        self.assertEqual(declared_status_contexts(without_key.splitlines()), [])
        self.assertEqual(
            target_check_faults("secrets.yml", workflow, contexts, declared_status_contexts(without_item.splitlines())),
            [not_declared],
        )
        self.assertEqual(
            target_check_faults("secrets.yml", workflow, contexts, declared_status_contexts(without_key.splitlines())),
            [not_declared],
        )
        self.assertEqual(target_check_faults("secrets.yml", workflow, trimmed, declared), [missing_ruleset])
        self.assertEqual(target_check_faults("secrets.yml", workflow, trimmed, []), [missing_ruleset, not_declared])

    def test_status_contexts_under_other_parents_are_not_read(self) -> None:
        """`status_contexts:` outside `overrides.branch_protection` returns `[]` and faults as undeclared."""
        workflow = _read_workflow_text(SECRETS_WORKFLOW)
        not_declared = [
            'secrets.yml: required check "Secret scan" not declared in '
            ".standards.yaml overrides.branch_protection.status_contexts"
        ]
        cases = (
            "labels:\n  branch_protection:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  status_contexts:\n    - Secret scan\n",
            "overrides:\n  status_contexts:\n      - Secret scan\n",
            "overrides:\n  other:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  branch_protection:\n    review_mode: single_maintainer\n"
            "  other:\n    status_contexts:\n      - Secret scan\n",
            # YAML reads `status_contexts:#note` as one key, so the list sits under another key.
            "overrides:\n  branch_protection:\n    status_contexts:#note\n      - Secret scan\n",
            "overrides: {}\n",
            "overrides:\n  branch_protection: {}\n",
            "overrides:\n  branch_protection:\n    review_mode: single_maintainer\n"
            "  other.key:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  branch_protection:\n    review_mode: single_maintainer\n"
            "  other key:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  branch_protection:\n    review_mode: x\n"
            "other.key:\n  branch_protection:\n    status_contexts:\n      - Secret scan\n",
        )
        for planted in cases:  # bound: eleven non-matching parent shapes
            with self.subTest(planted=planted):
                declared = declared_status_contexts(planted.splitlines())
                self.assertEqual(declared, [])
                self.assertEqual(target_check_faults("secrets.yml", workflow, ["Secret scan"], declared), not_declared)

    def test_unmatched_lines_inside_the_path_keep_it_open(self) -> None:
        """Unmatched sibling, deeper, blank and whitespace-only lines under `branch_protection:` keep the path open."""
        head = "overrides:\n  branch_protection:\n"
        tail = "    status_contexts:\n      - Secret scan\n"
        cases = (
            head + "    review.mode: single_maintainer\n" + tail,
            head + "    review_mode:\n      nested.key: 1\n" + tail,
            head + "   \n\n" + tail,
        )
        for planted in cases:  # bound: three path-keeping shapes
            with self.subTest(planted=planted):
                self.assertEqual(declared_status_contexts(planted.splitlines()), ["Secret scan"])

    def test_declared_status_contexts_reads_yaml_layouts(self) -> None:
        """Quoted keys and items, flow lists, any item indentation, comments and blank gaps read as YAML reads them."""
        head = "overrides:\n  branch_protection:\n"
        listed = "    status_contexts:\n      - Secret scan\n"
        cases = (
            ("flow_list", head + "    status_contexts: [Secret scan]\n", ["Secret scan"]),
            ("empty_flow_list", head + "    status_contexts: []\n", []),
            ("quoted_header", head + "    'status_contexts':\n      - Secret scan\n", ["Secret scan"]),
            ("quoted_overrides", "'overrides':\n  branch_protection:\n" + listed, ["Secret scan"]),
            ("quoted_branch_protection", "overrides:\n  'branch_protection':\n" + listed, ["Secret scan"]),
            ("single_quoted_item", head + "    status_contexts:\n      - 'Secret scan'\n", ["Secret scan"]),
            ("double_quoted_item", head + '    status_contexts:\n      - "Secret scan"\n', ["Secret scan"]),
            ("four_space_item", head + "    status_contexts:\n    - Secret scan\n", ["Secret scan"]),
            ("eight_space_item", head + "    status_contexts:\n        - Secret scan\n", ["Secret scan"]),
            ("five_space_item", head + "    status_contexts:\n     - Secret scan\n", ["Secret scan"]),
            ("inline_item_comment", head + "    status_contexts:\n      - Secret scan # note\n", ["Secret scan"]),
            ("leading_space_item", head + "    status_contexts:\n      -  Secret scan\n", ["Secret scan"]),
            ("trailing_space_item", head + "    status_contexts:\n      - Secret scan \n", ["Secret scan"]),
            ("blank_between_items", head + "    status_contexts:\n      - First\n\n      - Secret scan\n",
             ["First", "Secret scan"]),
        )
        for label, text, want in cases:  # bound: fourteen YAML layouts
            with self.subTest(case=label):
                self.assertEqual(declared_status_contexts(text.splitlines()), want)

    def test_declared_status_contexts_refuses_non_names_invalid_yaml_and_duplicates(self) -> None:
        """Scalar values, non-name items, anchors, invalid YAML and duplicate path keys raise ValueError at their line."""
        head = "overrides:\n  branch_protection:\n"
        cases = (
            ("inline_scalar", head + "    status_contexts: Secret scan\n", ".standards.yaml:3:"),
            ("tab_led_parent", "overrides:\n  branch_protection:\n\tother:\n    status_contexts:\n      - Secret scan\n",
             ".standards.yaml:3:"),
            ("two_space_item", head + "    status_contexts:\n  - Secret scan\n", ".standards.yaml:4:"),
            ("flow_item", head + "    status_contexts:\n      - [Secret scan]\n", ".standards.yaml:4:"),
            ("brace_item", head + "    status_contexts:\n      - CI (${{ matrix.os }})\n", ".standards.yaml:4:"),
            ("tab_in_item", head + "    status_contexts:\n      - Secret\tscan\n", ".standards.yaml:4:"),
            ("mapping_item", head + "    status_contexts:\n      - key: value\n", ".standards.yaml:4:"),
            ("trailing_colon_item", head + "    status_contexts:\n      - Secret scan:\n", ".standards.yaml:4:"),
            ("anchor_item", head + "    status_contexts:\n      - &s Secret scan\n",
             ".standards.yaml: YAML anchors are unsupported at line 4"),
            ("duplicate_status_contexts", head + "    status_contexts:\n      - A\n    status_contexts:\n",
             ".standards.yaml:5:"),
            ("duplicate_branch_protection", head + "    status_contexts:\n      - A\n  branch_protection:\n",
             ".standards.yaml:5:"),
            ("duplicate_overrides", head + "    status_contexts:\n      - A\noverrides:\n", ".standards.yaml:5:"),
            ("int_tag_item", head + "    status_contexts:\n      - !!int 42\n", ".standards.yaml:4:"),
            ("bool_tag_item", head + "    status_contexts:\n      - A\n      - !!bool true\n", ".standards.yaml:5:"),
        )
        for label, text, where in cases:  # bound: fourteen invalid status_contexts shapes
            with self.subTest(case=label):
                with self.assertRaises(ValueError) as caught:
                    declared_status_contexts(text.splitlines())
                self.assertIn(where, str(caught.exception))
        with self.assertRaises(ValueError) as over_bound:
            declared_status_contexts([""] * (MAX_LINES + 1))
        self.assertIn(str(MAX_LINES), str(over_bound.exception))

    def test_declared_status_contexts_read_tagged_items_strictly(self) -> None:
        """A quoted or `!!str` number is a check name; the strict decode keeps `!!int 42` from reading as "42"."""
        head = "overrides:\n  branch_protection:\n    status_contexts:\n"
        for label, item in (("double_quoted", '"42"'), ("single_quoted", "'42'"), ("str_tag", "!!str 42")):
            with self.subTest(case=label):  # bound: three string spellings
                self.assertEqual(declared_status_contexts((head + f"      - {item}\n").splitlines()), ["42"])

    def test_unreadable_tagged_numbers_are_yaml_faults(self) -> None:
        """An empty !!int or !!float reaches each reader as the shared loader's YAML error: the workflow parse and
        the strict policy decode name `invalid YAML integer '': no digits` (or float), and the .standards.yaml
        reader names the line as well."""
        self.assertEqual(_parse_workflow("on: push\nname: !!int ''\n", "w.yml")[1],
                         ["w.yml: invalid YAML: invalid YAML integer '': no digits"])
        source = YamlSource()
        document, faults = _parse_workflow("on: push\nname: !!float ''\n", "w.yml", source)
        self.assertEqual(faults, [])
        self.assertEqual(_strict_policy_document(document, source, "w.yml")[1],
                         ["w.yml: invalid YAML: invalid YAML float '': no digits"])
        lines = ["overrides:", "  branch_protection:", "    status_contexts: !!int ''"]
        with self.assertRaises(ValueError) as caught:
            declared_status_contexts(lines)
        self.assertEqual(str(caught.exception), ".standards.yaml:3: invalid YAML integer '': no digits")

    def test_declared_status_contexts_comments_extra_names_and_empty_block(self) -> None:
        """Comments between items and extra declared names pass; empty `status_contexts:` blocks return `[]`."""
        workflow = _read_workflow_text(SECRETS_WORKFLOW)
        commented = (
            "---\noverrides:  # root\n  branch_protection:  # child\n    status_contexts:  # list\n"
            "      # before first\n      - Secret scan\n    # four-space comment\n# zero-space comment\n"
            "      - Extra check\n\nexceptions:\n  - rule: HISS-11\n...\n"
        )
        declared = declared_status_contexts(commented.splitlines())
        self.assertEqual(declared, ["Secret scan", "Extra check"])
        self.assertEqual(target_check_faults("secrets.yml", workflow, ["Secret scan"], declared), [])
        empty_cases = (
            "overrides:\n  branch_protection:\n    status_contexts:\n",
            "overrides:\n  branch_protection:\n    status_contexts:\nexceptions:\n  - rule: HISS-11\n",
            "overrides:\n  branch_protection:\n    status_contexts:\n    review_mode: single_maintainer\n",
            "overrides:\n  branch_protection:\n    status_contexts:\n      # comment only\nexceptions:\n",
        )
        for text in empty_cases:  # bound: four empty status_contexts layouts
            with self.subTest(text=text):
                self.assertEqual(declared_status_contexts(text.splitlines()), [])

    def test_target_check_faults_refuses_expressions_and_bounds(self) -> None:
        """Expression job names, unnamed target jobs and oversized files fault; non-target workflows return `[]`."""
        expression_job = "jobs:\n  secrets:\n    name: Secret scan (${{ matrix.os }})\n"
        self.assertEqual(
            target_check_faults("secrets.yml", expression_job, ["Secret scan (linux)"], ["Secret scan (linux)"]),
            [
                'secrets.yml: job name "Secret scan (${{ matrix.os }})" '
                "contains ${{; expression check names cannot be declared"
            ],
        )
        self.assertEqual(target_check_faults("ci.yml", expression_job, [], []), [])
        unnamed_job = "jobs:\n  secrets:\n    runs-on: ubuntu-26.04\n"
        self.assertEqual(
            target_check_faults("secrets.yml", unnamed_job, ["secrets"], ["secrets"]),
            ["secrets.yml: no job name: under jobs:"],
        )
        over_bound = "\n" * (MAX_LINES + 1)
        self.assertEqual(
            target_check_faults("secrets.yml", over_bound, ["Secret scan"], ["Secret scan"]),
            [f"secrets.yml: {MAX_LINES + 1} lines, more than the bound of {MAX_LINES}"],
        )
        with self.assertRaises(ValueError):
            job_names([""] * (MAX_LINES + 1))

    def test_target_check_faults_unnamed_job_beside_named_job(self) -> None:
        """A target job without `name:` faults even when another job is named and declared."""
        named = "  secrets:\n    name: Secret scan\n    runs-on: ubuntu-26.04\n"
        unnamed = "  extra:  # a second job\n    runs-on: ubuntu-26.04\n"
        fault = 'secrets.yml: job "extra" has no name:; its required check would be the job id'
        cases = (
            ("unnamed job last", "jobs:\n" + named + unnamed, [fault]),
            ("unnamed job first", "jobs:\n" + unnamed + named, [fault]),
            ("every job named", "jobs:\n" + named + unnamed.replace("  # a second job\n", "\n    name: Extra\n"), [
                'secrets.yml: required check "Extra" missing from .github/rulesets/main.json',
                'secrets.yml: required check "Extra" not declared in '
                ".standards.yaml overrides.branch_protection.status_contexts",
            ]),
        )
        for label, workflow, want in cases:  # bound: three layouts
            with self.subTest(label=label):
                self.assertEqual(target_check_faults("secrets.yml", workflow, ["Secret scan"], ["Secret scan"]), want)
        self.assertEqual(target_check_faults("ci.yml", "jobs:\n" + named + unnamed, [], []), [])

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_target_check_faults_render_an_oversized_numeric_job_id(self) -> None:
        """An unnamed job keyed by a huge hexadecimal integer faults with the hexadecimal id instead of raising."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        sys.set_int_max_str_digits(sys.int_info.default_max_str_digits)
        key = "0x" + "f" * 4_000
        named = "  secrets:\n    name: Secret scan\n    runs-on: ubuntu-26.04\n"
        workflow = f"jobs:\n{named}  ? {key}\n  : {{runs-on: ubuntu-26.04}}\n"
        self.assertEqual(unnamed_jobs(workflow.splitlines()), [key])
        self.assertEqual(target_check_faults("secrets.yml", workflow, ["Secret scan"], ["Secret scan"]),
                         [f'secrets.yml: job "{key}" has no name:; its required check would be the job id'])
        self.assertEqual(unnamed_jobs(("jobs:\n" + named + "  extra:\n    runs-on: ubuntu-26.04\n").splitlines()),
                         ["extra"])

    def test_job_names_render_an_oversized_numeric_job_id(self) -> None:
        """Job names give a hexadecimal job id past the decimal conversion limit as written; a decimal one raises
        the shared loader's YAML error, which names the id's length and the limit instead of the id."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        sys.set_int_max_str_digits(sys.int_info.default_max_str_digits)
        key = "0x" + "f" * 4_000
        named = "  secrets:\n    name: Secret scan\n    runs-on: ubuntu-26.04\n"
        workflow = f"jobs:\n{named}  ? {key}\n  : {{runs-on: ubuntu-26.04}}\n"
        self.assertEqual(job_names(workflow.splitlines()), ["secrets", "Secret scan", key])
        self.assertEqual(job_names(workflow.splitlines(), include_ids=False), ["Secret scan"])
        self.assertEqual(job_names("jobs:\n  7:\n    runs-on: ubuntu-26.04\n".splitlines()), ["7"])
        decimal = f"jobs:\n  ? {'9' * 5_000}\n  : {{runs-on: ubuntu-26.04}}\n".splitlines()
        refused = r"invalid YAML: invalid YAML integer of 5000 characters: Exceeds the limit \(4300 digits\)"
        for read in (job_names, unnamed_jobs):  # bound: two readers
            with self.subTest(read=read.__name__), self.assertRaisesRegex(ValueError, refused):
                read(decimal)


if __name__ == "__main__":
    unittest.main()

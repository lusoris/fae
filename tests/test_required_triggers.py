# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that every workflow behind a required check starts on pull requests to every ruleset branch.

The declared branch ruleset (.github/rulesets/main.json) requires named checks
on pull requests to the branches it includes. A workflow that holds such a
check but filters its pull_request trigger to fewer branches, by changed paths
or to fewer event types never starts for some of those pull requests, and they
wait for the check forever. The reader is an allow-list over the top-level
`on:` mapping: an inline `on:`, `pull_request:` or `pull_request_target:` value, a
`pull_request_target` trigger outside `TARGET_WORKFLOWS`, a `pull_request` trigger inside `TARGET_WORKFLOWS`, any
filter other than a one-line `branches` or `types` list, a list item other than a plain or quoted name (a quoted
comma, an unmatched quote or an escape would read differently in YAML), a filter not indented by four spaces, a
negated pattern, a branch list that misses a ruleset branch, a missing type list or a type list that misses one of
opened, synchronize, reopened, ready_for_review and edited is a fault. A pull request marked ready for review must
start the check that its draft run stopped, and a base change must check the new base, so the list names those two
types beside the three default types. The top-level concurrency group of such a workflow references the pull request
number, draft state and head commit in expressions. Those fields keep runs for different pull requests, draft states
or heads in separate groups. Planted texts show each refusal.

One workflow starts on `pull_request_target` only: secrets.yml (TARGET_WORKFLOWS). The scanner behind its required
check must not be supplied by the head it judges, and GitHub runs the workflow file of the default branch on
`pull_request_target`, whereas `pull_request` takes the workflow file and configs from the head. In TARGET_WORKFLOWS
`pull_request` is a fault, a missing `pull_request_target` trigger is a fault, and `pull_request_target` takes the
same filter and type-list rules as `pull_request`. Every other workflow refuses `pull_request_target` and requires
`pull_request`.

On `pull_request_target`, `actions/checkout` at `3d3c42e5aac5ba805825da76410c181273ba90b1` (v7.0.1,
`input-helper.ts` and `unsafe-pr-checkout-helper.ts`) runs `assertSafePrCheckout` whenever a step is not the default
self-checkout (the workflow repository with no `ref` input) and throws on a fork pull request whose `repository`, `ref`
or resolved `commit` matches the pull request head unless `allow-unsafe-pr-checkout: true` is set. Every workflow whose
top-level `on:` mapping declares `pull_request_target` is checked by `target_checkout_faults` (files above `MAX_LINES`
return the line-bound fault): non-comment lines naming `actions/checkout` outside a `workflow_steps(all_jobs=True)`
step's `uses:` line fault once per line, while obfuscated `uses` keys and quoted or unpinned references are refused by
`test_workflow_pins.pin_faults`. After ignoring trailing `""` separator lines, each `actions/checkout` step is read by
an allow-list that accepts only an opening `      - <key>: ...` line (plain `[a-z][a-z0-9_-]*` key other than `with`),
distinct plain eight-space step keys (which close `with:`) including a step-level `uses`, at most one `        with:`
line followed only by spaces or ` #...`, distinct plain ten-space `with` entries (other than `uses`) while inside
`with:`, empty or single-line `VALUE` scalars (with optional ` #...`) after `:`, and `COMMENT` lines at any indentation
without closing `with:`; any other line faults the step once at its first unreadable line number, and a readable step
whose `with:` sets `repository` or `ref` must hold exact `          allow-unsafe-pr-checkout: true`, while a default
self-checkout with neither key needs no flag.

Praetor derives required status checks from `pull_request` workflows only and appends
`.standards.yaml` `overrides.branch_protection.status_contexts`, so deleting that entry and syncing drops a
`TARGET_WORKFLOWS` check from `.github/rulesets/main.json` while policy and ruleset still agree.
`declared_status_contexts` (raising `ValueError` above `MAX_LINES`) reads the allow-list path `overrides:` ->
`  branch_protection:` -> `    status_contexts:` (only spaces or ` #...` after `:`), skips comment lines, collects
six-space `- <name>` plain scalars (no quote, `#`, `[`, `{`, non-space whitespace, surrounding space, YAML indicator
start, `: ` mapping separator or trailing `:`), ends the item list at EOF, a document marker (`---` or `...`) or a 0-,
2- or 4-space mapping key (ignoring trailing `""` lines before that end, returning `[]` when an outer or
`status_contexts:` key is absent or outer keys are non-block), and raises `ValueError` naming the line on duplicate
path keys, other `status_contexts` headers, blank lines before further `status_contexts` lines or any other line under
`status_contexts:`. `target_check_faults` returns the line-bound fault above `MAX_LINES`, `[]` outside
`TARGET_WORKFLOWS`, a missing-name fault when `jobs:` declares no four-space `name:`, otherwise one fault per job
without its own `name:` (found by `unnamed_jobs`, since that check would carry the job id), the unexpandable-expression
fault when a job `name:` contains `${{`, and exact faults when a plain job `name:` is missing from
`.github/rulesets/main.json` or `.standards.yaml` `overrides.branch_protection.status_contexts` (ruleset fault first).
"""

from __future__ import annotations

import json
import re
import unittest

from test_workflow_pins import COMMENT, MAX_LINES, PIN, ROOT, USES, VALUE, workflow_files

RULESET = ROOT / ".github" / "rulesets" / "main.json"
SECRETS_WORKFLOW = ROOT / ".github" / "workflows" / "secrets.yml"
STANDARDS = ROOT / ".standards.yaml"
INCLUDE = re.compile(r"refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)")
EXPRESSION = re.compile(r"\$[{]{2}.*?[}]{2}")
TOP_KEY = re.compile(r"""(?P<key>'[^']*'|"[^"]*"|[A-Za-z_][A-Za-z0-9_-]*):(?P<rest>.*)""")
TRIGGER = re.compile(r"  (?P<key>[a-z_]+):(?P<rest>.*)")
FILTER = re.compile(r"    (?P<key>[A-Za-z_-]+):(?P<rest>.*)")
JOB_ID = re.compile(r"  (?P<id>[A-Za-z0-9_-]+):\s*(?:#.*)?")
JOB_NAME = re.compile(r"    name:\s*(?P<name>.+?)\s*")
FLOW_LIST = re.compile(r"\s*\[(?P<items>[^\]\[]*)\]\s*(?:#.*)?")
FLOW_ITEM = re.compile(r"""(?P<quote>['"]?)(?P<value>!?[A-Za-z0-9_.*/-]+)(?P=quote)""")
GROUP = re.compile(r"  group:(?P<rest>.*)")
GROUP_KEYS = (
    "github.event.pull_request.number", "github.event.pull_request.draft", "github.event.pull_request.head.sha",
)
LITERAL = re.compile(r"'(?:[^']|'')*'")
DOUBLE_QUOTED = re.compile(r'"[^"]*"')
REQUIRED_TYPES = ("opened", "synchronize", "reopened", "ready_for_review", "edited")
UNTYPED = "pull_request lists no types; the default types miss ready_for_review, edited"
UNTYPED_TARGET = "pull_request_target lists no types; the default types miss ready_for_review, edited"
UNTYPED_BY_EVENT = (("pull_request", UNTYPED), ("pull_request_target", UNTYPED_TARGET))
HEAD_CONTROLLED_PR = (
    "the pull_request run takes the workflow file and configs from the head, "
    "so this workflow starts on pull_request_target only"
)
TARGET_WORKFLOWS = frozenset({"secrets.yml"})
MAX_RULES = 64
STEP_NAME = re.compile(r"      (?:- |  )name:\s*(?P<name>.+?)\s*")
CHECKOUT_ACTION = "actions/checkout"
UNSAFE_CHECKOUT_KEY = "allow-unsafe-pr-checkout"
UNSAFE_CHECKOUT_LINE = f"          {UNSAFE_CHECKOUT_KEY}: true"
CUSTOM_CHECKOUT_KEYS = frozenset({"repository", "ref"})
KEY_PATTERN = r"[a-z][a-z0-9_-]*"
REST_PATTERN = rf"(?: +{VALUE})?(?: +#.*)? *"
STEP_OPEN = re.compile(rf"      - (?P<key>(?!with:){KEY_PATTERN}):{REST_PATTERN}\Z")
STEP_KEY = re.compile(rf"        (?P<key>(?!with:){KEY_PATTERN}):{REST_PATTERN}\Z")
WITH_HEADER = re.compile(r"        with:(?: +#.*| *)\Z")
WITH_ENTRY = re.compile(rf"          (?P<key>(?!uses:){KEY_PATTERN}):{REST_PATTERN}\Z")
STANDARDS_PATH = ("overrides", "branch_protection", "status_contexts")
HEADER_TAIL = re.compile(r"(?: +#.*| *)\Z")
DOC_MARKER = re.compile(r"(?:---|\.\.\.)(?: +#.*| *)\Z")
COMMENT_LINE = re.compile(r"[ \t]*#.*\Z")
STANDARDS_KEY = r"""'[^'\r\n]*'|"[^"\r\n]*"|[A-Za-z_][A-Za-z0-9_-]*"""
MAPPING_KEY = re.compile(rf"(?P<indent>(?:  ){{0,2}})(?P<key>{STANDARDS_KEY}):(?P<rest>.*)\Z")
PLAIN_HEAD = r"""(?:[^\s\-?:,\[\]{}#&*!|>'"%@`~]|[-?:](?=[^\s'"#\[{:]))"""
PLAIN_MID = r"""(?:(?= |\S)[^'"#\[{:]|:(?=[^\s'"#\[{]))"""
PLAIN_TAIL = r"""[^\s'"#\[{:]"""
STATUS_ITEM = re.compile(rf"      - (?P<name>{PLAIN_HEAD}(?:{PLAIN_MID}*{PLAIN_TAIL})?)\Z")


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


def name_pattern(name: str) -> re.Pattern[str]:
    """Return a regex for a job name in which each ${{ ... }} expression stands for any text."""
    parts = EXPRESSION.split(name.strip().strip("'\""))
    return re.compile(".+".join(re.escape(part) for part in parts))


def job_names(lines: list[str], *, include_ids: bool = True) -> list[str]:
    """Return the job ids (when include_ids is True) and job `name:` values under top-level `jobs:`.

    Raises ValueError when `lines` exceeds `MAX_LINES`."""
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow line count {len(lines)} exceeds {MAX_LINES}")
    names = []
    inside = False
    for line in lines:  # bound: MAX_LINES lines
        top = TOP_KEY.fullmatch(line)
        if top is not None:
            inside = top["key"] == "jobs"
            continue
        job = JOB_ID.fullmatch(line) if inside and include_ids else None
        named = JOB_NAME.fullmatch(line) if inside else None
        if job is not None:
            names.append(job["id"])
        elif named is not None:
            names.append(named["name"])
    return names


def unnamed_jobs(lines: list[str]) -> list[str]:
    """Return, in file order, the ids of jobs under top-level `jobs:` that set no four-space `name:`.

    Raises ValueError when `lines` exceeds `MAX_LINES`."""
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow line count {len(lines)} exceeds {MAX_LINES}")
    named: dict[str, bool] = {}
    current = None
    inside = False
    for line in lines:  # bound: MAX_LINES lines
        top = TOP_KEY.fullmatch(line)
        if top is not None:
            inside = top["key"] == "jobs"
            current = None
            continue
        job = JOB_ID.fullmatch(line) if inside else None
        if job is not None:
            current = job["id"]
            named.setdefault(current, False)
        elif current is not None and JOB_NAME.fullmatch(line) is not None:
            named[current] = True
    return [job_id for job_id, has_name in named.items() if not has_name]


def holds_check(text: str, context: str) -> bool:
    """Return whether a workflow text holds a job whose id or name gives the required check name."""
    return any(name_pattern(name).fullmatch(context) for name in job_names(text.splitlines()))


def on_lines(lines: list[str], name: str) -> tuple[list[tuple[int, str]], list[str]]:
    """Return the numbered lines of the top-level `on:` mapping and the fault of an inline `on:` value."""
    block = []
    faults = []
    inside = False
    for number, line in enumerate(lines, start=1):
        if not line.strip() or COMMENT.match(line):
            continue
        top = TOP_KEY.fullmatch(line)
        if top is not None:
            inside = top["key"].strip("'\"") == "on"
            if inside and top["rest"].strip() and not COMMENT.match(top["rest"]):
                faults.append(f"{name}:{number}: inline on: value; write the triggers as a mapping")
            continue
        if inside:
            block.append((number, line))
    return block, faults


def flow_items(rest: str) -> list[str] | None:
    """Return the items of a one-line `[a, 'b']` list of plain or quoted names, or None for any other shape.

    An item is letters, digits and `_.*/-` with an optional leading `!`, bare or in a matching pair of quotes. A
    quoted comma, an unmatched quote, an escape, an empty item or any other character makes the list unreadable.
    """
    listed = FLOW_LIST.fullmatch(rest)
    if listed is None:
        return None
    matches = [FLOW_ITEM.fullmatch(item.strip()) for item in listed["items"].split(",")]
    values = [match["value"] for match in matches if match is not None]
    return values if len(values) == len(matches) else None


def filter_fault(key: str, rest: str, branches: list[str], where: str, event: str = "pull_request") -> str | None:
    """Return why one filter of the pull_request or pull_request_target trigger (event) may skip a pull request."""
    if key not in ("branches", "types"):
        return f"{where}: {event} filter {key} may skip pull requests to ruleset branches"
    items = flow_items(rest)
    if items is None:
        return f"{where}: write the {event} {key} list on one line as [...] of plain or quoted names"
    if any(item.startswith("!") for item in items):
        return f"{where}: a negated pattern in {event} {key} may skip pull requests"
    need = branches if key == "branches" else list(REQUIRED_TYPES)
    missing = [item for item in need if item not in items]
    if missing:
        return f"{where}: {event} {key} miss {', '.join(missing)}"
    return None


def trigger_fault(line: str, where: str, watched: tuple[str, ...] = ("pull_request",)) -> tuple[str | None, str | None]:
    """Return the event a two-space `on:` line names and the fault of that line, if any.

    The events in watched are read as pull request triggers; pull_request or pull_request_target outside watched is a
    fault."""
    match = TRIGGER.fullmatch(line)
    if match is None:
        return None, f"{where}: unsupported on: layout; write each event as `  <event>:`"
    event = match["key"]
    if event == "pull_request_target" and event not in watched:
        return event, f"{where}: pull_request_target is not pull_request; required checks need pull_request"
    if event == "pull_request" and event not in watched:
        return event, f"{where}: {HEAD_CONTROLLED_PR}"
    rest = match["rest"]
    if event in watched and rest.strip() and not COMMENT.match(rest):
        return event, f"{where}: inline {event} value; write its filters as a mapping"
    return event, None


def watched_filter_fault(
    line: str, indent: int, branches: list[str], where: str, event: str
) -> tuple[bool, str | None]:
    """Return `(is_types_filter, fault)` for a line inside a watched pull-request event block."""
    match = FILTER.fullmatch(line) if indent == 4 else None
    if match is None:
        return False, f"{where}: unsupported {event} layout; indent each filter by four spaces"
    return match["key"] == "types", filter_fault(match["key"], match["rest"], branches, where, event)


def trigger_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Return why a workflow may not start on a pull request to every ruleset branch, or uses the wrong PR event."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    block, faults = on_lines(lines, name)
    watched = ("pull_request_target",) if name in TARGET_WORKFLOWS else ("pull_request",)
    event: str | None = None
    seen: set[str] = set()
    typed: set[str] = set()
    for number, line in block[:MAX_LINES]:  # bound: MAX_LINES lines
        where = f"{name}:{number}"
        indent = len(line) - len(line.lstrip(" "))
        fault = None
        if indent == 2:
            event, fault = trigger_fault(line, where, watched)
            if event in watched:
                seen.add(event)
        elif event in watched:
            is_types, fault = watched_filter_fault(line, indent, branches, where, event)
            if is_types:
                typed.add(event)
        elif indent in (0, 1, 3):
            fault = f"{where}: unsupported on: layout; indent events by two spaces"
        if fault is not None:
            faults.append(fault)
    if not seen:
        faults.append(f"{name}: no {watched[0]} trigger")
    for watched_event, untyped in UNTYPED_BY_EVENT:  # bound: two pull-request trigger events
        if watched_event in seen - typed:
            faults.append(f"{name}: {untyped}")
    return faults


def concurrency_group(lines: list[str]) -> str | None:
    """Return the top-level concurrency group, a folded `>-` value joined by spaces, or None without one."""
    parts: list[str] = []
    inside = folded = False
    for line in lines:
        top = TOP_KEY.fullmatch(line)
        if top is not None:
            if parts:
                break
            inside = top["key"] == "concurrency"
            continue
        if not inside or COMMENT.match(line):
            continue
        group = GROUP.fullmatch(line)
        if group is not None:
            folded = group["rest"].strip() in (">", ">-")
            parts.append("" if folded else group["rest"].strip())
        elif folded and line.startswith("    "):
            parts.append(line.strip())
        else:
            folded = False
    return " ".join(part for part in parts if part) if parts else None


def group_faults(text: str, name: str, keys: tuple[str, ...] = GROUP_KEYS) -> list[str]:
    """Return why the concurrency group of a workflow may let one pull request's run cancel another's.

    The group must name every key in keys (default GROUP_KEYS).

    Each key counts only as a whole name inside a `${{ }}` expression, outside its string literals: literal text
    outside an expression is the same for every pull request. GitHub expressions quote strings with single quotes
    and throw an error on a double-quoted one (Actions expressions reference, Literals), so that is a fault too."""
    group = concurrency_group(text.splitlines())
    if group is None:
        return [f"{name}: no top-level concurrency group; name the pull request number, draft state and head commit"]
    # Each expression span occupies at least one of the len(group) characters.
    spans = [LITERAL.sub("''", span) for span in EXPRESSION.findall(group)]
    double = f"{name}: concurrency group expression holds a double-quoted string, which GitHub refuses"
    # Both generators visit at most len(spans) expression spans.
    faults = [double] if any('"' in span for span in spans) else []
    refs = " ".join(DOUBLE_QUOTED.sub('""', span) for span in spans)
    # keys defaults to GROUP_KEYS: the pull request number, draft state and head commit.
    return faults + [f"{name}: concurrency group misses {key}" for key in keys
                     if not re.search(rf"(?<![\w.-]){re.escape(key)}(?![\w.-])", refs)]


def numbered_steps(lines: list[str], *, all_jobs: bool = False) -> list[list[tuple[int, str]]]:
    """Return `(line_number, line)` step blocks under the first `    steps:`, or every job's `    steps:` with all_jobs.

    A line whose first non-space character is `#` is a comment at any indentation: it does not end a step list and
    joins the current step block, so a step key after a comment indented less than six spaces stays in its block."""
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow line count {len(lines)} exceeds {MAX_LINES}")
    steps: list[list[tuple[int, str]]] = []
    in_steps = False
    for number, line in enumerate(lines, start=1):  # bound: MAX_LINES lines
        if line == "    steps:":
            in_steps = True
        elif in_steps and line and not line.startswith("      ") and not line.lstrip(" ").startswith("#"):
            if not all_jobs:
                break
            in_steps = False
        elif in_steps and line.startswith("      - "):
            steps.append([(number, line)])
        elif in_steps and steps:
            steps[-1].append((number, line))
    return steps


def workflow_steps(lines: list[str], *, all_jobs: bool = False) -> list[str]:
    """Return the step blocks under the first `    steps:` mapping, or under every job's `    steps:` with all_jobs.

    A line whose first non-space character is # is a comment at any indentation: it does not end a step list and
    joins the current step block, so a step key after a comment indented less than six spaces is still in its block
    (a column-0-only comment rule lost that key and let the exact block check pass)."""
    return [
        "\n".join(line for _number, line in step)  # bound: MAX_LINES lines
        for step in numbered_steps(lines, all_jobs=all_jobs)  # bound: MAX_LINES steps
    ]


def with_lines(step: str) -> list[str]:
    """Return the ten-space plain-key `WITH_ENTRY` lines of a step's `with:` block(s); comments keep `with:` open.

    A block opens on `WITH_HEADER` (`        with:` with only spaces or ` #...` after `:`), skips `COMMENT` lines at
    any indentation without closing, collects `WITH_ENTRY` lines, and closes at any other line."""
    lines = step.splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f"workflow step line count {len(lines)} exceeds {MAX_LINES}")
    found: list[str] = []
    inside = False
    for line in lines:  # bound: MAX_LINES lines
        if COMMENT.match(line):
            continue
        if WITH_HEADER.fullmatch(line) is not None:
            inside = True
        elif inside and WITH_ENTRY.fullmatch(line) is not None:
            found.append(line)
        elif inside:
            inside = False
    return found


def is_checkout_uses_line(line: str) -> bool:
    """Return whether `line` is a non-comment `USES` line whose action name before `@` is `actions/checkout`."""
    match = None if COMMENT.match(line) else USES.fullmatch(line)
    return match is not None and match["ref"].split("@", 1)[0] == CHECKOUT_ACTION


def is_checkout_step(step: str) -> bool:
    """Return whether step invokes `actions/checkout` on a non-comment `uses:` line."""
    return any(is_checkout_uses_line(line) for line in step.splitlines())  # bound: MAX_LINES lines


def step_label(step: str, index: int) -> str:
    """Return `steps[index] (<name>)` when the step has a `name:` line, else `steps[index]`."""
    for line in step.splitlines():  # bound: MAX_LINES lines
        match = None if COMMENT.match(line) else STEP_NAME.fullmatch(line)
        if match is not None:
            return f"steps[{index}] ({match['name']})"
    return f"steps[{index}]"


def is_default_checkout(entries: list[str]) -> bool:
    """Return True when no ten-space `with:` entry has key `repository` or `ref` before `:` (default self-checkout)."""
    return not any(
        line.startswith("          ") and line[10:].partition(":")[0] in CUSTOM_CHECKOUT_KEYS
        for line in entries  # bound: MAX_LINES lines
    )


def record_unique(seen: set[str], match: re.Match[str] | None) -> bool:
    """Return True and record `match['key']` in `seen` when `match` is present and its key has not been seen."""
    if match is None or match["key"] in seen:
        return False
    seen.add(match["key"])
    return True


def trim_trailing_empty(step: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Return `step` without trailing `""` separator lines (lines with spaces or tabs stay so they are checked)."""
    end = len(step)
    for index in range(len(step) - 1, -1, -1):  # bound: MAX_LINES lines
        if step[index][1] != "":
            break
        end = index
    return step[:end]


def unreadable_checkout_line(step: list[tuple[int, str]]) -> int | None:
    """Return the first 1-based line number in a checkout step outside the allow-list, or None when readable.

    Trailing empty (`""`) separator lines after the step are ignored; an empty or whitespace line inside the step is
    refused. Accepted lines: the opening `      - <key>: ...` line (plain key other than `with`), distinct plain
    eight-space step keys (which close `with:`), at most one `        with:` line with only spaces or ` #...` after
    `:`, distinct plain ten-space `with` entries (other than `uses`) while inside `with:`, empty or single-line `VALUE`
    scalars (with optional ` #...`) after `:`, and `COMMENT` lines at any indentation without closing `with:`."""
    step_keys: set[str] = set()
    with_keys: set[str] = set()
    in_with = False
    for index, (number, line) in enumerate(trim_trailing_empty(step)):  # bound: MAX_LINES lines
        if COMMENT.match(line):
            continue
        if index == 0:
            if not record_unique(step_keys, STEP_OPEN.fullmatch(line)):
                return number
        elif WITH_HEADER.fullmatch(line) is not None:
            if "with" in step_keys:
                return number
            step_keys.add("with")
            in_with = True
        elif record_unique(step_keys, STEP_KEY.fullmatch(line)):
            in_with = False
        elif not (in_with and record_unique(with_keys, WITH_ENTRY.fullmatch(line))):
            return number
    return None


def stray_checkout_faults(lines: list[str], steps: list[list[tuple[int, str]]], name: str) -> list[str]:
    """Return one fault per non-comment line naming `actions/checkout` outside a returned step's `uses:` line."""
    step_uses = {
        number
        for step in steps  # bound: MAX_LINES steps
        for number, line in step  # bound: MAX_LINES lines
        if is_checkout_uses_line(line)
    }
    return [
        f"{name}:{number}: {CHECKOUT_ACTION} outside a step uses: line; "
        "place checkout steps under `    steps:` with `      - ` items"
        for number, line in enumerate(lines, start=1)  # bound: MAX_LINES lines
        if not COMMENT.match(line) and CHECKOUT_ACTION in line and number not in step_uses
    ]


def starts_on_pull_request_target(lines: list[str], name: str) -> bool:
    """Return whether the top-level `on:` mapping of lines declares a `pull_request_target` trigger."""
    block, _ = on_lines(lines, name)
    for _number, line in block:  # bound: MAX_LINES lines
        match = TRIGGER.fullmatch(line)
        if match is not None and match["key"] == "pull_request_target":
            return True
    return False


def target_checkout_faults(text: str, name: str) -> list[str]:
    """Return allow-list, stray-reference and missing-opt-in checkout faults for a `pull_request_target` workflow.

    Texts above `MAX_LINES` return the line-bound fault, and workflows without `pull_request_target` under top-level
    `on:` return `[]`. Each `actions/checkout` step from `numbered_steps(..., all_jobs=True)` must satisfy
    `unreadable_checkout_line` (else one fault names the workflow, first unreadable line number and `step_label`), each
    readable step setting `repository` or `ref` in `with_lines` must hold exact `UNSAFE_CHECKOUT_LINE`, and
    `stray_checkout_faults` faults non-comment `actions/checkout` lines outside returned step `uses:` lines."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    if not starts_on_pull_request_target(lines, name):
        return []
    numbered = numbered_steps(lines, all_jobs=True)
    faults: list[str] = []
    for index, pair_step in enumerate(numbered):  # bound: MAX_LINES steps
        step = "\n".join(line for _number, line in pair_step)  # bound: MAX_LINES lines
        if not is_checkout_step(step):
            continue
        bad_line = unreadable_checkout_line(pair_step)
        if bad_line is not None:
            faults.append(
                f"{name}:{bad_line}: {step_label(step, index)}: reader cannot read checkout inputs; "
                "write with: as a block of plain keys"
            )
            continue
        entries = with_lines(step)
        if not is_default_checkout(entries) and UNSAFE_CHECKOUT_LINE not in entries:
            faults.append(
                f"{name}: {step_label(step, index)} sets repository or ref without {UNSAFE_CHECKOUT_KEY}: true; "
                "actions/checkout refuses a fork pull request head under pull_request_target without that flag"
            )
    faults.extend(stray_checkout_faults(lines, numbered, name))
    return faults


def unmatched_line_depth(line: str, depth: int) -> int | None:
    """Return the `STANDARDS_PATH` depth a line `MAPPING_KEY` does not match closes the open path to, else `None`.

    At depth 1 or 2, a non-blank line with n leading spaces, n below `2 * depth`, sits at an ancestor level and closes
    the path to `n // 2`; a tab-led line counts n = 0. Blank and whitespace-only lines, lines with n of `2 * depth` or
    more, and depth 0 or 3 return `None`."""
    if depth not in (1, 2) or line.strip() == "":
        return None
    indent = len(line) - len(line.lstrip(" "))
    return indent // 2 if indent < 2 * depth else None


def outer_standards_depth(number: int, line: str, depth: int, seen: set[int]) -> int | None:
    """Return the updated `STANDARDS_PATH` depth for a document marker or 0-, 2- or 4-space mapping key.

    Any other line returns `unmatched_line_depth(line, depth)`: at depth 1 or 2 a non-blank line indented less than
    the open path closes it to its own level; blank, whitespace-only and deeper lines, and depth 0 or 3, return `None`.
    Duplicate `overrides`, `branch_protection` (under `overrides:`) or `status_contexts` (under `branch_protection:`)
    keys, and any `status_contexts` header under `overrides.branch_protection` other than plain `    status_contexts:`
    (with optional spaces or ` #...`), raise `ValueError` naming `number`."""
    if DOC_MARKER.fullmatch(line) is not None:
        return 0
    match = MAPPING_KEY.fullmatch(line)
    if match is None:
        return unmatched_line_depth(line, depth)
    level = len(match["indent"]) // 2
    if level > depth:
        return depth
    target = STANDARDS_PATH[level]
    if match["key"].strip("'\"") != target:
        return level
    if level in seen:
        raise ValueError(f".standards.yaml:{number}: duplicate {target} key")
    seen.add(level)
    plain = match["key"] == target and HEADER_TAIL.fullmatch(match["rest"]) is not None
    if level == 2 and not plain:
        raise ValueError(f".standards.yaml:{number}: unsupported status_contexts header; write `    status_contexts:`")
    return level + 1 if plain else level


def declared_status_contexts(lines: list[str]) -> list[str]:
    """Return the plain-scalar items of `overrides.branch_protection.status_contexts` from `.standards.yaml` lines.

    Inputs above `MAX_LINES` raise `ValueError`. Accepts top-level `overrides:`, two-space `branch_protection:`,
    four-space `status_contexts:` (only spaces or ` #...` after `:`), comment lines (`[ \\t]*#.*`) at any indentation,
    and six-space `- <name>` plain scalars (no quote, `#`, `[`, `{`, non-space whitespace, surrounding space, YAML
    indicator start, `: ` mapping separator or trailing `:`). Missing or non-block outer keys return `[]`. Above the
    list, a non-blank line that is no such key and is indented less than the open `overrides` or `branch_protection`
    path closes that path (`unmatched_line_depth`), so a later `status_contexts:` under another parent is not read. Ends
    the item list at EOF, a document marker (`---` or `...`) or a 0-, 2- or 4-space mapping key (ignoring trailing
    `""` lines before that end); duplicate path keys, other `status_contexts` headers, blank lines before further
    `status_contexts` lines or any other line under `status_contexts:` raise `ValueError` naming the 1-based line."""
    if len(lines) > MAX_LINES:
        raise ValueError(f".standards.yaml line count {len(lines)} exceeds {MAX_LINES}")
    items: list[str] = []
    seen: set[int] = set()
    depth = 0
    blank_line: int | None = None
    for number, line in enumerate(lines, start=1):  # bound: MAX_LINES lines
        if COMMENT_LINE.fullmatch(line) is not None:
            continue
        next_depth = outer_standards_depth(number, line, depth, seen)
        if next_depth is not None:
            blank_line = None
            depth = next_depth
        elif depth == 3 and line == "":
            blank_line = blank_line or number
        elif depth == 3:
            item_match = STATUS_ITEM.fullmatch(line)
            if item_match is None or blank_line is not None:
                bad = blank_line or number
                raise ValueError(
                    f".standards.yaml:{bad}: unsupported status_contexts line; "
                    "write six-space `- <plain name>` items"
                )
            items.append(item_match["name"])
    return items


def target_check_faults(
    name: str, workflow_text: str, contexts: list[str], declared: list[str]
) -> list[str]:
    """Return missing-ruleset, undeclared and expression-name faults for a `TARGET_WORKFLOWS` workflow.

    Texts above `MAX_LINES` return the line-bound fault, workflows outside `TARGET_WORKFLOWS` return `[]`, and a
    target workflow with no four-space job `name:` under `jobs:` returns a missing-name fault. Otherwise each job
    without its own `name:` faults first, since its check would carry the job id; each job `name:` containing `${{`
    faults as unexpandable; every other job `name:` must appear in `contexts` (`.github/rulesets/main.json`) and in
    `declared` (`.standards.yaml` `overrides.branch_protection.status_contexts`), ruleset fault first."""
    lines = workflow_text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    if name not in TARGET_WORKFLOWS:
        return []
    checks = job_names(lines, include_ids=False)
    if not checks:
        return [f"{name}: no job name: under jobs:"]
    faults = [
        f'{name}: job "{job_id}" has no name:; its required check would be the job id'
        for job_id in unnamed_jobs(lines)
    ]
    for check in checks:  # bound: MAX_LINES job names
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


TYPES = "    types: [opened, synchronize, reopened, ready_for_review, edited]"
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

    def test_required_check_workflows_start_on_every_ruleset_branch(self) -> None:
        """Each required check is held by a workflow, and each such workflow starts on pull requests to all branches."""
        branches, contexts = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        self.assertTrue(branches and contexts, "the ruleset names no branch or no required check")
        held: set[str] = set()
        faults: list[str] = []
        for path in workflow_files():
            text = path.read_text(encoding="utf-8")
            found = {context for context in contexts if holds_check(text, context)}
            if found:
                held |= found
                faults.extend(trigger_faults(text, branches, path.name))
        self.assertEqual(sorted(set(contexts) - held), [], "required checks no workflow holds")
        self.assertEqual(faults, [])

    def test_full_filters_pass(self) -> None:
        """A full type list passes with a branch list naming every ruleset branch and with no branch list."""
        self.assertEqual(trigger_faults(GOOD, ["main", "lts-*"], "ok.yml"), [])
        bare = f"'on':\n  pull_request:\n{TYPES}\n  push:\n"
        self.assertEqual(trigger_faults(bare, ["main", "lts-*"], "ok.yml"), [])

    def test_missing_type_list_is_refused(self) -> None:
        """A pull_request trigger without a type list is a fault: the default types miss ready_for_review, edited."""
        for text in ("'on':\n  pull_request:\n", "'on':\n  pull_request:\n    branches: ['main']\n"):
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main"], "bad.yml"), [f"bad.yml: {UNTYPED}"])

    def test_main_only_filter_is_refused(self) -> None:
        """A pull_request branch list without lts-* is a fault while the ruleset includes lts-*."""
        text = GOOD.replace("    branches: ['main', 'lts-*']", "    branches: ['main']")
        self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"),
                         ["bad.yml:3: pull_request branches miss lts-*"])

    def test_skipping_filters_are_refused(self) -> None:
        """Path, ignore and negated filters and block lists are faults, and so is a type list short of one type."""
        cases = [("    branches: ['main', 'lts-*']", "bad.yml:3: ", line) for line in (
            "    paths: ['tools/**']", "    paths-ignore: ['docs/**']", "    branches-ignore: ['lts-old']",
            "    branches: ['main', 'lts-*', '!lts-old']", "    branches:", "    tags: ['v*']")]
        cases += [(TYPES, "bad.yml:4: ", line) for line in (
            "    types: [opened]", "    types: [closed]", "    types: [opened, synchronize, reopened]",
            "    types: [opened, synchronize, reopened, ready_for_review]")]
        for old, where, line in cases:
            with self.subTest(line=line):
                faults = trigger_faults(GOOD.replace(old, line), ["main", "lts-*"], "bad.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith(where), faults)

    def test_unreadable_list_items_are_refused(self) -> None:
        """A quoted comma, an escape, an unmatched or a doubled quote in a list item is a fault; plain names pass."""
        layout = "write the pull_request branches list on one line as [...] of plain or quoted names"
        old = "    branches: ['main', 'lts-*']"
        for line in ("    branches: ['main, lts-*']", "    branches: ['main', 'lts-*', \"\\u0021main\"]",
                     "    branches: ['main', 'lts-*]", "    branches: ['main', 'lts-*', 'it''s']"):
            with self.subTest(line=line):
                faults = trigger_faults(GOOD.replace(old, line), ["main", "lts-*"], "bad.yml")
                self.assertEqual(faults, [f"bad.yml:3: {layout}"])
        plain = GOOD.replace(old, "    branches: [main, \"lts-*\"]")
        self.assertEqual(trigger_faults(plain, ["main", "lts-*"], "ok.yml"), [])

    def test_concurrency_groups_name_pull_request_and_head(self) -> None:
        """Each required-check workflow's group references pull request number, draft state and head commit."""
        _, contexts = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        faults: list[str] = []
        workflows = workflow_files()
        # Discovery supplies len(workflows) workflow paths, each checked against len(contexts) required contexts.
        for path in workflows:
            text = path.read_text(encoding="utf-8")
            if any(holds_check(text, context) for context in contexts):
                faults.extend(group_faults(text, path.name))
        self.assertEqual(faults, [])

    def test_concurrency_group_shapes(self) -> None:
        """Folded and inline groups pass with all three keys, and missing keys or groups are faults."""
        folded = ("concurrency:\n  group: >-\n"
                  "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
                  "    github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha || github.run_id }}\n"
                  "  cancel-in-progress: true\n")
        self.assertEqual(group_faults(GOOD + folded, "ok.yml"), [])
        draft = "${{ github.event.pull_request.draft }}-"
        inline = ("concurrency:\n  group: ${{ github.event.pull_request.number }}-"
                  + draft + "${{ github.event.pull_request.head.sha }}\n")
        self.assertEqual(group_faults(GOOD + inline, "ok.yml"), [])
        head = ("concurrency:\n  group: >-\n    ${{ github.workflow }}-${{ github.event.pull_request.head.sha ||\n"
                "    github.run_id }}\n")
        self.assertEqual(group_faults(GOOD + head, "bad.yml"),
                         ["bad.yml: concurrency group misses github.event.pull_request.number",
                          "bad.yml: concurrency group misses github.event.pull_request.draft"])
        self.assertEqual(len(group_faults(GOOD, "bad.yml")), 1)
        self.assertEqual(group_faults(GOOD + inline.replace(draft, ""), "bad.yml"),
                         ["bad.yml: concurrency group misses github.event.pull_request.draft"])

    def test_group_keys_must_sit_in_expressions(self) -> None:
        """A key named as literal text, in a string literal or as part of a longer name is a fault; an expression
        reference passes."""
        number = "bad.yml: concurrency group misses github.event.pull_request.number"
        sha = "bad.yml: concurrency group misses github.event.pull_request.head.sha"
        prefix = GOOD + "concurrency:\n  group: ${{ github.event.pull_request.draft }}-"
        cases = (("github.event.pull_request.number-github.event.pull_request.head.sha", [number, sha]),
                 ("${{ 'github.event.pull_request.number' }}-${{ 'github.event.pull_request.head.sha' }}",
                  [number, sha]),
                 ("${{ github.workflow }}-github.event.pull_request.number-github.event.pull_request.head.sha",
                  [number, sha]),
                 ("${{ github.event.pull_request.number }}-github.event.pull_request.head.sha", [sha]),
                 ("${{ github.event.pull_request.numbers }}-${{ github.event.pull_request.head.sha }}", [number]),
                 ("${{ github.workflow }}-${{ format('{0}-{1}', github.event.pull_request.number, "
                  "github.event.pull_request.head.sha) }}", []))
        # The fixture contains len(cases) group expressions.
        for group, want in cases:
            with self.subTest(group=group):
                self.assertEqual(group_faults(prefix + group + "\n", "bad.yml"), want)

    def test_double_quoted_strings_in_group_expressions_are_refused(self) -> None:
        """GitHub throws an error on a double-quoted string inside an expression, so the group check faults it and
        counts no key inside it; a double quote inside a single-quoted literal or outside the expression passes."""
        quoted = "bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"
        number = "bad.yml: concurrency group misses github.event.pull_request.number"
        draft = "${{ github.event.pull_request.draft }}-"
        cases = (('${{ "github.event.pull_request.number" }}-${{ github.event.pull_request.head.sha }}',
                  [quoted, number]),
                 ('${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}-${{ "x" }}',
                  [quoted]),
                 ("${{ format('\"{0}\"-{1}', github.event.pull_request.number, "
                  "github.event.pull_request.head.sha) }}", []),
                 ('"${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"', []))
        # The fixture contains len(cases) placements of double quotes.
        for group, want in cases:
            with self.subTest(group=group):
                value = '"' + draft + group[1:] if group.startswith('"') else draft + group
                self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {value}\n", "bad.yml"), want)

    def test_filters_at_other_depths_are_refused(self) -> None:
        """A pull_request filter indented by other than four spaces is a fault, not a line the reader skips."""
        layout = "unsupported pull_request layout; indent each filter by four spaces"
        cases = (("    branches: ['main', 'lts-*']", "      branches: ['main']", [f"bad.yml:3: {layout}"]),
                 (TYPES, f"{TYPES}\n     paths: ['tools/**']", [f"bad.yml:5: {layout}"]),
                 (TYPES, f"  {TYPES}", [f"bad.yml:4: {layout}", f"bad.yml: {UNTYPED}"]))
        for old, new, want in cases:
            with self.subTest(new=new):
                self.assertEqual(trigger_faults(GOOD.replace(old, new), ["main", "lts-*"], "bad.yml"), want)

    def test_other_trigger_shapes_are_refused(self) -> None:
        """Inline values, pull_request_target, a sequence of events and a missing pull_request are faults."""
        for text in ("on: [push, pull_request]\n", "on: pull_request\n", "'on':\n  pull_request: {branches: [main]}\n",
                     "'on':\n  pull_request_target:\n", "'on':\n  - pull_request\n", "'on':\n  push:\n",
                     "jobs:\n  a:\n"):
            with self.subTest(text=text):
                self.assertTrue(trigger_faults(text, ["main"], "bad.yml"))

    def test_target_workflow_reads_pull_request_target_like_pull_request(self) -> None:
        """In secrets.yml pull_request_target alone with its type list passes, and pull_request is refused."""
        both = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n{TYPES}\n  push:\n"
        only = f"'on':\n  pull_request_target:\n{TYPES}\n  push:\n"
        self.assertEqual(
            trigger_faults(both, ["main", "lts-*"], "secrets.yml"),
            [f"secrets.yml:2: {HEAD_CONTROLLED_PR}"],
        )
        self.assertEqual(trigger_faults(only, ["main", "lts-*"], "secrets.yml"), [])
        branched = only.replace(TYPES, f"    branches: ['main', 'lts-*']\n{TYPES}")
        self.assertEqual(trigger_faults(branched, ["main", "lts-*"], "secrets.yml"), [])

    def test_target_workflow_needs_a_type_list_per_event(self) -> None:
        """In secrets.yml pull_request_target without its own type list faults, and pull_request faults at its line."""
        bare = "'on':\n  pull_request_target:\n"
        self.assertEqual(trigger_faults(bare, ["main"], "secrets.yml"), [f"secrets.yml: {UNTYPED_TARGET}"])
        typed_request = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n"
        self.assertEqual(
            trigger_faults(typed_request, ["main"], "secrets.yml"),
            [f"secrets.yml:2: {HEAD_CONTROLLED_PR}", f"secrets.yml: {UNTYPED_TARGET}"],
        )
        typed_target = f"'on':\n  pull_request:\n  pull_request_target:\n{TYPES}\n"
        self.assertEqual(
            trigger_faults(typed_target, ["main"], "secrets.yml"),
            [f"secrets.yml:2: {HEAD_CONTROLLED_PR}"],
        )
        neither = "'on':\n  pull_request:\n  pull_request_target:\n"
        self.assertEqual(
            trigger_faults(neither, ["main"], "secrets.yml"),
            [f"secrets.yml:2: {HEAD_CONTROLLED_PR}", f"secrets.yml: {UNTYPED_TARGET}"],
        )

    def test_secrets_workflow_starts_on_pull_request_target_only(self) -> None:
        """Real secrets.yml passes; adding pull_request or dropping pull_request_target gives the exact single fault."""
        branches, _ = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        base = SECRETS_WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(trigger_faults(base, branches, "secrets.yml"), [])
        prt_block = f"  pull_request_target:\n{TYPES}\n"
        pr_block = f"  pull_request:\n{TYPES}\n"
        with_pr = base.replace(prt_block, pr_block + prt_block, 1)
        self.assertNotEqual(with_pr, base)
        pr_line = with_pr.splitlines().index("  pull_request:") + 1
        self.assertEqual(
            trigger_faults(with_pr, branches, "secrets.yml"),
            [f"secrets.yml:{pr_line}: {HEAD_CONTROLLED_PR}"],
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
            [f"secrets.yml:{pr_line}: {HEAD_CONTROLLED_PR}", "secrets.yml: no pull_request_target trigger"],
        )

    def test_target_workflow_filters_name_pull_request_target(self) -> None:
        """Path, negated, one-line and short-type filters under pull_request_target give faults naming it."""
        base = f"'on':\n  pull_request_target:\n{TYPES}\n"
        cases = (
            (TYPES, "    paths: ['tools/**']",
             "secrets.yml:3: pull_request_target filter paths may skip pull requests to ruleset branches"),
            (TYPES, "    branches: ['main', '!lts-old']",
             "secrets.yml:3: a negated pattern in pull_request_target branches may skip pull requests"),
            (TYPES, "    types:",
             "secrets.yml:3: write the pull_request_target types list on one line as [...] of plain or quoted names"),
            (TYPES, "    types: [opened]",
             "secrets.yml:3: pull_request_target types miss synchronize, reopened, ready_for_review, edited"),
            (TYPES, f"  {TYPES}",
             "secrets.yml:3: unsupported pull_request_target layout; indent each filter by four spaces"),
        )
        for old, line, want in cases:
            with self.subTest(line=line):
                faults = trigger_faults(base.replace(old, line), ["main", "lts-*"], "secrets.yml")
                self.assertEqual(faults[0], want)
        inline = "'on':\n  pull_request_target: {branches: [main]}\n"
        self.assertEqual(trigger_faults(inline, ["main"], "secrets.yml")[0],
                         "secrets.yml:2: inline pull_request_target value; write its filters as a mapping")

    def test_other_workflows_refuse_pull_request_target(self) -> None:
        """Outside TARGET_WORKFLOWS pull_request alone passes and pull_request_target keeps the existing fault."""
        self.assertEqual(TARGET_WORKFLOWS, frozenset({"secrets.yml"}))
        refused = "other.yml:4: pull_request_target is not pull_request; required checks need pull_request"
        pr_only = f"'on':\n  pull_request:\n{TYPES}\n"
        self.assertEqual(trigger_faults(pr_only, ["main"], "other.yml"), [])
        only = f"'on':\n  pull_request_target:\n{TYPES}\n"
        self.assertEqual(trigger_faults(only, ["main"], "other.yml"),
                         ["other.yml:2: pull_request_target is not pull_request; required checks need pull_request",
                          "other.yml: no pull_request trigger"])
        both = f"'on':\n  pull_request:\n{TYPES}\n  pull_request_target:\n"
        self.assertEqual(trigger_faults(both, ["main"], "other.yml"), [refused])
        self.assertEqual(
            trigger_faults(both, ["main"], "secrets.yml"),
            [f"secrets.yml:2: {HEAD_CONTROLLED_PR}", f"secrets.yml: {UNTYPED_TARGET}"],
        )

    def test_group_keys_parameter_adds_required_names(self) -> None:
        """group_faults checks the extra keys it is given and keeps GROUP_KEYS as the default."""
        group = ("concurrency:\n  group: ${{ github.event.pull_request.number }}-"
                 "${{ github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha }}\n")
        extra = GROUP_KEYS + ("github.event_name",)
        self.assertEqual(group_faults(GOOD + group, "ok.yml"), [])
        self.assertEqual(group_faults(GOOD + group, "bad.yml", extra),
                         ["bad.yml: concurrency group misses github.event_name"])
        named = group.replace("group: ", "group: ${{ github.event_name }}-")
        self.assertEqual(group_faults(GOOD + named, "ok.yml", extra), [])

    def test_job_names_with_expressions_match_their_checks(self) -> None:
        """An expression in a job name stands for any non-empty text; a plain name and a job id match exactly."""
        text = GOOD + "  reuse:\n    name: REUSE lint\n  plain:\n    runs-on: x\n"
        self.assertTrue(holds_check(text, "CodeQL (python)"))
        self.assertFalse(holds_check(text, "CodeQL ()"))
        self.assertTrue(holds_check(text, "REUSE lint"))
        self.assertFalse(holds_check(text, "REUSE lint (extra)"))
        self.assertTrue(holds_check(text, "plain"))
        self.assertFalse(holds_check(text, "push"))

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
        workflow = "jobs:\n  build:\n    name: CI\n  matrix:\n    name: CI (${{ matrix.os }})\n"
        self.assertFalse(holds_check(workflow, "CI\n"))
        self.assertTrue(holds_check(workflow, "CI"))
        self.assertFalse(holds_check(workflow, "CI (linux)\n"))
        self.assertTrue(holds_check(workflow, "CI (linux)"))

    def test_pull_request_target_workflows_opt_in_non_default_checkouts(self) -> None:
        """Every repository workflow passes target_checkout_faults, and secrets.yml exercises pull_request_target."""
        target_names: list[str] = []
        faults: list[str] = []
        for path in workflow_files():  # bound: MAX_FILES workflows
            text = path.read_text(encoding="utf-8")
            if starts_on_pull_request_target(text.splitlines(), path.name):
                target_names.append(path.name)
            faults.extend(target_checkout_faults(text, path.name))
        self.assertEqual(target_names, ["secrets.yml"])
        self.assertEqual(faults, [])

    def test_secrets_workflow_requires_unsafe_flag_on_data_checkout(self) -> None:
        """Real secrets.yml gives no fault; removing the flag line or setting it false gives the exact step fault."""
        base = SECRETS_WORKFLOW.read_text(encoding="utf-8")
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
    def _unreadable(line: int, label: str = "steps[0] (Head)") -> str:
        """Build the exact unreadable-step fault string for `prt.yml` at `line` and `label`."""
        return f"prt.yml:{line}: {label}: reader cannot read checkout inputs; write with: as a block of plain keys"

    def test_target_checkout_refuses_non_plain_keys_indentation_inline_and_merges(self) -> None:
        """Quoted, tagged, more-indented, inline, anchored and `<<` merge checkout shapes give exact line faults."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        cases = (
            ("quoted_ref", f'      - name: Head\n{uses}        with:\n          "ref": x\n', "", 10),
            ("quoted_repository", f"      - name: Head\n{uses}        with:\n          'repository': o/r\n", "", 10),
            ("twelve_space_ref", f"      - name: Head\n{uses}        with:\n            ref: x\n", "", 10),
            ("inline_with", f"      - name: Head\n{uses}        with: {{ref: x}}\n", "", 9),
            ("with_anchor", f"      - name: Head\n{uses}        with: &w\n          ref: x\n", "", 9),
            ("with_merge", f"      - name: Head\n{uses}        with:\n          <<: *w\n", "x-w: &w\n  ref: x\n", 12),
            (
                "with_merge_override",
                f"      - name: Head\n{uses}        with:\n          <<: *w\n{UNSAFE_CHECKOUT_LINE}\n",
                "x-w: &w\n  ref: x\n",
                12,
            ),
            (
                "step_merge",
                f"      - name: Head\n        <<: *s\n{uses}",
                "x-s: &s\n  with:\n    ref: x\n",
                11,
            ),
            ("tagged_ref", f"      - name: Head\n{uses}        with:\n          !!str ref: x\n", "", 10),
        )
        for label, step_body, preamble, line in cases:  # bound: nine planted unreadable checkout cases
            with self.subTest(case=label):
                workflow = self._prt_checkout(step_body, preamble)
                self.assertEqual(target_checkout_faults(workflow, "prt.yml"), [self._unreadable(line)])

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
        self.assertEqual(target_checkout_faults(SECRETS_WORKFLOW.read_text(encoding="utf-8"), "secrets.yml"), [])
        self.assertEqual(target_checkout_faults(plain_opted_in, "prt.yml"), [])
        self.assertEqual(target_checkout_faults(comments_only_with, "prt.yml"), [])
        self.assertEqual(with_lines(f"      - name: Self\n{uses}        with:\n          # c\n"), [])
        self.assertEqual(target_checkout_faults(default_depth, "prt.yml"), [])

    def test_target_checkout_refuses_nested_non_with_duplicates_and_unclosed_values(self) -> None:
        """Nested lines outside `with:`, blank lines inside a step, duplicate keys and multi-line values fault once at
        the first bad line."""
        uses = f"        uses: actions/checkout@{PIN}  # v7.0.1\n"
        cases = (
            ("nested_under_env", f"      - name: Head\n{uses}        env:\n          A: 1\n          B: 2\n", 10),
            (
                "ten_space_after_step_key_closes_with",
                f"      - name: Head\n{uses}        with:\n          fetch-depth: 1\n"
                "        if: true\n          ref: x\n",
                12,
            ),
            ("opening_with_key", f"      - with:\n          ref: x\n{uses}", 7),
            ("duplicate_with_header", f"      - name: Head\n{uses}        with:\n        with:\n", 10),
            (
                "duplicate_unsafe_flag",
                f"      - name: Head\n{uses}        with:\n          ref: x\n"
                f"{UNSAFE_CHECKOUT_LINE}\n          {UNSAFE_CHECKOUT_KEY}: false\n",
                12,
            ),
            (
                "unclosed_quote_in_with",
                f'      - name: Head\n{uses}        with:\n          ref: x\n          path: "scan\n'
                f'{UNSAFE_CHECKOUT_LINE}\n          end: x"\n',
                11,
            ),
            ("blank_inside_with", f"      - name: Head\n{uses}        with:\n\n          ref: x\n", 10),
            (
                "key_anchor_and_alias",
                f"      - name: Head\n{uses}        with:\n          &k ref: x\n          *k: y\n",
                10,
            ),
            ("uses_nested_in_with", f"      - name: Head\n        with:\n  {uses}", 9),
        )
        for label, step_body, line in cases:  # bound: nine step-shape edge cases
            with self.subTest(case=label):
                expected_label = "steps[0]" if label == "opening_with_key" else "steps[0] (Head)"
                self.assertEqual(
                    target_checkout_faults(self._prt_checkout(step_body), "prt.yml"),
                    [self._unreadable(line, expected_label)],
                )

    def test_target_checkout_refuses_checkout_references_outside_returned_step_uses(self) -> None:
        """Non-comment `actions/checkout` lines outside `workflow_steps(all_jobs=True)` `uses:` lines fault once per
        line; comments pass."""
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
        self.assertEqual(target_checkout_faults(four_space, "prt.yml"), [f"prt.yml:7: {stray_tail}"])
        self.assertEqual(target_checkout_faults(commented_steps, "prt.yml"), [f"prt.yml:7: {stray_tail}"])
        self.assertEqual(target_checkout_faults(flow_step, "prt.yml"), [f"prt.yml:7: {stray_tail}"])
        self.assertEqual(target_checkout_faults(comment_only, "prt.yml"), [])

    def test_target_workflow_checks_stay_declared_required(self) -> None:
        """Every TARGET_WORKFLOWS file keeps its job check names in main.json and .standards.yaml."""
        _, contexts = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        declared = declared_status_contexts(STANDARDS.read_text(encoding="utf-8").splitlines())
        seen: set[str] = set()
        faults: list[str] = []
        for path in workflow_files():  # bound: MAX_FILES workflows
            if path.name in TARGET_WORKFLOWS:
                seen.add(path.name)
                faults.extend(target_check_faults(path.name, path.read_text(encoding="utf-8"), contexts, declared))
        self.assertEqual(seen, TARGET_WORKFLOWS)
        self.assertEqual(faults, [])

    def test_target_check_faults_missing_declarations_and_ruleset_entries(self) -> None:
        """Planted .standards.yaml texts and ruleset contexts without Secret scan give exact ordered faults."""
        workflow = SECRETS_WORKFLOW.read_text(encoding="utf-8")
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
        workflow = SECRETS_WORKFLOW.read_text(encoding="utf-8")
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
            "'overrides':\n  branch_protection:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  'branch_protection':\n    status_contexts:\n      - Secret scan\n",
            "overrides: {}\n",
            "overrides:\n  branch_protection: {}\n",
            "overrides:\n  branch_protection:\n    review_mode: single_maintainer\n"
            "  other.key:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  branch_protection:\n    review_mode: single_maintainer\n"
            "  other key:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  branch_protection:\n    review_mode: x\n"
            "other.key:\n  branch_protection:\n    status_contexts:\n      - Secret scan\n",
            "overrides:\n  branch_protection:\n\tother:\n    status_contexts:\n      - Secret scan\n",
        )
        for planted in cases:  # bound: thirteen non-matching parent shapes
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

    def test_declared_status_contexts_refuses_flow_quoted_and_misindented_items(self) -> None:
        """Flow lists, quoted or indicator items, wrong indentations, blank gaps and duplicates raise ValueError."""
        head = "overrides:\n  branch_protection:\n"
        cases = (
            ("flow_list", head + "    status_contexts: [Secret scan]\n", 3),
            ("empty_flow_list", head + "    status_contexts: []\n", 3),
            ("inline_scalar", head + "    status_contexts: Secret scan\n", 3),
            ("unspaced_comment", head + "    status_contexts:#note\n      - Secret scan\n", 3),
            ("quoted_header", head + "    'status_contexts':\n      - Secret scan\n", 3),
            ("single_quoted_item", head + "    status_contexts:\n      - 'Secret scan'\n", 4),
            ("double_quoted_item", head + '    status_contexts:\n      - "Secret scan"\n', 4),
            ("four_space_item", head + "    status_contexts:\n    - Secret scan\n", 4),
            ("eight_space_item", head + "    status_contexts:\n        - Secret scan\n", 4),
            ("two_space_item", head + "    status_contexts:\n  - Secret scan\n", 4),
            ("five_space_item", head + "    status_contexts:\n     - Secret scan\n", 4),
            ("inline_item_comment", head + "    status_contexts:\n      - Secret scan # note\n", 4),
            ("flow_item", head + "    status_contexts:\n      - [Secret scan]\n", 4),
            ("brace_item", head + "    status_contexts:\n      - CI (${{ matrix.os }})\n", 4),
            ("leading_space_item", head + "    status_contexts:\n      -  Secret scan\n", 4),
            ("trailing_space_item", head + "    status_contexts:\n      - Secret scan \n", 4),
            ("tab_in_item", head + "    status_contexts:\n      - Secret\tscan\n", 4),
            ("mapping_item", head + "    status_contexts:\n      - key: value\n", 4),
            ("trailing_colon_item", head + "    status_contexts:\n      - Secret scan:\n", 4),
            ("anchor_item", head + "    status_contexts:\n      - &s Secret scan\n", 4),
            ("blank_between_items", head + "    status_contexts:\n      - First\n\n      - Secret scan\n", 5),
            ("duplicate_status_contexts", head + "    status_contexts:\n      - A\n    status_contexts:\n", 5),
            ("duplicate_branch_protection", head + "    status_contexts:\n      - A\n  branch_protection:\n", 5),
            ("duplicate_overrides", head + "    status_contexts:\n      - A\noverrides:\n", 5),
        )
        for label, text, line in cases:  # bound: twenty-four invalid status_contexts shapes
            with self.subTest(case=label):
                with self.assertRaises(ValueError) as caught:
                    declared_status_contexts(text.splitlines())
                self.assertIn(f".standards.yaml:{line}:", str(caught.exception))
        with self.assertRaises(ValueError) as over_bound:
            declared_status_contexts([""] * (MAX_LINES + 1))
        self.assertIn(str(MAX_LINES), str(over_bound.exception))

    def test_declared_status_contexts_comments_extra_names_and_empty_block(self) -> None:
        """Comments between items and extra declared names pass; empty `status_contexts:` blocks return `[]`."""
        workflow = SECRETS_WORKFLOW.read_text(encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()

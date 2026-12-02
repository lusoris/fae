# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that every workflow behind a required check starts on pull requests to every ruleset branch.

The declared branch ruleset (.github/rulesets/main.json) requires named checks
on pull requests to the branches it includes. A workflow that holds such a
check but filters its pull_request trigger to fewer branches, by changed paths
or to fewer event types never starts for some of those pull requests, and they
wait for the check forever. The reader has an allow-list for the top-level
keys and the `on:` mapping: an unsupported top-level line (anything at column 0
other than one leading `---` marker or a plain or quoted key name without
escapes followed by `:` and whitespace or end of line), a top-level key outside
`WORKFLOW_KEYS`, a repeated top-level key, an unsupported inline value on a
non-`on` top-level key, an inline `on:` or event value, a `pull_request_target`
trigger, any `pull_request` filter other than a one-line `branches` or `types`
list, a plain list item or event-child scalar outside `ACTIVITY_TYPES` and
holding none of `_.*/-` (which YAML could read as a boolean, null, number or
timestamp), a quoted item with a comma, unmatched quote or escape, a filter not
indented by four spaces, a child of another event not indented by four spaces,
mixing list items and keys or outside the single-scalar or flow-list
allow-list, a second top-level `on` key, a repeated trigger or `pull_request`
filter key, a negated pattern, a branch list that misses a ruleset branch, a
missing type list or a type list that misses one of opened, synchronize,
reopened, ready_for_review and edited is a fault. Before splitting lines, the
reader faults the first character outside LF, CR, ASCII space through `~`,
and printable characters above U+007F (`str.isprintable()`). This rule is
stricter than YAML: it refuses tabs even in comments, U+0085, U+2028, U+2029
and a byte order mark. Under other top-level keys, the reader accepts blank
lines, comments, and consistently indented mappings and sequences. Keys are
plain `[A-Za-z0-9_][A-Za-z0-9_.-]*` names or quoted names without escapes. An
empty mapping value opens a child block. A sequence entry with an inline key
starts a mapping two columns past the dash. Values are one-line quoted or
plain scalars, empty collections, one-line flow lists, or `|`, `|-`, `>` and
`>-` block scalars. Plain values start with `[A-Za-z0-9_$./(~+]` and have no
colon followed by a space or end of value. Scalar content is opaque at or
beyond the first content indent and ends at or before the key column. This
subset refuses complex `?` keys, anchors `&`, aliases `*`, tags `!`, directives
`%`, `@` and backtick starts,
multiline flow collections and quoted scalars, plain continuation lines, flow
mappings as block entries, and block scalar indentation indicators. Quote
date-like plain scalars and integers outside the constructor's safe range.
Nested blocks also have a depth limit to stay within the oracle's parser
stack. A pull request marked ready for review must start the check that its
draft run stopped, and a base change must check the new base, so the list
names those two types beside the three default types. The top-level
concurrency group of such a workflow names the pull request number
and its head commit as expression references
(`${{ github.event.pull_request.number }}`, not literal text), so two pull
requests from one head commit (to main and to an lts-* branch) never cancel
each other's required runs. Planted texts show each refusal.
"""

from __future__ import annotations

import json
import re
import sys
import unittest

from test_workflow_pins import COMMENT, MAX_LINES, ROOT, workflow_files

RULESET = ROOT / ".github" / "rulesets" / "main.json"
INCLUDE = re.compile(r"^refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)$")
EXPRESSION = re.compile(r"\$[{]{2}.*?[}]{2}")
# Top-level properties from SchemaStore src/schemas/json/github-workflow.json at commit
# 74d960e72a75cd331f25a6ba842ad232677b2d85 (Apache-2.0; checked 2026-12-02; additionalProperties: false).
WORKFLOW_KEYS = (
    "cache-mode",
    "concurrency",
    "defaults",
    "env",
    "jobs",
    "name",
    "on",
    "permissions",
    "run-name",
)
# Every `types` item enum value from SchemaStore src/schemas/json/github-workflow.json at commit
# 74d960e72a75cd331f25a6ba842ad232677b2d85 (Apache-2.0; checked 2026-12-02; 49 names).
ACTIVITY_TYPES = (
    "answered", "assigned", "auto_merge_disabled", "auto_merge_enabled", "category_changed",
    "checks_requested", "closed", "completed", "converted", "converted_to_draft", "created", "deleted",
    "demilestoned", "dequeued", "dismissed", "edited", "enqueued", "field_added", "field_removed",
    "in_progress", "labeled", "locked", "milestoned", "moved", "opened", "pinned", "prereleased",
    "published", "ready_for_review", "released", "reopened", "requested", "requested_action",
    "rerequested", "review_request_removed", "review_requested", "status_changed", "submitted",
    "synchronize", "transferred", "typed", "unanswered", "unassigned", "unlabeled", "unlocked",
    "unpinned", "unpublished", "untyped", "updated",
)
TAIL = r"(?: +#.*| *)"
MAX_SIMPLE_KEY = 1024  # YAML simple-key character limit, including quotes.
MAX_BLOCK_DEPTH = 128  # Leave headroom for PyYAML's recursive document composer.
TOP_KEY = re.compile(r"""^(?P<key>'[^']*'|"[^"]*"|[A-Za-z_][A-Za-z0-9_-]*):(?P<rest>(?: .*)?)\Z""")
# Top-level key in on_lines: plain or quoted name without escapes, then : and space or EOL.
TOP_LINE = re.compile(
    r"""^(?P<key>[A-Za-z_][A-Za-z0-9_-]*|'[A-Za-z_][A-Za-z0-9_-]*'|"[A-Za-z_][A-Za-z0-9_-]*")"""
    r""":(?P<rest>(?: .*)?)\Z"""
)
TOP_VALUE = re.compile(
    rf"^(?:{TAIL}| +(?:\{{\}}|\[\]|'[^']*'|\"[^\"\\]*\"|[A-Za-z0-9][A-Za-z0-9 _.,()/+-]*){TAIL})\Z"
)
TRIGGER = re.compile(rf"^  (?P<key>[a-z_]{{1,{MAX_SIMPLE_KEY}}}):(?P<rest>(?: .*)?)\Z")
FILTER = re.compile(r"^    (?P<key>[A-Za-z_-]+):(?P<rest>(?: .*)?)\Z")
JOB_ID = re.compile(rf"^  (?P<id>[A-Za-z0-9_-]+):{TAIL}\Z")
JOB_NAME = re.compile(r"^    name: +(?P<name>\S.*?) *\Z")
PLAIN_SCALAR = rf"(?:[A-Za-z][A-Za-z0-9]*[_.*/-][A-Za-z0-9_.*/-]*|{'|'.join(re.escape(t) for t in ACTIVITY_TYPES)})"
FLOW_LIST = re.compile(rf"^[ ]*\[(?P<items>[^\]\[]*)\]{TAIL}$")
FLOW_ITEM = re.compile(
    rf"""^(?:(?=['"])|(?={PLAIN_SCALAR}\Z))(?P<quote>['"]?)(?P<value>!?[A-Za-z0-9_.*/-]+)(?P=quote)\Z"""
)
FLOW_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")
BLOCK_KEY = re.compile(r"""(?P<key>[A-Za-z0-9_][A-Za-z0-9_.-]*|'[^']*'|"[^"\\]*"):(?P<rest> +.*|\Z)""")
BLOCK_QUOTED = re.compile(rf"""(?:'(?:[^']|'')*'|"[^"\\]*"){TAIL}\Z""")
BLOCK_PLAIN = re.compile(r"[A-Za-z0-9_$./(~+]")
SCALAR_HEADERS = ("|", "|-", ">", ">-")
DATE_LIKE = re.compile(r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}(?:[Tt ]|\Z)")
EMPTY_BASE_INT = re.compile(r"\+?0[bx]_+\Z")
DECIMAL_INT = re.compile(r"\+?[0-9][0-9_:]*\Z")
NumberedLines = list[tuple[int, str]]
SCALAR = rf"""(?:{PLAIN_SCALAR}|'[^']*'|"[^"\\]*")"""
CHILD_NAME = rf"[A-Za-z_][A-Za-z0-9_-]{{0,{MAX_SIMPLE_KEY - 1}}}"
CHILD_KEY = re.compile(rf"^    (?P<name>{CHILD_NAME}):(?P<rest>{TAIL}| (?P<value>.+))\Z")
CHILD_SCALAR = re.compile(rf"^{SCALAR}{TAIL}\Z")
CHILD_LIST = re.compile(rf"^    - (?:{CHILD_NAME}: )?{SCALAR}{TAIL}\Z")
GROUP = re.compile(r"^  group:(?P<rest>(?: .*)?)\Z")
GROUP_KEYS = ("github.event.pull_request.number", "github.event.pull_request.head.sha")
LITERAL = re.compile(r"'(?:[^']|'')*'")
DOUBLE_QUOTED = re.compile(r'"[^"]*"')
REQUIRED_TYPES = ("opened", "synchronize", "reopened", "ready_for_review", "edited")
UNTYPED = "pull_request lists no types; the default types miss ready_for_review, edited"
MAX_RULES = 64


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


def name_pattern(name: str) -> re.Pattern[str]:
    """Return a regex for a job name in which each ${{ ... }} expression stands for any text."""
    parts = EXPRESSION.split(name.strip().strip("'\""))
    return re.compile("^" + ".+".join(re.escape(part) for part in parts) + "$")


def character_fault(text: str, name: str) -> str | None:
    """Return the first unsupported character fault, numbering lines by LF in the original text."""
    for index in range(len(text)):
        char = text[index]
        code = ord(char)
        if char in "\n\r " or 0x21 <= code <= 0x7E or (code > 0x7F and char.isprintable()):
            continue
        line = text.count("\n", 0, index) + 1
        return f"{name}:{line}: unsupported character U+{code:04X}; write spaces and printable characters only"
    return None


def job_names(lines: list[str]) -> list[str]:
    """Return the job ids and job `name:` values under the top-level `jobs:` key."""
    names = []
    inside = False
    for line in lines:
        top = TOP_KEY.match(line)
        if top is not None:
            inside = top["key"] == "jobs"
            continue
        job = JOB_ID.match(line) if inside else None
        named = JOB_NAME.match(line) if inside else None
        if job is not None:
            names.append(job["id"])
        elif named is not None:
            names.append(named["name"])
    return names


def holds_check(text: str, context: str, name: str = "workflow") -> bool:
    """Return whether a job holds the required check, or raise on an unsupported character."""
    fault = character_fault(text, name)
    if fault is not None:
        raise ValueError(fault)
    return any(name_pattern(job).match(context) for job in job_names(text.splitlines()))


def is_doc_start(line: str) -> bool:
    """Return whether a column-0 line is a bare YAML `---` document-start marker with optional comment."""
    return line == "---" or (line.startswith("--- ") and (not line[3:].strip() or bool(COMMENT.match(line[3:]))))


def plain_constructor_safe(value: str) -> bool:
    """Exclude implicit dates and integer spellings that can fail during YAML construction."""
    return (
        not DATE_LIKE.match(value)
        and not EMPTY_BASE_INT.fullmatch(value)
        and (len(value) <= sys.int_info.str_digits_check_threshold or not DECIMAL_INT.fullmatch(value))
    )


def before_comment(text: str) -> str:
    """Remove a space-delimited comment and trailing spaces from unquoted text."""
    return text.partition(" #")[0].rstrip(" ")


def top_faults(line: str, seen: set[str], where: str) -> tuple[bool, bool | None, list[str]]:
    """Return whether a line opens `on:`, whether it can open a block (`None` if invalid), and its faults."""
    top = TOP_LINE.match(line)
    if top is None:
        return False, None, [
            f"{where}: unsupported top-level line; "
            "write each top-level key as a plain or quoted name without escapes"
        ]
    key = top["key"].strip("'\"")
    if key not in WORKFLOW_KEYS:
        return False, None, [f"{where}: unsupported top-level key; use a key the GitHub workflow schema allows"]
    inside = key == "on"
    faults: list[str] = []
    if key in seen:
        faults.append(
            f"{where}: second top-level on key; YAML keeps only the last one"
            if inside
            else f"{where}: repeated top-level key {key}; YAML keeps only the last one"
        )
    seen.add(key)
    rest = top["rest"]
    opens_block = not rest.strip(" ") or bool(COMMENT.match(rest))
    if inside:
        if not opens_block:
            faults.append(f"{where}: inline on: value; write the triggers as a mapping")
    elif not TOP_VALUE.match(rest) or not plain_constructor_safe(before_comment(rest.lstrip(" "))):
        faults.append(f"{where}: unsupported top-level value; quote it or move it to a block")
        return inside, None, faults
    return inside, opens_block, faults


def on_lines(lines: list[str], name: str) -> tuple[NumberedLines, list[tuple[bool, NumberedLines]], list[str]]:
    """Split numbered lines into `on:` and other top-level blocks and collect top-level faults."""
    block: NumberedLines = []
    other: NumberedLines | None = []
    others = [(False, other)]
    faults: list[str] = []
    seen: set[str] = set()
    inside = started = False
    for number, line in enumerate(lines, start=1):
        if not line.strip(" ") or COMMENT.match(line):
            if other is not None:
                other.append((number, line))
            continue
        if not started and is_doc_start(line):
            started = True
            continue
        started = True
        if not line.startswith(" "):
            inside, opens_block, found = top_faults(line, seen, f"{name}:{number}")
            faults.extend(found)
            other = None
            if not inside and opens_block is not None:
                other = []
                others.append((opens_block, other))
            continue
        if inside:
            block.append((number, line))
        elif other is not None:
            other.append((number, line))
    return block, others, faults


def flow_items(rest: str, *, allow_words: bool = False) -> list[str] | None:
    """Return the items of a one-line `[...]` list of allowed plain or quoted names, or None for any other shape.

    A plain item is either an `ACTIVITY_TYPES` name or a letter-first word holding at least one of `_.*/-`; a quoted
    item holds letters, digits and `_.*/-` (with optional leading `!`) without escapes, doubled quotes or commas.
    Non-trigger lists may also hold letter-first plain words.
    """
    listed = FLOW_LIST.match(rest)
    if listed is None:
        return None
    values = []
    for item in listed["items"].split(","):
        item = item.strip(" ")
        match = FLOW_ITEM.match(item)
        if match is not None:
            values.append(match["value"])
        elif allow_words and FLOW_WORD.fullmatch(item):
            values.append(item)
        else:
            return None
    return values


def block_value_allowed(value: str, plain: str) -> bool:
    """Allow a one-line block value whose spelling is safe to hand to YAML."""
    if plain in ("", "[]", "{}") or BLOCK_QUOTED.fullmatch(value):
        return True
    if value.startswith("["):
        return flow_items(value, allow_words=True) is not None
    return bool(BLOCK_PLAIN.match(plain) and ": " not in plain and not plain.endswith(":")
                and plain_constructor_safe(plain))


def block_indent_fault(
    stack: list[tuple[int, str]], indent: int, kind: str, child_of: int | None,
) -> str | None:
    """Move to the line's block or report an invalid indent or a change of kind."""
    for _ in range(len(stack) - 1):
        if stack[-1][0] <= indent:
            break
        stack.pop()
    parent, current_kind = stack[-1]
    if indent > parent:
        if child_of != parent:
            return "unsupported block indentation; align siblings and indent children under an empty key"
        stack.append((indent, kind))
    elif kind != current_kind:
        return "mixed mapping and sequence entries; use one kind of entry at this indentation"
    return None


def block_fault(lines: NumberedLines, opens_block: bool, name: str) -> str | None:
    """Return the first syntax fault below one non-trigger top-level key."""
    stack = [(0, "map")]
    child_of = 0 if opens_block else None
    scalar_key: int | None = None
    content_indent = leading_blank = 0
    for number, line in lines:
        body = line.lstrip(" ")
        indent = len(line) - len(body)
        where = f"{name}:{number}"
        if scalar_key is not None:
            if not body:
                if content_indent == 0:
                    leading_blank = max(leading_blank, indent)
                continue
            if indent > scalar_key:
                content_indent = content_indent or max(leading_blank, indent)
                if indent < content_indent:
                    return f"{where}: under-indented block scalar content; align it with the first content line"
                continue
            scalar_key = None
        if not body or COMMENT.match(body):
            continue
        sequence = body.startswith("- ")
        entry = body[2:] if sequence else body
        key = BLOCK_KEY.fullmatch(entry)
        if (key is None and not sequence) or (key is not None and (
            len(key["key"]) > MAX_SIMPLE_KEY or not plain_constructor_safe(key["key"])
        )):
            return f"{where}: unsupported block entry; use a mapping key or a sequence item with a supported value"
        fault = block_indent_fault(stack, indent, "seq" if sequence else "map", child_of)
        if fault is not None:
            return f"{where}: {fault}"
        key_column = indent
        if sequence and key is not None:
            key_column += 2
            stack.append((key_column, "map"))
        if len(stack) - 1 > MAX_BLOCK_DEPTH:
            return f"{where}: block depth exceeds {MAX_BLOCK_DEPTH}; reduce the nesting"
        value = key["rest"].lstrip(" ") if key is not None else entry.lstrip(" ")
        plain = "" if COMMENT.match(value) else before_comment(value)
        child_of = key_column if key is not None and not plain else None
        if key is not None and plain in SCALAR_HEADERS:
            scalar_key, content_indent, leading_blank = key_column, 0, 0
        elif (key is None and not plain) or not block_value_allowed(value, plain):
            return f"{where}: unsupported block value; use a quoted scalar, a plain scalar, or a one-line list"
    return None


def filter_fault(key: str, rest: str, branches: list[str], seen: set[str], where: str) -> str | None:
    """Return why one filter of the pull_request trigger is repeated or may skip a ruleset branch."""
    repeated = key in seen
    seen.add(key)
    if repeated:
        return f"{where}: repeated pull_request filter {key}; YAML keeps only the last one"
    if key not in ("branches", "types"):
        return f"{where}: pull_request filter {key} may skip pull requests to ruleset branches"
    items = flow_items(rest)
    if items is None:
        return (
            f"{where}: write the pull_request {key} list on one line as [...]; "
            "quote each name unless it holds one of _.*/- or is a GitHub activity type"
        )
    if any(item.startswith("!") for item in items):
        return f"{where}: a negated pattern in pull_request {key} may skip pull requests"
    need = branches if key == "branches" else list(REQUIRED_TYPES)
    missing = [item for item in need if item not in items]
    if missing:
        return f"{where}: pull_request {key} miss {', '.join(missing)}"
    return None


def trigger_fault(line: str, events: set[str], where: str) -> tuple[str | None, str | None]:
    """Return the event a two-space `on:` line names and the fault of that line, if any."""
    match = TRIGGER.match(line)
    if match is None:
        return None, f"{where}: unsupported on: layout; write each event as `  <event>:`"
    event = match["key"]
    repeated = event in events
    events.add(event)
    if repeated:
        return event, f"{where}: repeated trigger {event}; YAML keeps only the last one"
    if event == "pull_request_target":
        return event, f"{where}: pull_request_target is not pull_request; required checks need pull_request"
    rest = match["rest"]
    if rest.strip() and not COMMENT.match(rest):
        if event == "pull_request":
            return event, f"{where}: inline pull_request value; write its filters as a mapping"
        return event, f"{where}: inline value of event {event}; leave it empty and write its filters as a mapping"
    return event, None


def child_line_fault(line: str, event: str, kind: str, where: str) -> str | None:
    """Return why a four-space key or list child of another `on:` event is outside the allow-list."""
    fault = (
        f"{where}: unsupported child of {event}; quote each scalar unless it holds one of _.*/- "
        "or is a GitHub activity type, or use a one-line [...] list"
    )
    if kind == "list":
        return None if CHILD_LIST.match(line) else fault
    key = CHILD_KEY.match(line)
    if key is None:
        return fault
    value = key["value"]
    if value is None or CHILD_SCALAR.match(value):
        return None
    if value.startswith("[") and flow_items(value) is not None:
        return None
    return fault


def child_fault(
    line: str, indent: int, event: str | None, kind: str | None, where: str,
) -> tuple[str | None, str | None]:
    """Return the child kind under another event and any layout or value fault for a non-event `on:` line."""
    if event is None or indent < 2 or indent == 3:
        return kind, f"{where}: unsupported on: layout; indent events by two spaces"
    current = "list" if line[indent:].startswith("- ") else "key"
    chosen = current if kind is None else kind
    if indent != 4 or current != chosen:
        return chosen, (f"{where}: unsupported on: layout; indent each child of {event} by four spaces, "
                        "all list items or all keys")
    return chosen, child_line_fault(line, event, chosen, where)


def trigger_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Return why a workflow may not start on a pull request to every ruleset branch."""
    invalid = character_fault(text, name)
    if invalid is not None:
        return [invalid]
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    block, other_blocks, faults = on_lines(lines, name)
    for opens_block, numbered in other_blocks:
        fault = block_fault(numbered, opens_block, name)
        if fault is not None:
            faults.append(fault)
    events: set[str] = set()
    filters: set[str] = set()
    event = kind = None
    typed = False
    for number, line in block:
        where = f"{name}:{number}"
        indent = len(line) - len(line.lstrip(" "))
        if indent == 2:
            event, fault = trigger_fault(line, events, where)
            filters = set()
            kind = None
        elif event == "pull_request":
            match = FILTER.match(line) if indent == 4 else None
            typed = typed or (match is not None and match["key"] == "types")
            fault = (f"{where}: unsupported pull_request layout; indent each filter by four spaces" if match is None
                     else filter_fault(match["key"], match["rest"], branches, filters, where))
        else:
            kind, fault = child_fault(line, indent, event, kind, where)
        if fault is not None:
            faults.append(fault)
    if "pull_request" not in events:
        faults.append(f"{name}: no pull_request trigger")
    elif not typed:
        faults.append(f"{name}: {UNTYPED}")
    return faults


def concurrency_group(lines: list[str]) -> str | None:
    """Return the top-level concurrency group, a folded `>-` value joined by spaces, or None without one."""
    parts: list[str] = []
    inside = folded = False
    for line in lines:
        top = TOP_KEY.match(line)
        if top is not None:
            if parts:
                break
            inside = top["key"] == "concurrency"
            continue
        if not inside or COMMENT.match(line):
            continue
        group = GROUP.match(line)
        if group is not None:
            folded = group["rest"].strip() in (">", ">-")
            parts.append("" if folded else group["rest"].strip())
        elif folded and line.startswith("    "):
            parts.append(line.strip())
        else:
            folded = False
    return " ".join(part for part in parts if part) if parts else None


def group_faults(text: str, name: str) -> list[str]:
    """Return why the concurrency group of a workflow may let one pull request's run cancel another's.

    Each key counts only as a whole name inside a `${{ }}` expression, outside its string literals: literal text
    outside an expression is the same for every pull request. GitHub expressions quote strings with single quotes
    and throw an error on a double-quoted one (Actions expressions reference, Literals), so that is a fault too."""
    invalid = character_fault(text, name)
    if invalid is not None:
        return [invalid]
    group = concurrency_group(text.splitlines())
    if group is None:
        return [f"{name}: no top-level concurrency group; name the pull request number and head commit"]
    spans = [LITERAL.sub("''", span) for span in EXPRESSION.findall(group)]
    double = f"{name}: concurrency group expression holds a double-quoted string, which GitHub refuses"
    faults = [double] if any('"' in span for span in spans) else []
    refs = " ".join(DOUBLE_QUOTED.sub('""', span) for span in spans)
    return faults + [f"{name}: concurrency group misses {key}" for key in GROUP_KEYS
                     if not re.search(rf"(?<![\w.-]){re.escape(key)}(?![\w.-])", refs)]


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


def block_cases() -> tuple[tuple[str, list[str]], ...]:
    """Pair whole workflow texts with their exact non-`on` block faults."""
    entry = "unsupported block entry; use a mapping key or a sequence item with a supported value"
    value = "unsupported block value; use a quoted scalar, a plain scalar, or a one-line list"
    indent = "unsupported block indentation; align siblings and indent children under an empty key"
    kind = "mixed mapping and sequence entries; use one kind of entry at this indentation"
    scalar = "under-indented block scalar content; align it with the first content line"
    return (
        (f"env:\n  FOO: [\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: a: b\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: 'x\n{GOOD}", [f"x.yml:2: {value}"]),
        (f'env:\n  FOO: "x\n{GOOD}', [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: x\n   BAR: y\n{GOOD}", [f"x.yml:3: {indent}"]),
        (f"env:\n  FOO: x\n BAR: y\n{GOOD}", [f"x.yml:3: {indent}"]),
        (f"env:\n  - a\n  b: c\n{GOOD}", [f"x.yml:3: {kind}"]),
        (f"env:\n  b: c\n  - a\n{GOOD}", [f"x.yml:3: {kind}"]),
        (f"env:\n  FOO: *nope\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: |\n    x\n   y\n{GOOD}", [f"x.yml:4: {scalar}"]),
        (f"env:\n  FOO: {{a: [}}\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: ]\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: x\n    y: z\n{GOOD}", [f"x.yml:3: {indent}"]),
        (f"env:\n  FOO: !!int x\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: @x\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: `x\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: %x\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  FOO: x # c\n  BAR: 'y' # c\n{GOOD}", []),
        (f"env:\n  FOO: |\n    a: b\n    - c\n{GOOD}", []),
        (f"env:\n  FOO: >-\n    x\n\n    y\n{GOOD}", []),
        (f"env:\n  FOO: [a, b]\n{GOOD}", []),
        (f"env:\n  FOO: ${{{{ x }}}}\n{GOOD}", []),
        (f"env:\n  FOO:\n{GOOD}", []),
        (f"env:\n  # c\n  FOO: x\n{GOOD}", []),
        (f"env:\n  ? a\n{GOOD}", [f"x.yml:2: {entry}"]),
        (f"env:\n  {{a: 1}}\n{GOOD}", [f"x.yml:2: {entry}"]),
        (f"env:\n  FOO:x\n{GOOD}", [f"x.yml:2: {entry}"]),
        (f"env:\n  FOO: |-\n    x\n  BAR: y\n{GOOD}", []),
        (f"env:\n  - FOO: >\n       x\n      y\n{GOOD}", [f"x.yml:4: {scalar}"]),
        (f"env:\n  FOO: |\n     \n    x\n{GOOD}", [f"x.yml:4: {scalar}"]),
        (f"env:\n  FOO: |\n    x\n# outside the scalar\n    y: z\n{GOOD}", [f"x.yml:5: {indent}"]),
        (f"env:\n  - FOO: |\n      # part of the scalar\n    BAR: y\n{GOOD}", []),
        (f"env:\n  - FOO:\n      BAR: y\n    BAZ: z\n  - QUX: x\n{GOOD}", []),
        (f"env: {{}}\n  FOO: x\n{GOOD}", [f"x.yml:2: {indent}"]),
        (f"env:\n  FOO: 2026-99-99\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"env:\n  0x_: x\n{GOOD}", [f"x.yml:2: {entry}"]),
        (f"env:\n  - FOO: |2\n      x\n{GOOD}", [f"x.yml:2: {value}"]),
        (f"{GOOD}env:\n  FOO:", []),
    )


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
            found = {context for context in contexts if holds_check(text, context, path.name)}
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

    def test_non_trigger_blocks(self) -> None:
        """Report exact block faults and preserve supported syntax, including the three required workflows."""
        workflows = tuple(
            ((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"), [])
            for name in ("codeql.yml", "reuse.yml", "secrets.yml")
        )
        for text, expected in (*block_cases(), *workflows):
            with self.subTest(text=text[:80]):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "x.yml"), expected)

    def test_workflow_character_allow_list(self) -> None:
        """Report only the first unsupported character and preserve CRLF, CR and printable Unicode."""
        branch_line = "    branches: ['main', 'lts-*']"
        fault = "unsupported character U+"
        hint = "write spaces and printable characters only"
        tab_1 = [f"x.yml:1: {fault}0009; {hint}"]
        tab_3 = [f"x.yml:3: {fault}0009; {hint}"]
        cases = (
            (f"name: a\t\n{GOOD}", tab_1),
            (f"name:\ta\n{GOOD}", tab_1),
            (f"name:\tvalue\n{GOOD}", tab_1),
            (GOOD.replace(branch_line, f"{branch_line[:-1]}\t]", 1), tab_3),
            (GOOD.replace(branch_line, f"{branch_line}\t", 1), tab_3),
            (GOOD.replace("  merge_group:", "  push:\t", 1), [f"x.yml:7: {fault}0009; {hint}"]),
            (f"\t\n{GOOD}", tab_1),
            (GOOD.replace("'on':", "'on':\t", 1), tab_1),
            (GOOD.replace(branch_line, f"{branch_line} #\x00", 1), [f"x.yml:3: {fault}0000; {hint}"]),
            (f"name: a\x0bb\n{GOOD}", [f"x.yml:1: {fault}000B; {hint}"]),
            (f"name: a\x0cb\n{GOOD}", [f"x.yml:1: {fault}000C; {hint}"]),
            (f"name: a\x1cb\n{GOOD}", [f"x.yml:1: {fault}001C; {hint}"]),
            (f"name: a\x1db\n{GOOD}", [f"x.yml:1: {fault}001D; {hint}"]),
            (f"name: a\x1eb\n{GOOD}", [f"x.yml:1: {fault}001E; {hint}"]),
            (f"name: a\x7fb\n{GOOD}", [f"x.yml:1: {fault}007F; {hint}"]),
            (f"name: a\x80b\n{GOOD}", [f"x.yml:1: {fault}0080; {hint}"]),
            (GOOD.replace(branch_line, f"{branch_line[:-1]}\xa0]", 1), [f"x.yml:3: {fault}00A0; {hint}"]),
            (GOOD.replace(branch_line, f"{branch_line[:-1]}\u3000]", 1), [f"x.yml:3: {fault}3000; {hint}"]),
            (f"\xa0\n{GOOD}", [f"x.yml:1: {fault}00A0; {hint}"]),
            (f"\u3000\n{GOOD}", [f"x.yml:1: {fault}3000; {hint}"]),
            (GOOD.replace("\n", "\r\n"), []),
            (GOOD.replace("\n", "\r"), []),
            (f"# résumé\n{GOOD}", []),
            (f"name: 'Café'\n{GOOD}", []),
            (f'name: "a — b"\n{GOOD}', []),
            (f"#\tx\n{GOOD}", tab_1),
            (f"\ufeff{GOOD}", [f"x.yml:1: {fault}FEFF; {hint}"]),
            (GOOD.replace(branch_line, f"{branch_line}\x85", 1), [f"x.yml:3: {fault}0085; {hint}"]),
            (f"\u2028{GOOD}", [f"x.yml:1: {fault}2028; {hint}"]),
            (f"\u2029{GOOD}", [f"x.yml:1: {fault}2029; {hint}"]),
            (f"\x00{GOOD}\x7f", [f"x.yml:1: {fault}0000; {hint}"]),
            (GOOD.rstrip("\n") + "\x7f", [f"x.yml:10: {fault}007F; {hint}"]),
            (GOOD.replace("\n", "\r") + "\x00", [f"x.yml:1: {fault}0000; {hint}"]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "x.yml"), expected)

    def test_other_workflow_readers_check_characters_before_splitting(self) -> None:
        """Job matching and group extraction refuse a control character that splitlines would drop."""
        text = f"# comment\x0b\n{GOOD}"
        expected = "x.yml:1: unsupported character U+000B; write spaces and printable characters only"
        with self.assertRaises(ValueError) as error:
            holds_check(text, "analyze", "x.yml")
        self.assertEqual(str(error.exception), expected)
        self.assertEqual(group_faults(text, "x.yml"), [expected])

    def test_reader_regexes_require_space_separators(self) -> None:
        """The regexes themselves reject tabs as separators and Unicode whitespace before flow lists."""
        cases = (
            (TOP_KEY, "name: value", "name:\tvalue"),
            (TOP_LINE, "'on': # comment", "'on':\t# comment"),
            (TOP_VALUE, " 'value' ", " 'value'\t"),
            (TRIGGER, "  push: ", "  push:\t"),
            (FILTER, "    branches: ['main']", "    branches:\t['main']"),
            (JOB_ID, "  build: # comment", "  build:\t# comment"),
            (JOB_NAME, "    name: Build", "    name:\tBuild"),
            (FLOW_LIST, " ['main']", "\t['main']"),
            (FLOW_LIST, " ['main']", "\xa0['main']"),
            (FLOW_LIST, " ['main']", "\u3000['main']"),
            (FLOW_LIST, " ['main'] ", " ['main']\t"),
            (CHILD_KEY, "    tags: ", "    tags:\t"),
            (CHILD_SCALAR, "'main' ", "'main'\t"),
            (CHILD_LIST, "    - 'main' ", "    - 'main'\t"),
            (GROUP, "  group: value", "  group:\tvalue"),
        )
        for pattern, valid, invalid in cases:
            with self.subTest(pattern=pattern.pattern, invalid=invalid):
                self.assertIsNotNone(pattern.match(valid))
                self.assertIsNone(pattern.match(invalid))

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
        """A quoted comma, escape, unmatched or doubled quote, or letter-only plain item fails; `_.*/-` plain passes."""
        layout = (
            "write the pull_request branches list on one line as [...]; "
            "quote each name unless it holds one of _.*/- or is a GitHub activity type"
        )
        old = "    branches: ['main', 'lts-*']"
        for line in (
            "    branches: ['main, lts-*']",
            "    branches: ['main', 'lts-*', \"\\u0021main\"]",
            "    branches: ['main', 'lts-*]",
            "    branches: ['main', 'lts-*', 'it''s']",
            "    branches: [main, \"lts-*\"]",
        ):
            with self.subTest(line=line):
                faults = trigger_faults(GOOD.replace(old, line), ["main", "lts-*"], "bad.yml")
                self.assertEqual(faults, [f"bad.yml:3: {layout}"])
        plain = GOOD.replace(old, "    branches: ['main', lts-*]")
        self.assertEqual(trigger_faults(plain, ["main", "lts-*"], "ok.yml"), [])

    def test_concurrency_groups_name_pull_request_and_head(self) -> None:
        """Each workflow holding a required check groups its runs by pull request number and head commit."""
        _, contexts = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        faults: list[str] = []
        for path in workflow_files():
            text = path.read_text(encoding="utf-8")
            if any(holds_check(text, context, path.name) for context in contexts):
                faults.extend(group_faults(text, path.name))
        self.assertEqual(faults, [])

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

    def test_other_event_layouts_and_second_on_key_are_refused(self) -> None:
        """Unaligned or mixed children under another event, a pre-event child and a second `on` key are faults."""
        schedule_child = ("bad.yml:7: unsupported on: layout; indent each child of schedule by four spaces, "
                          "all list items or all keys")
        push_child = ("bad.yml:9: unsupported on: layout; indent each child of push by four spaces, "
                      "all list items or all keys")
        second = "bad.yml:11: second top-level on key; YAML keeps only the last one"
        before = "bad.yml:2: unsupported on: layout; indent events by two spaces"
        cases = (
            (GOOD.replace("  merge_group:", "    merge_group:", 1), [schedule_child]),
            (GOOD.replace("  merge_group:", "     merge_group:", 1), [schedule_child]),
            (GOOD.replace("  merge_group:", "        merge_group:", 1), [schedule_child]),
            (GOOD.replace("  merge_group:", "  push:\n    branches: ['main']\n    - main", 1), [push_child]),
            (f"{GOOD}'on':\n  push:\n", [second]),
            (f"{GOOD}on:\n  push:\n", [second]),
            (GOOD.replace("'on':\n", "'on':\n    workflow_dispatch:\n", 1), [before]),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"), want)
        self.assertEqual(trigger_faults(GOOD, ["main", "lts-*"], "x.yml"), [])

    def test_repeated_triggers_are_refused(self) -> None:
        """A repeated event under `on:` is a fault; `GOOD` and two distinct events with one `pull_request` pass."""
        self.assertEqual(trigger_faults(GOOD, ["main", "lts-*"], "ok.yml"), [])
        two_events = f"'on':\n  pull_request:\n{TYPES}\n  schedule:\n    - cron: '41 4 * * 3'\n"
        self.assertEqual(trigger_faults(two_events, ["main", "lts-*"], "ok.yml"), [])
        pr_block = f"  pull_request:\n    branches: ['main', 'lts-*']\n{TYPES}"
        repeated_pr = "bad.yml:5: repeated trigger pull_request; YAML keeps only the last one"
        repeated_early_pr = "bad.yml:3: repeated trigger pull_request; YAML keeps only the last one"
        repeated_schedule = "bad.yml:7: repeated trigger schedule; YAML keeps only the last one"
        cases = (
            (GOOD.replace("  schedule:", "  pull_request:\n  schedule:", 1), [repeated_pr]),
            (GOOD.replace("  schedule:", f"{pr_block}\n  schedule:", 1), [repeated_pr]),
            (GOOD.replace("  pull_request:", "  pull_request:\n  pull_request:", 1), [repeated_early_pr]),
            (GOOD.replace("  merge_group:", "  schedule:\n    - cron: '0 0 * * 0'\n  merge_group:", 1),
             [repeated_schedule]),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"), want)

    def test_repeated_pull_request_filters_are_refused(self) -> None:
        """Repeating `branches` or `types` under `pull_request:` is a fault; YAML keeps only the last key."""
        branches_line = "    branches: ['main', 'lts-*']"
        repeated_types = "bad.yml:5: repeated pull_request filter types; YAML keeps only the last one"
        repeated_branches = "bad.yml:4: repeated pull_request filter branches; YAML keeps only the last one"
        cases = (
            (GOOD.replace(TYPES, f"{TYPES}\n{TYPES}", 1), [repeated_types]),
            (GOOD.replace(TYPES, f"{TYPES}\n    types: [opened]", 1), [repeated_types]),
            (GOOD.replace(branches_line, f"{branches_line}\n{branches_line}", 1), [repeated_branches]),
            (GOOD.replace(branches_line, f"{branches_line}\n    branches: ['main']", 1), [repeated_branches]),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"), want)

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

    def test_accepted_top_level_keys_and_event_children(self) -> None:
        """Quoted `'on':` and `\"on\":`, `name:` forms, `schedule`, `push`, `merge_group` and `workflow_dispatch` pass."""
        rich = GOOD.replace(
            "  merge_group:",
            "  push:\n    branches: ['main', 'lts-*']\n    tags:\n  merge_group:\n  workflow_dispatch:",
            1,
        )
        for prefix in ("", "---\n", "name: value\n", "name:\n"):
            for key in ("'on':", '"on":'):
                candidate = prefix + rich.replace("'on':", key, 1)
                with self.subTest(prefix=prefix, key=key):
                    self.assertEqual(trigger_faults(candidate, ["main", "lts-*"], "ok.yml"), [])
        scalar_children = GOOD.replace(
            "    - cron: '41 4 * * 3'\n  merge_group:",
            '    - cron: "41 4 * * 3"\n  push:\n    branches: \'main\'\n    tags: "v1"\n'
            '  release:\n    - published\n    - "prereleased"',
            1,
        )
        self.assertEqual(trigger_faults(scalar_children, ["main", "lts-*"], "ok.yml"), [])

    def test_unsupported_top_level_lines_are_refused(self) -> None:
        """Escaped, explicit, flow, anchored, tagged, marker or spaceless column-0 lines and trailing `\"on\":` fail."""
        top_fault = "unsupported top-level line; write each top-level key as a plain or quoted name without escapes"
        cases = (
            (f"{GOOD}? on\n: {{}}\n", [f"bad.yml:11: {top_fault}", f"bad.yml:12: {top_fault}"]),
            (f"{GOOD}: x\n", [f"bad.yml:11: {top_fault}"]),
            (f"{GOOD}{{on: {{}}}}\n", [f"bad.yml:11: {top_fault}"]),
            (f"{GOOD}&a on:\n  push:\n", [f"bad.yml:11: {top_fault}"]),
            (f"{GOOD}!!str on:\n  push:\n", [f"bad.yml:11: {top_fault}"]),
            (f"{GOOD}---\n", [f"bad.yml:11: {top_fault}"]),
            (f"---\n---\n{GOOD}", [f"bad.yml:2: {top_fault}"]),
            (f"{GOOD}...\n", [f"bad.yml:11: {top_fault}"]),
            (f'{GOOD}"o\\x6e":\n  push:\n', [f"bad.yml:11: {top_fault}"]),
            (f"{GOOD}'o''n':\n  push:\n", [f"bad.yml:11: {top_fault}"]),
            (f'{GOOD}!!str "o\\x6e":\n  push:\n', [f"bad.yml:11: {top_fault}"]),
            (f'{GOOD}&a "o\\x6e":\n  push:\n', [f"bad.yml:11: {top_fault}"]),
            (f'{GOOD}"on":\n  push:\n', ["bad.yml:11: second top-level on key; YAML keeps only the last one"]),
            (f"name:value\n{GOOD}", [f"bad.yml:1: {top_fault}"]),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"), want)

    def test_inline_event_values_and_invalid_children_are_refused(self) -> None:
        """Non-pull_request inline event values and broken or escaped four-space key and list children are faults."""
        inline_push = "bad.yml:7: inline value of event push; leave it empty and write its filters as a mapping"
        child_tail = (
            "quote each scalar unless it holds one of _.*/- or is a GitHub activity type, or use a one-line [...] list"
        )
        bad_push = f"bad.yml:8: unsupported child of push; {child_tail}"
        bad_release = f"bad.yml:8: unsupported child of release; {child_tail}"
        bad_sched = f"bad.yml:6: unsupported child of schedule; {child_tail}"
        cases = (
            (GOOD.replace("  merge_group:", "  push: x\n    branches: [main]", 1), [inline_push, bad_push]),
            (GOOD.replace("  merge_group:", "  push: x\n    branches: ['main']", 1), [inline_push]),
            (GOOD.replace("  merge_group:", "  push: {branches: [main]}", 1), [inline_push]),
            (GOOD.replace("  merge_group:", "  push:\n    branches: [main", 1), [bad_push]),
            (GOOD.replace("  merge_group:", "  push:\n    branches: x: y", 1), [bad_push]),
            (GOOD.replace("  merge_group:", '  push:\n    branches: "ma\\x69n"', 1), [bad_push]),
            (GOOD.replace("  merge_group:", '  push:\n    branches: "a\\"', 1), [bad_push]),
            (GOOD.replace("  merge_group:", '  release:\n    - "pub\\x6cished"', 1), [bad_release]),
            (GOOD.replace("    - cron: '41 4 * * 3'", "    - cron: '41 4", 1), [bad_sched]),
            (GOOD.replace("    - cron: '41 4 * * 3'", '    - cron: "a\\"b"', 1), [bad_sched]),
            (GOOD.replace("    - cron: '41 4 * * 3'", '    - cron: "a\\"', 1), [bad_sched]),
            (GOOD.replace("    - cron: '41 4 * * 3'", '    - cron: "41\\x204 * * 3"', 1), [bad_sched]),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(trigger_faults(text, ["main", "lts-*"], "bad.yml"), want)

    def test_top_level_key_and_value_allow_lists(self) -> None:
        """Top-level keys must be unique `WORKFLOW_KEYS` members with allowed inline values; `on` keeps its message."""
        bad_key = "bad.yml:1: unsupported top-level key; use a key the GitHub workflow schema allows"
        for key in ("true", "yes", "'true'", "foo"):
            with self.subTest(key=key):
                self.assertEqual(trigger_faults(f"{key}: {{}}\n{GOOD}", ["main", "lts-*"], "bad.yml"), [bad_key])
        self.assertEqual(
            trigger_faults(f"{GOOD}jobs:\n  other:\n    runs-on: x\n", ["main", "lts-*"], "bad.yml"),
            ["bad.yml:11: repeated top-level key jobs; YAML keeps only the last one"],
        )
        for second_name in ("name: Other", "'name': Other"):
            with self.subTest(second_name=second_name):
                self.assertEqual(
                    trigger_faults(f"name: CI\n{second_name}\n{GOOD}", ["main", "lts-*"], "bad.yml"),
                    ["bad.yml:2: repeated top-level key name; YAML keeps only the last one"],
                )
        bad_val = "bad.yml:1: unsupported top-level value; quote it or move it to a block"
        for line in ("name: [", "name: a: b", "name: 'it''s'", 'name: "a\\b"', "name: - a", "name: ? a"):
            with self.subTest(line=line):
                self.assertEqual(trigger_faults(f"{line}\n{GOOD}", ["main", "lts-*"], "bad.yml"), [bad_val])
        all_nine = (
            "name: Code scanning\n"
            "run-name: 'CI'\n"
            'cache-mode: "CI"\n'
            "permissions: {}\n"
            "env: []\n"
            "defaults:\n"
            "  run:\n"
            "    shell: bash\n"
            "concurrency:\n"
            "  group: g\n"
            f"{GOOD}"
        )
        present = {line.split(":", 1)[0].strip("'\"") for line in all_nine.splitlines() if not line.startswith(" ")}
        self.assertEqual(len(WORKFLOW_KEYS), 9)
        self.assertEqual(present, set(WORKFLOW_KEYS))
        self.assertEqual(trigger_faults(all_nine, ["main", "lts-*"], "ok.yml"), [])
        for good_line in ("name: CI", "name: 'CI'", 'name: "CI"'):
            with self.subTest(good_line=good_line):
                self.assertEqual(trigger_faults(f"{good_line}\n{GOOD}", ["main", "lts-*"], "ok.yml"), [])
        bare_on = GOOD.replace("'on':", "on:", 1)
        self.assertEqual(
            trigger_faults(f"{bare_on}'on':\n  push:\n", ["main", "lts-*"], "bad.yml"),
            ["bad.yml:11: second top-level on key; YAML keeps only the last one"],
        )

    def test_colon_requires_separator(self) -> None:
        """Missing space or EOL after `:` faults each affected filter line and is ignored by `job_names`/`GROUP`."""
        layout = "unsupported pull_request layout; indent each filter by four spaces"
        self.assertEqual(
            trigger_faults(GOOD.replace("branches: [", "branches:[", 1), ["main", "lts-*"], "bad.yml"),
            [f"bad.yml:3: {layout}"],
        )
        self.assertEqual(
            trigger_faults(GOOD.replace("types: [", "types:[", 1), ["main", "lts-*"], "bad.yml"),
            [f"bad.yml:4: {layout}", f"bad.yml: {UNTYPED}"],
        )
        self.assertEqual(
            trigger_faults(GOOD.replace(": [", ":["), ["main", "lts-*"], "bad.yml"),
            [f"bad.yml:3: {layout}", f"bad.yml:4: {layout}", f"bad.yml: {UNTYPED}"],
        )
        self.assertEqual(job_names("jobs:\n  a:\n    name:x\n".splitlines()), ["a"])
        self.assertEqual(job_names("jobs:\n  id:x\n".splitlines()), [])
        self.assertEqual(job_names("jobs:\n  x:#comment\n".splitlines()), [])
        self.assertEqual(job_names("jobs:x\n  a:\n    name: x\n".splitlines()), [])
        no_sep_group = f"{GOOD}concurrency:\n  group:${{{{ github.event.pull_request.number }}}}\n"
        self.assertEqual(
            group_faults(no_sep_group, "bad.yml"),
            ["bad.yml: no top-level concurrency group; name the pull request number and head commit"],
        )
        self.assertEqual(trigger_faults(GOOD, ["main", "lts-*"], "ok.yml"), [])
        self.assertEqual(job_names(GOOD.splitlines()), ["analyze", "CodeQL (${{ matrix.language }})"])

    def test_plain_scalar_allow_list_in_filters(self) -> None:
        """Flow-list plain scalars require `_.*/-` (letter-first) or `ACTIVITY_TYPES`; other values need quotes."""
        branch_fault = (
            "bad.yml:3: write the pull_request branches list on one line as [...]; "
            "quote each name unless it holds one of _.*/- or is a GitHub activity type"
        )
        type_fault = (
            "bad.yml:4: write the pull_request types list on one line as [...]; "
            "quote each name unless it holds one of _.*/- or is a GitHub activity type"
        )
        old_branches = "    branches: ['main', 'lts-*']"
        for item in ("true", "null", "1", "1.0", "main", "v1", "-x", "~", "a", "ab"):
            with self.subTest(bad_branch=item):
                candidate = GOOD.replace(old_branches, f"    branches: ['main', 'lts-*', {item}]", 1)
                self.assertEqual(trigger_faults(candidate, ["main", "lts-*"], "bad.yml"), [branch_fault])
        bad_types = GOOD.replace(TYPES, f"{TYPES[:-1]}, true]", 1)
        self.assertEqual(trigger_faults(bad_types, ["main", "lts-*"], "bad.yml"), [type_fault])
        for item in ("'true'", "'main'", "a.b", "a-", "a*", "lts-*"):
            with self.subTest(good_branch=item):
                candidate = GOOD.replace(old_branches, f"    branches: ['main', 'lts-*', {item}]", 1)
                self.assertEqual(trigger_faults(candidate, ["main", "lts-*"], "ok.yml"), [])
        self.assertEqual(len(ACTIVITY_TYPES), 49)
        all_types = GOOD.replace("  merge_group:", f"  merge_group:\n    types: [{', '.join(ACTIVITY_TYPES)}]", 1)
        self.assertEqual(trigger_faults(all_types, ["main", "lts-*"], "ok.yml"), [])
        for activity in ACTIVITY_TYPES:
            with self.subTest(activity=activity):
                single = GOOD.replace("  merge_group:", f"  merge_group:\n    types: [{activity}]", 1)
                self.assertEqual(trigger_faults(single, ["main", "lts-*"], "ok.yml"), [])

    def test_plain_scalar_allow_list_in_event_children(self) -> None:
        """Event-child `SCALAR` values enforce the same plain-scalar allow-list as `FLOW_ITEM`."""
        child_tail = (
            "quote each scalar unless it holds one of _.*/- or is a GitHub activity type, or use a one-line [...] list"
        )
        bad_push = f"bad.yml:8: unsupported child of push; {child_tail}"
        bad_release = f"bad.yml:8: unsupported child of release; {child_tail}"
        for item in ("true", "null", "1", "1.0", "main", "v1", "-x", "~", "a", "ab"):
            with self.subTest(bad_child=item):
                pushed = GOOD.replace("  merge_group:", f"  push:\n    branches: {item}", 1)
                self.assertEqual(trigger_faults(pushed, ["main", "lts-*"], "bad.yml"), [bad_push])
                released = GOOD.replace("  merge_group:", f"  release:\n    - {item}", 1)
                self.assertEqual(trigger_faults(released, ["main", "lts-*"], "bad.yml"), [bad_release])
        for item in ("'true'", "'main'", "a.b", "a-", "a*", "lts-*", "published", "checks_requested"):
            with self.subTest(good_child=item):
                pushed = GOOD.replace("  merge_group:", f"  push:\n    branches: {item}", 1)
                self.assertEqual(trigger_faults(pushed, ["main", "lts-*"], "ok.yml"), [])
                released = GOOD.replace("  merge_group:", f"  release:\n    - {item}", 1)
                self.assertEqual(trigger_faults(released, ["main", "lts-*"], "ok.yml"), [])


if __name__ == "__main__":
    unittest.main()

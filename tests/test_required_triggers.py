# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that every workflow behind a required check starts on pull requests to every ruleset branch.

The declared branch ruleset (.github/rulesets/main.json) requires named checks
on pull requests to the branches it includes. A workflow that holds such a
check but filters its pull_request trigger to fewer branches, by changed paths
or to fewer event types never starts for some of those pull requests, and they
wait for the check forever. The reader is an allow-list over the top-level
`on:` mapping: an inline `on:` or `pull_request:` value, a
`pull_request_target` trigger, any filter other than a one-line `branches` or
`types` list, a list item other than a plain or quoted name (a quoted comma,
an unmatched quote or an escape would read differently in YAML), a filter not
indented by four spaces, a negated pattern, a branch list that misses a ruleset
branch, a missing type list or a type list that misses one of opened,
synchronize, reopened, ready_for_review and edited is a fault. A pull request
marked ready for review must start the check that its draft run stopped, and a
base change must check the new base, so the list names those two types beside
the three default types. The top-level concurrency group of such a workflow
names the pull request number and its head commit as expression references
(`${{ github.event.pull_request.number }}`, not literal text), so two pull
requests from one head commit (to main and to an lts-* branch) never cancel
each other's required runs. Planted texts show each refusal.

The concurrency reader is an allow-list over the whole workflow checked against
the PyYAML oracle in `tests/test_group_oracle.py`, while nested whole-workflow
YAML validity of the repository workflows is asserted in
`tests/test_group_oracle.py` by loading every `workflow_files()` file with the
duplicate-key-refusing PyYAML loader. Raw workflow text is first checked
against the YAML 1.2 printable character allow-list (excluding `\x85`,
`\u2028`, `\u2029`, `\uFEFF`, and bare `\r`) before `splitlines()`. After an
optional leading `---` document marker, every line outside a block-scalar
region and outside `#` comment or blank lines uses spaces-only indentation,
optional `- ` sequence indicators (or a trailing bare `-`), and either a
mapping key (`[A-Za-z0-9_][A-Za-z0-9_./-]*` or unescaped single/double quotes,
never `<<`, unique per mapping) or a `- ` sequence bare value, whose value is
empty, a `#` comment, a block-scalar header, a decoded inline scalar, or a
balanced one-line flow collection with no multi-line continuations. At most one
top-level `concurrency:` mapping holds two-space `group` and optional
`cancel-in-progress` keys; a `>` or `>-` `group:` is decoded as PyYAML
`scan_block_scalar` does at content indent 4 (blank lines, leading blank lines,
`#` content lines, more-indented space or tab lines, and clip vs strip
chomping).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import pathlib
import re
import unittest

try:
    from bounded_read import read_text_within
except ModuleNotFoundError:  # pragma: no cover
    from tests.bounded_read import read_text_within  # type: ignore[no-redef]

from test_workflow_pins import COMMENT, MAX_LINES, ROOT, workflow_files

RULESET = ROOT / ".github" / "rulesets" / "main.json"
INCLUDE = re.compile(r"^refs/heads/(?P<branch>[A-Za-z0-9_.*/-]+)$")
EXPRESSION = re.compile(r"\$[{]{2}.*?[}]{2}")
TOP_KEY = re.compile(r"""^(?P<key>'[^']*'|"[^"]*"|[A-Za-z_][A-Za-z0-9_-]*):(?P<rest>.*)$""")
TRIGGER = re.compile(r"^  (?P<key>[a-z_]+):(?P<rest>.*)$")
FILTER = re.compile(r"^    (?P<key>[A-Za-z_-]+):(?P<rest>.*)$")
JOB_ID = re.compile(r"^  (?P<id>[A-Za-z0-9_-]+):\s*(?:#.*)?$")
JOB_NAME = re.compile(r"^    name:\s*(?P<name>.+?)\s*$")
FLOW_LIST = re.compile(r"^\s*\[(?P<items>[^\]\[]*)\]\s*(?:#.*)?$")
FLOW_ITEM = re.compile(r"""^(?P<quote>['"]?)(?P<value>!?[A-Za-z0-9_.*/-]+)(?P=quote)$""")
GROUP = re.compile(r"^  group:(?P<rest>.*)$")
DOC_START = re.compile(r"^---(?: *| +#.*)$")
SPACE_COMMENT = re.compile(r"^ *#")
TAIL_COMMENT = re.compile(r"^(?: *| +#.*)$")
CONCURRENCY_KEY = re.compile(r"^  (?P<key>[A-Za-z_-]+):(?P<rest>.*)$")
FOLDED_HEADER = re.compile(r"^>-?(?: *| +#.*)$")
BLOCK_SCALAR_HEADER = re.compile(r"^[|>](?:[-+][1-9]?|[1-9][-+]?)?(?: *| +#.*)$")
MAPPING_KEY = re.compile(r"""^(?P<key>'[^']*'|"[^"]*"|[A-Za-z0-9_][A-Za-z0-9_./-]*):(?P<rest>$| .*)$""")
ALLOWED_WORKFLOW_TEXT = re.compile(
    r"(?:\r\n|[\t\n\x20-\x7E\xA0-\u2027\u202A-\uD7FF\uE000-\uFEFE\uFF00-\uFFFD\U00010000-\U0010FFFF])*"
)
SINGLE_SCALAR = re.compile(r"^'(?P<value>(?:[^']|'')*)'(?: *| +#.*)$")
DOUBLE_SCALAR = re.compile(r'^"(?P<value>[^"\\]*)"(?: *| +#.*)$')
PLAIN_DISALLOWED_START = frozenset("-?:,[]{}#&*!|>'" + '"%@`')
CONCURRENCY_LAYOUT = (
    "unsupported concurrency layout; write one top-level `concurrency:` mapping with `group:` and optional "
    "`cancel-in-progress:`"
)
WORKFLOW_LAYOUT = (
    "unsupported workflow YAML layout; use spaces, unique keys, and single-line values or block scalars"
)
GROUP_KEYS = ("github.event.pull_request.number", "github.event.pull_request.head.sha")
LITERAL = re.compile(r"'(?:[^']|'')*'")
DOUBLE_QUOTED = re.compile(r'"[^"]*"')
REQUIRED_TYPES = ("opened", "synchronize", "reopened", "ready_for_review", "edited")
UNTYPED = "pull_request lists no types; the default types miss ready_for_review, edited"
MAX_RULES = 64
READ_DEADLINE_S = 10.0
MAX_WORKFLOW_BYTES = 1024 * 1024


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


def holds_check(text: str, context: str) -> bool:
    """Return whether a workflow text holds a job whose id or name gives the required check name."""
    return any(name_pattern(name).match(context) for name in job_names(text.splitlines()))


def on_lines(lines: list[str], name: str) -> tuple[list[tuple[int, str]], list[str]]:
    """Return the numbered lines of the top-level `on:` mapping and the fault of an inline `on:` value."""
    block = []
    faults = []
    inside = False
    for number, line in enumerate(lines, start=1):
        if not line.strip() or COMMENT.match(line):
            continue
        top = TOP_KEY.match(line)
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
    listed = FLOW_LIST.match(rest)
    if listed is None:
        return None
    matches = [FLOW_ITEM.match(item.strip()) for item in listed["items"].split(",")]
    values = [match["value"] for match in matches if match is not None]
    return values if len(values) == len(matches) else None


def filter_fault(key: str, rest: str, branches: list[str], where: str) -> str | None:
    """Return why one filter of the pull_request trigger may skip a pull request to a ruleset branch."""
    if key not in ("branches", "types"):
        return f"{where}: pull_request filter {key} may skip pull requests to ruleset branches"
    items = flow_items(rest)
    if items is None:
        return f"{where}: write the pull_request {key} list on one line as [...] of plain or quoted names"
    if any(item.startswith("!") for item in items):
        return f"{where}: a negated pattern in pull_request {key} may skip pull requests"
    need = branches if key == "branches" else list(REQUIRED_TYPES)
    missing = [item for item in need if item not in items]
    if missing:
        return f"{where}: pull_request {key} miss {', '.join(missing)}"
    return None


def trigger_fault(line: str, where: str) -> tuple[str | None, str | None]:
    """Return the event a two-space `on:` line names and the fault of that line, if any."""
    match = TRIGGER.match(line)
    if match is None:
        return None, f"{where}: unsupported on: layout; write each event as `  <event>:`"
    event = match["key"]
    if event == "pull_request_target":
        return event, f"{where}: pull_request_target is not pull_request; required checks need pull_request"
    rest = match["rest"]
    if event == "pull_request" and rest.strip() and not COMMENT.match(rest):
        return event, f"{where}: inline pull_request value; write its filters as a mapping"
    return event, None


def trigger_faults(text: str, branches: list[str], name: str) -> list[str]:
    """Return why a workflow may not start on a pull request to every ruleset branch."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    block, faults = on_lines(lines, name)
    event = None
    seen = typed = False
    for number, line in block:
        where = f"{name}:{number}"
        indent = len(line) - len(line.lstrip(" "))
        fault = None
        if indent == 2:
            event, fault = trigger_fault(line, where)
            seen = seen or event == "pull_request"
        elif event == "pull_request":
            match = FILTER.match(line) if indent == 4 else None
            typed = typed or (match is not None and match["key"] == "types")
            fault = (f"{where}: unsupported pull_request layout; indent each filter by four spaces" if match is None
                     else filter_fault(match["key"], match["rest"], branches, where))
        elif indent < 2 or indent == 3:
            fault = f"{where}: unsupported on: layout; indent events by two spaces"
        if fault is not None:
            faults.append(fault)
    if not seen:
        faults.append(f"{name}: no pull_request trigger")
    elif not typed:
        faults.append(f"{name}: {UNTYPED}")
    return faults


def decode_mapping_key(
    line: str, pattern: re.Pattern[str] = MAPPING_KEY
) -> tuple[str | None, str | None]:
    """Decode a plain or unescaped quoted mapping `KEY:` prefix to `(key, rest)`, refusing `<<`."""
    matched = pattern.match(line)
    if matched is None:
        return None, None
    raw_key, rest = matched["key"], matched["rest"]
    if rest and not rest.startswith(" "):
        return None, None
    if raw_key.startswith('"'):
        decoded = None if "\\" in raw_key else raw_key[1:-1]
    elif raw_key.startswith("'"):
        decoded = raw_key[1:-1]
    else:
        decoded = raw_key
    if decoded is None or decoded == "<<":
        return None, None
    return decoded, rest


def decode_top_key(line: str) -> tuple[str | None, str | None]:
    """Decode a column-0 `TOP_KEY` line to `(key, rest)`, or `(None, None)` when unsupported."""
    return decode_mapping_key(line, TOP_KEY)


def decode_inline_scalar(body: str) -> str | None:
    """Decode a single-line single-quoted, backslash-free double-quoted, or plain YAML scalar."""
    if not body or body.startswith((" ", "#", "\t")):
        return None
    single = SINGLE_SCALAR.match(body)
    if single is not None:
        return single["value"].replace("''", "'")
    double = DOUBLE_SCALAR.match(body)
    if double is not None:
        return double["value"]
    if body[0] in PLAIN_DISALLOWED_START:
        return None
    comment_at = body.find(" #")
    raw_val = body[:comment_at] if comment_at != -1 else body
    value = raw_val.rstrip(" ")
    if not value or "\t" in raw_val or ": " in value or value.endswith(":"):
        return None
    return value


def _flow_step(ch: str, quote: str, stack: list[str]) -> tuple[str, bool]:
    """Advance one non-escaped character inside a one-line flow collection as `(quote, ok)`."""
    if quote == "'":
        return ("", True) if ch == "'" else ("'", True)
    if quote == '"':
        if ch == "\\":
            return quote, False
        return ("", True) if ch == '"' else ('"', True)
    if ch in ("'", '"'):
        return ch, True
    if ch in ("#", "\t"):
        return "", False
    if ch in "[{":
        stack.append("]" if ch == "[" else "}")
        return "", True
    if ch in "]}":
        if not stack or ch != stack[-1]:
            return "", False
        stack.pop()
    return "", True


def _is_one_line_flow(body: str) -> bool:
    """Return whether `body` is a balanced one-line `[...]` or `{...}` flow collection."""
    if not body or body[0] not in "[{":
        return False
    stack: list[str] = []
    quote = ""
    skip_next = False
    for index, ch in enumerate(body):
        if skip_next:
            skip_next = False
            continue
        if quote == "'" and ch == "'" and index + 1 < len(body) and body[index + 1] == "'":
            skip_next = True
            continue
        quote, ok = _flow_step(ch, quote, stack)
        if not ok:
            return False
        if not quote and not stack:
            return bool(TAIL_COMMENT.match(body[index + 1 :]))
    return False


def _classify_value(raw: str, after_colon: bool) -> str:
    """Classify a key or sequence-item value as `'empty'`, `'block'`, `'inline'`, or `'invalid'`."""
    if after_colon:
        if TAIL_COMMENT.match(raw):
            return "empty"
        if not raw.startswith(" "):
            return "invalid"
        body = raw.lstrip(" ")
    else:
        if raw.strip(" ") == "" or SPACE_COMMENT.match(raw):
            return "empty"
        if raw.startswith(" "):
            return "invalid"
        body = raw
    if BLOCK_SCALAR_HEADER.match(body):
        return "block"
    if decode_inline_scalar(body) is not None or _is_one_line_flow(body):
        return "inline"
    return "invalid"


def _strip_seq_prefix(line: str) -> tuple[int, int, bool, str]:
    """Strip leading spaces and `- ` or trailing `-` indicators into `(indent, key_col, has_seq, tail)`."""
    indent = len(line) - len(line.lstrip(" "))
    cursor = indent
    rest = line[indent:]
    has_seq = False
    for _ in range(len(rest) // 2 + 1):
        if not rest.startswith("- "):
            break
        cursor += 2
        rest = rest[2:]
        has_seq = True
    if rest == "-":
        cursor += 1
        rest = ""
        has_seq = True
    return indent, cursor, has_seq, rest


@dataclass
class _FoldedState:
    """Active `>` or `>-` folded block-scalar state at content indent 4."""

    clip: bool
    leading_breaks: int = 0
    pending_breaks: int = 0
    chunks: list[str] = field(default_factory=list)
    prev_line: str | None = None
    last_content_line: int = 0


@dataclass
class _WorkflowState:
    """Mutable allow-list scanner state across all lines of a workflow."""

    seen_top: bool = False
    doc_started: bool = False
    seen_concurrency: bool = False
    inside_concurrency: bool = False
    concurrency_keys: set[str] = field(default_factory=set)
    folded: _FoldedState | None = None
    completed_folded: _FoldedState | None = None
    group: str | None = None
    block_scalar_col: int | None = None
    prev_inline_col: int | None = None
    prev_bare_seq_indent: int | None = None
    min_mapping_col: int | None = None
    key_stack: list[tuple[int, set[str]]] = field(default_factory=lambda: [(0, set())])


def _consume_folded_line(folded: _FoldedState, line: str, number: int) -> tuple[bool, bool]:
    """Consume one line of an active folded `group:` scalar as `(consumed, ok)`."""
    if line.strip(" \t") == "":
        if "\t" in line or len(line) > 4:
            return True, False
        if folded.prev_line is None:
            folded.leading_breaks += 1
        else:
            folded.pending_breaks += 1
        return True, True
    indent = len(line) - len(line.lstrip(" "))
    if indent < 4:
        return False, True
    if folded.prev_line is None and indent > 4:
        return True, False
    content = line[4:]
    if folded.prev_line is None:
        if folded.leading_breaks:
            folded.chunks.append("\n" * folded.leading_breaks)
    elif folded.prev_line[0] not in " \t" and content[0] not in " \t":
        folded.chunks.append(" " if folded.pending_breaks == 0 else "\n" * folded.pending_breaks)
    else:
        folded.chunks.append("\n" * (folded.pending_breaks + 1))
    folded.chunks.append(content)
    folded.prev_line = content
    folded.pending_breaks = 0
    folded.last_content_line = number
    return True, True


def _finish_folded(folded: _FoldedState, total_lines: int, final_newline: bool) -> str:
    """Return the chomped string of a decoded `>` or `>-` folded scalar."""
    if folded.prev_line is None:
        return ""
    unterminated_end = folded.last_content_line == total_lines and not final_newline
    tail = "\n" if folded.clip and not unterminated_end else ""
    return "".join(folded.chunks) + tail


def _concurrency_entry(line: str, seen_keys: set[str]) -> tuple[str | None, _FoldedState | None, bool]:
    """Parse one non-comment line inside `concurrency:` as `(decoded_group, folded_state, ok)`."""
    entry = CONCURRENCY_KEY.match(line)
    if entry is None:
        return None, None, False
    key, rest = entry["key"], entry["rest"]
    if key not in ("group", "cancel-in-progress") or key in seen_keys or not rest.startswith(" "):
        return None, None, False
    seen_keys.add(key)
    body = rest[1:].lstrip(" ")
    if key == "cancel-in-progress":
        return None, None, decode_inline_scalar(body) is not None
    if FOLDED_HEADER.match(body):
        return None, _FoldedState(clip=not body.startswith(">-")), True
    decoded = decode_inline_scalar(body)
    return decoded, None, decoded is not None


def _pop_deeper_keys(stack: list[tuple[int, set[str]]], keep_col: int) -> bool:
    """Pop mapping stack entries with column deeper than `keep_col`, returning whether any popped."""
    popped = False
    for _ in range(len(stack)):
        if stack[-1][0] <= keep_col:
            break
        stack.pop()
        popped = True
    return popped


def _record_mapping_key(state: _WorkflowState, key: str, key_col: int, has_seq: bool, popped: bool) -> bool:
    """Record `key` at `key_col` on `state.key_stack`, returning whether key placement is unique and aligned."""
    min_col = state.min_mapping_col
    state.min_mapping_col = None
    if has_seq:
        state.key_stack.append((key_col, {key}))
        return True
    top_col, top_keys = state.key_stack[-1]
    if popped and top_col != key_col:
        return False
    if top_col == key_col:
        is_new = key not in top_keys
        top_keys.add(key)
        return is_new
    if min_col is not None and key_col <= min_col:
        return False
    state.key_stack.append((key_col, {key}))
    return True


def _apply_value_kind(
    state: _WorkflowState, kind: str, indent: int, key_col: int, has_seq: bool, bare_seq: bool
) -> bool:
    """Update continuation and block-scalar state for `kind`, returning whether the value is allowed."""
    inline_continuation = state.prev_inline_col is not None and key_col > state.prev_inline_col
    bare_continuation = (
        not has_seq and state.prev_bare_seq_indent is not None and indent > state.prev_bare_seq_indent
    )
    state.prev_bare_seq_indent = key_col - 2 if bare_seq and kind == "inline" else None
    if kind == "block":
        state.block_scalar_col = key_col
        state.prev_inline_col = None
    elif kind == "inline":
        state.prev_inline_col = key_col
    else:
        state.prev_inline_col = None
    return kind != "invalid" and not inline_continuation and not bare_continuation


def _top_level_line_fault(state: _WorkflowState, line: str) -> str | None:
    """Check one non-comment column-0 line and return its layout fault message, or `None`."""
    state.inside_concurrency = False
    del state.key_stack[1:]
    state.prev_bare_seq_indent = None
    state.min_mapping_col = None
    if not state.seen_top and not state.doc_started and DOC_START.match(line):
        state.doc_started = True
        state.prev_inline_col = None
        return None
    key, rest = decode_mapping_key(line)
    if key is None or rest is None:
        state.prev_inline_col = None
        return WORKFLOW_LAYOUT
    state.seen_top = True
    if key == "concurrency":
        if state.seen_concurrency:
            state.prev_inline_col = None
            return CONCURRENCY_LAYOUT
        state.seen_concurrency = True
        state.key_stack[0][1].add("concurrency")
        if TAIL_COMMENT.match(rest):
            state.inside_concurrency = True
            state.concurrency_keys = set()
            state.prev_inline_col = None
            return None
        state.prev_inline_col = 0
        return CONCURRENCY_LAYOUT
    unique = _record_mapping_key(state, key, 0, has_seq=False, popped=False)
    kind = _classify_value(rest, after_colon=True)
    ok = _apply_value_kind(state, kind, indent=0, key_col=0, has_seq=False, bare_seq=False)
    return None if unique and ok else WORKFLOW_LAYOUT


def _workflow_indented_ok(state: _WorkflowState, line: str) -> bool:
    """Check one indented non-comment line outside `concurrency:` and block scalars."""
    if not state.seen_top:
        return False
    indent, key_col, has_seq, tail = _strip_seq_prefix(line)
    popped = _pop_deeper_keys(state.key_stack, indent if has_seq else key_col)
    if MAPPING_KEY.match(tail) is not None:
        key, rest = decode_mapping_key(tail)
        if key is None or rest is None:
            state.prev_inline_col = None
            state.prev_bare_seq_indent = None
            return False
        unique = _record_mapping_key(state, key, key_col, has_seq, popped)
        kind = _classify_value(rest, after_colon=True)
        ok = _apply_value_kind(state, kind, indent, key_col, has_seq, bare_seq=False)
        return unique and ok
    if not has_seq:
        state.prev_inline_col = None
        state.prev_bare_seq_indent = None
        return False
    state.min_mapping_col = indent
    kind = _classify_value(tail, after_colon=False)
    return _apply_value_kind(state, kind, indent, key_col, has_seq=True, bare_seq=True)


def _concurrency_indented_fault(state: _WorkflowState, line: str) -> str | None:
    """Consume one indented non-comment line inside `concurrency:` and return its fault, if any."""
    decoded, opened_folded, ok = _concurrency_entry(line, state.concurrency_keys)
    if not ok:
        return CONCURRENCY_LAYOUT
    if opened_folded is not None:
        state.folded = state.completed_folded = opened_folded
    elif decoded is not None:
        state.group = decoded
    return None


def _step_workflow_line(state: _WorkflowState, line: str, number: int) -> str | None:
    """Advance `state` across one workflow line and return its layout fault constant, if any."""
    if state.folded is not None:
        consumed, ok = _consume_folded_line(state.folded, line, number)
        if consumed:
            return None if ok else CONCURRENCY_LAYOUT
        state.folded = None
    if state.block_scalar_col is not None:
        if line.strip(" ") == "" or len(line) - len(line.lstrip(" ")) > state.block_scalar_col:
            return None
        state.block_scalar_col = None
    if line.strip(" ") == "" or SPACE_COMMENT.match(line):
        return None
    if not line.startswith(" "):
        return _top_level_line_fault(state, line)
    if state.inside_concurrency:
        return _concurrency_indented_fault(state, line)
    return None if _workflow_indented_ok(state, line) else WORKFLOW_LAYOUT


def concurrency_group(
    lines: list[str], name: str = "<workflow>", final_newline: bool = True
) -> tuple[str | None, list[str]]:
    """Return the decoded top-level concurrency `group` scalar and any allow-list layout faults."""
    state = _WorkflowState()
    faults: list[str] = []
    for number, line in enumerate(lines, start=1):
        fault = _step_workflow_line(state, line, number)
        if fault is not None:
            faults.append(f"{name}:{number}: {fault}")
    if state.completed_folded is not None:
        state.group = _finish_folded(state.completed_folded, len(lines), final_newline)
    return state.group, faults


def group_expression_faults(group: str, name: str) -> list[str]:
    """Return why a decoded concurrency `group` string fails the required expression check.

    Each key counts only as a whole name inside a `${{ }}` expression, outside its string literals: literal text
    outside an expression is the same for every pull request. GitHub expressions quote strings with single quotes
    and throw an error on a double-quoted one (Actions expressions reference, Literals), so that is a fault too.
    """
    spans = [LITERAL.sub("''", span) for span in EXPRESSION.findall(group)]
    double = f"{name}: concurrency group expression holds a double-quoted string, which GitHub refuses"
    faults = [double] if any('"' in span for span in spans) else []
    refs = " ".join(DOUBLE_QUOTED.sub('""', span) for span in spans)
    return faults + [f"{name}: concurrency group misses {key}" for key in GROUP_KEYS
                     if not re.search(rf"(?<![\w.-]){re.escape(key)}(?![\w.-])", refs)]


def allowed_text_fault(text: str, name: str) -> str | None:
    """Return a fault naming the first disallowed character in `text`, or `None` when all are allowed."""
    match = ALLOWED_WORKFLOW_TEXT.match(text)
    pos = 0 if match is None else match.end()
    if pos == len(text):
        return None
    line = text.count("\n", 0, pos) + 1
    return f"{name}:{line}: character U+{ord(text[pos]):04X} is not allowed in a workflow"


def _read_workflow_text(path: pathlib.Path) -> str:
    """Read `path` within `READ_DEADLINE_S` seconds and at most `MAX_WORKFLOW_BYTES` bytes."""
    return read_text_within(path, deadline_s=READ_DEADLINE_S, max_bytes=MAX_WORKFLOW_BYTES)


def group_faults(text: str, name: str) -> list[str]:
    """Return why the concurrency group of a workflow may let one pull request's run cancel another's."""
    char_fault = allowed_text_fault(text, name)
    if char_fault is not None:
        return [char_fault]
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"]
    group, faults = concurrency_group(lines, name, final_newline=text.endswith("\n"))
    if group is None:
        return faults or [f"{name}: no top-level concurrency group; name the pull request number and head commit"]
    return faults + group_expression_faults(group, name)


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
        branches, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        self.assertTrue(branches and contexts, "the ruleset names no branch or no required check")
        held: set[str] = set()
        faults: list[str] = []
        for path in workflow_files():
            text = _read_workflow_text(path)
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
        """Each workflow holding a required check groups its runs by pull request number and head commit."""
        _, contexts = ruleset_targets(json.loads(_read_workflow_text(RULESET)))
        faults: list[str] = []
        for path in workflow_files():
            text = _read_workflow_text(path)
            if any(holds_check(text, context) for context in contexts):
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
            [f"bad.yml:13: {CONCURRENCY_LAYOUT}"],
        )

    def test_workflow_allowlist_outside_concurrency(self) -> None:
        """Whole-workflow rules refuse unclosed quotes/flows, continuations, `<<`, and duplicate keys."""
        both = "${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"
        refused = (
            (f'{GOOD}run-name: "\nconcurrency:\n  group: {both}\nname: "\n', [f"bad.yml:11: {WORKFLOW_LAYOUT}", f"bad.yml:14: {WORKFLOW_LAYOUT}"]),
            (f"{GOOD}name: a\nname: b\nconcurrency:\n  group: {both}\n", [f"bad.yml:12: {WORKFLOW_LAYOUT}"]),
            (f"{GOOD}name: a\n'name': b\nconcurrency:\n  group: {both}\n", [f"bad.yml:12: {WORKFLOW_LAYOUT}"]),
            (f"{GOOD}env:\n  A: 1\n  A: 2\nconcurrency:\n  group: {both}\n", [f"bad.yml:13: {WORKFLOW_LAYOUT}"]),
            (f"{GOOD}name: a: b\nconcurrency:\n  group: {both}\n", [f"bad.yml:11: {WORKFLOW_LAYOUT}"]),
            (f"{GOOD}env:\n  A: [x\nconcurrency:\n  group: {both}\n", [f"bad.yml:12: {WORKFLOW_LAYOUT}"]),
            (f'{GOOD}env:\n  A: "\nconcurrency:\n  group: {both}\n  B: "\n', [f"bad.yml:12: {WORKFLOW_LAYOUT}", f"bad.yml:15: {CONCURRENCY_LAYOUT}"]),
            (f"{GOOD}env:\n  <<: {{A: 1}}\nconcurrency:\n  group: {both}\n", [f"bad.yml:12: {WORKFLOW_LAYOUT}"]),
            (f"{GOOD}env:\n  A: x\n    y: 1\nconcurrency:\n  group: {both}\n", [f"bad.yml:13: {WORKFLOW_LAYOUT}"]),
        )
        for text, want in refused:
            with self.subTest(text=text):
                self.assertEqual(group_faults(text, "bad.yml"), want)
        accepted = f"---\n{GOOD}env:\n  SCRIPT: |2-\n    concurrency:\n      group: x\nconcurrency:\n  group: {both}\n"
        self.assertEqual(group_faults(accepted, "ok.yml"), [])

    def test_disallowed_characters_are_refused_before_splitlines(self) -> None:
        """Control characters, bare CR, NEL, LS, PS, and BOM fail with `U+XXXX` before `splitlines()`."""
        both = "${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"
        for code, bad in (
            ("U+0001", "\x01"),
            ("U+0007", "\x07"),
            ("U+000B", "\v"),
            ("U+000D", "\r"),
            ("U+0085", "\x85"),
            ("U+2028", "\u2028"),
            ("U+2029", "\u2029"),
            ("U+FEFF", "\ufeff"),
        ):
            with self.subTest(code=code):
                self.assertEqual(
                    group_faults(f"{GOOD}concurrency:\n  group: {both}{bad}z\n", "bad.yml"),
                    [f"bad.yml:12: character {code} is not allowed in a workflow"],
                )
        crlf = (f"{GOOD}concurrency:\n  group: '{both}\t\U0001f600'\n").replace("\n", "\r\n")
        self.assertEqual(group_faults(crlf, "ok.yml"), [])

    def test_folded_group_blank_indented_and_chomped_lines(self) -> None:
        """Folded `>` and `>-` groups match YAML blank-line, `#`, more-indented, tab, and chomping rules."""
        both = "${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: >-\n    x\n\n    {both}\n", "ok.yml"), [])
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: >-\n    {both}\n    \tz\n", "ok.yml"), [])
        self.assertEqual(
            group_faults(f'{GOOD}concurrency:\n  group: >-\n    {both}\n\n    # ${{{{ "x" }}}}\n', "bad.yml"),
            ["bad.yml: concurrency group expression holds a double-quoted string, which GitHub refuses"],
        )
        self.assertEqual(
            group_faults(f"{GOOD}concurrency:\n  group: >-\n    {both}\n      \n", "bad.yml"),
            [f"bad.yml:14: {CONCURRENCY_LAYOUT}"],
        )
        clip_nl = f"{GOOD}concurrency:\n  group: >\n    {both}\n"
        self.assertEqual(concurrency_group(clip_nl.splitlines(), "ok.yml", final_newline=True), (f"{both}\n", []))
        clip_eof = f"{GOOD}concurrency:\n  group: >\n    {both}"
        self.assertEqual(concurrency_group(clip_eof.splitlines(), "ok.yml", final_newline=False), (both, []))
        more_indented = f"{GOOD}concurrency:\n  group: >-\n    x\n      {both}\n"
        self.assertEqual(concurrency_group(more_indented.splitlines(), "ok.yml"), (f"x\n  {both}", []))
        blank_mid = f"{GOOD}concurrency:\n  group: >-\n    x\n\n    {both}\n"
        self.assertEqual(concurrency_group(blank_mid.splitlines(), "ok.yml"), (f"x\n{both}", []))


if __name__ == "__main__":
    unittest.main()

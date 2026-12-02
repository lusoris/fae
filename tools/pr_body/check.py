#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check a pull request body against the repository template and head commit.

Pull request bodies that omit the template headings or checklist items, or that
keep verification results from an older commit after a push, trigger pre-merge
review warnings and leave reviewers with stale claims; Praetor's validate-pr
command cannot check this repository because it requires a signed exit-0
receipt that praetorctl gate run never mints without go.mod or Cargo.lock at
the root. This allow-list check normalises CRLF and lone CR to LF, enforces a
65536-byte UTF-8 and 2000-line bound, rejects empty bodies (R0), strips ``` and
~~~ code fences and `<!-- ... -->` HTML comments together in one pass while
keeping line numbers and flagging unclosed fences or unterminated comments,
requires each template `## ` heading (indented zero to three spaces) once in
order on visible lines (R1), requires non-blank prose under `## Description`
(R2), requires every checklist item derived from `- [ ] ` lines under
`## Pre-Merge Verification Checklist` in the template (matched by leading stem
without extending a trailing word character, case-folded after collapsing
whitespace) to be ticked or marked `n/a: <reason>` after the stem with no word
between the stem or previous punctuation and `n/a:` (R3), and checks every line
of the head-bound (`make verify-all`) checklist item for stale commit tokens
while requiring every ticked line to name a 7-to-40 hex prefix (case-folded to
lowercase, alphanumeric-bounded) of the 40-hex head commit (R4).
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
from typing import NamedTuple, NoReturn

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_TEMPLATE = ROOT / ".github" / "pull_request_template.md"
DESCRIPTION_HEADING = "Description"
CHECKLIST_HEADING = "Pre-Merge Verification Checklist"
VERIFY_ALL_KEY = "make verify-all"

MAX_BODY_BYTES = 65536
MAX_BODY_LINES = 2000
MAX_RAW_BODY_BYTES = MAX_BODY_BYTES * 2
MAX_EVENT_BYTES = 16 * 1024 * 1024

HEAD_RE = re.compile(r"[0-9a-f]{40}")
HEADING_RE = re.compile(r"^ {0,3}## (.*)\Z")
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)\Z")
FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*\Z")
INLINE_CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
TEMPLATE_ITEM_RE = re.compile(r"^\s*- \[ \](?: ([^\r\n]*))?\Z")
CHECKLIST_LINE_RE = re.compile(r"^\s*[-*] \[( |x|X)\] ([^\r\n]+)\Z")
ASCII_WORD_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
)
# Matched only in the text after the checklist stem: n/a: counts only when
# nothing but whitespace stands between it and either the start of that text or
# the previous non-word, non-space character, followed by a non-blank reason,
# refusing preceding words (not n/a:) and embedded words (plan/a:).
NA_REASON_RE = re.compile(r"(?:\A|[^\w\s])\s*n/a:\s*\S", re.IGNORECASE)
HEX_TOKEN_RE = re.compile(r"(?<![0-9A-Za-z])[0-9A-Fa-f]{7,40}(?![0-9A-Za-z])")
HEX_LETTERS = frozenset("abcdef")
# A 7-40 digit token counts as a commit reference only in an explicit commit
# position: directly after at, @, commit, head, or sha (case-insensitive,
# optional colon) or alone inside backticks; other digit runs stay ignored.
DIGIT_COMMIT_LABEL_RE = re.compile(
    r"(?:\b(?i:at|commit|head|sha)(?:\s+(?::\s*)?|:\s*)|(?<!@)@\s*(?::\s*)?)([0-9]{7,40})(?![0-9A-Za-z])"
)
DIGIT_COMMIT_TOKEN_RE = re.compile(r"[0-9]{7,40}")


class ChecklistItem(NamedTuple):
    """Checklist item stem and head-binding flag derived from the template."""

    stem: str
    head_bound: bool


class InputError(Exception):
    """Raised on CLI usage errors, unreadable inputs or malformed files."""


class _Parser(argparse.ArgumentParser):
    """ArgumentParser that turns CLI usage errors into InputError."""

    def error(self, message: str) -> NoReturn:
        """Raise InputError instead of printing argparse's default banner."""
        raise InputError(" ".join(message.splitlines()))


def read_bounded_utf8(path: pathlib.Path, max_bytes: int) -> str:
    """Read at most max_bytes of UTF-8 text from a regular file."""
    try:
        if not path.is_file():
            raise InputError(f"{path}: not a regular file")
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as exc:
        raise InputError(f"{path}: {exc}") from exc
    if len(raw) > max_bytes:
        raise InputError(f"{path}: exceeds {max_bytes} bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InputError(f"{path}: invalid UTF-8 ({exc})") from exc


def split_lines_lf(text: str) -> list[str]:
    """Split LF-normalised text on LF alone, ignoring trailing final LF."""
    if not text:
        return []
    trimmed = text[:-1] if text.endswith("\n") else text
    return trimmed.split("\n")


def check_r0_input(raw_body: str) -> tuple[list[str], list[str]]:
    """R0: normalise line endings, enforce byte/line bounds, check non-empty."""
    text = raw_body.replace("\r\n", "\n").replace("\r", "\n")
    byte_len = len(text.encode("utf-8"))
    if byte_len > MAX_BODY_BYTES:
        raise InputError(f"body is {byte_len} bytes, limit is {MAX_BODY_BYTES}")
    lines = split_lines_lf(text)
    if len(lines) > MAX_BODY_LINES:
        raise InputError(f"body is {len(lines)} lines, limit is {MAX_BODY_LINES}")
    if not text.strip():
        return [], ["body is empty"]
    return lines, []


def _strip_line_comments(
    line: str, line_no: int, comment_line: int
) -> tuple[str, int]:
    """Strip HTML comments from one non-fenced line, tracking open comment line."""
    parts: list[str] = []
    pos = 0
    limit = len(line)
    for _ in range(limit + 1):
        if pos >= limit:
            break
        if comment_line:
            end = line.find("-->", pos)
            if end < 0:
                return "".join(parts), comment_line
            pos = end + 3
            comment_line = 0
            continue
        open_idx = line.find("<!--", pos)
        if open_idx < 0:
            parts.append(line[pos:])
            break
        if "`" in line[pos:open_idx]:
            code_match = INLINE_CODE_SPAN_RE.search(line, pos)
            if code_match is not None and code_match.start() < open_idx:
                parts.append(line[pos : code_match.end()])
                pos = code_match.end()
                continue
        parts.append(line[pos:open_idx])
        pos = open_idx + 4
        comment_line = line_no
    return "".join(parts), comment_line


def strip_fences_and_comments(lines: list[str]) -> tuple[list[str], list[str]]:
    """Strip fenced code blocks and HTML comments in one pass, keeping line count."""
    plain: list[str] = []
    open_char = ""
    open_len = 0
    open_line = 0
    comment_line = 0
    for line_no, line in enumerate(lines, start=1):
        if open_char:
            close = FENCE_CLOSE_RE.match(line)
            if (
                close is not None
                and close.group(1)[0] == open_char
                and len(close.group(1)) >= open_len
            ):
                open_char = ""
                open_len = 0
                open_line = 0
            plain.append("")
            continue
        if not comment_line:
            match = FENCE_OPEN_RE.match(line)
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                open_char = match.group(1)[0]
                open_len = len(match.group(1))
                open_line = line_no
                plain.append("")
                continue
        cleaned, comment_line = _strip_line_comments(line, line_no, comment_line)
        plain.append(cleaned)
    if open_char:
        return plain, [f"unclosed code fence opened on line {open_line}"]
    if comment_line:
        return plain, [f"unterminated HTML comment at line {comment_line}"]
    return plain, []


def fold_ws(text: str) -> str:
    """Collapse each run of whitespace to one space and case-fold."""
    return " ".join(text.split()).casefold()


def extract_stem(text: str) -> str:
    """Cut template item text at the first ':' or ' (' and trim trailing spaces."""
    cut = len(text)
    for sep in (":", " ("):
        pos = text.find(sep)
        if 0 <= pos < cut:
            cut = pos
    return text[:cut].strip()


def section_lines(plain_lines: list[str], heading: str) -> list[str] | None:
    """Return lines under the first `## <heading>` up to the next `## ` line."""
    collected: list[str] = []
    inside = False
    for line in plain_lines:
        match = HEADING_RE.match(line)
        if match is not None:
            if inside:
                break
            if match.group(1).rstrip(" ") == heading:
                inside = True
        elif inside:
            collected.append(line)
    return collected if inside else None


def parse_checklist_items(
    path: pathlib.Path, checklist: list[str]
) -> tuple[ChecklistItem, ...]:
    """Extract and validate checklist stems and the single head-bound item."""
    items: list[ChecklistItem] = []
    folded_stems: list[str] = []
    for line in checklist:
        match = TEMPLATE_ITEM_RE.match(line)
        if match is None:
            continue
        text = match.group(1) or ""
        stem = extract_stem(text)
        folded = fold_ws(stem)
        if not folded:
            raise InputError(f"{path}: template checklist item has an empty stem")
        items.append(ChecklistItem(stem=stem, head_bound=VERIFY_ALL_KEY in text))
        folded_stems.append(folded)
    head_count = sum(1 for item in items if item.head_bound)
    if head_count != 1:
        raise InputError(
            f"{path}: template must have exactly one {VERIFY_ALL_KEY!r} item, "
            f"found {head_count}"
        )
    ordered = sorted(folded_stems)
    for prev, curr in zip(ordered, ordered[1:]):
        if prev == curr:
            raise InputError(f"{path}: template repeats checklist stem {prev!r}")
        if curr.startswith(prev):
            raise InputError(
                f"{path}: template checklist stem {prev!r} is a prefix of {curr!r}"
            )
    return tuple(items)


def parse_template(
    path: pathlib.Path,
) -> tuple[tuple[str, ...], tuple[ChecklistItem, ...]]:
    """Read and validate the pull request template headings and checklist items."""
    raw = read_bounded_utf8(path, MAX_RAW_BODY_BYTES)
    lines = split_lines_lf(raw.replace("\r\n", "\n").replace("\r", "\n"))
    if len(lines) > MAX_BODY_LINES:
        raise InputError(f"{path}: exceeds {MAX_BODY_LINES} lines")
    plain, syntax_findings = strip_fences_and_comments(lines)
    if syntax_findings:
        raise InputError(f"{path}: {syntax_findings[0]}")
    headings = [
        match.group(1).rstrip(" ")
        for line in plain
        if (match := HEADING_RE.match(line)) is not None
    ]
    if any(not h for h in headings) or len(headings) < 2:
        raise InputError(f"{path}: template lacks required ## headings")
    if len(set(headings)) != len(headings):
        raise InputError(f"{path}: template repeats a ## heading")
    if (
        DESCRIPTION_HEADING not in headings
        or CHECKLIST_HEADING not in headings
        or headings.index(DESCRIPTION_HEADING) > headings.index(CHECKLIST_HEADING)
    ):
        raise InputError(
            f"{path}: template lacks ## {DESCRIPTION_HEADING} before ## {CHECKLIST_HEADING}"
        )
    checklist = section_lines(plain, CHECKLIST_HEADING) or []
    items = parse_checklist_items(path, checklist)
    return tuple(headings), items


def check_r1_headings(plain_lines: list[str], expected: tuple[str, ...]) -> list[str]:
    """R1: each template `## ` heading occurs once in order outside fences and comments."""
    seen = [
        match.group(1).rstrip(" ")
        for line in plain_lines
        if (match := HEADING_RE.match(line)) is not None
    ]
    positions: dict[str, list[int]] = {heading: [] for heading in expected}
    for index, heading in enumerate(seen):
        if heading in positions:
            positions[heading].append(index)
    findings: list[str] = []
    last_pos = -1
    for heading in expected:
        pos_list = positions[heading]
        if not pos_list:
            findings.append(f"heading ## {heading} is missing")
            continue
        if len(pos_list) > 1:
            findings.append(f"heading ## {heading} is repeated")
        if pos_list[0] < last_pos:
            findings.append(f"heading ## {heading} is out of order")
        else:
            last_pos = pos_list[0]
    return findings


def check_r2_description(
    plain_lines: list[str], heading: str = DESCRIPTION_HEADING
) -> list[str]:
    """R2: Description section holds non-blank text outside fences and comments."""
    section = section_lines(plain_lines, heading)
    if section is None:
        return []
    if not any(line.strip() for line in section):
        return ["Description section holds no text"]
    return []


def _stem_matches(folded_line: str, folded_stem: str) -> bool:
    """Return whether folded_line begins with folded_stem without extending a word."""
    if not folded_line.startswith(folded_stem):
        return False
    if folded_stem[-1] not in ASCII_WORD_CHARS:
        return True
    rest = folded_line[len(folded_stem) :]
    return not rest or rest[0] not in ASCII_WORD_CHARS


def _after_stem(text: str, folded_stem: str) -> str:
    """Return the slice of text following the prefix that folds to folded_stem."""
    target = len(folded_stem)
    folded_len = 0
    in_space = True
    for idx, ch in enumerate(text):
        if ch.isspace():
            if not in_space:
                folded_len += 1
                in_space = True
            continue
        in_space = False
        folded_len += len(ch.casefold())
        if folded_len >= target:
            return text[idx + 1 :]
    return ""


def group_checklist(
    plain_lines: list[str], items: tuple[ChecklistItem, ...]
) -> dict[str, list[tuple[str, str]]]:
    """Group body checklist lines `(mark, text)` under matching template stems."""
    section = section_lines(plain_lines, CHECKLIST_HEADING) or []
    folded_pairs = [(item.stem, fold_ws(item.stem)) for item in items]
    grouped: dict[str, list[tuple[str, str]]] = {item.stem: [] for item in items}
    for line in section:
        match = CHECKLIST_LINE_RE.match(line)
        if match is None:
            continue
        folded_line = fold_ws(match.group(2))
        for stem, folded_stem in folded_pairs:
            if _stem_matches(folded_line, folded_stem):
                grouped[stem].append((match.group(1), match.group(2)))
                break
    return grouped


def check_r3_checklist(
    plain_lines: list[str], items: tuple[ChecklistItem, ...]
) -> list[str]:
    """R3: every template checklist item exists and is ticked or `n/a: <reason>`."""
    grouped = group_checklist(plain_lines, items)
    findings: list[str] = []
    for item in items:
        entries = grouped[item.stem]
        if not entries:
            findings.append(f"checklist item {item.stem} is missing")
            continue
        folded_stem = fold_ws(item.stem)
        for mark, text in entries:
            tail = _after_stem(text, folded_stem)
            accepted = mark in ("x", "X") or bool(NA_REASON_RE.search(tail))
            if not accepted:
                findings.append(
                    f"checklist item {item.stem} is not ticked; tick it or state n/a: <reason>"
                )
    return findings


def commit_tokens(text: str) -> list[str]:
    """Return commit reference tokens in appearance order from a checklist line."""
    positioned: list[tuple[int, str]] = []
    for match in HEX_TOKEN_RE.finditer(text):
        lowered = match.group(0).lower()
        if HEX_LETTERS.intersection(lowered):
            positioned.append((match.start(), lowered))
    for match in DIGIT_COMMIT_LABEL_RE.finditer(text):
        positioned.append((match.start(1), match.group(1)))
    for match in INLINE_CODE_SPAN_RE.finditer(text):
        inner = match.group(2)
        if DIGIT_COMMIT_TOKEN_RE.fullmatch(inner) is not None:
            positioned.append((match.start(2), inner))
    positioned.sort(key=lambda pair: pair[0])
    return list(dict.fromkeys(tok for _, tok in positioned))


def check_r4_head(
    plain_lines: list[str], head: str, items: tuple[ChecklistItem, ...]
) -> list[str]:
    """R4: head-bound item has no stale commit ref, and ticked lines name a head prefix."""
    grouped = group_checklist(plain_lines, items)
    findings: list[str] = []
    for item in items:
        if not item.head_bound:
            continue
        for mark, text in grouped[item.stem]:
            tokens = commit_tokens(text)
            has_head = any(head.startswith(tok) for tok in tokens)
            stale = [tok for tok in tokens if not head.startswith(tok)]
            for tok in stale:
                findings.append(
                    f"{VERIFY_ALL_KEY} line names {tok}, but the head is {head[:12]}; "
                    "re-run and restate it for the head"
                )
            if mark in ("x", "X") and not has_head and not stale:
                findings.append(
                    f"{VERIFY_ALL_KEY} line names no commit; state the head commit "
                    f'the run used (e.g. "rc 0 at {head[:7]}")'
                )
    return findings


def check_body(
    raw_body: str,
    head: str,
    headings: tuple[str, ...],
    items: tuple[ChecklistItem, ...],
) -> list[str]:
    """Run R0, fence and HTML comment stripping, and R1-R4 against raw_body and head."""
    if HEAD_RE.fullmatch(head) is None:
        raise InputError("head must be exactly 40 lowercase hex characters")
    lines, r0_findings = check_r0_input(raw_body)
    if r0_findings:
        return r0_findings
    plain, syntax_findings = strip_fences_and_comments(lines)
    findings = list(syntax_findings)
    findings.extend(check_r1_headings(plain, headings))
    findings.extend(check_r2_description(plain, DESCRIPTION_HEADING))
    findings.extend(check_r3_checklist(plain, items))
    findings.extend(check_r4_head(plain, head, items))
    return findings


def load_event(path: pathlib.Path) -> tuple[str, str]:
    """Extract pull_request.body and pull_request.head.sha from an event file."""
    text = read_bounded_utf8(path, MAX_EVENT_BYTES)
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise InputError(f"{path}: invalid JSON ({exc})") from exc
    if not isinstance(payload, dict):
        raise InputError(f"{path}: event JSON root must be an object")
    pr = payload.get("pull_request")
    if not isinstance(pr, dict):
        raise InputError(f"{path}: event JSON missing pull_request object")
    if "body" not in pr:
        raise InputError(f"{path}: event JSON pull_request missing body key")
    body = pr["body"]
    if body is not None and not isinstance(body, str):
        raise InputError(f"{path}: pull_request.body must be a string or null")
    head_obj = pr.get("head")
    if not isinstance(head_obj, dict) or not isinstance(head_obj.get("sha"), str):
        raise InputError(f"{path}: event JSON pull_request.head.sha missing")
    body_text = "" if body is None else body
    head_sha = head_obj["sha"]
    for field, value in (
        ("pull_request.body", body_text),
        ("pull_request.head.sha", head_sha),
    ):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise InputError(f"{path}: {field} is not valid UTF-8 ({exc})") from exc
    return body_text, head_sha


def parse_cli(argv: list[str] | None) -> tuple[str, str, pathlib.Path]:
    """Parse CLI arguments and load raw body, head SHA and template path."""
    parser = _Parser(
        prog="check.py",
        description="Check a pull request body against the repository template.",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--body-file", type=pathlib.Path)
    mode.add_argument("--event", type=pathlib.Path)
    parser.add_argument("--head")
    parser.add_argument("--template", type=pathlib.Path, default=DEFAULT_TEMPLATE)
    args = parser.parse_args(argv)
    if args.event is not None:
        if args.head is not None:
            raise InputError("--head cannot be used with --event")
        raw_body, head = load_event(args.event)
    else:
        if args.head is None:
            raise InputError("--head is required with --body-file")
        raw_body = read_bounded_utf8(args.body_file, MAX_RAW_BODY_BYTES)
        head = args.head
    if HEAD_RE.fullmatch(head) is None:
        raise InputError("head must be exactly 40 lowercase hex characters")
    return raw_body, head, args.template


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: exit 0 on pass, 1 on findings, 2 on usage/input error."""
    try:
        raw_body, head, template_path = parse_cli(argv)
        headings, items = parse_template(template_path)
        findings = check_body(raw_body, head, headings, items)
    except InputError as exc:
        print(f"pr-body: {exc}", file=sys.stderr)
        return 2
    if findings:
        actions = os.environ.get("GITHUB_ACTIONS") == "true"
        for finding in findings:
            print(f"pr-body: {finding}", file=sys.stderr)
            if actions:
                print(f"::error title=PR body::{finding}", file=sys.stdout)
        return 1
    print(f"pr-body: ok (head {head[:12]})", file=sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())

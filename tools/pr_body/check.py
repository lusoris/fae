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
honouring CommonMark backslash escapes and paragraph-scoped inline code spans,
keeping line numbers and flagging unclosed fences or unterminated comments,
requires each template `## ` heading (indented zero to three spaces) once in
order on visible lines (R1), requires non-blank prose under `## Description`
(R2), requires every checklist entry (including indented and lazy continuation
lines) derived from `- [ ] ` lines under `## Pre-Merge Verification Checklist`
in the template (matched by leading stem without extending a trailing word
character, case-folded after collapsing whitespace) to be ticked or marked
`n/a: <reason>` after the stem with no word between the stem or previous
punctuation and `n/a:` (R3), and checks every head-bound (`make verify-all`)
checklist entry for stale commit tokens while requiring every ticked entry to
name a 7-to-40 hex prefix (case-folded to lowercase, alphanumeric-bounded) of
the 40-hex head commit (R4).
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import string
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
ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}( |\Z)")
LIST_MARKER_RE = re.compile(r"^\s*([-*+]|[0-9]{1,9}[.)])( |\Z)")
BLOCK_QUOTE_RE = re.compile(r"^ {0,3}>")
THEMATIC_BREAK_RE = re.compile(r"^ {0,3}([-*_])( *\1){2,} *\Z")
HTML_COMMENT_BLOCK_RE = re.compile(r"^ {0,3}<!--")
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)\Z")
FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*\Z")
TEMPLATE_ITEM_RE = re.compile(r"^\s*- \[ \](?: ([^\r\n]*))?\Z")
CHECKLIST_LINE_RE = re.compile(r"^\s*[-*] \[( |x|X)\] ([^\r\n]+)\Z")
ASCII_PUNCTUATION = frozenset(string.punctuation)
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
# optional colon) or alone in a CommonMark-normalised code span; other digit
# runs stay ignored.
DIGIT_COMMIT_LABEL_RE = re.compile(
    r"(?:\b(?i:at|commit|head|sha)(?:\s+(?::\s*)?|:\s*)|(?<!@)@\s*(?::\s*)?)([0-9]{7,40})(?![0-9A-Za-z])"
)
DIGIT_COMMIT_TOKEN_RE = re.compile(r"[0-9]{7,40}")


class CodeSpan(NamedTuple):
    """Inline code span bounds `(start_line, start_col, end_line, end_col)` and content."""

    start_line: int
    start_col: int
    end_line: int
    end_col: int
    content: str


class _LineScan(NamedTuple):
    """Inline scan outcome for one line starting from a column offset."""

    text: str
    comment_line: int
    span_end: tuple[int, int] | None
    spans: list[CodeSpan]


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


def _fence_open(line: str) -> tuple[str, int] | None:
    """Return `(fence_char, length)` if `line` opens a code fence, else `None`."""
    match = FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    fence, info = match.group(1), match.group(2)
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence)


def _close_fence_matches(line: str, open_char: str, open_len: int) -> bool:
    """Return whether `line` closes an open fence of `(open_char, open_len)`."""
    close = FENCE_CLOSE_RE.match(line)
    return (
        close is not None
        and close.group(1)[0] == open_char
        and len(close.group(1)) >= open_len
    )


def _starts_new_block(line: str) -> bool:
    """Return whether `line` starts a list item, heading, quote, break, fence or comment."""
    return (
        LIST_MARKER_RE.match(line) is not None
        or ATX_HEADING_RE.match(line) is not None
        or BLOCK_QUOTE_RE.match(line) is not None
        or THEMATIC_BREAK_RE.match(line) is not None
        or HTML_COMMENT_BLOCK_RE.match(line) is not None
        or _fence_open(line) is not None
    )


def _paragraph_end(lines: list[str], start_idx: int) -> int:
    """Return the last 0-based line index of the paragraph holding `start_idx`."""
    first = lines[start_idx]
    if (
        not first.strip()
        or ATX_HEADING_RE.match(first) is not None
        or _fence_open(first) is not None
    ):
        return start_idx
    for idx in range(start_idx + 1, len(lines)):
        if not lines[idx].strip() or _starts_new_block(lines[idx]):
            return idx - 1
    return len(lines) - 1


def _backtick_run_len(line: str, start: int) -> int:
    """Return the number of consecutive backticks in `line` starting at `start`."""
    limit = len(line)
    for idx in range(start, limit):
        if line[idx] != "`":
            return idx - start
    return limit - start


def _normalise_code_span(raw: str) -> str:
    """Normalise raw code span text per CommonMark 6.1."""
    norm = raw.replace("\n", " ")
    if len(norm) >= 2 and norm[0] == " " and norm[-1] == " " and norm.strip(" "):
        return norm[1:-1]
    return norm


def _close_code_span(
    lines: list[str], line_idx: int, pos: int, end_idx: int
) -> CodeSpan | None:
    """Find the matching closing backtick run across `lines[line_idx..end_idx]`."""
    open_len = _backtick_run_len(lines[line_idx], pos)
    for cur_idx in range(line_idx, end_idx + 1):
        cur_line = lines[cur_idx]
        col = pos + open_len if cur_idx == line_idx else 0
        limit = len(cur_line)
        for _ in range(limit + 1):
            tick = cur_line.find("`", col)
            if tick < 0:
                break
            run_len = _backtick_run_len(cur_line, tick)
            if run_len == open_len:
                if cur_idx == line_idx:
                    raw = cur_line[pos + open_len : tick]
                else:
                    mid = lines[line_idx + 1 : cur_idx]
                    raw = "\n".join(
                        [lines[line_idx][pos + open_len :], *mid, cur_line[:tick]]
                    )
                return CodeSpan(
                    line_idx, pos, cur_idx, tick + run_len, _normalise_code_span(raw)
                )
            col = tick + run_len
    return None


def _next_special(line: str, pos: int, strip_comments: bool) -> int:
    """Return the next index in `line[pos:]` of `\\`, `` ` `` or `<!--`, else `len(line)`."""
    candidates = [idx for ch in ("\\", "`") if (idx := line.find(ch, pos)) >= 0]
    if strip_comments and (idx := line.find("<!--", pos)) >= 0:
        candidates.append(idx)
    return min(candidates, default=len(line))


def _consume_backticks(
    lines: list[str], line_idx: int, pos: int, para_end: int
) -> tuple[str, int, tuple[int, int] | None, CodeSpan | None]:
    """Consume an inline backtick run at `(line_idx, pos)` as span or literal text."""
    line = lines[line_idx]
    span = _close_code_span(lines, line_idx, pos, para_end)
    if span is None:
        run_len = _backtick_run_len(line, pos)
        return line[pos : pos + run_len], pos + run_len, None, None
    if span.end_line == line_idx:
        return line[pos : span.end_col], span.end_col, None, span
    return line[pos:], len(line), (span.end_line, span.end_col), span


def _scan_line_inline(
    lines: list[str],
    line_idx: int,
    pos: int,
    comment_line: int,
    strip_comments: bool,
) -> _LineScan:
    """Scan `lines[line_idx][pos:]` for escapes, code spans and HTML comments."""
    line = lines[line_idx]
    limit = len(line)
    parts: list[str] = []
    spans: list[CodeSpan] = []
    para_end = _paragraph_end(lines, line_idx)
    for _ in range(limit + 1):
        if pos >= limit:
            break
        if comment_line:
            end = line.find("-->", pos)
            if end < 0:
                return _LineScan("".join(parts), comment_line, None, spans)
            pos = end + 3
            comment_line = 0
            continue
        stop = _next_special(line, pos, strip_comments)
        parts.append(line[pos:stop])
        pos = stop
        if pos >= limit:
            break
        if line[pos] == "\\":
            step = 2 if pos + 1 < limit and line[pos + 1] in ASCII_PUNCTUATION else 1
            parts.append(line[pos : pos + step])
            pos += step
        elif line[pos] == "`":
            chunk, pos, span_end, span = _consume_backticks(
                lines, line_idx, pos, para_end
            )
            parts.append(chunk)
            if span is not None:
                spans.append(span)
            if span_end is not None:
                return _LineScan("".join(parts), 0, span_end, spans)
        else:
            pos += 4
            comment_line = line_idx + 1
    return _LineScan("".join(parts), comment_line, None, spans)


def _scan_document(
    lines: list[str], *, strip: bool
) -> tuple[list[str], list[CodeSpan], list[str]]:
    """Scan `lines` in one pass, collecting plain lines, code spans and syntax errors."""
    plain: list[str] = []
    spans: list[CodeSpan] = []
    open_char, open_len, open_line = "", 0, 0
    comment_line = 0
    span_end: tuple[int, int] | None = None
    for idx, line in enumerate(lines):
        if span_end is not None:
            if idx < span_end[0]:
                plain.append(line)
                continue
            start_col = span_end[1]
            span_end = None
        else:
            start_col = 0
        if open_char:
            if _close_fence_matches(line, open_char, open_len):
                open_char, open_len, open_line = "", 0, 0
            plain.append("")
            continue
        if start_col == 0 and not comment_line:
            opened = _fence_open(line)
            if opened is not None:
                open_char, open_len = opened
                open_line = idx + 1
                plain.append("")
                continue
        res = _scan_line_inline(lines, idx, start_col, comment_line, strip)
        plain.append(line[:start_col] + res.text)
        comment_line = res.comment_line
        span_end = res.span_end
        spans.extend(res.spans)
    if open_char:
        return plain, spans, [f"unclosed code fence opened on line {open_line}"]
    if comment_line:
        return plain, spans, [f"unterminated HTML comment at line {comment_line}"]
    return plain, spans, []


def strip_fences_and_comments(lines: list[str]) -> tuple[list[str], list[str]]:
    """Strip fenced code blocks and HTML comments in one pass, keeping line count."""
    plain, _, syntax_findings = _scan_document(lines, strip=True)
    return plain, syntax_findings


def scan_code_spans(text: str) -> list[tuple[int, str]]:
    """Return `(char_offset, content)` for each CommonMark code span in `text`."""
    lines = text.split("\n")
    offsets: list[int] = []
    running = 0
    for line in lines:
        offsets.append(running)
        running += len(line) + 1
    _, spans, _ = _scan_document(lines, strip=False)
    return [(offsets[sp.start_line] + sp.start_col, sp.content) for sp in spans]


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


def section_bounds(plain_lines: list[str], heading: str) -> tuple[int, int] | None:
    """Return `(start, end)` slice bounds under the first `## <heading>`."""
    start = -1
    for idx, line in enumerate(plain_lines):
        match = HEADING_RE.match(line)
        if match is None:
            continue
        if start >= 0:
            return start, idx
        if match.group(1).rstrip(" ") == heading:
            start = idx + 1
    return (start, len(plain_lines)) if start >= 0 else None


def section_lines(plain_lines: list[str], heading: str) -> list[str] | None:
    """Return lines under the first `## <heading>` up to the next `## ` line."""
    bounds = section_bounds(plain_lines, heading)
    return None if bounds is None else plain_lines[bounds[0] : bounds[1]]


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


def _line_indent(line: str) -> int:
    """Return the column of the first non-whitespace char after `expandtabs(4)`."""
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


def _collect_checklist_entries(
    raw_section: list[str], plain_section: list[str]
) -> list[tuple[str, str]]:
    """Collect `(mark, entry_text)` checklist items and their continuation lines."""
    entries: list[tuple[str, str]] = []
    mark = ""
    content_col = 0
    entry_lines: list[str] = []
    blanks = 0
    for raw, plain in zip(raw_section, plain_section, strict=True):
        if entry_lines and not raw.strip():
            blanks += 1
            continue
        item_match = CHECKLIST_LINE_RE.match(plain)
        if entry_lines and item_match is None:
            by_indent = _line_indent(raw) >= content_col
            by_lazy = (
                bool(plain.strip())
                and bool(entry_lines[-1].strip())
                and blanks == 0
                and not _starts_new_block(raw)
            )
            if by_indent or by_lazy:
                entry_lines.extend([""] * blanks)
                blanks = 0
                entry_lines.append(plain.lstrip())
                continue
        if entry_lines:
            entries.append((mark, "\n".join(entry_lines)))
            entry_lines = []
            blanks = 0
        if item_match is not None:
            mark = item_match.group(1)
            content_col = _line_indent(raw) + 2
            entry_lines = [item_match.group(2)]
    if entry_lines:
        entries.append((mark, "\n".join(entry_lines)))
    return entries


def group_checklist(
    raw_lines: list[str],
    plain_lines: list[str],
    items: tuple[ChecklistItem, ...],
) -> dict[str, list[tuple[str, str]]]:
    """Group body checklist entries `(mark, text)` under matching template stems."""
    if len(raw_lines) != len(plain_lines):
        raise ValueError("raw_lines and plain_lines must have equal length")
    bounds = section_bounds(plain_lines, CHECKLIST_HEADING)
    raw_section = [] if bounds is None else raw_lines[bounds[0] : bounds[1]]
    plain_section = [] if bounds is None else plain_lines[bounds[0] : bounds[1]]
    folded_pairs = [(item.stem, fold_ws(item.stem)) for item in items]
    grouped: dict[str, list[tuple[str, str]]] = {item.stem: [] for item in items}
    for mark, entry_text in _collect_checklist_entries(raw_section, plain_section):
        folded_entry = fold_ws(entry_text)
        for stem, folded_stem in folded_pairs:
            if _stem_matches(folded_entry, folded_stem):
                grouped[stem].append((mark, entry_text))
                break
    return grouped


def check_r3_checklist(
    raw_lines: list[str],
    plain_lines: list[str],
    items: tuple[ChecklistItem, ...],
) -> list[str]:
    """R3: every template checklist item exists and is ticked or `n/a: <reason>`."""
    grouped = group_checklist(raw_lines, plain_lines, items)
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
    """Return commit reference tokens in appearance order from checklist entry text."""
    positioned: list[tuple[int, str]] = []
    for match in HEX_TOKEN_RE.finditer(text):
        lowered = match.group(0).lower()
        if HEX_LETTERS.intersection(lowered):
            positioned.append((match.start(), lowered))
    for match in DIGIT_COMMIT_LABEL_RE.finditer(text):
        positioned.append((match.start(1), match.group(1)))
    for offset, inner in scan_code_spans(text):
        if DIGIT_COMMIT_TOKEN_RE.fullmatch(inner) is not None:
            positioned.append((offset, inner))
    positioned.sort(key=lambda pair: pair[0])
    return list(dict.fromkeys(tok for _, tok in positioned))


def check_r4_head(
    raw_lines: list[str],
    plain_lines: list[str],
    head: str,
    items: tuple[ChecklistItem, ...],
) -> list[str]:
    """R4: head-bound entries have no stale commit ref, and ticked ones name a head prefix."""
    grouped = group_checklist(raw_lines, plain_lines, items)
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
    findings.extend(check_r3_checklist(lines, plain, items))
    findings.extend(check_r4_head(lines, plain, head, items))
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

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
65536-byte UTF-8 and 2000-line bound, rejects empty bodies (R0), reads Markdown
blocks relative to their list and quote containers, hides fenced code and
`<!-- ... -->` HTML comments while honouring paragraph-scoped inline code spans
and absolute-URI autolinks, keeping line numbers and flagging unclosed fences,
unterminated comments or non-comment HTML blocks outside checklist entries,
refuses link reference definitions and raw HTML blocks in task items
and any unescaped inline `<` inside checklist entries outside code spans unless
it opens an allow-listed comment (body not starting with `>` or `->`, holding no
`--` and not ending with `-`; block comments carrying only spaces or tabs
after `-->`) or absolute-URI autolink or is not followed by an ASCII letter,
`/`, `?` or `!`, requires each template `## ` heading (indented zero to
three spaces) once in
order on visible lines (R1), requires non-blank prose under `## Description`
(R2), requires every checklist entry (including indented and lazy continuation
lines) derived from `- [ ] ` lines under `## Pre-Merge Verification Checklist`
in the template (matched by leading stem without extending a trailing word
character, case-folded after collapsing whitespace) to be ticked or marked
`n/a: <reason>` after the stem with no word between the stem or previous
punctuation and `n/a:` (R3), and checks every head-bound (`make verify-all`)
checklist entry for unescaped markup or alnum-joined code spans or autolinks
and for stale commit tokens while requiring every ticked entry to
name a 7-to-40 hex prefix (case-folded to lowercase, alphanumeric-bounded) of
the 40-hex head commit (R4). R5 reports each listed AI-typical word or phrase
at its starting body line, in source order. It reads the first Description
and the first Pre-Merge Verification Checklist up to the next top-level
`## ` heading recognised by R0 or the end of the body. It skips fenced and
indented code blocks, HTML comment blocks through the first `-->` on the
closing line, and matched checklist stems.
For a wrapped stem it masks all source on each stem line before the last and
stops at the stem's end on the final line.
The raw pass reads the remaining Markdown source, including the text after
that `-->` on the same line, code spans, link and image destinations, titles,
autolinks, raw inline HTML tags and inline comments. Three whole deletion
views of the same stem-masked source remove every `*`, `_` and `~`, every
character of Unicode category `Cf` (format) and a backslash directly before a
line feed, which CommonMark renders as a hard line break. One keeps
all inline comments, one removes the R0 comment ranges and line breaks inside
them, and one scans left to right for `<!-->`, `<!--->` or `<!--` through
the first later `-->`, regardless of surrounding markup. A fourth reading
takes each opener inside a local comment range and joins text since the
previous opener to the local view after the range ends, deleting the same
characters in both parts. In each part it counts a run of Unicode whitespace
as one character. It takes at most 24 characters on each side of the join.
A match that starts at the first character or ends at the last character of
such a window reads that neighbour from the source, because the cut leaves no
neighbour in the window.
Each view match must pass word boundaries on either the view or the source.
Every pass checks every occurrence of an entry, overlapping occurrences
included. R5 reports the same entry at the same source start once across all
passes.
Matches stay within a paragraph, heading or comment-block tail because R0
ends a paragraph at a blank source line and R5 reads each block separately.
Other backslashes stay literal. This scan can report wording a renderer hides
or splits with literal delimiters. For example, `deep\\n**\\ndive` produces
`deep dive` even though CommonMark renders the `**`. R5 also reports
`deep\\n~~<!-- a -->~~\\ndive` as `deep dive`, whether the tildes render in
CommonMark or form an empty strikethrough on GitHub.
In `A <!-- a piv<!-- b -->otal`, the fourth reading reports `pivotal` even
though the comment hides `piv`. A Markdown syntax refusal stops the check
before R5.
Until issue #38, R5 cannot join a listed word or phrase across other inline
syntax, including code-span backticks, link or image brackets and destinations,
autolinks, raw HTML tags and character references such as `&#111;` or `&amp;`.
Matches use Unicode case folding, which does not normalise compatibility
forms such as fullwidth letters, and R5 does not match letters from other
scripts that look like ASCII letters. ASCII letters and digits are word
characters. A touching run of underscores permits a boundary at a text edge
or when the character beyond the run is neither an ASCII letter nor a digit.
A run of Unicode whitespace can separate phrase words. Unicode whitespace is
`str.isspace()` of the Python that runs the check: every CommonMark 0.31.2
Unicode whitespace character plus U+000B, U+001C to U+001F, U+0085, U+2028 and
U+2029. The `Cf` set comes from the Unicode database of that Python. R5 reports
the following inputs although a renderer shows the characters: a phrase split
by one of those extra whitespace characters, a visible format character such as
U+0600 ARABIC NUMBER SIGN between two parts of a listed word, and a backslash
before a line feed inside a code span.
The listed contraction accepts straight and curly apostrophes, and listed
`!` marks are required. Entries ending in `!` have only a left boundary check,
so `Certainly!_id` is reported.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import string
import sys
import unicodedata
from bisect import bisect_right
from collections.abc import Iterator
from functools import cache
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
MAX_CONTAINER_DEPTH = 32
MAX_LINK_LABEL_CHARS = 999

HEAD_RE = re.compile(r"[0-9a-f]{40}")
HEADING_RE = re.compile(r"^ {0,3}## (.*)\Z")
ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}( |\Z)")
LIST_MARKER_RE = re.compile(r"([-*+]|[0-9]{1,9}[.)])(?= |\Z)")
SETEXT_RE = re.compile(r"(?:=+|-+) *\Z")
THEMATIC_BREAK_RE = re.compile(r"^ {0,3}([-*_])( *\1){2,} *\Z")
UNSUPPORTED_HTML_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?=[ />\t]|\Z)|<[!?]")
# HTML block openers that can interrupt an open paragraph: CommonMark 0.31.2
# section 4.6 types 1 and 3-6 (type 2 `<!--` is the `comment` leaf; type 7
# cannot interrupt a paragraph) unioned with GitHub cmark-gfm's
# `_scan_html_block_start` (`src/scanners.re`: `blocktagname` has `source` and
# lacks 0.31.2's `search`; `spacechar` also ends a name at a vertical tab or
# form feed; the Makefile runs re2c with `--case-insensitive`, so `<![cdata[`
# opens type 5) so neither renderer can start an HTML block that the checker
# reads as text.
PARAGRAPH_HTML_START_RE = re.compile(
    r"<(?:pre|script|style|textarea)(?=[ \t\x0b\f>]|\Z)"
    r"|<\?"
    r"|<![A-Za-z]"
    r"|<!\[CDATA\["
    r"|</?(?:"
    r"address|article|aside|base|basefont|blockquote|body|caption|center"
    r"|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption"
    r"|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr"
    r"|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol"
    r"|optgroup|option|p|param|search|section|source|summary|table|tbody"
    r"|td|tfoot|th|thead|title|tr|track|ul"
    r")(?=[ \t\x0b\f>]|/>|\Z)",
    re.IGNORECASE | re.ASCII,
)
# HTML block openers of CommonMark 0.31.2 section 4.6 type 7 with the single-line
# raw HTML tag grammar of section 6.6, unioned with GitHub cmark-gfm's
# `html_block_start_7` (`src/scanners.re`: `(opentag | closetag) spacechar*`,
# keeping horizontal `spacechar` `[ \t\x0b\f]`, spelled `\x0b` because CodeQL's
# Python regex model reads `\v` both as U+000B and as the letter `v`, and not
# excluding type-1 names).
# test_html_block_7_near_misses_at_body_limit in tests/test_pr_body_check.py
# checks that near misses at the maximum body size finish in under 0.25 seconds.
HTML_BLOCK_7_RE = re.compile(  # nosemgrep: regex_dos
    r"(?:"
    r"<[A-Za-z][A-Za-z0-9-]*"
    r"(?:[ \t\x0b\f]+[A-Za-z_:][A-Za-z0-9_.:-]*"
    r"(?:[ \t\x0b\f]*=[ \t\x0b\f]*(?:[^ \t\x0b\f\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*"
    r"[ \t\x0b\f]*/?>"
    r"|</[A-Za-z][A-Za-z0-9-]*[ \t\x0b\f]*>"
    r")[ \t\x0b\f]*\Z",
    re.ASCII,
)
# CommonMark 0.31.2 section 4.7 link reference definitions start only at the
# beginning of a paragraph (section 4.8 strips leading spaces on each joined
# line) and open with a section 6.3 link label of at most 999 characters inside
# the brackets followed directly by `:`. Single-line labels match
# `REFERENCE_DEFINITION_RE` (a fail-closed superset of section 6.3); labels
# still open at end of line continue across joined paragraph lines up to 999
# label characters.
REFERENCE_DEFINITION_RE = re.compile(r"\[(?:[^\]\\]|\\.)*\]:")
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)\Z")
FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*\Z")
TEMPLATE_ITEM_RE = re.compile(r"^\s*- \[ \](?:[ \t]([^\r\n]*))?\Z")
TASK_CONTENT_RE = re.compile(r"\[( |x|X)\][ \t]([^\r\n]+)\Z")
ASCII_PUNCTUATION = frozenset(string.punctuation)
ASCII_ALNUM = frozenset(string.ascii_letters + string.digits)
MARKUP_CHARS = frozenset("*~[&$")
URI_AUTOLINK_RE = re.compile(r"<[A-Za-z][A-Za-z0-9+.\-]{1,31}:[^\x00-\x20\x7f<>]*>")
DISALLOWED_ANGLE_NEXT = frozenset(string.ascii_letters + "/?!")
UNSUPPORTED_MARKUP_FINDING = (
    f"{VERIFY_ALL_KEY} line uses markup the checker does not read "
    "(emphasis, strikethrough, link, entity, math, or a code span or autolink "
    "joined to a letter or digit); escape it with \\ or separate it with a space"
)
ASCII_WORD_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
)
# Wikipedia's Signs of AI writing, revision 1389425302, sections “High density
# of AI vocabulary words” and “Collaborative communication”. Words with a
# common technical sense (key, robust, enhance, underscore, highlight, landscape,
# valuable, practical, prioritize, align with, Additionally) stay off the list.
AI_TYPICAL_WORDS = (
    "boasts", "bolstered", "crucial", "delve", "delves", "delved", "delving",
    "emphasizing", "enduring", "fostering", "garner", "garnered", "interplay",
    "intricate", "intricacies", "meticulous", "meticulously", "pivotal", "showcase",
    "showcases", "showcased", "showcasing", "tapestry", "testament", "vibrant",
    "dependable", "echoed", "foster", "fosters", "multifaceted", "quietly",
    "universally", "leverage", "leverages", "leveraging",
)
AI_TYPICAL_PHRASES = (
    "deep dive", "I hope this helps", "Of course!", "Certainly!",
    "You're absolutely right", "is there anything else", "let me know",
)
# Keep one character of boundary context beyond the longest collapsed entry (23).
R5_OPENER_WINDOW = max(map(len, AI_TYPICAL_WORDS + AI_TYPICAL_PHRASES)) + 1
# R5 reads one R0 paragraph, heading or comment-block tail at a time.
# R0 ends a paragraph only at a blank source line (spaces and tabs alone), so a
# whitespace run cannot cross one. Deletion within a paragraph can leave
# adjacent LFs. `\s` is Python's Unicode whitespace, `str.isspace()`: every
# CommonMark 0.31.2 Unicode whitespace character plus U+000B, U+001C to U+001F,
# U+0085, U+2028 and U+2029, which report fail-closed.
PHRASE_SEPARATOR = r"\s+"
# One predicate for whitespace in the collapse and join code, matching `\s`.
_r5_is_space = str.isspace
# Bound: 42 fixed entries, with one run of Unicode whitespace between words.
AI_TYPICAL_PATTERNS = tuple(
    (
        entry,
        re.compile(re.escape(entry.casefold())
                   .replace(r"\ ", PHRASE_SEPARATOR).replace(re.escape("'"), "['’]")),
    )
    for entry in AI_TYPICAL_WORDS + AI_TYPICAL_PHRASES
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


class _InlineToken(NamedTuple):
    """Visible bounds of a code span or absolute-URI autolink for R4."""

    open_line: int
    open_col: int
    close_line: int
    close_col: int


class _LineScan(NamedTuple):
    """Scan result with visible inline columns and removed comment ranges in source columns."""

    text: str
    comment_line: int
    span_end: tuple[int, int] | None
    spans: list[tuple[CodeSpan, int]]
    markup: list[int]
    tokens: list[_InlineToken]
    removed: list[tuple[int, int]]
    html: int = -1


class _Container(NamedTuple):
    """A quote (zero width) or the indentation a list item consumes."""

    width: int
    task: int | None = None


class _BlockLine(NamedTuple):
    """Block membership and source offset of one line's content."""

    kind: str
    offset: int = 0
    task: int | None = None
    root: bool = True
    joins_paragraph: bool = False


class _Document(NamedTuple):
    """Block layout, findings, visible inline records and source ranges removed as comments."""

    blocks: list[_BlockLine]
    plain: list[str]
    spans: dict[int, list[tuple[CodeSpan, int]]]
    markup: dict[int, list[int]]
    findings: list[str]
    refused: bool
    comment_lines: frozenset[int] = frozenset()
    task_html_lines: tuple[int, ...] = ()
    removed: dict[int, list[tuple[int, int]]] | None = None


class _ChecklistEntry(NamedTuple):
    """Checklist mark, visible text, inline records and each line's entry and source offsets."""

    mark: str
    text: str
    spans: list[tuple[int, str]]
    markup: list[int]
    line_starts: list[tuple[int, int, int]]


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


def _first_content(line: str, column: int) -> int:
    """Return the first column after ASCII spaces in the tab-expanded line."""
    for pos in range(column, len(line)):
        if line[pos] != " ":
            return pos
    return len(line)


def _raw_offset(raw: str, column: int) -> int:
    """Translate a tab-expanded content column to a source string offset."""
    if "\t" not in raw:
        return column
    width = 0
    for idx, ch in enumerate(raw):
        if width >= column:
            return idx
        width += 4 - width % 4 if ch == "\t" else 1
    return len(raw)


def _quote_content(line: str, marker: int) -> int:
    """Consume the quote marker and at most one column of its padding."""
    pos = marker + 1
    return pos + (line[pos : pos + 1] == " ")


def _list_item(
    line: str, column: int, marker: int, paragraph: bool, idx: int
) -> _Container | None:
    """Return the container for a list marker allowed at this paragraph boundary."""
    match = LIST_MARKER_RE.match(line, marker)
    if match is None:
        return None
    token = match.group()
    content = _first_content(line, match.end())
    bullet = token in ("-", "*", "+")
    if paragraph and (content == len(line) or (not bullet and int(token[:-1]) != 1)):
        return None
    spaces = content - match.end()
    padding = spaces if 1 <= spaces <= 4 and content < len(line) else 1
    task = None
    if token in ("-", "*") and spaces == 1 and TASK_CONTENT_RE.match(line, content):
        task = idx
    return _Container(match.end() + padding - column, task)


def _leaf_kind(line: str, column: int, paragraph: bool, maybe_lazy: bool) -> str:
    """Classify a leaf before trying to open a list item or quote."""
    first = _first_content(line, column)
    if first == len(line):
        return "blank"
    if first - column >= 4:
        return "paragraph" if maybe_lazy else "indented"
    relative = line[column:]
    if _fence_open(relative):
        return "fence"
    if ATX_HEADING_RE.match(relative):
        return "heading"
    if line.startswith("<!--", first):
        return "comment"
    if paragraph and SETEXT_RE.match(line, first):
        return "setext"
    if THEMATIC_BREAK_RE.match(relative):
        return "break"
    return "paragraph"


def _refuses_task_paragraph(
    line: str, column: int, first: int, joins: bool
) -> bool:
    """Return whether a task paragraph line starts a refused HTML block or link definition."""
    if first - column >= 4:
        return False
    if joins:
        return PARAGRAPH_HTML_START_RE.match(line, first) is not None
    return bool(
        UNSUPPORTED_HTML_RE.match(line, first)
        or REFERENCE_DEFINITION_RE.match(line, first)
    )


def _refuses_html_block(
    line: str, column: int, first: int, joins: bool
) -> bool:
    """Return whether a non-task paragraph line opens a non-comment HTML block."""
    if first - column >= 4:
        return False
    if joins:
        return PARAGRAPH_HTML_START_RE.match(line, first) is not None
    return bool(
        PARAGRAPH_HTML_START_RE.match(line, first)
        or HTML_BLOCK_7_RE.match(line, first)
    )


def _scan_label_segment(segment: str, count: int) -> tuple[int, bool]:
    """Scan `segment` inside an open `[` label; return `(next_count, refused)`.

    Returns `(-1, False)` when the label closes without `:` or exceeds 999
    characters, `(-1, True)` when an unescaped `]` within 999 characters is
    followed by `:`, and `(count, False)` when the label stays open at EOL.
    """
    pos = 0
    limit = len(segment)
    for _ in range(limit):
        if pos >= limit:
            break
        ch = segment[pos]
        if ch == "\\":
            step = 2 if pos + 1 < limit else 1
            pos += step
            count += step
        elif ch == "]":
            return -1, segment[pos + 1 : pos + 2] == ":"
        else:
            pos += 1
            count += 1
        if count > MAX_LINK_LABEL_CHARS:
            return -1, False
    return count, False


class _BlockReader:
    """Track open containers and leaves for the supported Markdown blocks."""

    def __init__(self) -> None:
        self.containers: list[_Container] = []
        self.empty_item = False
        self.kind = "blank"
        self.leaf_line = 0
        self.label_line = -1
        self.label_chars = 0
        self.refused_line = -1
        self.fence: tuple[str, int] | None = None
        self.findings: list[tuple[int, str]] = []

    def _matching_prefix(self, line: str) -> tuple[int, int]:
        """Return the depth and column reached by the existing containers."""
        column = 0
        for depth, container in enumerate(self.containers):
            first = _first_content(line, column)
            if container.width == 0:
                if first - column >= 4 or line[first : first + 1] != ">":
                    return depth, column
                column = _quote_content(line, first)
            elif first - column >= container.width:
                column += container.width
            elif first == len(line) and not (self.empty_item and depth == len(self.containers) - 1):
                column = first
            else:
                return depth, column
        return len(self.containers), column

    def _owner(self) -> int | None:
        """Return the innermost checklist item, including one above a quote or sublist."""
        return next((part.task for part in reversed(self.containers) if part.task is not None), None)

    def _open_blocks(
        self, line: str, column: int, matched: int, idx: int
    ) -> tuple[str, int, bool]:
        """Open containers and find the innermost leaf or a lazy paragraph line."""
        containers = self.containers[:matched]
        maybe_lazy = self.kind == "paragraph"
        paragraph = maybe_lazy and matched == len(self.containers)
        for _ in range(MAX_CONTAINER_DEPTH + 1):
            kind = _leaf_kind(line, column, paragraph, maybe_lazy)
            first = _first_content(line, column)
            if kind != "paragraph" or first - column >= 4:
                break
            if line[first] == ">":
                containers.append(_Container(0))
                column = _quote_content(line, first)
            else:
                item = _list_item(line, column, first, paragraph, idx)
                if item is None:
                    break
                containers.append(item)
                column = min(column + item.width, len(line))
            if len(containers) > MAX_CONTAINER_DEPTH:
                return "overflow", 0, False
            paragraph = maybe_lazy = False
        joins = maybe_lazy and kind == "paragraph"
        if not joins:
            self.empty_item = kind == "blank" and len(containers) > matched and containers[-1].width > 0
            self.containers = containers
        return kind, column, joins

    def finish_leaf(self) -> None:
        """Report an explicit delimiter missing at the end of a leaf."""
        idx = self.leaf_line
        if self.fence:
            self.findings.append((idx, f"unclosed code fence opened on line {idx + 1}"))
            self.fence = None
        if self.kind == "comment":
            self.findings.append((idx, f"unterminated HTML comment at line {idx + 1}"))
            self.kind = "blank"

    def _continue_leaf(self, line: str, column: int) -> str | None:
        """Continue an open literal block before interpreting any new markers."""
        relative = line[column:]
        if self.fence:
            if _close_fence_matches(relative, *self.fence):
                self.fence = None
                self.kind = "blank"
            return "fence"
        if self.kind == "comment":
            if "-->" in relative:
                self.kind = "blank"
            return "comment"
        if self.kind == "indented" and (relative.startswith("    ") or not relative.strip(" ")):
            return "indented"
        return None

    def _start_leaf(self, kind: str, line: str, column: int, idx: int) -> None:
        """Remember the leaf for continuation."""
        self.kind = kind
        self.leaf_line = idx
        if kind == "fence":
            self.fence = _fence_open(line[column:])
        if kind == "comment" and "-->" in line[column:]:
            self.kind = "blank"

    def _step_task_label(
        self, raw: str, offset: int, idx: int, indent: int, joins: bool
    ) -> bool:
        """Track a multi-line `[label]:` at the start of a task paragraph."""
        if not joins:
            if indent < 4 and raw[offset : offset + 1] == "[":
                count, _ = _scan_label_segment(raw[offset + 1 :], 0)
                if count >= 0:
                    self.label_line = idx
                    self.label_chars = count
            return False
        if self.label_line < 0:
            return False
        if self.label_chars + 1 > MAX_LINK_LABEL_CHARS:
            self.label_line = -1
            return False
        count, refused = _scan_label_segment(raw[offset:], self.label_chars + 1)
        if refused:
            self.refused_line = self.label_line
            self.label_line = -1
            return True
        if count < 0:
            self.label_line = -1
        else:
            self.label_chars = count
        return False

    def _check_paragraph(
        self, raw: str, line: str, column: int, first: int, idx: int, joins: bool
    ) -> str:
        """Return `'html'`, `'unsupported'` or `'paragraph'` for a paragraph line."""
        if self._owner() is None:
            return "html" if _refuses_html_block(line, column, first, joins) else "paragraph"
        if _refuses_task_paragraph(line, column, first, joins):
            self.label_line = -1
            self.refused_line = idx
            return "unsupported"
        offset = _raw_offset(raw, first)
        if self._step_task_label(raw, offset, idx, first - column, joins):
            return "unsupported"
        return "paragraph"

    def read(self, raw: str, idx: int) -> _BlockLine:
        """Read a line relative to the deepest container that still matches."""
        line = raw.expandtabs(4)
        matched, column = self._matching_prefix(line)
        if matched == len(self.containers):
            continued = self._continue_leaf(line, column)
            if continued:
                offset = _raw_offset(raw, _first_content(line, column))
                return _BlockLine(continued, offset, self._owner(), not self.containers)
        self.finish_leaf()
        kind, column, joins = self._open_blocks(line, column, matched, idx)
        self._start_leaf(kind, line, column, idx)
        if not joins:
            self.label_line = -1
        first = _first_content(line, column)
        task = self._owner()
        if kind == "paragraph":
            kind = self._check_paragraph(raw, line, column, first, idx, joins)
        if kind == "heading":
            marker = ATX_HEADING_RE.match(line[column:])
            if marker:
                first = _first_content(line, column + marker.end())
        return _BlockLine(kind, _raw_offset(raw, first), task, not self.containers, joins)


def _checklist_syntax_finding(idx: int) -> str:
    """Return the unsupported checklist syntax message for 0-based line `idx`."""
    return (
        f"unsupported checklist syntax at line {idx + 1}; "
        "use Markdown prose or a fenced block"
    )


def _read_blocks(lines: list[str]) -> tuple[list[_BlockLine], list[tuple[int, str]], bool]:
    """Read block structure once, refusing documents that exceed the stack bound."""
    reader = _BlockReader()
    blocks: list[_BlockLine] = []
    for idx, line in enumerate(lines):
        block = reader.read(line, idx)
        if block.kind == "overflow":
            reader.findings.append((
                idx, f"Markdown syntax exceeds {MAX_CONTAINER_DEPTH} containers at line {idx + 1}; reduce nesting",
            ))
            return blocks, reader.findings, True
        if block.kind == "unsupported":
            target = reader.refused_line if reader.refused_line >= 0 else idx
            reader.findings.append((target, _checklist_syntax_finding(target)))
            return blocks, reader.findings, True
        if block.kind == "html":
            reader.findings.append((
                idx,
                f"unsupported HTML block at line {idx + 1}; use Markdown or an HTML comment",
            ))
            return blocks, reader.findings, True
        blocks.append(block)
    reader.finish_leaf()
    return blocks, reader.findings, False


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


def _next_special(line: str, pos: int) -> int:
    """Return the next index in `line[pos:]` of `\\`, `` ` `` or `<`, else `len(line)`."""
    candidates = [idx for ch in ("\\", "`", "<") if (idx := line.find(ch, pos)) >= 0]
    return min(candidates, default=len(line))


def _consume_angle(
    line: str, pos: int, strip_comments: bool
) -> tuple[str, int, bool, bool]:
    """Classify `<` at `line[pos]` against the checklist inline allow-list."""
    if strip_comments and line.startswith("<!--", pos):
        return "", pos + 4, True, line.startswith((">", "->"), pos + 4)
    match = URI_AUTOLINK_RE.match(line, pos)
    if match is not None:
        return match.group(0), match.end(), False, False
    if line[pos + 1 : pos + 2] not in DISALLOWED_ANGLE_NEXT:
        return "<", pos + 1, False, False
    return "<", pos + 1, False, True


def _close_inline_comment(
    line: str, pos: int, comment_line: int
) -> tuple[int, int, bool]:
    """Advance past `-->` when inside an inline comment and check its body segment."""
    if not comment_line:
        return pos, 0, False
    end = line.find("-->", pos)
    if end < 0:
        return len(line), comment_line, "--" in line[pos:]
    body = line[pos:end]
    return end + 3, 0, "--" in body or body.endswith("-")


def _first_col(current: int, col: int, flagged: bool) -> int:
    """Keep the earliest flagged column on a line, or `-1` when none fired."""
    return col if flagged and current < 0 else current


def _is_joined_token(text: str, start: int, end: int) -> bool:
    """Return whether `text[start:end]` touches an ASCII letter or digit in `text`."""
    before = start > 0 and text[start - 1] in ASCII_ALNUM
    after = text[end : end + 1] in ASCII_ALNUM
    return before or after


def _record_span(
    span: CodeSpan | None,
    line_idx: int,
    chunk_len: int,
    visible: int,
    spans: list[tuple[CodeSpan, int]],
    tokens: list[_InlineToken],
) -> None:
    """Record a matched code span and its visible delimiter bounds."""
    if span is None:
        return
    spans.append((span, visible))
    close_col = visible + chunk_len if span.end_line == line_idx else span.end_col
    tokens.append(_InlineToken(line_idx, visible, span.end_line, close_col))


def _record_autolink(
    chunk: str, line_idx: int, visible: int, tokens: list[_InlineToken]
) -> None:
    """Record visible delimiter bounds for an accepted autolink `chunk`."""
    if len(chunk) > 1:
        tokens.append(_InlineToken(line_idx, visible, line_idx, visible + len(chunk)))


def _plain_markup_cols(segment: str, base_col: int) -> list[int]:
    """Return visible columns of unescaped markup characters in `segment`."""
    return [base_col + idx for idx, ch in enumerate(segment) if ch in MARKUP_CHARS]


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
    para_end: int,
    check_open_comment: bool = False,
) -> _LineScan:
    """Scan from `pos`, recording visible tokens and source ranges removed as comments."""
    line = lines[line_idx]
    limit = len(line)
    parts: list[str] = []
    spans: list[tuple[CodeSpan, int]] = []
    markup: list[int] = []
    tokens: list[_InlineToken] = []
    removed: list[tuple[int, int]] = []
    visible = 0
    html = -1
    check_body = check_open_comment
    # At most len(line) consumed characters plus the end-of-line step.
    for _ in range(limit + 1):
        old_pos = pos
        pos, comment_line, bad_comment = _close_inline_comment(line, pos, comment_line)
        if pos > old_pos:
            removed.append((old_pos, pos))
        html = _first_col(html, old_pos, check_body and bad_comment)
        stop = _next_special(line, pos)
        segment = line[pos:stop]
        markup.extend(_plain_markup_cols(segment, visible))
        parts.append(segment)
        visible += stop - pos
        pos = stop
        if pos >= limit:
            break
        if line[pos] == "\\":
            step = 1 + (line[pos + 1 : pos + 2] in ASCII_PUNCTUATION)
            parts.append(line[pos : pos + step])
            pos += step
            visible += step
        elif line[pos] == "`":
            chunk, pos, span_end, span = _consume_backticks(lines, line_idx, pos, para_end)
            parts.append(chunk)
            _record_span(span, line_idx, len(chunk), visible, spans, tokens)
            visible += len(chunk)
            if span_end is not None:
                return _LineScan("".join(parts), 0, span_end, spans, markup, tokens, removed, html)
        else:
            chunk, pos, opened, refused = _consume_angle(line, pos, strip_comments)
            html = _first_col(html, stop, refused)
            if opened:
                removed.append((stop, pos))
                comment_line = line_idx + 1
                check_body = True
            _record_autolink(chunk, line_idx, visible, tokens)
            parts.append(chunk)
            visible += len(chunk)
    return _LineScan("".join(parts), comment_line, None, spans, markup, tokens, removed, html)


def _paragraph_ends(blocks: list[_BlockLine]) -> list[int]:
    """Map each line to the last line available to its inline scanner."""
    ends = list(range(len(blocks)))
    for idx in range(len(blocks) - 1, 0, -1):
        if blocks[idx].joins_paragraph:
            ends[idx - 1] = ends[idx]
    return ends


def _after_html_comment(line: str, offset: int) -> tuple[str, bool]:
    """Keep the text after a comment block and detect a trailing unclosed opener."""
    end = line.find("-->", offset)
    if end < 0:
        return "", False
    chunks = [line[:offset]]
    for _ in range(len(line)):
        start = line.find("<!--", end + 3)
        if start < 0:
            chunks.append(line[end + 3:])
            break
        chunks.append(line[end + 3:start])
        closer = line.find("-->", start + 4)
        if closer < 0:
            return "".join(chunks), True
        end = closer
    return "".join(chunks), False


def _literal_tail(
    block: _BlockLine, line: str, idx: int, findings: list[tuple[int, str]]
) -> str:
    """Expose the visible text of non-inline leaves without interpreting Markdown."""
    if block.kind == "comment":
        text, unclosed = _after_html_comment(line, block.offset)
        if unclosed:
            findings.append((idx, f"unterminated HTML comment at line {idx + 1}"))
        return text
    if block.kind == "indented" and block.task is None:
        return line
    return ""


def _merge_findings(
    findings: list[tuple[int, str]],
    block_findings: list[tuple[int, str]],
    inside_inline_comment: set[int],
    comment_line: int,
) -> list[str]:
    """Combine inline and non-masked block findings in source line order."""
    if comment_line:
        findings.append((comment_line - 1, f"unterminated HTML comment at line {comment_line}"))
    findings.extend(fault for fault in block_findings if fault[0] not in inside_inline_comment)
    return [message for _, message in sorted(findings)]


def _bad_block_comment_line(line: str, offset: int, opening: bool) -> bool:
    """Return whether a task-owned HTML comment block line violates the allow-list."""
    start = offset + 4 if opening else offset
    if opening and line.startswith((">", "->"), start):
        return True
    end = line.find("-->", start)
    if end < 0:
        return "--" in line[start:]
    body = line[start:end]
    return "--" in body or body.endswith("-") or bool(line[end + 3 :].strip(" \t"))


def _step_block_comment(
    block: _BlockLine, line: str, open_comment: bool, strip: bool
) -> tuple[bool, bool]:
    """Track block-comment open state and report task-owned allow-list violations."""
    if block.kind != "comment":
        return False, False
    opening = not open_comment
    next_open = "-->" not in line[block.offset :]
    refused = (
        strip
        and block.task is not None
        and _bad_block_comment_line(line, block.offset, opening)
    )
    return next_open, refused


def _refuse_checklist_syntax(
    blocks: list[_BlockLine], line_count: int, idx: int
) -> _Document:
    """Return a refused `_Document` for unsupported checklist syntax at 0-based `idx`."""
    return _Document(
        blocks, [""] * line_count, {}, {}, [_checklist_syntax_finding(idx)], True
    )


def _inline_comment_in_task_para(
    comment_line: int, idx: int, blocks: list[_BlockLine], ends: list[int]
) -> bool:
    """Return whether `comment_line` opened in a task paragraph that still spans `idx`."""
    return bool(
        comment_line
        and blocks[comment_line - 1].task is not None
        and idx <= ends[comment_line - 1]
    )


def _inline_comment_escaped_para(
    comment_line: int, next_comment_line: int, idx: int, ends: list[int]
) -> bool:
    """Return whether an inline comment opened at `comment_line` closed past its paragraph."""
    return bool(comment_line and not next_comment_line and idx > ends[comment_line - 1])


def _shift_token(tok: _InlineToken, start_col: int) -> _InlineToken:
    """Shift a token's columns on its opening line by `start_col`."""
    close_col = (
        start_col + tok.close_col if tok.close_line == tok.open_line else tok.close_col
    )
    return _InlineToken(tok.open_line, start_col + tok.open_col, tok.close_line, close_col)


def _paragraph_slice(
    plain: list[str],
    blocks: list[_BlockLine],
    inside_inline_comment: set[int] | frozenset[int],
    start: int,
    end: int,
) -> tuple[str, dict[int, int]]:
    """Join lines without block prefixes or breaks on the supplied comment continuations."""
    parts: list[str] = []
    bases: dict[int, int] = {}
    offset = 0
    # At most MAX_BODY_LINES body lines, or the template's bounded line count.
    for idx in range(start, end + 1):
        if idx > start and idx not in inside_inline_comment:
            parts.append("\n")
            offset += 1
        bases[idx] = offset
        segment = plain[idx][blocks[idx].offset :]
        parts.append(segment)
        offset += len(segment)
    return "".join(parts), bases


def _flag_token(
    tok: _InlineToken,
    text: str,
    bases: dict[int, int],
    markup: dict[int, list[int]],
) -> None:
    """Append the visible column of `tok` when joined on open or close in `text`."""
    open_pos = bases[tok.open_line] + tok.open_col
    close_pos = bases[tok.close_line] + tok.close_col
    if tok.open_line == tok.close_line:
        if _is_joined_token(text, open_pos, close_pos):
            markup[tok.open_line].append(tok.open_col)
        return
    if open_pos > 0 and text[open_pos - 1] in ASCII_ALNUM:
        markup[tok.open_line].append(tok.open_col)
    if text[close_pos : close_pos + 1] in ASCII_ALNUM:
        markup.setdefault(tok.close_line, []).append(tok.close_col)


def _record_joined_tokens(
    plain: list[str],
    blocks: list[_BlockLine],
    ends: list[int],
    inside_inline_comment: set[int],
    tokens: dict[int, list[_InlineToken]],
    markup: dict[int, list[int]],
) -> None:
    """Flag code spans and autolinks joined to letters or digits after stripping comments."""
    # At most len(blocks) paragraph starts.
    for start, block in enumerate(blocks):
        if block.joins_paragraph:
            continue
        end = ends[start]
        # Bound by the paragraph's line and code-span and autolink counts.
        para_tokens = [
            tok for idx in range(start, end + 1) for tok in tokens.get(idx, ())
        ]
        if not para_tokens:
            continue
        text, bases = _paragraph_slice(plain, blocks, inside_inline_comment, start, end)
        # At most len(para_tokens) code spans and URI autolinks.
        for tok in para_tokens:
            _flag_token(tok, text, bases, markup)
        # At most end - start + 1 paragraph lines.
        for idx in range(start, end + 1):
            if idx in markup:
                markup[idx].sort()


def _store_line_scan(
    idx: int,
    start_col: int,
    res: _LineScan,
    spans: dict[int, list[tuple[CodeSpan, int]]],
    markup: dict[int, list[int]],
    tokens: dict[int, list[_InlineToken]],
) -> None:
    """Store shifted inline spans, plain markup columns and delimiter tokens for `idx`."""
    spans[idx] = [(span, start_col + col) for span, col in res.spans]
    markup[idx] = [start_col + col for col in res.markup]
    tokens[idx] = [_shift_token(tok, start_col) for tok in res.tokens]


def _line_prefix(line: str, offset: int, start_col: int, comment_line: int) -> str:
    """Return the preserved prefix before `res.text` on an inline-scanned line."""
    return " " * offset if comment_line else line[: offset + start_col]


def _is_task_html(strip: bool, block: _BlockLine, html: int) -> bool:
    """Return whether `block` refuses inline HTML or a disallowed comment body."""
    return strip and block.task is not None and html >= 0


def _scan_visible(
    lines: list[str],
    inline: list[str],
    blocks: list[_BlockLine],
    block_findings: list[tuple[int, str]],
    strip: bool,
) -> _Document:
    """Project visible text and markup, retaining removed comment ranges for source offsets."""
    ends = _paragraph_ends(blocks)
    plain: list[str] = []
    spans: dict[int, list[tuple[CodeSpan, int]]] = {}
    markup: dict[int, list[int]] = {}
    tokens: dict[int, list[_InlineToken]] = {}
    removed: dict[int, list[tuple[int, int]]] = {}
    findings: list[tuple[int, str]] = []
    task_html: list[int] = []
    inside_inline_comment: set[int] = set()
    comment_line = 0
    block_comment = False
    span_end: tuple[int, int] | None = None
    # Read each of the len(blocks) source lines at most once here.
    for idx, block in enumerate(blocks):
        line = lines[idx]
        if comment_line:
            inside_inline_comment.add(idx)
        elif block.kind not in ("paragraph", "heading"):
            block_comment, refused = _step_block_comment(block, line, block_comment, strip)
            if refused:
                return _refuse_checklist_syntax(blocks, len(lines), idx)
            plain.append(_literal_tail(block, line, idx, findings))
            continue
        block_comment = False
        start_col = 0
        if span_end is not None:
            if idx < span_end[0]:
                plain.append(line)
                continue
            start_col = span_end[1]
            span_end = None
        check_open = _inline_comment_in_task_para(comment_line, idx, blocks, ends)
        res = _scan_line_inline(
            inline, idx, start_col, comment_line, strip, ends[idx], check_open
        )
        if _is_task_html(strip, block, res.html):
            task_html.append(idx)
        plain.append(_line_prefix(line, block.offset, start_col, comment_line) + res.text)
        if _inline_comment_escaped_para(comment_line, res.comment_line, idx, ends):
            findings.append((comment_line - 1, f"unterminated HTML comment at line {comment_line}"))
        comment_line = res.comment_line
        span_end = res.span_end
        if res.removed:
            removed[idx] = res.removed
        _store_line_scan(idx, start_col, res, spans, markup, tokens)
    _record_joined_tokens(plain, blocks, ends, inside_inline_comment, tokens, markup)
    merged = _merge_findings(findings, block_findings, inside_inline_comment, comment_line)
    return _Document(
        blocks, plain, spans, markup, merged, False,
        frozenset(inside_inline_comment), tuple(task_html), removed,
    )


def _scan_document(lines: list[str], *, strip: bool) -> _Document:
    """Read block structure once and use it to project visible Markdown."""
    blocks, block_findings, refused = _read_blocks(lines)
    if refused:
        findings = [message for _, message in block_findings]
        return _Document(blocks, [""] * len(lines), {}, {}, findings, True)
    inline = [line[block.offset:] for line, block in zip(lines, blocks, strict=True)]
    return _scan_visible(lines, inline, blocks, block_findings, strip)


def strip_fences_and_comments(lines: list[str]) -> tuple[list[str], list[str]]:
    """Strip code and comments while preserving line positions."""
    document = _scan_document(lines, strip=True)
    return document.plain, document.findings


def scan_code_spans(text: str) -> list[tuple[int, str]]:
    """Return `(char_offset, content)` for each CommonMark code span in `text`."""
    lines = text.split("\n")
    offsets: list[int] = []
    running = 0
    for line in lines:
        offsets.append(running)
        running += len(line) + 1
    document = _scan_document(lines, strip=False)
    return [
        (offsets[idx] + document.blocks[idx].offset + span.start_col, span.content)
        for idx, spans in document.spans.items() for span, _ in spans
    ]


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


def _section_view(document: _Document) -> list[str]:
    """Keep only top-level ATX headings as candidates for section boundaries."""
    return [
        "" if HEADING_RE.match(line) and (not block.root or block.kind != "heading") else line
        for line, block in zip(document.plain, document.blocks, strict=True)
    ]


def _checklist_view(lines: list[str], blocks: list[_BlockLine]) -> list[str]:
    """Keep only paragraph-starting and heading lines when reading template items."""
    return [
        line
        if block.kind in ("paragraph", "heading") and not block.joins_paragraph
        else ""
        for line, block in zip(lines, blocks, strict=True)
    ]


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
    document = _scan_document(lines, strip=True)
    if document.findings:
        raise InputError(f"{path}: {document.findings[0]}")
    plain = _section_view(document)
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
    checklist = section_lines(_checklist_view(plain, document.blocks), CHECKLIST_HEADING) or []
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


def _description_text(document: _Document, idx: int) -> str:
    """Return visible Description text after its block markers."""
    block = document.blocks[idx]
    if block.kind in ("blank", "break", "setext"):
        return ""
    text = document.plain[idx][block.offset:].rstrip(" \t")
    if block.kind == "heading":
        without_hashes = text.rstrip("#")
        if not without_hashes or without_hashes.endswith((" ", "\t")):
            return without_hashes
    return text


def check_r2_description(document: _Document, section: tuple[int, int] | None) -> list[str]:
    """R2: Description holds text beyond its Markdown block markers."""
    if section is None:
        return []
    if not any(_description_text(document, idx).strip() for idx in range(*section)):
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
    # At most len(text) characters in the R0-bounded entry.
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


class _EntryLine(NamedTuple):
    """Visible text and inline records with the source line and its skipped task marker."""

    text: str
    spans: list[tuple[int, str]]
    markup: list[int]
    in_comment: bool
    number: int
    skip: int


def _entry_line(document: _Document, idx: int, skip: int) -> _EntryLine:
    """Project one checklist line with offsets relative to its visible text."""
    block = document.blocks[idx]
    visible = document.plain[idx][block.offset + skip :]
    # Bound by the code spans and markup columns recorded on this line.
    spans = [
        (col - skip, span.content)
        for span, col in document.spans.get(idx, ())
        if col >= skip
    ]
    markup = [col - skip for col in document.markup.get(idx, ()) if col >= skip]
    return _EntryLine(visible, spans, markup, idx in document.comment_lines, idx, skip)


def _join_entry(mark: str, lines: list[_EntryLine]) -> _ChecklistEntry:
    """Join visible entry lines, preserving their source locations and rebasing inline records."""
    offset = 0
    parts: list[str] = []
    spans: list[tuple[int, str]] = []
    markup: list[int] = []
    line_starts: list[tuple[int, int, int]] = []
    # At most MAX_BODY_LINES lines in the entry, each with its recorded inline spans and markup.
    for idx, line in enumerate(lines):
        if idx:
            sep = "" if line.in_comment else "\n"
            parts.append(sep)
            offset += len(sep)
        line_starts.append((offset, line.number, line.skip))
        parts.append(line.text)
        spans.extend((offset + col, content) for col, content in line.spans)
        markup.extend(offset + col for col in line.markup)
        offset += len(line.text)
    return _ChecklistEntry(mark, "".join(parts), spans, markup, line_starts)


def _collect_checklist_entries(
    document: _Document, section: tuple[int, int]
) -> list[_ChecklistEntry]:
    """Collect visible text by task container, blanking code within each entry."""
    entries: dict[int, tuple[str, list[_EntryLine]]] = {}
    for idx in range(*section):
        block = document.blocks[idx]
        task = block.task
        if task is None:
            continue
        skip = 0
        if task == idx:
            match = TASK_CONTENT_RE.match(document.plain[idx], block.offset)
            if match:
                entries[task] = (match.group(1), [])
                skip = match.start(2) - block.offset
        if task in entries:
            entries[task][1].append(_entry_line(document, idx, skip))
    return [_join_entry(mark, lines) for mark, lines in entries.values()]


def group_checklist(
    document: _Document,
    section: tuple[int, int] | None,
    items: tuple[ChecklistItem, ...],
) -> dict[str, list[_ChecklistEntry]]:
    """Group entries under matching template stems."""
    folded_pairs = [(item.stem, fold_ws(item.stem)) for item in items]
    grouped: dict[str, list[_ChecklistEntry]] = {item.stem: [] for item in items}
    if section is None:
        return grouped
    for entry in _collect_checklist_entries(document, section):
        folded_entry = fold_ws(entry.text)
        for stem, folded_stem in folded_pairs:
            if _stem_matches(folded_entry, folded_stem):
                grouped[stem].append(entry)
                break
    return grouped


def check_r3_checklist(
    grouped: dict[str, list[_ChecklistEntry]],
    items: tuple[ChecklistItem, ...],
) -> list[str]:
    """R3: every template checklist item exists and is ticked or `n/a: <reason>`."""
    findings: list[str] = []
    for item in items:
        entries = grouped[item.stem]
        if not entries:
            findings.append(f"checklist item {item.stem} is missing")
            continue
        folded_stem = fold_ws(item.stem)
        for entry in entries:
            tail = _after_stem(entry.text, folded_stem)
            accepted = entry.mark in ("x", "X") or bool(NA_REASON_RE.search(tail))
            if not accepted:
                findings.append(
                    f"checklist item {item.stem} is not ticked; tick it or state n/a: <reason>"
                )
    return findings


def commit_tokens(text: str) -> list[str]:
    """Return commit reference tokens in appearance order from checklist entry text."""
    return _commit_tokens(text, scan_code_spans(text))


def _commit_tokens(text: str, spans: list[tuple[int, str]]) -> list[str]:
    """Find tokens using code spans from the original Markdown block scopes."""
    positioned: list[tuple[int, str]] = []
    for match in HEX_TOKEN_RE.finditer(text):
        lowered = match.group(0).lower()
        if HEX_LETTERS.intersection(lowered):
            positioned.append((match.start(), lowered))
    for match in DIGIT_COMMIT_LABEL_RE.finditer(text):
        positioned.append((match.start(1), match.group(1)))
    for offset, inner in spans:
        if DIGIT_COMMIT_TOKEN_RE.fullmatch(inner) is not None:
            positioned.append((offset, inner))
    positioned.sort(key=lambda pair: pair[0])
    return list(dict.fromkeys(tok for _, tok in positioned))


def check_r4_head(
    grouped: dict[str, list[_ChecklistEntry]],
    head: str,
    items: tuple[ChecklistItem, ...],
) -> list[str]:
    """R4: head-bound entries avoid unsupported markup and stale refs, and ticked ones name head."""
    findings: list[str] = []
    for item in items:
        if not item.head_bound:
            continue
        for entry in grouped[item.stem]:
            if entry.markup:
                findings.append(UNSUPPORTED_MARKUP_FINDING)
                continue
            tokens = _commit_tokens(entry.text, entry.spans)
            has_head = any(head.startswith(tok) for tok in tokens)
            stale = [tok for tok in tokens if not head.startswith(tok)]
            for tok in stale:
                findings.append(
                    f"{VERIFY_ALL_KEY} line names {tok}, but the head is {head[:12]}; "
                    "re-run and restate it for the head"
                )
            if entry.mark in ("x", "X") and not has_head and not stale:
                findings.append(
                    f"{VERIFY_ALL_KEY} line names no commit; state the head commit "
                    f'the run used (e.g. "rc 0 at {head[:7]}")'
                )
    return findings


def _first_section_task_html(
    task_html_lines: tuple[int, ...], section: tuple[int, int] | None
) -> int | None:
    """Return the first 0-based `task_html_lines` index within `section`, else `None`."""
    if section is None:
        return None
    start, end = section
    return next((idx for idx in task_html_lines if start <= idx < end), None)


def _mask_prose(text: str, hidden: list[tuple[int, int]]) -> str:
    """Mask matched template stems while preserving source offsets."""
    parts: list[str] = []
    cursor = 0
    # At most len(hidden) stem ranges.
    for start, end in sorted(hidden):
        if end <= cursor:
            continue
        start = max(start, cursor)
        parts.extend((text[cursor:start], "\0" * (end - start)))
        cursor = end
    return "".join(parts) + text[cursor:]


def _source_column(visible_end: int, removed: list[tuple[int, int]]) -> int:
    """Translate a visible end column to source, excluding comments after that column."""
    # At most len(removed) nonoverlapping ranges on the source line.
    for start, end in removed:
        if start >= visible_end:
            break
        visible_end += end - start
    return visible_end


def _entry_stem_columns(
    lines: list[str], document: _Document, entry: _ChecklistEntry, folded_stem: str
) -> dict[int, int]:
    """Return original end columns, relative to block content, for a matched stem's lines."""
    end = len(entry.text) - len(_after_stem(entry.text, folded_stem))
    removed = document.removed or {}
    columns: dict[int, int] = {}
    # At most len(entry.line_starts) body lines in this matched entry.
    for pos, (offset, idx, skip) in enumerate(entry.line_starts):
        if offset >= end:
            break
        block_offset = document.blocks[idx].offset
        if pos + 1 < len(entry.line_starts) and entry.line_starts[pos + 1][0] < end:
            columns[idx] = len(lines[idx]) - block_offset
            continue
        visible = len(document.plain[idx]) - block_offset
        columns[idx] = _source_column(min(visible, skip + end - offset), removed.get(idx, []))
    return columns


def _checklist_stem_columns(
    lines: list[str], document: _Document, grouped: dict[str, list[_ChecklistEntry]]
) -> dict[int, int]:
    """Locate only the leading template stems accepted by the checklist matcher."""
    columns: dict[int, int] = {}
    # Bound by the template's item count and the body's task count.
    for stem, entries in grouped.items():
        folded_stem = fold_ws(stem)
        # At most len(entries) task entries matched to this stem.
        for entry in entries:
            columns.update(_entry_stem_columns(lines, document, entry, folded_stem))
    return columns


def _casefold_offsets(text: str) -> dict[int, int]:
    """Map folded character boundaries to source offsets so ASCII boundaries use source text."""
    offset = 0
    offsets = {0: 0}
    # At most len(text) characters of the R0-bounded paragraph.
    for index, char in enumerate(text, 1):
        offset += len(char.casefold())
        offsets[offset] = index
    return offsets


def _r5_word_neighbor(text: str, index: int, step: int) -> bool:
    """Check for an adjacent ASCII letter or digit, looking past any touching underscores."""
    stop = len(text) if step == 1 else -1
    # At most len(text) characters, stopping just beyond the adjacent underscore run.
    for pos in range(index, stop, step):
        if text[pos] != "_":
            return text[pos] in ASCII_ALNUM
    return False


def _r5_boundaries(text: str, start: int, end: int, entry: str) -> bool:
    """Apply word boundaries, waiving the right boundary for entries ending in punctuation."""
    return not _r5_word_neighbor(text, start - 1, -1) and (
        entry[-1] not in ASCII_ALNUM or not _r5_word_neighbor(text, end, 1)
    )


def _r5_candidates(text: str) -> Iterator[tuple[int, int, str]]:
    """Yield listed entries at offsets before case-folding, for boundary checks by the caller."""
    folded = text.casefold()
    offsets = None if text.isascii() else _casefold_offsets(text)
    # At most 42 listed entries.
    for entry, pattern in AI_TYPICAL_PATTERNS:
        cursor = 0
        # Bound: at most len(folded) + 1 searches per pattern; each resumes one character
        # past the previous match start, so overlapping matches of one entry are all found.
        for _ in range(len(folded) + 1):
            match = pattern.search(folded, cursor)
            if match is None:
                break
            start, end = match.span()
            cursor = start + 1
            if offsets is not None:
                start, end = offsets.get(start, -1), offsets.get(end, -1)
                if start < 0 or end < 0:
                    continue
            yield start, end, entry


def _r5_local_comments(text: str) -> list[tuple[int, int]]:
    """Locate inline comment forms without interpreting any surrounding Markdown."""
    ranges: list[tuple[int, int]] = []
    cursor = 0
    # Avoid rescanning the suffix when several openers have no closer.
    last_closer = text.rfind("-->")
    # At most len(text) iterations, advancing at least one character each time.
    for _ in range(len(text)):
        start = text.find("<!--", cursor)
        if start < 0:
            break
        if text.startswith("<!-->", start):
            end = start + 5
        elif text.startswith("<!--->", start):
            end = start + 6
        elif last_closer >= start + 4:
            end = text.find("-->", start + 4) + 3
        else:
            cursor = start + 1
            continue
        ranges.append((start, end))
        cursor = end
    return ranges


def _r5_deleted(text: str, pos: int) -> bool:
    """Return whether the source character at `pos` leaves nothing in the rendered text.

    These are `*`, `_` and `~`, any Unicode `Cf` format character of the running Python,
    and a backslash directly before a line feed (a hard line break).
    """
    char = text[pos]
    return (
        char in "*_~"
        or unicodedata.category(char) == "Cf"
        or (char == "\\" and text.startswith("\n", pos + 1))
    )


def _r5_view_matches(text: str, removed: list[tuple[int, int]]) -> Iterator[tuple[int, str]]:
    """Match a deletion view and project its boundaries back to the masked source."""
    characters: list[str] = []
    source_offsets: list[int] = []
    cursor = 0
    # At most len(removed) ordered, nonoverlapping ranges plus the final source segment.
    for start, end in (*removed, (len(text), len(text))):
        # At most start - cursor source characters outside the removed ranges.
        for pos in range(cursor, start):
            if not _r5_deleted(text, pos):
                characters.append(text[pos])
                source_offsets.append(pos)
        cursor = end
    view = "".join(characters)
    # At most 42 matches per character of the R0-bounded paragraph.
    for start, end, entry in _r5_candidates(view):
        source_start, source_end = source_offsets[start], source_offsets[end - 1] + 1
        if _r5_boundaries(view, start, end, entry) or _r5_boundaries(text, source_start, source_end, entry):
            yield source_start, entry


def _r5_collapse_segment(text: str, positions: range, view: list[tuple[str, int]]) -> None:
    """Append source characters in scan order, deleting what `_r5_deleted` names, collapsing whitespace."""
    # At most len(positions) source characters, each visited once across all windows.
    for pos in positions:
        char = text[pos]
        if _r5_deleted(text, pos):
            continue
        if _r5_is_space(char) and view and _r5_is_space(view[-1][0]):
            continue
        view.append((char, pos))


def _r5_covered_views(text: str, ranges: list[tuple[int, int]]) -> Iterator[list[tuple[str, int]]]:
    """Yield source-mapped windows around each opener hidden by the local reading."""
    suffix: list[tuple[str, int]] = []
    cursor = len(text)
    # At most len(ranges) disjoint ranges. Build the collapsed local suffix once, backwards.
    for start, end in reversed(ranges):
        _r5_collapse_segment(text, range(cursor - 1, end - 1, -1), suffix)
        cursor = start
        tail = suffix[-R5_OPENER_WINDOW:][::-1]
        previous = start
        # A covered opener shares the first closer (CommonMark 0.31.2 §6.6).
        # The local scan takes the first `-->` after `<!--`; `<!-->` and
        # `<!--->` can end at that same closer starting within the opener.
        # At most end - start source characters in disjoint searches, plus 48 per window.
        for _ in range(end - start):
            opener = text.find("<!--", previous + 4, end)
            if opener < 0:
                break
            prefix: list[tuple[str, int]] = []
            _r5_collapse_segment(text, range(previous + 4, opener), prefix)
            previous = opener
            prefix = prefix[-R5_OPENER_WINDOW:]
            if prefix and tail:
                left, right = prefix[-1][0], tail[0][0]
                if _r5_is_space(left) and _r5_is_space(right):
                    prefix.pop()
            yield prefix + tail


def _r5_window_boundaries(
    view: str, span: tuple[int, int], entry: str, source: tuple[bool, bool]
) -> bool:
    """Apply word boundaries in a covered window, reading a cut window edge from the source.

    `source` says whether the source has a boundary at the match's left and right. A match at the
    first or last character of the view has no view neighbour there, so only the source decides.
    """
    start, end = span
    left = source[0] if start == 0 else not _r5_word_neighbor(view, start - 1, -1)
    if entry[-1] not in ASCII_ALNUM:
        right = True
    else:
        right = source[1] if end == len(view) else not _r5_word_neighbor(view, end, 1)
    return (left and right) or (source[0] and source[1])


def _r5_covered_matches(text: str, ranges: list[tuple[int, int]]) -> Iterator[tuple[int, str]]:
    """Match covered-opener windows using their view or original source boundaries."""
    # A match starts and ends on non-underscores. Cache each run's two possible lookups.
    source_neighbor = cache(lambda index, step: _r5_word_neighbor(text, index, step))
    # Bound: linear source scan plus one window of at most 48 characters per covered opener.
    for window in _r5_covered_views(text, ranges):
        # At most 48 character/offset pairs.
        view = "".join(char for char, _ in window)
        # At most 42 matches per character of the 48-character window.
        for start, end, entry in _r5_candidates(view):
            source_start, source_end = window[start][1], window[end - 1][1] + 1
            source = (
                not source_neighbor(source_start - 1, -1),
                entry[-1] not in ASCII_ALNUM or not source_neighbor(source_end, 1),
            )
            if _r5_window_boundaries(view, (start, end), entry, source):
                yield source_start, entry


def _r5_matches(text: str, r0_comments: list[tuple[int, int]]) -> list[tuple[int, str]]:
    """Combine raw and deletion-view matches in source order, once per entry and start."""
    # At most 42 matches per character of the R0-bounded paragraph.
    matches = {
        (start, entry) for start, end, entry in _r5_candidates(text) if _r5_boundaries(text, start, end, entry)
    }
    local_comments = _r5_local_comments(text)
    # Bound: three whole deletion views of the same stem-masked source.
    for removed in ([], r0_comments, local_comments):
        matches.update(_r5_view_matches(text, removed))
    matches.update(_r5_covered_matches(text, local_comments))
    return sorted(matches)


def _r5_paragraph(
    lines: list[str], document: _Document, stems: dict[int, int], start: int, end: int
) -> list[tuple[int, str]]:
    """Find listed wording and 1-based body lines in a paragraph or a comment line's tail."""
    block = document.blocks[start]
    if block.kind == "comment":
        closer = lines[start].find("-->", block.offset)
        if closer < 0:
            return []
        text, bases = lines[start][closer + 3 :], {start: 0}
        comments = {}
    else:
        text, bases = _paragraph_slice(lines, document.blocks, frozenset(), start, end)
        comments = document.removed or {}
    hidden: list[tuple[int, int]] = []
    removed: list[tuple[int, int]] = []
    # At most len(bases) lines, each with one possible stem prefix and its R0 comment ranges.
    for idx, base in bases.items():
        if stem_end := stems.get(idx):
            hidden.append((base, base + stem_end))
        if idx > start and idx in document.comment_lines:
            removed.append((base - 1, base))
        # At most the R0 comment ranges on this source line.
        for left, right in comments.get(idx, ()):
            removed.append((base + left, base + right))
    prose = _mask_prose(text, hidden)
    matches = _r5_matches(prose, removed)
    line_starts = list(bases.values())
    # At most 42 matches per character of the R0-bounded paragraph.
    return [
        (start + bisect_right(line_starts, pos), entry)
        for pos, entry in matches
    ]


def check_r5_wording(
    lines: list[str], document: _Document, grouped: dict[str, list[_ChecklistEntry]],
    *sections: tuple[int, int] | None,
) -> list[str]:
    """Report listed wording in body order across the supplied sections and checklist tails."""
    ends = _paragraph_ends(document.blocks)
    stems = _checklist_stem_columns(lines, document, grouped)
    findings: list[str] = []
    # At most two optional section bounds supplied by the caller.
    selected = [section for section in sections if section is not None]
    # At most len(selected) sections, which may be reversed in the body.
    for start, end in sorted(selected):
        # At most end - start lines within the R0 section bounds.
        for idx in range(start, end):
            block = document.blocks[idx]
            if block.joins_paragraph:
                continue
            if block.kind == "indented":
                continue
            if block.kind in ("fence", "blank", "break", "setext", "html"):
                continue
            matches = _r5_paragraph(lines, document, stems, idx, min(ends[idx], end - 1))
            # At most 42 matches per character of the R0-bounded paragraph.
            for line, entry in matches:
                findings.append(
                    f"AI-typical wording '{entry}' at line {line} "
                    "(Wikipedia: Signs of AI writing, revision 1389425302); rephrase in plain words"
                )
    return findings


def check_body(
    raw_body: str,
    head: str,
    headings: tuple[str, ...],
    items: tuple[ChecklistItem, ...],
) -> list[str]:
    """Apply R0-R5 to the body and head, stopping early on refused Markdown syntax."""
    if HEAD_RE.fullmatch(head) is None:
        raise InputError("head must be exactly 40 lowercase hex characters")
    lines, r0_findings = check_r0_input(raw_body)
    if r0_findings:
        return r0_findings
    document = _scan_document(lines, strip=True)
    if document.refused:
        return document.findings
    plain = _section_view(document)
    description_section = section_bounds(plain, DESCRIPTION_HEADING)
    checklist_section = section_bounds(plain, CHECKLIST_HEADING)
    refused_idx = _first_section_task_html(document.task_html_lines, checklist_section)
    if refused_idx is not None:
        return [_checklist_syntax_finding(refused_idx)]
    grouped = group_checklist(document, checklist_section, items)
    findings = list(document.findings)
    findings.extend(check_r1_headings(plain, headings))
    findings.extend(check_r2_description(document, description_section))
    findings.extend(check_r3_checklist(grouped, items))
    findings.extend(check_r4_head(grouped, head, items))
    findings.extend(check_r5_wording(lines, document, grouped, description_section, checklist_section))
    return findings


def load_event(path: pathlib.Path) -> tuple[str, str]:
    """Extract pull_request.body and pull_request.head.sha from an event file."""
    text = read_bounded_utf8(path, MAX_EVENT_BYTES)
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError) as exc:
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


def parse_cli(argv: list[str] | None) -> tuple[str, str, pathlib.Path, str | None]:
    """Load the body, head SHA, template path and optional expected head."""
    parser = _Parser(
        prog="check.py",
        description="Check a pull request body against the repository template.",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--body-file", type=pathlib.Path)
    mode.add_argument("--event", type=pathlib.Path)
    parser.add_argument("--head")
    parser.add_argument("--expect-head", metavar="SHA", help="skip an event with a different head")
    parser.add_argument("--template", type=pathlib.Path, default=DEFAULT_TEMPLATE)
    args = parser.parse_args(argv)
    if args.event is not None:
        if args.head is not None:
            raise InputError("--head cannot be used with --event")
        if args.expect_head is not None and HEAD_RE.fullmatch(args.expect_head) is None:
            raise InputError("--expect-head must be exactly 40 lowercase hex characters")
        raw_body, head = load_event(args.event)
    else:
        if args.expect_head is not None:
            raise InputError("--expect-head requires --event")
        if args.head is None:
            raise InputError("--head is required with --body-file")
        raw_body = read_bounded_utf8(args.body_file, MAX_RAW_BODY_BYTES)
        head = args.head
    if HEAD_RE.fullmatch(head) is None:
        raise InputError("head must be exactly 40 lowercase hex characters")
    return raw_body, head, args.template, args.expect_head


def main(argv: list[str] | None = None) -> int:
    """Exit 0 on pass or supersession, 1 on findings, 2 on usage/input error."""
    actions = os.environ.get("GITHUB_ACTIONS") == "true"
    try:
        raw_body, head, template_path, expect_head = parse_cli(argv)
        if expect_head is not None and head != expect_head:
            message = (
                f"pr-body: superseded: live head {head[:12]}, run head {expect_head[:12]}; "
                "the run for the live head checks the body"
            )
            print(message)
            if actions:
                print(f"::notice title=PR body::{message}")
            return 0
        headings, items = parse_template(template_path)
        findings = check_body(raw_body, head, headings, items)
    except InputError as exc:
        print(f"pr-body: {exc}", file=sys.stderr)
        return 2
    if findings:
        for finding in findings:
            print(f"pr-body: {finding}", file=sys.stderr)
            if actions:
                print(f"::error title=PR body::{finding}", file=sys.stdout)
        return 1
    print(f"pr-body: ok (head {head[:12]})", file=sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())

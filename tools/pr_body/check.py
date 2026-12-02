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
65536-byte UTF-8 and 2000-line bound, rejects empty bodies (R0), ignores lines
inside ``` or ~~~ code fences and flags unclosed fences, requires each template
`## ` heading once in order outside fences (R1), requires non-blank prose under
the first template heading after stripping HTML comments (R2), requires all
five checklist keys under `## Pre-Merge Verification Checklist` by case-folded
first match to be ticked or marked `n/a: <reason>` (R3), and requires every
ticked `make verify-all` line to name a 7-to-40 lowercase hex prefix of the
40-hex head commit with no stale hex commit token (R4).
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
from typing import NoReturn

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_TEMPLATE = ROOT / ".github" / "pull_request_template.md"
CHECKLIST_HEADING = "Pre-Merge Verification Checklist"
VERIFY_ALL_KEY = "make verify-all"

ITEMS: tuple[tuple[str, str], ...] = (
    ("make verify-all", "local verification"),
    ("HISS", "HISS / Power-of-10"),
    ("3D", "3D tests"),
    ("compile-context", "agent contexts"),
    ("Conventional Commits", "commit messages"),
)

MAX_BODY_BYTES = 65536
MAX_BODY_LINES = 2000
MAX_RAW_BODY_BYTES = MAX_BODY_BYTES * 2
MAX_EVENT_BYTES = 16 * 1024 * 1024

HEAD_RE = re.compile(r"[0-9a-f]{40}")
FENCE_OPEN_RE = re.compile(r"^ *(`{3,}|~{3,})(.*)\Z")
HTML_COMMENT_RE = re.compile(r"<!--(?:.*?-->|.*\Z)", re.DOTALL)
CHECKLIST_LINE_RE = re.compile(r"^\s*[-*] \[( |x|X)\] ([^\r\n]+)\Z")
NA_REASON_RE = re.compile(r"(?<![A-Za-z0-9])n/a:\s*\S", re.IGNORECASE)
HEX_TOKEN_RE = re.compile(r"\b[0-9a-f]{7,40}\b")
HEX_LETTERS = frozenset("abcdef")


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


def strip_fences(lines: list[str]) -> tuple[list[str], list[str]]:
    """Remove ``` and ~~~ fenced code blocks and report any unclosed fence."""
    plain: list[str] = []
    open_char = ""
    open_len = 0
    open_line = 0
    for line_no, line in enumerate(lines, start=1):
        if not open_char:
            match = FENCE_OPEN_RE.match(line)
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                open_char = match.group(1)[0]
                open_len = len(match.group(1))
                open_line = line_no
            else:
                plain.append(line)
        else:
            stripped = line.strip(" ")
            if len(stripped) >= open_len and stripped == open_char * len(stripped):
                open_char = ""
                open_len = 0
                open_line = 0
    if open_char:
        return plain, [f"unclosed code fence opened on line {open_line}"]
    return plain, []


def match_item_key(item_text: str) -> str | None:
    """Return the first ITEMS key contained case-insensitively in item_text."""
    lowered = item_text.lower()
    for key, _ in ITEMS:
        if key.lower() in lowered:
            return key
    return None


def section_lines(plain_lines: list[str], heading: str) -> list[str] | None:
    """Return lines under the first `## <heading>` up to the next `## ` line."""
    collected: list[str] = []
    inside = False
    for line in plain_lines:
        if line.startswith("## "):
            if inside:
                break
            if line[3:].rstrip(" ") == heading:
                inside = True
        elif inside:
            collected.append(line)
    return collected if inside else None


def parse_template(path: pathlib.Path) -> tuple[str, ...]:
    """Read and validate the pull request template headings and checklist keys."""
    raw = read_bounded_utf8(path, MAX_RAW_BODY_BYTES)
    lines = split_lines_lf(raw.replace("\r\n", "\n").replace("\r", "\n"))
    if len(lines) > MAX_BODY_LINES:
        raise InputError(f"{path}: exceeds {MAX_BODY_LINES} lines")
    plain, fence_findings = strip_fences(lines)
    if fence_findings:
        raise InputError(f"{path}: {fence_findings[0]}")
    headings = [line[3:].rstrip(" ") for line in plain if line.startswith("## ")]
    if any(not h for h in headings) or len(headings) < 2:
        raise InputError(f"{path}: template lacks required ## headings")
    if len(set(headings)) != len(headings):
        raise InputError(f"{path}: template repeats a ## heading")
    if CHECKLIST_HEADING not in headings or headings[0] == CHECKLIST_HEADING:
        raise InputError(f"{path}: template lacks ## {CHECKLIST_HEADING} after description")
    checklist = section_lines(plain, CHECKLIST_HEADING) or []
    seen_keys: set[str] = set()
    for line in checklist:
        match = CHECKLIST_LINE_RE.match(line)
        if match is None:
            continue
        key = match_item_key(match.group(2))
        if key is None:
            raise InputError(f"{path}: template checklist item matches no known key")
        seen_keys.add(key)
    missing = [key for key, _ in ITEMS if key not in seen_keys]
    if missing:
        raise InputError(f"{path}: template misses checklist keys: {', '.join(missing)}")
    return tuple(headings)


def check_r1_headings(plain_lines: list[str], expected: tuple[str, ...]) -> list[str]:
    """R1: each template `## ` heading occurs once outside fences, in order."""
    seen = [line[3:].rstrip(" ") for line in plain_lines if line.startswith("## ")]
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


def check_r2_description(plain_lines: list[str], first_heading: str) -> list[str]:
    """R2: first template section holds non-blank text outside HTML comments."""
    section = section_lines(plain_lines, first_heading)
    if section is None:
        return []
    cleaned = HTML_COMMENT_RE.sub("", "\n".join(section))
    if not cleaned.strip():
        return ["Description section holds no text"]
    return []


def check_r3_checklist(plain_lines: list[str]) -> list[str]:
    """R3: all five checklist items exist and are ticked or state `n/a: <reason>`."""
    section = section_lines(plain_lines, CHECKLIST_HEADING) or []
    grouped: dict[str, list[tuple[str, str]]] = {key: [] for key, _ in ITEMS}
    for line in section:
        match = CHECKLIST_LINE_RE.match(line)
        if match is None:
            continue
        key = match_item_key(match.group(2))
        if key is not None:
            grouped[key].append((match.group(1), match.group(2)))
    findings: list[str] = []
    for key, name in ITEMS:
        entries = grouped[key]
        if not entries:
            findings.append(f"checklist item {name} is missing")
            continue
        for mark, text in entries:
            accepted = mark in ("x", "X") or bool(NA_REASON_RE.search(text))
            if not accepted:
                findings.append(
                    f"checklist item {name} is not ticked; tick it or state n/a: <reason>"
                )
    return findings


def check_r4_head(plain_lines: list[str], head: str) -> list[str]:
    """R4: every ticked verify-all line names a head prefix and no stale commit."""
    section = section_lines(plain_lines, CHECKLIST_HEADING) or []
    findings: list[str] = []
    for line in section:
        match = CHECKLIST_LINE_RE.match(line)
        if match is None or match.group(1) not in ("x", "X"):
            continue
        text = match.group(2)
        if match_item_key(text) != VERIFY_ALL_KEY:
            continue
        tokens = HEX_TOKEN_RE.findall(text)
        has_head = any(head.startswith(tok) for tok in tokens)
        stale = list(
            dict.fromkeys(
                tok
                for tok in tokens
                if not head.startswith(tok) and bool(HEX_LETTERS.intersection(tok))
            )
        )
        for tok in stale:
            findings.append(
                f"make verify-all line names {tok}, but the head is {head[:12]}; "
                "re-run and restate it for the head"
            )
        if not has_head and not stale:
            findings.append(
                "make verify-all line names no commit; state the head commit "
                f'the run used (e.g. "rc 0 at {head[:7]}")'
            )
    return findings


def check_body(raw_body: str, head: str, headings: tuple[str, ...]) -> list[str]:
    """Run R0, fence stripping, and R1-R4 against raw_body and head."""
    if HEAD_RE.fullmatch(head) is None:
        raise InputError("head must be exactly 40 lowercase hex characters")
    lines, r0_findings = check_r0_input(raw_body)
    if r0_findings:
        return r0_findings
    plain, fence_findings = strip_fences(lines)
    findings = list(fence_findings)
    findings.extend(check_r1_headings(plain, headings))
    findings.extend(check_r2_description(plain, headings[0]))
    findings.extend(check_r3_checklist(plain))
    findings.extend(check_r4_head(plain, head))
    return findings


def load_event(path: pathlib.Path) -> tuple[str, str]:
    """Extract pull_request.body and pull_request.head.sha from an event file."""
    text = read_bounded_utf8(path, MAX_EVENT_BYTES)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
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
    return ("" if body is None else body), head_obj["sha"]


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
        headings = parse_template(template_path)
        findings = check_body(raw_body, head, headings)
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

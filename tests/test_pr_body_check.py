# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/pr_body/check.py across positive, negative, boundary and sync cases.

Every body, event payload and custom template is built in memory or inside a
temporary directory; no fixture files are stored on disk. Negative cases replay
the missing-section and stale-verification-count pull request body shapes as
well as each individual rule R0-R5 and code-fence refusal. The PR13_WARNED and
PR19_WARNED fixtures are reduced from the bodies CodeRabbit warned on in pull
requests 13 and 19 (issue 34). ImportIsolation checks that importing this module
without os.O_NOFOLLOW and os.O_NONBLOCK succeeds and does not load test_secret_scope.
"""

from __future__ import annotations

import ast
import hashlib
import io
import itertools
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import tokenize
import unicodedata
import unittest
from collections.abc import Sequence
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from typing import NamedTuple
from unittest import mock
from unittest.mock import patch

from draft_stop_step import DRAFT_STOP_STEP_LINES
from tool_loader import load_tool
import test_required_triggers
import test_workflow_pins

pr_body = load_tool("tools/pr_body/check.py")

# The anchor lint reads literals only. Build dollar signs needed at runtime.
DOLLAR = chr(0x24)
HEAD = "efcf1f5a9bc0123456789abcdef0123456789abc"
# CommonMark 0.31.2 §2.1 Unicode whitespace beyond tab, LF, FF, CR and U+0020.
UNICODE_SPACES = ("\u00a0", "\u1680", "\u2003", "\u2007", "\u2009", "\u200a", "\u202f", "\u205f", "\u3000")
STALE = "1a2b3c4"
IMPORT_CHILD_TIMEOUT_S = 60


def default_items(verify_suffix: str | None = None) -> list[str]:
    """Build the five ticked checklist lines with a default head-bound verify-all."""
    suffix = f" (rc 0 at {HEAD[:7]}, 84 tests OK)" if verify_suffix is None else verify_suffix
    return [
        f"- [x] Local verification passed: `make verify-all`{suffix}",
        "- [x] No new HISS / NASA Power-of-10 infractions (functions <= 60 LOC)",
        "- [x] 3D Tests included (Positive, Negative, Boundary) for public APIs",
        "- [x] Agent contexts in sync: `standardsctl compile-context --verify`",
        "- [x] Commit messages adhere to Conventional Commits format",
    ]


def make_body(
    description: str = "Add pull request body check and workflow.",
    items: list[str] | None = None,
    between: str = "",
    after: str = "",
) -> str:
    """Assemble a template-shaped pull request body from small pieces."""
    checklist = "\n".join(default_items() if items is None else items)
    parts = [
        "# Pull Request",
        "",
        "## Description",
        "",
        "<!-- Summarize the changes and their architectural rationale. -->",
        description,
    ]
    if between:
        parts.extend(["", between])
    parts.extend(["", "## Pre-Merge Verification Checklist", "", checklist])
    if after:
        parts.extend(["", after])
    return "\n".join(parts) + "\n"


def run_cli(argv: list[str], *, actions: bool = False) -> tuple[int, str, str]:
    """Invoke the CLI with annotations opt-in and capture its output."""
    out = io.StringIO()
    err = io.StringIO()
    with patch.dict(os.environ), redirect_stdout(out), redirect_stderr(err):
        os.environ.pop("GITHUB_ACTIONS", None)
        if actions:
            os.environ["GITHUB_ACTIONS"] = "true"
        code = pr_body.main(argv)
    return code, out.getvalue(), err.getvalue()


def run_body(
    body: str,
    head: str = HEAD,
    template: pathlib.Path | None = None,
    *,
    actions: bool = False,
) -> tuple[int, str, str]:
    """Write body to a temporary file, run CLI --body-file, and return output."""
    with tempfile.TemporaryDirectory() as tmp:
        body_path = pathlib.Path(tmp) / "body.md"
        body_path.write_bytes(body.encode("utf-8"))
        argv = ["--body-file", str(body_path), "--head", head]
        if template is not None:
            argv.extend(["--template", str(template)])
        return run_cli(argv, actions=actions)


def run_event(body: str, *args: str, head: str = HEAD, actions: bool = False) -> tuple[int, str, str]:
    """Write an event fixture and invoke the CLI with its file path."""
    payload = {"pull_request": {"body": body, "head": {"sha": head}}}
    with tempfile.TemporaryDirectory() as tmp:
        event_path = pathlib.Path(tmp) / "event.json"
        event_path.write_text(json.dumps(payload), encoding="utf-8")
        return run_cli(["--event", str(event_path), *args], actions=actions)


VERIFY_LINE = f"- [x] Local verification passed: `{pr_body.VERIFY_ALL_KEY}`"
NO_COMMIT_FINDING = (
    "make verify-all line names no commit; state the head commit "
    f'the run used (e.g. "rc 0 at {HEAD[:7]}")'
)
DEADBEE_FINDING = (
    f"make verify-all line names deadbee, but the head is {HEAD[:12]}; "
    "re-run and restate it for the head"
)
CHECKLIST_FENCE_COMMENT_CASES: tuple[tuple[str, bool], ...] = (
    ("\n```\n```\n  ", False),
    ("\n~~~\n~~~\n  ", False),
    ("\n ```\n ```\n  ", False),
    ("\n<!-- c -->\n  ", False),
    ("\n<!-- c --> ", False),
    ("\n <!-- c -->\n  ", False),
    ("\n <!-- c --> ", False),
    ("\n<!--\nhidden\n-->\n  ", False),
    ("\n\n<!-- c -->\n  ", False),
    ("\n  ```\n  ```\n  ", True),
    ("\n    ```\n    ```\n  ", True),
    ("\n  <!-- c -->\n  ", True),
    ("\n  <!-- c --> ", True),
    ("\n   <!-- c --> ", True),
    ("\n  <!--\n  hidden\n  -->\n  ", True),
    ("\nfoo <!-- c -->\n", True),
    ("\n```\n```\n", False),
    ("\n  ```\n  ```\n", False),
)


def body_findings(body: str, head: str = HEAD) -> list[str]:
    """Run CLI check on `body` and return exact finding messages without prefix."""
    code, out, err = run_body(body, head=head)
    if code == 0:
        if out != f"pr-body: ok (head {head[:12]})\n" or err != "":
            raise AssertionError(f"unexpected pass output: out={out!r} err={err!r}")
        return []
    lines = err.splitlines()
    if code != 1 or out != "" or not lines:
        raise AssertionError(f"unexpected exit {code}: out={out!r} err={err!r}")
    for line in lines:
        if not line.startswith("pr-body: "):
            raise AssertionError(f"missing pr-body prefix: {line!r}")
    return [line.removeprefix("pr-body: ") for line in lines]


def verify_item_findings(item0: str) -> list[str]:
    """Return `body_findings` for `default_items()` with `items[0]` set to `item0`."""
    items = default_items()
    items[0] = item0
    return body_findings(make_body(items=items))


def refused_syntax(line: int) -> str:
    """Return the checklist refusal finding for 1-based `line`."""
    return f"unsupported checklist syntax at line {line}; use Markdown prose or a fenced block"


def html_block_finding(line: int) -> str:
    """Return the non-task HTML block refusal finding for 1-based `line`."""
    return f"unsupported HTML block at line {line}; use Markdown or an HTML comment"


def _missing_template_findings() -> list[str]:
    """Return the exact findings when both template headings and all items are absent."""
    _, items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
    return [
        "heading ## Description is missing",
        "heading ## Pre-Merge Verification Checklist is missing",
        *(f"checklist item {item.stem} is missing" for item in items),
    ]


CODERABBIT_START = (
    "<!-- This is an auto-generated comment: release notes by coderabbit.ai -->\n"
    "<!-- coderabbit-ai-generated:v1 -->"
)
CODERABBIT_END = "<!-- end of auto-generated comment: release notes by coderabbit.ai -->"

PR13_WARNED = (
    "## What changes\n\n"
    "Adds receipt and tree verification scripts.\n\n"
    "## Merge of main\n\n"
    "Merges the latest default branch changes.\n\n"
    "## Checks\n\n"
    f"- `{pr_body.VERIFY_ALL_KEY}` on the merge head: exit 0 (41 tests OK).\n"
    "- No path under `handoff/` is touched.\n\n"
    "## Summary by Sourcery\n\n"
    "Adds merge and tree verification helpers.\n\n"
    f"{CODERABBIT_START}\n"
    "## Summary by CodeRabbit\n\n"
    "Summarises the verification changes.\n"
    f"{CODERABBIT_END}\n"
)

PR19_WARNED = (
    "## What changes\n\n"
    "Tightens receipt validation checks.\n\n"
    "## What is held back\n\n"
    "Leaves downstream packaging unchanged.\n\n"
    "## Checks\n\n"
    "- `python3 -I -m unittest discover -s tests -p test_p00_receipts.py -v`: 15 tests OK.\n"
    "- Red then green against the previous head (8f058c3): 27 planted defects pass its checker unnoticed and fail the new one.\n"
    "- `reuse lint`: 232/232 files compliant.\n"
    f"- `{pr_body.VERIFY_ALL_KEY}` via `praetorctl admit`: rc 0, 34 tests.\n\n"
    "## Limits\n\n"
    "Checks local fixtures only.\n\n"
    "## Unrelated warning\n\n"
    "Notes a pre-existing lint message.\n\n"
    "## Summary by Sourcery\n\n"
    "Expands receipt test coverage.\n\n"
    f"{CODERABBIT_START}\n"
    "## Summary by CodeRabbit\n\n"
    "Lists updated receipt checks and tests.\n"
    f"{CODERABBIT_END}\n"
)


MARKUP_FINDING = (
    "make verify-all line uses markup the checker does not read "
    "(emphasis, strikethrough, link, entity, math, or a code span or autolink "
    "joined to a letter or digit); escape it with \\ or separate it with a space"
)


class Positive(unittest.TestCase):
    """Valid pull request bodies pass through CLI and event modes."""

    def test_real_template_filled_and_ticked_passes(self) -> None:
        """A body built directly from the real template with head-bound verify-all exits 0."""
        template_text = pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        filled = template_text.replace(
            "<!-- Summarize the changes and their architectural rationale. -->",
            "<!-- Summarize the changes and their architectural rationale. -->\nCheck PR body sections and head.",
        ).replace("- [ ] ", "- [x] ").replace(
            "`make verify-all`",
            f"`make verify-all` (rc 0 at {HEAD[:7]}, 84 tests OK)",
        )
        code, out, err = run_body(filled)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, f"pr-body: ok (head {HEAD[:12]})\n")
        self.assertEqual(err, "")

    def test_crlf_line_endings_pass(self) -> None:
        """A valid body with CRLF and lone CR line endings normalises to LF and passes."""
        crlf_body = make_body().replace("\n", "\r\n")
        code, out, err = run_body(crlf_body)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, f"pr-body: ok (head {HEAD[:12]})\n")
        cr_body = make_body().replace("\n", "\r")
        code_cr, _, err_cr = run_body(cr_body)
        self.assertEqual(code_cr, 0, err_cr)

    def test_event_json_and_actions_mode_pass_without_annotations(self) -> None:
        """A passing body in --event mode prints ok and emits no ::error under GITHUB_ACTIONS=true."""
        self.assertEqual(run_event(make_body(), actions=True), (0, f"pr-body: ok (head {HEAD[:12]})\n", ""))

    def test_extra_headings_between_and_after_pass(self) -> None:
        """Extra ## headings between and after template headings are allowed."""
        body = make_body(
            between="## How it was checked\n\nRan unit tests on synthetic inputs.",
            after="## Summary by CodeRabbit\n\n- [ ] Walkthrough item outside checklist section",
        )
        code, out, err = run_body(body)
        self.assertEqual(code, 0, err)
        self.assertIn(HEAD[:12], out)

    def test_other_items_naming_verify_all_pass(self) -> None:
        """HISS and agent-context items naming make verify-all pass without a commit SHA."""
        items = default_items()
        items[1] = (
            "- [x] No new HISS / NASA Power-of-10 infractions (functions $\\le 60$ LOC): "
            f"the audit inside `{pr_body.VERIFY_ALL_KEY}` reports no new finding."
        )
        items[3] = (
            "- [x] Agent contexts in sync: `standardsctl compile-context --verify` "
            f"(run inside `{pr_body.VERIFY_ALL_KEY}`)"
        )
        code, out, err = run_body(make_body(items=items))
        self.assertEqual(code, 0, err)
        self.assertEqual(out, f"pr-body: ok (head {HEAD[:12]})\n")
        self.assertEqual(err, "")

    def test_stems_match_case_and_whitespace_insensitively(self) -> None:
        """Checklist stems match case-insensitively after collapsing whitespace runs."""
        items = default_items()
        items[0] = (
            f"- [x] local  VERIFICATION passed: `{pr_body.VERIFY_ALL_KEY}` "
            f"(rc 0 at {HEAD[:7]})"
        )
        items[1] = "- [x] No new HISS / NASA Power-of-10 infractions (functions <= 60 LOC)"
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 0, err)

    def test_verify_all_line_naming_compile_context_stays_verify_all(self) -> None:
        """A verify-all line mentioning Agent contexts in sync stays grouped by leading stem."""
        items = default_items(
            f" (rc 0 at {HEAD[:7]}; Agent contexts in sync via compile-context)"
        )
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 0, err)

    def test_unticked_item_with_na_reason_and_extra_items_pass(self) -> None:
        """An unticked checklist item with `n/a: <reason>`, uppercase [X] and extra keyless items pass."""
        items = default_items()
        items[1] = items[1].replace("- [x]", "* [X]")
        items[2] = "- [ ] 3D Tests included (Positive, Negative, Boundary) — n/a: no public API changed"
        items.append("- [ ] Extra note with no template key")
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 0, err)

    def test_unticked_verify_all_na_without_commit_passes(self) -> None:
        """An unticked verify-all line with `n/a: <reason>` and no commit token needs no head commit."""
        items = default_items()
        items[0] = f"- [ ] Local verification passed: `{pr_body.VERIFY_ALL_KEY}` — n/a: docs only"
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 0, err)
        self.assertNotIn("names no commit", err)

    def test_inline_triple_backticks_do_not_open_fence(self) -> None:
        """A single-line ```code``` span in prose does not swallow later headings as an open fence."""
        body = make_body(description="Checked ```make verify-all``` output formatting.")
        code, _, err = run_body(body)
        self.assertEqual(code, 0, err)

    def test_head_with_counts_dates_and_run_id_passes(self) -> None:
        """A verify-all line naming the head with test/file counts, dates and a run ID passes."""
        suffix = (
            f" (rc 0 at {HEAD[:7]}: 114 tests OK, reuse lint 242 of 242 files, "
            "20261202, run 1234567890)"
        )
        code, _, err = run_body(make_body(items=default_items(suffix)))
        self.assertEqual(code, 0, err)
        digit_head = "12345670" * 5
        for digit_suffix in (" (rc 0 at 12345670, 114 tests OK, run 9876543210)", " (`12345670`)"):
            with self.subTest(digit_suffix=digit_suffix):
                code_d, _, err_d = run_body(
                    make_body(items=default_items(digit_suffix)), head=digit_head
                )
                self.assertEqual(code_d, 0, err_d)

    def test_commented_internal_notes_heading_in_description_passes(self) -> None:
        """A commented ## Internal notes heading before visible Description prose passes."""
        body = make_body(description="<!--\n## Internal notes\n-->\nReal text.")
        code, _, err = run_body(body)
        self.assertEqual(code, 0, err)

    def test_template_placeholder_comment_with_real_text_passes(self) -> None:
        """The template's own <!-- Summarize ... --> placeholder plus real text passes."""
        placeholder = "<!-- Summarize the changes and their architectural rationale. -->"
        self.assertIn(placeholder, pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8"))
        body = make_body(description="Strip HTML comments once before R1-R4.")
        self.assertIn(placeholder, body)
        code, _, err = run_body(body)
        self.assertEqual(code, 0, err)

    def test_closing_fence_with_trailing_tabs_and_spaces_closes(self) -> None:
        """A closing fence followed by a tab, or spaces then a tab, closes the block."""
        for fence in ("```", "~~~"):
            for trailing in ("\t", "   \t", "\t  "):
                with self.subTest(fence=fence, trailing=repr(trailing)):
                    desc = (
                        "Summary before fenced snippet.\n\n"
                        f"{fence}markdown\n"
                        "## Pre-Merge Verification Checklist\n"
                        f"{fence}{trailing}"
                    )
                    code, _, err = run_body(make_body(description=desc))
                    self.assertEqual(code, 0, err)

    def test_colon_stem_na_variants_indented_headings_and_uppercase_head_pass(self) -> None:
        """Colon-suffixed stem, valid n/a forms, 3-space ## headings and uppercase head prefix pass."""
        items = default_items(f" (rc 0 at {HEAD[:7].upper()})")
        items[2] = "- [x] 3D Tests included: suite"
        items[3] = "- [ ] Agent contexts in sync: `compile-context` n/a: x"
        items[4] = "- [ ] Commit messages adhere to Conventional Commits format — n/a: x"
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 0, err)
        for na_item in (
            "- [ ] 3D Tests included: n/a: x",
            "- [ ] 3D Tests included n/a: x",
        ):
            with self.subTest(na_item=na_item):
                alt = default_items()
                alt[2] = na_item
                code_na, _, err_na = run_body(make_body(items=alt))
                self.assertEqual(code_na, 0, err_na)
        indented_tpl = (
            "# Pull Request\n\n"
            "   ## Description\n\n"
            "   ## Pre-Merge Verification Checklist\n\n"
            f"- [ ] Local verification passed: `{pr_body.VERIFY_ALL_KEY}`\n"
        )
        indented_body = (
            "   ## Description\n\n"
            "Body with 3-space indented headings.\n\n"
            "   ## Pre-Merge Verification Checklist\n\n"
            f"- [x] Local verification passed: `{pr_body.VERIFY_ALL_KEY}` (rc 0 at {HEAD[:7]})\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tpl_path = pathlib.Path(tmp) / "template.md"
            tpl_path.write_text(indented_tpl, encoding="utf-8")
            headings, parsed_items = pr_body.parse_template(tpl_path)
            self.assertEqual(headings, ("Description", "Pre-Merge Verification Checklist"))
            self.assertEqual(len(parsed_items), 1)
            code_ind, _, err_ind = run_body(indented_body, template=tpl_path)
            self.assertEqual(code_ind, 0, err_ind)
        code_body_ind, _, err_body_ind = run_body(
            make_body().replace("\n## ", "\n   ## ")
        )
        self.assertEqual(code_body_ind, 0, err_body_ind)

    def test_escaped_backslash_before_backtick_opens_code_span(self) -> None:
        r"""Item 1 positive: `\\` before `` ` `` opens a code span and trailing backslashes let it close."""
        for suffix in (
            rf" \\`<!-- rc 0 at {HEAD[:7]} -->\\`",
            rf" `<!-- rc 0 at {HEAD[:7]} -->\`",
        ):
            with self.subTest(suffix=suffix):
                items = default_items()
                items[0] = VERIFY_LINE + suffix
                self.assertEqual(body_findings(make_body(items=items)), [])

    def test_continuation_lines_wrapped_stem_and_continuation_na_pass(self) -> None:
        """Item 2 positive: indented/lazy continuations, wrapped stem and continuation `n/a:` pass."""
        continuations = (
            f"  rc 0 at {HEAD[:7]}",
            f"rc 0 at {HEAD[:7]}",
            f" rc 0 at {HEAD[:7]}",
            f"\n  rc 0 at {HEAD[:7]}",
            f"\n\trc 0 at {HEAD[:7]}",
            f"  - rc 0 at {HEAD[:7]}",
            f"  <!-- hidden -->\n  rc 0 at {HEAD[:7]}",
        )
        for cont in continuations:
            with self.subTest(cont=cont):
                items = default_items()
                items[0] = f"{VERIFY_LINE}\n{cont}"
                self.assertEqual(body_findings(make_body(items=items)), [])
        wrapped = default_items()
        wrapped[0] = (
            "- [x] Local verification\n"
            f"  passed: `{pr_body.VERIFY_ALL_KEY}` rc 0 at {HEAD[:7]}"
        )
        self.assertEqual(body_findings(make_body(items=wrapped)), [])
        na_items = default_items()
        na_items[2] = (
            "- [ ] 3D Tests included (Positive, Negative, Boundary)\n"
            "  n/a: no public API changed"
        )
        self.assertEqual(body_findings(make_body(items=na_items)), [])

    def test_multiline_code_span_in_description_hides_comment_opener(self) -> None:
        """Item 3 positive: a code span crossing a line break in Description keeps `<!--` as text."""
        self.assertEqual(
            body_findings(make_body(description="Document `the\nliteral <!--` marker.")),
            [],
        )
        self.assertEqual(
            body_findings(make_body(description="a ``x ` <!-- y`` -->")),
            [],
        )
        plain, syntax = pr_body.strip_fences_and_comments(["a ``x <!-- y --> `z"])
        self.assertEqual(syntax, [])
        self.assertEqual(plain, ["a ``x  `z"])

    def test_indented_fences_and_comments_stay_inside_checklist_entry(self) -> None:
        """Fences and comments indented to the content column or after inline text keep X inside."""
        tail_refused = ("\n  <!-- c --> ", "\n   <!-- c --> ")
        for suffix, inside in CHECKLIST_FENCE_COMMENT_CASES:
            if not inside:
                continue
            with self.subTest(suffix=suffix):
                refused = suffix in tail_refused
                self.assertEqual(
                    verify_item_findings(f"{VERIFY_LINE}{suffix}rc 0 at {HEAD[:7]}"),
                    [refused_syntax(11)] if refused else [],
                )
                self.assertEqual(
                    verify_item_findings(f"{VERIFY_LINE}{suffix}rc 0 at deadbee"),
                    [refused_syntax(11)] if refused else [DEADBEE_FINDING],
                )

    def test_checklist_inline_allow_list_angles_and_autolinks_pass(self) -> None:
        """Allowed `<` forms, URI autolinks (out-ranking backticks) and Description HTML pass."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        scheme32 = "a" + "b0+-." * 6 + "z"
        self.assertEqual(len(scheme32), 32)
        allowed = (
            " <= 60",
            " < x",
            " <3",
            " <",
            " `<br>`",
            " <!-- <span> -->",
            " <https://ci.example/run/1>",
            " <ab:x>",
            f" <{scheme32}:x>",
            " <ab:é>",
            " <ab:`> <!-- deadbee --> `",
        )
        for suffix in allowed:
            with self.subTest(suffix=suffix):
                self.assertEqual(verify_item_findings(item + suffix), [])
        self.assertEqual(
            verify_item_findings(f"{item} <https://x.y/run> deadbee"),
            [DEADBEE_FINDING],
        )
        copilot = '<span title="<!--">old run at deadbee</span><span title="-->"></span>'
        self.assertEqual(body_findings(make_body(description=f"<br>{copilot}")), [])
        self.assertEqual(pr_body.scan_code_spans("<ab:`x`> `y`"), [(9, "y")])

    def test_escaped_angle_keeps_text_visible_and_opens_real_comment(self) -> None:
        r"""Escaping `\<` keeps `span title="` visible, so `<!--` opens an unclosed comment hiding later items."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        _, tpl_items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        expected = [
            "unterminated HTML comment at line 10",
            *(f"checklist item {it.stem} is missing" for it in tpl_items[1:]),
        ]
        self.assertEqual(
            verify_item_findings(rf'{item} \<span title="<!--">x</span>'),
            expected,
        )


class Negative(unittest.TestCase):
    """Bodies missing sections, items or current head verification fail with exit 1."""

    def test_pr13_warned_shape_fails(self) -> None:
        """PR 13's custom-heading body shape fails with the exact missing-heading and missing-item list."""
        self.assertNotEqual(PR13_WARNED, PR19_WARNED)
        self.assertFalse(PR13_WARNED.startswith("# Pull Request"))
        for marker in (
            "## Merge of main",
            "- No path under `handoff/` is touched.",
            "## Summary by Sourcery",
            CODERABBIT_START,
            CODERABBIT_END,
        ):
            self.assertIn(marker, PR13_WARNED)
        self.assertEqual(body_findings(PR13_WARNED), _missing_template_findings())

    def test_pr19_warned_shape_fails(self) -> None:
        """PR 19's custom-heading body shape fails with the exact missing-heading and missing-item list."""
        self.assertNotEqual(PR19_WARNED, PR13_WARNED)
        self.assertFalse(PR19_WARNED.startswith("# Pull Request"))
        for marker in (
            "## What is held back",
            "test_p00_receipts.py",
            "8f058c3",
            "## Limits",
            "## Unrelated warning",
            CODERABBIT_START,
            CODERABBIT_END,
        ):
            self.assertIn(marker, PR19_WARNED)
        self.assertEqual(body_findings(PR19_WARNED), _missing_template_findings())

    def test_pr19_stale_count_in_template_checklist_fails(self) -> None:
        """A template-shaped body naming an older commit and test count on verify-all fails R4."""
        body = make_body(items=default_items(" (rc 0 at 8f058c3, 34 tests OK)"))
        expected = (
            f"{pr_body.VERIFY_ALL_KEY} line names 8f058c3, but the head is {HEAD[:12]}; "
            "re-run and restate it for the head"
        )
        self.assertEqual(body_findings(body, head=HEAD), [expected])

    def test_missing_hiss_item_is_found_when_verify_all_line_names_hiss(self) -> None:
        """Omitting the HISS line fails naming the HISS stem even when verify-all mentions HISS."""
        items = default_items(
            f" (rc 0 at {HEAD[:7]}; No new HISS / NASA Power-of-10 infractions)"
        )
        del items[1]
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 1)
        self.assertIn(
            "checklist item No new HISS / NASA Power-of-10 infractions is missing",
            err,
        )

    def test_stem_mid_line_does_not_satisfy_missing_item(self) -> None:
        """A checklist stem appearing mid-line rather than at the start never matches that item."""
        items = default_items()
        items[1] = "- [x] Follow-up check: No new HISS / NASA Power-of-10 infractions"
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 1)
        self.assertIn(
            "checklist item No new HISS / NASA Power-of-10 infractions is missing",
            err,
        )

    def test_stale_verify_all_commit_fails(self) -> None:
        """A verify-all line naming a non-head commit fails naming the stale token and 12-char head."""
        items = default_items(f" (rc 0 at {STALE}, 15 tests)")
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 1)
        lines = err.strip().splitlines()
        self.assertEqual(
            lines,
            [
                f"pr-body: make verify-all line names {STALE}, but the head is {HEAD[:12]}; "
                "re-run and restate it for the head"
            ],
        )

    def test_stale_commit_alongside_current_head_still_fails(self) -> None:
        """A verify-all line naming both the current head and a stale hex token still fails."""
        items = default_items(f" (rc 0 at {HEAD[:7]}, prior {STALE})")
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 1)
        self.assertIn(STALE, err)
        self.assertIn(HEAD[:12], err)

    def test_ticked_verify_all_without_commit_fails(self) -> None:
        """A ticked verify-all line with no commit token or only decimal digits fails."""
        for suffix in ("", " (exit 0, 12345678 items)"):
            with self.subTest(suffix=suffix):
                code, _, err = run_body(make_body(items=default_items(suffix)))
                self.assertEqual(code, 1)
                self.assertIn(
                    "make verify-all line names no commit; state the head commit "
                    f'the run used (e.g. "rc 0 at {HEAD[:7]}")',
                    err,
                )

    def test_unticked_item_without_na_fails(self) -> None:
        """An unticked checklist item without `n/a:` fails."""
        items = default_items()
        items[2] = "- [ ] 3D Tests included (Positive, Negative, Boundary) for public APIs"
        code, _, err = run_body(make_body(items=items))
        self.assertEqual(code, 1)
        self.assertIn(
            "checklist item 3D Tests included is not ticked; tick it or state n/a: <reason>",
            err,
        )

    def test_unticked_item_with_empty_na_or_embedded_na_fails(self) -> None:
        """An unticked item with `n/a:` followed by nothing/spaces or inside another word fails."""
        for tail in ("n/a:", "n/a:   ", "plan/a: reason"):
            with self.subTest(tail=tail):
                items = default_items()
                items[3] = f"- [ ] Agent contexts in sync: `compile-context` {tail}"
                code, _, err = run_body(make_body(items=items))
                self.assertEqual(code, 1)
                self.assertIn(
                    "checklist item Agent contexts in sync is not ticked; tick it or state n/a: <reason>",
                    err,
                )

    def test_description_holding_only_html_comments_fails(self) -> None:
        """A Description section with only single-line, multi-line or unclosed HTML comments fails."""
        for desc in ("", "<!-- multi\nline\ncomment -->", "   <!-- unclosed comment"):
            with self.subTest(desc=desc):
                code, _, err = run_body(make_body(description=desc))
                self.assertEqual(code, 1)
                self.assertIn("Description section holds no text", err)

    def test_repeated_checklist_heading_fails(self) -> None:
        """Repeating a template heading outside fences fails."""
        body = make_body(after="## Pre-Merge Verification Checklist\n\nDuplicate section.")
        code, _, err = run_body(body)
        self.assertEqual(code, 1)
        self.assertIn("Pre-Merge Verification Checklist", err)
        self.assertIn("repeated", err)

    def test_headings_out_of_order_fail(self) -> None:
        """Placing the checklist heading before Description fails even when both sections are filled."""
        checklist = "\n".join(default_items())
        body = (
            "## Pre-Merge Verification Checklist\n\n"
            f"{checklist}\n\n"
            "## Description\n\n"
            "Valid prose after checklist.\n"
        )
        code, _, err = run_body(body)
        self.assertEqual(code, 1)
        self.assertIn("out of order", err)

    def test_fenced_headings_and_checklist_are_ignored(self) -> None:
        """Headings and checklist items inside ``` or ~~~ fences never satisfy R1-R4."""
        _, items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                fenced = f"{fence}markdown\n{make_body()}{fence}\n"
                code, _, err = run_body(fenced)
                self.assertEqual(code, 1)
                self.assertIn("heading ## Description is missing", err)
                self.assertIn("heading ## Pre-Merge Verification Checklist is missing", err)
                for item in items:
                    self.assertIn(f"checklist item {item.stem} is missing", err)

    def test_shorter_closing_fence_does_not_close_longer_opening_fence(self) -> None:
        """A 4-backtick fence stays open across a 3-backtick line, keeping inner headings ignored."""
        fenced = f"````markdown\n```\n{make_body()}````\n"
        code, _, err = run_body(fenced)
        self.assertEqual(code, 1)
        self.assertIn("heading ## Description is missing", err)

    def test_unclosed_fence_reports_opening_line_number(self) -> None:
        """A body ending inside an open code fence reports the 1-based opening line number."""
        valid = make_body()
        open_line = len(valid.splitlines()) + 2
        body = valid + "\n```python\nx = 1\n"
        code, _, err = run_body(body)
        self.assertEqual(code, 1)
        self.assertIn(f"line {open_line}", err)

    def test_empty_body_and_null_event_body_fail(self) -> None:
        """Empty/whitespace bodies and event JSON with null body fail with `body is empty`."""
        for empty in ("", "   \n\t\n"):
            with self.subTest(empty=repr(empty)):
                code, _, err = run_body(empty)
                self.assertEqual(code, 1)
                self.assertEqual(err, "pr-body: body is empty\n")
        payload = {"pull_request": {"body": None, "head": {"sha": HEAD}}}
        with tempfile.TemporaryDirectory() as tmp:
            event_path = pathlib.Path(tmp) / "event.json"
            event_path.write_text(json.dumps(payload), encoding="utf-8")
            code, _, err = run_cli(["--event", str(event_path)])
        self.assertEqual(code, 1)
        self.assertEqual(err, "pr-body: body is empty\n")

    def test_actions_annotation_mode_prints_one_error_per_finding(self) -> None:
        """Under GITHUB_ACTIONS=true, each finding prints one ::error line to stdout."""
        items = default_items("")
        items[2] = "- [ ] 3D Tests included"
        code, out, err = run_body(make_body(items=items), actions=True)
        findings = (
            "checklist item 3D Tests included is not ticked; tick it or state n/a: <reason>",
            NO_COMMIT_FINDING,
        )
        self.assertEqual(
            (code, out, err),
            (
                1,
                "".join(f"::error title=PR body::{finding}\n" for finding in findings),
                "".join(f"pr-body: {finding}\n" for finding in findings),
            ),
        )

    def test_run_cli_ignores_inherited_actions_mode(self) -> None:
        """A failing body has plain output even when the caller runs in Actions."""
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertEqual(run_body(""), (1, "", "pr-body: body is empty\n"))
            self.assertEqual(os.environ.get("GITHUB_ACTIONS"), "true")

    def test_stale_digit_commit_in_commit_position_fails(self) -> None:
        """A 7-40 digit token after at/@/commit/head/sha alongside current head fails naming it."""
        suffixes = (
            f" rc 0 at 1234567 (current head {HEAD[:7]})",
            f" (at: 1234567, head {HEAD[:7]})",
            f" (@1234567, head {HEAD[:7]})",
            f" (@: 1234567, head {HEAD[:7]})",
            f" (commit 1234567, head {HEAD[:7]})",
            f" (HEAD: 1234567, current {HEAD[:7]})",
            f" (SHA:1234567, current {HEAD[:7]})",
        )
        for suffix in suffixes:
            with self.subTest(suffix=suffix):
                code, _, err = run_body(make_body(items=default_items(suffix)))
                self.assertEqual(code, 1)
                self.assertIn(
                    f"make verify-all line names 1234567, but the head is {HEAD[:12]}",
                    err,
                )

    def test_stale_digit_commit_in_backticks_alone_fails(self) -> None:
        """A backticked 7-40 digit token alone on verify-all fails naming 1234567."""
        for suffix in (" `1234567`", " (`1234567`)", " ``1234567``"):
            with self.subTest(suffix=suffix):
                code, _, err = run_body(make_body(items=default_items(suffix)))
                self.assertEqual(code, 1)
                self.assertIn(
                    f"make verify-all line names 1234567, but the head is {HEAD[:12]}",
                    err,
                )
        digit_head = "12345670" * 5
        code_run, _, err_run = run_body(
            make_body(items=default_items(" (exit 0, run 12345670)")),
            head=digit_head,
        )
        self.assertEqual(code_run, 1)
        self.assertIn("names no commit", err_run)

    def test_hidden_description_section_inside_comment_fails(self) -> None:
        """Wrapping the Description heading and prose inside an HTML comment fails."""
        checklist = "\n".join(default_items())
        body = (
            "# Pull Request\n\n"
            "<!--\n## Description\n\nCommented-out summary.\n-->\n\n"
            f"## Pre-Merge Verification Checklist\n\n{checklist}\n"
        )
        code, _, err = run_body(body)
        self.assertEqual(code, 1)
        self.assertIn("heading ## Description is missing", err)

    def test_fully_commented_checklist_fails(self) -> None:
        """Wrapping the checklist section or its items inside an HTML comment fails."""
        _, items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        checklist = "\n".join(default_items())
        whole_commented = (
            "# Pull Request\n\n## Description\n\nVisible prose.\n\n"
            f"<!--\n## Pre-Merge Verification Checklist\n\n{checklist}\n-->\n"
        )
        items_commented = make_body(items=[f"<!--\n{checklist}\n-->"])
        for label, body, missing_heading in (
            ("whole", whole_commented, True),
            ("items", items_commented, False),
        ):
            with self.subTest(case=label):
                code, _, err = run_body(body)
                self.assertEqual(code, 1)
                if missing_heading:
                    self.assertIn(
                        "heading ## Pre-Merge Verification Checklist is missing", err
                    )
                for item in items:
                    self.assertIn(f"checklist item {item.stem} is missing", err)

    def test_unterminated_html_comment_fails_with_line_number(self) -> None:
        """An unterminated HTML comment fails naming its 1-based line and hides later lines."""
        valid = make_body()
        trailing_line = len(valid.splitlines()) + 2
        code, _, err = run_body(valid + "\n<!-- trailing unclosed comment\n")
        self.assertEqual(code, 1)
        self.assertIn(f"unterminated HTML comment at line {trailing_line}", err)
        prefix = (
            "# Pull Request\n\n## Description\n\n<!--\nearlier\ncomment\n-->\n"
            "Visible text.\n\n"
        )
        mid_line = len(prefix.splitlines()) + 1
        checklist = "\n".join(default_items())
        mid_body = f"{prefix}<!-- unclosed\n## Pre-Merge Verification Checklist\n\n{checklist}\n"
        code_mid, _, err_mid = run_body(mid_body)
        self.assertEqual(code_mid, 1)
        self.assertIn(f"unterminated HTML comment at line {mid_line}", err_mid)
        self.assertIn("heading ## Pre-Merge Verification Checklist is missing", err_mid)

    def test_closing_fence_indented_four_spaces_does_not_close(self) -> None:
        """A closing fence indented four spaces does not close and reports the opening line."""
        valid = make_body()
        open_line = len(valid.splitlines()) + 2
        for fence in ("```", "~~~"):
            for indent in ("    ", "\t"):
                with self.subTest(fence=fence, indent=repr(indent)):
                    body = f"{valid}\n{fence}python\nx = 1\n{indent}{fence}\n"
                    code, _, err = run_body(body)
                    self.assertEqual(code, 1)
                    self.assertEqual(
                        err, f"pr-body: unclosed code fence opened on line {open_line}\n"
                    )
                    mid = make_body(
                        description=f"Text.\n\n{fence}\nhidden\n{indent}{fence}"
                    )
                    code_mid, _, err_mid = run_body(mid)
                    self.assertEqual(code_mid, 1)
                    self.assertIn("unclosed code fence opened on line", err_mid)
                    self.assertIn(
                        "heading ## Pre-Merge Verification Checklist is missing", err_mid
                    )

    def test_opening_fence_indented_four_spaces_is_not_a_fence(self) -> None:
        """An opening fence indented four spaces is not a fence, so later headings count for R1."""
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                unclosed_indented = make_body(
                    description=f"Indented code sample:\n\n    {fence}python\n    x = 1"
                )
                code_ok, _, err_ok = run_body(unclosed_indented)
                self.assertEqual(code_ok, 0, err_ok)
                dup_heading = make_body(
                    after=f"## Notes\n\n    {fence}markdown\n## Description\n    {fence}"
                )
                code_dup, _, err_dup = run_body(dup_heading)
                self.assertEqual(code_dup, 1)
                self.assertNotIn("unclosed code fence", err_dup)
                self.assertIn("heading ## Description is repeated", err_dup)

    def test_word_extended_stem_counts_as_missing_item(self) -> None:
        """Ticked lines extending a word-ending stem with word chars fail as missing that item."""
        cases = (
            (2, "- [x] 3D Tests includedness", "3D Tests included"),
            (
                0,
                f"- [x] Local verification passedly: `{pr_body.VERIFY_ALL_KEY}` (rc 0 at {HEAD[:7]})",
                "Local verification passed",
            ),
        )
        for index, line, stem in cases:
            with self.subTest(stem=stem):
                items = default_items()
                items[index] = line
                code, _, err = run_body(make_body(items=items))
                self.assertEqual(code, 1)
                self.assertIn(f"checklist item {stem} is missing", err)

    def test_uppercase_mixed_case_and_underscored_stale_commits_fail(self) -> None:
        """Uppercase, mixed-case and underscore-bounded stale hex tokens beside HEAD fail R4."""
        for token, expected in (
            ("DEADBEE", "deadbee"),
            ("DeadBee", "deadbee"),
            ("_deadbee1_", "deadbee1"),
        ):
            with self.subTest(token=token):
                items = default_items(f" (rc 0 at {HEAD[:7]}, prior {token})")
                code, _, err = run_body(make_body(items=items))
                self.assertEqual(code, 1)
                self.assertIn(
                    f"make verify-all line names {expected}, but the head is {HEAD[:12]}",
                    err,
                )

    def test_na_after_words_and_unticked_verify_all_stale_commit_fail(self) -> None:
        """Words right before `n/a:` fail R3, and an unticked verify-all `n/a:` with a stale SHA fails R4."""
        for index, line, stem in (
            (3, "- [ ] Agent contexts in sync: not n/a: reason", "Agent contexts in sync"),
            (
                2,
                "- [ ] 3D Tests included (Positive, Negative, Boundary) for public APIs n/a: x",
                "3D Tests included",
            ),
        ):
            with self.subTest(line=line):
                items = default_items()
                items[index] = line
                code, _, err = run_body(make_body(items=items))
                self.assertEqual(code, 1)
                self.assertIn(
                    f"checklist item {stem} is not ticked; tick it or state n/a: <reason>",
                    err,
                )
        items_unticked = default_items()
        items_unticked[0] = (
            f"- [ ] Local verification passed: `{pr_body.VERIFY_ALL_KEY}` "
            "— n/a: docs only, ran at deadbee"
        )
        code_stale, _, err_stale = run_body(make_body(items=items_unticked))
        self.assertEqual(code_stale, 1)
        self.assertIn(
            f"make verify-all line names deadbee, but the head is {HEAD[:12]}",
            err_stale,
        )
        self.assertNotIn("names no commit", err_stale)

    def test_r2_checks_description_by_name_and_four_space_heading_is_ignored(self) -> None:
        """R2 checks ## Description even after an earlier template heading; 4-space ## is not a heading."""
        tpl_text = (
            "## Context\n\n"
            "## Description\n\n"
            "## Pre-Merge Verification Checklist\n\n"
            f"- [ ] Local verification passed: `{pr_body.VERIFY_ALL_KEY}`\n"
        )
        empty_desc_body = (
            "## Context\n\nFilled context.\n\n"
            "## Description\n\n"
            "## Pre-Merge Verification Checklist\n\n"
            f"- [x] Local verification passed: `{pr_body.VERIFY_ALL_KEY}` (rc 0 at {HEAD[:7]})\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tpl_path = pathlib.Path(tmp) / "template.md"
            tpl_path.write_text(tpl_text, encoding="utf-8")
            code, _, err = run_body(empty_desc_body, template=tpl_path)
            self.assertEqual(code, 1)
            self.assertIn("Description section holds no text", err)
        four_space_body = make_body().replace("## Description", "    ## Description", 1)
        code_4s, _, err_4s = run_body(four_space_body)
        self.assertEqual(code_4s, 1)
        self.assertIn("heading ## Description is missing", err_4s)

    def test_backslash_escaped_backticks_and_comment_openers_fail(self) -> None:
        r"""Item 1 negative: `\`` never opens a code span and `\<!--` leaves stale commits visible."""
        escaped_ticks = default_items()
        escaped_ticks[0] = VERIFY_LINE + rf" \`<!-- rc 0 at {HEAD[:7]} -->\`"
        self.assertEqual(body_findings(make_body(items=escaped_ticks)), [NO_COMMIT_FINDING])
        escaped_lt = default_items()
        escaped_lt[0] = VERIFY_LINE + rf" rc 0 at {HEAD[:7]} \<!-- old deadbee -->"
        self.assertEqual(body_findings(make_body(items=escaped_lt)), [DEADBEE_FINDING])

    def test_stale_commit_on_indented_or_lazy_continuation_fails(self) -> None:
        """Item 2 negative: stale commits on indented, lazy and 1-space lazy continuations fail R4."""
        v_head = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        for cont in ("  rc 0 at deadbee", "rc 0 at deadbee", " rc 0 at deadbee"):
            with self.subTest(cont=cont):
                items = default_items()
                items[0] = f"{v_head}\n{cont}"
                self.assertEqual(body_findings(make_body(items=items)), [DEADBEE_FINDING])

    def test_code_span_stopped_by_blank_line_item_or_heading_leaves_comment_open(self) -> None:
        """Item 3 negative: backticks do not cross blank lines, sibling list items or headings."""
        after_body = make_body(after="Document `the\n\nliteral <!--` marker.")
        after_line = len(after_body.splitlines())
        self.assertEqual(
            body_findings(after_body),
            [f"unterminated HTML comment at line {after_line}"],
        )
        desc_body = make_body(description="Document `the\n\nliteral <!--` marker.")
        _, syntax = pr_body.strip_fences_and_comments(pr_body.split_lines_lf(desc_body))
        self.assertEqual(syntax, ["unterminated HTML comment at line 8"])
        _, tpl_items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        self.assertEqual(
            body_findings(desc_body),
            [
                "unterminated HTML comment at line 8",
                "heading ## Pre-Merge Verification Checklist is missing",
                *(f"checklist item {it.stem} is missing" for it in tpl_items),
            ],
        )
        items = default_items()
        items[3] = "- [ ] Agent contexts in sync: n/a: none `x"
        items[4] = (
            "- [ ] Commit messages adhere to Conventional Commits format: n/a: none <!-- ` z"
        )
        next_body = make_body(items=items)
        next_line = len(next_body.splitlines())
        self.assertEqual(
            body_findings(next_body),
            [f"unterminated HTML comment at line {next_line}"],
        )
        heading_body = make_body(after="a `x\n## h <!-- `")
        heading_line = len(heading_body.splitlines())
        self.assertEqual(
            body_findings(heading_body),
            [f"unterminated HTML comment at line {heading_line}"],
        )

    def test_unindented_fences_and_comments_end_checklist_entry(self) -> None:
        """Fences and HTML comment blocks below the content column put trailing text outside."""
        for suffix, inside in CHECKLIST_FENCE_COMMENT_CASES:
            if inside:
                continue
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    verify_item_findings(
                        f"{VERIFY_LINE} rc 0 at {HEAD[:7]}{suffix}rc 0 at deadbee"
                    ),
                    [],
                )
                self.assertEqual(
                    verify_item_findings(f"{VERIFY_LINE}{suffix}rc 0 at {HEAD[:7]}"),
                    [NO_COMMIT_FINDING],
                )

    def test_checklist_refuses_inline_html_and_disallowed_angles(self) -> None:
        """Checklist entries refuse inline tags, declarations, PIs, CDATA, email links and bad URI schemes."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        copilot = '<span title="<!--">old run at deadbee</span><span title="-->"></span>'
        suffixes = (
            f" {copilot}",
            " <br> ok",
            " </span> ok",
            ' <span\n  title="<!--">x</span>',
            " <?php x ?>",
            " <!DOCTYPE x>",
            " <![CDATA[x]]>",
            " <a@b.co>",
            " <ab:c d>",
            " <a:b>",
            f" <{'a' * 33}:b>",
            " ` <span>x",
        )
        for suffix in suffixes:
            with self.subTest(suffix=suffix):
                self.assertEqual(verify_item_findings(item + suffix), [refused_syntax(10)])

    def test_checklist_refuses_inline_html_on_continuations_and_subitems(self) -> None:
        """Inline HTML on a non-verify continuation line or inside a nested task sub-item is refused at its line."""
        with self.subTest(case="non_verify_continuation"):
            items = default_items()
            items[1] = f"{items[1]}\n  checked with <span>tag</span>"
            self.assertEqual(body_findings(make_body(items=items)), [refused_syntax(12)])
        with self.subTest(case="nested_task_subitem"):
            item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
            self.assertEqual(
                verify_item_findings(f"{item}\n  - [x] sub-item with <span>tag</span>"),
                [refused_syntax(11)],
            )


class Boundary(unittest.TestCase):
    """Exact token lengths, input size caps, CLI errors and bad templates."""

    def test_digit_commit_token_length_boundaries(self) -> None:
        """A 6-digit token after `at` is not a commit and a 41-digit run stays ignored."""
        code_6_only, _, err_6_only = run_body(
            make_body(items=default_items(" (rc 0 at 123456)"))
        )
        self.assertEqual(code_6_only, 1)
        self.assertIn("names no commit", err_6_only)
        d41 = "1" * 41
        code_41_only, _, err_41_only = run_body(
            make_body(items=default_items(f" (rc 0 at {d41})"))
        )
        self.assertEqual(code_41_only, 1)
        self.assertIn("names no commit", err_41_only)
        ignored_with_head = (
            f" (rc 0 at 123456, head {HEAD[:7]})",
            f" (rc 0 at {HEAD[:7]}, {d41})",
            f" (rc 0 at {d41}, head {HEAD[:7]})",
            f" (`{d41}`, head {HEAD[:7]})",
            f" (format: 1234567, sha256:1234567, `cmd` 1234567 `ok`, at {HEAD[:7]})",
        )
        for suffix in ignored_with_head:
            with self.subTest(suffix=suffix):
                code, _, err = run_body(make_body(items=default_items(suffix)))
                self.assertEqual(code, 0, err)
        for in_range in ("1" * 7, "9" * 40):
            with self.subTest(length=len(in_range)):
                code_bad, _, err_bad = run_body(
                    make_body(items=default_items(f" (rc 0 at {in_range}, head {HEAD[:7]})"))
                )
                self.assertEqual(code_bad, 1)
                self.assertIn(f"names {in_range}", err_bad)

    def test_fence_and_comment_coordination_boundaries(self) -> None:
        """Fenced <!-- leaves later sections visible; commented fence marker does not swallow them."""
        for fence in ("```", "~~~"):
            with self.subTest(fenced_comment=fence):
                desc = (
                    "Visible summary mentioning `<!--` inline.\n\n"
                    f"{fence}html\n<!-- unclosed comment inside fence\n"
                    f"## Pre-Merge Verification Checklist\n{fence}"
                )
                code, _, err = run_body(make_body(description=desc))
                self.assertEqual(code, 0, err)
            with self.subTest(commented_fence=fence):
                desc_cf = (
                    f"<!--\n{fence}markdown\nunclosed fence in comment\n-->\n"
                    "Visible prose after comment."
                )
                code_cf, _, err_cf = run_body(make_body(description=desc_cf))
                self.assertEqual(code_cf, 0, err_cf)

    def test_closing_fence_indented_zero_and_three_spaces_closes(self) -> None:
        """Closing fences indented 0 and 3 spaces close the fenced block; trailing text does not."""
        for fence in ("```", "~~~"):
            for indent in ("", "   "):
                with self.subTest(fence=fence, indent=len(indent)):
                    desc = (
                        "Prose before block.\n\n"
                        f"{fence}markdown\n## Description\n{indent}{fence}"
                    )
                    code, _, err = run_body(make_body(description=desc))
                    self.assertEqual(code, 0, err)
                    bad_close = (
                        "Prose before block.\n\n"
                        f"{fence}markdown\nx\n{indent}{fence} extra"
                    )
                    code_bad, _, err_bad = run_body(make_body(description=bad_close))
                    self.assertEqual(code_bad, 1)
                    self.assertIn("unclosed code fence", err_bad)

    def test_opening_fence_indented_three_spaces_is_a_fence(self) -> None:
        """An opening fence indented three spaces opens a fence that hides inner headings."""
        valid = make_body()
        open_line = len(valid.splitlines()) + 2
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                closed = make_body(
                    description=f"Prose.\n\n   {fence}markdown\n## Description\n{fence}"
                )
                code, _, err = run_body(closed)
                self.assertEqual(code, 0, err)
                wrapped = f"   {fence}markdown\n{valid}{fence}\n"
                code_wrap, _, err_wrap = run_body(wrapped)
                self.assertEqual(code_wrap, 1)
                self.assertIn("heading ## Description is missing", err_wrap)
                code_open, _, err_open = run_body(f"{valid}\n   {fence}python\nx = 1\n")
                self.assertEqual(code_open, 1)
                self.assertEqual(
                    err_open, f"pr-body: unclosed code fence opened on line {open_line}\n"
                )

    def test_closing_fence_run_length_with_trailing_tab_boundaries(self) -> None:
        """A longer closing run with a trailing tab closes; a shorter run with a tab does not."""
        valid = make_body()
        open_line = len(valid.splitlines()) + 2
        for ch in ("`", "~"):
            with self.subTest(char=ch):
                open4 = ch * 4
                longer5 = f"{ch * 5}\t"
                shorter3 = f"{ch * 3}\t"
                other4 = ("~" if ch == "`" else "`") * 4 + "\t"
                desc_ok = f"Prose.\n\n{open4}markdown\n## Description\n{longer5}"
                code_ok, _, err_ok = run_body(make_body(description=desc_ok))
                self.assertEqual(code_ok, 0, err_ok)
                for non_closing in (shorter3, other4):
                    code_unclosed, _, err_unclosed = run_body(
                        f"{valid}\n{open4}\n{non_closing}\n"
                    )
                    self.assertEqual(code_unclosed, 1)
                    self.assertEqual(
                        err_unclosed,
                        f"pr-body: unclosed code fence opened on line {open_line}\n",
                    )
                    fenced = f"{open4}markdown\n{non_closing}\n{valid}{open4}\n"
                    code_fenced, _, err_fenced = run_body(fenced)
                    self.assertEqual(code_fenced, 1)
                    self.assertIn("heading ## Description is missing", err_fenced)

    def test_head_token_length_boundaries(self) -> None:
        """6 hex chars and 41 hex chars fail to bind; 7 hex chars and all 40 bind."""
        for good in (HEAD[:7], HEAD):
            with self.subTest(good=len(good)):
                code, _, err = run_body(make_body(items=default_items(f" (rc 0 at {good})")))
                self.assertEqual(code, 0, err)
        for bad in (HEAD[:6], HEAD + "0"):
            with self.subTest(bad=len(bad)):
                code, _, err = run_body(make_body(items=default_items(f" (rc 0 at {bad})")))
                self.assertEqual(code, 1)
                self.assertIn("names no commit", err)

    def test_uppercase_and_mixed_case_head_token_boundaries(self) -> None:
        """7-char and 40-char uppercase hex tokens are recognised for head binding and stale checks."""
        for good in (HEAD[:7].upper(), HEAD[:12].upper(), "Efcf1f5", HEAD.upper()):
            with self.subTest(good=good):
                code, _, err = run_body(make_body(items=default_items(f" (rc 0 at {good})")))
                self.assertEqual(code, 0, err)
        for stale_tok in ("ABCDEF1", "A" * 40):
            with self.subTest(stale=len(stale_tok)):
                code_s, _, err_s = run_body(
                    make_body(items=default_items(f" (rc 0 at {HEAD[:7]}, {stale_tok})"))
                )
                self.assertEqual(code_s, 1)
                self.assertIn(f"names {stale_tok.lower()}", err_s)
        for non_token in (HEAD[:6].upper(), HEAD.upper() + "0"):
            with self.subTest(non_token=len(non_token)):
                code_n, _, err_n = run_body(
                    make_body(items=default_items(f" (rc 0 at {non_token})"))
                )
                self.assertEqual(code_n, 1)
                self.assertIn("names no commit", err_n)

    def test_stem_boundary_followers(self) -> None:
        """A checklist stem followed by end-of-line, `:` or space groups; `_` or digit does not."""
        for ok_line in (
            "- [x] 3D Tests included",
            "- [x] 3D Tests included: unit suite",
            "- [x] 3D Tests included unit suite",
        ):
            with self.subTest(ok_line=ok_line):
                items = default_items()
                items[2] = ok_line
                code, _, err = run_body(make_body(items=items))
                self.assertEqual(code, 0, err)
        for bad_line in ("- [x] 3D Tests included_extra", "- [x] 3D Tests included2"):
            with self.subTest(bad_line=bad_line):
                items = default_items()
                items[2] = bad_line
                code, _, err = run_body(make_body(items=items))
                self.assertEqual(code, 1)
                self.assertIn("checklist item 3D Tests included is missing", err)
        code_u, _, err_u = run_body(
            make_body(items=default_items(f" (rc 0 at 1234567_, head {HEAD[:7]})"))
        )
        self.assertEqual(code_u, 1)
        self.assertIn("names 1234567", err_u)

    def test_line_count_bound_2000_and_2001(self) -> None:
        """A 2000-line body is read; a 2001-line body exits 2."""
        base = make_body()
        base_lines = len(base.splitlines())
        at_bound = base + ("extra line\n" * (2000 - base_lines))
        self.assertEqual(len(at_bound.splitlines()), 2000)
        code, _, err = run_body(at_bound)
        self.assertEqual(code, 0, err)
        code_over, _, err_over = run_body(at_bound + "overflow\n")
        self.assertEqual(code_over, 2)
        self.assertTrue(err_over.startswith("pr-body: "), err_over)

    def test_byte_count_bound_65536_and_65537_utf8(self) -> None:
        """A 65536-byte UTF-8 body (with multi-byte chars) is read; 65537 bytes exits 2."""
        base = make_body(description="ä")
        remaining = 65536 - len(base.encode("utf-8"))
        at_bound = base + ("x" * (remaining - 1)) + "\n"
        self.assertEqual(len(at_bound.encode("utf-8")), 65536)
        code, _, err = run_body(at_bound)
        self.assertEqual(code, 0, err)
        over = base + ("x" * remaining) + "\n"
        self.assertEqual(len(over.encode("utf-8")), 65537)
        code_over, _, err_over = run_body(over)
        self.assertEqual(code_over, 2)
        self.assertTrue(err_over.startswith("pr-body: "), err_over)

    def test_malformed_head_and_cli_combinations_exit_2(self) -> None:
        """Short, uppercase, non-hex or newline-suffixed --head and invalid flag pairs exit 2."""
        for bad_head in (HEAD[:39], HEAD.upper(), HEAD[:39] + "g", HEAD + "\n"):
            with self.subTest(bad_head=bad_head):
                code, _, err = run_body(make_body(), head=bad_head)
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith("pr-body: "), err)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "x.md"
            path.write_text(make_body(), encoding="utf-8")
            for argv in ([], ["--body-file", str(path)], ["--event", str(path), "--head", HEAD]):
                with self.subTest(argv=argv):
                    code, _, err = run_cli(argv)
                    self.assertEqual(code, 2)
                    self.assertTrue(err.startswith("pr-body: "), err)

    def test_malformed_event_files_and_missing_body_file_exit_2(self) -> None:
        """Missing files, invalid JSON and event payloads lacking required keys exit 2."""
        code_missing, _, err_missing = run_cli(["--body-file", "/nonexistent/pr-body-test.md", "--head", HEAD])
        self.assertEqual(code_missing, 2)
        self.assertTrue(err_missing.startswith("pr-body: "))
        bad_events = (
            "{not json",
            "[]",
            "{}",
            json.dumps({"pull_request": "not-an-object"}),
            json.dumps({"pull_request": {"head": {"sha": HEAD}}}),
            json.dumps({"pull_request": {"body": 42, "head": {"sha": HEAD}}}),
            json.dumps({"pull_request": {"body": "", "head": {}}}),
            json.dumps({"pull_request": {"body": "", "head": {"sha": "short"}}}),
        )
        with tempfile.TemporaryDirectory() as tmp:
            event_path = pathlib.Path(tmp) / "event.json"
            for index, content in enumerate(bad_events):
                with self.subTest(case=index):
                    event_path.write_text(content, encoding="utf-8")
                    code, _, err = run_cli(["--event", str(event_path)])
                    self.assertEqual(code, 2)
                    self.assertTrue(err.startswith("pr-body: "), err)

    def test_deeply_nested_and_surrogate_event_json_exit_2_without_traceback(self) -> None:
        """Event JSON whose decoder raises RecursionError or that holds a lone surrogate in body or sha exits 2 cleanly.

        The RecursionError is injected: the depth that triggers it depends on the stack limit of the host. The two
        surrogate cases run the real decoder.
        """
        too_deep = patch.object(pr_body.json, "loads", side_effect=RecursionError("injected"))
        surrogate_body = '{"pull_request": {"body": "\\ud800", "head": {"sha": "' + HEAD + '"}}}'
        surrogate_sha = '{"pull_request": {"body": "ok", "head": {"sha": "\\ud800"}}}'
        cases = (
            ("nested", "{}", "invalid JSON (injected)", too_deep),
            ("body_surrogate", surrogate_body, "pull_request.body", nullcontext()),
            ("sha_surrogate", surrogate_sha, "pull_request.head.sha", nullcontext()),
        )
        with tempfile.TemporaryDirectory() as tmp:
            event_path = pathlib.Path(tmp) / "event.json"
            for label, raw_json, needle, decoder in cases:
                with self.subTest(case=label):
                    event_path.write_bytes(raw_json.encode("ascii"))
                    with decoder as loads:
                        code, out, err = run_cli(["--event", str(event_path)])
                    if loads is not None:
                        loads.assert_called_once()
                    self.assertEqual(code, 2, err)
                    self.assertEqual(out, "")
                    self.assertTrue(err.startswith("pr-body: "), err)
                    self.assertNotIn("Traceback", err)
                    self.assertIn(needle, err)

    def _assert_bad_templates_exit_2(self, bad_templates: tuple[str, ...]) -> None:
        """Write each candidate template to a temporary file and assert CLI exits 2."""
        with tempfile.TemporaryDirectory() as tmp:
            tpl = pathlib.Path(tmp) / "template.md"
            for index, text in enumerate(bad_templates):
                with self.subTest(case=index):
                    tpl.write_text(text, encoding="utf-8")
                    code, _, err = run_body(make_body(), template=tpl)
                    self.assertEqual(code, 2, err)
                    self.assertTrue(err.startswith("pr-body: "), err)

    def test_bad_templates_exit_2(self) -> None:
        """A template missing/repeating/misordering ## headings or holding an unclosed fence/comment exits 2."""
        real = pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        bad_templates = (
            "# Pull Request\nNo level-two headings here.\n",
            real + "\n## Description\n",
            f"## Pre-Merge Verification Checklist\n\n- [ ] Check: `{pr_body.VERIFY_ALL_KEY}`\n\n## Description\n",
            f"## Notes\n\n## Pre-Merge Verification Checklist\n\n- [ ] Check: `{pr_body.VERIFY_ALL_KEY}`\n\n## Description\n",
            f"## Notes\n\n## Pre-Merge Verification Checklist\n\n- [ ] Check: `{pr_body.VERIFY_ALL_KEY}`\n",
            real + "\n```python\nx = 1\n",
            real + "\n<!-- unclosed\n",
        )
        self._assert_bad_templates_exit_2(bad_templates)

    def test_template_item_rules_exit_2(self) -> None:
        """Templates with 0 or 2 head-bound items, repeated/prefix stems or an empty stem exit 2."""
        real = pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        bad_templates = (
            real.replace(pr_body.VERIFY_ALL_KEY, "pytest"),
            real + f"- [ ] Second gate run: `{pr_body.VERIFY_ALL_KEY}`\n",
            real + "- [ ] 3D Tests included: unit suite\n",
            real + "- [ ] 3d tests: unit suite\n",
            real + "- [ ] Commit messages adhere to Conventional Commits format strictly\n",
            real + "- [ ] : x\n",
        )
        self._assert_bad_templates_exit_2(bad_templates)

    def test_escaped_backtick_before_real_code_span_exposes_comment_text(self) -> None:
        r"""Item 1 boundary: `\`x` <!-- deadbee --> y`` joins `x` to a span; `\``<!-- deadbee -->`` exposes `deadbee`."""
        cases = (
            (rf" rc 0 at {HEAD[:7]} \`x` <!-- deadbee --> y`", [MARKUP_FINDING]),
            (rf" rc 0 at {HEAD[:7]} \``<!-- deadbee -->`", [DEADBEE_FINDING]),
        )
        for suffix, expected in cases:
            with self.subTest(suffix=suffix):
                items = default_items()
                items[0] = VERIFY_LINE + suffix
                self.assertEqual(body_findings(make_body(items=items)), expected)

    def test_checklist_continuation_stop_boundaries(self) -> None:
        """Item 2 boundary: blank+1-space, block quotes, ordered items and comment-blank lines end the entry."""
        suffixes = (
            f"\n\n rc 0 at {HEAD[:7]}",
            f"\n\nrc 0 at {HEAD[:7]}",
            f"\n> rc 0 at {HEAD[:7]}",
            f"\n1. rc 0 at {HEAD[:7]}",
            f"\n<!-- hidden -->\nrc 0 at {HEAD[:7]}",
            f"\n---\nrc 0 at {HEAD[:7]}",
        )
        for suffix in suffixes:
            with self.subTest(suffix=suffix):
                items = default_items()
                items[0] = VERIFY_LINE + suffix
                self.assertEqual(body_findings(make_body(items=items)), [NO_COMMIT_FINDING])
        nested = default_items()
        nested[0] = VERIFY_LINE
        nested[1] = f"  - [x] No new HISS / NASA Power-of-10 infractions (rc 0 at {HEAD[:7]})"
        self.assertEqual(body_findings(make_body(items=nested)), [NO_COMMIT_FINDING])

    def test_multiline_lazy_checklist_span_and_normalised_commit_tokens(self) -> None:
        """Item 3 boundary: lazy-line checklist spans pass and `commit_tokens` normalises span spaces."""
        items = default_items()
        items[1] = "- [x] No new HISS / NASA Power-of-10 infractions `x\ny <!-- ` z"
        self.assertEqual(body_findings(make_body(items=items)), [])
        self.assertEqual(pr_body.commit_tokens("rc 0 at ` 7654321 `"), ["7654321"])
        self.assertEqual(pr_body.commit_tokens("rc 0 at `\n7654321\n`"), ["7654321"])
        self.assertEqual(pr_body.commit_tokens("rc 0 at `\n7654321`"), [])
        self.assertEqual(pr_body.commit_tokens(r"rc 0 at \`7654321\`"), [])
        stale_7654321 = (
            f"make verify-all line names 7654321, but the head is {HEAD[:12]}; "
            "re-run and restate it for the head"
        )
        for span in ("` 7654321 `", "`\n  7654321\n  `"):
            with self.subTest(span=span):
                r4_items = default_items()
                r4_items[0] = f"{VERIFY_LINE} rc 0 at {HEAD[:7]} {span}"
                self.assertEqual(body_findings(make_body(items=r4_items)), [stale_7654321])

    def test_fence_and_comment_checklist_entry_boundaries(self) -> None:
        """Unindented text after fences/comments and same-line text after `<!--` stay outside."""
        for suffix in ("\n```\n```\n", "\n  ```\n  ```\n", "\n  <!-- c -->\n"):
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    verify_item_findings(f"{VERIFY_LINE}{suffix}rc 0 at deadbee"),
                    [NO_COMMIT_FINDING],
                )
        self.assertEqual(
            verify_item_findings(f"{VERIFY_LINE}\n<!-- c --> rc 0 at {HEAD[:7]}"),
            [NO_COMMIT_FINDING],
        )
        comment_para = make_body(after="a `x\n<!-- `")
        comment_line = len(comment_para.splitlines())
        self.assertEqual(
            body_findings(comment_para),
            [f"unterminated HTML comment at line {comment_line}"],
        )

    def test_checklist_inline_angle_and_autolink_scheme_boundaries(self) -> None:
        """Verify 1/2/32/33 scheme lengths, trailing `<`, `</`, `<! `, control bytes and first-line reporting."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        scheme32 = "a" + "b0+-." * 6 + "z"
        scheme_cases = (
            ("a", [refused_syntax(10)]),
            ("ab", []),
            (scheme32, []),
            ("a" * 33, [refused_syntax(10)]),
        )
        for scheme, expected in scheme_cases:
            with self.subTest(scheme_len=len(scheme)):
                self.assertEqual(verify_item_findings(f"{item} <{scheme}:x>"), expected)
        for ok_tail in (" <", " <\n  ok"):
            with self.subTest(ok_tail=ok_tail):
                self.assertEqual(verify_item_findings(item + ok_tail), [])
        for bad_tail in (" </", " </3", " <! ", " <! x", " <ab:x\x1f>", " <ab:x\x7f>"):
            with self.subTest(bad_tail=bad_tail):
                self.assertEqual(verify_item_findings(item + bad_tail), [refused_syntax(10)])
        items = default_items()
        items[1] = f"{items[1]} <br>"
        items[3] = f"{items[3]} <span>x</span>"
        self.assertEqual(body_findings(make_body(items=items)), [refused_syntax(11)])
        self.assertEqual(
            verify_item_findings(f"{item}\n  first <br>\n  second <span>x</span>"),
            [refused_syntax(11)],
        )


def pin_int_digit_limit(case: unittest.TestCase, limit: int) -> None:
    """Pin CPython's int-to-str digit limit for `case` and restore it on cleanup."""
    if not hasattr(sys, "set_int_max_str_digits"):
        return
    case.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
    sys.set_int_max_str_digits(limit)


class EventCLI(unittest.TestCase):
    """Exercise JSON input and the expected-head check through the CLI."""

    def test_matching_head_checks_passing_and_failing_bodies(self) -> None:
        """Equal heads produce the ordinary pass or finding for the body."""
        self.assertEqual(
            run_event(make_body(), "--expect-head", HEAD),
            (0, f"pr-body: ok (head {HEAD[:12]})\n", ""),
        )
        self.assertEqual(
            run_event("", "--expect-head", HEAD),
            (1, "", "pr-body: body is empty\n"),
        )

    def test_mismatched_head_skips_body(self) -> None:
        """A superseded run exits 0 without checking a failing or oversized body."""
        for live in ("a" * 40, HEAD[:-1] + "d"):
            with self.subTest(live=live):
                message = (
                    f"pr-body: superseded: live head {live[:12]}, run head {HEAD[:12]}; "
                    "the run for the live head checks the body"
                )
                self.assertEqual(run_event("", "--expect-head", HEAD, head=live), (0, message + "\n", ""))
                self.assertEqual(
                    run_event("x" * 65537, "--expect-head", HEAD, head=live, actions=True),
                    (0, f"{message}\n::notice title=PR body::{message}\n", ""),
                )

    def test_expect_head_refuses_body_file_mode(self) -> None:
        """Combining an expected head and a body file is a usage error."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "body.md"
            path.write_text(make_body(), encoding="utf-8")
            result = run_cli(["--body-file", str(path), "--head", HEAD, "--expect-head", HEAD])
        self.assertEqual(result, (2, "", "pr-body: --expect-head requires --event\n"))

    def test_expect_head_refuses_malformed_sha(self) -> None:
        """The expected SHA must be exactly 40 lowercase hex characters."""
        for bad in (HEAD[:39], HEAD.upper(), HEAD[:39] + "g", HEAD + "\n"):
            with self.subTest(head=bad):
                self.assertEqual(
                    run_event(make_body(), "--expect-head", bad),
                    (2, "", "pr-body: --expect-head must be exactly 40 lowercase hex characters\n"),
                )

    def test_event_preserves_trailing_lf_at_byte_limit(self) -> None:
        """A JSON body ending in LF passes at 65536 UTF-8 bytes and fails at 65537."""
        base = make_body(description="ä")
        remaining = 65536 - len(base.encode("utf-8"))
        at_limit = base + "x" * (remaining - 1) + "\n"
        over_limit = base + "x" * remaining + "\n"
        self.assertEqual(run_event(at_limit), (0, f"pr-body: ok (head {HEAD[:12]})\n", ""))
        self.assertEqual(
            run_event(over_limit), (2, "", "pr-body: body is 65537 bytes, limit is 65536\n")
        )

    def test_json_integer_body_at_digit_limit(self) -> None:
        """A 4300-digit integer body parses as JSON and fails the pull_request.body type check."""
        pin_int_digit_limit(self, 4300)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "event.json"
            path.write_text(
                f'{{"pull_request": {{"body": {"1" * 4300}, "head": {{"sha": "{HEAD}"}}}}}}',
                encoding="utf-8",
            )
            self.assertEqual(
                run_cli(["--event", str(path)]),
                (2, "", f"pr-body: {path}: pull_request.body must be a string or null\n"),
            )

    @unittest.skipUnless(
        hasattr(sys, "set_int_max_str_digits"),
        "requires CPython 3.10.7 / 3.11 int_max_str_digits limit",
    )
    def test_json_integer_body_above_digit_limit(self) -> None:
        """A 4301-digit integer body exceeds the pinned 4300-digit limit as invalid JSON."""
        pin_int_digit_limit(self, 4300)
        with self.assertRaises(ValueError) as limit_error:
            int("1" * 4301)
        message = str(limit_error.exception)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "event.json"
            path.write_text(
                f'{{"pull_request": {{"body": {"1" * 4301}, "head": {{"sha": "{HEAD}"}}}}}}',
                encoding="utf-8",
            )
            self.assertEqual(
                run_cli(["--event", str(path)]),
                (2, "", f"pr-body: {path}: invalid JSON ({message})\n"),
            )


class BlockStructure(unittest.TestCase):
    """Compare exact checker findings for the measured CommonMark blocks."""

    def test_checklist_fences_use_the_container_columns(self) -> None:
        """A fence's own container sets its opening, closing and termination columns."""
        cases = (
            ("\n    ~~~", "", 11, False),
            ("\n     ~~~", "", 11, False),
            ("\n    ```", "", 11, False),
            ("\n\t~~~", "", 11, False),
            ("\n     ~~~\n      ", "\n  ~~~", 0, False),
            ("\n    ~~~\n  ", "\n  ~~~\n  visible", 0, False),
            ("\n    ~~~\n  ~~~\n  ", "", 0, True),
            ("\n~~~\n", "\n~~~", 0, False),
            ("\n~~~\n~~~\n  ", "", 0, False),
        )
        self._check_verify_tokens(cases)

    def test_checklist_indented_and_nested_code(self) -> None:
        """Quotes, sublists and tab stops affect whether a token is in a code block."""
        cases = (
            ("\n  > ~~~", "", 11, False),
            ("\n  >     ", "", 0, False),
            ("\n  - ~~~", "", 11, False),
            ("\n    - ~~~", "", 11, False),
            ("\n  > ~~~\n  > ", "\n  > ~~~", 0, False),
            ("\n  - ~~~\n    ", "\n    ~~~", 0, False),
            ("\n  -     ", "", 0, False),
            ("\n\n      ", "", 0, False),
            ("\n\n        ", "", 0, False),
            ("\n\n\t  ", "", 0, False),
            ("\n      ", "", 0, True),
            ("\n\n     ", "", 0, True),
            ("\n\n      ~~~\n      ", "", 0, False),
            ("\n\n      hidden\n  ", "", 0, True),
            ("\n  > ", "", 0, True),
            ("\n  - ", "", 0, True),
        )
        self._check_verify_tokens(cases)

    def test_checklist_reference_definition_only_at_paragraph_start(self) -> None:
        """Accept reference-like continuation text (CommonMark 4.7) and refuse paragraph-starting definitions; outside the verify entry both plain and lazy continuations pass."""
        v_head = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        continuations = (
            ("\n  Example `literal\n  [example]: /path`", []),
            ("\n  [example]: /path", [MARKUP_FINDING]),
            ("\n[example]: /path", [MARKUP_FINDING]),
        )
        for cont, expected in continuations:
            with self.subTest(continuation=cont):
                self.assertEqual(verify_item_findings(v_head + cont), expected)
        for cont in ("\n  [example]: /path", "\n[example]: /path"):
            with self.subTest(other_entry=cont):
                items = default_items()
                items[1] += cont
                self.assertEqual(body_findings(make_body(items=items)), [])
        for suffix, line in (
            ("\n\n  [example]: /path", 12),
            ("\n  - [x] note\n\n    [example]: /path", 13),
            ("\n  ~~~\n  ~~~\n  [example]: /path", 13),
        ):
            with self.subTest(refused=suffix):
                self.assertEqual(
                    verify_item_findings(v_head + suffix),
                    [f"unsupported checklist syntax at line {line}; use Markdown prose or a fenced block"],
                )

    def test_template_checklist_ignores_code_and_continuations(self) -> None:
        """Read template items only from list-item paragraph starts, keeping empty-stem and nested rules."""
        real = pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        _, real_items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        extra_item = pr_body.ChecklistItem("A check", False)
        ok_pass = (0, f"pr-body: ok (head {HEAD[:12]})\n", "")
        ignored_cases = (
            ("indented_after_blank", "\nSample note.\n\n    - [ ] Sample only\n", real_items, default_items()),
            ("fenced_block", "\n```markdown\n- [ ] Sample only\n```\n", real_items, default_items()),
            ("lazy_continuation", "\nSample note.\n    - [ ] Sample only\n", real_items, default_items()),
            (
                "indented_in_item",
                "\n- [ ] A check\n\n      - [ ] Sample only\n",
                (*real_items, extra_item),
                [*default_items(), "- [x] A check"],
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            tpl = pathlib.Path(tmp) / "template.md"
            for label, block, expected_items, body_items in ignored_cases:
                with self.subTest(case=label):
                    tpl_text = real + block
                    tpl.write_text(tpl_text, encoding="utf-8")
                    self.assertEqual(pr_body.parse_template(tpl)[1], expected_items)
                    self.assertEqual(run_body(make_body(items=body_items), template=tpl), ok_pass)
                    raw_lines = pr_body.split_lines_lf(tpl_text)
                    blocks, _, _ = pr_body._read_blocks(raw_lines)
                    self.assertEqual(
                        [ln for ln in pr_body._checklist_view(raw_lines, blocks) if "Sample only" in ln],
                        [],
                    )
            tpl.write_text(real + "- [ ]\n", encoding="utf-8")
            self.assertEqual(
                run_body(make_body(), template=tpl),
                (2, "", f"pr-body: {tpl}: template checklist item has an empty stem\n"),
            )
            tpl.write_text(real + "  - [ ] Sub\n", encoding="utf-8")
            self.assertEqual(
                pr_body.parse_template(tpl)[1], (*real_items, pr_body.ChecklistItem("Sub", False))
            )
            self.assertEqual(
                run_body(make_body(), template=tpl),
                (1, "", "pr-body: checklist item Sub is missing\n"),
            )
            self.assertEqual(
                run_body(make_body(items=[*default_items(), "  - [x] Sub"]), template=tpl),
                ok_pass,
            )

    def test_checklist_tabs_after_marker(self) -> None:
        """Accept a tab after `]` in body task entries and template items while keeping stem and head checks."""
        items = default_items()
        items[2] = "- [x]\t3D Tests included (Positive, Negative, Boundary) for public APIs"
        self.assertEqual(body_findings(make_body(items=items)), [])
        stale_tab = f"- [x]\tLocal verification passed: `{pr_body.VERIFY_ALL_KEY}` (rc 0 at deadbee)"
        self.assertEqual(verify_item_findings(stale_tab), [DEADBEE_FINDING])
        empty_tab = default_items()
        empty_tab[2] = "- [x]\t"
        self.assertEqual(
            body_findings(make_body(items=empty_tab)),
            ["checklist item 3D Tests included is missing"],
        )
        real = pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        _, real_items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        with tempfile.TemporaryDirectory() as tmp:
            tpl = pathlib.Path(tmp) / "template.md"
            tpl.write_text(real + "- [ ]\tExtra stem\n", encoding="utf-8")
            self.assertEqual(
                pr_body.parse_template(tpl)[1],
                (*real_items, pr_body.ChecklistItem("Extra stem", False)),
            )

    def test_empty_list_item_indented_blank_line_pins(self) -> None:
        """Two spaces after `-` keep the item open per cmark `parse_node_item_prefix` and GitHub's render."""
        nested_verify = f"    {VERIFY_LINE} (rc 0 at {HEAD[:7]})"
        open_items = [f"-\n  \n{nested_verify}", *default_items()[1:]]
        self.assertEqual(body_findings(make_body(items=open_items)), [])
        closed_items = [f"-\n\n{nested_verify}", *default_items()[1:]]
        self.assertEqual(
            body_findings(make_body(items=closed_items)),
            ["checklist item Local verification passed is missing"],
        )

    def _check_verify_tokens(self, cases: tuple[tuple[str, str, int, bool], ...]) -> None:
        """Assert each row both with the head hidden and with a planted stale token."""
        for before, after, fence_line, visible in cases:
            syntax = [f"unclosed code fence opened on line {fence_line}"] if fence_line else []
            credit = VERIFY_LINE + before + f"rc 0 at {HEAD[:7]}" + after
            stale = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}" + before + "deadbee" + after
            with self.subTest(fragment=before, ending=after, mode="credit"):
                self.assertEqual(
                    verify_item_findings(credit), syntax + ([] if visible else [NO_COMMIT_FINDING]),
                )
            with self.subTest(fragment=before, ending=after, mode="stale"):
                self.assertEqual(
                    verify_item_findings(stale), syntax + ([DEADBEE_FINDING] if visible else []),
                )

    def test_list_marker_paragraph_interruption(self) -> None:
        """Only eligible markers interrupt a paragraph whose containers still match."""
        cases = (
            ("a `x\n2. <!-- y` z", 0, False),
            ("a `x\n2) <!-- y` z", 0, False),
            ("a `x\n10. <!-- y` z", 0, False),
            ("a `x\n1. <!-- y` z", 7, False),
            ("a `x\n1) <!-- y` z", 7, False),
            ("a `x\n- <!-- y` z", 7, False),
            ("a `x\n-\n<!-- y` z", 8, True),
            ("a `x\n1.\n<!-- y` z", 8, True),
            ("a `x\n2.\n<!-- y` z", 8, True),
            ("a `x\n   2. <!-- y` z", 0, False),
            ("1. a `x\n2. <!-- y` z", 7, False),
            ("- a `x\n2. <!-- y` z", 7, False),
            ("> a `x\n2. <!-- y` z", 7, False),
            ("1. a\n\n   b `x\n2. <!-- y` z", 9, False),
            ("1. a `x\n   2. <!-- y` z", 0, False),
            ("- a `x\n  2. <!-- y` z", 0, False),
            ("- a `x\n  1. <!-- y` z", 7, False),
            ("> a `x\n> 2. <!-- y` z", 0, False),
            ("> a `x\n> 1. <!-- y` z", 7, False),
            ("a `x\n    2. <!-- y` z", 0, False),
            ("a `x\n* <!-- y` z", 7, False),
            ("a `x\n+ <!-- y` z", 7, False),
            ("a `x\n2.<!-- y` z", 0, False),
            ("a `x\n0. <!-- y` z", 0, False),
            ("a `x\n01. <!-- y` z", 7, False),
        )
        _, items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        missing = [
            "heading ## Pre-Merge Verification Checklist is missing",
            *(f"checklist item {item.stem} is missing" for item in items),
        ]
        for description, comment_line, hides_checklist in cases:
            with self.subTest(description=description):
                expected = [f"unterminated HTML comment at line {comment_line}"] if comment_line else []
                self.assertEqual(
                    body_findings(make_body(description=description)),
                    [*expected, *(missing if hides_checklist else [])],
                )

    def test_description_requires_text_after_block_markers(self) -> None:
        """Empty containers, headings and thematic breaks provide no Description text."""
        empty = ["Description section holds no text"]
        cases = (
            ("---", empty), ("***", empty), ("___", empty), ("- - -", empty),
            (" ---", empty), ("-", empty), ("1.", empty), (">", empty),
            ("#", empty), ("###", empty), ("- [ ]", []), ("* * *", empty),
            ("===", []), ("text\n\n---\n\nmore", []), ("---\n\ntext", []),
            ("text\n\n---", []), ("<!-- c -->\n---", empty), ("> ---", empty),
            ("- ---", empty), ("`---`", []), (r"\---", []),
            ("#\n\n---", empty), ("> \n>", empty), ("x", []),
            ("### Text ###", []), ("- > ***", empty),
        )
        for description, expected in cases:
            with self.subTest(description=description):
                self.assertEqual(body_findings(make_body(description=description)), expected)

    def test_checklist_waiver_requires_visible_text(self) -> None:
        """Only visible entry text can supply the reason for an unchecked task."""
        missing_reason = ["checklist item 3D Tests included is not ticked; tick it or state n/a: <reason>"]
        cases = (
            ("\n  n/a: no API change", []),
            ("\n    ~~~\n    n/a: no API change\n  ~~~", missing_reason),
            ("\n\n      n/a: no API change", missing_reason),
            ("\n  >     n/a: no API change", missing_reason),
        )
        for suffix, expected in cases:
            with self.subTest(suffix=suffix):
                items = default_items()
                items[2] = "- [ ] 3D Tests included:" + suffix
                self.assertEqual(body_findings(make_body(items=items)), expected)

    def test_checklist_comment_block_masks_trailing_comments(self) -> None:
        """Refuse non-whitespace tails on task-owned comment blocks at their closing line."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        cases = (
            ("<!-- c --> <!-- deadbee -->", [refused_syntax(11)]),
            ("<!-- c --> <!-- z --> deadbee", [refused_syntax(11)]),
            ("<!-- c --> <!-- deadbee", [refused_syntax(11)]),
        )
        for fragment, expected in cases:
            with self.subTest(fragment=fragment):
                self.assertEqual(verify_item_findings(f"{item}\n  {fragment}"), expected)

    def test_numeric_code_span_in_checklist_quote(self) -> None:
        """A numeric commit in a multiline quote span uses the quote's text columns."""
        stale = f"make verify-all line names 7654321, but the head is {HEAD[:12]}; re-run and restate it for the head"
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        self.assertEqual(verify_item_findings(item + "\n  > note `\n  > 7654321\n  > `"), [stale])

    def test_checklist_refuses_unsupported_block_syntax(self) -> None:
        """Fail closed on opaque markup with an actionable diagnostic and no stale credit."""
        cases = (
            ("\n  <script>deadbee</script>", 11),
            ("\n\n  [link]: deadbee", 12),
            ("\n\n  [link\n  title]: deadbee", 12),
        )
        for suffix, line in cases:
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    verify_item_findings(f"{VERIFY_LINE} rc 0 at {HEAD[:7]}{suffix}"),
                    [f"unsupported checklist syntax at line {line}; use Markdown prose or a fenced block"],
                )

    def test_markdown_container_depth_limit(self) -> None:
        """Accept 32 nested containers and refuse the 33rd on its opening line."""
        for depth, expected in (
            (32, []),
            (33, ["Markdown syntax exceeds 32 containers at line 6; reduce nesting"]),
        ):
            with self.subTest(depth=depth):
                self.assertEqual(body_findings(make_body(description="> " * depth + "text")), expected)


class WorkflowStep(NamedTuple):
    """Parsed step fields from .github/workflows/pr-body.yml."""

    name: str
    step_id: str
    step_if: str
    uses: str
    with_map: dict[str, str]
    env_map: dict[str, str]
    run_text: str


def _workflow_permissions(lines: list[str]) -> dict[str, str]:
    """Extract the top-level permissions mapping from a workflow file."""
    perms: dict[str, str] = {}
    inside = False
    for line in lines:
        if not line.strip() or line.lstrip(" ").startswith("#"):
            continue
        if not line.startswith(" "):
            inside = line.strip() == "permissions:"
            if line.startswith("permissions:") and line.strip() != "permissions:":
                perms["_inline"] = line
            continue
        if inside:
            indent = len(line) - len(line.lstrip(" "))
            key, sep, val = line.strip().partition(":")
            if indent != 2 or not sep or not val.strip():
                perms["_malformed"] = line
            else:
                perms[key.strip()] = val.strip()
    return perms


def _apply_step_key(
    key: str,
    val: str,
    fields: dict[str, str],
    run_lines: list[str],
) -> str:
    """Apply an 8-space step key-value pair and return the next parser mode."""
    if key in ("with", "env") and not val:
        return key
    if key == "run":
        if val in ("|", "|-", "|+", ">", ">-", ">+"):
            return "run"
        run_lines.append(val)
        return ""
    fields[key] = val
    return ""


def _parse_step(raw_lines: list[str]) -> WorkflowStep:
    """Parse one 6-space `- ` workflow step item into a WorkflowStep."""
    norm = ["        " + raw_lines[0][8:], *raw_lines[1:]]
    fields: dict[str, str] = {}
    submaps: dict[str, dict[str, str]] = {"with": {}, "env": {}}
    run_lines: list[str] = []
    mode = ""
    for line in norm:
        indent = len(line) - len(line.lstrip(" "))
        if mode == "run" and (not line.strip() or indent >= 10):
            run_lines.append(line[10:] if indent >= 10 else "")
            continue
        if mode == "run":
            mode = ""
        if not line.strip() or line.lstrip(" ").startswith("#"):
            continue
        if indent == 8 and ":" in line:
            key, _, val = line[8:].partition(":")
            mode = _apply_step_key(key.strip(), val.strip(), fields, run_lines)
        elif indent == 10 and mode in submaps and ":" in line:
            sub_k, _, sub_v = line[10:].partition(":")
            submaps[mode][sub_k.strip()] = sub_v.strip()
    return WorkflowStep(
        name=fields.get("name", ""),
        step_id=fields.get("id", ""),
        step_if=fields.get("if", ""),
        uses=fields.get("uses", ""),
        with_map=submaps["with"],
        env_map=submaps["env"],
        run_text="\n".join(run_lines),
    )


# The exact job-level condition of pr-body.yml: only pull requests opened by the login renovate[bot] are skipped
# (decision fae-renovate-pr-body-scope-20261209); every other author keeps the check. GitHub ignores case when it
# compares strings in an expression; logins are unique regardless of case. A draft is stopped by step 0.
JOB_CONDITION = "    if: github.event.pull_request.user.login != 'renovate[bot]'"


# Compared: the lines between `  pr-body:` and `    steps:` must equal JOB_LINES exactly, and every non-blank line
# after `    steps:` (comments included) must be indented by at least 6 spaces, so no job key, further job or
# top-level key follows the steps. Lines above `  pr-body:` are not compared here.
JOB_LINES = ("    name: PR body check", JOB_CONDITION, "    runs-on: ubuntu-26.04", "    timeout-minutes: 5")


def _job_line_faults(lines: list[str]) -> list[str]:
    """Report a wrong condition before runs-on, and once any other job-line difference or key after the steps."""
    faults: list[str] = []
    seen = list(lines)
    runs_on = [i for i, line in enumerate(lines) if line.startswith("    runs-on:")]
    if len(runs_on) != 1 or runs_on[0] == 0:
        faults.append("expected exactly one runs-on line after job-level if")
    elif lines[runs_on[0] - 1] != JOB_CONDITION:
        faults.append("missing job-level author condition before runs-on")
        seen[runs_on[0] - 1] = JOB_CONDITION
    job: list[str] = []
    after: list[str] = []
    if "  pr-body:" in seen and "    steps:" in seen:
        steps_at = seen.index("    steps:")
        job = seen[seen.index("  pr-body:") + 1 : steps_at]
        after = seen[steps_at + 1 :]
    outside = any(line.strip() and len(line) - len(line.lstrip(" ")) < 6 for line in after)
    if tuple(job) != JOB_LINES or outside:
        faults.append("pr-body job lines differ from the expected keys")
    return faults


def _parse_workflow_steps(lines: list[str]) -> tuple[list[WorkflowStep], list[str]]:
    """Verify the job lines and the exact draft stop as step 0, then parse the steps under `    steps:`.

    A missing draft stop is reported once and its expected lines stand in, so later step indices stay aligned."""
    faults = _job_line_faults(lines)
    if "    steps:" not in lines:
        return [], [*faults, "missing steps: block"]
    steps_idx = lines.index("    steps:")
    preamble: list[str] = []
    buckets: list[list[str]] = []
    for step_line in lines[steps_idx + 1 :]:
        if step_line.startswith("      - "):
            buckets.append([step_line])
        elif buckets:
            buckets[-1].append(step_line)
        else:
            preamble.append(step_line)
    draft_stop = list(DRAFT_STOP_STEP_LINES)
    if not buckets or buckets[0] != draft_stop:
        faults.append("step 0 draft stop")
    if not buckets or buckets[0][0] != draft_stop[0]:
        buckets.insert(0, draft_stop)
    later = itertools.chain(preamble, *buckets[1:])
    faults.extend("step mentions draft" for line in later if "draft" in line.lower())
    return [_parse_step(bucket) for bucket in buckets], faults


def _is_pinned_checkout(step: WorkflowStep, ref_expr: str, step_if: str = "") -> bool:
    """Return whether step is an actions/checkout step with ref_expr, step_if and no persisted creds."""
    expected_with = {"ref": ref_expr, "persist-credentials": "false"}
    return (
        step.step_if == step_if
        and step.uses.startswith("actions/checkout@")
        and step.with_map == expected_with
    )


def _contains_all(haystack: str, needles: tuple[str, ...]) -> bool:
    """Return whether haystack contains every substring in needles."""
    return all(needle in haystack for needle in needles)


def _step_run_and_if_faults(steps: list[WorkflowStep]) -> list[str]:
    """Check that no step run block interpolates ${{ and only bootstrap steps carry if:."""
    faults = [
        f"step {i} run block contains ${{{{ expression"
        for i, step in enumerate(steps)
        if "${{" in step.run_text
    ]
    faults.extend(
        f"step {i} carries unexpected if: {step.step_if}"
        for i, step in enumerate(steps)
        if step.step_if and i not in (0, 3, 4)
    )
    return faults


def _step_faults(steps: list[WorkflowStep]) -> list[str]:
    """Check base checkout, bootstrap fallback/warning, API body read and check invocation."""
    faults = _step_run_and_if_faults(steps)
    if len(steps) != 7:
        return [*faults, f"expected 7 steps, found {len(steps)}"]
    boot = "steps.base.outputs.present != 'true'"
    api_env = {
        "GH_TOKEN": "${{ github.token }}",
        "REPO": "${{ github.repository }}",
        "NUMBER": "${{ github.event.pull_request.number }}",
    }
    head_env = {"HEAD_SHA": "${{ github.event.pull_request.head.sha }}"}
    base_run = [
        "if test -f tools/pr_body/check.py; then",
        '  echo "present=true" >> "$GITHUB_OUTPUT"',
        "else",
        '  echo "present=false" >> "$GITHUB_OUTPUT"',
        "fi",
    ]
    warn_needles = (
        "::warning title=PR body bootstrap::",
        "the base revision has no tools/pr_body/check.py;",
        "checking with the pull request revision",
    )
    api_run = [
        'timeout 60 gh api "repos/${REPO}/pulls/${NUMBER}" \\',
        '  --jq \'{pull_request: {body: .body, head: {sha: .head.sha}}}\' \\',
        '  > "${RUNNER_TEMP}/pr-event.json"',
    ]
    check_run = [
        "python3 -I tools/pr_body/check.py \\",
        '  --event "${RUNNER_TEMP}/pr-event.json" --expect-head "${HEAD_SHA}"',
    ]
    checks = (
        (_is_pinned_checkout(steps[1], "${{ github.event.pull_request.base.sha }}"), "step 1 base checkout"),
        (steps[2].step_id == "base" and steps[2].run_text.strip().splitlines() == base_run, "step 2 base probe"),
        (_is_pinned_checkout(steps[3], "${{ github.event.pull_request.head.sha }}", boot), "step 3 bootstrap checkout"),
        (steps[4].step_if == boot and _contains_all(steps[4].run_text, warn_needles), "step 4 bootstrap warning"),
        (steps[5].env_map == api_env and steps[5].run_text.strip().splitlines() == api_run, "step 5 API event read"),
        (steps[6].env_map == head_env and steps[6].run_text.strip().splitlines() == check_run, "step 6 check command"),
    )
    faults.extend(msg for ok, msg in checks if not ok)
    return faults


def pr_body_workflow_faults(text: str, name: str = "pr-body.yml") -> list[str]:
    """Return workflow contract faults for pr-body.yml or a planted mutation."""
    faults = test_required_triggers.trigger_and_group_faults(text, ["main", "lts-*"], name)
    pin_errs, _ = test_workflow_pins.pin_faults(text, name)
    faults.extend(pin_errs)
    if "pull_request.body" in text:
        faults.append("workflow references pull_request.body")
    lines = text.splitlines()
    if _workflow_permissions(lines) != {"contents": "read", "pull-requests": "read"}:
        faults.append("permissions must equal contents: read and pull-requests: read")
    steps, job_faults = _parse_workflow_steps(lines)
    faults.extend(job_faults)
    faults.extend(_step_faults(steps))
    return faults


class TemplateSync(unittest.TestCase):
    """Keep check.py in sync with .github/pull_request_template.md and pr-body.yml."""

    def test_real_template_headings_match_expected_order(self) -> None:
        """The real template's ## headings are Description and Pre-Merge Verification Checklist in order."""
        headings, _ = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        self.assertEqual(headings, ("Description", "Pre-Merge Verification Checklist"))

    def test_real_template_items(self) -> None:
        """parse_template on the real template yields the five stems in order with only the first head-bound."""
        _, items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        self.assertEqual(
            items,
            (
                pr_body.ChecklistItem("Local verification passed", True),
                pr_body.ChecklistItem("No new HISS / NASA Power-of-10 infractions", False),
                pr_body.ChecklistItem("3D Tests included", False),
                pr_body.ChecklistItem("Agent contexts in sync", False),
                pr_body.ChecklistItem(
                    "Commit messages adhere to Conventional Commits format", False
                ),
            ),
        )

    def test_workflow_base_checkout_api_event_and_no_run_expressions(self) -> None:
        """The workflow satisfies checkout, bootstrap, permissions and API event checks."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        text = wf_path.read_text(encoding="utf-8")
        self.assertEqual(pr_body_workflow_faults(text, wf_path.name), [])

    def test_workflow_planted_mutations_are_refused(self) -> None:
        """Checkout, permissions and expression mutations each yield their own fault."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        good = wf_path.read_text(encoding="utf-8")
        # The inline-run plant sits on step 4, whose content check reads needles, so the
        # mutation keeps one cause; step 2 is compared line by line and would add a second.
        warn_run = (
            "        run: |\n"
            "          printf '::warning title=PR body bootstrap::%s%s\\n' \\\n"
            "            'the base revision has no tools/pr_body/check.py; ' \\\n"
            "            'checking with the pull request revision'\n"
        )
        inline_run = (
            "        run: printf '::warning title=PR body bootstrap::%s%s\\n' "
            "'the base revision has no tools/pr_body/check.py; ' "
            "'checking with the pull request revision' ${{ github.token }}\n"
        )
        permissions = "permissions must equal contents: read and pull-requests: read"
        mutations = (
            (
                "missing_base_ref",
                good.replace("          ref: ${{ github.event.pull_request.base.sha }}\n", "", 1),
                "step 1 base checkout",
            ),
            (
                "missing_bootstrap_checkout_if",
                good.replace("        if: steps.base.outputs.present != 'true'\n", "", 1),
                "step 3 bootstrap checkout",
            ),
            (
                "missing_bootstrap_warning_if",
                "".join(good.rsplit("        if: steps.base.outputs.present != 'true'\n", 1)),
                "step 4 bootstrap warning",
            ),
            ("missing_contents_read", good.replace("  contents: read\n", "", 1), permissions),
            ("missing_pull_requests_read", good.replace("  pull-requests: read\n", "", 1), permissions),
            (
                "expression_in_run_block",
                good.replace(
                    "checking with the pull request revision",
                    "checking with the pull request revision ${{ github.token }}",
                    1,
                ),
                "step 4 run block contains ${{ expression",
            ),
            (
                "expression_in_inline_run",
                good.replace(warn_run, inline_run, 1),
                "step 4 run block contains ${{ expression",
            ),
        )
        self._assert_workflow_mutation_faults(good, mutations)

    def test_workflow_api_event_mutations_are_refused(self) -> None:
        """Require one object read with a timeout and both expected CLI flags."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        good = wf_path.read_text(encoding="utf-8")
        event_output = '> "${RUNNER_TEMP}/pr-event.json"'
        second_api_read = (
            'timeout 60 gh api "repos/${REPO}/pulls/${NUMBER}" '
            '--jq \'.head.sha\' > "${RUNNER_TEMP}/pr-head.txt"'
        )
        mutations = (
            ("missing_timeout_gh_api", good.replace("timeout 60 gh api", "gh api", 1), "step 5 API event read"),
            ("missing_event_flag", good.replace("--event ", "", 1), "step 6 check command"),
            ("missing_expect_head_flag", good.replace(' --expect-head "${HEAD_SHA}"', "", 1), "step 6 check command"),
            (
                "scalar_body_filter",
                good.replace("{pull_request: {body: .body, head: {sha: .head.sha}}}", '.body // ""', 1),
                "step 5 API event read",
            ),
            (
                "separate_head_read",
                good.replace(event_output, event_output + "\n          " + second_api_read, 1),
                "step 5 API event read",
            ),
        )
        self._assert_workflow_mutation_faults(good, mutations)

    def test_workflow_draft_stop_mutations_are_refused(self) -> None:
        """A removed, passing, inverted or tolerated draft stop and a job-level draft skip each yield one fault."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        good = wf_path.read_text(encoding="utf-8")
        stop = "\n".join(DRAFT_STOP_STEP_LINES) + "\n"
        condition = "        if: github.event.pull_request.draft == true\n"
        drafted = JOB_CONDITION.replace("if: ", "if: github.event.pull_request.draft != true && ")
        fault = "step 0 draft stop"
        mutations = (
            ("draft_stop_removed", good.replace(stop, "", 1), fault),
            ("draft_stop_exits_zero", good.replace("          exit 1\n", "          exit 0\n", 1), fault),
            ("draft_stop_inverted", good.replace(condition, condition.replace("==", "!="), 1), fault),
            (
                "draft_stop_continue_on_error",
                good.replace(condition, condition + "        continue-on-error: true\n", 1),
                fault,
            ),
            (
                "job_level_draft_clause",
                good.replace(JOB_CONDITION, drafted, 1),
                "missing job-level author condition before runs-on",
            ),
        )
        self._assert_workflow_mutation_faults(good, mutations)

    def test_workflow_job_key_mutations_are_refused(self) -> None:
        """An extra job key before or after the steps, or a second job, yields one fault."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        good = wf_path.read_text(encoding="utf-8")
        timeout = "    timeout-minutes: 5\n"
        fault = "pr-body job lines differ from the expected keys"
        mutations = (
            ("job_continue_on_error", good.replace(timeout, timeout + "    continue-on-error: true\n", 1), fault),
            (
                "job_defaults_shell",
                good.replace(timeout, timeout + "    defaults:\n      run:\n        shell: sh {0}\n", 1),
                fault,
            ),
            ("job_key_after_steps", good + "    continue-on-error: true\n", fault),
            # A second job without runs-on: a second runs-on line would also trip the runs-on count.
            ("second_job_after_steps", good + "  second:\n    uses: ./.github/workflows/reuse.yml\n", fault),
        )
        self._assert_workflow_mutation_faults(good, mutations)

    def _assert_workflow_mutation_faults(
        self, good: str, mutations: tuple[tuple[str, str, str], ...]
    ) -> None:
        """Check that each mutation changes the fixture and yields exactly its fault."""
        for label, mutated, expected in mutations:
            with self.subTest(mutation=label):
                self.assertNotEqual(mutated, good, label)
                self.assertEqual(pr_body_workflow_faults(mutated, "bad.yml"), [expected])


class CommentAndMarkupAllowList(unittest.TestCase):
    """Verify inline/block HTML comment allow-lists and head-bound markup join checks."""

    def test_inline_comment_allow_list_negative(self) -> None:
        """Refuse checklist inline comments with `>`/`->` starts, `--` in any segment or trailing `-`."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        bad_fragments = (
            "ok <!-->deadbee-->",
            "ok <!--->deadbee-->",
            "ok <!-- a --!> deadbee -->",
            "ok <!--deadbee<!---->",
            "ok <!-- a -- b -->",
            "ok <!-- a --->",
        )
        for fragment in bad_fragments:
            with self.subTest(fragment=fragment):
                self.assertEqual(verify_item_findings(f"{item}\n  {fragment}"), [refused_syntax(11)])
                self.assertEqual(verify_item_findings(f"{item} {fragment}"), [refused_syntax(10)])
        self.assertEqual(
            verify_item_findings(f"{item} <!--\n  a -- b\n  -->"),
            [refused_syntax(11)],
        )

    def test_inline_comment_allow_list_positive_and_boundary(self) -> None:
        """Accept clean single-line, empty, two-line and leading-dash inline comments; refuse trailing `x-`."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        self.assertEqual(verify_item_findings(f"{VERIFY_LINE} ok <!-- c --> rc"), [NO_COMMIT_FINDING])
        for ok_fragment in (
            f"{VERIFY_LINE} ok <!-- c --> rc 0 at {HEAD[:7]}",
            f"{item} <!---->",
            f"{item} <!--\n  hidden deadbee -->",
            f"{item} <!--- x-->",
            f"{item} <!-- - x -->",
        ):
            with self.subTest(ok_fragment=ok_fragment):
                self.assertEqual(verify_item_findings(ok_fragment), [])
        self.assertEqual(verify_item_findings(f"{item}\n  ok <!--x--->"), [refused_syntax(11)])

    def test_task_block_comment_allow_list_negative(self) -> None:
        """Refuse task-owned HTML comment blocks with disallowed bodies or non-whitespace closing tails."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        bad_blocks = (
            "  <!-->deadbee-->",
            "  <!--->deadbee-->",
            "  <!-- x --!> deadbee -->",
            '  <!-- x --> <span title="<!--">deadbee</span><span title="-->">',
            "  <!-- x --> <!-->deadbee-->",
        )
        for block_line in bad_blocks:
            with self.subTest(block_line=block_line):
                self.assertEqual(verify_item_findings(f"{item}\n\n{block_line}"), [refused_syntax(12)])
                self.assertEqual(verify_item_findings(f"{item}\n{block_line}"), [refused_syntax(11)])
        self.assertEqual(
            verify_item_findings(f"{item}\n\n  <!--\n  a -- b\n  -->"),
            [refused_syntax(13)],
        )
        self.assertEqual(
            verify_item_findings(f"{item}\n\n  <!--\n  x--->"),
            [refused_syntax(13)],
        )

    def test_task_block_comment_allow_list_positive_and_boundary(self) -> None:
        """Keep whitespace-tail task comment blocks and non-task `_after_html_comment` behaviour."""
        tail_refused = ("\n  <!-- c --> ", "\n   <!-- c --> ")
        for suffix, inside in CHECKLIST_FENCE_COMMENT_CASES:
            with self.subTest(suffix=suffix, inside=inside):
                expected = (
                    [refused_syntax(11)]
                    if inside and suffix in tail_refused
                    else ([] if inside else [NO_COMMIT_FINDING])
                )
                self.assertEqual(
                    verify_item_findings(f"{VERIFY_LINE}{suffix}rc 0 at {HEAD[:7]}"),
                    expected,
                )
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        for ws_tail in ("\n\n  <!-- c -->   ", "\n  <!-- c --> ", "\n   <!-- c --> "):
            with self.subTest(ws_tail=ws_tail):
                self.assertEqual(verify_item_findings(f"{item}{ws_tail}"), [])
        b1 = "  <!-- x --!> deadbee -->"
        self.assertEqual(body_findings(make_body(description=f"Summary.\n\n{b1}")), [])
        self.assertEqual(body_findings(make_body(description=b1)), ["Description section holds no text"])
        self.assertEqual(body_findings(make_body(description="<!-- c --> <!-- text -->")), ["Description section holds no text"])
        self.assertEqual(body_findings(make_body(description="<!-- c --> <!-- z --> prose")), [])
        self.assertEqual(
            body_findings(make_body(description="Prose.\n<!-- c --> <!-- unclosed")),
            ["unterminated HTML comment at line 7"],
        )

    def test_head_bound_markup_joins_negative(self) -> None:
        """Refuse c1 markup characters and c2 alnum-joined code spans or autolinks in verify-all."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        bad_fragments = (
            "dead`bee`",
            "`dead`bee",
            "<https://x.y/dead>bee",
            "x<https://x.y/dead>",
            "dead~bee~",
            "dead~~bee~~",
            "dead*bee*",
            "dead**bee**",
            "[dead](x)bee",
            "[x] ok",
            "[dead]: x",
            "&#100;eadbee",
            "$deadbee" + DOLLAR,
        )
        for fragment in bad_fragments:
            with self.subTest(fragment=fragment):
                self.assertEqual(verify_item_findings(f"{item} {fragment}"), [MARKUP_FINDING])
                self.assertEqual(verify_item_findings(f"{VERIFY_LINE} {fragment}"), [MARKUP_FINDING])
        for multiline in (f"{item} `dead\n  `bee", f"{item} dead`\n  bee`"):
            with self.subTest(multiline=multiline):
                self.assertEqual(verify_item_findings(multiline), [MARKUP_FINDING])

    def test_head_bound_markup_joins_positive_and_boundary(self) -> None:
        """Allow underscores, escaped punctuation, spaced spans/autolinks and markup in other items."""
        item = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        for ok_fragment in (
            "dead_bee_",
            "_dead_bee",
            r"dead\*bee\*",
            "`code` ok",
            "<https://x.y/run/1> ok",
            r"\[x\]",
            r"\[",
            r"\[x]",
            "x] ok",
        ):
            with self.subTest(ok_fragment=ok_fragment):
                self.assertEqual(verify_item_findings(f"{item} {ok_fragment}"), [])
        self.assertEqual(body_findings(make_body()), [])
        hiss_items = default_items()
        hiss_items[1] = "- [x] No new HISS / NASA Power-of-10 infractions (functions $\\le 60$ LOC)"
        self.assertEqual(body_findings(make_body(items=hiss_items)), [])
        non_head = default_items()
        non_head[2] = "- [x] 3D Tests included: dead*bee* and dead**bee**"
        self.assertEqual(body_findings(make_body(items=non_head)), [])
        unticked = default_items()
        unticked[0] = f"- [ ] Local verification passed: `{pr_body.VERIFY_ALL_KEY}` — n/a: docs *only*"
        self.assertEqual(body_findings(make_body(items=unticked)), [MARKUP_FINDING])


class WrappedSpanCommentAndHtmlStart(unittest.TestCase):
    """Verify paragraph-interrupting HTML starts on continuations and inline-comment line joins."""

    def test_wrapped_span_and_comment_non_interrupting_tags_pass(self) -> None:
        """Allow non-interrupting tags at the start of wrapped code-span and inline-comment lines."""
        v = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        self.assertEqual(verify_item_findings(v + " `literal\n  <span>text</span>`"), [])
        self.assertEqual(verify_item_findings(v + " <!--\n  <span>private note</span>\n  -->"), [])
        for tag in ("<custom-tag>", "<divx>", "<details-x>", "</span>"):
            with self.subTest(tag=tag):
                self.assertEqual(verify_item_findings(f"{v} `literal\n  {tag}`"), [])

    def test_paragraph_interrupting_html_and_inline_continuation_tags_fail(self) -> None:
        """Refuse types 1 and 3-6 HTML block starts on continuations and unquoted inline tags."""
        v = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        for tag in ("div", "DIV", "pre", "source", "search", "p"):
            with self.subTest(tag=tag):
                self.assertEqual(
                    verify_item_findings(f"{v} `literal\n  <{tag}>x</{tag}>`"),
                    [refused_syntax(11)],
                )
        forms = (
            "</div>",
            "<hr/>",
            "<?php x ?>",
            "<!DOCTYPE html>",
            "<!doctype html>",
            "<![CDATA[x]]>",
        )
        for form in forms:
            with self.subTest(form=form):
                self.assertEqual(
                    verify_item_findings(f"{v} `literal\n  {form}`"),
                    [refused_syntax(11)],
                )
        self.assertEqual(
            verify_item_findings(v + " <!--\n  <div>x</div>\n  -->"),
            [refused_syntax(11)],
        )
        self.assertEqual(
            verify_item_findings(v + "\n  <span>tag</span>"),
            [refused_syntax(11)],
        )

    def test_paragraph_html_start_boundaries(self) -> None:
        """Check `<pre` delimiter, type-6 `/>`, cmark-gfm CDATA case and VT/FF delimiters, 4-space indent and new-paragraph boundaries."""
        v = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        self.assertEqual(verify_item_findings(v + " `literal\n  <pre\n  `"), [refused_syntax(11)])
        self.assertEqual(verify_item_findings(v + " `literal\n  <pre\t`"), [refused_syntax(11)])
        self.assertEqual(verify_item_findings(v + " `literal\n  <prex>`"), [])
        self.assertEqual(verify_item_findings(v + " `literal\n  <div/>`"), [refused_syntax(11)])
        self.assertEqual(verify_item_findings(v + " `literal\n  <div/x`"), [])
        for form in ("<![cdata[x]]>", "<![CdAtA[x]]>", "<pre\vx", "<div\fx", "</div\v"):
            with self.subTest(cmark_gfm_only=form):
                self.assertEqual(
                    verify_item_findings(f"{v} `literal\n  {form}`"), [refused_syntax(11)]
                )
        self.assertEqual(verify_item_findings(v + " `literal\n  <![cdata x`"), [])
        self.assertEqual(verify_item_findings(v + " `literal\n  <divx\v`"), [])
        self.assertEqual(verify_item_findings(v + "\n  <![cdata[x]]>"), [refused_syntax(11)])
        self.assertEqual(verify_item_findings(v + " `literal\n      <div>x</div>`"), [])
        self.assertEqual(verify_item_findings(v + "\n      <div>x</div>"), [refused_syntax(11)])
        self.assertEqual(verify_item_findings(v + "\n\n  <span>x</span>"), [refused_syntax(12)])

    def test_multiline_inline_comment_joins_surrounding_text(self) -> None:
        """Join tokens across line breaks inside inline HTML comments while keeping spaced/plain breaks."""
        v = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        single = verify_item_findings(v + " prior dead<!-- note -->bee")
        self.assertEqual(single, [DEADBEE_FINDING])
        self.assertEqual(verify_item_findings(v + " prior dead<!-- note\n  -->bee"), single)
        self.assertEqual(verify_item_findings(v + " prior dead<!--\n  note\n  -->bee"), single)
        self.assertEqual(verify_item_findings(v + " prior dead <!-- note\n  -->bee"), [])
        self.assertEqual(verify_item_findings(v + " prior dead<!-- note\n  --> bee"), [])
        self.assertEqual(verify_item_findings(v + " prior dead\n  bee"), [])
        stale_1234567 = (
            f"make verify-all line names 1234567, but the head is {HEAD[:12]}; "
            "re-run and restate it for the head"
        )
        ten_line_comment = "<!--" + ("\n  note" * 10) + "\n  -->"
        self.assertEqual(
            verify_item_findings(f"{v} {ten_line_comment}`1234567` deadbee"),
            [stale_1234567, DEADBEE_FINDING],
        )


class HtmlBlockAndCommentJoin(unittest.TestCase):
    """Verify HTML-block refusal outside tasks (C1) and comment-stripped span/autolink joins (C2)."""

    def test_html_block_outside_checklist_negative(self) -> None:
        """Refuse CommonMark types 1 and 3-7 HTML-block openers outside checklist entries."""
        openers = (
            "<pre>",
            "<PRE>",
            "<script>",
            "<style>",
            "<textarea>",
            "<?x",
            "<!DOCTYPE html>",
            "<![CDATA[x]]>",
            "<div>",
            "</div>",
            "<details>\n",
            "<search>",
            "<source>",
            "<div/>",
            "<span>",
            "</span>",
            '<a href="x">',
            "<x-y data-k='v'>",
            "<b />",
            "<prex>",
            "<divx>",
            "<pre",
            "<div",
        )
        base = make_body()
        for opener in openers:
            with self.subTest(opener=opener):
                self.assertEqual(body_findings(f"{opener}\n{base}"), [html_block_finding(1)])
        after_line = len(base.splitlines()) + 2
        self.assertEqual(body_findings(make_body(after="<pre>")), [html_block_finding(after_line)])
        self.assertEqual(body_findings(make_body(between="> <pre>")), [html_block_finding(8)])
        self.assertEqual(body_findings(make_body(between="- <div>")), [html_block_finding(8)])
        self.assertEqual(
            body_findings(make_body(description="Text.\n<div>")),
            [html_block_finding(7)],
        )

    def test_html_block_outside_checklist_positive(self) -> None:
        """Allow inline tags, type-7 continuations, non-tag prefixes, code blocks and HTML comments."""
        descriptions = (
            "text <div>",
            "<span>x</span> text",
            "<br> followed by text",
            "Text.\n<span>",
            '<a href="x">link</a>',
            "Text.\n<prex>",
            "Text.\n<divx>",
            "<prex",
            "<divx",
            "<prex> text",
            "<divx> text",
            "Prose.\n\n    <pre>",
            "Prose.\n\n    <div>",
            "Prose.\n\n    <span>",
            "Prose.\n\n```html\n<pre>\n<div>\n<span>\n```",
            "Prose.\n<!--\n<pre>\n<div>\n<span>\n-->",
            "Prose <!--\n<span>\n--> ok.",
        )
        for desc in descriptions:
            with self.subTest(description=desc):
                self.assertEqual(body_findings(make_body(description=desc)), [])
        self.assertEqual(
            verify_item_findings(f"{VERIFY_LINE} rc 0 at {HEAD[:7]}\n  <pre>"),
            [refused_syntax(11)],
        )

    def test_html_block_outside_checklist_boundary(self) -> None:
        """Check incomplete tags, trailing whitespace vs text, malformed attributes and 3/4-space indents."""
        base = make_body()
        for refused in ("<span>\t", "</span \t>", "   <pre>", "   <span>"):
            with self.subTest(refused=refused):
                self.assertEqual(body_findings(f"{refused}\n{base}"), [html_block_finding(1)])
        allowed_descriptions = (
            "<span",
            "<span> x",
            "<a b=>",
            '<a b="x>',
            "</span/>",
            '</span a="1">',
            "Prose.\n\n    <pre>",
            "Prose.\n    <div>",
        )
        for desc in allowed_descriptions:
            with self.subTest(allowed=desc):
                self.assertEqual(body_findings(make_body(description=desc)), [])

    def test_comment_adjacent_to_span_or_autolink_differential(self) -> None:
        """Match comment-stripped join behaviour across words, code spans, autolinks and comments."""
        v = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        tokens = ("`bee`", "`mul\n  ti`", "<https://example.com>")
        comments = ("<!-- c -->", "<!-- c\n  -->", "<!--\n  c\n  -->")
        for side, tok, comment in itertools.product(("before", "after"), tokens, comments):
            without_comment = f"dead{tok}" if side == "before" else f"{tok}bee"
            with_comment = f"dead{comment}{tok}" if side == "before" else f"{tok}{comment}bee"
            with self.subTest(side=side, tok=tok, comment=comment):
                expected = verify_item_findings(f"{v} prior {without_comment}")
                self.assertEqual(expected, [MARKUP_FINDING])
                self.assertEqual(verify_item_findings(f"{v} prior {with_comment}"), expected)
        for tok, comment in itertools.product(("`bee`", "<https://example.com>"), comments):
            for spaced_with, spaced_without in (
                (f"dead {comment}{tok}", f"dead {tok}"),
                (f"dead{comment} {tok}", f"dead {tok}"),
                (f"{tok} {comment}bee", f"{tok} bee"),
                (f"{tok}{comment} bee", f"{tok} bee"),
            ):
                with self.subTest(spaced=spaced_with):
                    self.assertEqual(verify_item_findings(f"{v} prior {spaced_without}"), [])
                    self.assertEqual(verify_item_findings(f"{v} prior {spaced_with}"), [])
        for comment in comments:
            with self.subTest(adjacent_spans=comment):
                adjacent = verify_item_findings(f"{v} prior `x``y`")
                self.assertEqual(adjacent, [])
                self.assertEqual(verify_item_findings(f"{v} prior `x`{comment}`y`"), adjacent)
        doc_plain = pr_body._scan_document(
            pr_body.split_lines_lf(make_body(items=[f"{v} prior dead`bee`", *default_items()[1:]])),
            strip=True,
        )
        doc_comment = pr_body._scan_document(
            pr_body.split_lines_lf(
                make_body(items=[f"{v} prior dead<!-- c -->`bee`", *default_items()[1:]])
            ),
            strip=True,
        )
        self.assertEqual(doc_comment.markup, doc_plain.markup)

    def test_standalone_pre_blocks_refuse_at_pre_line(self) -> None:
        """Standalone `<pre>` blocks outside tasks give only the `<pre>` line finding."""
        self.assertEqual(body_findings("<pre>\n" + make_body()), [html_block_finding(1)])
        self.assertEqual(body_findings(make_body(between="<pre>")), [html_block_finding(8)])
        self.assertEqual(
            body_findings(make_body(description="Text.\n\n<pre>")),
            [html_block_finding(8)],
        )
        self.assertEqual(
            body_findings(make_body(description="<pre>\n</pre>")),
            [html_block_finding(6)],
        )

    def test_inline_note_comment_joins_spans_and_autolinks(self) -> None:
        """Comments between words and code spans or autolinks flag joined markup."""
        v = f"{VERIFY_LINE} rc 0 at {HEAD[:7]}"
        for suffix in (
            " prior dead<!-- note -->`bee`",
            " prior `dead`<!-- note -->bee",
            " prior dead<!-- note --><https://example.com>",
            " prior <https://example.com><!-- note -->bee",
        ):
            with self.subTest(suffix=suffix):
                self.assertEqual(verify_item_findings(v + suffix), [MARKUP_FINDING])


class ReviewFollowups(unittest.TestCase):
    """Cover helper diagnostics, base probe branches, checklist-scoped task HTML and multiline labels."""

    def test_body_findings_helper_validates_exit_codes_and_stderr(self) -> None:
        """Require at least one `pr-body: ` stderr line on exit 1 and exact ok output on exit 0."""
        module = sys.modules[__name__]
        for bad in (
            (1, "", ""),
            (2, "", "pr-body: x\n"),
            (1, "", "x\n"),
            (1, "out\n", "pr-body: x\n"),
            (0, "", ""),
        ):
            with self.subTest(bad=bad), mock.patch.object(module, "run_body", return_value=bad):
                with self.assertRaises(AssertionError):
                    body_findings("body")
        with mock.patch.object(module, "run_body", return_value=(1, "", "pr-body: x\n")):
            self.assertEqual(body_findings("body"), ["x"])
        ok = (0, f"pr-body: ok (head {HEAD[:12]})\n", "")
        with mock.patch.object(module, "run_body", return_value=ok):
            self.assertEqual(body_findings("body"), [])

    def test_workflow_job_condition_skips_only_renovate(self) -> None:
        """The job condition is exactly JOB_CONDITION; a dropped, widened or near-login Renovate clause is refused.

        Boundary: only the login renovate[bot] is skipped. GitHub ignores case when it compares strings in an
        expression, and logins are unique regardless of case, so the clause names one account; a near login such
        as renovate would skip a different account and fails this test."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        lines = wf_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(_parse_workflow_steps(lines)[1], [])
        self.assertIn(JOB_CONDITION, lines)
        for label, planted in (
            ("dropped", ""),
            ("near login", JOB_CONDITION.replace("'renovate[bot]'", "'renovate'")),
            ("any bot", "    if: github.event.pull_request.user.type != 'Bot'"),
            ("or", JOB_CONDITION + " || github.event_name == 'pull_request'"),
        ):
            with self.subTest(case=label):
                self.assertNotEqual(planted, JOB_CONDITION)
                changed = [planted if line == JOB_CONDITION else line for line in lines]
                self.assertEqual(
                    _parse_workflow_steps(changed)[1], ["missing job-level author condition before runs-on"]
                )

    def test_workflow_step2_swapped_branches_are_refused(self) -> None:
        """Swapping present=true and present=false in step 2 fails _step_faults."""
        wf_path = pr_body.ROOT / ".github" / "workflows" / "pr-body.yml"
        steps, job_faults = _parse_workflow_steps(wf_path.read_text(encoding="utf-8").splitlines())
        self.assertEqual(job_faults, [])
        self.assertEqual(_step_faults(steps), [])
        swapped_run = (
            steps[2]
            .run_text.replace("present=true", "__SWAP__")
            .replace("present=false", "present=true")
            .replace("__SWAP__", "present=false")
        )
        swapped = list(steps)
        swapped[2] = steps[2]._replace(run_text=swapped_run)
        self.assertEqual(_step_faults(swapped), ["step 2 base probe"])

    def test_task_inline_html_negative_inside_checklist_and_block_outside(self) -> None:
        """Refuse `<br>` tasks inside the first checklist section and block-phase task HTML anywhere."""
        items = [*default_items(), "- [x] Example with <br> line"]
        self.assertEqual(body_findings(make_body(items=items)), [refused_syntax(15)])
        both = make_body(
            description="Summary.\n\n- [x] Earlier <br> note",
            items=items,
        )
        self.assertEqual(body_findings(both), [refused_syntax(17)])
        self.assertEqual(
            body_findings(make_body(after="## Notes\n\n- [x] Note\n  <script>x</script>")),
            [refused_syntax(19)],
        )

    def test_task_inline_html_positive_outside_first_checklist_section(self) -> None:
        """Allow `<br>` in task items outside the first `## Pre-Merge Verification Checklist` section."""
        self.assertEqual(
            body_findings(make_body(after="## Notes\n\n- [x] Example with <br> line")),
            [],
        )
        self.assertEqual(
            body_findings(make_body(description="Summary.\n\n- [x] Example with <br> line")),
            [],
        )
        dup = make_body(
            after="## Pre-Merge Verification Checklist\n\n- [x] Example with <br> line"
        )
        self.assertEqual(
            body_findings(dup),
            ["heading ## Pre-Merge Verification Checklist is repeated"],
        )

    def test_task_inline_html_boundary_without_checklist_heading(self) -> None:
        """Without the checklist heading, a `<br>` task produces only the R1 and R3 findings."""
        _, tpl_items = pr_body.parse_template(pr_body.DEFAULT_TEMPLATE)
        expected = [
            "heading ## Pre-Merge Verification Checklist is missing",
            *(f"checklist item {it.stem} is missing" for it in tpl_items),
        ]
        plain_body = "# Pull Request\n\n## Description\n\nSummary.\n\n- [x] Example line\n"
        html_body = "# Pull Request\n\n## Description\n\nSummary.\n\n- [x] Example with <br> line\n"
        self.assertEqual(body_findings(plain_body), expected)
        self.assertEqual(body_findings(html_body), expected)

    def test_multiline_task_label_negative(self) -> None:
        """Refuse multiline link reference definitions at the paragraph's opening `[` line."""
        for suffix in (
            "\n\n  [a\n  b]: /x",
            "\n\n  [a\n  b\n  c]: /x",
            "\n\n  [a\nb]: /x",
            "\n\n  [a\n      b]: /x",
            "\n\n  [a\n  b\\]c]: /x",
            "\n\n  [a\\\n  ]: /x",
        ):
            with self.subTest(suffix=suffix):
                items = default_items()
                items[1] += suffix
                self.assertEqual(body_findings(make_body(items=items)), [refused_syntax(13)])
        items_div = default_items()
        items_div[1] += "\n\n  [open\n  <div>x</div>"
        self.assertEqual(body_findings(make_body(items=items_div)), [refused_syntax(14)])

    def test_multiline_task_label_positive(self) -> None:
        """Allow unclosed `[` text, non-definition `]` closures and blank-separated lines."""
        for suffix in (
            "\n\n  [optional note",
            "\n\n  [optional note\n  more text",
            "\n\n  [a\n  b] text",
            "\n\n  [a\n\n  b]: /x",
            "\n\n  [a\n  b]",
            "\n\n  [a\n  b\\]: /x",
        ):
            with self.subTest(suffix=suffix):
                items = default_items()
                items[1] += suffix
                self.assertEqual(body_findings(make_body(items=items)), [])

    def test_multiline_task_label_boundary(self) -> None:
        """Refuse a 999-char label and escaped `\\]`, and allow a 1000-char label."""
        for refused_suffix in (
            f"\n\n  [{'a' * 499}\n  {'b' * 499}]: /x",
            f"\n\n  [{'a' * 998}\n  ]: /x",
            "\n\n  [a\\]\n  b]: /x",
        ):
            with self.subTest(refused_len=len(refused_suffix)):
                items = default_items()
                items[1] += refused_suffix
                self.assertEqual(body_findings(make_body(items=items)), [refused_syntax(13)])
        for allowed_suffix in (
            f"\n\n  [{'a' * 500}\n  {'b' * 499}]: /x",
            f"\n\n  [{'a' * 999}\n  ]: /x",
        ):
            with self.subTest(allowed_len=len(allowed_suffix)):
                items = default_items()
                items[1] += allowed_suffix
                self.assertEqual(body_findings(make_body(items=items)), [])

    def test_readme_backslash_paragraph_code_spans(self) -> None:
        """Keep the README backslash-escape examples inside matched code spans."""
        readme = (pr_body.ROOT / "tools" / "pr_body" / "README.md").read_text(encoding="utf-8")
        marker = "  - Outside code spans, a backslash before an ASCII punctuation character"
        start = readme.index(marker)
        end = readme.index("\n  - An unescaped backtick run", start)
        spans = [content for _, content in pr_body.scan_code_spans(readme[start:end])]
        self.assertEqual(spans, [r"\`", r"\\", "`", r"\<", r"\<!--"])


MAX_SCAN_FILES = 2000
MAX_SCAN_FILE_BYTES = 1024 * 1024
SCAN_GIT_TIMEOUT_S = 30
STRING_PREFIX_CHARS = "rRuUfFbBtT"


def _has_ambiguous_regex_escape(value: str) -> bool:
    """Return whether `value` contains an unescaped backslash before `v` or `a`."""
    escaped = False
    for ch in value:
        if escaped:
            if ch in ("v", "a"):
                return True
            escaped = False
        elif ch == "\\":
            escaped = True
    return False


def _string_token_prefix(token_text: str) -> str:
    """Return the lowercased string literal prefix before the opening quote."""
    rest = token_text.lstrip(STRING_PREFIX_CHARS)
    return token_text[: len(token_text) - len(rest)].lower()


def _scan_python_escapes_bytes(
    rel_path: str, raw: bytes, max_bytes: int = MAX_SCAN_FILE_BYTES
) -> list[str]:
    """Report `path:line` for string literals holding `\\v` or `\\a`, or a size-cap fault."""
    if len(raw) > max_bytes:
        return [f"{rel_path}: exceeds {max_bytes} bytes"]
    findings: list[str] = []
    seen_endmarker = False
    for tok in itertools.islice(
        tokenize.tokenize(io.BytesIO(raw).readline), 2 * max_bytes + 5
    ):
        if tok.type == tokenize.ENDMARKER:
            seen_endmarker = True
            break
        if tok.type != tokenize.STRING:
            continue
        prefix = _string_token_prefix(tok.string)
        # Skip f-strings (Python < 3.12 emits them as STRING tokens, which
        # ast.literal_eval rejects as JoinedStr; 3.12+ emits FSTRING_* tokens)
        # and byte strings (ast.literal_eval evaluates them to bytes rather
        # than str regex patterns).
        if "f" in prefix or "b" in prefix:
            continue
        value = ast.literal_eval(tok.string)
        if isinstance(value, str) and _has_ambiguous_regex_escape(value):
            findings.append(f"{rel_path}:{tok.start[0]}")
    if not seen_endmarker:
        findings.append(f"{rel_path}: token count exceeds {2 * max_bytes + 5}")
    return findings


def _tracked_tools_python_paths(root: pathlib.Path = pr_body.ROOT) -> list[str]:
    """Return sorted tracked `tools/**/*.py` relative paths via `git ls-files`."""
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--", ":(glob)tools/**/*.py"],
        cwd=root,
        capture_output=True,
        timeout=SCAN_GIT_TIMEOUT_S,
        check=True,
    )
    return sorted(entry.decode("utf-8") for entry in proc.stdout.split(b"\0") if entry)


def _scan_python_escape_files(
    root: pathlib.Path,
    rel_paths: Sequence[str],
    *,
    max_files: int = MAX_SCAN_FILES,
    max_bytes: int = MAX_SCAN_FILE_BYTES,
) -> list[str]:
    """Scan bounded `rel_paths` under `root` for `\\v` or `\\a` string escapes."""
    findings: list[str] = []
    if len(rel_paths) > max_files:
        findings.append(f"file count {len(rel_paths)} exceeds {max_files}")
    for rel_path in rel_paths[:max_files]:
        path = root / rel_path
        if path.is_symlink() or not path.is_file():
            findings.append(f"{rel_path}: not a regular file")
            continue
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
        findings.extend(_scan_python_escapes_bytes(rel_path, raw, max_bytes=max_bytes))
    return findings


class VerticalTabHexEscapeAndScanner(unittest.TestCase):
    """Verify `\\x0b` regex behaviour (Q1) and the ambiguous-escape source scanner (Q2)."""

    def test_vertical_tab_hex_escape_positive(self) -> None:
        """Keep U+000B separating tag names and attributes across both HTML block regexes."""
        base = make_body()
        for text, expected in (("<pre\x0bx", "<pre"), ("</div\x0b", "</div")):
            with self.subTest(paragraph_start=text):
                match = pr_body.PARAGRAPH_HTML_START_RE.match(text)
                self.assertIsNotNone(match)
                self.assertEqual(match.group(0), expected)
                self.assertEqual(body_findings(f"{text}\n{base}"), [html_block_finding(1)])
        for text in ("<a\x0bb>", '<a b\x0b=\x0b"c">', "<a b=c\x0bd=e\x0b/>", "</a\x0b>", "<a>\x0b"):
            with self.subTest(block7=text):
                match = pr_body.HTML_BLOCK_7_RE.match(text)
                self.assertIsNotNone(match)
                self.assertEqual(match.group(0), text)
                self.assertEqual(body_findings(f"{text}\n{base}"), [html_block_finding(1)])

    def test_vertical_tab_hex_escape_negative(self) -> None:
        """Treat ASCII `v` as a tag or attribute letter rather than a separator."""
        self.assertIsNone(pr_body.PARAGRAPH_HTML_START_RE.match("<prev"))
        self.assertIsNone(pr_body.PARAGRAPH_HTML_START_RE.match("</divv"))
        for text in ("<a vb>", "<a v1>", "<a b=v>"):
            with self.subTest(valid_attr=text):
                match = pr_body.HTML_BLOCK_7_RE.match(text)
                self.assertIsNotNone(match)
                self.assertEqual(match.group(0), text)
        self.assertIsNone(pr_body.HTML_BLOCK_7_RE.match("<a\x0b1>"))
        self.assertIsNone(pr_body.HTML_BLOCK_7_RE.match("<a b=\x0b>"))

    def test_html_block_7_tv_repetition_boundary(self) -> None:
        """Match or reject 20,000 `\\tv` repetitions after `<A` in under 1 second."""
        prefix = "<A" + "\tv" * 20000
        start_miss = time.perf_counter()
        miss = pr_body.HTML_BLOCK_7_RE.match(prefix + "!")
        miss_elapsed = time.perf_counter() - start_miss
        self.assertIsNone(miss)
        self.assertLess(miss_elapsed, 1.0)
        start_hit = time.perf_counter()
        hit = pr_body.HTML_BLOCK_7_RE.match(prefix + ">")
        hit_elapsed = time.perf_counter() - start_hit
        self.assertIsNotNone(hit)
        self.assertEqual(hit.group(0), prefix + ">")
        self.assertLess(hit_elapsed, 1.0)

    def test_html_block_7_near_misses_at_body_limit(self) -> None:
        """Reject attribute, whitespace and unterminated-tag near misses at the body byte limit."""
        limit = pr_body.MAX_BODY_BYTES
        first = 0
        prefix = "<a"
        attribute = ' b="c"'
        suffix = "><"
        repetitions, padding = divmod(limit - len(prefix) - len(suffix), len(attribute))
        # A tab in every remaining byte maximises the expanded width of a tag opener.
        cases = (
            ("repeated attributes", prefix + attribute * repetitions + " " * padding + suffix),
            ("whitespace", prefix + "\t" * (limit - len(prefix))),
            ("unterminated tag", prefix + "x" * (limit - len(prefix))),
        )
        # There are three near-miss families.
        for family, raw in cases:
            with self.subTest(family=family):
                self.assertEqual(len(raw.encode("ascii")), limit)
                self.assertEqual(pr_body.check_r0_input(raw), ([raw], []))
                # The block reader expands tabs to four-column stops before matching.
                line = raw.expandtabs(4)
                start = time.thread_time()
                match = pr_body.HTML_BLOCK_7_RE.match(line, first)
                elapsed = time.thread_time() - start
                self.assertEqual(match, None)
                # Across 21 runs per family at the byte limit, median thread times ranged from 1.10 to 2.66 ms.
                self.assertLess(elapsed, 0.25)

    def test_scanner_planted_ambiguous_escapes_negative(self) -> None:
        """Flag `r\"[\\v]\"`, `r\"[\\a]\"`, `\"[\\\\v]\"` and odd-backslash raw strings as `path:line`."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tools").mkdir()
            (root / "tools" / "planted.py").write_text('PAT = r"[\\v]"\n', encoding="utf-8")
            (root / "tools" / "multi.py").write_text(
                'A = r"[\\a]"\nB = "[\\\\v]"\nC = r"\\\\\\v"\n',
                encoding="utf-8",
            )
            self.assertEqual(
                _scan_python_escape_files(root, ["tools/planted.py"]),
                ["tools/planted.py:1"],
            )
            self.assertEqual(
                _scan_python_escape_files(root, ["tools/multi.py"]),
                ["tools/multi.py:1", "tools/multi.py:2", "tools/multi.py:3"],
            )

    def test_scanner_real_vt_escaped_backslash_and_skipped_prefixes_positive(self) -> None:
        """Allow real U+000B/U+0007 literals, escaped backslashes, f-strings and byte strings."""
        source = (
            'REAL_VT = "\\v"\n'
            'REAL_BEL = "\\a"\n'
            'ESC_VT = r"\\\\v"\n'
            'ESC_BEL = r"\\\\a"\n'
            'HEX_VT = r"[ \\t\\x0b\\f]"\n'
            'FSTR = f"{REAL_VT}[\\v]"\n'
            'RFSTR = fr"[\\v]"\n'
            'BYTES = b"[\\v]"\n'
            'RBYTES = rb"[\\v]"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tools").mkdir()
            (root / "tools" / "clean.py").write_text(source, encoding="utf-8")
            self.assertEqual(_scan_python_escape_files(root, ["tools/clean.py"]), [])
        self.assertEqual(_string_token_prefix('f"[\\v]"'), "f")
        self.assertEqual(_string_token_prefix('RF"[\\v]"'), "rf")
        self.assertEqual(_string_token_prefix('RB"[\\v]"'), "rb")

    def test_scanner_file_size_and_count_caps_boundary(self) -> None:
        """Accept exact 1 MiB and 2,000 files, and report files or counts above the caps."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tools").mkdir()
            exact = "#" + ("x" * (MAX_SCAN_FILE_BYTES - 2)) + "\n"
            (root / "tools" / "exact.py").write_bytes(exact.encode("ascii"))
            (root / "tools" / "over.py").write_bytes((exact + "x").encode("ascii"))
            (root / "tools" / "tiny.py").write_text("X = 1\n", encoding="utf-8")
            self.assertEqual(_scan_python_escape_files(root, ["tools/exact.py"]), [])
            self.assertEqual(
                _scan_python_escape_files(root, ["tools/over.py"]),
                [f"tools/over.py: exceeds {MAX_SCAN_FILE_BYTES} bytes"],
            )
            self.assertEqual(
                _scan_python_escape_files(root, ["tools/tiny.py"] * MAX_SCAN_FILES),
                [],
            )
            self.assertEqual(
                _scan_python_escape_files(root, ["tools/tiny.py"] * (MAX_SCAN_FILES + 1)),
                [f"file count {MAX_SCAN_FILES + 1} exceeds {MAX_SCAN_FILES}"],
            )

    def test_tracked_tools_have_no_ambiguous_regex_escapes(self) -> None:
        """Ensure every tracked `tools/**/*.py` file is free of `\\v` and `\\a` string escapes."""
        paths = _tracked_tools_python_paths()
        self.assertIn("tools/pr_body/check.py", paths)
        self.assertEqual(_scan_python_escape_files(pr_body.ROOT, paths), [])


AI_TYPICAL_ENTRIES_SHA256 = "31f6ed765115e2e5950968761d9adb04c855b243c055db7441a55277fd5b4a5a"


class AITypicalWording(unittest.TestCase):
    """Exercise R5 findings through the CLI with a valid body and head."""

    @staticmethod
    def finding(entry: str, line: int = 6) -> str:
        """Return the exact R5 diagnostic for the supplied entry and 1-based line."""
        return (
            f"AI-typical wording '{entry}' at line {line} "
            "(Wikipedia: Signs of AI writing, revision 1389425302); rephrase in plain words"
        )

    @staticmethod
    def wording_findings(findings: list[str]) -> list[str]:
        """Keep R5 diagnostics when short comment forms also trigger R0 findings."""
        # At most len(findings) diagnostics from the CLI.
        return [item for item in findings if item.startswith("AI-typical wording ")]

    def test_each_description_entry_is_refused(self) -> None:
        """Each entry renders in full as paragraph text (CommonMark 0.31.2 §4.8).

        Join the entries with LF, encode as UTF-8, and take the SHA-256 hex digest.
        Update the pinned digest in the same commit as a deliberate list change.
        """
        self.assertEqual(body_findings(make_body(description="pivotal")), [self.finding("pivotal")])
        entries = getattr(pr_body, "AI_TYPICAL_WORDS", ()) + getattr(pr_body, "AI_TYPICAL_PHRASES", ())
        self.assertEqual(len(entries), 42)
        digest = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()
        self.assertEqual(digest, AI_TYPICAL_ENTRIES_SHA256)
        # Bound by the 42 fixed word forms and phrases.
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertEqual(body_findings(make_body(description=entry)), [self.finding(entry)])

    def test_checklist_free_text_is_refused(self) -> None:
        """A ticked entry still gets checked after its template stem."""
        items = default_items()
        items[-1] += ": pivotal"
        self.assertEqual(body_findings(make_body(items=items)), [self.finding("pivotal", 14)])

    def test_link_text_is_refused(self) -> None:
        """Report listed words in the label and destination in source order."""
        description = "Read [pivotal](https://example.com/crucial)."
        self.assertEqual(body_findings(make_body(description=description)), [
            self.finding("pivotal"), self.finding("crucial"),
        ])

    def test_escaped_backtick_leaves_word_visible(self) -> None:
        """CommonMark 0.31.2 §§2.4 and 6.1 render both ticks and pivotal literally.

        The first tick is escaped and the second has no closer.
        """
        body = make_body(description=r"See \`pivotal` here.")
        self.assertEqual(body_findings(body), [self.finding("pivotal")])

    def test_escaped_bracket_leaves_word_visible(self) -> None:
        """CommonMark 0.31.2 §2.4 makes the escaped bracket literal.

        The bracket opens no link, so `(pivotal)` stays visible as prose.
        """
        body = make_body(description=r"See \[ref](pivotal) here.")
        self.assertEqual(body_findings(body), [self.finding("pivotal")])

    def test_escaped_parenthesis_leaves_destination_visible(self) -> None:
        """Read the listed word in a destination with an escaped parenthesis."""
        body = make_body(description=r"See [ref](a\)pivotal) here, crucial.")
        self.assertEqual(body_findings(body), [self.finding("pivotal"), self.finding("crucial")])

    def test_space_prevents_nested_parentheses_in_bare_destination(self) -> None:
        """CommonMark 0.31.2 §6.3 forbids a space inside a bare destination.

        The link fails to form, so the brackets, parentheses and pivotal all
        render as literal text.
        """
        body = make_body(description="See [ref](a(b pivotal)) here.")
        self.assertEqual(body_findings(body), [self.finding("pivotal")])

    def test_unmatched_backtick_runs_leave_word_visible(self) -> None:
        """CommonMark 0.31.2 §6.1 requires whole runs of equal width for a span.

        The two-tick run and the one-tick run stay literal, with pivotal
        visible as prose between them.
        """
        body = make_body(description="See ``pivotal` here.")
        self.assertEqual(body_findings(body), [self.finding("pivotal")])

    def test_inline_source_is_checked(self) -> None:
        """Report one listed word per inline form, including after a block comment's closer."""
        items = default_items()
        items[-1] += "\n  See [r](a`b) <!-- pivotal"
        cases = (
            ("code span", make_body(description="`pivotal`"), 6, []),
            ("multiline code span", make_body(description="`code\npivotal\nend`"), 7, []),
            ("link destination", make_body(description="[ref](pivotal)"), 6, []),
            ("image destination", make_body(description="![alt](pivotal)"), 6, []),
            ("angle destination", make_body(description="[ref](<a, pivotal>)"), 6, []),
            ("link title", make_body(description='[ref](url "`pivotal`")'), 6, []),
            ("autolink", make_body(description="<https://example.com/pivotal>"), 6, []),
            ("raw tag attribute", make_body(description='See <span title="pivotal">text</span>.'), 6, []),
            ("inline comment", make_body(description="x <!-- pivotal --> y"), 6, []),
            ("single-line comment block tail", make_body(description="Text.\n\n<!-- note --> [ref](pivotal)"), 8, []),
            ("multiline comment block tail", make_body(description="Text.\n\n<!-- note\n--> [ref](pivotal)"), 9, []),
            ("unclosed inline comment", make_body(items=items), 15, ["unterminated HTML comment at line 15"]),
        )
        # Bound by the twelve source fixtures.
        for form, body, line, earlier in cases:
            with self.subTest(form=form):
                self.assertEqual(body_findings(body), [*earlier, self.finding("pivotal", line)])

    def test_excluded_source_is_skipped(self) -> None:
        """Report the listed prose word beside each excluded occurrence."""
        with tempfile.TemporaryDirectory() as tmp:
            template = pathlib.Path(tmp) / "template.md"
            template.write_text(
                "## Description\n\n## Pre-Merge Verification Checklist\n\n"
                "- [ ] Local verification passed: `make verify-all`\n- [ ] Pivotal checks\n",
                encoding="utf-8",
            )
            items = [default_items()[0], "- [x] Pivotal checks: crucial"]
            cases = (
                ("fenced block", make_body(description="Crucial.\n\n```\npivotal\n```"), None, 6),
                ("indented block", make_body(description="Crucial.\n\n    pivotal"), None, 6),
                ("single-line comment block", make_body(description="Crucial.\n\n<!-- pivotal -->"), None, 6),
                ("multiline comment block", make_body(description="Crucial.\n\n<!-- note\npivotal\n-->"), None, 6),
                ("matched stem", make_body(items=items), template, 11),
                (
                    "later section",
                    make_body(description="Crucial.", after="## Summary by Sourcery\n\npivotal"), None, 6,
                ),
            )
            # Bound by the six excluded-source fixtures.
            for form, body, selected_template, line in cases:
                with self.subTest(form=form):
                    self.assertEqual(
                        run_body(body, template=selected_template),
                        (1, "", f"pr-body: {self.finding('crucial', line)}\n"),
                    )

    def test_other_section_is_skipped(self) -> None:
        """Check Description but skip text after the bot heading ends the checklist."""
        body = make_body(description="Crucial words.", after="## Summary by Sourcery\n\npivotal")
        self.assertEqual(body_findings(body), [self.finding("crucial")])

    def test_filled_template_passes(self) -> None:
        """A filled template passes until a listed word appears in its Description."""
        body = pr_body.DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        body = body.replace("## Description\n", "## Description\n\nCheck pull request prose.\n", 1)
        body = body.replace("- [ ] ", "- [x] ").replace(
            "`make verify-all`", f"`make verify-all` (rc 0 at {HEAD[:7]})"
        )
        self.assertEqual(body_findings(body), [])
        body = body.replace("Check pull request prose.", "Check pivotal pull request prose.")
        self.assertEqual(body_findings(body), [self.finding("pivotal", 5)])

    def test_checklist_ignores_only_matched_stem(self) -> None:
        """Hide the required stem, including wrapped or comment-joined source, and check its tail."""
        template_text = (
            "## Description\n\n## Pre-Merge Verification Checklist\n\n"
            "- [ ] Local verification passed: `make verify-all`\n- [ ] Crucial checks\n"
        )
        cases = (
            ("Crucial checks", 11),
            ("Crucial\n  checks", 12),
            ("Cru<!-- note -->cial checks", 11),
        )
        with tempfile.TemporaryDirectory() as tmp:
            template = pathlib.Path(tmp) / "template.md"
            template.write_text(template_text, encoding="utf-8")
            # Bound by the three spellings of the required stem.
            for stem, line in cases:
                with self.subTest(stem=stem):
                    base = [default_items()[0], f"- [x] {stem}"]
                    self.assertEqual(run_body(make_body(items=base), template=template)[0], 0)
                    items = [base[0], base[1] + ": crucial"]
                    code, out, err = run_body(make_body(items=items), template=template)
                    self.assertEqual(
                        (code, out, err), (1, "", f"pr-body: {self.finding('crucial', line)}\n")
                    )

    def test_checklist_masks_nonfinal_stem_lines(self) -> None:
        """Mask a comment that opens where the visible part of a wrapped stem ends."""
        stem = "Commit messages adhere to Conventional Commits format"
        wrapped = "Com<!-- pivotal\n  -->mit messages adhere to Conventional Commits format"
        cases = (
            (wrapped + ": vibrant", [self.finding("vibrant", 12)]),
            (stem + ": vibrant", [self.finding("vibrant", 11)]),
            (wrapped + ": pivotal", [self.finding("pivotal", 12)]),
            (wrapped, []),
            (stem + "<!-- pivotal -->: vibrant", [self.finding("pivotal", 11), self.finding("vibrant", 11)]),
        )
        self.assert_stem_entries(stem, cases)

    def test_checklist_stem_end_is_a_source_column(self) -> None:
        """Mask a one-line stem through its last listed word when an inline comment sits inside the stem.

        R5 masks the stem in the source text before it removes comments, so the stem end is a
        source column: the visible end plus the full length of each comment that starts before it.
        Seven comments inside the stem would leave all of "pivotal" visible if each one were
        counted one character short. A comment right after the stem starts at the visible end and
        does not extend the mask, so R5 still reads its text (the `<!-- pivotal -->` case in
        test_checklist_masks_nonfinal_stem_lines).
        """
        stem = "Release notes stay pivotal"
        seven = "<!-- -->".join("Release ") + "notes stay pivotal"
        cases = (
            ("Release<!-- note --> notes stay pivotal", []),
            ("Release<!-- note --> notes stay pivotal: vibrant", [self.finding("vibrant", 11)]),
            (stem + ": vibrant", [self.finding("vibrant", 11)]),
            ("Release<!-- a --> notes<!-- b --> stay pivotal", []),
            (stem + "<!-- note -->: vibrant", [self.finding("vibrant", 11)]),
            (seven, []),
        )
        self.assert_stem_entries(stem, cases)

    def assert_stem_entries(self, stem: str, cases: tuple[tuple[str, list[str]], ...]) -> None:
        """Check each checklist entry against a template whose second item is stem.

        Each case is (entry, findings): the body's second checklist item is "- [x] <entry>", and
        the run must report exactly those R5 findings, or pass when the list is empty.
        """
        with tempfile.TemporaryDirectory() as tmp:
            template = pathlib.Path(tmp) / "template.md"
            template.write_text(
                "## Description\n\n## Pre-Merge Verification Checklist\n\n"
                f"- [ ] Local verification passed: `make verify-all`\n- [ ] {stem}\n",
                encoding="utf-8",
            )
            # Bound by the caller's fixture tuple (six entries in the longest current caller).
            for entry, findings in cases:
                with self.subTest(entry=entry):
                    body = make_body(items=[default_items()[0], f"- [x] {entry}"])
                    expected = (
                        (1, "", "".join(f"pr-body: {finding}\n" for finding in findings))
                        if findings else (0, f"pr-body: ok (head {HEAD[:12]})\n", "")
                    )
                    self.assertEqual(run_body(body, template=template), expected)

    def test_indented_code_after_blank_line_is_hidden(self) -> None:
        """Hide indented blocks in Description and checklist while checking visible text."""
        body = make_body(description="Words.\n\n    pivotal")
        self.assertEqual(body_findings(body), [])
        items = default_items()
        items[-1] += "\n\n      pivotal"
        body = make_body(description="Crucial words.\n\n    pivotal", items=items)
        self.assertEqual(body_findings(body), [self.finding("crucial")])

    def test_indented_paragraph_continuation_is_checked(self) -> None:
        """Four spaces on a continuation line cannot start an indented code block."""
        body = make_body(description="Words.\n    pivotal")
        self.assertEqual(body_findings(body), [self.finding("pivotal", 7)])

    def test_word_boundaries_and_casefold(self) -> None:
        """ASCII punctuation and non-ASCII neighbours bound case-folded words."""
        cases = (
            ("Delve", "delve"), ("PIVOTAL", "pivotal"), ("(pivotal),", "pivotal"),
            ("éſhowcaseé", "showcase"), ("ﬃ pivotal", "pivotal"), ("foﬆer", "foster"),
        )
        # Bound by the six word-boundary fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def test_word_substrings_and_missing_punctuation_are_skipped(self) -> None:
        """Report the standalone word while skipping substrings and incomplete phrases."""
        prose = "testamentary fostered_by pivotal2 Of course Certainly."
        self.assertEqual(
            body_findings(make_body(description=f"{prose} Crucial.")), [self.finding("crucial")]
        )

    def test_underscore_runs_bound_words_and_phrases(self) -> None:
        """Accept underscore emphasis and keep ASCII identifier fragments out of findings."""
        cases = (
            ("A _pivotal_ change.", [self.finding("pivotal")]),
            ("A __pivotal__ change.", [self.finding("pivotal")]),
            ("A (_pivotal_) change.", [self.finding("pivotal")]),
            ("_pivotal_ change.", [self.finding("pivotal")]),
            ("A change\nis _pivotal_\nfor users.", [self.finding("pivotal", 7)]),
            ("_pivotal_", [self.finding("pivotal")]),
            ("is_pivotal_flag", []),
            ("_pivotal_flag", []),
            ("snake_pivotal_", []),
            ("pivotal_2", []),
            ("_deep dive_", [self.finding("deep dive")]),
            ("_deep dive_more", []),
        )
        # Bound by the twelve emphasis and identifier fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_phrase_spacing_and_apostrophe(self) -> None:
        """Accept tabs, spaces and a single paragraph line break as phrase separators."""
        cases = (
            ("deep\ndive", "deep dive"), ("deep\t  dive", "deep dive"),
            ("You’re absolutely right", "You're absolutely right"),
        )
        # Bound by the three phrase spelling and spacing fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def test_phrase_crosses_lines_emptied_by_comment_deletion(self) -> None:
        """Report one phrase at its first word even across many emptied lines."""
        cases = (
            ("deep\n*<!-- a -->*\ndive", "deep dive", 6),
            ("deep\n_<!-- a -->_\ndive", "deep dive", 6),
            ("deep\n*<!-- a -->*\n*<!-- b -->*\ndive", "deep dive", 6),
            ("deep \t\n\t *<!-- a -->* \t\n\tdive", "deep dive", 6),
            ("let\n*<!-- a -->*\nme know", "let me know", 6),
            ("deep\n    <!-- a -->\ndive", "deep dive", 6),
            ("`<!--` deep<!-- x -->\n*<!-- a -->*\ndive", "deep dive", 6),
            ("`<!--` deep<!-- x -->\n" + "*<!-- a -->*\n" * 40 + "dive", "deep dive", 6),
            ('<a title="<!--"> deep<!-- x -->\n' + "*<!-- a -->*\n" * 40 + "dive", "deep dive", 6),
            ("deep\n" + "_<!-- a -->_\n" * 40 + "dive", "deep dive", 6),
            ("Details:\nlet\n*<!-- a -->*\nme know", "let me know", 7),
        )
        # Bound: eleven phrase fixtures with emptied lines.
        for prose, entry, line in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry, line)])

    def test_phrase_crosses_lines_emptied_by_short_comments(self) -> None:
        """Check the R5 findings independently of the unclosed-comment diagnostics from R0."""
        cases = ("deep\n*<!-->*\ndive", "deep\n*<!--->*\ndive")
        # Bound: two short-comment fixtures.
        for prose in cases:
            with self.subTest(prose=prose):
                findings = body_findings(make_body(description=prose))
                self.assertEqual(self.wording_findings(findings), [self.finding("deep dive")])

    def test_emptied_lines_keep_word_and_paragraph_boundaries(self) -> None:
        """Keep whitespace between word fragments and stop at text, blank lines and headings."""
        cases = (
            "piv\n*<!-- a -->*\notal",
            "deep\n*x*\ndive",
            "deep\n\ndive",
            "deep\n\n*<!-- a -->*\n\ndive",
            "deep\n \t\ndive",
            "# deep\ndive",
        )
        # Bound: six word and paragraph boundary fixtures.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [])

    def test_phrase_crosses_literal_delimiter_lines(self) -> None:
        """Accept the fail-closed direction when a renderer keeps the delimiters visible."""
        cases = ("deep\n**\ndive", "deep\n~~<!-- a -->~~\ndive")
        # Bound: two literal-delimiter fixtures.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding("deep dive")])

    def test_phrase_crosses_inline_comments_but_keeps_block_boundaries(self) -> None:
        """Join a phrase across an inline comment within a single paragraph."""
        cases = (
            ("deep\n\ndive", []), ("- deep\n- dive", []), ("deep `code` dive", []),
            ("deep <!-- note -->dive", [self.finding("deep dive", 8)]),
        )
        # Bound by the four interrupted-phrase fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                body = make_body(description=f"Crucial words.\n\n{prose}")
                self.assertEqual(body_findings(body), [self.finding("crucial"), *expected])

    def test_inline_comment_joined_matches_use_source_order_and_lines(self) -> None:
        """Report joined words and phrases alongside source matches without duplicates."""
        cases = (
            ("A piv<!-- note -->otal change.", [self.finding("pivotal")]),
            ("A deep <!-- note -->dive here.", [self.finding("deep dive")]),
            ("A piv<!-- note\ncontinued -->otal change.", [self.finding("pivotal")]),
            ("A pivotal <!-- note --> change.", [self.finding("pivotal")]),
            ("A <!-- note\n-->piv<!-- note -->otal change.", [self.finding("pivotal", 7)]),
            (
                "piv<!-- crucial -->otal, pivotal.",
                [self.finding("pivotal"), self.finding("crucial"), self.finding("pivotal")],
            ),
            ("Text.\n\n```\npiv<!-- note -->otal\n```", []),
            ("Text.\n\n<!-- piv<!-- note -->otal", []),
        )
        # Bound by the eight inline and block fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_comment_block_tail_uses_deletion_views(self) -> None:
        """Check only the closing line's tail, including wording split there by inline syntax."""
        cases = (
            ("<!-- lead -->A piv<!-- note -->otal change.", [self.finding("pivotal", 8)]),
            ("<!-- lead -->_deep_ dive", [self.finding("deep dive", 8)]),
            ("<!-- pivotal -->", []),
            ("<!-- lead -->A pivotal change.", [self.finding("pivotal", 8)]),
            ("<!-- lead\n-->piv<!-- note -->otal", [self.finding("pivotal", 9)]),
            ("<!-- lead -->piv*\n*otal", []),
        )
        # Bound: six block-comment fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                body = make_body(description=f"Plain prose.\n\n{prose}")
                self.assertEqual(body_findings(body), expected)

    def test_inline_comment_readings_cover_each_others_gaps(self) -> None:
        """Join where a destination backtick or a comment opener in code skews one reading."""
        cases = (
            ("[r](a`b) piv<!--n-->otal `x`", [self.finding("pivotal")]),
            ("piv<!-->otal", [self.finding("pivotal")]),
            ("piv<!--->otal", [self.finding("pivotal")]),
            ("piv<!-- <!-- x -->otal", [self.finding("pivotal")]),
            ("`<!--` piv<!-- x -->otal", [self.finding("pivotal")]),
            ("piv<!-- x", []),
        )
        # Bound: six comment-reading fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                findings = body_findings(make_body(description=prose))
                self.assertEqual(self.wording_findings(findings), expected)

    def test_covered_short_comment_openers(self) -> None:
        """Join across covered short comments while ignoring the separate R0 findings."""
        expected = [self.finding("pivotal")]
        known = body_findings(make_body(description="piv<!-->otal"))
        self.assertEqual(self.wording_findings(known), expected)
        cases = (
            ("`<!--` piv<!-->otal", expected),
            ("`<!--` piv<!--->otal", expected),
            ("`<!--` p<!-->iv<!-- <!-- x -->otal", expected),
            ("`<!--` pivo<!-->ted", []),
        )
        # At most four short-comment fixtures.
        for prose, wording in cases:
            with self.subTest(prose=prose):
                self.assertEqual(self.wording_findings(body_findings(make_body(description=prose))), wording)

    def test_covered_openers(self) -> None:
        """Recover text after decoy openers and keep one diagnostic per source start."""
        cases = (
            ("[r](a`b) `<!--` piv<!--n-->otal", "pivotal", 6),
            ('<a title="<!--"> piv<!-- x -->otal', "pivotal", 6),
            ('<a title="<!--"> piv<!-- <!-- x -->otal', "pivotal", 6),
            ("`<!--` `<!--` piv<!-- x -->otal", "pivotal", 6),
            ("`<!--` _deep_ <!-- x -->dive", "deep dive", 6),
            ("`<!--` piv<!-- x -->otal", "pivotal", 6),
            ('A\n<a title="<!--"> piv<!-- x\n-->otal', "pivotal", 7),
            ("A <!-- a piv<!-- b -->otal", "pivotal", 6),
        )
        # At most eight covered-opener fixtures.
        for prose, entry, line in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry, line)])

    def test_covered_openers_need_both_word_parts(self) -> None:
        """Skip unrelated, missing or separate word parts; preserve unclosed-comment errors."""
        cases = (
            ('<a title="<!--"> pivo<!-- x -->ted', []),
            ("`<!--` <!-- x -->otal", []),
            ("`<!--` piv<!-- x -->\n\notal", []),
            ("`<!--` piv<!-- x", ["unterminated HTML comment at line 6", *_missing_template_findings()[1:]]),
        )
        # At most four negative covered-opener fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_covered_openers_collapse_whitespace(self) -> None:
        """Count a long horizontal whitespace run once, including at a soft line break."""
        cases = (
            ("`<!--` deep<!-- x -->" + " " * 40 + "dive", "deep dive"),
            ('<a title="<!--"> deep<!-- x -->' + " " * 40 + "dive", "deep dive"),
            ('<a title="<!--"> deep \t<!-- x -->' + " \t" * 20 + "\n    dive", "deep dive"),
            ('<a title="<!--"> You’re absolutely<!-- x -->' + " " * 40 + "right", "You're absolutely right"),
        )
        # At most four whitespace-run fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def test_covered_opener_suffix_stops_at_24_characters(self) -> None:
        """The covered view ends before dive; the raw and prior views also find no phrase."""
        prose = "`<!--` deep<!-- x --> " + "." * 24 + " dive"
        self.assertEqual(body_findings(make_body(description=prose)), [])

    def test_covered_opener_keeps_right_boundary_after_longest_phrase(self) -> None:
        """Read the character after the 23-character phrase before accepting a boundary."""
        prose = "`<!--` <!-- x -->You're absolutely rightx"
        self.assertEqual(body_findings(make_body(description=prose)), [])

    def test_covered_opener_tail_fits_long_phrase(self) -> None:
        """Read the full phrase when the suffix after the comment needs more than eight characters."""
        prose = "A <!-- a You're<!-- b --> absolutely right"
        self.assertEqual(body_findings(make_body(description=prose)), [self.finding("You're absolutely right")])

    def test_covered_opener_accepts_source_boundary(self) -> None:
        """Use the boundary at a source comment when deletion joins a letter to the word."""
        prose = "A <!-- a piv<!-- b -->otal<!-- n -->z"
        self.assertEqual(body_findings(make_body(description=prose)), [self.finding("pivotal")])

    def test_covered_opener_deletes_delimiters_within_word(self) -> None:
        """Recover a word split by a delimiter inside the covered opener's prefix."""
        prose = "A <!-- a p*iv<!-- b -->otal"
        self.assertEqual(body_findings(make_body(description=prose)), [self.finding("pivotal")])

    def test_many_openers_in_one_local_range(self) -> None:
        """Find the single word before the final covered opener in a large range."""
        prose = "`<!--` " + "<!-- " * 1999 + "piv<!-- x -->otal"
        self.assertEqual(body_findings(make_body(description=prose)), [self.finding("pivotal")])

    def test_delimiter_deletion_keeps_word_and_block_boundaries(self) -> None:
        """Join split entries within a paragraph and report each source start once."""
        cases = (
            ("_deep_ dive", [self.finding("deep dive")]),
            ("deep _dive_", [self.finding("deep dive")]),
            ("*deep* dive", [self.finding("deep dive")]),
            ("**deep** dive", [self.finding("deep dive")]),
            ("~~deep~~ dive", [self.finding("deep dive")]),
            ("_deep_\ndive", [self.finding("deep dive")]),
            ("piv**otal**", [self.finding("pivotal")]),
            ("piv*ot*al", [self.finding("pivotal")]),
            ("piv_otal", [self.finding("pivotal")]),
            ("**pivotal**", [self.finding("pivotal")]),
            ("_pivotal_", [self.finding("pivotal")]),
            ("piv<!-- n -->_otal**change", [self.finding("pivotal")]),
            ("ﬃ piv<!-- n -->_otal_, crucial.", [self.finding("pivotal"), self.finding("crucial")]),
            ("piv<!-- n\n-->**otal**", [self.finding("pivotal")]),
            ("deep**dive**", []),
            ("piv*\n\n*otal", []),
            ("is_pivotal_flag", []),
            ("_pivotal_flag", []),
            ("snake_pivotal_", []),
            ("pivotal_2", []),
        )
        # Bound: twenty delimiter and boundary fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_exclamation_entries_skip_only_the_right_boundary(self) -> None:
        """Require the exclamation mark and a left boundary even before an identifier suffix."""
        cases = (
            ("Certainly!_id", [self.finding("Certainly!")]),
            ("NotCertainly!_id", []),
            ("Certainly_id", []),
        )
        # Bound: three exclamation-entry fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_repeated_description_scans_only_first_section(self) -> None:
        """Retain the R1 heading diagnostic and limit R5 to the first Description."""
        cases = (
            ("Pivotal change.", [self.finding("pivotal")]),
            ("Ordinary change.", []),
        )
        # Bound: two first-section fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                body = make_body(description=prose, between="## Description\n\nCrucial change.")
                self.assertEqual(body_findings(body), ["heading ## Description is repeated", *expected])

    def test_source_word_splits_are_preserved(self) -> None:
        """Join delimiter splits while preserving backslashes and character references."""
        cases = (
            ("pi*vot*al", [self.finding("pivotal")]),
            ("pi~~vot~~al", [self.finding("pivotal")]),
            (r"pi\*vot\*al", []),
            ("piv&#111;tal", []),
            ("piv&amp;otal", []),
        )
        # Bound: five interrupted-word fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                body = make_body(description=f"{prose} Crucial.")
                self.assertEqual(body_findings(body), [*expected, self.finding("crucial")])

    def test_malformed_link_destination_is_visible(self) -> None:
        """Check text after a bracket when no valid inline link closes."""
        prose = "[target](pivotal extra) and (pivotal next to a bracket]."
        self.assertEqual(body_findings(make_body(description=prose)), [self.finding("pivotal")] * 2)

    def test_findings_follow_body_order(self) -> None:
        """Report two matches in body order even when their list order is reversed."""
        prose = "pivotal.\ncrucial."
        self.assertEqual(body_findings(make_body(description=prose)), [
            self.finding("pivotal"), self.finding("crucial", 7),
        ])

    def test_findings_follow_columns_and_wrapped_phrase_start(self) -> None:
        """Report by position within a line and report wrapped phrases at their opening line."""
        prose = "vibrant, crucial.\nlet me\nknow, and delve."
        expected = [
            self.finding("vibrant"), self.finding("crucial"),
            self.finding("let me know", 7), self.finding("delve", 8),
        ]
        self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_unicode_whitespace_separates_phrase_words(self) -> None:
        """Count any CommonMark Unicode whitespace run as one phrase separator (spec §2.1).

        A line holding only a no-break space is not blank, so the paragraph continues.
        """
        cases = [(f"deep{space}dive", "deep dive") for space in UNICODE_SPACES] + [
            ("deep\u00a0 \tdive", "deep dive"),
            ("deep\u00a0\ndive", "deep dive"),
            ("deep\n\u00a0\ndive", "deep dive"),
            ("is\u00a0there\u00a0anything\u00a0else", "is there anything else"),
            ("deep\n*<!-- a -->*\u00a0\ndive", "deep dive"),
            ("`<!--` deep<!-- x -->\u00a0dive", "deep dive"),
            ("`<!--` deep\u00a0<!-- x --> dive", "deep dive"),
        ]
        # Bound by the nine single-character fixtures plus seven mixed fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def test_separator_matches_every_unicode_whitespace_character(self) -> None:
        """The phrase separator and `str.isspace()` agree on every code point.

        Each `Zs` character, tab, line feed, form feed and carriage return is a separator.
        The only further separators are the eight controls the README names (fail-closed).
        """
        separator = re.compile(pr_body.PHRASE_SEPARATOR)
        missing: list[int] = []
        disagree: list[int] = []
        extra: list[int] = []
        # Bound: every code point up to sys.maxunicode (0x10FFFF), once each.
        for code in range(sys.maxunicode + 1):
            char = chr(code)
            matched = separator.fullmatch(char) is not None
            commonmark = unicodedata.category(char) == "Zs" or char in "\t\n\f\r"
            if commonmark and not matched:
                missing.append(code)
            if matched != char.isspace() or pr_body._r5_is_space(char) != char.isspace():
                disagree.append(code)
            if matched and not commonmark:
                extra.append(code)
        documented = [0x0B, 0x1C, 0x1D, 0x1E, 0x1F, 0x85, 0x2028, 0x2029]
        self.assertEqual((missing, disagree, extra), ([], [], documented))

    def test_unicode_whitespace_run_counts_once_in_covered_window(self) -> None:
        """A run of 40 Unicode spaces fits the 24-character covered window as one character."""
        run = "\u00a0\u2003" * 20
        cases = (
            '<a title="<!--"> deep<!-- x -->' + run + "dive",
            '<a title="<!--"> deep' + run + "<!-- x -->dive",
        )
        # Bound: two window sides.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding("deep dive")])

    def test_format_characters_leave_listed_words_whole(self) -> None:
        """A `Cf` format character renders with no width, so each word reads whole.

        The soft hyphen, zero width space, non-joiner, joiner, word joiner and byte order
        mark each split a word; the phrase rows put one beside the separator.
        """
        cases = (
            ("del\u00adve", "delve"), ("piv\u200botal", "pivotal"),
            ("inter\u200cplay", "interplay"), ("cru\u200dcial", "crucial"),
            ("vib\u2060rant", "vibrant"), ("tap\ufeffestry", "tapestry"),
            ("deep\u2060 dive", "deep dive"), ("deep \u200bdive", "deep dive"),
            ("let me\u00ad know", "let me know"),
            ("`<!--` piv<!-- x -->\u200botal", "pivotal"),
            ("`<!--` piv\u200b<!-- x -->otal", "pivotal"),
        )
        # Bound: eleven word and phrase fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def test_every_format_character_is_deleted(self) -> None:
        """Each `Cf` code point of the running Python's Unicode database leaves `delve` whole."""
        # Bound: every code point up to sys.maxunicode (0x10FFFF), once each.
        format_chars = [chr(code) for code in range(sys.maxunicode + 1)
                        if unicodedata.category(chr(code)) == "Cf"]
        self.assertGreater(len(format_chars), 100)
        # At most the `Cf` characters collected above.
        for char in format_chars:
            with self.subTest(code=f"U+{ord(char):04X}"):
                body = make_body(description=f"del{char}ve")
                self.assertEqual(body_findings(body), [self.finding("delve")])

    def test_backslash_before_line_feed_is_a_hard_break(self) -> None:
        """CommonMark 0.31.2 §6.7 renders `deep<br />` then `dive`; the phrase reads across it."""
        cases = (("deep\\\ndive", "deep dive"), ("let me\\\nknow", "let me know"))
        # Bound: two hard-break phrase fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def test_underscore_after_delimiter_is_not_a_word_character(self) -> None:
        """Look past underscores touching a word: cmark renders `x*_delve` with `delve` visible."""
        cases = ("x*_delve", "x~_delve", "x_*delve")
        # Bound: three delimiter and underscore orders.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding("delve")])

    def test_invisible_and_escaped_text_keeps_words_apart(self) -> None:
        """Skip inputs where the renderer keeps the characters between the parts visible."""
        cases = (
            "piv otal",
            "piv\u00a0otal",
            "deep\u2060dive",
            "piv\\\notal",
            "x_delve",
            "deep\n\ndive",
            "deep\n\n\u00a0dive",
            "deep\\\\\ndive",
        )
        # Bound: eight negative fixtures.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [])

    def test_comment_hides_line_feeds_inside_it(self) -> None:
        """Remove the line feed before each continuation line of a multi-line inline comment.

        cmark 0.31.2 renders `deep<!-- a\\nb -->dive` as `deepdive`, so only the line feed
        after the closer separates the words in the last row.
        """
        cases = (
            ("deep<!-- a\nb -->dive", []),
            ("deep<!--\nb -->dive", []),
            ("`<!--` deep<!-- a\nb -->dive", []),
            ("deep<!-- a\n-->\ndive", [self.finding("deep dive")]),
        )
        # Bound: three negative and one positive comment fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_case_folding_does_not_normalise_lookalike_forms(self) -> None:
        """Match the listed spelling after Unicode case folding only.

        Fullwidth letters and a Cyrillic `\u0435` that looks like ASCII `e` stay unmatched.
        """
        cases = (
            ("DELVE", [self.finding("delve")]),
            ("\uff44\uff45\uff4c\uff56\uff45", []),
            ("d\u0435lve", []),
        )
        # Bound: one folded and two lookalike fixtures.
        for prose, expected in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), expected)

    def test_fail_closed_whitespace_and_hard_break_inputs_report(self) -> None:
        """Accept the fail-closed direction: R5 deletes more than a renderer hides.

        U+0600 is a visible `Cf` character and a backslash before a line feed inside a code
        span stays literal in cmark (`<code>deep\\ dive</code>`); a vertical tab is not
        CommonMark whitespace. Each still reports its entry.
        """
        cases = (
            ("del\u0600ve", "delve"),
            ("`deep\\\ndive`", "deep dive"),
            ("deep\x0bdive", "deep dive"),
        )
        # Bound: three fail-closed fixtures.
        for prose, entry in cases:
            with self.subTest(prose=prose):
                self.assertEqual(body_findings(make_body(description=prose)), [self.finding(entry)])

    def wording_for(self, prose: str) -> list[str]:
        """Return the R5 diagnostics for one Description paragraph."""
        return self.wording_findings(body_findings(make_body(description=prose)))

    def test_overlapping_occurrence_is_reported(self) -> None:
        """Positive: cmark 0.31.2 pairs `**e**` and leaves `testament` visible after a literal `*`.

        The deletion view reads `xtestamentestament`. The match at view offset 1 fails its
        left boundary and the overlapping match at offset 9 is the visible word.
        """
        self.assertEqual(self.wording_for("A xtestamen*t**e**stament b"), [self.finding("testament")])

    def test_overlapping_occurrence_fail_closed_boundaries(self) -> None:
        """Boundary, accepted fail-closed direction: a `*` as the source left neighbour reports.

        cmark renders `*` and `**` literally in the first input and `<em>t</em>` in the second,
        so no listed word is visible in either. The overlapping view match has a `*` as its
        source left neighbour and passes the source boundary, so each reports one `testament`.
        """
        cases = ("xtestamen*t**estament", "A xtestamen*t*estament b")
        # Bound: two fixtures.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(self.wording_for(prose), [self.finding("testament")])

    def test_overlapping_occurrences_with_letter_neighbours_stay_clean(self) -> None:
        """Negative: every overlapping match has a letter neighbour in the view and the source."""
        cases = ("A xtestamentestament b", "A testamentestament b")
        # Bound: two fixtures.
        for prose in cases:
            with self.subTest(prose=prose):
                self.assertEqual(self.wording_for(prose), [])

    def test_covered_window_edge_reads_source_neighbour(self) -> None:
        """Negative: a window edge cut at 24 characters has a letter in the source.

        cmark 0.31.2 renders `pivotalx` and `xpivotal` visible, so no listed word shows.
        The 17-dot inputs put the match at the cut edge; 16 and 18 dots do not.
        """
        # Bound: three dot counts around the cut, three inputs each.
        for dots in (16, 17, 18):
            pad = "." * dots
            inputs = (
                "Z <!-- c <!-- d -->" + pad + "pivotalx",
                "`<!--` a<!-- d -->" + pad + "pivotalx",
                "`<!--` xpivotal" + pad + "<!-- d --> b",
            )
            # Bound: three inputs per dot count.
            for prose in inputs:
                with self.subTest(dots=dots, prose=prose):
                    self.assertEqual(self.wording_for(prose), [])

    def test_covered_window_edge_keeps_visible_words(self) -> None:
        """Positive: the same inputs with a space or the paragraph end beside `pivotal` report once."""
        # Bound: three dot counts around the cut, three inputs each.
        for dots in (16, 17, 18):
            pad = "." * dots
            inputs = (
                "Z <!-- c <!-- d -->" + pad + "pivotal",
                "Z <!-- c <!-- d -->" + pad + "pivotal x",
                "`<!--` x pivotal" + pad + "<!-- d --> b",
            )
            # Bound: three inputs per dot count.
            for prose in inputs:
                with self.subTest(dots=dots, prose=prose):
                    self.assertEqual(self.wording_for(prose), [self.finding("pivotal")])


class ImportIsolation(unittest.TestCase):
    """Guard what importing this module pulls in."""

    def test_import_needs_no_scan_flags_and_leaves_test_secret_scope_unloaded(self) -> None:
        """A child Python process drops os.O_NOFOLLOW and os.O_NONBLOCK where present, puts this file's directory
        first on sys.path and imports test_pr_body_check. It must exit 0 within IMPORT_CHILD_TIMEOUT_S seconds and
        report test_secret_scope absent from sys.modules.
        """
        code = (
            "import os, sys\n"
            "for flag in ('O_NOFOLLOW', 'O_NONBLOCK'):\n"
            "    vars(os).pop(flag, None)\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import test_pr_body_check\n"
            "print('test_secret_scope' in sys.modules)\n"
        )
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, str(pathlib.Path(__file__).resolve().parent)],
            capture_output=True, text=True, timeout=IMPORT_CHILD_TIMEOUT_S, check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "False\n")


if __name__ == "__main__":
    unittest.main()

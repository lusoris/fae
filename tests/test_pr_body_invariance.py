# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Sweep inline-comment and code-span line-break invariance in verification items.

Two relations hold for every corpus item. An inline comment wrapped over
continuation lines gives the same findings as the single-line comment at the
same insertion point. A code span whose inner space becomes a line break and
two spaces gives the same findings as the single-line item.

The corpus includes a head match, a stale commit, a comment-split commit, a
code-span commit, a markup refusal, an autolink, a numeric token and a test
count. Comment insertions inside code spans or autolinks change the syntax of
the single-line control, so those positions are counted and skipped.
The ten items yield 1,521 wrapped comment comparisons at 507 positions
and 14 code-span comparisons. The sweep skips 233 comment positions.
"""

from __future__ import annotations

import unittest
from functools import partial
from unittest.mock import patch

import test_pr_body_check
from test_pr_body_check import (
    DEADBEE_FINDING,
    HEAD,
    MARKUP_FINDING,
    NO_COMMIT_FINDING,
    STALE,
    default_items,
    verify_item_findings,
)


CHECKBOX = "- [x] "
COMMAND = "`make verify-all`"
INLINE_COMMENT = "<!-- c -->"
WRAPPED_COMMENTS = ("<!--\n  c -->", "<!-- c\n  -->", "<!--\n  c\n  -->")
MAX_CASES = 4_000
MAX_SKIPPED_POSITIONS = 250


def stale_finding(token: str) -> str:
    """Use the existing stale-commit finding with the requested token."""
    return DEADBEE_FINDING.replace("deadbee", token)


def corpus() -> tuple[tuple[str, list[str], tuple[str, ...]], ...]:
    """Return each item, its exact single-line findings and its inline tokens."""
    base = default_items()[0]
    no_evidence = base[: base.index(COMMAND) + len(COMMAND)]
    head = f"{no_evidence} rc 0 at {HEAD[:7]}"
    code = "`` 1234567 ``"
    html_code = "`literal <span>text</span>`"
    joined_code = "`bee code`"
    autolink = "<https://example.com/run/1>"
    return (
        (head, [], (COMMAND,)),
        (f"{head} prior {STALE}", [stale_finding(STALE)], (COMMAND,)),
        (f"{head} prior dead{INLINE_COMMENT}bee", [DEADBEE_FINDING], (COMMAND,)),
        (f"{head} prior {code}", [stale_finding("1234567")], (COMMAND, code)),
        (f"{head} *checked*", [MARKUP_FINDING], (COMMAND,)),
        (f"{head} {autolink}", [], (COMMAND, autolink)),
        (f"{no_evidence} run 1234567", [NO_COMMIT_FINDING], (COMMAND,)),
        (base, [], (COMMAND,)),
        (f"{head} {html_code}", [], (COMMAND, html_code)),
        (f"{head} dead{joined_code}", [MARKUP_FINDING], (COMMAND, joined_code)),
    )


class VerificationLineBreakInvariance(unittest.TestCase):
    """Compare exact findings for single-line and wrapped verification evidence."""

    def setUp(self) -> None:
        """Keep the shared item builder and pass its bodies to the checker in memory."""
        checker = test_pr_body_check.pr_body
        headings, items = checker.parse_template(checker.DEFAULT_TEMPLATE)
        check_body = partial(checker.check_body, head=HEAD, headings=headings, items=items)
        patcher = patch.object(test_pr_body_check, "body_findings", check_body)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cases = corpus()
        self.baselines = []
        for item_index, (item, expected, _) in enumerate(self.cases):
            with self.subTest(item=item_index, insertion_point=None, form="baseline"):
                findings = verify_item_findings(item)
                self.baselines.append(findings)
                self.assertEqual(findings, expected)

    def test_comment_wraps_preserve_findings(self) -> None:
        """Compare 1,521 wraps with the single-line controls at 507 positions."""
        positions = sum(len(item) - len(CHECKBOX) - 1 for item, _, _ in self.cases)
        self.assertLessEqual(positions * (1 + len(WRAPPED_COMMENTS)), MAX_CASES)
        skipped = {"code span": 0, "autolink": 0}
        compared = 0
        for item_index, (item, _, tokens) in enumerate(self.cases):
            protected = {}
            for token in tokens:
                start = item.index(token)
                reason = "code span" if token.startswith("`") else "autolink"
                protected.update(dict.fromkeys(range(start + 1, start + len(token)), reason))
            for point in range(len(CHECKBOX) + 1, len(item)):
                if point in protected:
                    skipped[protected[point]] += 1
                    continue
                compared += 1
                left, right = item[:point], item[point:]
                single = verify_item_findings(left + INLINE_COMMENT + right)
                for form in WRAPPED_COMMENTS:
                    with self.subTest(item=item_index, insertion_point=point, form=form):
                        self.assertEqual(verify_item_findings(left + form + right), single)
        self.assertLess(sum(skipped.values()), MAX_SKIPPED_POSITIONS, skipped)
        self.assertEqual(compared, 507)
        self.assertEqual(skipped, {"code span": 207, "autolink": 26})

    def test_code_span_wraps_preserve_findings(self) -> None:
        """Compare 14 continuations, one per inner space in the corpus's code spans."""
        self.assertLessEqual(sum(len(item) for item, _, _ in self.cases), MAX_CASES)
        compared = 0
        for item_index, (item, _, tokens) in enumerate(self.cases):
            for token in tokens:
                if not token.startswith("`"):
                    continue
                start = item.index(token)
                for point in range(start, start + len(token)):
                    if item[point] == " ":
                        compared += 1
                        with self.subTest(item=item_index, insertion_point=point, form="\n  "):
                            wrapped = item[:point] + "\n  " + item[point + 1:]
                            self.assertEqual(verify_item_findings(wrapped), self.baselines[item_index])
        self.assertEqual(compared, 14)

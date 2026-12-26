<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# Pull request body check

[tools/pr_body/check.py](check.py) checks a pull request body against
[.github/pull_request_template.md](../../.github/pull_request_template.md) and
the pull request head commit. Template checklist items come only from list-item
lines, never from code blocks, comments, or paragraph continuation lines.

## Run before opening or editing a pull request

Check the body file against `HEAD` before calling `gh pr create` or
`gh pr edit`:

```sh
python3 -I tools/pr_body/check.py --body-file body.md --head "$(git rev-parse HEAD)"
```

Every new commit changes `HEAD`. After each push, re-run verification on the
new head commit and restate the `make verify-all` checklist line with that head
commit prefix before updating the pull request body.

Use `--event` to read `pull_request.body` and `pull_request.head.sha` from
JSON. Add `--expect-head SHA` to check the body only if the file names that
head. The expected SHA must be 40 lowercase hex characters. A superseded
run prints a message and exits `0` without a body verdict. Use `--head`
with `--body-file`.

## What the check refuses

Input and usage errors exit with code `2`:

- Unreadable files, invalid UTF-8, invalid or deeply nested event JSON, lone
  UTF-16 surrogates in `pull_request.body` or `pull_request.head.sha`, missing
  `pull_request.body` or `pull_request.head.sha` keys, or a head SHA that is
  not 40 lowercase hex characters.
- A body above 65,536 UTF-8 bytes or 2,000 lines after normalising CRLF and
  lone CR to LF.
- A template holding an unclosed code fence or unterminated HTML comment,
  missing or repeating `## ` headings, lacking `## Description` before
  `## Pre-Merge Verification Checklist`, or having `- [ ] ` checklist items
  with an empty stem, a repeated or case-folded-prefix stem, or other than one
  `make verify-all` item.

Body findings exit with code `1`:

- An empty or whitespace-only body.
- An unclosed ``` or ~~~ code fence, or an unterminated HTML comment (`<!--`
  without `-->`). A fence allows up to three columns of indentation relative
  to its enclosing list item or block quote. Close it in the same container
  with at least as many of the opening character followed only by spaces or
  tabs. The closing fence can have a smaller indentation than the opening
  fence. The heading, Description, checklist and head-commit rules skip
  fenced code and HTML comments. See R5 below for the wording rule's handling
  of comment blocks and inline comments. Outside checklist entries, a line
  that starts an HTML block other than a comment (CommonMark types 1 and 3-7)
  refuses the body.
  - Outside code spans, a backslash before an ASCII punctuation character makes
    that character literal: `` \` `` never opens or joins a backtick string,
    `\\` followed by `` ` `` opens a code span normally, and `\<` prevents
    `\<!--` from opening an HTML comment. Inside a code span, backslashes are
    literal and do not stop its closing backtick string from closing.
  - An unescaped backtick run may close on a later line of the same paragraph.
    A list marker interrupts a paragraph within the same containers when it
    has content and is a bullet or an ordered marker numbered 1. A list
    marker outside the paragraph's containers starts a new item. Within a
    matched code span, `<!--` is literal text. The first matched code span,
    absolute-URI autolink, or comment opener takes precedence. Code spans
    convert line endings to spaces and strip a single space from both ends
    when surrounded by spaces and containing a non-space character.
- Markdown nested more than 32 list item or block quote levels deep. Reduce the
  nesting at the reported line.
- Any `## ` heading (indented zero to three spaces; four spaces are not a
  heading) from the template (`Description`,
  `Pre-Merge Verification Checklist`) missing, repeated, or out of order
  outside code fences and HTML comments. Extra `## ` headings between or after
  them are allowed, and commented-out `## ` headings are ignored.
- A `## Description` section with no visible text outside code fences and
  HTML comments. A thematic break or an empty heading, quote, or list item
  does not supply text. Prose on either side of a thematic break counts.
- Any checklist entry from the template's `- [ ] ` lines (named by its stem up
  to the first `:` or ` (`, matched at the start of the body entry's folded
  text case-insensitively after collapsing whitespace without extending a
  trailing word character) missing outside code fences and HTML comments under
  `## Pre-Merge Verification Checklist`, or left unticked without
  `n/a: <reason>` in the entry text after the stem where only whitespace stands
  between `n/a:` and either the start of that tail or the previous non-word,
  non-space character. Keep the template's item text at the start of the entry
  and write details or the reason after it, for example
  `- [ ] 3D Tests included: n/a: no public API changed`; a reworded or
  commented-out item counts as missing.
  - Each `- [ ]` or `- [x]` (or `* [ ]` / `* [x]`) entry includes its visible
    continuation text. A space or a tab may follow `]`, and tabs advance to the
    next four-column stop. A continuation can be indented to the item's content
    column or keep an open paragraph going without indentation. Nested task
    items have entries of their own.
  - Fenced and indented code cannot supply a stem, an `n/a:` reason, or a
    commit token. This also applies inside quotes and sublists. Indented code
    starts four or more columns past its container's content column and
    cannot interrupt an open paragraph.
  - Link reference definitions are refused where they start a task paragraph,
    including labels that close with `]:` on a joined continuation line within
    999 label characters, while an unclosed `[`, a `]` not followed by `:`, a
    label above 999 characters, or text that continues an open paragraph stays
    text (CommonMark 0.31.2 sections 4.7 and 6.3). A line that starts a task
    paragraph is refused when it starts with any tag, `<!`, or `<?`. A line
    that continues the paragraph is refused only when it starts an HTML block
    that can interrupt a paragraph (CommonMark 0.31.2 section 4.6 types 1 and
    3-6, widened to what cmark-gfm also starts: `source` among the type 6
    names, any case of `<![CDATA[`, and a vertical tab or form feed after a
    type 1 or type 6 name), and any other tag there is read inline, so it
    passes inside a code span or comment and is refused outside one inside the
    checklist section. Block-phase refusals (`_refuses_task_paragraph`, the
    `unsupported` leaf kind) stay for every task: block structure is read
    before sections are known, and refusing there is fail-closed. Under the
    first `## Pre-Merge Verification Checklist` section, outside code spans,
    an unescaped `<` inside an entry must open an allow-listed HTML comment,
    open an absolute-URI autolink such as `<https://example.com/run/1>`
    (CommonMark 0.31.2 section 6.5; backticks and backslashes inside the URI
    stay literal), or be followed by end of line or a character other than an
    ASCII letter, `/`, `?`, or `!` (CommonMark 0.31.2 section 6.6); inline
    HTML in task items outside that section is allowed. In the checklist
    section, an inline HTML comment—and in any task item, a block HTML
    comment—is accepted only when its body (the text between `<!--` and the
    first `-->`) does not start with `>` or `->`, contains no `--`, and does
    not end with `-` (a strict subset of HTML Living Standard section 13.1.6
    Comments; `<!---->` stays accepted), and a task block comment carries only
    spaces or tabs after `-->` on its closing line. Inline tags such as `<br>`
    or `<span>`, other raw HTML, and email autolinks in the checklist section
    trigger the same finding; write `\<` for a literal `<`, or use ordinary
    Markdown prose or an explicit fenced block at the reported line.
- Any head-bound (`make verify-all`) checklist entry whose stripped text names
  a stale commit reference not matching a 7-to-40 hex prefix of the head commit
  (any 7-to-40 hex token in either case between alphanumeric boundaries
  containing `a`-`f` after lower-casing, or a 7-to-40 digit token directly
  after `at`, `@`, `commit`, `head`, or `sha` with an optional colon and
  trailing alphanumeric boundary or alone in a CommonMark-normalised code span;
  other digit runs stay ignored), or a ticked entry that names no commit
  reference matching the head. A line break inside an HTML comment joins the
  text on both sides, as GitHub renders it.
  - A head-bound (`make verify-all`) entry also refuses unescaped `*`, `~`, `[`,
    `&`, or `$` in plain text outside code spans, backslash escapes, HTML
    comments, and autolinks, and refuses any code span or accepted autolink
    directly preceded or followed by an ASCII letter or digit (including the
    character where scanning resumes after a multi-line code span closes);
    escape the punctuation with `\` or separate the code span or autolink from
    adjacent letters and digits with a space. A `]` stays allowed because every
    link, image, and footnote opens with an unescaped `[`, which the entry
    refuses.
- R5 reports each listed AI-typical word or phrase at its starting body line
  in the first `## Description` and the first
  `## Pre-Merge Verification Checklist`. Each section ends at the next
  top-level `## ` heading recognised by R0 or the end of the body, so
  appended sections such as `## Summary by Sourcery` fall outside the check.
  R5 skips fenced and indented code blocks, HTML comment blocks through the
  first `-->` on the closing line, and the matched template stem of each
  checklist entry. For a wrapped stem it masks all source on each stem line
  before the last and stops at the stem's end on the final line.
  The raw pass reads the remaining Markdown source, including the text after
  that `-->` on the same line, code spans, link and image destinations,
  titles, autolinks, raw inline HTML tags and inline comments. Three whole
  deletion views of the same stem-masked source remove every `*`, `_` and `~`,
  every character of Unicode category `Cf` (format) and a backslash directly
  before a line feed, which CommonMark renders as a hard line break.
  One keeps all inline comments, one removes the R0 comment ranges and line
  breaks inside them, and one scans left to right for `<!-->`, `<!--->` or
  `<!--` through the first later `-->`, regardless of surrounding markup.
  A fourth reading takes each opener inside a local comment range and joins
  text since the previous opener to the local view after the range ends,
  deleting the same characters in both parts. In each part it counts a run of
  Unicode whitespace as one character. It takes at most 24 characters on each
  side of the join. A match that starts at the first character or ends at the
  last character of such a window reads that neighbour from the source, because
  the cut leaves no neighbour in the window.
  Each view match must pass word boundaries on either the
  view or the source. Every pass checks every occurrence of an entry,
  overlapping occurrences included. R5 reports the same entry at the same
  source start once across all passes. Matches stay within a paragraph,
  heading or comment-block tail because R0 ends a paragraph at a blank source
  line and R5 reads each block separately. Other backslashes stay literal.
  This scan can report wording a renderer hides or splits with literal
  delimiters. For example,
  `deep\n**\ndive` produces `deep dive` even though CommonMark renders the
  `**`. R5 also reports `deep\n~~<!-- a -->~~\ndive` as `deep dive`, whether
  the tildes render in CommonMark or form an empty strikethrough on GitHub.
  In `A <!-- a piv<!-- b -->otal`, the fourth reading reports `pivotal` even
  though the comment hides `piv`.
  A Markdown syntax refusal stops the check before R5.
  Issue #38 tracks reading inline Markdown with a pinned parser. Until then,
  R5 cannot join a listed word or phrase across other inline syntax, including
  code-span backticks, link or image brackets and destinations, autolinks,
  raw HTML tags and character references such as `&#111;` or `&amp;`.
  Matches use Unicode case folding, which does not normalise compatibility
  forms such as fullwidth letters, and R5 does not match letters from other
  scripts that look like ASCII letters. ASCII letters and digits are word
  characters. A touching run of underscores permits a boundary at a text
  edge or when the character beyond the run is neither an ASCII letter nor
  a digit. A run of Unicode whitespace can separate phrase words. Unicode
  whitespace is `str.isspace()` of the Python that runs the check: every
  CommonMark 0.31.2 Unicode whitespace character plus U+000B, U+001C to
  U+001F, U+0085, U+2028 and U+2029. The `Cf` set comes from the Unicode
  database of that Python. R5 reports the following inputs although a
  renderer shows the characters: a phrase split by one of those extra
  whitespace characters, a visible format character such as U+0600 ARABIC
  NUMBER SIGN between two parts of a listed word, and a backslash before a
  line feed inside a code span.
  The listed contraction accepts straight or curly apostrophes, and phrases
  listed with `!` require it. Entries ending in `!` have only a left boundary
  check, so `Certainly!_id` is reported. The fixed list contains 35 word forms
  and seven phrases drawn from Wikipedia's *Signs of AI writing*, revision
  1389425302, sections *High density of AI vocabulary words* and
  *Collaborative communication*. Findings are in body order by line, then
  position on the line. For `vibrant, crucial` on line 9, the first diagnostic
  is

  ```text
  pr-body: AI-typical wording 'vibrant' at line 9 (Wikipedia: Signs of AI writing, revision 1389425302); rephrase in plain words
  ```

## Workflow

[.github/workflows/pr-body.yml](../../.github/workflows/pr-body.yml) runs on
`pull_request` events (`opened`, `synchronize`, `reopened`,
`ready_for_review`, `edited`) targeting `main` and `lts-*`. It checks out the
base revision (`github.event.pull_request.base.sha`) to run the base checker
against the base template, falling back to `github.event.pull_request.head.sha`
with an explicit `::warning` annotation only while the base revision has no
`tools/pr_body/check.py` (bootstrap). It fetches the live body and head from
one GitHub REST API response with a 60-second deadline and saves them in
`$RUNNER_TEMP/pr-event.json`. The JSON string preserves any trailing newline
in the body. The workflow passes the file via `--event` and the run's head via
`--expect-head`. If the heads differ, the superseded run emits a notice and
gives no body verdict. Run steps get workflow values from `env:`. On a draft
from any author but `renovate[bot]`, a run fails at its first step without
checking the body; marking the pull request ready for review starts the run
that checks it. Not every pull request event produces a run or a verdict: the
job-level `if:` skips pull requests opened by the login `renovate[bot]`, drafts
included
(GitHub ignores case when it compares strings, and logins are unique
regardless of case), whose generated body does not follow the pull request
template, while every other author, other bots included, keeps the check;
GitHub starts no `pull_request` run while the pull request has a merge
conflict, or when the head commit message holds a skip instruction such as
`[skip ci]` (GitHub docs, "Events that trigger workflows" `pull_request` note
and "Skipping workflow runs", `github/docs` `main` `eef35892c291` checked
2026-12-02); the concurrency group cancels an in-progress run when a newer
event arrives for the same pull request and head; and a run whose event head
is no longer the live head gives no verdict, and nothing guarantees that a
later run gives one. When the job runs, it runs on a Linux runner because it
checks forge data. `check.py` is standard-library Python with no platform
branch, and `tests/test_pr_body_check.py` runs on every platform the
repository gates run on.

The check is advisory: the `renovate[bot]` author condition alone keeps the job
out of the engine's derived required checks, and
[.github/rulesets/main.json](../../.github/rulesets/main.json) does not list
it. Do not remove that condition without deciding to make the check required:
the engine would then derive the job as a required check.

## Why not `praetorctl forge validate-pr`

`praetorctl forge validate-pr` always requires a signed exit-0 receipt in the
pull request body, and `praetorctl gate run` mints no receipt when the
repository root holds neither `go.mod` nor `Cargo.lock` (Praetor
`cmd/standardsctl/gate.go` lines 87-90).

## Tests

Unit tests live in
[tests/test_pr_body_check.py](../../tests/test_pr_body_check.py):

```sh
python3 -I -m unittest discover -s tests -p 'test_pr_body_check.py' -v
```

<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# Pull request body check

[tools/pr_body/check.py](check.py) checks a pull request body against
[.github/pull_request_template.md](../../.github/pull_request_template.md) and
the pull request head commit.

## Run before opening or editing a pull request

Check the body file against `HEAD` before calling `gh pr create` or
`gh pr edit`:

```sh
python3 -I tools/pr_body/check.py --body-file body.md --head "$(git rev-parse HEAD)"
```

Every new commit changes `HEAD`. After each push, re-run verification on the
new head commit and restate the `make verify-all` checklist line with that head
commit prefix before updating the pull request body.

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
  without `-->`). Opening and closing fences allow at most three leading
  spaces, and a closing fence uses at least as many of the opening character
  followed only by spaces or tabs. Code fences and HTML comments are stripped
  together in one pass while honouring CommonMark backslash escapes and
  paragraph-scoped code spans, so neither opens inside the other and lines
  inside either never count toward headings, description text, checklist items,
  or head binding:
  - Outside code spans, a backslash before an ASCII punctuation character makes
    that character literal: `\`` never opens or joins a backtick string, `\\`
    followed by `` ` `` opens a code span normally, and `\<` prevents `\<!--`
    from opening an HTML comment. Inside a code span, backslashes are literal
    and do not stop its closing backtick string from closing.
  - An unescaped backtick string may close on a later line of the same
    paragraph (consecutive non-blank lines in which no following line starts a
    list item, ATX heading, block quote, thematic break, code fence, or `<!--`
    HTML comment block, never crossing a blank line, list item line, or
    heading). `<!--` inside a matched code span is literal text; precedence
    between a matched code span and `<!--` is leftmost first, and an opener
    with no closer of equal length is literal text. Code span content converts
    line endings to spaces and strips one leading and one trailing space when
    both are present and the content is not all spaces.
- Any `## ` heading (indented zero to three spaces; four spaces are not a
  heading) from the template (`Description`,
  `Pre-Merge Verification Checklist`) missing, repeated, or out of order
  outside code fences and HTML comments. Extra `## ` headings between or after
  them are allowed, and commented-out `## ` headings are ignored.
- A `## Description` section with no non-blank text left outside code fences
  and HTML comments (`<!-- ... -->`), after commented `## ` subheadings inside
  it are stripped.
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
  - Each `- [ ]` or `- [x]` (or `* [ ]` / `* [x]`) checklist entry pairs raw
    and stripped plain section lines by index, reading indent and block starts
    from the raw line and blankness and entry text from the plain line. The
    content column is the raw column of the `-` or `*` marker plus two after
    `expandtabs(4)`. A following line that is not a checklist task line belongs
    to the entry when its raw indent after `expandtabs(4)` is at least the
    content column (after any number of raw blank lines, which stay as
    paragraph breaks inside the entry), or when it is a lazy continuation line:
    its plain form is non-blank, the previous line of the entry is non-blank in
    its plain form, no blank line came between, and the raw line starts no list
    item, ATX heading, block quote, thematic break, code fence, or `<!--` HTML
    comment block (indented zero to three spaces). Any other non-blank raw line
    below the content column (including a fence or HTML comment line whose
    plain form is blank) ends the entry, a blank line before a line indented
    below the content column ends the entry, and nested task items start
    entries of their own. Stems, `n/a:` tails, and commit tokens read the whole
    entry text, so wrapped stems and continuation-line notes match.
- Any head-bound (`make verify-all`) checklist entry whose stripped text names
  a stale commit reference not matching a 7-to-40 hex prefix of the head commit
  (any 7-to-40 hex token in either case between alphanumeric boundaries
  containing `a`-`f` after lower-casing, or a 7-to-40 digit token directly
  after `at`, `@`, `commit`, `head`, or `sha` with an optional colon and
  trailing alphanumeric boundary or alone in a CommonMark-normalised code span;
  other digit runs stay ignored), or a ticked entry that names no commit
  reference matching the head.

## Workflow

[.github/workflows/pr-body.yml](../../.github/workflows/pr-body.yml) runs on
`pull_request` events (`opened`, `synchronize`, `reopened`,
`ready_for_review`, `edited`) targeting `main` and `lts-*`. It checks out the
base revision (`github.event.pull_request.base.sha`) to run the base checker
against the base template, falling back to `github.event.pull_request.head.sha`
with an explicit `::warning` annotation only while the base revision has no
`tools/pr_body/check.py` (bootstrap). It fetches the live pull request body
from the GitHub REST API with a 60-second deadline into
`$RUNNER_TEMP/pr-body.md` and runs `tools/pr_body/check.py` with `--body-file`
and `--head`, passing workflow values via `env:` rather than `run:`
expressions. The job runs once per pull request event on a Linux runner
because it checks forge data, not platform behaviour; `check.py` is
standard-library Python with no platform branch, and
`tests/test_pr_body_check.py` runs on every platform the repository gates run
on. The check is advisory because the job-level
`if: github.event.pull_request.draft != true` condition keeps it out of the
derived required checks, and
[.github/rulesets/main.json](../../.github/rulesets/main.json) does not list it.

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

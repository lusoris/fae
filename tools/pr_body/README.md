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

- Unreadable files, invalid UTF-8, invalid event JSON, missing
  `pull_request.body` or `pull_request.head.sha` keys, or a head SHA that is
  not 40 lowercase hex characters.
- A body above 65,536 UTF-8 bytes or 2,000 lines after normalising CRLF and
  lone CR to LF.
- A template missing the expected `## ` headings or five checklist keys.

Body findings exit with code `1`:

- An empty or whitespace-only body.
- An unclosed ``` or ~~~ code fence. Lines inside a code fence never count
  toward headings, description text, checklist items, or head binding.
- Any `## ` heading from the template (`Description`,
  `Pre-Merge Verification Checklist`) missing, repeated, or out of order
  outside code fences. Extra `## ` headings between or after them are allowed.
- A `## Description` section with no non-blank text left after removing HTML
  comments (`<!-- ... -->`).
- Any of the five checklist items (`make verify-all`, `HISS`, `3D`,
  `compile-context`, `Conventional Commits`, matched case-insensitively by
  first match) missing under `## Pre-Merge Verification Checklist`, or left
  unticked without `n/a: <reason>`.
- A ticked `make verify-all` checklist line that names no 7-to-40 lowercase hex
  prefix of the head commit, or that names another hex commit token not
  matching the head.

## Workflow

[.github/workflows/pr-body.yml](../../.github/workflows/pr-body.yml) runs
`python3 -I tools/pr_body/check.py --event "$GITHUB_EVENT_PATH"` on
`pull_request` events (`opened`, `synchronize`, `reopened`,
`ready_for_review`, `edited`) targeting `main` and `lts-*`. It reads the body
from the Actions event file rather than workflow expression or shell
interpolation. It is not a required status check until added to
[.github/rulesets/main.json](../../.github/rulesets/main.json) and applied.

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

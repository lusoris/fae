# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that every action a workflow uses is pinned to a full commit id.

A tag or a branch can move to other code after review; a 40-character commit
id cannot. Each `uses:` line under .github/workflows names either a local
action (`./...`) or `owner/repo[/path]@<40 lowercase hex>` followed by a
version comment such as `# v7.0.1`. The reader is an allow-list: any other
shape is a fault, and so is any other spelling of a `uses` key (quoted, in a
flow mapping, with the value on the next line, escaped or as a complex key).
Comment lines are skipped. Planted lines show each refusal.
"""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
PINNED = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s+#\s+v\d+(?:\.\d+)*\S*$")
OTHER_USES = re.compile(r"""\buses\b["']?\s*:""")
ESCAPED_KEY = re.compile(r"""(?:^\s*(?:-\s+)?|[{,]\s*)"[^"\n]*\\[^"\n]*"\s*:""")
COMPLEX_KEY = re.compile(r"^\s*(?:-\s+)?\?(?:\s|$)")
COMMENT = re.compile(r"^\s*#")
MAX_FILES = 64
MAX_LINES = 5000
PIN = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def workflow_files() -> list[pathlib.Path]:
    """Return the workflow files of this repository; more than MAX_FILES is an error, not a silent cut."""
    files = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    if len(files) > MAX_FILES:
        raise ValueError(f"{len(files)} workflow files, more than the bound of {MAX_FILES}")
    return files


def unsupported_uses(line: str) -> bool:
    """Return whether a line that is not a plain `uses:` line still names or may hide a `uses` key."""
    return bool(OTHER_USES.search(line) or ESCAPED_KEY.search(line) or COMPLEX_KEY.match(line))


def pin_faults(text: str, name: str) -> tuple[list[str], int]:
    """Return the pin faults of one workflow text and how many `uses:` lines it holds."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"], 0
    faults = []
    count = 0
    for number, line in enumerate(lines, start=1):
        if COMMENT.match(line):
            continue
        match = USES.match(line)
        if match is None:
            if unsupported_uses(line):
                faults.append(f"{name}:{number}: unsupported uses form; "
                              "write `uses: owner/repo@<commit>  # v<version>`")
            continue
        count += 1
        ref = match["ref"]
        if ref.startswith("./"):
            continue
        if not PINNED.match(ref):
            faults.append(f"{name}:{number}: {ref} is not pinned to a full commit id")
        elif not VERSION_COMMENT.match(match["rest"]):
            faults.append(f"{name}:{number}: {ref} carries no version comment")
    return faults, count


class WorkflowPinTest(unittest.TestCase):
    """Pin rules for the uses: lines of the workflows."""

    def test_every_workflow_action_is_pinned(self) -> None:
        """Every workflow of this repository passes, and holds at least one uses: line."""
        files = workflow_files()
        self.assertTrue(files, "no workflow files found")
        faults: list[str] = []
        total = 0
        for path in files:
            found, count = pin_faults(path.read_text(encoding="utf-8"), path.name)
            faults.extend(found)
            total += count
        self.assertGreater(total, 0, "no uses: line found; the check would pass vacuously")
        self.assertEqual(faults, [])

    def test_pinned_and_local_actions_pass(self) -> None:
        """A full commit id with a version comment and a local action are accepted."""
        text = (f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
                f"        uses: github/codeql-action/init@{PIN}  # v4.39.5\n"
                "      - uses: ./.github/actions/setup\n")
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 3))

    def test_tag_and_branch_are_refused(self) -> None:
        """A tag or a branch name in place of a commit id is a fault."""
        for ref in ("actions/checkout@v7", "actions/checkout@main"):
            with self.subTest(ref=ref):
                faults, _ = pin_faults(f"      - uses: {ref}  # v7\n", "bad.yml")
                self.assertEqual(faults, [f"bad.yml:1: {ref} is not pinned to a full commit id"])

    def test_short_or_uppercase_commit_id_is_refused(self) -> None:
        """A commit id one character short, with a non-hex character or upper case is a fault."""
        for pin in (PIN[:39], PIN[:39] + "g", PIN.upper()):
            with self.subTest(pin=pin):
                faults, _ = pin_faults(f"        uses: actions/checkout@{pin}  # v7.0.1\n", "bad.yml")
                self.assertEqual(len(faults), 1)
                self.assertIn("is not pinned", faults[0])

    def test_quoted_or_docker_reference_is_refused(self) -> None:
        """Shapes outside the allow-list, a quoted reference and a docker image, are faults."""
        for ref in (f'"actions/checkout@{PIN}"', "docker://alpine:3"):
            with self.subTest(ref=ref):
                faults, _ = pin_faults(f"        uses: {ref}  # v7.0.1\n", "bad.yml")
                self.assertEqual(len(faults), 1)

    def test_missing_version_comment_is_refused(self) -> None:
        """A pinned reference without a `# v<version>` comment is a fault."""
        for rest in ("", "  # pinned", "  #v7"):
            with self.subTest(rest=rest):
                faults, _ = pin_faults(f"        uses: actions/checkout@{PIN}{rest}\n", "bad.yml")
                self.assertEqual(faults, [f"bad.yml:1: actions/checkout@{PIN} carries no version comment"])

    def test_line_bound(self) -> None:
        """A file at the line bound is read; one line more is a fault, not a silent cut."""
        at_bound = "\n" * (MAX_LINES - 1) + f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        self.assertEqual(pin_faults(at_bound, "edge.yml"), ([], 1))
        faults, count = pin_faults(at_bound + "\n", "edge.yml")
        self.assertEqual((len(faults), count), (1, 0))
        self.assertIn("more than the bound", faults[0])

    def test_other_uses_forms_are_refused(self) -> None:
        """A quoted, flow-mapped, split, spaced, escaped or complex `uses` key is a fault next to a pinned line."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - "uses": actions/checkout@v7', "      - {uses: actions/checkout@v7}",
                     f"      - {{uses: actions/checkout@{PIN}}}  # v7.0.1", "      - 'uses': actions/checkout@v7",
                     "      - !!str uses: actions/checkout@v7", "      - uses:\n          actions/checkout@v7",
                     "      - uses : actions/checkout@v7", r'      - "\u0075ses": actions/checkout@v7',
                     "      - ? uses\n        : actions/checkout@v7"):
            with self.subTest(form=form):
                faults, count = pin_faults(form + "\n" + pinned, "bad.yml")
                self.assertEqual(count, 1)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("unsupported uses form", faults[0])

    def test_prose_and_comments_naming_uses_pass(self) -> None:
        """A step name using the word and a comment line holding `uses:` are no fault."""
        text = ("      - name: Show which runner the job uses\n"
                "        # uses: actions/checkout@v7 was the old line\n"
                f"        uses: actions/checkout@{PIN}  # v7.0.1\n")
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 1))

    def test_workflow_file_bound(self) -> None:
        """The workflow list of this repository stays within MAX_FILES."""
        self.assertLessEqual(len(workflow_files()), MAX_FILES)


if __name__ == "__main__":
    unittest.main()

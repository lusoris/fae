# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that every action a workflow uses is pinned to a full commit id.

A tag or a branch can move to other code after review; a 40-character commit
id cannot. Each `uses:` line of a workflow under .github/workflows and of a
local action's action.yml or action.yaml under .github/actions names either
`owner/repo[/path]@<40 lowercase hex>` followed by a version comment such as
`# v7.0.1`, or a local action or workflow inside those two folders, whose own
`uses:` lines this test reads too. The reader is an allow-list: any other
shape is a fault, and so is any other spelling of a `uses` key (quoted, in a
flow mapping, with the value on the next line, escaped, as a complex key or as
an alias). Comment lines are skipped. Planted lines show each refusal.
"""

from __future__ import annotations

import itertools
import pathlib
import re
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
ACTIONS = ROOT / ".github" / "actions"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
PINNED = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s+#\s+v\d+(?:\.\d+)*\S*$")
OTHER_USES = re.compile(r"""\buses\b["']?\s*:""")
ESCAPED_KEY = re.compile(r"""(?:^\s*(?:-\s+)?|[{,]\s*)"[^"\n]*\\[^"\n]*"\s*:""")
COMPLEX_KEY = re.compile(r"^\s*(?:-\s+)?\?(?:\s|$)")
ALIAS_KEY = re.compile(r"""(?:^\s*(?:-\s+)*|[{,\[]\s*)\*[^\s\[\]{},]+\s*:""")
SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"
LOCAL = re.compile(rf"^\./\.github/(?:actions/{SEGMENT}(?:/{SEGMENT})*|workflows/{SEGMENT}\.ya?ml)$")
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


def action_files(root: pathlib.Path = ACTIONS) -> list[pathlib.Path]:
    """Return the local action metadata files under root; more than MAX_FILES is an error, not a silent cut."""
    found = itertools.islice(itertools.chain(root.rglob("action.yml"), root.rglob("action.yaml")), MAX_FILES + 1)
    files = sorted(found)
    if len(files) > MAX_FILES:
        raise ValueError(f"more than {MAX_FILES} local action files under {root}")
    return files


def unsupported_uses(line: str) -> bool:
    """Return whether a line that is not a plain `uses:` line still names or may hide a `uses` key."""
    return bool(OTHER_USES.search(line) or ESCAPED_KEY.search(line) or COMPLEX_KEY.match(line)
                or ALIAS_KEY.search(line))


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
            if not LOCAL.match(ref):
                faults.append(f"{name}:{number}: {ref} is a local action outside .github/actions and .github/workflows")
            continue
        if not PINNED.match(ref):
            faults.append(f"{name}:{number}: {ref} is not pinned to a full commit id")
        elif not VERSION_COMMENT.match(match["rest"]):
            faults.append(f"{name}:{number}: {ref} carries no version comment")
    return faults, count


class WorkflowPinTest(unittest.TestCase):
    """Pin rules for the uses: lines of the workflows."""

    def test_every_workflow_action_is_pinned(self) -> None:
        """Every workflow and local action of this repository passes, and they hold at least one uses: line."""
        files = workflow_files()
        self.assertTrue(files, "no workflow files found")
        faults: list[str] = []
        total = 0
        for path in [*files, *action_files()]:
            found, count = pin_faults(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())
            faults.extend(found)
            total += count
        self.assertGreater(total, 0, "no uses: line found; the check would pass vacuously")
        self.assertEqual(faults, [])

    def test_pinned_and_local_actions_pass(self) -> None:
        """A full commit id with a version comment, a local action and a local workflow are accepted."""
        text = (f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
                f"        uses: github/codeql-action/init@{PIN}  # v4.39.5\n"
                "      - uses: ./.github/actions/setup\n"
                "      - uses: ./.github/actions/a/b\n"
                "    uses: ./.github/workflows/reuse.yml\n")
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 5))

    def test_local_refs_outside_the_folders_are_refused(self) -> None:
        """A local reference outside .github/actions and .github/workflows, through .. or a hidden name is a fault."""
        for ref in ("./tools/act", "./.github/actions/../x", "./.github/actions/.hidden", "./x",
                    "./.github/workflows/sub/x.yml", "./.github/actions/"):
            with self.subTest(ref=ref):
                faults, count = pin_faults(f"      - uses: {ref}\n", "bad.yml")
                self.assertEqual(count, 1)
                self.assertEqual(faults, [f"bad.yml:1: {ref} is a local action outside .github/actions and "
                                          ".github/workflows"])

    def test_local_action_metadata_is_scanned(self) -> None:
        """Action metadata under the actions folder is found as action.yml and action.yaml, nested or not."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            self.assertEqual(action_files(root / "missing"), [])
            (root / "setup").mkdir()
            (root / "setup" / "action.yml").write_text("runs:\n  steps:\n    - uses: actions/checkout@v7\n",
                                                       encoding="utf-8")
            (root / "a" / "b").mkdir(parents=True)
            (root / "a" / "b" / "action.yaml").write_text("runs:\n  using: node24\n", encoding="utf-8")
            files = action_files(root)
            self.assertEqual([path.relative_to(root).as_posix() for path in files],
                             ["a/b/action.yaml", "setup/action.yml"])
            self.assertEqual(pin_faults(files[1].read_text(encoding="utf-8"), "setup/action.yml"),
                             (["setup/action.yml:3: actions/checkout@v7 is not pinned to a full commit id"], 1))

    def test_action_file_bound(self) -> None:
        """MAX_FILES action files are read; one more is an error, not a silent cut."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            for index in range(MAX_FILES + 1):
                (root / f"a{index}").mkdir()
            for index in range(MAX_FILES):
                (root / f"a{index}" / "action.yml").write_text("", encoding="utf-8")
            self.assertEqual(len(action_files(root)), MAX_FILES)
            (root / f"a{MAX_FILES}" / "action.yaml").write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                action_files(root)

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
        """A quoted, flow-mapped, split, spaced, escaped (also tagged, anchored or listed) or complex `uses` key is a
        fault next to a pinned line."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - "uses": actions/checkout@v7', "      - {uses: actions/checkout@v7}",
                     f"      - {{uses: actions/checkout@{PIN}}}  # v7.0.1", "      - 'uses': actions/checkout@v7",
                     "      - !!str uses: actions/checkout@v7", "      - uses:\n          actions/checkout@v7",
                     "      - uses : actions/checkout@v7", r'      - "\u0075ses": actions/checkout@v7',
                     r'      - !!str "\u0075ses": actions/checkout@v7', r'      - &k "\u0075ses": actions/checkout@v7',
                     r'      - ["\u0075ses": actions/checkout@v7]', "      - ? uses\n        : actions/checkout@v7"):
            with self.subTest(form=form):
                faults, count = pin_faults(form + "\n" + pinned, "bad.yml")
                self.assertEqual(count, 1)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("unsupported uses form", faults[0])

    def test_alias_keys_are_refused(self) -> None:
        """An alias in key position may stand for a `uses` key, so it is a fault; an anchor on a value is none."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ("      - *k : actions/checkout@v7", "      *k: x", "    {*k : x}", "    - [*k : x]"):
            with self.subTest(form=form):
                faults, count = pin_faults(form + "\n" + pinned, "bad.yml")
                self.assertEqual(count, 1)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("unsupported uses form", faults[0])
        self.assertEqual(pin_faults("      - name: &k uses\n" + pinned, "ok.yml"), ([], 1))
        self.assertEqual(pin_faults("    - cron: '41 4 * * 3'\n" + pinned, "ok.yml"), ([], 1))

    def test_prose_and_comments_naming_uses_pass(self) -> None:
        """A step name using the word and a comment line holding `uses:` are no fault."""
        text = ("      - name: Show which runner the job uses\n"
                "        # uses: actions/checkout@v7 was the old line\n"
                f"        uses: actions/checkout@{PIN}  # v7.0.1\n")
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 1))

    def test_uses_text_in_values_and_comments_passes(self) -> None:
        """`uses:` inside a block scalar, a quoted value, a list of strings or a trailing comment is no key."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for extra in ("      - run: |\n          echo 'uses: actions/checkout@v7'\n",
                      "      - run: |\n          uses: actions/checkout@v7\n\n          echo done\n",
                      "      - run: >-  # folded\n          uses: actions/checkout@v7\n",
                      "      - name: 'list uses: entries'\n        run: true\n",
                      '      - name: "list \\"uses\\": entries"\n',
                      "      - run: make  # uses: entries\n",
                      "      - with:\n          args: [\"uses: x\", 'uses: y', plain]\n"):
            with self.subTest(extra=extra):
                self.assertEqual(pin_faults(pinned + extra + pinned, "ok.yml"), ([], 2))

    def test_skipped_text_ends_where_yaml_ends_it(self) -> None:
        """A block scalar ends at its key's column or at a line shallower than its first line; a `uses` key opens
        no skipped body."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        late = "bad.yml:4: actions/checkout@v7 is not pinned to a full commit id"
        cases = (("      - run: |\n          echo a\n        uses: actions/checkout@v7\n", ([late], 2)),
                 ("      - run: |\n            echo a\n          uses: actions/checkout@v7\n", ([late], 2)),
                 ("      - uses: |\n          uses: actions/checkout@v7\n",
                  (["bad.yml:2: | is not pinned to a full commit id",
                    "bad.yml:3: actions/checkout@v7 is not pinned to a full commit id"], 3)))
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(pin_faults(pinned + text, "bad.yml"), want)

    def test_text_after_an_unread_line_gets_no_exemption(self) -> None:
        """After a line that may open a multi-line quote or flow node, a block key, a quoted value and a comment
        line holding a quote are read for `uses` keys, since the quote may close there and a key follow it."""
        for text in ('      - {name: "a\n         # b", uses: actions/checkout@v7}\n',
                     '      - {name: "a\n         run: |\n           ", uses: actions/checkout@v7}\n',
                     "      - {a: \"x\n         name: '\", uses: actions/checkout@v7, b: '\n         '}\n"):
            with self.subTest(text=text):
                faults, count = pin_faults(text, "bad.yml")
                self.assertEqual(count, 0)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("unsupported uses form", faults[0])

    def test_workflow_file_bound(self) -> None:
        """The workflow list of this repository stays within MAX_FILES."""
        self.assertLessEqual(len(workflow_files()), MAX_FILES)


if __name__ == "__main__":
    unittest.main()

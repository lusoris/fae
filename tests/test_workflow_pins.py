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
flow mapping, with the value on the next line, escaped, continued across lines
with a backslash, as a complex key with or without properties or in flow, or as
an alias). Comment lines, the body of a
`|` or `>` block scalar (with or without an indentation digit or properties)
and a line that holds one complete key or value (plain, quoted, an empty flow
mapping or a one-line flow list of names) are not read for keys. The first line
the reader cannot read that way may open a quote or a flow node that ends on a
later line, so it ends these exemptions for the rest of the file: from there
every line is read, and so is a comment line that holds a quote. Planted lines
show each refusal.
"""

from __future__ import annotations

import itertools
import pathlib
import re
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
ACTIONS = ROOT / ".github" / "actions"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
PINNED = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s+#\s+v\d+(?:\.\d+)*\S*$")
OTHER_USES = re.compile(r"""\buses\b["']?\s*:""")
BLOCK_PREFIX = re.compile(r"\s*(?:-\s+)*")
KEY_PROPERTY = r"(?:!<[^>\s]*>|[!&][^\s,\[\]{}]*)\s+"
KEY_PROPERTIES = re.compile(rf"(?:{KEY_PROPERTY})*")
ALIAS_KEY = re.compile(r"\*[^\s\[\]{},]+\s*:")
KEY_COLON = re.compile(r"\s*:")
VALUE_START = re.compile(r":(?=$|[\s\[\]{},])")
SPACES = re.compile(r"\s*")
INLINE_COMMENT = re.compile(r"(?<!\S)#")
SQ = r"'(?:[^'\n]|'')*'"
DQ = r'"(?:[^"\\\n]|\\.)*"'
PLAIN = r"""(?:[^\s\-?:,\[\]{}#&*!|>'"%@`]|[-?:](?=\S))(?:[^:\n]|:(?=\S))*?"""
FLOW_PLAIN = r"""(?:[^\s\-?:,\[\]{}#&*!|>'"%@`]|[-?:](?=[^\s,\[\]{}]))(?:[^:,\[\]{}#'"\n]|:(?=[^\s,\[\]{}]))*"""
FLOW_ITEM = rf"(?:{SQ}|{DQ}|{FLOW_PLAIN})"
VALUE = rf"(?:{SQ}|{DQ}|\[\s*(?:{FLOW_ITEM}\s*(?:,\s*{FLOW_ITEM}\s*)*)?\]|\{{\s*\}}|{PLAIN})"
KEY = r"""(?:(?!uses:)[A-Za-z0-9_-]+|'(?!uses')[A-Za-z0-9_-]+'|"(?!uses")[A-Za-z0-9_-]+")"""
NODE = re.compile(rf"^ *(?:-\s+)*(?:{KEY}:(?:\s+{VALUE})?|{VALUE})(?:\s+#.*)?\s*$")
BLOCK_HEADER = r"[|>](?:[1-9][+-]?|[+-][1-9]?)?"
BLOCK = re.compile(
    rf"^ *(?:-\s+)*(?!uses:)(?P<key>[A-Za-z0-9_-]+):\s+(?:[!&]\S*\s+)*(?P<header>{BLOCK_HEADER})(?:\s+#.*)?\s*$"
)
OPENERS = re.compile(r"""['"\[{]""")
QUOTE = re.compile(r"""['"]""")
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


def quote_tail(line: str, start: int, quote: str) -> tuple[int, bool]:
    """Locate the closing quote and detect a trailing unpaired backslash. PyYAML validates escape spellings."""
    skip = False
    for pos in range(start, len(line)):
        if skip:
            skip = False
            continue
        ch = line[pos]
        if quote == '"' and ch == "\\":
            skip = True
        elif ch == quote:
            if quote != "'" or not line.startswith("''", pos):
                return pos, False
            skip = True
    return len(line), skip


def scan_quoted_key(line: str, pos: int, position: str) -> tuple[bool, int | None, int]:
    """Classify a double-quoted key candidate as escaped, continued or neither."""
    end, continued = quote_tail(line, pos + 1, line[pos])
    if position != "key" or line[pos] != '"':
        return False, None, end
    if continued:
        return False, pos, end
    fault = end < len(line) and line.find("\\", pos + 1, end) != -1 and KEY_COLON.match(line, end + 1) is not None
    return fault, None, end


def after_quote(line: str, end: int) -> tuple[int, str]:
    """A colon after a closing quote may start a flow mapping value even without a following space."""
    colon = KEY_COLON.match(line, end)
    return (colon.end(), "value") if colon else (end, "")


def scan_key_line(line: str, quote: str = "") -> tuple[bool, int | None, str]:
    """Return a key fault, the offset of an odd-backslash continued key candidate, and any open quote.

    Consume each quoted span and property prefix at its start, so delimiters within either cannot start a second scan.
    """
    if quote:
        end, _ = quote_tail(line, 0, quote)
        if end == len(line):
            return False, None, quote
        pos, position = after_quote(line, end + 1)
    else:
        pos, position = BLOCK_PREFIX.match(line).end(), "key"
    return scan_line_keys(line, pos, position)


def scan_line_keys(line: str, pos: int, position: str) -> tuple[bool, int | None, str]:
    """Find key candidates after any quote carried over from a previous line."""
    for _ in range(pos, len(line)):
        pos = SPACES.match(line, pos).end()
        if position:
            pos = KEY_PROPERTIES.match(line, pos).end()
        if pos == len(line) or INLINE_COMMENT.match(line, pos):
            break
        ch = line[pos]
        if position == "key" and (ch == "?" or ALIAS_KEY.match(line, pos)):
            return True, None, ""
        if position and ch in "\"'":
            fault, continued, end = scan_quoted_key(line, pos, position)
            if fault:
                return True, None, ""
            if end == len(line):
                return False, continued, ch
            pos, position = after_quote(line, end + 1)
            continue
        position = "key" if ch in "{[," else "value" if VALUE_START.match(line, pos) else ""
        pos += 1
    return False, None, ""


def continued_key(lines: list[str], index: int, start: int) -> bool:
    """Return whether the double-quoted scalar opened at `lines[index][start]` closes before optional spaces and `:`.

    A backslash escapes the next character on its line or continues the scalar at the end of a line; an unclosed scalar
    or one spanning more than `MAX_LINES` lines stays a fault."""
    for cursor in range(index, len(lines)):
        if cursor - index >= MAX_LINES:
            return True
        line = lines[cursor]
        offset = start + 1 if cursor == index else 0
        end, _ = quote_tail(line, offset, '"')
        if end < len(line):
            return KEY_COLON.match(line, end + 1) is not None
    return True


def body_end(lines: list[str], start: int, column: int, step: int = 0) -> int:
    """Return the index of the first line after a block scalar body that starts at index start under a key at column.

    The body ends at the first non-blank line indented to the key's column or less, or below its explicit step or first
    line."""
    content = column + step if step else 0
    for index in range(start, len(lines)):
        line = lines[index]
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= column or indent < content:
            return index
        content = content or indent
    return len(lines)


def line_fault(lines: list[str], index: int, closed: bool, quote: str) -> tuple[bool, str]:
    """Return a potential `uses` fault and the quote state after this line.

    While every earlier line was read as complete (closed), a comment line or one complete key or value hides none.
    After that, a comment line may close an open quote, so one that holds a quote is read too."""
    line = lines[index]
    if COMMENT.match(line):
        if closed or not QUOTE.search(line):
            return False, quote
    elif closed and (NODE.match(line) or BLOCK.match(line)):
        return False, quote
    if OTHER_USES.search(line):
        return True, quote
    fault, start, quote = scan_key_line(line, quote)
    return fault or (start is not None and continued_key(lines, index, start)), quote


def ref_fault(ref: str, rest: str) -> str | None:
    """Return why the reference of one `uses:` line is refused, or None when it passes."""
    if ref.startswith("./"):
        return None if LOCAL.match(ref) else f"{ref} is a local action outside .github/actions and .github/workflows"
    if not PINNED.match(ref):
        return f"{ref} is not pinned to a full commit id"
    if not VERSION_COMMENT.match(rest):
        return f"{ref} carries no version comment"
    return None


def may_open_multiline_node(line: str) -> bool:
    """Return whether a line contains an opener and is outside the complete-line allow-list."""
    return bool(OPENERS.search(line) and not (COMMENT.match(line) or NODE.match(line)))


def pin_faults(text: str, name: str) -> tuple[list[str], int]:
    """Return the pin faults of one workflow text and how many `uses:` lines it holds."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"], 0
    faults = []
    count = skip = 0
    closed = True
    quote = ""
    for number, line in enumerate(lines, start=1):
        if number <= skip:
            continue
        match = None if COMMENT.match(line) else USES.match(line)
        if match is not None:
            count += 1
            fault = ref_fault(match["ref"], match["rest"])
            if fault is not None:
                faults.append(f"{name}:{number}: {fault}")
            continue
        fault, quote = line_fault(lines, number - 1, closed, quote)
        if fault:
            faults.append(f"{name}:{number}: unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`")
        block = BLOCK.match(line) if closed else None
        if block is not None:
            step = next((int(ch) for ch in block["header"] if ch.isdigit()), 0)
            skip = body_end(lines, number, block.start("key"), step)
        elif closed and may_open_multiline_node(line):
            closed = False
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
        """A quoted, flow-mapped, split, spaced, escaped or complex `uses` key (also with properties, nested dashes
        or in flow) is a fault next to a pinned line."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - "uses": actions/checkout@v7', "      - {uses: actions/checkout@v7}",
                     f"      - {{uses: actions/checkout@{PIN}}}  # v7.0.1", "      - 'uses': actions/checkout@v7",
                     "      - !!str uses: actions/checkout@v7", "      - uses:\n          actions/checkout@v7",
                     "      - uses : actions/checkout@v7", r'      - "\u0075ses": actions/checkout@v7',
                     r'      - !!str "\u0075ses": actions/checkout@v7', r'      - &k "\u0075ses": actions/checkout@v7',
                     r'      - ["\u0075ses": actions/checkout@v7]', "      - ? uses\n        : actions/checkout@v7",
                     "      - &s ? uses\n        : actions/checkout@v7",
                     "      - !!map ? |-\n          uses\n        : actions/checkout@v7",
                     r'      - {? "\u0075ses": actions/checkout@v7}',
                     r'      - {?"\u0075ses": actions/checkout@v7}',
                     "      - [? uses\n        : actions/checkout@v7]",
                     "      - - ? uses\n          : actions/checkout@v7"):
            with self.subTest(form=form):
                self._assert_one_unsupported_form(form + "\n" + pinned)

    def _assert_one_unsupported_form(self, text: str) -> None:
        """Assert `text` holds one pinned `uses` value and exactly one unsupported-form fault."""
        faults, count = pin_faults(text, "bad.yml")
        self.assertEqual(count, 1)
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("unsupported uses form", faults[0])

    def test_continued_double_quoted_key_is_refused(self) -> None:
        """A key-position double-quoted scalar continued across lines before `:` or left unclosed is refused."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        forms = (
            '- "us\\\n  es": actions/checkout@v4',
            '  "us\\\n  es": x',
            '- {"us\\\n  es": x}',
            '      - "us\\\n        es": actions/checkout@v7',
            '      - name: x\n        "us\\\n        es": actions/checkout@v7',
            '      - !!str &k "us\\\n        es": actions/checkout@v7',
            '      - &k !<tag:yaml.org,2002:str> "us\\\n        es": actions/checkout@v7',
            '      - {"us\\\n        es": actions/checkout@v7}',
            '      - {a: 1, "us\\\n        es": actions/checkout@v7}',
            '      - ["us\\\n        es": actions/checkout@v7]',
            '      - "a\\"us\\\\\\\n        es": actions/checkout@v7',
            '      - "u\\\n        \\"s": actions/checkout@v4',
            '      - "us\\\n        e\\\n        s": actions/checkout@v4',
        )
        for form in forms:
            with self.subTest(form=form):
                self._assert_one_unsupported_form(form + "\n" + pinned)
        for unclosed in ('      - "ubuntu-\\\n        24.04\n', '      - "ubuntu-\\\n'):
            with self.subTest(unclosed=unclosed):
                self._assert_one_unsupported_form(pinned + unclosed)
                faults, count = pin_faults(unclosed, "bad.yml")
                self.assertEqual(count, 0)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("unsupported uses form", faults[0])

    def test_continued_double_quoted_value_passes(self) -> None:
        """A double-quoted value continued across lines with a trailing backslash passes `pin_faults`."""
        matrix_text = (
            "jobs:\n"
            "  a:\n"
            "    strategy:\n"
            "      matrix:\n"
            "        os:\n"
            '          - "ubuntu-\\\n'
            '            24.04"\n'
        )
        run_text = (
            "steps:\n"
            "- run:\n"
            '    "echo \\\n'
            '    hello"\n'
        )
        for text in (matrix_text, run_text):
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        steps = (
            '      - run: "echo \\\n          hello"\n',
            '      - "run": "echo \\\n          hello"\n',
            '      - run:\n          "echo \\\n          hello"\n',
            '      - run:\n          "echo \\\n          more \\\n          hello"\n',
            '      - run:\n          "echo \\\n          \\": 1"\n',
        )
        for step in steps:
            with self.subTest(step=step):
                self.assertEqual(pin_faults(pinned + step, "ok.yml"), ([], 1))

    def test_continued_scalar_closing_boundaries(self) -> None:
        """Spaces before `:` after a closing quote still fault; comments, flow `,` and even `\\\\` runs do not."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for key_form in ('      - "us\\\n        es"   : actions/checkout@v4',
                         '      - {"us\\\n        es" : x}',
                         '      - "us\\\n        es"\t: x'):
            with self.subTest(key_form=key_form):
                self._assert_one_unsupported_form(key_form + "\n" + pinned)
        value_forms = (
            '      - "ubuntu-\\\n        24.04" # lts\n',
            '      - "ubuntu-\\\n        24.04" # note: not a key\n',
            '      - with:\n          os: ["ubuntu-\\\n            24.04", "ubuntu-26.04"]\n',
            '      - ["a", "ubuntu-\\\n          24.04", "b"]\n',
        )
        for value_form in value_forms:
            with self.subTest(value_form=value_form):
                self.assertEqual(pin_faults(pinned + value_form, "ok.yml"), ([], 1))
        self.assertIsNone(scan_key_line('- "a\\\\')[1])
        for even in ('- "a\\\\\n  b"\n', '- "a\\\\\n  b": x\n'):
            with self.subTest(even=even):
                self.assertEqual(pin_faults(even + pinned, "even.yml"), ([], 1))

    def test_continued_scalar_column_zero_escape_reset(self) -> None:
        """A trailing backslash continues onto column 0 without escaping its first character."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        escaped_quote = (
            "      - run:\n"
            '          "echo \\\n'
            '\\": 1"\n'
        )
        closing_col0 = (
            "      - run:\n"
            '          "echo \\\n'
            '": 1"\n'
        )
        self.assertEqual(pin_faults(pinned + escaped_quote, "ok.yml"), ([], 1))
        negative = pinned + closing_col0
        echo_lines = [
            number for number, line in enumerate(negative.splitlines(), start=1)
            if line.strip() == '"echo \\'
        ]
        self.assertEqual(len(echo_lines), 1)
        faults, count = pin_faults(negative, "bad.yml")
        self.assertEqual(count, 1)
        self.assertEqual(
            faults,
            [f"bad.yml:{echo_lines[0]}: unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`"],
        )
        first_line = '  "a\\'
        self.assertTrue(continued_key([first_line, '": x"'], 0, 2))
        self.assertFalse(continued_key([first_line, '\\": x"'], 0, 2))

    def test_continued_key_scan_bound_and_inner_uses(self) -> None:
        """`continued_key` scans at most `MAX_LINES` lines, and `uses:` inside a continued value still faults."""
        at_bound = ['  "echo \\', *(["  more \\"] * (MAX_LINES - 2)), '  done"']
        over_bound = ['  "echo \\', *(["  more \\"] * (MAX_LINES - 1)), '  done"']
        self.assertFalse(continued_key(at_bound, 0, 2))
        self.assertTrue(continued_key(over_bound, 0, 2))
        self.assertFalse(continued_key(["jobs:", *at_bound], 1, 2))
        self.assertTrue(continued_key(["jobs:", *over_bound], 1, 2))
        for inner in ('steps:\n- run:\n    "echo \\\n    uses: actions/checkout@v4"\n',
                      'steps:\n- run:\n    "echo \\\n    say uses: actions/checkout@v4"\n'):
            with self.subTest(inner=inner):
                faults, _ = pin_faults(inner, "bad.yml")
                self.assertTrue(faults)

    def test_unclosed_quoted_key_with_even_backslashes_is_not_continued_key(self) -> None:
        """An unclosed quoted key ending in even backslashes is not a continued key; `pin_faults` returns `([], 1)`."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        self.assertIsNone(scan_key_line('      - "us\\\\')[1])
        for step in ('      - "us\\\\\n        es": actions/checkout@v7\n',
                     '      - name: x\n        "us\\\\\n        es": actions/checkout@v7\n'):
            with self.subTest(step=step):
                self.assertEqual(pin_faults(step + pinned, "even.yml"), ([], 1))

    def test_alias_keys_are_refused(self) -> None:
        """An alias in key position may stand for a `uses` key, so it is a fault; an anchor on a value is none."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ("      - *k : actions/checkout@v7", "      *k: x", "    {*k : x}", "    - [*k : x]"):
            with self.subTest(form=form):
                self._assert_one_unsupported_form(form + "\n" + pinned)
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
                      "      - run: |2  # uses: actions/checkout@v7\n            echo a\n"
                      "          uses: actions/checkout@v7\n",
                      "      - name: 'list uses: entries'\n        run: true\n",
                      '      - name: "list \\"uses\\": entries"\n',
                      "      - run: make  # uses: entries\n",
                      "      - with:\n          args: [\"uses: x\", 'uses: y', plain]\n"):
            with self.subTest(extra=extra):
                self.assertEqual(pin_faults(pinned + extra + pinned, "ok.yml"), ([], 2))

    def test_skipped_text_ends_where_yaml_ends_it(self) -> None:
        """A block scalar ends at its key's column, below an explicit indent digit or below its first line; a `uses`
        key opens no skipped body."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        late = "bad.yml:4: actions/checkout@v7 is not pinned to a full commit id"
        early = "bad.yml:3: actions/checkout@v7 is not pinned to a full commit id"
        cases = (("      - run: |\n          echo a\n        uses: actions/checkout@v7\n", ([late], 2)),
                 ("      - run: |\n            echo a\n          uses: actions/checkout@v7\n", ([late], 2)),
                 ("      - run: |4\n          uses: actions/checkout@v7\n", ([early], 2)),
                 ("      - uses: |\n          uses: actions/checkout@v7\n",
                  (["bad.yml:2: | is not pinned to a full commit id", early], 3)))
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

    def test_continued_escaped_quote_colon_values_pass(self) -> None:
        """Continued double-quoted values holding `\\": ` pass at next-line, sequence-item and flow-item positions."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        steps = (
            '      - run:\n          "x\\": 1 \\\n          tail"\n',
            '      - run:\n          "x\\": 1 \\\n          mid \\\n          tail"\n',
            '      - run:\n          "x\\": 1 \\\n          tail"  # note\n',
            '      - with:\n          args:\n            - "x\\": 1 \\\n              tail"\n',
            '      - with:\n          args:\n            - "x\\": 1 \\\n              mid \\\n              tail"\n',
            '      - with:\n          args:\n            - "x\\": 1 \\\n              tail"  # note\n',
            '      - with:\n          args: ["x\\": 1 \\\n            tail", plain]\n',
            '      - with:\n          args: ["x\\": 1 \\\n            mid \\\n            tail", plain]\n',
            '      - with:\n          args: ["x\\": 1 \\\n            tail"  # note\n            , plain]\n',
            '      - with:\n          args: [plain, "x\\": 1 \\\n            tail"]\n',
        )
        for step in steps:
            with self.subTest(step=step):
                self.assertEqual(pin_faults(pinned + step, "ok.yml"), ([], 1))

    def test_closed_and_flow_continued_escaped_keys_are_refused(self) -> None:
        """`- "uses":`, single-line escaped keys (`"a\\"b":`) and flow continued escaped keys (`{"x\\": 1 \\`) fault."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        expected = (["bad.yml:1: unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`"], 1)
        forms = (
            '      - "uses": actions/checkout@v7',
            '      - "a\\"b": x',
            '      - "a\\"b\\"": x',
            r'      - "\u0075\u0073es": actions/checkout@v7',
            '      - {"x\\": 1 \\\n        y": z}',
            '      - {a: 1, "x\\": 1 \\\n        y": z}',
        )
        for form in forms:
            with self.subTest(form=form):
                self.assertEqual(pin_faults(form + "\n" + pinned, "bad.yml"), expected)

    def test_escaped_key_closing_boundaries(self) -> None:
        """Even backslash runs and pre-quote escapes before a closing quote fault as keys and pass as values."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        expected_fault = (["bad.yml:1: unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`"], 1)
        for key_form in ('      - "x\\\\": 1', '      - "x\\\\\\\\": 1', '      - "a\\"": 1', '      - "a\\\\\\"": 1'):
            with self.subTest(key_form=key_form):
                self.assertEqual(pin_faults(key_form + "\n" + pinned, "bad.yml"), expected_fault)
        for val_form in ('      - "x\\\\"\n', '      - "x\\\\\\\\"\n', '      - "a\\""\n', '      - "a\\\\\\""\n'):
            with self.subTest(val_form=val_form):
                self.assertEqual(pin_faults(val_form + pinned, "ok.yml"), ([], 1))

    def _escaped_scan_cpu_min(self, scale: int) -> float:
        """Return minimum `time.process_time()` seconds across 3 scans at `scale * 20k` characters.

        Measures the key scan and `pin_faults` on closed-value and continued escaped lines; CPU time sums user
        and system execution of this process and excludes time spent descheduled under runner load."""
        repeats = 3
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        adv_value = '      - "' + (r'\"' * (10_000 * scale)) + '"'
        adv_continued = '      - "' + (r'\": 1 ' * (3_400 * scale)) + "\\"
        self.assertGreaterEqual(len(adv_value), 20_000 * scale)
        self.assertGreaterEqual(len(adv_continued), 20_000 * scale)
        value_doc = adv_value + "\n" + pinned
        continued_doc = adv_continued + '\n        tail"\n' + pinned
        best = float("inf")
        for _ in range(repeats):
            start = time.process_time()
            value_scan = scan_key_line(adv_value)
            continued_scan = scan_key_line(adv_continued)
            value_res = pin_faults(value_doc, "ok.yml")
            continued_res = pin_faults(continued_doc, "ok.yml")
            elapsed = time.process_time() - start
            self.assertEqual(value_scan, (False, None, ""))
            self.assertEqual(continued_scan, (False, 8, '"'))
            self.assertEqual(value_res, ([], 1))
            self.assertEqual(continued_res, ([], 1))
            best = min(best, elapsed)
        return best

    def test_escaped_key_linear_scan(self) -> None:
        """The key scan and `pin_faults` process CPU time scale linearly (`< 22.5x` from `n` to `8n`).

        Uses `time.process_time()` instead of wall time so scheduler contention cannot inflate elapsed durations, and
        guards the `8n / n` ratio against a sub-resolution baseline via `time.get_clock_info("process_time")`."""
        max_doublings = 2
        ratio_bound = 22.5
        cpu_bound = 1.0
        min_baseline = 10.0 * time.get_clock_info("process_time").resolution
        scale = 1
        base = self._escaped_scan_cpu_min(scale)
        for _ in range(max_doublings):
            if base > 0.0 and base >= min_baseline:
                break
            scale *= 2
            base = self._escaped_scan_cpu_min(scale)
        scaled = self._escaped_scan_cpu_min(8 * scale)
        if base > 0.0 and base >= min_baseline:
            ratio = scaled / base
            self.assertLess(
                ratio,
                ratio_bound,
                f"8n/n CPU ratio {ratio:.2f} >= {ratio_bound} (n={base:.6f}s, 8n={scaled:.6f}s, scale={scale})",
            )
            return
        self.assertLess(
            scaled,
            cpu_bound,
            f"8n CPU time {scaled:.6f}s >= {cpu_bound}s with sub-resolution baseline {base:.6f}s",
        )

    def _property_scan_cpu_min(self, repeats: int) -> float:
        """Return the minimum CPU time of the calling thread across three scans of one quoted property-like value.

        thread_time, not process_time: a worker thread another test left running would charge its CPU to the process.
        """
        line = "    env: {MSG: '" + ",&a" * repeats + " end'}"
        best = float("inf")
        for _ in range(3):
            start = time.thread_time()
            result = scan_key_line(line)
            best = min(best, time.thread_time() - start)
            self.assertEqual(result, (False, None, ""))
        return best

    def test_quoted_property_prefix_scan_growth(self) -> None:
        """Doubling the quoted property-like input takes at most three times the thread CPU time."""
        n = 1_024
        for _ in range(12):
            baseline = self._property_scan_cpu_min(2 * n)
            if baseline >= 0.020:
                break
            n *= 2
        else:
            self.fail("could not calibrate the 2n scan to at least 20 ms of thread CPU time")
        scaled = self._property_scan_cpu_min(4 * n)
        self.assertLessEqual(scaled, 3 * baseline, f"4n/2n CPU ratio {scaled / baseline:.2f} at n={n:,}")


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/content_scan.py on synthetic trees.

Sensitive-looking fixture values are assembled at run time from parts, so
this file itself holds no identifier, address, home path or token that a
scanner would flag. Classes: positive (each class is caught), negative
(clean prose and look-alikes pass, bad input exits 2) and boundary (empty
tree, symlink, oversize file, private extra terms, masking).
"""

from __future__ import annotations

import io
import os
import pathlib
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tool_loader import load_tool

scan = load_tool("tools/research_import/content_scan.py")

PLANTED = {
    "steamid64": "owner " + "7656119" + "8" * 10,
    "email": "mail " + "someone" + "@" + "example.org",
    "home_path": "path " + "/ho" + "me/" + "someuser/notes.md",
    "savegame_key": "<" + "used" + "Key>",
    "token": "key " + "gh" + "p_" + "a" * 24,
    "private_ip": "host " + "192." + "168.1.20",
    "lua_code": "local fun" + "ction onLoad(self)",
}
CLEAN = (
    "# Field notes\n"
    "Mod version 1.20.0.0 and 4.3.2.0 are version numbers, not hosts.\n"
    "Public address 8.8.8.8 and the word function in prose are fine.\n"
)


def run_main(args: list) -> tuple:
    """Run the scanner's main with ``args``; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = scan.main(args)
    return code, out.getvalue(), err.getvalue()


class PositiveTests(unittest.TestCase):
    """Every built-in class catches its planted value."""

    def test_each_class_is_caught(self) -> None:
        """A one-line file per class yields exactly one hit of that class."""
        compiled = scan.compile_patterns(scan.PATTERNS)
        for cls, text in PLANTED.items():
            with self.subTest(cls=cls):
                hits = scan.scan_text("f.md", text, compiled)
                self.assertEqual([h[0] for h in hits], [cls])

    def test_tree_with_finding_exits_one(self) -> None:
        """A tree holding one planted value fails with exit 1 and writes the hit."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(CLEAN + PLANTED["email"] + "\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertIn("email\t1", stdout)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1].startswith("email\ta.md\t4\t"))


class NegativeTests(unittest.TestCase):
    """Clean text passes; bad input is a usage error."""

    def test_clean_tree_exits_zero(self) -> None:
        """Version numbers, public addresses and prose produce no hit."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_text(CLEAN, encoding="utf-8")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 0)
        self.assertIn("files scanned: 1, unscanned: 0", stdout)

    def test_missing_tree_exits_two(self) -> None:
        """A tree path that is not a directory exits 2 with a message."""
        with tempfile.TemporaryDirectory() as tmp:
            code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "absent"))])
        self.assertEqual(code, 2)
        self.assertIn("not a directory", stderr)

    def test_bad_extra_line_exits_two(self) -> None:
        """An extra-terms line without a tab is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("no tab here\n", encoding="utf-8")
            code, _, stderr = run_main(["--tree", tmp, "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("want class<TAB>regex", stderr)

    def test_bad_extra_regex_exits_two(self) -> None:
        """An extra term that is not a valid regex is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("name\t(unclosed\n", encoding="utf-8")
            code, _, stderr = run_main(["--tree", tmp, "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("bad regex", stderr)


class BoundaryTests(unittest.TestCase):
    """Edges: empty tree, unscannable files, private terms, masking."""

    def test_empty_tree_exits_zero(self) -> None:
        """An empty directory scans zero files and passes."""
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 0)
        self.assertIn("files scanned: 0, unscanned: 0", stdout)

    def test_symlink_is_unscanned_and_fails(self) -> None:
        """A symlink is reported as unscanned, never followed, and fails the scan."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "outside.md").write_text(PLANTED["email"], encoding="utf-8")
            (root / "tree" / "link.md").symlink_to(root / "outside.md")
            code, stdout, _ = run_main(["--tree", str(root / "tree")])
        self.assertEqual(code, 1)
        self.assertIn("unscanned\tlink.md (symlink)", stdout)
        self.assertIn("email\t0", stdout)

    def test_oversize_file_is_unscanned(self) -> None:
        """A file one byte over the size bound is reported, not read."""
        with tempfile.TemporaryDirectory() as tmp:
            big = pathlib.Path(tmp, "big.json")
            with big.open("wb") as handle:
                handle.truncate(scan.MAX_FILE_BYTES + 1)
            files, unscanned = scan.list_files(pathlib.Path(tmp))
        self.assertEqual(files, [])
        self.assertEqual(len(unscanned), 1)

    def test_extra_terms_add_and_extend_classes(self) -> None:
        """Private terms add a new class and extend a built-in one."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("# comment\n\nperson\t(?i)zebedee\nemail\tmailbox-\\d+\n", encoding="utf-8")
            merged = scan.merge_extra(scan.PATTERNS, scan.load_extra(extra))
        compiled = scan.compile_patterns(merged)
        hits = scan.scan_text("f.md", "Zebedee wrote to mailbox-7 and " + PLANTED["email"] + "\n", compiled)
        self.assertEqual(sorted(h[0] for h in hits), ["email", "email", "person"])
        self.assertEqual(merged[:len(scan.PATTERNS)], list(scan.PATTERNS.items()))
        self.assertEqual(merged[len(scan.PATTERNS):], [("person", "(?i)zebedee"), ("email", "mailbox-\\d+")])

    def test_extra_rules_compile_independently(self) -> None:
        """Two extra rules of one class keep their own groups, so the second backreference still matches."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("pair\t(ab)\\1\npair\t(cd)\\1\n", encoding="utf-8")
            compiled = scan.compile_patterns(scan.merge_extra(scan.PATTERNS, scan.load_extra(extra)))
        hits = scan.scan_text("f.md", "abab and cdcd\n", compiled)
        self.assertEqual([h[0] for h in hits], ["pair", "pair"])

    def test_list_files_stops_at_bound_before_reading_every_folder(self) -> None:
        """Past the file bound the listing stops after the first folder; it never sorts the whole tree first."""
        reads, real = [], os.scandir

        def counting(path="."):
            reads.append(path)
            return real(path)

        with tempfile.TemporaryDirectory() as tmp:
            for i in range(3):
                pathlib.Path(tmp, f"d{i}").mkdir()
                for j in range(3):
                    pathlib.Path(tmp, f"d{i}", f"f{j}.md").write_text("x\n", encoding="utf-8")
            with mock.patch.object(scan, "MAX_FILES", 2), mock.patch.object(os, "scandir", counting):
                with self.assertRaises(ValueError):
                    scan.list_files(pathlib.Path(tmp))
        self.assertEqual(len(reads), 1)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0,
                         "needs a non-root POSIX user: root reads mode-000 folders, Windows has no chmod 0")
    def test_unreadable_folder_exits_two(self) -> None:
        """A folder the scanner cannot read is a read error (exit 2), never a clean pass."""
        with tempfile.TemporaryDirectory() as tmp:
            locked = pathlib.Path(tmp, "locked")
            locked.mkdir()
            (locked / "a.md").write_text(PLANTED["email"], encoding="utf-8")
            locked.chmod(0)
            try:
                code, _, stderr = run_main(["--tree", tmp])
            finally:
                locked.chmod(0o700)
        self.assertEqual(code, 2)
        self.assertIn("content_scan:", stderr)

    def test_term_spanning_lines_is_caught(self) -> None:
        """A private term split across a line break is caught at the line where it starts."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("person\tAlfa\\s+Bravo\n", encoding="utf-8")
            compiled = scan.compile_patterns(scan.merge_extra(scan.PATTERNS, scan.load_extra(extra)))
        hits = scan.scan_text("f.md", "intro\nAlfa\nBravo wrote\n\n  local fun" + "ction f(x)\n", compiled)
        self.assertEqual([(h[0], h[2]) for h in hits], [("person", 2), ("lua_code", 5)])

    def test_sensitive_match_is_masked(self) -> None:
        """A sensitive match prints its first 3 characters and length only."""
        value = PLANTED["steamid64"].split()[1]
        self.assertEqual(scan.shown("steamid64", value), f"{value[:3]}…(len 17)")
        self.assertNotIn(value[3:], scan.shown("steamid64", value))


if __name__ == "__main__":
    unittest.main()

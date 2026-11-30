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

import codecs
import io
import os
import pathlib
import signal
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from scandir_probe import counting_scandir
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


def scan_one(text: str) -> tuple:
    """Scan a temporary tree holding ``a.md`` with ``text``; return (exit code, stdout)."""
    with tempfile.TemporaryDirectory() as tmp:
        pathlib.Path(tmp, "a.md").write_text(text, encoding="utf-8")
        code, stdout, _ = run_main(["--tree", tmp])
    return code, stdout


class PositiveTests(unittest.TestCase):
    """Every built-in class catches its planted value."""

    def test_each_class_is_caught(self) -> None:
        """A one-line file per class yields exactly one hit of that class."""
        compiled = scan.compile_patterns(scan.PATTERNS)
        for cls, text in PLANTED.items():
            with self.subTest(cls=cls):
                hits, _ = scan.scan_text("f.md", text, compiled)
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

    def test_utf16_file_with_bom_is_decoded(self) -> None:
        """A UTF-16 file marked by its byte-order mark is decoded and scanned, not read as broken UTF-8."""
        with tempfile.TemporaryDirectory() as tmp:
            raw = codecs.BOM_UTF16_LE + (CLEAN + PLANTED["email"] + "\n").encode("utf-16-le")
            pathlib.Path(tmp, "a.txt").write_bytes(raw)
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("email\t1", stdout)

    def test_more_token_prefixes_are_caught(self) -> None:
        """GitHub OAuth, user, server and refresh tokens and GitLab tokens are tokens."""
        values = ["gh" + p + "_" + "b" * 24 for p in "ousr"] + ["gl" + "pat-" + "c" * 20]
        code, stdout = scan_one("\n".join(values) + "\n")
        self.assertEqual(code, 1)
        self.assertIn("token\t5", stdout)

    def test_windows_home_path_in_any_case(self) -> None:
        """A Windows home folder written in lower case is still a home path."""
        code, stdout = scan_one("c:" + "\\users\\" + "alice\\notes\n")
        self.assertEqual(code, 1)
        self.assertIn("home_path\t1", stdout)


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

    def test_invalid_utf8_is_unscanned(self) -> None:
        """Bytes that are not UTF-8 are reported unscanned and fail, never decoded with replacement."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_bytes(b"plain \xff\xfe text\n")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("unscanned\ta.md (not UTF-8", stdout)

    def test_out_inside_tree_exits_two(self) -> None:
        """An ``--out`` path inside the scanned tree is refused and the file there stays unchanged."""
        with tempfile.TemporaryDirectory() as tmp:
            source = pathlib.Path(tmp, "a.md")
            source.write_text(CLEAN, encoding="utf-8")
            code, _, stderr = run_main(["--tree", tmp, "--out", str(source)])
            after = source.read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertIn("inside the scanned tree", stderr)
        self.assertEqual(after, CLEAN)

    def test_symlinked_root_exits_two(self) -> None:
        """A ``--tree`` that is a symlink is refused, never followed."""
        with tempfile.TemporaryDirectory() as tmp:
            real = pathlib.Path(tmp, "real")
            real.mkdir()
            (real / "a.md").write_text(CLEAN, encoding="utf-8")
            pathlib.Path(tmp, "tree").symlink_to(real, target_is_directory=True)
            code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "tree"))])
        self.assertEqual(code, 2)
        self.assertIn("content_scan:", stderr)

    def test_file_swapped_for_symlink_after_listing_exits_two(self) -> None:
        """A listed file replaced by a symlink before it is read is a read error, not read through."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "outside.md").write_text(PLANTED["email"], encoding="utf-8")
            listed = root / "tree" / "a.md"
            listed.symlink_to(root / "outside.md")
            with mock.patch.object(scan, "list_files", return_value=([listed], [])):
                code, stdout, _ = run_main(["--tree", str(root / "tree")])
        self.assertEqual(code, 2)
        self.assertNotIn("email\t1", stdout)

    def test_ip_octet_over_255_is_not_private(self) -> None:
        """An address-shaped string with an octet over 255 is no private address; a valid one still is."""
        code, stdout = scan_one("build 10" + ".999.1.1\nhost 10" + ".1.2.3\n")
        self.assertEqual(code, 1)
        self.assertIn("private_ip\t1\n", stdout)
        self.assertIn("private_ip\ta.md:2\t", stdout)

    @unittest.skipUnless(hasattr(signal, "setitimer"), "the per-file deadline needs POSIX setitimer")
    def test_catastrophic_extra_rule_hits_deadline(self) -> None:
        """A backtracking extra rule stops at the per-file deadline with exit 2 instead of hanging."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("slow\t(a+)+$\n", encoding="utf-8")
            (pathlib.Path(tmp) / "tree").mkdir()
            pathlib.Path(tmp, "tree", "a.md").write_text("a" * 34 + "b\n", encoding="utf-8")
            started = time.monotonic()
            with mock.patch.object(scan, "SCAN_SECONDS", 0.2, create=True):
                code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "tree")), "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("a.md", stderr)
        self.assertIn("deadline", stderr)
        self.assertLess(time.monotonic() - started, 5)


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
        hits, _ = scan.scan_text("f.md", "Zebedee wrote to mailbox-7 and " + PLANTED["email"] + "\n", compiled)
        self.assertEqual(sorted(h[0] for h in hits), ["email", "email", "person"])
        self.assertEqual(merged[:len(scan.PATTERNS)], list(scan.PATTERNS.items()))
        self.assertEqual(merged[len(scan.PATTERNS):], [("person", "(?i)zebedee"), ("email", "mailbox-\\d+")])

    def test_extra_rules_compile_independently(self) -> None:
        """Two extra rules of one class keep their own groups, so the second backreference still matches."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("pair\t(ab)\\1\npair\t(cd)\\1\n", encoding="utf-8")
            compiled = scan.compile_patterns(scan.merge_extra(scan.PATTERNS, scan.load_extra(extra)))
        hits, _ = scan.scan_text("f.md", "abab and cdcd\n", compiled)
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

    def test_walk_counts_entries_inside_one_wide_folder(self) -> None:
        """Past the file bound the listing stops inside a single wide folder; it never lists that folder in full."""
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            for j in range(50):
                pathlib.Path(tmp, f"f{j:02}.md").write_text("x\n", encoding="utf-8")
            with mock.patch.object(scan, "MAX_FILES", 3), mock.patch.object(os, "scandir", counting_scandir(seen)):
                with self.assertRaises(ValueError):
                    scan.list_files(pathlib.Path(tmp))
        self.assertLessEqual(len(seen), 4)

    @unittest.skipIf(os.name == "nt", "Windows file names cannot hold a tab")
    def test_name_with_tab_is_one_out_row(self) -> None:
        """A file named with a tab gives one ``--out`` row of four fields, the name escaped."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a\tb.md").write_text(PLANTED["email"] + "\n", encoding="utf-8")
            code, _, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1].split("\t")[:2], ["email", "a\\tb.md"])
        self.assertEqual(len(rows[1].split("\t")), 4)

    def test_extra_lua_code_rule_is_masked(self) -> None:
        """A private term added to the lua_code class prints masked like every other class."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text("Zebedee wrote this\n", encoding="utf-8")
            extra = root / "extra.tsv"
            extra.write_text("lua_code\tZebedee\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--extra", str(extra),
                                        "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertNotIn("Zebedee", stdout + out)
        self.assertIn("Zeb…(len 7)", stdout)

    def test_total_byte_budget_marks_rest_unscanned(self) -> None:
        """Files past the total byte budget are reported unscanned and fail the scan."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.md", "b.md"):
                pathlib.Path(tmp, name).write_text("plain\n", encoding="utf-8")
            with mock.patch.object(scan, "MAX_TOTAL_BYTES", 10, create=True):
                code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("files scanned: 1, unscanned: 1", stdout)
        self.assertIn("unscanned\tb.md (over total budget", stdout)

    def test_hit_cap_keeps_first_and_counts_rest(self) -> None:
        """Past the hit cap, hits are counted per class but not kept or written."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text((PLANTED["email"] + "\n") * 5, encoding="utf-8")
            with mock.patch.object(scan, "MAX_HITS", 2, create=True):
                code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(rows), 3)
        self.assertIn("email\t5", stdout)
        self.assertIn("hits over cap: 3", stdout)

    def test_emitted_output_is_masked(self) -> None:
        """Stdout and the ``--out`` file carry the masked form of a match, never the full value."""
        value = PLANTED["steamid64"].split()[1]
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(PLANTED["steamid64"] + "\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        masked = f"{value[:3]}…(len 17)"
        self.assertEqual(code, 1)
        self.assertNotIn(value, stdout + out)
        self.assertIn(f"steamid64\ta.md:1\t{masked}", stdout)
        self.assertIn(f"steamid64\ta.md\t1\t{masked}", out)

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
        hits, _ = scan.scan_text("f.md", "intro\nAlfa\nBravo wrote\n\n  local fun" + "ction f(x)\n", compiled)
        self.assertEqual([(h[0], h[2]) for h in hits], [("person", 2), ("lua_code", 5)])

    def test_sensitive_match_is_masked(self) -> None:
        """A sensitive match prints its first 3 characters and length only."""
        value = PLANTED["steamid64"].split()[1]
        self.assertEqual(scan.shown(value), f"{value[:3]}…(len 17)")
        self.assertNotIn(value[3:], scan.shown(value))


if __name__ == "__main__":
    unittest.main()

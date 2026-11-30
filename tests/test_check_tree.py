# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/check_tree.py on synthetic receipts.

Every receipt and tree is built in a temporary directory. Classes: positive
(exact match), negative (changed, missing, extra and symlinked files, bad
receipts), boundary (pending suffixes, empty receipt, size-only change),
receipt negative (missing final LF, prefix without slash, names equal after
folding, receipt replaced mid-run, masked output) and tree shape (folders
without members, pending members below a file, same-size rewrites, a folder
moved out behind a symlink while it is read).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import signal
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from fs_caps import NO_SYMLINKS, SYMLINKS, snapshot_without_ctime
from scandir_probe import blocking_scandir, counting_scandir, hooked_scandir
from tool_loader import load_tool

check = load_tool("tools/research_import/check_tree.py")

PREFIX = "ROOT/"
FILES = {"README.md": b"# readme\n", "data/a.json": b"{}\n", "tools/run.py": b"print(1)\n"}


def receipt_text(files: dict) -> str:
    """Return receipt TSV text for ``{relative path: bytes}`` under PREFIX."""
    rows = [check.reconcile.RECEIPT_HEADER]
    for rel, raw in sorted(files.items()):
        rows.append(f"{PREFIX}{rel}\t{len(raw)}\t{hashlib.sha256(raw).hexdigest()}")
    return "\n".join(rows) + "\n"


class Fixture:
    """A temporary receipt plus tree, written from a files mapping."""

    def __init__(self, tmp: pathlib.Path, receipt: dict, tree: dict) -> None:
        """Write the receipt for ``receipt`` and the files of ``tree``."""
        self.receipt = tmp / "members.tsv"
        self.tree = tmp / "tree"
        self.tree.mkdir()
        self.receipt.write_text(receipt_text(receipt), encoding="utf-8")
        for rel, raw in tree.items():
            path = self.tree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)

    def run(self, *extra: str) -> tuple:
        """Run main on the fixture; return (exit code, summary dict, stdout lines) and keep stderr in ``self.stderr``."""
        out, err = io.StringIO(), io.StringIO()
        args = ["--members", str(self.receipt), "--tree", str(self.tree), "--prefix", PREFIX, *extra]
        with redirect_stdout(out), redirect_stderr(err):
            code = check.main(args)
        self.stderr = err.getvalue()
        lines = out.getvalue().splitlines()
        return code, (json.loads(lines[0]) if lines else {}), lines[1:]


class PositiveTests(unittest.TestCase):
    """A tree equal to its receipt passes."""

    def test_exact_tree_matches(self) -> None:
        """Every receipt row present byte for byte gives exit 0."""
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), FILES, FILES).run()
        self.assertEqual(code, 0)
        self.assertEqual(summary["matched"], 3)
        self.assertEqual(lines, [])


class NegativeTests(unittest.TestCase):
    """Each kind of mismatch fails, and bad receipts are usage errors."""

    def test_changed_file_differs(self) -> None:
        """Same size, different bytes is reported as differs."""
        tree = dict(FILES, **{"README.md": b"# README\n"})
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), FILES, tree).run()
        self.assertEqual(code, 1)
        self.assertEqual(summary["differs"], 1)
        self.assertEqual(lines, ["differs\tREADME.md"])

    def test_missing_file_fails_without_pending(self) -> None:
        """An absent member whose suffix is not pending is missing."""
        tree = {k: v for k, v in FILES.items() if k != "tools/run.py"}
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), FILES, tree).run()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["missing\ttools/run.py"])

    def test_extra_file_fails(self) -> None:
        """A file in the tree but not in the receipt is extra."""
        tree = dict(FILES, **{"notes.md": b"added\n"})
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), FILES, tree).run()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["extra\tnotes.md"])

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_symlink_fails_even_when_pending(self) -> None:
        """A symlink in place of a pending member is a symlink finding, not pending."""
        tree = {k: v for k, v in FILES.items() if k != "tools/run.py"}
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, tree)
            (fixture.tree / "tools").mkdir()
            (fixture.tree / "tools" / "run.py").symlink_to(fixture.tree / "README.md")
            code, summary, lines = fixture.run("--pending", ".py")
        self.assertEqual(code, 1)
        self.assertEqual(summary["pending"], 0)
        self.assertIn("symlinks\ttools/run.py", lines)

    def test_row_outside_prefix_exits_two(self) -> None:
        """A receipt row that does not start with the prefix is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            text = fixture.receipt.read_text(encoding="utf-8").replace(PREFIX + "README", "OTHER/README")
            fixture.receipt.write_text(text, encoding="utf-8")
            code, summary, _ = fixture.run()
        self.assertEqual(code, 2)
        self.assertEqual(summary, {})

    def test_duplicate_row_exits_two(self) -> None:
        """A name listed twice is rejected, even when the later row matches the tree."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            rows = fixture.receipt.read_text(encoding="utf-8").splitlines()
            stale = f"{PREFIX}README.md\t1\t{'0' * 64}"
            fixture.receipt.write_text("\n".join([rows[0], stale, *rows[1:]]) + "\n", encoding="utf-8")
            code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))

    def test_wrong_header_exits_two(self) -> None:
        """A receipt without the reconcile header is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            fixture.receipt.write_text("path\tsize\thash\n", encoding="utf-8")
            code, _, _ = fixture.run()
        self.assertEqual(code, 2)

    def test_row_escaping_prefix_exits_two(self) -> None:
        """A receipt name with a ``..`` part is rejected, even when its suffix is pending."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            with fixture.receipt.open("a", encoding="utf-8") as handle:
                handle.write(f"{PREFIX}../outside.py\t3\t{'0' * 64}\n")
            code, summary, _ = fixture.run("--pending", ".py")
        self.assertEqual((code, summary), (2, {}))

    def test_absolute_backslash_and_drive_names_exit_two(self) -> None:
        """A receipt name that is absolute, holds a backslash or holds a drive colon is rejected."""
        for name in ("/etc/x", "a\\b", "c:x", "a/c:x"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
                with fixture.receipt.open("a", encoding="utf-8") as handle:
                    handle.write(f"{PREFIX}{name}\t3\t{'0' * 64}\n")
                code, summary, _ = fixture.run("--pending", ".py")
                self.assertEqual((code, summary), (2, {}))

    def test_bad_pending_suffix_exits_two(self) -> None:
        """An empty ``--pending`` suffix is refused instead of making extensionless members pending."""
        files = dict(FILES, LICENSE=b"text\n")
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, _ = Fixture(pathlib.Path(tmp), files, FILES).run("--pending", "")
        self.assertEqual((code, summary), (2, {}))

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_symlinked_root_exits_two(self) -> None:
        """A ``--tree`` that is a symlink to a matching folder is refused, never followed."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            real = fixture.tree.with_name("real")
            fixture.tree.rename(real)
            fixture.tree.symlink_to(real, target_is_directory=True)
            code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("not a directory (a symlinked root is refused)", fixture.stderr)

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_file_swapped_for_symlink_after_listing_exits_two(self) -> None:
        """A listed regular file replaced by a symlink before it is hashed is a read error, not read through."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            listed = check.list_tree(fixture.tree)
            outside = pathlib.Path(tmp, "outside.md")
            outside.write_bytes(FILES["README.md"])
            (fixture.tree / "README.md").unlink()
            (fixture.tree / "README.md").symlink_to(outside)
            with mock.patch.object(check, "list_tree", return_value=listed):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("README.md", fixture.stderr)

    def test_file_swapped_for_other_file_after_listing_exits_two(self) -> None:
        """A listed file replaced by another regular file before it is hashed is refused, even with equal bytes."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)

            def swap() -> None:
                (fixture.tree / "README.new").write_bytes(FILES["README.md"])
                os.replace(fixture.tree / "README.new", fixture.tree / "README.md")

            with mock.patch.object(os, "scandir", hooked_scandir(swap, at=3)):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("README.md: changed between listing and reading", fixture.stderr)

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_parent_folder_swapped_after_listing_exits_two(self) -> None:
        """A member whose folder becomes a symlink to an outside copy is refused, never hashed through the link."""
        files = {"sub/a.md": b"a\n"}
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), files, files)
            outside = pathlib.Path(tmp, "outside")
            outside.mkdir()
            (outside / "a.md").write_bytes(b"a\n")

            def swap() -> None:
                (fixture.tree / "sub").rename(pathlib.Path(tmp, "parked"))
                (fixture.tree / "sub").symlink_to(outside, target_is_directory=True)

            with mock.patch.object(os, "scandir", hooked_scandir(swap, at=2)):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("Not a directory: 'sub'", fixture.stderr)

    def test_file_added_during_check_exits_two(self) -> None:
        """A file added after its folder was listed fails the run; a changed tree never reports a match."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)

            def add() -> None:
                (fixture.tree / "new.md").write_bytes(b"new\n")

            err = io.StringIO()
            with mock.patch.object(os, "scandir", hooked_scandir(add)), redirect_stderr(err):
                code = check.main(["--members", str(fixture.receipt), "--tree", str(fixture.tree),
                                   "--prefix", PREFIX])
        self.assertEqual(code, 2)
        self.assertIn("changed during the run", err.getvalue())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs os.mkfifo")
    def test_special_entry_fails(self) -> None:
        """A FIFO in the tree is reported as special and fails the check, never skipped in silence."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            os.mkfifo(fixture.tree / "pipe")
            code, summary, lines = fixture.run()
        self.assertEqual(code, 1)
        self.assertEqual(summary["special"], 1)
        self.assertEqual(lines, ["special\tpipe"])

    def test_row_with_extra_field_exits_two(self) -> None:
        """A receipt row with a fourth field is malformed, even when its first three fields match."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            text = fixture.receipt.read_text(encoding="utf-8").replace("\n", "\textra\n").replace(
                f"{check.reconcile.RECEIPT_HEADER}\textra\n", f"{check.reconcile.RECEIPT_HEADER}\n")
            fixture.receipt.write_text(text, encoding="utf-8")
            code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))

    def test_pending_row_with_non_hex_digest_exits_two(self) -> None:
        """A pending row whose digest has 64 characters that are not hex is malformed, not pending."""
        tree = {k: v for k, v in FILES.items() if k != "tools/run.py"}
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), tree, tree)
            with fixture.receipt.open("a", encoding="utf-8") as handle:
                handle.write(f"{PREFIX}tools/run.py\t9\t{'z' * 64}\n")
            code, summary, _ = fixture.run("--pending", ".py")
        self.assertEqual((code, summary), (2, {}))

    def test_crlf_receipt_exits_two(self) -> None:
        """A receipt with CRLF line ends is refused; receipts are LF-only byte records."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            fixture.receipt.write_bytes(receipt_text(FILES).replace("\n", "\r\n").encode("utf-8"))
            code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))

    def test_oversized_receipt_exits_two(self) -> None:
        """A receipt over its byte bound is refused before it is read in full."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            with mock.patch.object(check, "MAX_RECEIPT_BYTES", 20, create=True):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))

    @unittest.skipUnless(hasattr(signal, "setitimer"), "the run deadline needs POSIX setitimer")
    def test_run_deadline_stops_a_blocked_listing(self) -> None:
        """A listing that blocks stops at the run deadline with exit 2 instead of hanging."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            started = time.monotonic()
            with (mock.patch.object(check, "RUN_SECONDS", 0.3, create=True),
                  mock.patch.object(os, "scandir", blocking_scandir())):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertLess(time.monotonic() - started, 2)


class BoundaryTests(unittest.TestCase):
    """Edges: pending suffixes, empty receipt, size-only change."""

    def test_absent_pending_member_passes(self) -> None:
        """An absent member with a pending suffix is counted as pending and passes."""
        tree = {k: v for k, v in FILES.items() if k != "tools/run.py"}
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), FILES, tree).run("--pending", ".py")
        self.assertEqual(code, 0)
        self.assertEqual((summary["matched"], summary["pending"], summary["missing"]), (2, 1, 0))
        self.assertEqual(lines, [])

    def test_present_pending_member_must_match(self) -> None:
        """A pending-suffix member that is present but changed still fails."""
        tree = dict(FILES, **{"tools/run.py": b"print(2)\n"})
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), FILES, tree).run("--pending", ".py")
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["differs\ttools/run.py"])

    def test_folder_at_pending_member_path_differs(self) -> None:
        """A folder where a pending member should be is a mismatch, not an absent pending file."""
        tree = {k: v for k, v in FILES.items() if k != "tools/run.py"}
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, tree)
            (fixture.tree / "tools" / "run.py").mkdir(parents=True)
            code, summary, lines = fixture.run("--pending", ".py")
        self.assertEqual(code, 1)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(lines, ["differs\ttools/run.py"])

    def test_empty_receipt_and_tree_pass(self) -> None:
        """A header-only receipt against an empty tree matches zero files."""
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, _ = Fixture(pathlib.Path(tmp), {}, {}).run()
        self.assertEqual(code, 0)
        self.assertEqual(summary["members"], 0)

    def test_name_with_line_separator_is_one_row(self) -> None:
        """A member name holding U+2028 stays one receipt row and matches its file."""
        files = dict(FILES, **{"notes\u2028b.md": b"b\n"})
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), files, files).run()
        self.assertEqual((code, summary.get("matched")), (0, 4))
        self.assertEqual(lines, [])

    def test_walk_stops_at_bound_before_reading_every_folder(self) -> None:
        """Past the entry bound the walk stops after the first folder; it never lists the whole tree first."""
        tree = {f"d{i}/f{j}.md": b"x\n" for i in range(3) for j in range(3)}
        reads, real = [], os.scandir

        def counting(path="."):
            reads.append(path)
            return real(path)

        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), {}, tree)
            with mock.patch.object(check, "MAX_ROWS", 2), mock.patch.object(os, "scandir", counting):
                code, _, _ = fixture.run()
        self.assertEqual(code, 2)
        self.assertEqual(len(reads), 1)

    def test_walk_counts_entries_inside_one_wide_folder(self) -> None:
        """Past the entry bound the walk stops inside a single wide folder; it never lists that folder in full."""
        tree = {f"f{j:02}.md": b"x\n" for j in range(50)}
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), {}, tree)
            with mock.patch.object(check, "MAX_ROWS", 3), mock.patch.object(os, "scandir", counting_scandir(seen)):
                code, _, _ = fixture.run()
        self.assertEqual(code, 2)
        self.assertLessEqual(len(seen), 4)

    @unittest.skipIf(os.name == "nt", "Windows file names cannot hold a tab or newline")
    def test_extra_name_with_tab_and_newline_prints_one_field(self) -> None:
        """A tree file named with a tab and a newline prints as one escaped field on one line."""
        tree = dict(FILES, **{"x\ty\nz.md": b"x\n"})
        with tempfile.TemporaryDirectory() as tmp:
            code, _, lines = Fixture(pathlib.Path(tmp), FILES, tree).run()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["extra\tx\\ty\\nz.md"])

    def test_size_change_differs(self) -> None:
        """One byte appended changes the size and is reported as differs."""
        tree = dict(FILES, **{"data/a.json": b"{}\n\n"})
        with tempfile.TemporaryDirectory() as tmp:
            code, _, lines = Fixture(pathlib.Path(tmp), FILES, tree).run()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["differs\tdata/a.json"])


def address_name() -> str:
    """Return a file name holding a mail address, assembled at run time so no test file holds one."""
    return "mail-" + "some" + "one" + chr(64) + "exam" + "ple.org.md"


class ReceiptNegativeTests(unittest.TestCase):
    """Receipts that cannot describe one portable tree, or that change during the run, are errors; printed text is masked."""

    def test_receipt_without_final_lf_exits_two(self) -> None:
        """A receipt whose last row lacks its LF is refused, though every row matches."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            fixture.receipt.write_bytes(fixture.receipt.read_bytes()[:-1])
            code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("does not end in LF", fixture.stderr)

    def test_prefix_without_slash_exits_two(self) -> None:
        """``--prefix ROOT`` with a row ``ROOT-notes.md`` is refused, never checked as ``-notes.md``."""
        raw = b"notes\n"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), {}, {"-notes.md": raw})
            row = f"ROOT-notes.md\t{len(raw)}\t{hashlib.sha256(raw).hexdigest()}"
            fixture.receipt.write_text(f"{check.reconcile.RECEIPT_HEADER}\n{row}\n", encoding="utf-8")
            code, summary, _ = fixture.run("--prefix", "ROOT")
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("--prefix must be empty or end in '/'", fixture.stderr)

    def test_names_equal_after_folding_exit_two(self) -> None:
        """Two rows equal after case folding, or after NFC normalisation, are refused even when both files exist."""
        for first, second in (("Readme.md", "README.md"), ("e" + chr(0x301) + ".md", chr(0xE9) + ".md")):
            with self.subTest(first=first), tempfile.TemporaryDirectory() as tmp:
                files = {first: b"one\n", second: b"two\n"}
                fixture = Fixture(pathlib.Path(tmp), files, files)
                code, summary, _ = fixture.run()
                self.assertEqual((code, summary), (2, {}))
                self.assertIn("also after NFC and case folding", fixture.stderr)

    def test_receipt_replaced_during_check_exits_two(self) -> None:
        """A receipt swapped for a newer one after it was read fails the run, though the tree matches the old one."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            newer = pathlib.Path(tmp, "newer.tsv")
            newer.write_text(receipt_text(dict(FILES, **{"added.md": b"new\n"})), encoding="utf-8")
            real_recheck = check.tree_walk.recheck

            def swap_then_recheck(*args, **named):
                if newer.exists():
                    os.replace(newer, fixture.receipt)
                return real_recheck(*args, **named)

            with mock.patch.object(check.tree_walk, "recheck", swap_then_recheck):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("the receipt changed during the run", fixture.stderr)

    def test_printed_paths_mask_builtin_matches(self) -> None:
        """An extra file named after a mail address is listed with the address masked."""
        with tempfile.TemporaryDirectory() as tmp:
            code, _, lines = Fixture(pathlib.Path(tmp), FILES, dict(FILES, **{address_name(): b"x\n"})).run()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("extra\t"))
        self.assertNotIn(chr(64), lines[0])
        self.assertNotIn("some" + "one", lines[0])

    def test_error_text_masks_builtin_matches(self) -> None:
        """A receipt row repeated word for word, named after a mail address, is refused with the address masked."""
        raw = b"one\n"
        row = f"{PREFIX}{address_name()}\t{len(raw)}\t{hashlib.sha256(raw).hexdigest()}"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), {}, {})
            fixture.receipt.write_text(f"{check.reconcile.RECEIPT_HEADER}\n{row}\n{row}\n", encoding="utf-8")
            code, _, _ = fixture.run()
        self.assertEqual(code, 2)
        self.assertIn("duplicate name", fixture.stderr)
        self.assertNotIn(chr(64), fixture.stderr)
        self.assertNotIn("some" + "one", fixture.stderr.casefold())


class TreeShapeTests(unittest.TestCase):
    """Folders, pending members below files, and changes made while reading are judged against the receipt."""

    def test_folder_without_members_is_extra(self) -> None:
        """A folder holding no receipt member below it is extra, at every depth."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            (fixture.tree / "empty" / "deeper").mkdir(parents=True)
            code, _, lines = fixture.run()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["extra\tempty", "extra\tempty/deeper"])

    def test_pending_member_below_a_file_is_missing(self) -> None:
        """A pending ``foo/bar.py`` cannot arrive while the member ``foo`` is a file, so it is missing, not pending."""
        receipt = {"foo": b"file\n", "foo/bar.py": b"print(2)\n"}
        with tempfile.TemporaryDirectory() as tmp:
            code, summary, lines = Fixture(pathlib.Path(tmp), receipt, {"foo": b"file\n"}).run("--pending", ".py")
        self.assertEqual(code, 1)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(lines, ["missing\tfoo/bar.py"])

    def test_same_size_rewrite_before_recheck_exits_two(self) -> None:
        """A matched file rewritten at the same size, with its change time put back, fails the content recheck."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            path = fixture.tree / "README.md"
            listed = os.stat(path)
            real_recheck = check.tree_walk.recheck

            def rewrite_then_recheck(*args, **named):
                path.write_bytes(b"# README\n")
                os.utime(path, ns=(listed.st_atime_ns, listed.st_mtime_ns))
                return real_recheck(*args, **named)

            with mock.patch.object(check.tree_walk, "recheck", rewrite_then_recheck), \
                    mock.patch.object(check.tree_walk, "snapshot", snapshot_without_ctime):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertIn("changed during the run", fixture.stderr)

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_folder_moved_out_behind_a_symlink_and_back_exits_two(self) -> None:
        """A folder moved out of the tree, replaced by a symlink to it while its file is read, then moved back, fails."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            inside, outside = fixture.tree / "data", pathlib.Path(tmp, "moved")
            real_open = check.tree_walk.open_regular
            swapped = []

            def swap_around_read(path, *rest, **named):
                if swapped or pathlib.Path(path).name != "a.json":
                    return real_open(path, *rest, **named)
                swapped.append(pathlib.Path(path))
                os.rename(inside, outside)
                inside.symlink_to(outside, target_is_directory=True)
                try:
                    return real_open(path, *rest, **named)
                finally:
                    inside.unlink()
                    os.rename(outside, inside)

            with mock.patch.object(check.tree_walk, "open_regular", swap_around_read):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))
        self.assertEqual(swapped, [fixture.tree / "data" / "a.json"])
        self.assertIn("data", fixture.stderr)

    def test_run_without_a_timer_says_so(self) -> None:
        """Where no interval timer can run, the check still runs and names the missing deadline on stderr."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            with mock.patch.object(check.tree_walk, "can_alarm", return_value=False, create=True):
                code, summary, _ = fixture.run()
        self.assertEqual((code, summary["matched"]), (0, len(FILES)))
        self.assertIn("no deadline here", fixture.stderr)


if __name__ == "__main__":
    unittest.main()

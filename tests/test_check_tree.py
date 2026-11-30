# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/check_tree.py on synthetic receipts.

Every receipt and tree is built in a temporary directory. Classes: positive
(exact match), negative (changed, missing, extra and symlinked files, bad
receipts) and boundary (pending suffixes, empty receipt, size-only change).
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
        """Run main on the fixture; return (exit code, summary dict, stdout lines)."""
        out, err = io.StringIO(), io.StringIO()
        args = ["--members", str(self.receipt), "--tree", str(self.tree), "--prefix", PREFIX, *extra]
        with redirect_stdout(out), redirect_stderr(err):
            code = check.main(args)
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

    def test_symlinked_root_exits_two(self) -> None:
        """A ``--tree`` that is a symlink to a matching folder is refused, never followed."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(pathlib.Path(tmp), FILES, FILES)
            real = fixture.tree.with_name("real")
            fixture.tree.rename(real)
            fixture.tree.symlink_to(real, target_is_directory=True)
            code, summary, _ = fixture.run()
        self.assertEqual((code, summary), (2, {}))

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


if __name__ == "__main__":
    unittest.main()

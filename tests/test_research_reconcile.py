# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/reconcile.py on synthetic archives.

Every archive and evidence tree is built in a temporary directory; no real
research archive is needed. Classes: positive (exact and manifest matches),
negative (unsafe names, bad hashes, missing input) and boundary (empty
archive, name-only match, flat archive without a root folder).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import tempfile
import time
import unittest
import warnings
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tool_loader import load_tool

reconcile = load_tool("tools/research_import/reconcile.py")

SHARED = b"# shared record\nSee P05-S01 and M12.\n"
CHANGED = b"# changed record\nNew text for M12.\n"


def sha(raw: bytes) -> str:
    """Return the sha256 hex digest of bytes."""
    return hashlib.sha256(raw).hexdigest()


def flaky_replace(fail_on: int):
    """Return an ``os.replace`` stand-in that raises OSError on call number ``fail_on`` and renames otherwise."""
    real, calls = os.replace, []

    def replace(src, dst) -> None:
        calls.append(dst)
        if len(calls) == fail_on:
            raise OSError("disk full")
        real(src, dst)

    return replace


class Fixture:
    """A temporary archive plus handoff evidence tree."""

    def __init__(self, tmp: pathlib.Path) -> None:
        """Create the three empty evidence sets under ``tmp/handoff``."""
        self.tmp = tmp
        self.handoff = tmp / "handoff"
        for subset in reconcile.EVIDENCE_SETS:
            (self.handoff / "evidence" / subset).mkdir(parents=True)

    def evidence(self, rel: str, raw: bytes) -> None:
        """Write one evidence file under handoff/evidence/."""
        path = self.handoff / "evidence" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def archive(self, members: dict, name: str = "research.zip") -> pathlib.Path:
        """Write a ZIP with the given member name -> bytes mapping."""
        path = self.tmp / name
        with zipfile.ZipFile(path, "w") as zf:
            for member, raw in members.items():
                zf.writestr(member, raw)
        return path

    def run_with(self, archive: pathlib.Path, members: pathlib.Path, out: pathlib.Path) -> int:
        """Run main() with explicit receipt and report paths; return the exit code."""
        argv = ["--archive", str(archive), "--handoff", str(self.handoff),
                "--members", str(members), "--out", str(out)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return reconcile.main(argv)

    def run(self, archive: pathlib.Path) -> tuple:
        """Run main() and return (exit code, report or None, members text or None)."""
        out, members = self.tmp / "report.json", self.tmp / "members.tsv"
        code = self.run_with(archive, members, out)
        if code:
            return code, None, None
        return code, json.loads(out.read_text()), members.read_text()


class ReconcileTests(unittest.TestCase):
    """Positive, negative and boundary cases for the reconcile tool."""

    def setUp(self) -> None:
        """Give each test its own temporary fixture."""
        self._tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(pathlib.Path(self._tmp.name))

    def tearDown(self) -> None:
        """Remove the temporary fixture."""
        self._tmp.cleanup()

    def manifest(self, hashes: dict) -> bytes:
        """Return a manifest.json body with the given file_hashes."""
        return json.dumps({"version": "0.48", "file_hashes": hashes}).encode()

    # positive

    def test_exact_match_and_manifest_agree(self) -> None:
        """A byte-identical file is exact and the archive manifest matches."""
        self.fx.evidence("recent/FAE-v0.43-delta/notes.md", SHARED)
        archive = self.fx.archive({
            "R/manifest.json": self.manifest({"research/notes.md": sha(SHARED)}),
            "R/research/notes.md": SHARED,
        })
        code, report, members = self.fx.run(archive)
        self.assertEqual(code, 0)
        self.assertEqual(report["archive"]["members"], 2)
        self.assertEqual(report["archive"]["root"], "R/")
        recent = report["evidence"]["recent"]
        self.assertEqual(recent["exact"][0]["archive"], ["research/notes.md"])
        self.assertEqual(report["archive_manifest"]["matched"], 1)
        self.assertEqual(report["archive_manifest"]["in_archive_not_listed"], ["manifest.json"])
        self.assertIn(f"R/research/notes.md\t{len(SHARED)}\t{sha(SHARED)}", members)

    def test_identifier_overlap_counts_not_merges(self) -> None:
        """Shared, chain-only and archive-only identifiers are counted apart."""
        self.fx.evidence("recent/FAE-v0.44-delta/a.md", b"P05-S01 M12 G37\n")
        archive = self.fx.archive({"R/b.md": b"M12 G37 C900\n"})
        _, report, _ = self.fx.run(archive)
        ids = report["identifiers"]
        self.assertEqual((ids["shared"], ids["recent_only"], ids["archive_only"]), (2, 1, 1))

    # negative

    def test_unsafe_member_name_is_refused(self) -> None:
        """A member name with ``..`` exits 2 and writes no report."""
        archive = self.fx.archive({"../escape.md": SHARED})
        code, report, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assertIsNone(report)

    def test_member_name_with_tab_is_refused(self) -> None:
        """A member name holding a tab would split its receipt row, so it exits 2 and writes no receipt."""
        archive = self.fx.archive({"R/a\tb.md": SHARED})
        code, report, members = self.fx.run(archive)
        self.assertEqual((code, report, members), (2, None, None))
        self.assertFalse((self.fx.tmp / "report.json").exists())
        self.assertFalse((self.fx.tmp / "members.tsv").exists())

    def test_duplicate_member_names_are_refused(self) -> None:
        """An archive holding one member name twice exits 2 and writes no receipt the checker would reject."""
        archive = self.fx.tmp / "dup.zip"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("R/a.md", SHARED)
                zf.writestr("R/a.md", CHANGED)
        code, report, members = self.fx.run(archive)
        self.assertEqual((code, report, members), (2, None, None))
        self.assertFalse((self.fx.tmp / "members.tsv").exists())

    def test_manifest_that_is_a_list_exits_2(self) -> None:
        """A manifest.json that is a JSON list, not an object, is a usage error, not a traceback."""
        archive = self.fx.archive({"R/manifest.json": b"[]", "R/a.md": SHARED})
        code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)

    def test_manifest_with_non_string_hashes_exits_2(self) -> None:
        """A manifest whose file_hashes maps a name to a number is malformed."""
        archive = self.fx.archive({"R/manifest.json": self.manifest({"a.md": 1}), "R/a.md": SHARED})
        code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)

    def test_unreadable_member_exits_2(self) -> None:
        """A member the ZIP reader cannot read (encrypted, bad compression) exits 2 without a traceback."""
        archive = self.fx.archive({"R/a.md": SHARED})
        with mock.patch.object(zipfile.ZipFile, "read", side_effect=RuntimeError("encrypted member")):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)

    def test_unwritable_out_exits_2_and_writes_nothing(self) -> None:
        """An ``--out`` in a missing folder exits 2, leaves no receipt and no temporary file behind."""
        archive = self.fx.archive({"R/a.md": SHARED})
        members = self.fx.tmp / "members.tsv"
        argv = ["--archive", str(archive), "--handoff", str(self.fx.handoff),
                "--members", str(members), "--out", str(self.fx.tmp / "absent" / "report.json")]
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = reconcile.main(argv)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err.getvalue())
        self.assertFalse(members.exists())
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()), ["handoff", "research.zip"])

    def test_write_members_refuses_record_breaks(self) -> None:
        """The receipt writer refuses a name with a tab, CR or LF instead of writing a broken row."""
        out = self.fx.tmp / "members.tsv"
        for name in ("R/a\tb.md", "R/a\rb.md", "R/a\nb.md"):
            with self.subTest(name=repr(name)), self.assertRaises(ValueError):
                reconcile.write_members([{"name": name, "bytes": 1, "sha256": "0" * 64}], out)
        self.assertFalse(out.exists())

    def test_manifest_hash_mismatch_is_reported(self) -> None:
        """A changed member and a missing listed member are both named."""
        archive = self.fx.archive({
            "R/manifest.json": self.manifest({"a.md": sha(SHARED), "gone.md": sha(SHARED)}),
            "R/a.md": CHANGED,
        })
        _, report, _ = self.fx.run(archive)
        check = report["archive_manifest"]
        self.assertEqual(check["mismatched"], ["a.md"])
        self.assertEqual(check["listed_not_in_archive"], ["gone.md"])

    def test_missing_archive_exits_2(self) -> None:
        """A path that does not exist exits 2."""
        code, _, _ = self.fx.run(self.fx.tmp / "absent.zip")
        self.assertEqual(code, 2)

    def test_not_a_zip_exits_2(self) -> None:
        """A file that is not a ZIP exits 2."""
        bogus = self.fx.tmp / "bogus.zip"
        bogus.write_bytes(b"not a zip")
        code, _, _ = self.fx.run(bogus)
        self.assertEqual(code, 2)


    def test_failed_second_rename_restores_earlier_outputs(self) -> None:
        """A failure after the receipt is renamed puts back both earlier outputs; no staged or backup file stays."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        (self.fx.tmp / "report.json").write_text("old report\n", encoding="utf-8")
        with mock.patch.object(os, "replace", side_effect=flaky_replace(2)):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertEqual((self.fx.tmp / "report.json").read_text(encoding="utf-8"), "old report\n")
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()),
                         ["handoff", "members.tsv", "report.json", "research.zip"])

    def test_failed_second_rename_removes_new_receipt(self) -> None:
        """Where no receipt existed before, a failure after its rename removes it again."""
        archive = self.fx.archive({"R/a.md": SHARED})
        with mock.patch.object(os, "replace", side_effect=flaky_replace(2)):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()), ["handoff", "research.zip"])

    def test_out_that_is_a_folder_keeps_earlier_receipt(self) -> None:
        """An ``--out`` naming a folder exits 2 before any rename, so an earlier receipt stays whole."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        (self.fx.tmp / "report.json").mkdir()
        code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()),
                         ["handoff", "members.tsv", "report.json", "research.zip"])

    @unittest.skipUnless(hasattr(os, "link"), "needs hard links")
    def test_paths_naming_one_file_are_refused(self) -> None:
        """``--members``, ``--out`` and ``--archive`` naming one file, by path, ``..`` or hard link, exit 2."""
        archive = self.fx.archive({"R/a.md": SHARED})
        before = archive.read_bytes()
        os.link(archive, self.fx.tmp / "alias.zip")
        cases = [("same.tsv", "same.tsv"), (archive.name, "report.json"),
                 ("members.tsv", "alias.zip"), ("sub/../x.tsv", "x.tsv")]
        for members, out in cases:
            with self.subTest(members=members, out=out):
                code = self.fx.run_with(archive, self.fx.tmp / members, self.fx.tmp / out)
                self.assertEqual(code, 2)
                self.assertEqual(archive.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()), ["alias.zip", "handoff", "research.zip"])

    def test_case_or_form_variant_names_are_refused(self) -> None:
        """Member names equal after case folding or Unicode composition exit 2: they collide on case-blind disks."""
        for first, second in (("R/A.md", "R/a.md"), ("R/é.md", "R/é.md"), ("R/A/", "R/a")):
            with self.subTest(first=first, second=second):
                archive = self.fx.archive({first: b"" if first.endswith("/") else SHARED, second: CHANGED},
                                          name="variant.zip")
                code, report, members = self.fx.run(archive)
                self.assertEqual((code, report, members), (2, None, None))

    @unittest.skipUnless(reconcile.tree_walk.can_alarm(), "needs a POSIX interval timer in the main thread")
    def test_run_past_deadline_exits_2(self) -> None:
        """A reconcile run past RUN_SECONDS stops with exit 2 instead of hanging."""
        archive = self.fx.archive({"R/a.md": SHARED})

        def stall(*_args) -> None:
            for _ in range(300):
                time.sleep(0.01)
            raise AssertionError("no run deadline")

        with mock.patch.object(reconcile, "RUN_SECONDS", 0.05, create=True), \
                mock.patch.object(reconcile, "reconcile", side_effect=stall):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)

    def test_windows_device_and_trailing_dot_names_are_refused(self) -> None:
        """Device names (alone, before an extension, any case, superscript digits) and parts ending in a dot or space exit 2."""
        for name in ("R/CON", "R/nul.txt", "R/Aux .md", "R/COM¹.md", "R/lpt9", "R/a.", "R/a ", "R/a<b.md",
                     "R/a|b.md", "R/a?b.md", "R/a*b.md", 'R/a"b.md', "R/a\x01b.md"):
            with self.subTest(name=repr(name)):
                self.assertFalse(reconcile.plain_rel(name))
                code, report, _ = self.fx.run(self.fx.archive({name: SHARED}, name="device.zip"))
                self.assertEqual((code, report), (2, None))

    def test_names_close_to_device_names_are_kept(self) -> None:
        """Names that only start like a device name, a dot file and a COM10 stay plain paths."""
        for name in ("R/CONSOLE.md", "R/con-notes.md", "R/com10.md", "R/.hidden", "R/a.b.md", "R/nulls/x.md"):
            with self.subTest(name=name):
                self.assertTrue(reconcile.plain_rel(name))

    def test_fold_key_joins_case_and_unicode_form(self) -> None:
        """fold_key gives one key for a decomposed, upper-case name and its composed, lower-case form."""
        self.assertEqual(reconcile.fold_key("R/ÉTÉ.md"), reconcile.fold_key("r/été.MD"))
        self.assertNotEqual(reconcile.fold_key("R/a.md"), reconcile.fold_key("R/b.md"))

    def test_file_member_above_another_member_is_refused(self) -> None:
        """A file member where another member needs a folder (also after case folding) exits 2."""
        for first, second in (("R/a", "R/a/b.md"), ("R/A", "R/a/b.md"), ("R/a/b.md", "R/a")):
            with self.subTest(first=first, second=second):
                archive = self.fx.archive({first: SHARED, second: CHANGED}, name="shape.zip")
                code, report, members = self.fx.run(archive)
                self.assertEqual((code, report, members), (2, None, None))

    def test_manifest_without_file_hashes_exits_2(self) -> None:
        """A manifest object with no file_hashes key is malformed, not an empty hash list."""
        archive = self.fx.archive({"R/manifest.json": b'{"version": "0.48"}', "R/a.md": SHARED})
        code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)

    def test_manifest_repeating_a_key_exits_2(self) -> None:
        """A manifest repeating a key at any depth exits 2 instead of keeping the last value."""
        bodies = (b'{"file_hashes": {}, "file_hashes": {"a.md": "0"}}',
                  b'{"file_hashes": {"a.md": "0", "a.md": "1"}}')
        for body in bodies:
            with self.subTest(body=body):
                code, _, _ = self.fx.run(self.fx.archive({"R/manifest.json": body, "R/a.md": SHARED}))
                self.assertEqual(code, 2)

    def test_archive_written_in_place_during_the_run_exits_2(self) -> None:
        """A same-size write to the archive after its members are read, mtime put back, exits 2."""
        archive = self.fx.archive({"R/a.md": SHARED})
        real = reconcile.read_members

        def read_then_write(source) -> list:
            rows = real(source)
            before = os.stat(archive)
            time.sleep(0.05)
            data = bytearray(archive.read_bytes())
            data[-1] ^= 0xFF
            with open(archive, "r+b") as handle:
                handle.write(bytes(data))
            os.utime(archive, ns=(before.st_atime_ns, before.st_mtime_ns))
            return rows

        with mock.patch.object(reconcile, "read_members", side_effect=read_then_write):
            code, report, _ = self.fx.run(archive)
        self.assertEqual((code, report), (2, None))

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symlinks")
    def test_symlinked_archive_or_evidence_is_refused(self) -> None:
        """An archive named through a symlink, and a symlink inside an evidence set, exit 2."""
        archive = self.fx.archive({"R/a.md": SHARED})
        link = self.fx.tmp / "link.zip"
        try:
            os.symlink(archive, link)
        except OSError as exc:
            self.skipTest(f"cannot create a symlink here: {exc}")
        self.assertEqual(self.fx.run(link)[0], 2)
        os.symlink(archive, self.fx.handoff / "evidence" / "recent" / "link.md")
        self.assertEqual(self.fx.run(archive)[0], 2)

    def test_outputs_inside_handoff_exit_2(self) -> None:
        """A receipt and report inside ``--handoff`` exit 2 and add nothing there."""
        archive = self.fx.archive({"R/a.md": SHARED})
        before = sorted(str(p) for p in self.fx.handoff.rglob("*"))
        folder = self.fx.handoff / "evidence" / "recent"
        self.assertEqual(self.fx.run_with(archive, folder / "members.tsv", folder / "report.json"), 2)
        self.assertEqual(sorted(str(p) for p in self.fx.handoff.rglob("*")), before)

    @unittest.skipUnless(hasattr(os, "link"), "needs hard links")
    def test_output_hard_linked_to_evidence_exits_2(self) -> None:
        """An existing ``--out`` that is a hard link to an evidence file exits 2 and both stay as they were."""
        self.fx.evidence("recent/a.md", SHARED)
        archive = self.fx.archive({"R/a.md": SHARED})
        os.link(self.fx.handoff / "evidence" / "recent" / "a.md", self.fx.tmp / "report.json")
        self.assertEqual(self.fx.run(archive)[0], 2)
        self.assertEqual((self.fx.tmp / "report.json").read_bytes(), SHARED)
        self.assertFalse((self.fx.tmp / "members.tsv").exists())

    def test_outputs_in_two_folders_exit_2(self) -> None:
        """``--members`` and ``--out`` in different folders exit 2: the pair is published under one journal."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / "sub").mkdir()
        self.assertEqual(self.fx.run_with(archive, self.fx.tmp / "members.tsv", self.fx.tmp / "sub" / "report.json"), 2)
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()), ["handoff", "research.zip", "sub"])

    def test_journal_present_refuses_a_second_run(self) -> None:
        """A journal in the output folder (another run publishing, or one that stopped) exits 2 and names --recover."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / reconcile.JOURNAL).write_bytes(b"")
        (self.fx.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        argv = ["--archive", str(archive), "--handoff", str(self.fx.handoff),
                "--members", str(self.fx.tmp / "members.tsv"), "--out", str(self.fx.tmp / "report.json")]
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            self.assertEqual(reconcile.main(argv), 2)
        self.assertIn("--recover", err.getvalue())
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertFalse((self.fx.tmp / "report.json").exists())

    def recover(self) -> tuple:
        """Run ``--recover`` on the fixture's output folder; return (exit code, stdout)."""
        out = io.StringIO()
        argv = ["--recover", "--members", str(self.fx.tmp / "members.tsv"), "--out", str(self.fx.tmp / "report.json")]
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            return reconcile.main(argv), out.getvalue()

    def test_recover_puts_back_the_pair_a_stopped_run_left(self) -> None:
        """A run stopped after both renames (journal kept) is put back by --recover: old receipt back, new report gone."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        real_unlink = os.unlink

        def unlink(path, *args, **kwargs) -> None:
            if pathlib.Path(path).name == reconcile.JOURNAL:
                raise OSError("power cut")
            real_unlink(path, *args, **kwargs)

        with mock.patch.object(reconcile, "undo"), mock.patch.object(os, "unlink", side_effect=unlink):
            self.assertEqual(self.fx.run(archive)[0], 2)
        self.assertNotEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertEqual(self.fx.run(archive)[0], 2)
        code, said = self.recover()
        self.assertEqual((code, said.strip()), (0, "reconcile: put back 2 outputs"))
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()), ["handoff", "members.tsv", "research.zip"])
        self.assertEqual(self.recover(), (0, "reconcile: nothing to recover\n"))

    def test_recover_refuses_a_journal_it_did_not_write(self) -> None:
        """A journal naming a path, not a bare file name, exits 2 and is left for a person to inspect."""
        plan = [{"target": "../members.tsv", "old": False, "staged": "x.tmp"}]
        (self.fx.tmp / reconcile.JOURNAL).write_text(json.dumps({"schema": reconcile.JOURNAL_SCHEMA, "plan": plan}))
        self.assertEqual(self.recover()[0], 2)
        self.assertTrue((self.fx.tmp / reconcile.JOURNAL).exists())

    def test_backup_left_by_a_committed_run_is_removed(self) -> None:
        """A ``.<name>.publish-old`` backup with no journal beside it is cleaned up by the next run."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / ".members.tsv.publish-old").write_text("stale\n", encoding="utf-8")
        self.assertEqual(self.fx.run(archive)[0], 0)
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()),
                         ["handoff", "members.tsv", "report.json", "research.zip"])

    def test_archive_is_required_without_recover(self) -> None:
        """Leaving out --archive on a normal run is a usage error (exit 2)."""
        argv = ["--members", str(self.fx.tmp / "members.tsv"), "--out", str(self.fx.tmp / "report.json")]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            reconcile.main(argv)
        self.assertEqual(raised.exception.code, 2)

    @unittest.skipUnless(reconcile.tree_walk.can_alarm(), "needs a POSIX interval timer in the main thread")
    def test_deadline_does_not_cut_a_publish_in_half(self) -> None:
        """A deadline that falls during the renames is held: both outputs land and the run exits 0."""
        archive = self.fx.archive({"R/a.md": SHARED})
        real = os.replace

        def slow_replace(src, dst) -> None:
            for _ in range(40):
                time.sleep(0.01)
            real(src, dst)

        with mock.patch.object(reconcile, "RUN_SECONDS", 0.2, create=True), \
                mock.patch.object(os, "replace", side_effect=slow_replace):
            code, report, members = self.fx.run(archive)
        self.assertEqual(code, 0)
        self.assertEqual(report["archive"]["members"], 1)
        self.assertIn("R/a.md", members)
        self.assertEqual(sorted(p.name for p in self.fx.tmp.iterdir()),
                         ["handoff", "members.tsv", "report.json", "research.zip"])

    # boundary

    def test_empty_archive(self) -> None:
        """An empty archive gives 0 members, no manifest and a header-only receipt."""
        code, report, members = self.fx.run(self.fx.archive({}))
        self.assertEqual(code, 0)
        self.assertEqual(report["archive"]["members"], 0)
        self.assertFalse(report["archive_manifest"]["present"])
        self.assertEqual(members, "name\tbytes\tsha256\n")

    def test_same_name_different_bytes_is_name_only(self) -> None:
        """Same file name with different bytes is name-only, not exact."""
        self.fx.evidence("recovered-early/notes.md", SHARED)
        archive = self.fx.archive({"R/research/notes.md": CHANGED})
        _, report, _ = self.fx.run(archive)
        early = report["evidence"]["recovered-early"]
        self.assertEqual(early["exact"], [])
        self.assertEqual(early["name_only"][0]["archive"], ["research/notes.md"])

    def test_flat_archive_has_no_root_and_absent_evidence(self) -> None:
        """A flat archive has no root folder and unmatched evidence is absent."""
        self.fx.evidence("interrupted-XLVIII/only-here.json", b"{}\n")
        archive = self.fx.archive({"top.md": SHARED, "dir/x.md": CHANGED})
        _, report, _ = self.fx.run(archive)
        self.assertEqual(report["archive"]["root"], "")
        self.assertEqual(report["evidence"]["interrupted-XLVIII"]["absent"],
                         ["evidence/interrupted-XLVIII/only-here.json"])


class EvidenceBoundTests(unittest.TestCase):
    """The entry bound stops the evidence listing itself, never a cut taken after a full listing."""

    def test_evidence_over_the_bound_is_refused_not_cut(self) -> None:
        """An evidence set with one file more than the bound raises; exactly the bound is listed whole."""
        with tempfile.TemporaryDirectory() as tmp:
            handoff = pathlib.Path(tmp)
            base = handoff / "evidence" / "recent"
            base.mkdir(parents=True)
            for index in range(3):
                (base / f"{index}.md").write_bytes(b"a\n")
            with mock.patch.object(reconcile, "MAX_ENTRIES", 3):
                self.assertEqual(len(reconcile.evidence_files(handoff, "recent")), 3)
            with mock.patch.object(reconcile, "MAX_ENTRIES", 2), self.assertRaises(ValueError) as caught:
                reconcile.evidence_files(handoff, "recent")
        self.assertIn("more than 2 entries", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

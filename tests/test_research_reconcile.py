# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/reconcile.py on synthetic archives.

Every archive and evidence tree is built in a temporary directory; no real
research archive is needed. Classes: positive (exact and manifest matches),
negative (unsafe names, bad hashes, missing input, interrupted publishes)
and boundary (empty archive, name-only match, flat archive without a root
folder, budgets at their edge).
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import itertools
import json
import os
import pathlib
import stat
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
RUN = "0123456789abcdef"
KILL_CALLS = ("fsync", "link", "replace", "unlink", "rename")
CAN_PUBLISH = unittest.skipUnless(reconcile.CAN_PUBLISH, "needs flock and descriptor-relative publishing")


def sha(raw: bytes) -> str:
    """Return the sha256 hex digest of bytes."""
    return hashlib.sha256(raw).hexdigest()


def flaky_replace(fail_on: int):
    """Return an ``os.replace`` stand-in that raises OSError on call number ``fail_on`` and renames otherwise."""
    real, calls = os.replace, []

    def replace(src, dst, *args, **kwargs) -> None:
        calls.append(dst)
        if len(calls) == fail_on:
            raise OSError("disk full")
        real(src, dst, *args, **kwargs)

    return replace


@contextlib.contextmanager
def traced(events: list, fail_replace: int = 0, fail_sync: bool = False):
    """Record link, replace, unlink and folder sync calls in ``events`` as (call, name) pairs, in order.

    ``fail_replace`` makes that ``os.replace`` call (1-based) raise OSError; ``fail_sync`` then makes the first
    folder sync after it raise OSError too. A call that raises records nothing, a planted failure records a
    ``*-failed`` pair.
    """
    real = {name: getattr(os, name) for name in ("link", "replace", "unlink", "fsync")}
    state = {"replaced": 0, "failed": False, "sync_failed": False}

    def link(src, dst, *args, **kwargs) -> None:
        """Make the real hard link, then record it."""
        real["link"](src, dst, *args, **kwargs)
        events.append(("link", dst))

    def replace(src, dst, *args, **kwargs) -> None:
        """Count the rename, raise on the planted one, else rename for real and record it."""
        state["replaced"] += 1
        if state["replaced"] == fail_replace:
            state["failed"] = True
            events.append(("replace-failed", dst))
            raise OSError(5, "planted rename failure")
        real["replace"](src, dst, *args, **kwargs)
        events.append(("replace", dst))

    def unlink(path, *args, **kwargs) -> None:
        """Remove the file for real, then record it."""
        real["unlink"](path, *args, **kwargs)
        events.append(("unlink", os.fspath(path)))

    def fsync(fd) -> None:
        """Sync a file silently; record a folder sync, or raise on the planted one after a failed rename."""
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            real["fsync"](fd)
            return
        if fail_sync and state["failed"] and not state["sync_failed"]:
            state["sync_failed"] = True
            events.append(("sync-failed", ""))
            raise OSError(5, "planted folder sync failure")
        real["fsync"](fd)
        events.append(("sync", ""))

    with mock.patch.object(os, "link", link), mock.patch.object(os, "replace", replace), \
            mock.patch.object(os, "unlink", unlink), mock.patch.object(os, "fsync", fsync):
        yield


def plan_removal_synced(events: list) -> bool:
    """Return True when a folder sync falls between the last put-back step and the removal of the plan."""
    plan = max(i for i, event in enumerate(events) if event == ("unlink", reconcile.PLAN))
    put_back = [i for i, (call, name) in enumerate(events[:plan])
                if call in ("replace", "unlink") and name != reconcile.PLAN]
    return bool(put_back) and ("sync", "") in events[max(put_back) + 1:plan]


def corrupt_member(path: pathlib.Path, offset: int) -> None:
    """Flip one byte of the first member's compressed data, ``offset`` bytes in."""
    with zipfile.ZipFile(path) as zf:
        info = zf.infolist()[0]
    data = bytearray(path.read_bytes())
    data[info.header_offset + 30 + len(info.filename.encode()) + len(info.extra) + offset] ^= 0xFF
    path.write_bytes(bytes(data))


def rewrite_archive_in_place(path: pathlib.Path) -> None:
    """Flip the last byte of ``path`` in place after a 50 ms pause and restore its stat timestamps.

    Stats ``path``, sleeps 0.05 s, reads ``path`` and writes all bytes back to ``path`` on disk in
    ``r+b`` mode with the last byte XORed with ``0xFF``, restores ``st_atime_ns`` and ``st_mtime_ns``
    on ``path`` via ``os.utime``, and returns ``None``.
    """
    before = os.stat(path)
    time.sleep(0.05)
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    with open(path, "r+b") as handle:
        handle.write(bytes(data))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def name_fits(folder: pathlib.Path, name: str) -> bool:
    """Return True when ``folder`` takes a file named ``name`` (made, then removed), False when it is too long.

    Only ``ENAMETOOLONG`` answers False; any other error is raised.
    """
    probe = folder / name
    try:
        probe.touch(exist_ok=False)
    except OSError as exc:
        if exc.errno == errno.ENAMETOOLONG:
            return False
        raise
    probe.unlink()
    return True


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

    def archive(self, members: dict, name: str = "research.zip", method: int = zipfile.ZIP_STORED) -> pathlib.Path:
        """Write a ZIP with the given member name -> bytes mapping."""
        path = self.tmp / name
        with zipfile.ZipFile(path, "w", compression=method) as zf:
            for member, raw in members.items():
                zf.writestr(member, raw)
        return path

    def main(self, argv: list) -> tuple:
        """Run main() with ``argv``; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = reconcile.main(argv)
        return code, out.getvalue(), err.getvalue()

    def run_main(self, archive: pathlib.Path) -> tuple[int, str, str]:
        """Run ``reconcile.main`` on ``archive`` using ``self.handoff`` and default output paths under ``self.tmp``.

        Calls ``self.main`` with ``--archive``, ``--handoff``, ``--members`` (``self.tmp / "members.tsv"``)
        and ``--out`` (``self.tmp / "report.json"``), returns ``(exit_code, stdout, stderr)``, and
        leaves on disk under ``self.tmp`` whatever ``reconcile.main`` writes or removes during the run.
        """
        return self.main([
            "--archive", str(archive),
            "--handoff", str(self.handoff),
            "--members", str(self.tmp / "members.tsv"),
            "--out", str(self.tmp / "report.json"),
        ])

    def run_with(self, archive: pathlib.Path, members: pathlib.Path, out: pathlib.Path, handoff=None) -> int:
        """Run main() with explicit receipt and report paths; return the exit code."""
        argv = ["--archive", str(archive), "--handoff", str(handoff or self.handoff),
                "--members", str(members), "--out", str(out)]
        return self.main(argv)[0]

    def run(self, archive: pathlib.Path) -> tuple:
        """Run main() and return (exit code, report or None, members text or None)."""
        out, members = self.tmp / "report.json", self.tmp / "members.tsv"
        code = self.run_with(archive, members, out)
        if code:
            return code, None, None
        return code, json.loads(out.read_text()), members.read_text()

    def recover(self, out: str = "report.json") -> tuple:
        """Run ``--recover`` on the output folder; return (exit code, stdout)."""
        argv = ["--recover", "--members", str(self.tmp / "members.tsv"), "--out", str(self.tmp / out)]
        return self.main(argv)[:2]

    def listing(self) -> list:
        """Return the sorted names in the output folder."""
        return sorted(p.name for p in self.tmp.iterdir())

    def outputs(self) -> dict:
        """Return the bytes of members.tsv and report.json, None for one that is absent."""
        return {name: (self.tmp / name).read_bytes() if (self.tmp / name).exists() else None
                for name in ("members.tsv", "report.json")}

    def old_pair(self) -> None:
        """Write an earlier receipt and report."""
        (self.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        (self.tmp / "report.json").write_text("old report\n", encoding="utf-8")


def counted(real, counter, kill_at: int):
    """Return a stand-in for ``real`` that ends the process (exit 9) on call number ``kill_at`` of all counted calls."""
    def call(*args, **kwargs):
        if next(counter) == kill_at:
            os._exit(9)
        return real(*args, **kwargs)
    return call


def run_killed(fx: Fixture, archive: pathlib.Path, kill_at: int) -> int:
    """Run the tool in a child process killed at its ``kill_at``-th file system call; return the child's exit code."""
    pid = os.fork()
    if pid == 0:
        code = 3
        try:
            counter = itertools.count(1)
            with contextlib.ExitStack() as stack:
                for name in KILL_CALLS:
                    stack.enter_context(mock.patch.object(os, name, counted(getattr(os, name), counter, kill_at)))
                code = fx.run(archive)[0]
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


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

    def assert_old_pair_restored(self) -> None:
        """Assert ``members.tsv`` and ``report.json`` keep their earlier text and no extra file stays.

        Reads ``members.tsv``, ``report.json`` and the directory listing of ``self.fx.tmp``, asserts
        their texts equal ``"old members\\n"`` and ``"old report\\n"`` and the sorted names equal
        ``[reconcile.LOCK, "handoff", "members.tsv", "report.json", "research.zip"]``, returns
        ``None``, and changes nothing on disk.
        """
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertEqual((self.fx.tmp / "report.json").read_text(encoding="utf-8"), "old report\n")
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "members.tsv", "report.json", "research.zip"])

    def assert_unpublished_failure(self, archive: pathlib.Path, target: str, side_effect) -> None:
        """Run ``self.fx.run(archive)`` with ``reconcile.<target>`` patched to ``side_effect`` and assert exit 2.

        Patches ``target`` on ``reconcile`` with ``side_effect`` around ``self.fx.run(archive)``,
        asserts ``(code, report) == (2, None)`` and that ``self.fx.listing()`` equals
        ``[reconcile.LOCK, "handoff", "research.zip"]``, returns ``None``, and leaves on disk under
        ``self.fx.tmp`` whatever ``self.fx.run`` and ``side_effect`` write.
        """
        with mock.patch.object(reconcile, target, side_effect=side_effect):
            code, report, _ = self.fx.run(archive)
        self.assertEqual((code, report), (2, None))
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "research.zip"])

    # positive

    @CAN_PUBLISH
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

    @CAN_PUBLISH
    def test_identifier_overlap_counts_not_merges(self) -> None:
        """Shared, chain-only and archive-only identifiers are counted apart."""
        self.fx.evidence("recent/FAE-v0.44-delta/a.md", b"P05-S01 M12 G37\n")
        archive = self.fx.archive({"R/b.md": b"M12 G37 C900\n"})
        _, report, _ = self.fx.run(archive)
        ids = report["identifiers"]
        self.assertEqual((ids["shared"], ids["recent_only"], ids["archive_only"]), (2, 1, 1))

    @CAN_PUBLISH
    def test_report_names_the_receipt_it_was_published_with(self) -> None:
        """The report carries the receipt's bytes and sha256, so a reader can tell the two files belong together."""
        _, report, members = self.fx.run(self.fx.archive({"R/a.md": SHARED}))
        data = members.encode("utf-8")
        self.assertEqual(report["receipt"], {"bytes": len(data), "sha256": sha(data)})

    def test_members_are_streamed_not_kept(self) -> None:
        """Only the root manifest.json and text members are read whole; a binary member is hashed as it streams."""
        archive = self.fx.archive({"R/manifest.json": self.manifest({}), "R/blob.bin": b"\0" * 4096, "R/a.md": SHARED})
        kept, real = {}, reconcile.read_body

        def spy(handle, size, keep):
            kept[handle.name] = keep
            return real(handle, size, keep)

        with mock.patch.object(reconcile, "read_body", side_effect=spy):
            rows, _, manifest = reconcile.read_members(archive, reconcile.handoff_id_pattern())
        self.assertEqual(kept, {"R/manifest.json": True, "R/blob.bin": False, "R/a.md": True})
        self.assertEqual({key for row in rows for key in row}, {"name", "bytes", "sha256"})
        self.assertEqual(manifest, self.manifest({}))

    def test_stored_empty_folder_entry_stays_out_of_the_receipt(self) -> None:
        """A folder entry stored with no data is accepted and gives no receipt row."""
        archive = self.fx.archive({"R/d/": b"", "R/a.md": SHARED})
        rows = reconcile.read_members(archive)[0]
        self.assertEqual([row["name"] for row in rows], ["R/a.md"])

    @CAN_PUBLISH
    def test_evidence_bytes_are_kept_only_for_recent_text(self) -> None:
        """Only recent text evidence is read whole (for identifiers); every other evidence file is hashed as it streams."""
        expected = [(len(SHARED), True)]
        for index, subset in enumerate(reconcile.EVIDENCE_SETS):
            text, blob = SHARED + b"x" * (index + 1), b"\0" * (64 + index)
            self.fx.evidence(f"{subset}/a.md", text)
            self.fx.evidence(f"{subset}/b.bin", blob)
            expected += [(len(text), subset == "recent"), (len(blob), False)]
        calls, real = [], reconcile.read_body

        def spy(handle, size, keep):
            calls.append((size, keep))
            return real(handle, size, keep)

        with mock.patch.object(reconcile, "read_body", side_effect=spy):
            code, report, _ = self.fx.run(self.fx.archive({"R/a.md": SHARED}))
        self.assertEqual(code, 0)
        self.assertEqual(sorted(calls), sorted(expected))
        self.assertEqual({name: report["evidence"][name]["files"] for name in reconcile.EVIDENCE_SETS},
                         dict.fromkeys(reconcile.EVIDENCE_SETS, 2))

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

    def test_member_name_cut_at_a_nul_is_refused(self) -> None:
        """A stored name with a NUL after a plain name exits 2: the ZIP reader would keep only the part before it."""
        archive = self.fx.archive({"R/a.md": SHARED, "R/b.mdQQQQ": CHANGED}, name="nul.zip")
        raw = archive.read_bytes()
        self.assertEqual(raw.count(b"QQQQ"), 2)
        archive.write_bytes(raw.replace(b"QQQQ", b"\0.sh"))
        with self.assertRaisesRegex(ValueError, "unsafe member name"):
            reconcile.read_members(archive)
        code, report, members = self.fx.run(archive)
        self.assertEqual((code, report, members), (2, None, None))

    def test_folder_entry_holding_data_is_refused(self) -> None:
        """A folder entry is never read, so one holding bytes or a compressed stream (even an empty one) is refused."""
        cases = (("bytes", b"hidden payload", zipfile.ZIP_STORED), ("stream", b"", zipfile.ZIP_DEFLATED))
        for label, data, method in cases:
            with self.subTest(entry=label):
                archive = self.fx.tmp / f"{label}.zip"
                with zipfile.ZipFile(archive, "w") as zf:
                    zf.writestr("R/a.md", SHARED)
                    folder = zipfile.ZipInfo("R/d/")
                    folder.compress_type = method
                    zf.writestr(folder, data)
                with self.assertRaisesRegex(ValueError, "R/d/: a folder entry must be stored with no data"):
                    reconcile.read_members(archive)

    def test_members_naming_more_folders_than_the_tree_check_takes_are_refused(self) -> None:
        """File names implying more than tree_walk.MAX_FOLDERS folders exit 2: check_tree.py refuses that receipt."""
        archive = self.fx.archive({"R/a/x.md": SHARED, "R/b/y.md": CHANGED, "R/b/": b""})
        with mock.patch.object(reconcile.tree_walk, "MAX_FOLDERS", 3):
            self.assertEqual([row["name"] for row in reconcile.read_members(archive)[0]], ["R/a/x.md", "R/b/y.md"])
        with mock.patch.object(reconcile.tree_walk, "MAX_FOLDERS", 2):
            with self.assertRaisesRegex(ValueError, "more than 2 folders"):
                reconcile.read_members(archive)
            self.assertEqual(self.fx.run(archive), (2, None, None))

    def test_folder_entry_with_a_broken_local_header_is_refused(self) -> None:
        """A stored empty folder whose local header names another entry exits 2: opening it checks that header."""
        archive = self.fx.archive({"R/d/": b"", "R/a.md": SHARED}, name="header.zip")
        with zipfile.ZipFile(archive) as zf:
            start = zf.getinfo("R/d/").header_offset + 30
        raw = bytearray(archive.read_bytes())
        self.assertEqual(raw[start:start + 4], b"R/d/")
        raw[start:start + 4] = b"R/e/"
        archive.write_bytes(bytes(raw))
        with self.assertRaises(zipfile.BadZipFile):
            reconcile.read_members(archive)
        self.assertEqual(self.fx.run(archive), (2, None, None))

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
        with mock.patch.object(zipfile.ZipFile, "open", side_effect=RuntimeError("encrypted member")):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)

    @CAN_PUBLISH
    def test_corrupt_lzma_or_zstandard_member_exits_2(self) -> None:
        """A member whose LZMA or Zstandard data is corrupt exits 2 with an error line, not a traceback.

        Each codec runs only where this Python has it; a build with neither skips.
        """
        methods = [(zipfile.ZIP_LZMA, 20)] if reconcile.LZMA_ERRORS else []
        if reconcile.ZSTD_ERRORS:
            methods.append((zipfile.ZIP_ZSTANDARD, 9))
        if not methods:
            self.skipTest("this Python has neither lzma nor zstd")
        for method, offset in methods:
            with self.subTest(method=method):
                archive = self.fx.archive({"R/a.md": bytes(range(256)) * 64}, name="packed.zip", method=method)
                corrupt_member(archive, offset)
                code, _, err = self.fx.run_main(archive)
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith("error: "), err)
                self.assertFalse((self.fx.tmp / "members.tsv").exists())

    def test_unwritable_out_exits_2_and_writes_nothing(self) -> None:
        """An ``--out`` in a missing folder exits 2, leaves no receipt and no temporary file behind."""
        archive = self.fx.archive({"R/a.md": SHARED})
        members = self.fx.tmp / "members.tsv"
        argv = ["--archive", str(archive), "--handoff", str(self.fx.handoff),
                "--members", str(members), "--out", str(self.fx.tmp / "absent" / "report.json")]
        code, _, err = self.fx.main(argv)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertFalse(members.exists())
        self.assertEqual(self.fx.listing(), ["handoff", "research.zip"])

    def test_missing_handoff_exits_2(self) -> None:
        """A ``--handoff`` that does not exist exits 2 instead of reporting every evidence set as empty."""
        archive = self.fx.archive({"R/a.md": SHARED})
        code = self.fx.run_with(archive, self.fx.tmp / "members.tsv", self.fx.tmp / "report.json",
                                handoff=self.fx.tmp / "no-handoff")
        self.assertEqual(code, 2)
        self.assertEqual(self.fx.listing(), ["handoff", "research.zip"])

    def test_write_members_refuses_record_breaks(self) -> None:
        """The receipt writer refuses a name with a tab, CR or LF instead of writing a broken row."""
        out = self.fx.tmp / "members.tsv"
        for name in ("R/a\tb.md", "R/a\rb.md", "R/a\nb.md"):
            with self.subTest(name=repr(name)), self.assertRaises(ValueError):
                reconcile.write_members([{"name": name, "bytes": 1, "sha256": "0" * 64}], out)
        self.assertFalse(out.exists())

    def test_receipt_past_the_shared_bound_exits_2(self) -> None:
        """A receipt longer than the bound check_tree.py reads exits 2 and writes neither output."""
        archive = self.fx.archive({"R/a.md": SHARED, "R/b.md": CHANGED})
        with mock.patch.object(reconcile.tree_walk, "MAX_RECEIPT_BYTES", 120):
            self.assertEqual(self.fx.run(archive)[0], 2)
        self.assertFalse((self.fx.tmp / "members.tsv").exists())
        self.assertFalse((self.fx.tmp / "report.json").exists())

    @CAN_PUBLISH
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

    @CAN_PUBLISH
    def test_failed_second_rename_restores_earlier_outputs(self) -> None:
        """A failure after the receipt is renamed puts back both earlier outputs; no staged or backup file stays."""
        archive = self.fx.archive({"R/a.md": SHARED})
        self.fx.old_pair()
        with mock.patch.object(os, "replace", side_effect=flaky_replace(3)):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assert_old_pair_restored()

    @CAN_PUBLISH
    def test_failed_second_rename_removes_new_receipt(self) -> None:
        """Where no receipt existed before, a failure after its rename removes it again."""
        archive = self.fx.archive({"R/a.md": SHARED})
        with mock.patch.object(os, "replace", side_effect=flaky_replace(3)):
            code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "research.zip"])

    @CAN_PUBLISH
    def test_roll_back_syncs_the_folder_before_the_plan_is_removed(self) -> None:
        """A failed target rename puts the earlier pair back and syncs the folder before the plan goes."""
        archive = self.fx.archive({"R/a.md": SHARED})
        whole = [reconcile.LOCK, "handoff", "members.tsv", "report.json", "research.zip"]
        for fail_at in (2, 3):
            self.fx.old_pair()
            events = []
            with self.subTest(fail_at=fail_at):
                with traced(events, fail_replace=fail_at):
                    self.assertEqual(self.fx.run(archive)[0], 2)
                self.assertTrue(plan_removal_synced(events), events)
                self.assertEqual(self.fx.outputs(), {"members.tsv": b"old members\n", "report.json": b"old report\n"})
                self.assertEqual(self.fx.listing(), whole)

    @CAN_PUBLISH
    def test_failed_folder_sync_after_a_roll_back_keeps_the_plan(self) -> None:
        """A folder sync that fails after the roll back keeps the plan, so --recover can finish the put back."""
        archive = self.fx.archive({"R/a.md": SHARED})
        self.fx.old_pair()
        events = []
        with traced(events, fail_replace=3, fail_sync=True):
            self.assertEqual(self.fx.run(archive)[0], 2)
        self.assertIn(("sync-failed", ""), events)
        self.assertIn(reconcile.PLAN, self.fx.listing())
        self.assertEqual(self.fx.recover(), (0, "reconcile: put back 2 outputs\n"))
        self.assertEqual(self.fx.outputs(), {"members.tsv": b"old members\n", "report.json": b"old report\n"})
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "members.tsv", "report.json", "research.zip"])

    @CAN_PUBLISH
    def test_out_that_is_a_folder_keeps_earlier_receipt(self) -> None:
        """An ``--out`` naming a folder exits 2 before any rename, so an earlier receipt stays whole."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        (self.fx.tmp / "report.json").mkdir()
        code, _, _ = self.fx.run(archive)
        self.assertEqual(code, 2)
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "members.tsv", "report.json", "research.zip"])

    @unittest.skipUnless(hasattr(os, "link"), "needs hard links")
    def test_paths_naming_one_file_are_refused(self) -> None:
        """``--members``, ``--out`` and ``--archive`` naming one file (path, ``..``, Unicode form, hard link) exit 2."""
        archive = self.fx.archive({"R/a.md": SHARED})
        before = archive.read_bytes()
        os.link(archive, self.fx.tmp / "alias.zip")
        cases = [("same.tsv", "same.tsv"), (archive.name, "report.json"),
                 ("members.tsv", "alias.zip"), ("sub/../x.tsv", "x.tsv"), ("caf\u00e9.tsv", "cafe\u0301.tsv")]
        for members, out in cases:
            with self.subTest(members=members, out=out):
                code = self.fx.run_with(archive, self.fx.tmp / members, self.fx.tmp / out)
                self.assertEqual(code, 2)
                self.assertEqual(archive.read_bytes(), before)
        self.assertEqual(self.fx.listing(), ["alias.zip", "handoff", "research.zip"])

    def test_case_or_form_variant_names_are_refused(self) -> None:
        """Member names equal after case folding or Unicode composition exit 2: they collide on case-blind disks."""
        for first, second in (("R/A.md", "R/a.md"), ("R/\u00e9.md", "R/e\u0301.md"), ("R/A/", "R/a")):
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
                     "R/a|b.md", "R/a?b.md", "R/a*b.md", 'R/a"b.md', "R/a\x01b.md", "R/CONIN$", "R/conout$.txt"):
            with self.subTest(name=repr(name)):
                self.assertFalse(reconcile.plain_rel(name))
                code, report, _ = self.fx.run(self.fx.archive({name: SHARED}, name="device.zip"))
                self.assertEqual((code, report), (2, None))

    def test_hidden_characters_in_member_names_are_refused(self) -> None:
        """Bidi, zero-width, byte-order-mark and line-separator characters in a member name exit 2."""
        for name in ("R/a\u202eb.md", "R/a\u200bb.md", "R/\ufeffa.md", "R/a\u2066b.md", "R/a\u2028b.md"):
            with self.subTest(name=repr(name)):
                self.assertFalse(reconcile.plain_rel(name))
                code, report, _ = self.fx.run(self.fx.archive({name: SHARED}, name="hidden.zip"))
                self.assertEqual((code, report), (2, None))

    def test_names_close_to_device_names_are_kept(self) -> None:
        """Names that only start like a device name, a dot file and a COM10 stay plain paths."""
        for name in ("R/CONSOLE.md", "R/con-notes.md", "R/com10.md", "R/.hidden", "R/a.b.md", "R/nulls/x.md",
                     "R/conin.md", "R/été.md"):
            with self.subTest(name=name):
                self.assertTrue(reconcile.plain_rel(name))

    def test_fold_key_joins_case_and_unicode_form(self) -> None:
        """fold_key gives one key for a decomposed, upper-case name and its composed, lower-case form."""
        self.assertEqual(reconcile.fold_key("R/E\u0301T\u00c9.md"), reconcile.fold_key("r/été.MD"))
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

        def read_then_write(*args) -> tuple:
            """Read members with ``real``, corrupt ``archive`` in place keeping its times, and return the scan."""
            scan = real(*args)
            rewrite_archive_in_place(archive)
            return scan

        with mock.patch.object(reconcile, "read_members", side_effect=read_then_write):
            code, report, _ = self.fx.run(archive)
        self.assertEqual((code, report), (2, None))

    @CAN_PUBLISH
    def test_evidence_changed_before_publishing_exits_2(self) -> None:
        """A same-size evidence rewrite (mtime put back) or an absent set appearing after the read exits 2, nothing published."""
        self.fx.evidence("recent/a.md", SHARED)
        archive = self.fx.archive({"R/a.md": SHARED})
        target = self.fx.handoff / "evidence" / "recent" / "a.md"
        real = reconcile.receipt_text

        def rewrite(members) -> str:
            before = target.stat()
            target.write_bytes(CHANGED[: len(SHARED)].ljust(len(SHARED), b"x"))
            os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
            return real(members)

        def appear(members) -> str:
            (self.fx.handoff / "evidence" / "interrupted-XLVIII").mkdir()
            return real(members)

        (self.fx.handoff / "evidence" / "interrupted-XLVIII").rmdir()
        for change in (rewrite, appear):
            with self.subTest(change=change.__name__), mock.patch.object(reconcile, "receipt_text", side_effect=change):
                self.assertEqual(self.fx.run(archive)[0], 2)
                self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "research.zip"])

    @CAN_PUBLISH
    def test_archive_changed_after_its_read_exits_2(self) -> None:
        """A same-size archive rewrite (mtime put back) after the archive was read and checked exits 2, nothing published."""
        archive = self.fx.archive({"R/a.md": SHARED})
        real = reconcile.receipt_text

        def rewrite(members) -> str:
            """Corrupt ``archive`` in place keeping its times, then return ``real(members)``."""
            rewrite_archive_in_place(archive)
            return real(members)

        self.assert_unpublished_failure(archive, "receipt_text", rewrite)

    @CAN_PUBLISH
    def test_input_changed_while_evidence_is_hashed_again_exits_2(self) -> None:
        """A file added to an earlier set, or an archive rewrite, while a later set is hashed again exits 2."""
        self.fx.evidence("recent/a.md", SHARED)
        archive = self.fx.archive({"R/a.md": SHARED})
        first = self.fx.handoff / "evidence" / reconcile.EVIDENCE_SETS[0]

        def rewrite_archive() -> None:
            """Corrupt ``archive`` in place keeping its times; returns ``None``."""
            rewrite_archive_in_place(archive)

        def add_to_first_set() -> None:
            (first / "late.md").write_bytes(CHANGED)

        for change in (add_to_first_set, rewrite_archive):
            real, calls = reconcile.recheck_set, []

            def hook(handoff, record, real=real, calls=calls, change=change) -> None:
                real(handoff, record)
                calls.append(record["parts"])
                if len(calls) == 2:
                    change()

            with self.subTest(change=change.__name__):
                self.assert_unpublished_failure(archive, "recheck_set", hook)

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

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symlinks")
    def test_symlinked_evidence_folder_or_set_is_refused(self) -> None:
        """An ``evidence`` folder or an evidence set that is a symlink is refused, not followed."""
        archive = self.fx.archive({"R/a.md": SHARED})
        elsewhere = self.fx.tmp / "elsewhere"
        (self.fx.handoff / "evidence").rename(elsewhere)
        try:
            os.symlink(elsewhere, self.fx.handoff / "evidence")
        except OSError as exc:
            self.skipTest(f"cannot create a symlink here: {exc}")
        self.assertEqual(self.fx.run(archive)[0], 2)
        (self.fx.handoff / "evidence").unlink()
        (self.fx.handoff / "evidence").mkdir()
        os.symlink(elsewhere / "recent", self.fx.handoff / "evidence" / "recent")
        self.assertEqual(self.fx.run(archive)[0], 2)
        self.assertFalse((self.fx.tmp / "report.json").exists())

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
        """``--members`` and ``--out`` in different folders exit 2: the pair is published under one plan."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / "sub").mkdir()
        self.assertEqual(self.fx.run_with(archive, self.fx.tmp / "members.tsv", self.fx.tmp / "sub" / "report.json"), 2)
        self.assertEqual(self.fx.listing(), ["handoff", "research.zip", "sub"])

    def test_reserved_or_unportable_output_names_are_refused(self) -> None:
        """An output named like the lock, the plan, a staging file, ``report.json.``, ``..`` or a device exits 2, run or recover."""
        archive = self.fx.archive({"R/a.md": SHARED})
        names = (reconcile.LOCK, reconcile.PLAN, ".Reconcile.Publish", reconcile.step_names("x", RUN)["staged"],
                 reconcile.step_names("report.json", RUN)["backup"].upper(), f"..reconcile.publish.{RUN}.tmp",
                 "report.json.", "..", "CON", "a\u200b.json")
        for name in names:
            with self.subTest(name=repr(name)):
                self.assertEqual(self.fx.run_with(archive, self.fx.tmp / "members.tsv", self.fx.tmp / name), 2)
                self.assertEqual(self.fx.recover(out=name)[0], 2)
                self.assertEqual(self.fx.listing(), ["handoff", "research.zip"])

    def test_archive_named_like_a_leftover_in_the_output_folder_is_refused(self) -> None:
        """An archive in the output folder carrying a staging name exits 2, so no later --recover can remove it."""
        archive = self.fx.archive({"R/a.md": SHARED}, name=reconcile.step_names("members.tsv", RUN)["staged"])
        self.assertEqual(self.fx.run(archive)[0], 2)
        self.assertTrue(archive.exists())

    @CAN_PUBLISH
    def test_long_output_name_publishes(self) -> None:
        """An output name that fits the folder publishes: its staging names hold a tag, not the name."""
        archive = self.fx.archive({"R/a.md": SHARED})
        name = "m" * 236 + ".tsv"
        if not name_fits(self.fx.tmp, name):
            self.skipTest(f"the test folder's file system takes no {len(name)}-byte name")
        self.assertEqual(self.fx.run_with(archive, self.fx.tmp / name, self.fx.tmp / "report.json"), 0)
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", name, "report.json", "research.zip"])
        step = reconcile.step_names(name, RUN)
        self.assertEqual({len(step["staged"]), len(step["backup"])}, {56})

    @CAN_PUBLISH
    def test_long_output_name_skips_where_the_folder_takes_no_such_name(self) -> None:
        """A folder refusing the 240-byte name (a short-name file system) skips the long-name test, never fails it."""
        too_long = OSError(errno.ENAMETOOLONG, os.strerror(errno.ENAMETOOLONG))
        with mock.patch.object(pathlib.Path, "touch", side_effect=too_long), self.assertRaises(unittest.SkipTest):
            self.test_long_output_name_publishes()
        self.assertEqual(self.fx.listing(), ["handoff", "research.zip"])

    def test_name_fits_probes_and_leaves_no_file(self) -> None:
        """name_fits answers True and leaves no probe file, False on a too-long name; any other error is raised."""
        self.assertTrue(name_fits(self.fx.tmp, "probe.tsv"))
        self.assertEqual(self.fx.listing(), ["handoff"])
        too_long = OSError(errno.ENAMETOOLONG, os.strerror(errno.ENAMETOOLONG))
        with mock.patch.object(pathlib.Path, "touch", side_effect=too_long):
            self.assertFalse(name_fits(self.fx.tmp, "m" * 236 + ".tsv"))
        denied = PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        with mock.patch.object(pathlib.Path, "touch", side_effect=denied), self.assertRaises(PermissionError):
            name_fits(self.fx.tmp, "probe.tsv")

    @CAN_PUBLISH
    def test_plan_present_refuses_a_second_run(self) -> None:
        """A plan in the output folder (a run that stopped) exits 2 and names --recover."""
        archive = self.fx.archive({"R/a.md": SHARED})
        (self.fx.tmp / reconcile.PLAN).write_bytes(b"")
        (self.fx.tmp / "members.tsv").write_text("old members\n", encoding="utf-8")
        code, _, err = self.fx.run_main(archive)
        self.assertEqual(code, 2)
        self.assertIn("--recover", err)
        self.assertEqual((self.fx.tmp / "members.tsv").read_text(encoding="utf-8"), "old members\n")
        self.assertFalse((self.fx.tmp / "report.json").exists())

    @CAN_PUBLISH
    def test_lock_held_by_another_run_exits_2(self) -> None:
        """While another process holds the folder's lock, a run (before it reads anything) and a --recover both exit 2."""
        archive = self.fx.archive({"R/a.md": SHARED})
        self.fx.old_pair()
        lock = os.open(self.fx.tmp / reconcile.LOCK, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            reconcile.fcntl.flock(lock, reconcile.fcntl.LOCK_EX | reconcile.fcntl.LOCK_NB)
            with mock.patch.object(reconcile, "reconcile", wraps=reconcile.reconcile) as read:
                code, _, err = self.fx.main(["--archive", str(archive), "--handoff", str(self.fx.handoff),
                                             "--members", str(self.fx.tmp / "members.tsv"),
                                             "--out", str(self.fx.tmp / "report.json")])
            self.assertEqual((code, read.call_count), (2, 0))
            self.assertIn(reconcile.LOCK, err)
            self.assertEqual(self.fx.recover()[0], 2)
        finally:
            with contextlib.suppress(OSError):
                os.close(lock)
        self.assertEqual((self.fx.tmp / "report.json").read_text(encoding="utf-8"), "old report\n")
        self.assertEqual(self.fx.run(archive)[0], 0)

    def assert_pair_whole(self, had_old: bool, want: str) -> None:
        """Assert the output folder holds the earlier pair (none when there was none) or the new pair.

        ``want`` is ``old`` when the killed run left its plan (it never
        committed, so --recover must put the earlier outputs back), ``new``
        when the run finished and ``any`` otherwise. The new pair is whole
        when its report names its receipt.
        """
        members, report = self.fx.tmp / "members.tsv", self.fx.tmp / "report.json"
        earlier = members.read_text(encoding="utf-8") == "old members\n" if had_old else not members.exists()
        self.assertTrue(earlier or want != "old", "a plan was left: --recover must put back the earlier outputs")
        self.assertTrue(not earlier or want != "new", "a finished run must keep its new pair")
        if earlier and had_old:
            self.assertEqual(report.read_text(encoding="utf-8"), "old report\n")
            return
        if earlier:
            self.assertFalse(report.exists())
            return
        data = members.read_bytes()
        self.assertEqual(json.loads(report.read_text())["receipt"], {"bytes": len(data), "sha256": sha(data)})

    def kill_and_recover(self, had_old: bool) -> int:
        """Kill a run at each file system call in turn, recover after each; return how many kill points were tried.

        A kill that left no plan has nothing to put back: --recover must then
        keep both outputs byte for byte as the kill left them.
        """
        archive = self.fx.archive({"R/a.md": SHARED})
        for kill_at in range(1, 41):
            if had_old:
                self.fx.old_pair()
            code = run_killed(self.fx, archive, kill_at)
            planned = (self.fx.tmp / reconcile.PLAN).exists()
            want = "old" if planned else ("new" if code == 0 else "any")
            before = None if planned else self.fx.outputs()
            with self.subTest(kill_at=kill_at, want=want):
                self.assertIn(code, (0, 9))
                self.assertEqual(self.fx.recover()[0], 0)
                self.assertEqual(self.fx.recover(), (0, "reconcile: nothing to recover\n"))
                self.assert_pair_whole(had_old, want)
                if before is not None:
                    self.assertEqual(self.fx.outputs(), before, "with no plan left, --recover must keep the outputs")
                pair = ["members.tsv", "report.json"] if (self.fx.tmp / "members.tsv").exists() else []
                self.assertEqual(self.fx.listing(), sorted([reconcile.LOCK, "handoff", "research.zip", *pair]))
            if code == 0:
                return kill_at
            for name in ("members.tsv", "report.json"):
                with contextlib.suppress(FileNotFoundError):
                    (self.fx.tmp / name).unlink()
        raise AssertionError("the run never finished within 40 kill points")

    @CAN_PUBLISH
    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_recover_after_a_kill_at_any_point_leaves_one_whole_pair(self) -> None:
        """A run killed at any file system call of its publish is put back (or kept) whole by --recover, with no litter."""
        self.assertGreater(self.kill_and_recover(had_old=True), 10)

    @CAN_PUBLISH
    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_recover_after_a_kill_with_no_earlier_pair(self) -> None:
        """Without earlier outputs a killed run leaves either no outputs or the whole new pair after --recover."""
        self.assertGreater(self.kill_and_recover(had_old=False), 8)

    @CAN_PUBLISH
    def test_recover_refuses_a_plan_it_did_not_write(self) -> None:
        """A truncated plan, one naming other targets or one whose staging names are not derived from the run exits 2 and stays."""
        step = {**reconcile.step_names("members.tsv", RUN), "old": False, "staged": "handoff"}
        good = {**reconcile.step_names("report.json", RUN), "old": False}
        named = {"target": "members.tsv", "old": False, "staged": f".members.tsv.{RUN}.publish-new",
                 "backup": f".members.tsv.{RUN}.publish-old"}
        bodies = [b'{"schema": "fae.research.import-pub',
                  json.dumps({"schema": reconcile.PLAN_SCHEMA, "run": RUN,
                              "steps": [{**good, "target": "../members.tsv"}, good]}).encode(),
                  json.dumps({"schema": reconcile.PLAN_SCHEMA, "run": RUN, "steps": [step, good]}).encode(),
                  json.dumps({"schema": reconcile.PLAN_SCHEMA, "run": RUN, "steps": [named, good]}).encode(),
                  json.dumps({"schema": reconcile.PLAN_SCHEMA, "run": "x" * 16, "steps": []}).encode()]
        for body in bodies:
            with self.subTest(body=body[:40]):
                (self.fx.tmp / reconcile.PLAN).write_bytes(body)
                self.assertEqual(self.fx.recover()[0], 2)
                self.assertEqual((self.fx.tmp / reconcile.PLAN).read_bytes(), body)
                self.assertTrue((self.fx.tmp / "handoff").is_dir())

    @CAN_PUBLISH
    def test_only_exact_leftovers_are_removed_and_only_by_recover(self) -> None:
        """A normal run leaves every other file alone; --recover removes only this tool's exact staging and plan leftovers."""
        archive = self.fx.archive({"R/a.md": SHARED})
        names = {target: reconcile.step_names(target, RUN) for target in ("members.tsv", "report.json", "other.txt")}
        litter = [names["members.tsv"]["staged"], names["report.json"]["backup"], f"..reconcile.publish.{RUN}.tmp"]
        kept = [".members.tsv.publish-old", names["members.tsv"]["backup"].upper(), names["other.txt"]["staged"],
                names["members.tsv"]["staged"] + ".bak", f".members.tsv.{RUN}.publish-new"]
        for name in litter + kept:
            (self.fx.tmp / name).write_text("x\n", encoding="utf-8")
        (self.fx.tmp / reconcile.step_names("report.json", RUN[::-1])["staged"]).mkdir()
        self.assertEqual(self.fx.run(archive)[0], 0)
        self.assertTrue(all((self.fx.tmp / name).exists() for name in litter + kept))
        self.assertEqual(self.fx.recover(), (0, "reconcile: removed 3 leftover files\n"))
        self.assertFalse(any((self.fx.tmp / name).exists() for name in litter))
        self.assertTrue(all((self.fx.tmp / name).exists() for name in kept))

    @CAN_PUBLISH
    @unittest.skipUnless(hasattr(os, "link"), "needs hard links")
    def test_restore_from_a_backup_that_is_the_target_itself(self) -> None:
        """Putting back a target whose backup is a second name of the same file leaves the target and drops the backup."""
        target, backup = self.fx.tmp / "members.tsv", self.fx.tmp / reconcile.step_names("members.tsv", RUN)["backup"]
        target.write_text("old members\n", encoding="utf-8")
        os.link(target, backup)
        fd = os.open(self.fx.tmp, os.O_RDONLY)
        try:
            reconcile.restore(fd, {**reconcile.step_names("members.tsv", RUN), "old": True})
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
        self.assertEqual(target.read_text(encoding="utf-8"), "old members\n")
        self.assertFalse(backup.exists())

    def test_archive_is_required_without_recover(self) -> None:
        """Leaving out --archive on a normal run is a usage error (exit 2)."""
        argv = ["--members", str(self.fx.tmp / "members.tsv"), "--out", str(self.fx.tmp / "report.json")]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            reconcile.main(argv)
        self.assertEqual(raised.exception.code, 2)

    @CAN_PUBLISH
    @unittest.skipUnless(reconcile.tree_walk.can_alarm(), "needs a POSIX interval timer in the main thread")
    def test_deadline_during_the_renames_rolls_the_pair_back(self) -> None:
        """A deadline that falls between the two renames puts the earlier pair back whole and exits 2."""
        archive = self.fx.archive({"R/a.md": SHARED})
        self.fx.old_pair()
        real = os.replace

        def slow_replace(src, dst, *args, **kwargs) -> None:
            if dst == "report.json":
                for _ in range(100):
                    time.sleep(0.01)
            real(src, dst, *args, **kwargs)

        with mock.patch.object(reconcile, "RUN_SECONDS", 0.3, create=True), \
                mock.patch.object(os, "replace", side_effect=slow_replace):
            code, _, err = self.fx.main(["--archive", str(archive), "--handoff", str(self.fx.handoff),
                                         "--members", str(self.fx.tmp / "members.tsv"),
                                         "--out", str(self.fx.tmp / "report.json")])
        self.assertEqual(code, 2)
        self.assertIn("deadline", err)
        self.assert_old_pair_restored()

    @CAN_PUBLISH
    def test_failed_folder_sync_after_the_renames_rolls_the_pair_back(self) -> None:
        """A folder sync that fails after both renames, before the plan is removed, puts the earlier pair back whole."""
        archive = self.fx.archive({"R/a.md": SHARED})
        self.fx.old_pair()
        real_replace, real_sync, state = os.replace, os.fsync, {"renamed": False, "failed": 0}

        def replace(src, dst, *args, **kwargs) -> None:
            real_replace(src, dst, *args, **kwargs)
            if dst == "report.json":
                state["renamed"] = True

        def sync(fd) -> None:
            if state["renamed"] and not state["failed"]:
                state["failed"] += 1
                raise OSError(5, "planted folder sync failure")
            real_sync(fd)

        with mock.patch.object(os, "replace", side_effect=replace), mock.patch.object(os, "fsync", side_effect=sync):
            code, _, _ = self.fx.run(archive)
        self.assertEqual((code, state["failed"]), (2, 1))
        self.assert_old_pair_restored()

    @CAN_PUBLISH
    def test_backup_links_are_synced_before_the_first_target_rename(self) -> None:
        """With an earlier pair, the folder is synced after both backup links and before a target is replaced."""
        archive = self.fx.archive({"R/a.md": SHARED})
        self.fx.old_pair()
        events = []
        with traced(events):
            self.assertEqual(self.fx.run(archive)[0], 0)
        calls = [call for call, _ in events]
        last_link = max(i for i, call in enumerate(calls) if call == "link")
        first_rename = min(i for i, (call, name) in enumerate(events)
                           if call == "replace" and name in ("members.tsv", "report.json"))
        self.assertEqual(calls.count("link"), 2)
        self.assertLess(last_link, first_rename)
        self.assertIn(("sync", ""), events[last_link + 1:first_rename])

    @CAN_PUBLISH
    def test_recover_syncs_the_folder_before_the_plan_is_removed(self) -> None:
        """--recover after a run stopped between the two target renames syncs the folder before the plan goes."""
        self.fx.old_pair()
        fd = os.open(self.fx.tmp, os.O_RDONLY | os.O_DIRECTORY)
        try:
            pair = [("members.tsv", "new members\n"), ("report.json", "new report\n")]
            steps = reconcile.stage(fd, pair, RUN, lambda: None)
            for step in steps:
                os.link(step["target"], step["backup"], src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.replace(steps[0]["staged"], steps[0]["target"], src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
        events = []
        with traced(events):
            self.assertEqual(self.fx.recover(), (0, "reconcile: put back 2 outputs\n"))
        self.assertTrue(plan_removal_synced(events), events)
        self.assertEqual(self.fx.outputs(), {"members.tsv": b"old members\n", "report.json": b"old report\n"})
        self.assertEqual(self.fx.listing(), [reconcile.LOCK, "handoff", "members.tsv", "report.json"])

    # boundary

    @CAN_PUBLISH
    def test_empty_archive(self) -> None:
        """An empty archive gives 0 members, no manifest and a header-only receipt."""
        code, report, members = self.fx.run(self.fx.archive({}))
        self.assertEqual(code, 0)
        self.assertEqual(report["archive"]["members"], 0)
        self.assertFalse(report["archive_manifest"]["present"])
        self.assertEqual(members, "name\tbytes\tsha256\n")

    @CAN_PUBLISH
    def test_same_name_different_bytes_is_name_only(self) -> None:
        """Same file name with different bytes is name-only, not exact."""
        self.fx.evidence("recovered-early/notes.md", SHARED)
        archive = self.fx.archive({"R/research/notes.md": CHANGED})
        _, report, _ = self.fx.run(archive)
        early = report["evidence"]["recovered-early"]
        self.assertEqual(early["exact"], [])
        self.assertEqual(early["name_only"][0]["archive"], ["research/notes.md"])

    @CAN_PUBLISH
    def test_flat_archive_has_no_root_and_absent_evidence(self) -> None:
        """A flat archive has no root folder and unmatched evidence is absent."""
        self.fx.evidence("interrupted-XLVIII/only-here.json", b"{}\n")
        archive = self.fx.archive({"top.md": SHARED, "dir/x.md": CHANGED})
        _, report, _ = self.fx.run(archive)
        self.assertEqual(report["archive"]["root"], "")
        self.assertEqual(report["evidence"]["interrupted-XLVIII"]["absent"],
                         ["evidence/interrupted-XLVIII/only-here.json"])

    @CAN_PUBLISH
    def test_absent_evidence_set_is_empty(self) -> None:
        """An evidence set that does not exist counts as empty, not as an error."""
        (self.fx.handoff / "evidence" / "recovered-early").rmdir()
        _, report, _ = self.fx.run(self.fx.archive({"R/a.md": SHARED}))
        self.assertEqual(report["evidence"]["recovered-early"]["files"], 0)

    @CAN_PUBLISH
    def test_one_byte_budget_covers_archive_and_all_evidence(self) -> None:
        """Archive members and every evidence set draw on one budget: each part fits alone, the sum does not."""
        archive = self.fx.archive({"R/a.md": SHARED})
        for subset in reconcile.EVIDENCE_SETS:
            self.fx.evidence(f"{subset}/a.md", SHARED)
        with mock.patch.object(reconcile, "MAX_TOTAL_BYTES", 4 * len(SHARED)):
            self.assertEqual(self.fx.run(archive)[0], 0)
        with mock.patch.object(reconcile, "MAX_TOTAL_BYTES", 4 * len(SHARED) - 1):
            self.assertEqual(self.fx.run(archive)[0], 2)


class EvidenceBoundTests(unittest.TestCase):
    """The entry bound stops the evidence listing itself, never a cut taken after a full listing."""

    @CAN_PUBLISH
    def test_evidence_over_the_bound_is_refused_not_cut(self) -> None:
        """An evidence set with one file more than the bound raises; exactly the bound is listed whole."""
        with tempfile.TemporaryDirectory() as tmp:
            handoff = pathlib.Path(tmp)
            base = handoff / "evidence" / "recent"
            base.mkdir(parents=True)
            for index in range(3):
                (base / f"{index}.md").write_bytes(b"a\n")
            with mock.patch.object(reconcile, "MAX_ENTRIES", 3):
                self.assertEqual(len(reconcile.evidence_files(handoff, "recent")[0]), 3)
            with mock.patch.object(reconcile, "MAX_ENTRIES", 2), self.assertRaises(ValueError) as caught:
                reconcile.evidence_files(handoff, "recent")
        self.assertIn("more than 2 entries", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

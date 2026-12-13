# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/tree_walk.py, the shared walk and output helpers.

Classes: positive (escaping, hidden characters, atomic writes and the mode
they keep, deadlines fire), negative (reparse points, failed writes, swapped
files, trees and files changed before the recheck, same-target names, also
through a symlinked folder, a platform without a no-follow walk) and
boundary (a caller's own timer and handler survive a deadline, the entry
bound, a stopped alarm) and durability (a timer firing while it is
stopped, staged text synced before its rename). Tests that need a successful walk are skipped,
with the reason named, where ``NO_FOLLOW_WALK`` is false; the refusal test
runs everywhere.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import pathlib
import signal
import stat
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from fs_caps import NO_SYMLINKS, SYMLINKS
from tool_loader import load_tool

walk = load_tool("tools/research_import/tree_walk.py")

HAS_TIMERS = hasattr(signal, "setitimer") and hasattr(signal, "SIGVTALRM")
WALK = unittest.skipUnless(walk.NO_FOLLOW_WALK, walk.NO_WALK_REASON)


class PositiveTests(unittest.TestCase):
    """Escaping, atomic writes and deadlines do their job."""

    def test_terminal_controls_are_escaped(self) -> None:
        """ESC, DEL, C1 controls, line and paragraph separators and bidi controls print as visible escapes."""
        cases = {
            "a\x1b[2Jb": "a\\u001b[2Jb",
            "a\x7fb": "a\\u007fb",
            "a\x85b": "a\\u0085b",
            "a\x0bb\x0cc": "a\\u000bb\\u000cc",
            "a\u2028b\u2029c": "a\\u2028b\\u2029c",
            "a\u202eb\u2066c": "a\\u202eb\\u2066c",
            "a\tb\nc\rd\\e": "a\\tb\\nc\\rd\\\\e",
        }
        for raw, want in cases.items():
            with self.subTest(raw=repr(raw)):
                self.assertEqual(walk.tsv_field(raw), want)

    def test_zero_width_bom_and_tag_characters_are_escaped(self) -> None:
        """Zero-width space and joiner, the byte-order mark and tag characters print as escapes, never hidden."""
        cases = {
            "a" + chr(0x200B) + "b": "a\\u200bb",
            "a" + chr(0x200D) + "b": "a\\u200db",
            "a" + chr(0xFEFF) + "b": "a\\ufeffb",
            "a" + chr(0xE0041) + "b": "a\\U000e0041b",
        }
        for raw, want in cases.items():
            with self.subTest(raw=repr(raw)):
                self.assertEqual(walk.tsv_field(raw), want)

    @unittest.skipUnless(os.name == "posix", "POSIX permission bits; Windows keeps only a read-only flag")
    def test_write_atomic_keeps_the_old_mode_and_honours_the_umask(self) -> None:
        """Replacing a 0644 file keeps 0644; a new file gets 0666 less the umask, not the 0600 of a temporary file."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "out.tsv")
            path.write_text("old\n", encoding="utf-8")
            path.chmod(0o644)
            walk.write_atomic(path, "new\n")
            kept = stat.S_IMODE(os.stat(path).st_mode)
            mask = os.umask(0o022)
            try:
                walk.write_atomic(pathlib.Path(tmp, "fresh.tsv"), "new\n")
            finally:
                os.umask(mask)
            fresh = stat.S_IMODE(os.stat(pathlib.Path(tmp, "fresh.tsv")).st_mode)
        self.assertEqual((kept, fresh), (0o644, 0o644))

    def test_plain_unicode_is_kept(self) -> None:
        """Letters outside ASCII are names, not controls, and stay as they are."""
        self.assertEqual(walk.tsv_field("émile/Grüße.md"), "émile/Grüße.md")

    def test_folder_count_counts_each_folder_once(self) -> None:
        """Sorted names sharing folders count each distinct folder once; no names count none."""
        names = sorted(["a/b/c.md", "a/b/d.md", "a/e.md", "f.md", "g/h/i/j.md", "g/k.md"])
        self.assertEqual(walk.folder_count(names), 5)
        self.assertEqual(walk.folder_count([]), 0)

    def test_write_atomic_replaces_whole_file(self) -> None:
        """An atomic write replaces the old content and leaves no temporary file."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "out.tsv")
            path.write_text("old\n", encoding="utf-8")
            walk.write_atomic(path, "new\r\nrow\n")
            self.assertEqual(path.read_bytes(), b"new\r\nrow\n")
            self.assertEqual(os.listdir(tmp), ["out.tsv"])

    @unittest.skipUnless(HAS_TIMERS, "deadlines need POSIX setitimer")
    def test_real_deadline_fires(self) -> None:
        """A real-time deadline interrupts a blocking wait with a named TimeoutError."""
        started = time.monotonic()
        with self.assertRaises(TimeoutError) as caught, walk.deadline(0.2, "listing", "real"):
            time.sleep(5)
        self.assertIn("listing passed the 0.2 s deadline", str(caught.exception))
        self.assertLess(time.monotonic() - started, 2)

    @unittest.skipUnless(HAS_TIMERS, "deadlines need POSIX setitimer")
    def test_cpu_deadline_fires(self) -> None:
        """A CPU-time deadline interrupts a busy loop."""
        with self.assertRaises(TimeoutError), walk.deadline(0.2, "scan", "cpu"):
            for _ in range(10**10):
                pass


class NegativeTests(unittest.TestCase):
    """Reparse points are links; a failed write keeps the old file."""

    def test_reparse_point_is_a_link(self) -> None:
        """A folder carrying the reparse-point attribute (a Windows junction) counts as a link."""
        info = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_file_attributes=0x400)
        self.assertTrue(walk.is_link(info))
        self.assertFalse(walk.is_link(SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_file_attributes=0)))
        self.assertTrue(walk.is_link(SimpleNamespace(st_mode=stat.S_IFLNK | 0o777)))

    def test_failed_atomic_write_keeps_old_file(self) -> None:
        """A failure before the final rename keeps the old content and removes the temporary file."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "out.tsv")
            path.write_text("old\n", encoding="utf-8")
            with mock.patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
                walk.write_atomic(path, "new\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "old\n")
            self.assertEqual(os.listdir(tmp), ["out.tsv"])

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_symlinked_root_is_refused(self) -> None:
        """A walk root that is a symlink is refused, never followed."""
        with tempfile.TemporaryDirectory() as tmp:
            real = pathlib.Path(tmp, "real")
            real.mkdir()
            link = pathlib.Path(tmp, "link")
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(ValueError):
                walk.entries(link, 10)

    @WALK
    def test_recheck_catches_same_size_rewrite(self) -> None:
        """A file rewritten in place at the same size, with its listing unchanged, fails the digest recheck."""
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp)
            path = tree / "a.md"
            path.write_bytes(b"clean text\n")
            pairs = walk.entries(tree, 10)
            digests = {path: (pairs[0][1], hashlib.sha256(b"clean text\n").hexdigest())}
            walk.recheck(tree, 10, walk.snapshot(pairs), digests)
            path.write_bytes(b"other text\n")
            after = walk.snapshot(walk.entries(tree, 10))
            with self.assertRaises(ValueError) as caught:
                walk.recheck(tree, 10, after, digests)
        self.assertIn("changed during the run", str(caught.exception))

    @WALK
    def test_recheck_catches_changed_listing(self) -> None:
        """A file added after the first listing fails the recheck before any file is hashed."""
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp)
            (tree / "a.md").write_bytes(b"a\n")
            before = walk.snapshot(walk.entries(tree, 10))
            (tree / "b.md").write_bytes(b"b\n")
            with self.assertRaises(ValueError):
                walk.recheck(tree, 10, before)

    @WALK
    def test_open_regular_refuses_swapped_file(self) -> None:
        """A listed file replaced by another file of equal bytes is refused below the root and by path alone."""
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp)
            path = tree / "a.md"
            path.write_bytes(b"a\n")
            listed = walk.entries(tree, 10)[0][1]
            (tree / "a.new").write_bytes(b"a\n")
            os.replace(tree / "a.new", path)
            for root in (tree, None):
                with self.subTest(root=root), self.assertRaises(ValueError) as caught:
                    walk.open_regular(path, listed, root)
                self.assertIn("changed between listing and reading", str(caught.exception))

    def test_open_regular_refuses_folder(self) -> None:
        """A folder is not a regular file, with or without a listed status."""
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as caught:
                walk.open_regular(pathlib.Path(tmp))
        self.assertIn("not a regular file", str(caught.exception))

    def test_same_target_by_case_and_by_hard_link(self) -> None:
        """Two names differing only in case, and two hard links to one file, name the same target; others do not."""
        with tempfile.TemporaryDirectory() as tmp:
            first = pathlib.Path(tmp, "out.tsv")
            first.write_text("x\n", encoding="utf-8")
            linked = pathlib.Path(tmp, "other.tsv")
            os.link(first, linked)
            self.assertTrue(walk.same_target(first, pathlib.Path(tmp, "OUT.tsv")))
            self.assertTrue(walk.same_target(first, linked))
            self.assertFalse(walk.same_target(first, pathlib.Path(tmp, "missing.tsv")))

    def test_same_target_by_unicode_form_before_outputs_exist(self) -> None:
        """Absent composed and decomposed names (in any case) name one target; the name without the accent does not."""
        with tempfile.TemporaryDirectory() as tmp:
            composed = pathlib.Path(tmp, "caf\u00e9.tsv")
            self.assertTrue(walk.same_target(composed, pathlib.Path(tmp, "cafe\u0301.tsv")))
            self.assertTrue(walk.same_target(pathlib.Path(tmp, "CAF\u00c9.tsv"), pathlib.Path(tmp, "cafe\u0301.tsv")))
            self.assertFalse(walk.same_target(composed, pathlib.Path(tmp, "cafe.tsv")))

    @unittest.skipUnless(SYMLINKS, NO_SYMLINKS)
    def test_same_target_through_a_symlinked_folder_before_outputs_exist(self) -> None:
        """Two absent outputs, one reached through a folder and one through a symlink to it, name one target."""
        with tempfile.TemporaryDirectory() as tmp:
            real = pathlib.Path(tmp, "real")
            real.mkdir()
            alias = pathlib.Path(tmp, "alias")
            alias.symlink_to(real, target_is_directory=True)
            self.assertTrue(walk.same_target(real / "out.tsv", alias / "out.tsv"))
            self.assertFalse(walk.same_target(real / "out.tsv", alias / "report.json"))

    def test_walk_without_no_follow_support_is_refused(self) -> None:
        """Where no descriptor-relative no-follow walk exists, listing refuses instead of walking by path name."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(walk, "NO_FOLLOW_WALK", False, create=True):
            with self.assertRaises(ValueError) as caught:
                walk.entries(pathlib.Path(tmp), 10)
        self.assertIn("refused on this platform", str(caught.exception))


class BoundaryTests(unittest.TestCase):
    """A caller's own timers and handlers survive a deadline."""

    @unittest.skipUnless(HAS_TIMERS, "deadlines need POSIX setitimer")
    def test_prior_timers_and_handlers_survive(self) -> None:
        """A timer the caller set before the deadline keeps running with its handler afterwards."""

        def keep(*_args) -> None:
            return None

        saved = {sig: signal.signal(sig, keep) for sig in (signal.SIGALRM, signal.SIGVTALRM)}
        try:
            signal.setitimer(signal.ITIMER_REAL, 100)
            signal.setitimer(signal.ITIMER_VIRTUAL, 100)
            with walk.deadline(5, "scan", "real"):
                pass
            with walk.deadline(5, "scan", "cpu"):
                pass
            real_left = signal.getitimer(signal.ITIMER_REAL)[0]
            cpu_left = signal.getitimer(signal.ITIMER_VIRTUAL)[0]
            handlers = (signal.getsignal(signal.SIGALRM), signal.getsignal(signal.SIGVTALRM))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.setitimer(signal.ITIMER_VIRTUAL, 0)
            for sig, handler in saved.items():
                signal.signal(sig, handler)
        self.assertGreater(real_left, 90)
        self.assertGreater(cpu_left, 90)
        self.assertEqual(handlers, (keep, keep))

    @WALK
    def test_entries_stop_at_bound(self) -> None:
        """A tree with more entries than the bound raises instead of listing past it; exactly the bound passes."""
        with tempfile.TemporaryDirectory() as tmp:
            for index in range(3):
                pathlib.Path(tmp, f"{index}.md").write_text("a\n", encoding="utf-8")
            self.assertEqual(len(walk.entries(pathlib.Path(tmp), 3)), 3)
            with self.assertRaises(ValueError) as caught:
                walk.entries(pathlib.Path(tmp), 2)
        self.assertIn("more than 2 entries", str(caught.exception))

    @unittest.skipUnless(HAS_TIMERS, "deadlines need POSIX setitimer")
    def test_stop_alarm_lets_the_block_finish(self) -> None:
        """After stop_alarm the rest of a real-time deadline block runs past the deadline without a TimeoutError."""
        with walk.deadline(0.2, "publish", "real"):
            walk.stop_alarm()
            left = signal.getitimer(signal.ITIMER_REAL)[0]
            time.sleep(0.4)
        self.assertEqual(left, 0)

    @WALK
    def test_entries_carry_listed_identity(self) -> None:
        """Each listed entry carries the status seen at listing time, so later reads can check identity."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_text("a\n", encoding="utf-8")
            pairs = walk.entries(pathlib.Path(tmp), 10)
            self.assertEqual([p.name for p, _ in pairs], ["a.md"])
            self.assertEqual(pairs[0][1].st_ino, os.lstat(pathlib.Path(tmp, "a.md")).st_ino)


class DurabilityTests(unittest.TestCase):
    """A deadline that fires while it is stopped restores the caller; staged text is synced before its rename."""

    @unittest.skipUnless(HAS_TIMERS, "deadlines need POSIX setitimer")
    def test_timer_firing_while_stopped_restores_the_caller(self) -> None:
        """A deadline whose timer fires as it is being stopped still gives back the caller's handler and timer."""

        def caller(*_args) -> None:
            return None

        real, fired = signal.setitimer, []

        def fire_on_stop(which, seconds, interval=0.0):
            found = real(which, seconds, interval)
            if which == signal.ITIMER_REAL and seconds == 0 and not fired:
                fired.append(which)
                raise TimeoutError("fired while being stopped")
            return found

        previous = signal.signal(signal.SIGALRM, caller)
        try:
            real(signal.ITIMER_REAL, 100)
            with (mock.patch.object(signal, "setitimer", fire_on_stop), self.assertRaises(TimeoutError),
                  walk.deadline(5, "the probe", "real")):
                pass
            handler, left = signal.getsignal(signal.SIGALRM), signal.getitimer(signal.ITIMER_REAL)[0]
        finally:
            real(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        self.assertEqual(len(fired), 1)
        self.assertIs(handler, caller)
        self.assertGreater(left, 90)

    def test_staged_text_is_synced_before_its_rename(self) -> None:
        """``write_atomic`` and ``write_at`` sync the staged file before the rename that publishes it."""
        real_sync, real_replace = os.fsync, os.replace

        def by_path(path: pathlib.Path) -> None:
            walk.write_atomic(path, "text\n")

        def by_folder(path: pathlib.Path) -> None:
            fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                walk.write_at(fd, path.name, "text\n")
            finally:
                with contextlib.suppress(OSError):
                    os.close(fd)

        def recorder(events: list) -> tuple:
            def sync(fd) -> None:
                events.append("fsync")
                real_sync(fd)

            def replace(*args, **named) -> None:
                events.append("replace")
                real_replace(*args, **named)

            return sync, replace

        for write in (by_path, by_folder):
            events = []
            sync, replace = recorder(events)
            with self.subTest(write=write.__name__), tempfile.TemporaryDirectory() as tmp:
                path = pathlib.Path(tmp, "out.txt")
                with mock.patch.object(os, "fsync", sync), mock.patch.object(os, "replace", replace):
                    write(path)
                self.assertEqual(path.read_text(encoding="utf-8"), "text\n")
                self.assertEqual(events.count("replace"), 1)
                self.assertIn("fsync", events[:events.index("replace")])


if __name__ == "__main__":
    unittest.main()

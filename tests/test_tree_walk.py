# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/tree_walk.py, the shared walk and output helpers.

Classes: positive (escaping, atomic writes, deadlines fire), negative
(reparse points, failed writes) and boundary (a caller's own timer and
handler survive a deadline).
"""

from __future__ import annotations

import os
import pathlib
import signal
import stat
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tool_loader import load_tool

walk = load_tool("tools/research_import/tree_walk.py")

HAS_TIMERS = hasattr(signal, "setitimer") and hasattr(signal, "SIGVTALRM")


class PositiveTests(unittest.TestCase):
    """Escaping, atomic writes and deadlines do their job."""

    def test_terminal_controls_are_escaped(self) -> None:
        """ESC, DEL, C1 controls, line and paragraph separators and bidi controls print as visible escapes."""
        cases = {
            "a\x1b[2Jb": "a\\u001b[2Jb",
            "a\x7fb": "a\\u007fb",
            "a\x85b": "a\\u0085b",
            "a\x0bb\x0cc": "a\\u000bb\\u000cc",
            "a b c": "a\\u2028b\\u2029c",
            "a‮b⁦c": "a\\u202eb\\u2066c",
            "a\tb\nc\rd\\e": "a\\tb\\nc\\rd\\\\e",
        }
        for raw, want in cases.items():
            with self.subTest(raw=repr(raw)):
                self.assertEqual(walk.tsv_field(raw), want)

    def test_plain_unicode_is_kept(self) -> None:
        """Letters outside ASCII are names, not controls, and stay as they are."""
        self.assertEqual(walk.tsv_field("émile/Grüße.md"), "émile/Grüße.md")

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

    def test_symlinked_root_is_refused(self) -> None:
        """A walk root that is a symlink is refused, never followed."""
        with tempfile.TemporaryDirectory() as tmp:
            real = pathlib.Path(tmp, "real")
            real.mkdir()
            link = pathlib.Path(tmp, "link")
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(ValueError):
                walk.entries(link, 10)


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

    def test_entries_carry_listed_identity(self) -> None:
        """Each listed entry carries the status seen at listing time, so later reads can check identity."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_text("a\n", encoding="utf-8")
            pairs = walk.entries(pathlib.Path(tmp), 10)
            self.assertEqual([p.name for p, _ in pairs], ["a.md"])
            self.assertEqual(pairs[0][1].st_ino, os.lstat(pathlib.Path(tmp, "a.md")).st_ino)


if __name__ == "__main__":
    unittest.main()

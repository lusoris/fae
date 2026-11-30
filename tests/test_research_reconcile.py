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
import pathlib
import tempfile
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

    def run(self, archive: pathlib.Path) -> tuple:
        """Run main() and return (exit code, report or None, members text or None)."""
        out, members = self.tmp / "report.json", self.tmp / "members.tsv"
        argv = ["--archive", str(archive), "--handoff", str(self.handoff),
                "--members", str(members), "--out", str(out)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = reconcile.main(argv)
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


if __name__ == "__main__":
    unittest.main()

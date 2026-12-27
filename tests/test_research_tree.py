# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Byte-pin the published research tree to its import receipt.

``research/v0.48`` must equal, file for file, the size and sha256 rows of
``docs/research/v048-members.tsv`` (checked by
``tools/research_import/check_tree.py``). Members ending in ``.py`` may
still be absent; any present member must match. This is the second barrier
behind the HISS-12 exception for ``research/v0.48/manifest.json`` in
``.standards.yaml``: an edit to that file, such as an added key, fails
here whatever the secrets gate excuses. Classes: positive (the real tree
matches), negative (a copy with one changed manifest byte fails) and
boundary (the excused file is a receipt row; only ``.py`` rows are pending).
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

from tool_loader import ROOT, load_tool

check = load_tool("tools/research_import/check_tree.py")

RECEIPT = ROOT / "docs" / "research" / "v048-members.tsv"
TREE = ROOT / "research" / "v0.48"
PREFIX = "FAE-research-v0.48/"
PENDING = ".py"
EXCUSED = "manifest.json"
TOOL = ROOT / "tools" / "research_import" / "check_tree.py"
CHECK_SECONDS = 120


def run_check(tree: pathlib.Path) -> tuple:
    """Run the check_tree command on ``tree`` against the receipt; return (exit code, summary, listed rows)."""
    args = [sys.executable, "-I", "-B", str(TOOL), "--members", str(RECEIPT), "--tree", str(tree),
            "--prefix", PREFIX, "--pending", PENDING]
    done = subprocess.run(args, capture_output=True, text=True, timeout=CHECK_SECONDS, check=False)
    rows = done.stdout.splitlines()
    return done.returncode, (json.loads(rows[0]) if rows else {}), rows[1:]


class PositiveTests(unittest.TestCase):
    """The published tree equals its receipt."""

    def test_published_tree_matches_receipt(self) -> None:
        """Exit 0 with nothing missing, differing, extra or symlinked."""
        code, summary, listed = run_check(TREE)
        self.assertEqual(code, 0, listed)
        for key in ("missing", "differs", "extra", "symlinks"):
            self.assertEqual(summary[key], 0, key)
        self.assertEqual(summary["matched"] + summary["pending"], summary["members"])


class NegativeTests(unittest.TestCase):
    """A changed byte in the excused manifest fails the check."""

    def test_one_changed_manifest_byte_fails(self) -> None:
        """A copy of the tree with the manifest's first byte flipped exits 1 naming it."""
        with tempfile.TemporaryDirectory() as tmp:
            copy = pathlib.Path(tmp) / "tree"
            shutil.copytree(TREE, copy, symlinks=True)
            target = copy / EXCUSED
            raw = bytearray(target.read_bytes())
            raw[0] ^= 0x01
            target.write_bytes(bytes(raw))
            code, summary, listed = run_check(copy)
        self.assertEqual(code, 1)
        self.assertEqual(summary["differs"], 1)
        self.assertIn(f"differs\t{EXCUSED}", listed)


class BoundaryTests(unittest.TestCase):
    """The receipt pins the excused file and leaves only .py rows open."""

    def setUp(self) -> None:
        """Read the receipt rows below the prefix."""
        self.members, _pin = check.read_members(RECEIPT, PREFIX)

    def test_excused_manifest_is_a_receipt_row(self) -> None:
        """The HISS-12 excused file has a size and sha256 row."""
        self.assertIn(EXCUSED, self.members)

    def test_only_py_rows_may_be_absent(self) -> None:
        """Every receipt row not present in the tree ends in .py."""
        absent = sorted(rel for rel in self.members if not (TREE / rel).is_file())
        self.assertEqual([rel for rel in absent if not rel.endswith(PENDING)], [])


if __name__ == "__main__":
    unittest.main()

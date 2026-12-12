# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""File-system probes and helpers shared by the research tool tests.

A test that builds a symlink is skipped, with the reason named, where this
host cannot create one (Windows without developer mode or the symlink
privilege, some FAT and network file systems), instead of failing with an
error that says nothing about the tool under test.

``snapshot_without_ctime`` stands in for ``tree_walk.snapshot`` in tests that
rewrite a file and put its mtime back: a test cannot put the change time back,
so leaving it out shows that the content recheck, not the metadata snapshot,
catches the rewrite.
"""

from __future__ import annotations

import os
import pathlib
import tempfile

NO_SYMLINKS = "symlink creation is unavailable here"


def can_symlink() -> bool:
    """Return True when a symlink can be created in a fresh temporary folder on this host."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink("target", pathlib.Path(tmp, "link"))
        except (OSError, NotImplementedError):
            return False
    return True


SYMLINKS = can_symlink()


def snapshot_without_ctime(pairs) -> frozenset:
    """Return ``tree_walk.snapshot``'s identity set for ``(path, stat)`` pairs, leaving out the change time."""
    return frozenset((str(p), i.st_mode, i.st_dev, i.st_ino, i.st_size, i.st_mtime_ns) for p, i in pairs)

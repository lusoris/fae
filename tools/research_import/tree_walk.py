# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Bounded tree listing, no-follow file reads and the TSV field escape shared by check_tree.py and content_scan.py.

``entries`` walks with an explicit folder stack (no recursion, no
``os.walk``), counts each entry as ``os.scandir`` yields it and raises as
soon as the count passes the bound, so a single wide folder is never listed
in full first. It refuses a root that is a symlink or not a folder, never
descends into a symlinked folder, and raises the ``OSError`` of a folder it
cannot read instead of skipping it.

``open_regular`` opens a listed path without following a final symlink
(``O_NOFOLLOW`` where the platform has it) and checks on the open handle
that it is the same regular file the path named just before, so a path
swapped for a symlink, folder or pipe after listing is refused, never read
through. Results describe each file as it was when it was opened.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import stat

CHUNK = 1024 * 1024
OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
              | getattr(os, "O_BINARY", 0))
ESCAPES = str.maketrans({"\\": "\\\\", "\t": "\\t", "\r": "\\r", "\n": "\\n"})


def check_root(tree: pathlib.Path) -> None:
    """Raise ValueError unless ``tree`` is a real folder; a symlinked root is refused."""
    if tree.is_symlink() or not tree.is_dir():
        raise ValueError(f"{tree}: not a directory (a symlinked root is refused)")


def entries(tree: pathlib.Path, limit: int) -> list:
    """Return every path below ``tree`` sorted; ValueError past ``limit``, OSError on a read error."""
    check_root(tree)
    found, stack = [], [tree]
    for _ in range(limit + 2):
        if not stack:
            return sorted(found)
        with os.scandir(stack.pop()) as listing:
            for item in listing:
                found.append(pathlib.Path(item.path))
                if len(found) > limit:
                    raise ValueError(f"{tree}: more than {limit} entries")
                if item.is_dir(follow_symlinks=False):
                    stack.append(found[-1])
    raise ValueError(f"{tree}: more than {limit} entries")


def open_regular(path: pathlib.Path) -> tuple:
    """Return (binary handle, stat) of the regular file at ``path``; ValueError or OSError otherwise.

    The path must name a regular file (not followed if it is a symlink), and
    the opened handle must be that same file (device and inode compared), so
    a swap between listing and reading is caught even without ``O_NOFOLLOW``.
    """
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"{path}: not a regular file")
    handle = os.fdopen(os.open(path, OPEN_FLAGS), "rb")
    info = os.fstat(handle.fileno())
    if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (before.st_dev, before.st_ino):
        handle.close()
        raise ValueError(f"{path}: changed between listing and reading")
    return handle, info


def read_regular(path: pathlib.Path, limit: int) -> bytes:
    """Return the bytes of the regular file at ``path``; ValueError past ``limit`` bytes."""
    handle, _ = open_regular(path)
    with handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path}: over {limit} bytes")
    return data


def handle_digest(handle, limit: int) -> tuple:
    """Return (bytes read, sha256 hex) of an open binary handle, reading at most ``limit`` + 1 bytes."""
    digest, size = hashlib.sha256(), 0
    for _ in range(limit // CHUNK + 2):
        block = handle.read(min(CHUNK, limit + 1 - size))
        if not block:
            break
        size += len(block)
        digest.update(block)
    return size, digest.hexdigest()


def tsv_field(text: str) -> str:
    """Escape backslash, tab, CR and LF so ``text`` stays one TSV field on one line."""
    return text.translate(ESCAPES)

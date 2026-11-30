# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Bounded, sorted tree listing shared by check_tree.py and content_scan.py.

``entries`` walks top-down without following symlinked folders, stops as
soon as the entry count passes the bound (before any sort), and raises the
``OSError`` of a folder it cannot read instead of skipping it, so callers
can report an incomplete tree as a read error.
"""

from __future__ import annotations

import os
import pathlib


def raise_error(exc: OSError) -> None:
    """Re-raise a folder read error from ``os.walk``."""
    raise exc


def entries(tree: pathlib.Path, limit: int) -> list:
    """Return every path below ``tree`` sorted; ValueError past ``limit``, OSError on a read error."""
    found = []
    for root, dirs, files in os.walk(tree, onerror=raise_error, followlinks=False):
        for name in dirs + files:
            found.append(pathlib.Path(root, name))
            if len(found) > limit:
                raise ValueError(f"{tree}: more than {limit} entries")
    return sorted(found)

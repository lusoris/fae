# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Test helper: an ``os.scandir`` stand-in that records every entry a walk consumes.

Tests patch ``os.scandir`` with ``counting_scandir(seen)`` to prove that a
bounded walk stops reading inside one wide folder instead of listing it in
full first.
"""

from __future__ import annotations

import os


class CountingListing:
    """Wrap one scandir iterator and append each yielded entry name to ``seen``."""

    def __init__(self, inner, seen: list) -> None:
        """Keep the real iterator and the shared record list."""
        self.inner, self.seen = inner, seen

    def __enter__(self) -> CountingListing:
        """Support ``with os.scandir(...)``."""
        return self

    def __exit__(self, *exc) -> None:
        """Close the real iterator."""
        self.inner.close()

    def __iter__(self) -> CountingListing:
        """Iterate over the wrapped entries."""
        return self

    def __next__(self) -> os.DirEntry:
        """Return the next real entry and record its name."""
        entry = next(self.inner)
        self.seen.append(entry.name)
        return entry

    def close(self) -> None:
        """Close the real iterator."""
        self.inner.close()


def counting_scandir(seen: list):
    """Return an ``os.scandir`` replacement that records consumed entries in ``seen``."""
    real = os.scandir

    def scandir(path="."):
        return CountingListing(real(path), seen)

    return scandir

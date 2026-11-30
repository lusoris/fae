# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Test helper: an ``os.scandir`` stand-in that records every entry a walk consumes.

Tests patch ``os.scandir`` with ``counting_scandir(seen)`` to prove that a
bounded walk stops reading inside one wide folder instead of listing it in
full first, and with ``hooked_scandir(hook)`` to swap part of the tree
while a walk is under way, and with ``blocking_scandir()`` to hold a
listing past a run deadline.
"""

from __future__ import annotations

import os
import time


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


class HookedListing(CountingListing):
    """A counting listing that runs ``on_exit`` once the walk closes it."""

    def __init__(self, inner, seen: list, on_exit) -> None:
        """Keep the real iterator, the record list and the hook."""
        super().__init__(inner, seen)
        self.on_exit = on_exit

    def __exit__(self, *exc) -> None:
        """Close the real iterator, then run the hook."""
        self.inner.close()
        self.on_exit()


def counting_scandir(seen: list):
    """Return an ``os.scandir`` replacement that records consumed entries in ``seen``."""
    real = os.scandir

    def scandir(path="."):
        return CountingListing(real(path), seen)

    return scandir


def hooked_scandir(on_exit, at: int = 1):
    """Return an ``os.scandir`` replacement whose listing number ``at`` runs ``on_exit`` when it closes.

    Tests use it to change the tree while a walk is under way: with
    ``at=1`` after the root folder is listed and before any queued
    subfolder is opened; with the number of folders, after the whole
    listing and before any file is read.
    """
    real, calls = os.scandir, []

    def scandir(path="."):
        calls.append(path)
        if len(calls) == at:
            return HookedListing(real(path), [], on_exit)
        return real(path)

    return scandir


def blocking_scandir(seconds: float = 5.0):
    """Return an ``os.scandir`` replacement that sleeps ``seconds`` before listing, to prove a run deadline fires."""
    real = os.scandir

    def scandir(path="."):
        time.sleep(seconds)
        return real(path)

    return scandir

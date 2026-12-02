# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read tools/ge_mcp/pin.json and check a checkout against it.

The pin lists every tracked file of the reviewed upstream commit with its
size and sha256. ``verify_tree`` refuses a checkout whose bytes differ from
the reviewed ones, or that holds any entry the pin does not explain (stale
``__pycache__``, a planted module, a symlink), so the launcher never imports
code nobody reviewed.
Stdlib only: the launcher loads this module before its venv packages.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

CHUNK = 1024 * 1024
MAX_ENTRIES = 100_000
MAX_NAMES = 10


class PinError(Exception):
    """The pin file is unreadable or a checkout differs from it."""


def sha256_file(path: Path) -> str:
    """Return the hex sha256 of the file at ``path``, read in 1 MiB chunks."""
    digest = hashlib.sha256()
    size = path.stat().st_size
    with path.open("rb") as handle:
        for _ in range(size // CHUNK + 2):
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def load_pin(path: Path) -> dict:
    """Load the pin JSON at ``path``; refuse a missing, invalid or empty file list."""
    try:
        pin = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PinError(f"cannot read pin {path.name}: {exc}") from exc
    if not isinstance(pin, dict):
        raise PinError(f"pin {path.name} is not a JSON object")
    files = pin.get("files")
    if not isinstance(files, dict) or not files:
        raise PinError(f"pin {path.name} lists no files")
    return pin


def _check_file(checkout: Path, rel: str, want: dict) -> str:
    """Return the sha256 of one pinned file after checking type and size; wrap read OSErrors."""
    path = checkout / rel
    try:
        if not path.is_file() or path.is_symlink():
            raise PinError(f"{rel}: missing or not a regular file")
        size = path.stat().st_size
        if size != want.get("size"):
            raise PinError(f"{rel}: size {size} != pinned {want.get('size')}")
        got = sha256_file(path)
    except OSError as exc:
        raise PinError(f"{rel}: cannot read: {exc.strerror or type(exc).__name__}") from exc
    if got != want.get("sha256"):
        raise PinError(f"{rel}: sha256 {got} != pinned {want.get('sha256')}")
    return got


def _explained(pin: dict) -> set[str]:
    """Return every pinned file plus every folder that holds one, as posix paths."""
    names = set(pin["files"])
    for rel in pin["files"]:
        parts = rel.split("/")
        names.update("/".join(parts[:depth]) for depth in range(1, len(parts)))
    return names


def extra_entries(checkout: Path, pin: dict) -> list[str]:
    """Return sorted paths under ``checkout`` the pin does not explain; symlinks always count.

    The top-level ``.git`` is skipped. An unpinned file can shadow a pinned
    one at import (a ``core/`` package beats ``core.py``; a top-level
    ``asyncio.py`` beats the stdlib while the checkout leads ``sys.path``),
    so hashing the pinned files alone is not enough.
    """
    explained = _explained(pin)
    found: list[str] = []
    seen = 0

    def refuse(exc: OSError) -> None:
        """Refuse a folder os.walk cannot list; by default it skips it and hides its children."""
        where = os.path.relpath(exc.filename, checkout) if exc.filename else "?"
        raise PinError(f"cannot list {Path(where).as_posix()}: {exc.strerror}")

    for top, dirs, files in os.walk(checkout, onerror=refuse):
        base = Path(top).relative_to(checkout)
        if base == Path("."):
            dirs[:] = [name for name in dirs if name != ".git"]
            files = [name for name in files if name != ".git"]
        for name in [*dirs, *files]:
            seen += 1
            if seen > MAX_ENTRIES:
                raise PinError(f"checkout holds more than {MAX_ENTRIES} entries")
            rel = (base / name).as_posix()
            if rel not in explained or (Path(top) / name).is_symlink():
                found.append(rel)
    return sorted(found)


def verify_tree(checkout: Path, pin: dict) -> None:
    """Refuse ``checkout`` unless every pinned file and the licence hash match and nothing else is there."""
    hashes = {}
    for rel, want in sorted(pin["files"].items()):
        if not isinstance(want, dict):
            raise PinError(f"{rel}: pin entry is not an object")
        hashes[rel] = _check_file(checkout, rel, want)
    licence = pin.get("license")
    if not isinstance(licence, dict):
        raise PinError("pin has no license object")
    rel = licence.get("file")
    if rel not in hashes:
        raise PinError(f"license file {rel!r} is not a pinned file")
    if licence.get("sha256") != hashes[rel]:
        raise PinError(f"{rel}: license.sha256 differs from the file hash")
    extra = extra_entries(checkout, pin)
    if extra:
        shown = ", ".join(extra[:MAX_NAMES]) + (" ..." if len(extra) > MAX_NAMES else "")
        raise PinError(f"checkout holds {len(extra)} unpinned entries: {shown}")

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check a published research tree against an import member receipt.

The receipt is the TSV that ``reconcile.py`` writes (``name``, ``bytes``,
``sha256`` per archive member). Each receipt row maps to ``<tree>/<name
without --prefix>``. The check fails (exit 1) when a file is missing,
differs in size or sha256, is not in the receipt, or is a symlink. Members
whose suffix is passed with ``--pending`` (a dot and letters or digits,
such as ``.py``) may be absent: they are counted as pending, not as
present. A pending member that is present must still match. A receipt name
below the prefix must be a plain relative path (no root, backslash, colon,
control break, empty, ``.`` or ``..`` part); a symlinked ``--tree`` root is
refused. Each file is hashed from one handle opened without following a
symlink, so a file swapped after listing is a read error. Printed paths
escape backslash, tab, CR and LF. Nothing in the tree is imported or
executed.

Usage:
    python3 -I tools/research_import/check_tree.py --members <receipt.tsv>
        --tree <dir> --prefix <archive root folder/> [--pending .py ...]
Exit: 0 match, 1 mismatch, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from pathlib import PurePosixPath

HERE = pathlib.Path(__file__).resolve().parent
MAX_ROWS = 20_000
MAX_LISTED = 20
PENDING_SUFFIX = re.compile(r"\.[A-Za-z0-9]+")


def load_siblings() -> tuple:
    """Import the sibling reconcile.py and tree_walk.py from this tracked folder (reused, not copied)."""
    sys.path.insert(0, str(HERE))
    try:
        import reconcile  # noqa: PLC0415  (path set above)
        import tree_walk  # noqa: PLC0415  (path set above)
    finally:
        sys.path.pop(0)
    return reconcile, tree_walk


reconcile, tree_walk = load_siblings()


def read_members(path: pathlib.Path, prefix: str) -> dict:
    """Return {path below prefix: (bytes, sha256)} from a receipt TSV.

    Rows split on the ``\\n`` the writer emits only, so a member name that
    holds another line-break character stays one row; a repeated name or a
    name that is not a plain relative path below the prefix fails.
    """
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != reconcile.RECEIPT_HEADER:
        raise ValueError(f"{path}: header is not {reconcile.RECEIPT_HEADER!r}")
    if len(lines) - 1 > MAX_ROWS:
        raise ValueError(f"{path}: more than {MAX_ROWS} rows")
    members = {}
    for number, line in enumerate(lines[1:], 2):
        name, size, digest = (line.split("\t") + ["", ""])[:3]
        rel = name[len(prefix):]
        if not name.startswith(prefix) or not reconcile.plain_rel(rel) or not size.isdigit() or len(digest) != 64:
            raise ValueError(f"{path}:{number}: bad row or name outside prefix {prefix!r}")
        if rel in members:
            raise ValueError(f"{path}:{number}: duplicate name {name!r}")
        members[rel] = (int(size), digest)
    return members


def list_tree(tree: pathlib.Path) -> tuple:
    """Return (regular files, symlinks) under ``tree`` as relative POSIX paths."""
    files, links = set(), []
    for path in tree_walk.entries(tree, MAX_ROWS):
        rel = path.relative_to(tree).as_posix()
        if path.is_symlink():
            links.append(rel)
        elif path.is_file():
            files.add(rel)
    return files, links


def matches(path: pathlib.Path, size: int, digest: str) -> bool:
    """Return True when the regular file at ``path``, read from one no-follow handle, has ``size`` bytes and ``digest``."""
    handle, info = tree_walk.open_regular(path)
    with handle:
        return info.st_size == size and tree_walk.handle_digest(handle, size) == (size, digest)


def compare(members: dict, tree: pathlib.Path, pending: tuple) -> dict:
    """Compare receipt rows with the tree; return counts and offending paths."""
    files, links = list_tree(tree)
    result = {"members": len(members), "matched": 0, "pending": [], "missing": [],
              "differs": [], "extra": sorted(files - members.keys()), "symlinks": links}
    for rel, (size, digest) in sorted(members.items()):
        path = tree / rel
        if rel not in files:
            key = "pending" if PurePosixPath(rel).suffix in pending and rel not in links else "missing"
            result[key].append(rel)
        elif matches(path, size, digest):
            result["matched"] += 1
        else:
            result["differs"].append(rel)
    return result


def failed(result: dict) -> bool:
    """Return True when any missing, differing, extra or symlinked path was found."""
    return any(result[key] for key in ("missing", "differs", "extra", "symlinks"))


def main(argv: list | None = None) -> int:
    """Run the check; print a JSON summary; return 0 match, 1 mismatch, 2 error."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--members", required=True, type=pathlib.Path)
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--pending", action="append", default=[], metavar="SUFFIX")
    args = parser.parse_args(argv)
    try:
        bad = [suffix for suffix in args.pending if not PENDING_SUFFIX.fullmatch(suffix)]
        if bad:
            raise ValueError(f"--pending wants a dot and letters or digits, got {bad!r}")
        tree_walk.check_root(args.tree)
        result = compare(read_members(args.members, args.prefix), args.tree, tuple(args.pending))
    except (OSError, ValueError) as exc:
        print(f"check_tree: {exc}", file=sys.stderr)
        return 2
    summary = {key: (len(value) if isinstance(value, list) else value) for key, value in result.items()}
    print(json.dumps(summary, sort_keys=True))
    for key in ("missing", "differs", "extra", "symlinks"):
        for rel in result[key][:MAX_LISTED]:
            print(f"{key}\t{tree_walk.tsv_field(rel)}")
    return 1 if failed(result) else 0


if __name__ == "__main__":
    sys.exit(main())

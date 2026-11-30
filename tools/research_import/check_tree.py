#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check a published research tree against an import member receipt.

The receipt is the TSV that ``reconcile.py`` writes (``name``, ``bytes``,
``sha256`` per archive member, LF line ends). Each receipt row maps to
``<tree>/<name without --prefix>``. The check fails (exit 1) when a file
is missing, differs in size or sha256, is not in the receipt, is a
symlink or junction, or is a pipe, socket or other special file; a folder
or any other non-regular entry where a member file belongs differs.
Members whose suffix is passed with ``--pending`` (a dot and letters or
digits, such as ``.py``) may be absent: they are counted as pending, not
as present. A pending member that is present must still match.

The receipt is read up to ``MAX_RECEIPT_BYTES``; every row must be exactly
``name<TAB>bytes<TAB>sha256`` with a decimal size and 64 lowercase hex
digits, so a fourth field, a CR line end or a short digest is an error
(exit 2), pending or not. A receipt name below the prefix must be a plain
relative path (no root, backslash, colon, control break, empty, ``.`` or
``..`` part); a symlinked ``--tree`` root is refused. Each file is hashed
from one handle opened without following a symlink and checked to be the
very file (device and inode) that was listed, so a file or folder swapped
after listing is a read error. The tree is listed again after hashing and
any change fails the run (exit 2). The whole run has a ``RUN_SECONDS``
wall-clock deadline where POSIX ``setitimer`` is available. Printed paths
escape backslash, tab, CR, LF and every other control. Nothing in the tree
is imported or executed.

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
import stat
import sys
from pathlib import PurePosixPath

HERE = pathlib.Path(__file__).resolve().parent
MAX_ROWS = 20_000
MAX_RECEIPT_BYTES = 8 * 1024 * 1024
MAX_LISTED = 20
RUN_SECONDS = 600.0
PENDING_SUFFIX = re.compile(r"\.[A-Za-z0-9]+")
ROW = re.compile(r"([^\t]*)\t([0-9]{1,20})\t([0-9a-f]{64})")
FINDINGS = ("missing", "differs", "extra", "symlinks", "special")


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
    """Return {path below prefix: (bytes, sha256)} from a receipt TSV of at most MAX_RECEIPT_BYTES.

    Rows split on the ``\\n`` the writer emits only, so a member name that
    holds another line-break character stays one row; a malformed row, a
    repeated name or a name that is not a plain relative path below the
    prefix fails.
    """
    lines = tree_walk.read_regular(path, MAX_RECEIPT_BYTES).decode("utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != reconcile.RECEIPT_HEADER:
        raise ValueError(f"{path}: header is not {reconcile.RECEIPT_HEADER!r}")
    if len(lines) - 1 > MAX_ROWS:
        raise ValueError(f"{path}: more than {MAX_ROWS} rows")
    members = {}
    for number, line in enumerate(lines[1:], 2):
        row = ROW.fullmatch(line)
        name = row.group(1) if row else ""
        rel = name[len(prefix):]
        if not row or not name.startswith(prefix) or not reconcile.plain_rel(rel):
            raise ValueError(f"{path}:{number}: bad row or name outside prefix {prefix!r}")
        if rel in members:
            raise ValueError(f"{path}:{number}: duplicate name {name!r}")
        members[rel] = (int(row.group(2)), row.group(3))
    return members


def list_tree(tree: pathlib.Path, pairs: list | None = None) -> dict:
    """Sort the listing of ``tree`` into regular files (with status), folders, symlinks and special entries."""
    listing = {"files": {}, "dirs": set(), "symlinks": [], "special": []}
    for path, info in (tree_walk.entries(tree, MAX_ROWS) if pairs is None else pairs):
        rel = path.relative_to(tree).as_posix()
        if tree_walk.is_link(info):
            listing["symlinks"].append(rel)
        elif stat.S_ISDIR(info.st_mode):
            listing["dirs"].add(rel)
        elif stat.S_ISREG(info.st_mode):
            listing["files"][rel] = info
        else:
            listing["special"].append(rel)
    return listing


def matches(path: pathlib.Path, size: int, digest: str, listed) -> bool:
    """Return True when the listed regular file at ``path``, read from one checked handle, has ``size`` and ``digest``."""
    handle, info = tree_walk.open_regular(path, listed)
    with handle:
        return info.st_size == size and tree_walk.handle_digest(handle, size) == (size, digest)


def compare(members: dict, tree: pathlib.Path, pending: tuple, listing: dict) -> dict:
    """Compare receipt rows with a sorted listing; return counts and offending paths."""
    files = listing["files"]
    present = files.keys() | listing["dirs"] | set(listing["symlinks"]) | set(listing["special"])
    result = {"members": len(members), "matched": 0, "pending": [], "missing": [], "differs": [],
              "extra": sorted(files.keys() - members.keys()), "symlinks": sorted(listing["symlinks"]),
              "special": sorted(listing["special"])}
    for rel, (size, digest) in sorted(members.items()):
        if rel not in present:
            result["pending" if PurePosixPath(rel).suffix in pending else "missing"].append(rel)
        elif rel in files and matches(tree / rel, size, digest, files[rel]):
            result["matched"] += 1
        else:
            result["differs"].append(rel)
    return result


def run(args: argparse.Namespace) -> dict:
    """Read the receipt, list and compare the tree, then re-list it to prove it held still."""
    bad = [suffix for suffix in args.pending if not PENDING_SUFFIX.fullmatch(suffix)]
    if bad:
        raise ValueError(f"--pending wants a dot and letters or digits, got {bad!r}")
    members = read_members(args.members, args.prefix)
    pairs = tree_walk.entries(args.tree, MAX_ROWS)
    result = compare(members, args.tree, tuple(args.pending), list_tree(args.tree, pairs))
    tree_walk.recheck(args.tree, MAX_ROWS, tree_walk.snapshot(pairs))
    return result


def main(argv: list | None = None) -> int:
    """Run the check; print a JSON summary; return 0 match, 1 mismatch, 2 error."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--members", required=True, type=pathlib.Path)
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--pending", action="append", default=[], metavar="SUFFIX")
    args = parser.parse_args(argv)
    try:
        with tree_walk.deadline(RUN_SECONDS, "the check run", "real"):
            result = run(args)
    except (OSError, ValueError) as exc:
        print(f"check_tree: {tree_walk.tsv_field(str(exc))}", file=sys.stderr)
        return 2
    summary = {key: (len(value) if isinstance(value, list) else value) for key, value in result.items()}
    print(json.dumps(summary, sort_keys=True))
    for key in FINDINGS:
        for rel in result[key][:MAX_LISTED]:
            print(f"{key}\t{tree_walk.tsv_field(rel)}")
    return 1 if any(result[key] for key in FINDINGS) else 0


if __name__ == "__main__":
    sys.exit(main())

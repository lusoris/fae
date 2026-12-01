#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check a published research tree against an import member receipt.

The receipt is the TSV that ``reconcile.py`` writes (``name``, ``bytes``,
``sha256`` per archive member, every row ending in LF). Each receipt row
maps to ``<tree>/<name without --prefix>``. The check fails (exit 1) when
a file is missing, differs in size or sha256, is not in the receipt, is a
symlink or junction, or is a pipe, socket or other special file; a folder
that holds no receipt member below it is extra too, and a folder or any
other non-regular entry where a member file belongs differs. Members whose
suffix is passed with ``--pending`` (a dot and letters or digits, such as
``.py``) may be absent: they are counted as pending, not as present, unless
a file or other non-folder entry sits where one of their folders belongs,
which makes them missing. A pending member that is present must still
match.

The receipt is read up to ``MAX_RECEIPT_BYTES`` and must end in LF; every
row must be exactly ``name<TAB>bytes<TAB>sha256`` with a decimal size and
64 lowercase hex digits, so a fourth field, a CR line end or a short
digest is an error (exit 2), pending or not. ``--prefix`` is empty or a
plain relative folder path ending in ``/`` (no root, ``..``, empty part or
other part a receipt name may not hold), so it always ends at a folder
boundary inside the tree. A receipt name below the prefix must be a plain
relative path (no root, backslash, colon, control
break, empty, ``.`` or ``..`` part, no Windows device name), and two names
equal after NFC normalisation and case folding are refused, as
``reconcile.py`` refuses them. The receipt's identity and sha256 are pinned
when it is read; the named path must still be the file read, unchanged,
once its bytes are in, and the pin is checked again at the end, so a
receipt replaced during either read or during the run is an error. Folder
checks bisect the sorted receipt names (the names below ``a`` are the run
from ``a/`` to ``a0``), so no set of every folder prefix is ever built; a
receipt implying more than ``MAX_FOLDERS`` distinct folders is an error.
The walk may list every receipt file and folder plus ``MAX_ROWS`` more
entries, so a full receipt with its folders is never cut short.

A symlinked ``--tree`` root is refused, and the tree is walked and read
through folder descriptors without following any link (see
``tree_walk.py``); where that is impossible (Windows) the check refuses to
run. Each file is hashed from one handle checked to be the very file
(device and inode) that was listed, so a file or folder swapped after
listing is a read error. The tree is listed again after hashing and each
matched file is hashed again; any change fails the run (exit 2). The whole
run has a ``RUN_SECONDS`` wall-clock deadline where POSIX ``setitimer`` is
available, with a notice where it is not. Printed paths, error text and
argument errors mask every match of ``content_scan.py``'s built-in rules
and, with ``--extra <private.tsv>`` (the ``content_scan.py`` rule file,
which needs that deadline), of every private rule too, on the whole text
and on each piece of it between path separators; every control and hidden
character is escaped. Nothing in the tree is imported or executed.

Usage:
    python3 -I tools/research_import/check_tree.py --members <receipt.tsv>
        --tree <dir> --prefix <archive root folder/> [--pending .py ...]
        [--extra <private.tsv>]
Exit: 0 match, 1 mismatch, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import pathlib
import re
import stat
import sys
from pathlib import PurePosixPath

HERE = pathlib.Path(__file__).resolve().parent
MAX_ROWS = 20_000
MAX_FOLDERS = 4 * MAX_ROWS
MAX_LISTED = 20
RUN_SECONDS = 600.0
PENDING_SUFFIX = re.compile(r"\.[A-Za-z0-9]+")
ROW = re.compile(r"([^\t]*)\t([0-9]{1,20})\t([0-9a-f]{64})")
FINDINGS = ("missing", "differs", "extra", "symlinks", "special")


def load_siblings() -> tuple:
    """Import the sibling reconcile.py, tree_walk.py and content_scan.py from this tracked folder (reused, not copied)."""
    sys.path.insert(0, str(HERE))
    try:
        import content_scan  # noqa: PLC0415  (path set above)
        import reconcile  # noqa: PLC0415  (path set above)
        import tree_walk  # noqa: PLC0415  (path set above)
    finally:
        sys.path.pop(0)
    return reconcile, tree_walk, content_scan


reconcile, tree_walk, content_scan = load_siblings()
MAX_RECEIPT_BYTES = tree_walk.MAX_RECEIPT_BYTES


def shown_text(text: str, masks: list) -> str:
    """Return ``text`` with every match of ``masks`` masked and every hidden character escaped (``content_scan.masked``)."""
    return content_scan.masked(text, masks)


def receipt_pin(path: pathlib.Path) -> tuple:
    """Return (bytes, pin) of the receipt read from one handle; pin = (device, inode, size, mtime, ctime, sha256).

    After the read, the handle and the named path must both still show the
    status the open saw, so a receipt replaced or rewritten while it was
    read is an error, never pinned as the old file.
    """
    handle, info = tree_walk.open_regular(path)
    with handle:
        data = handle.read(MAX_RECEIPT_BYTES + 1)
        after = os.fstat(handle.fileno())
    if len(data) > MAX_RECEIPT_BYTES:
        raise ValueError(f"{path}: over {MAX_RECEIPT_BYTES} bytes")
    named = os.lstat(path)
    if len(data) != info.st_size or not reconcile.pin(info) == reconcile.pin(after) == reconcile.pin(named):
        raise ValueError(f"{path}: changed while reading")
    return data, (*reconcile.pin(info), hashlib.sha256(data).hexdigest())


def read_members(path: pathlib.Path, prefix: str) -> tuple:
    """Return ({path below prefix: (bytes, sha256)}, receipt pin) from a receipt TSV of at most MAX_RECEIPT_BYTES.

    Rows split on the ``\\n`` the writer emits only, so a member name that
    holds another line-break character stays one row (and is refused there,
    as ``reconcile.plain_rel`` refuses it). A receipt not ending
    in LF, a malformed row, a name repeated (also after NFC normalisation
    and case folding) or a name that is not a plain relative path below the
    prefix fails; so does a prefix that is not empty and is not a plain
    relative folder path ending in ``/``.
    """
    if prefix and not (prefix.endswith("/") and reconcile.plain_rel(prefix[:-1])):
        raise ValueError(f"--prefix must be empty or end in '/' after a plain relative folder path, got {prefix!r}")
    data, pin = receipt_pin(path)
    if not data.endswith(b"\n"):
        raise ValueError(f"{path}: does not end in LF")
    lines = data.decode("utf-8").split("\n")[:-1]
    if not lines or lines[0] != reconcile.RECEIPT_HEADER:
        raise ValueError(f"{path}: header is not {reconcile.RECEIPT_HEADER!r}")
    if len(lines) - 1 > MAX_ROWS:
        raise ValueError(f"{path}: more than {MAX_ROWS} rows")
    members, folded = {}, set()
    for number, line in enumerate(lines[1:], 2):
        row = ROW.fullmatch(line)
        name = row.group(1) if row else ""
        rel = name[len(prefix):]
        if not row or not name.startswith(prefix) or not reconcile.plain_rel(rel):
            raise ValueError(f"{path}:{number}: bad row or name outside prefix {prefix!r}")
        if reconcile.fold_key(rel) in folded:
            raise ValueError(f"{path}:{number}: duplicate name {name!r} (also after NFC and case folding)")
        folded.add(reconcile.fold_key(rel))
        members[rel] = (int(row.group(2)), row.group(3))
    return members, pin


def list_tree(tree: pathlib.Path, pairs: list) -> dict:
    """Sort the listing ``pairs`` of ``tree`` into regular files (with status), folders, symlinks and special entries."""
    listing = {"files": {}, "dirs": set(), "symlinks": [], "special": []}
    for path, info in pairs:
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


def below(names: list, folder: str) -> range:
    """Return the index range of the sorted ``names`` that lie below ``folder``: the run from ``folder/`` to ``folder0``.

    ``0`` is the character right after ``/``, so every name starting with
    ``folder/`` sorts inside that run and no other name does.
    """
    return range(bisect.bisect_left(names, folder + "/"), bisect.bisect_left(names, folder + "0"))


def folder_count(names: list) -> int:
    """Return the number of distinct folders above the sorted ``names``, counted without building them.

    A name adds each folder it does not share with the name before it; two
    names share exactly the folders whose ``/`` lies in their common prefix.
    """
    count, previous = 0, ""
    for name in names:
        count += name.count("/") - os.path.commonprefix([previous, name]).count("/")
        previous = name
    return count


def matches(tree: pathlib.Path, rel: str, expected: tuple, listed, digests: dict) -> bool:
    """Return True when the listed file ``rel``, read below ``tree`` from one checked handle, has the expected size and sha256.

    A matching file's status and digest go into ``digests`` for the final recheck.
    """
    size, digest = expected
    if listed.st_size != size:
        return False
    handle, _ = tree_walk.open_regular(tree / rel, listed, tree)
    with handle:
        found = tree_walk.handle_digest(handle, size)
    if found != (size, digest):
        return False
    digests[tree / rel] = (listed, digest)
    return True


def compare(members: dict, tree: pathlib.Path, pending: tuple, listing: dict) -> tuple:
    """Compare receipt rows with a sorted listing; return (counts and offending paths, digests of matched files).

    A folder is extra when no receipt name lies below it; a member is
    blocked when a file or other non-folder entry sits where one of its
    folders belongs. Both are found by bisection over the sorted names; a
    non-folder entry has nothing below it, so the blocked runs never overlap.
    """
    files, dirs, names = listing["files"], listing["dirs"], sorted(members)
    blockers = files.keys() | set(listing["symlinks"]) | set(listing["special"])
    present = blockers | dirs
    blocked = {names[index] for entry in blockers for index in below(names, entry)}
    empty = {folder for folder in dirs - members.keys() if not below(names, folder)}
    result = {"members": len(members), "matched": 0, "pending": [], "missing": [], "differs": [],
              "extra": sorted((files.keys() - members.keys()) | empty),
              "symlinks": sorted(listing["symlinks"]), "special": sorted(listing["special"])}
    digests = {}
    for rel in names:
        expected = members[rel]
        if rel not in present:
            waiting = PurePosixPath(rel).suffix in pending and rel not in blocked
            result["pending" if waiting else "missing"].append(rel)
        elif rel in files and matches(tree, rel, expected, files[rel], digests):
            result["matched"] += 1
        else:
            result["differs"].append(rel)
    return result, digests


def run(args: argparse.Namespace) -> dict:
    """Read and pin the receipt, list and compare the tree, then re-list and re-hash it and re-check the receipt.

    The walk may list every receipt file and folder and ``MAX_ROWS`` more.
    """
    bad = [suffix for suffix in args.pending if not PENDING_SUFFIX.fullmatch(suffix)]
    if bad:
        raise ValueError(f"--pending wants a dot and letters or digits, got {bad!r}")
    members, pin = read_members(args.members, args.prefix)
    folders = folder_count(sorted(members))
    if folders > MAX_FOLDERS:
        raise ValueError(f"{args.members}: the receipt names more than {MAX_FOLDERS} folders")
    limit = len(members) + folders + MAX_ROWS
    pairs = tree_walk.entries(args.tree, limit)
    result, digests = compare(members, args.tree, tuple(args.pending), list_tree(args.tree, pairs))
    tree_walk.recheck(args.tree, limit, tree_walk.snapshot(pairs), digests)
    if receipt_pin(args.members)[1] != pin:
        raise ValueError(f"{args.members}: the receipt changed during the run")
    return result


def load_masks(extra: pathlib.Path | None) -> list:
    """Return the masking rules: content_scan's built-in rules, plus the ``--extra`` rules when given.

    ``--extra`` needs the per-file CPU deadline that masking runs under, so
    it is refused where no interval timer can run.
    """
    if extra is None:
        return content_scan.MASK
    if not tree_walk.can_alarm():
        raise ValueError("--extra needs a per-file deadline (POSIX setitimer in the main thread); none here")
    pairs = content_scan.load_extra(extra)
    return content_scan.compile_patterns(content_scan.merge_extra(content_scan.PATTERNS, pairs))


def main(argv: list | None = None) -> int:
    """Run the check; print a JSON summary; return 0 match, 1 mismatch, 2 error."""
    parser = content_scan.MaskedParser(description=__doc__.splitlines()[0])
    parser.add_argument("--members", required=True, type=pathlib.Path)
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--pending", action="append", default=[], metavar="SUFFIX")
    parser.add_argument("--extra", type=pathlib.Path)
    args = parser.parse_args(argv)
    if not tree_walk.can_alarm():
        print("check_tree: no deadline here (needs setitimer in the main thread)", file=sys.stderr)
    masks = content_scan.MASK
    try:
        with tree_walk.deadline(RUN_SECONDS, "the check run", "real"):
            masks = load_masks(args.extra)
            result = run(args)
    except (OSError, ValueError) as exc:
        print(f"check_tree: {shown_text(str(exc), masks)}", file=sys.stderr)
        return 2
    summary = {key: (len(value) if isinstance(value, list) else value) for key, value in result.items()}
    print(json.dumps(summary, sort_keys=True))
    for key in FINDINGS:
        for rel in result[key][:MAX_LISTED]:
            print(f"{key}\t{shown_text(rel, masks)}")
    return 1 if any(result[key] for key in FINDINGS) else 0


if __name__ == "__main__":
    sys.exit(main())

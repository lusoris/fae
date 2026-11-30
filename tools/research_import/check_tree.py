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
digest is an error (exit 2), pending or not. ``--prefix`` is empty or ends
in ``/``, so it always ends at a folder boundary. A receipt name below the
prefix must be a plain relative path (no root, backslash, colon, control
break, empty, ``.`` or ``..`` part, no Windows device name), and two names
equal after NFC normalisation and case folding are refused, as
``reconcile.py`` refuses them. The receipt's identity and sha256 are pinned
when it is read and checked again at the end, so a receipt replaced during
the run is an error.

A symlinked ``--tree`` root is refused, and the tree is walked and read
through folder descriptors without following any link (see
``tree_walk.py``); where that is impossible (Windows) the check refuses to
run. Each file is hashed from one handle checked to be the very file
(device and inode) that was listed, so a file or folder swapped after
listing is a read error. The tree is listed again after hashing and each
matched file is hashed again; any change fails the run (exit 2). The whole
run has a ``RUN_SECONDS`` wall-clock deadline where POSIX ``setitimer`` is
available, with a notice where it is not. Printed paths and error text
mask every match of ``content_scan.py``'s built-in rules and escape every
control and hidden character. Nothing in the tree is imported or executed.

Usage:
    python3 -I tools/research_import/check_tree.py --members <receipt.tsv>
        --tree <dir> --prefix <archive root folder/> [--pending .py ...]
Exit: 0 match, 1 mismatch, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import hashlib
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
MASK = content_scan.compile_patterns(content_scan.PATTERNS)


def shown_text(text: str) -> str:
    """Return ``text`` with every built-in content_scan match masked and every hidden character escaped."""
    return tree_walk.tsv_field(content_scan.mask_name(text, MASK))


def receipt_pin(path: pathlib.Path) -> tuple:
    """Return (bytes, pin) of the receipt read from one handle; pin = (device, inode, size, mtime, ctime, sha256)."""
    handle, info = tree_walk.open_regular(path)
    with handle:
        data = handle.read(MAX_RECEIPT_BYTES + 1)
    if len(data) > MAX_RECEIPT_BYTES:
        raise ValueError(f"{path}: over {MAX_RECEIPT_BYTES} bytes")
    if len(data) != info.st_size:
        raise ValueError(f"{path}: changed while reading")
    return data, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
                  hashlib.sha256(data).hexdigest())


def read_members(path: pathlib.Path, prefix: str) -> tuple:
    """Return ({path below prefix: (bytes, sha256)}, receipt pin) from a receipt TSV of at most MAX_RECEIPT_BYTES.

    Rows split on the ``\\n`` the writer emits only, so a member name that
    holds another line-break character stays one row. A receipt not ending
    in LF, a malformed row, a name repeated (also after NFC normalisation
    and case folding) or a name that is not a plain relative path below the
    prefix fails; so does a prefix that is not empty and does not end in
    ``/``.
    """
    if prefix and not prefix.endswith("/"):
        raise ValueError(f"--prefix must be empty or end in '/', got {prefix!r}")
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


def ancestors(rel: str) -> list:
    """Return every folder above ``rel``, shortest first: ``a/b/c`` gives ``a`` and ``a/b``."""
    parts = rel.split("/")
    return ["/".join(parts[:end]) for end in range(1, len(parts))]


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
    """Compare receipt rows with a sorted listing; return (counts and offending paths, digests of matched files)."""
    files, dirs = listing["files"], listing["dirs"]
    present = files.keys() | dirs | set(listing["symlinks"]) | set(listing["special"])
    needed = {folder for rel in members for folder in ancestors(rel)}
    result = {"members": len(members), "matched": 0, "pending": [], "missing": [], "differs": [],
              "extra": sorted((files.keys() - members.keys()) | (dirs - needed - members.keys())),
              "symlinks": sorted(listing["symlinks"]), "special": sorted(listing["special"])}
    digests = {}
    for rel, expected in sorted(members.items()):
        if rel not in present:
            blocked = any(folder in present and folder not in dirs for folder in ancestors(rel))
            waiting = PurePosixPath(rel).suffix in pending and not blocked
            result["pending" if waiting else "missing"].append(rel)
        elif rel in files and matches(tree, rel, expected, files[rel], digests):
            result["matched"] += 1
        else:
            result["differs"].append(rel)
    return result, digests


def run(args: argparse.Namespace) -> dict:
    """Read and pin the receipt, list and compare the tree, then re-list and re-hash it and re-check the receipt."""
    bad = [suffix for suffix in args.pending if not PENDING_SUFFIX.fullmatch(suffix)]
    if bad:
        raise ValueError(f"--pending wants a dot and letters or digits, got {bad!r}")
    members, pin = read_members(args.members, args.prefix)
    pairs = tree_walk.entries(args.tree, MAX_ROWS)
    result, digests = compare(members, args.tree, tuple(args.pending), list_tree(args.tree, pairs))
    tree_walk.recheck(args.tree, MAX_ROWS, tree_walk.snapshot(pairs), digests)
    if receipt_pin(args.members)[1] != pin:
        raise ValueError(f"{args.members}: the receipt changed during the run")
    return result


def main(argv: list | None = None) -> int:
    """Run the check; print a JSON summary; return 0 match, 1 mismatch, 2 error."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--members", required=True, type=pathlib.Path)
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--pending", action="append", default=[], metavar="SUFFIX")
    args = parser.parse_args(argv)
    if not tree_walk.can_alarm():
        print("check_tree: no deadline here (needs setitimer in the main thread)", file=sys.stderr)
    try:
        with tree_walk.deadline(RUN_SECONDS, "the check run", "real"):
            result = run(args)
    except (OSError, ValueError) as exc:
        print(f"check_tree: {shown_text(str(exc))}", file=sys.stderr)
        return 2
    summary = {key: (len(value) if isinstance(value, list) else value) for key, value in result.items()}
    print(json.dumps(summary, sort_keys=True))
    for key in FINDINGS:
        for rel in result[key][:MAX_LISTED]:
            print(f"{key}\t{shown_text(rel)}")
    return 1 if any(result[key] for key in FINDINGS) else 0


if __name__ == "__main__":
    sys.exit(main())

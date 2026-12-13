#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Reconcile an imported research archive against the handoff evidence.

The tool reads archive members straight from the ZIP: it never extracts,
imports or executes archive content. It writes a member receipt (one TSV
row per member: name, bytes, sha256), checks the archive's own
``manifest.json`` hash list against the actual members, and compares
every file under ``handoff/evidence/`` with the archive by content hash
and by file name. Identifier overlap uses the handoff index pattern, so
shared identifiers are counted, never merged.

Input checks (each exits 2 before any output is touched):

- The archive is opened once without following a link; its members are
  streamed and hashed and its sha256 is taken from that one handle, and a
  change to the file during the run (identity, size or times, also checked
  again just before publishing) fails it. A member that does not
  decompress (deflate, bzip2, LZMA or Zstandard) fails it too. A folder
  entry is never read, so it must be stored with no data (no bytes, no
  compressed stream, CRC 0); any other folder entry fails it.
- A member name must be a plain relative path that every common disk
  stores as itself: no root, backslash, control, format (bidi, zero-width),
  surrogate or line-separator character, no ``<>:"|?*``, empty, ``.`` or
  ``..`` part, no part ending in a dot or space, and no Windows device
  name (``CON``, ``PRN``, ``AUX``, ``NUL``, ``CONIN$``, ``CONOUT$``,
  ``COM1`` to ``COM9``, ``LPT1`` to ``LPT9`` and their superscript-digit
  forms, alone or before an extension, in any case). Names must stay apart
  after NFC normalisation and case folding, and no file member may sit
  where another member needs a folder (``R/a`` beside ``R/a/b``). The rule
  binds the name as stored: the ZIP reader cuts a name at its first NUL,
  so a stored name it shortened that way fails it.
- ``manifest.json`` must be an object with a ``file_hashes`` object that
  maps names to strings, and no JSON object in it may repeat a key.
- ``--handoff`` must be a real folder. Each evidence set is reached from
  it one name at a time and listed and read through folder descriptors
  without following links (see ``tree_walk.py``), so a symlinked
  ``evidence`` folder or set is refused, as is a link or special file in a
  set; an absent set is empty. Each file read must be the file listed
  (identity, size and times, before and after the read), and every set is
  listed and hashed again just before publishing, then listed once more,
  and the archive is checked after that, so a change to the archive or to
  a set while a later set is hashed fails the run too.
- One byte budget (MAX_TOTAL_BYTES) covers the archive members and all
  evidence sets together; only one ``manifest.json`` body and one text
  file at a time are held in memory.
- ``--archive``, ``--members`` and ``--out`` must name three different files
  (by normalised, case-folded path, with links resolved, and by file
  identity). Both outputs must be in one folder, outside ``--handoff``,
  and neither may be a hard link to an evidence file. Each output name
  must be one portable file name and none of this tool's own names in the
  output folder (``.reconcile.lock``, ``.reconcile.publish`` and the
  staging names below); an archive in the output folder may not carry one
  of those names either.

The run stops with exit 2 past RUN_SECONDS of wall clock where a POSIX
interval timer is available, with a notice where it is not.

The receipt and report are published as one pair, in the output folder
opened once without following links; every step below is made relative
to that folder descriptor. A run first takes an exclusive ``flock`` on
``.reconcile.lock`` there (created if absent, never removed), before it
reads any input, so a second run or a ``--recover`` on that folder exits
2 instead of interleaving, and an older run can never publish over a
newer one. It refuses to start while a plan ``.reconcile.publish`` is
present and names ``--recover``. It stages both texts as
``.reconcile.<run>.<tag>.publish-new`` (``<run>`` is 16 random hex
digits and ``<tag>`` the first 16 hex digits of the SHA-256 of the
output name, so a staging name is 56 bytes however long the output name
is; the files created exclusively and synced), checks the inputs again,
installs the plan (schema ``fae.research.import-publish/3``: the run
and, per target, whether it existed and its staged and backup names)
through a synced temporary file renamed into place, and syncs the
folder. Then it hard-links each existing target to
``.reconcile.<run>.<tag>.publish-old`` and syncs the folder, so every
backup is on disk before a target is replaced, renames the staged files
into place, syncs the folder and removes the plan:
removing the plan is the commit. The deadline stays armed until the
commit, so a deadline that falls during the links or renames rolls the
pair back and exits 2. A failure before the commit puts every target back
from its backup (or removes a target that did not exist), syncs the
folder and only then removes the plan (a put back or folder sync that
fails keeps the plan for ``--recover``); after the commit the run removes
its own backups. A run killed
before the commit leaves the plan behind; ``--recover`` (under the same
lock) checks that the plan names exactly the two outputs it is given and
the staging names derived from them, puts the earlier pair back and syncs
the folder before it removes the plan, and then
removes the staged files, backups and plan temporary files that only this
tool leaves (its exact name patterns for those two outputs, regular files
only). A normal run never removes a file by name pattern. Every clean-up
(removing staged files, a roll back) first stops the deadline so it runs
to its end. A file system without hard links can write new outputs but
cannot replace existing ones.

A deadline cannot interrupt a system call stuck in the kernel (a hung
network mount), so the tool is meant for local file systems; a process
killed outright leaves the plan for ``--recover``.

A reader that wants the pair whole reads the report, then the receipt,
and compares the receipt's bytes and sha256 with the report's
``receipt`` entry, reading both again on a mismatch: a publish renames
the two files one after the other.

Usage:
    python3 -I tools/research_import/reconcile.py --archive <zip>
        [--handoff <handoff dir>] --members <out.tsv> --out <out.json>
    python3 -I tools/research_import/reconcile.py --recover
        --members <out.tsv> --out <out.json>
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import itertools
import json
import os
import pathlib
import re
import secrets
import stat
import sys
import unicodedata
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import PurePosixPath

try:
    import fcntl
except ImportError:  # Windows: no flock, publishing is refused with a reason
    fcntl = None
try:
    import lzma

    LZMA_ERRORS = (lzma.LZMAError,)
except ImportError:  # a build without lzma cannot open LZMA members at all
    LZMA_ERRORS = ()
try:
    from compression import zstd

    ZSTD_ERRORS = (zstd.ZstdError,)
except ImportError:  # Python before 3.14, or a build without zstd
    ZSTD_ERRORS = ()

SCHEMA = "fae.research.import-reconcile/1"
HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVIDENCE_SETS = ("recent", "recovered-early", "interrupted-XLVIII")
MAX_ENTRIES = 20_000
MAX_MEMBER_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_PLAN_BYTES = 64 * 1024
MAX_SWEEP = 1_000_000
RUN_SECONDS = 600.0
TEXT_SUFFIXES = {".md", ".json", ".txt", ".py", ".csv", ".toml", ".yaml", ".yml"}
RECEIPT_HEADER = "name\tbytes\tsha256"
READ_ERRORS = (ValueError, OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError,
               *LZMA_ERRORS, *ZSTD_ERRORS)
LOCK = ".reconcile.lock"
PLAN = ".reconcile.publish"
PLAN_SCHEMA = "fae.research.import-publish/3"
RUN_ID = re.compile(r"[0-9a-f]{16}")
STEP_NAME = re.compile(r"\.reconcile\.[0-9a-f]{16}\.([0-9a-f]{16})\.publish-(?:new|old)")
PLAN_TMP = re.compile(r"\.\.reconcile\.publish\.[0-9a-f]{16}\.tmp")
RESERVED = re.compile(r"\.reconcile\.(?:lock|publish)|\.reconcile\.[0-9a-f]{16}\.[0-9a-f]{16}\.publish-(?:new|old)"
                      r"|\.\.reconcile\.publish\.[0-9a-f]{16}\.tmp", re.IGNORECASE)
BUSY = f"another run holds {LOCK} in the output folder; wait until it ends"
STOPPED = (f"{PLAN} exists in the output folder: an earlier run stopped before it finished; "
           "run again with --recover to put the earlier pair back")
WINDOWS_DEVICES = frozenset({"CON", "PRN", "AUX", "NUL",
                             "CONIN$",
                             "CONOUT$",
                             *(f"{port}{digit}" for port in ("COM", "LPT") for digit in "123456789\u00b9\u00b2\u00b3")})
FORBIDDEN = frozenset('\\<>:"|?*\x7f') | frozenset(map(chr, range(32)))
HIDDEN_NAME = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


def load_tree_walk():
    """Import the sibling tree_walk.py from this tracked folder (reused, not copied)."""
    sys.path.insert(0, str(HERE))
    try:
        import tree_walk  # noqa: PLC0415  (path set above)
    finally:
        sys.path.pop(0)
    return tree_walk


tree_walk = load_tree_walk()
CAN_PUBLISH = (tree_walk.NO_FOLLOW_WALK and fcntl is not None and os.link in os.supports_follow_symlinks
               and all(call in os.supports_dir_fd for call in (os.open, os.link, os.rename, os.unlink, os.stat)))


def handoff_id_pattern() -> re.Pattern:
    """Return the identifier pattern the handoff index uses (reused, not copied).

    Always imports from this repository's tracked pack, never from the
    ``--handoff`` argument, so no caller-chosen directory is executed.
    """
    sys.path.insert(0, str(ROOT / "handoff" / "tools"))
    try:
        import build_index  # noqa: PLC0415  (path set above)
    finally:
        sys.path.pop(0)
    return build_index.ID


def portable_part(part: str) -> bool:
    """Return True when one path part is a name every common disk stores as itself (see the module docstring)."""
    if part in ("", ".", "..") or part.endswith((".", " ")) or FORBIDDEN.intersection(part):
        return False
    if any(unicodedata.category(char) in HIDDEN_NAME for char in part):
        return False
    return part.split(".")[0].rstrip(" ").upper() not in WINDOWS_DEVICES


def plain_rel(name: str) -> bool:
    """Return True when ``name`` is a plain relative POSIX path of portable parts that stays one receipt field."""
    return bool(name) and not name.startswith("/") and all(portable_part(part) for part in name.split("/"))


def fold_key(name: str) -> str:
    """Return the key two names share when a case-blind disk would store them as one file: NFC form, case folded."""
    return unicodedata.normalize("NFC", name).casefold()


def safe_name(info: zipfile.ZipInfo) -> bool:
    """Return True when a member name (folder slash aside) is a plain relative path and not a link.

    The stored spelling binds: a name the ZIP reader changed in reading (cut
    at a NUL) differs from ``orig_filename`` and is refused.
    """
    return (not stat.S_ISLNK(info.external_attr >> 16) and info.orig_filename == info.filename
            and plain_rel(info.filename.removesuffix("/")))


def empty_folder(info: zipfile.ZipInfo) -> bool:
    """Return True when a folder entry is stored with no data: no bytes, no compressed stream, CRC 0.

    Folder entries are opened (so ``zipfile`` checks their local header) but
    never read, so one with data or a stream (even an empty deflate stream)
    is refused instead of left unchecked.
    """
    return info.compress_type == zipfile.ZIP_STORED and info.file_size == info.compress_size == info.CRC == 0


def check_shape(names: dict, files: set) -> None:
    """Raise ValueError when a file member sits where another member needs a folder (after NFC and case folding)."""
    for key, name in sorted(names.items()):
        parts = key.split("/")
        if any("/".join(parts[:end]) in files for end in range(1, len(parts))):
            raise ValueError(f"member below a file member: {name}")


class Budget:
    """One byte budget shared by the archive members and every evidence set a run reads."""

    def __init__(self, limit: int) -> None:
        """Start with ``limit`` bytes left."""
        self.limit, self.left = limit, limit

    def take(self, size: int, what: str) -> None:
        """Charge ``size`` bytes for ``what``; ValueError once the run would read past the budget."""
        if size > self.left:
            raise ValueError(f"{what}: the run would read more than {self.limit} bytes in all")
        self.left -= size


def read_body(handle, size: int, keep: bool) -> tuple:
    """Return (bytes read, sha256 hex, the bytes or None) of an open handle, reading at most ``size`` + 1 bytes."""
    if not keep:
        return (*tree_walk.handle_digest(handle, size), None)
    raw = handle.read(size + 1)
    return len(raw), hashlib.sha256(raw).hexdigest(), raw


def text_ids(raw: bytes | None, pattern: re.Pattern | None) -> set:
    """Return the identifiers ``pattern`` finds in ``raw`` when it decodes as UTF-8, else none."""
    if raw is None or pattern is None:
        return set()
    try:
        return set(pattern.findall(raw.decode("utf-8")))
    except UnicodeDecodeError:
        return set()


def common_root(names: list) -> str:
    """Return the single top-level folder shared by all member names, or ''."""
    tops = {PurePosixPath(name).parts[0] for name in names if "/" in name}
    flat = any("/" not in name for name in names)
    return f"{tops.pop()}/" if len(tops) == 1 and not flat else ""


def member_key(info: zipfile.ZipInfo, names: dict) -> str:
    """Record one member name and return its folded key; ValueError for an unsafe or repeated name."""
    if not safe_name(info):
        raise ValueError(f"unsafe member name: {info.filename}")
    key = fold_key(info.filename.removesuffix("/"))
    if key in names:
        raise ValueError(f"duplicate member name (ignoring case and Unicode form): {info.filename}")
    names[key] = info.filename
    return key


def read_members(source, pattern: re.Pattern | None = None, budget: Budget | None = None) -> tuple:
    """Return (sorted member rows, identifiers in text members, manifest.json body or None) of a ZIP.

    Each member is streamed and hashed; only the archive's own
    ``manifest.json`` and, one at a time, text members searched for
    identifiers are held whole. ValueError on unsafe, repeated or oversized
    input, or on file names implying more than ``tree_walk.MAX_FOLDERS``
    folders (``check_tree.py`` refuses such a receipt). Names repeat when
    equal after NFC composition and case folding,
    so two members that a case-blind disk would write to one file are
    refused.
    """
    budget = budget or Budget(MAX_TOTAL_BYTES)
    rows, ids, manifest, names, files = [], set(), None, {}, set()
    with zipfile.ZipFile(source) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError(f"too many members: {len(infos)}")
        file_names = sorted(info.filename for info in infos if not info.is_dir())
        if tree_walk.folder_count(file_names) > tree_walk.MAX_FOLDERS:
            raise ValueError(f"the file members name more than {tree_walk.MAX_FOLDERS} folders")
        wanted = common_root(file_names) + "manifest.json"
        for info in infos:
            key = member_key(info, names)
            if info.is_dir():
                if not empty_folder(info):
                    raise ValueError(f"{info.filename}: a folder entry must be stored with no data")
                zf.open(info).close()
                continue
            files.add(key)
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError(f"{info.filename}: over {MAX_MEMBER_BYTES} bytes uncompressed")
            budget.take(info.file_size, "the archive")
            text = pattern is not None and PurePosixPath(info.filename).suffix in TEXT_SUFFIXES
            with zf.open(info) as handle:
                size, digest, raw = read_body(handle, info.file_size, text or info.filename == wanted)
            if size != info.file_size:
                raise ValueError(f"{info.filename}: size differs from its header")
            ids |= text_ids(raw if text else None, pattern)
            manifest = raw if info.filename == wanted else manifest
            rows.append({"name": info.filename, "bytes": size, "sha256": digest})
    check_shape(names, files)
    return sorted(rows, key=lambda row: row["name"]), ids, manifest


def pin(info) -> tuple:
    """Return the identity, size and times of a status result, to tell whether a file changed."""
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_archive(archive: pathlib.Path, pattern: re.Pattern | None = None, budget: Budget | None = None) -> tuple:
    """Return (``read_members`` result, archive name, bytes and sha256, archive status), all from one unchanged handle."""
    handle, info = tree_walk.open_regular(archive)
    with handle:
        if not zipfile.is_zipfile(handle):
            raise ValueError(f"not a ZIP file: {archive.name}")
        scan = read_members(handle, pattern, budget)
        handle.seek(0)
        size, digest = tree_walk.handle_digest(handle, info.st_size)
        after = os.fstat(handle.fileno())
    if size != info.st_size or pin(after) != pin(info):
        raise ValueError(f"{archive.name}: changed during the run")
    return scan, {"name": archive.name, "bytes": size, "sha256": digest}, info


def unique_object(pairs: list) -> dict:
    """Return a JSON object's pairs as a dict; ValueError when a key repeats (``json.loads`` would keep the last)."""
    repeated = [key for key, count in Counter(key for key, _ in pairs).items() if count > 1]
    if repeated:
        raise ValueError(f"repeated key {repeated[0]!r} in a JSON object")
    return dict(pairs)


def manifest_hashes(raw: bytes) -> dict:
    """Return the ``file_hashes`` of a manifest.json body; ValueError unless present and mapping names to strings."""
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    listed = data.get("file_hashes") if isinstance(data, dict) else None
    if not isinstance(listed, dict) or not all(isinstance(v, str) for v in listed.values()):
        raise ValueError("manifest.json: want an object whose file_hashes maps names to strings")
    return listed


def manifest_check(members: list, root: str, manifest: bytes | None) -> dict:
    """Compare the archive's own manifest.json file_hashes (its body ``manifest``) with the members."""
    if manifest is None:
        return {"present": False}
    by_rel = {row["name"][len(root):]: row for row in members}
    listed = manifest_hashes(manifest)
    mismatched = sorted(rel for rel, sha in listed.items() if rel in by_rel and by_rel[rel]["sha256"] != sha)
    return {
        "present": True,
        "listed": len(listed),
        "matched": sum(1 for rel, sha in listed.items() if rel in by_rel and by_rel[rel]["sha256"] == sha),
        "mismatched": mismatched,
        "listed_not_in_archive": sorted(rel for rel in listed if rel not in by_rel),
        "in_archive_not_listed": sorted(rel for rel in by_rel if rel not in listed),
    }


def evidence_row(handoff: pathlib.Path, path: pathlib.Path, listed, budget: Budget, pattern) -> tuple:
    """Return (row, identifiers) for one listed evidence file, read from one handle that must stay the listed file."""
    rel = path.relative_to(handoff).as_posix()
    if tree_walk.is_link(listed) or not stat.S_ISREG(listed.st_mode):
        raise ValueError(f"{rel}: a link or special file in the evidence is refused")
    if listed.st_size > MAX_MEMBER_BYTES:
        raise ValueError(f"{rel}: over {MAX_MEMBER_BYTES} bytes")
    budget.take(listed.st_size, f"evidence file {rel}")
    text = pattern is not None and PurePosixPath(rel).suffix in TEXT_SUFFIXES
    handle, info = tree_walk.open_regular(path, listed, handoff)
    with handle:
        if pin(info) != pin(listed):
            raise ValueError(f"{rel}: changed between listing and reading")
        size, digest, raw = read_body(handle, listed.st_size, text)
        after = os.fstat(handle.fileno())
    if size != listed.st_size or pin(after) != pin(listed):
        raise ValueError(f"{rel}: changed while reading")
    return {"path": rel, "bytes": size, "sha256": digest, "id": (info.st_dev, info.st_ino)}, text_ids(raw, pattern)


def evidence_files(handoff: pathlib.Path, subset: str, budget: Budget | None = None,
                   pattern: re.Pattern | None = None) -> tuple:
    """Return (sorted rows, identifiers, recheck record) for one evidence set; no rows when the set is absent.

    The set is reached from ``handoff`` one name at a time without following
    links, so a symlinked ``evidence`` folder or set is refused, not followed.
    """
    budget = budget or Budget(MAX_TOTAL_BYTES)
    parts = ("evidence", subset)
    try:
        below_info = tree_walk.check_below(handoff, parts)
    except FileNotFoundError:
        return [], set(), {"parts": parts, "absent": True}
    except OSError as exc:
        raise ValueError(f"evidence/{subset}: not a real folder below --handoff (a link on the way is refused)") from exc
    pairs = tree_walk.entries(handoff, MAX_ENTRIES, parts, below_info)
    rows, ids, digests = [], set(), {}
    for path, listed in pairs:
        if stat.S_ISDIR(listed.st_mode) and not tree_walk.is_link(listed):
            continue
        row, found = evidence_row(handoff, path, listed, budget, pattern)
        rows.append(row)
        ids |= found
        digests[path] = (listed, row["sha256"])
    record = {"parts": parts, "absent": False, "info": below_info, "before": tree_walk.snapshot(pairs),
              "digests": digests}
    return rows, ids, record


def recheck_set(handoff: pathlib.Path, record: dict) -> None:
    """Raise ValueError when an evidence set changed since it was read: listing, contents, or an absent set appearing."""
    if not record["absent"]:
        tree_walk.recheck(handoff, MAX_ENTRIES, record["before"], record["digests"], record["parts"], record["info"])
        return
    appeared = ValueError(f"{'/'.join(record['parts'])}: appeared during the run")
    try:
        tree_walk.check_below(handoff, record["parts"])
    except FileNotFoundError:
        return
    except OSError as exc:
        raise appeared from exc
    raise appeared


def check_archive(archive: pathlib.Path, info) -> None:
    """Raise ValueError when the archive's identity, size or times differ from the status ``info`` recorded."""
    if pin(os.lstat(archive)) != pin(info):
        raise ValueError(f"{archive.name}: changed during the run")


def still_same(handoff: pathlib.Path, checks: dict) -> None:
    """Raise ValueError when the archive or an evidence set changed since the run read it.

    The evidence sets are hashed again, then each set is listed once more
    and the archive checked last, so a change to the archive or to an
    earlier set while a later set is hashed fails the run too.
    """
    archive, info = checks["archive"]
    check_archive(archive, info)
    for record in checks["evidence"]:
        recheck_set(handoff, record)
    for record in checks["evidence"]:
        recheck_set(handoff, dict(record, digests=None))
    check_archive(archive, info)


def compare_set(rows: list, by_sha: dict, by_base: dict, root: str) -> dict:
    """Classify evidence rows as exact, name-only or absent in the archive."""
    exact, name_only, absent = [], [], []
    for row in rows:
        base = PurePosixPath(row["path"]).name
        if row["sha256"] in by_sha:
            exact.append({"path": row["path"], "archive": [n[len(root):] for n in by_sha[row["sha256"]]]})
        elif base in by_base:
            name_only.append({"path": row["path"], "archive": [n[len(root):] for n in by_base[base]]})
        else:
            absent.append(row["path"])
    return {"files": len(rows), "exact": exact, "name_only": name_only, "absent": absent}


def id_overlap(left: set, right: set) -> dict:
    """Count identifiers shared between the recent chain (``left``) and the archive (``right``)."""
    return {"recent_chain": len(left), "archive": len(right), "shared": len(left & right),
            "recent_only": len(left - right), "archive_only": len(right - left)}


def reconcile(archive: pathlib.Path, handoff: pathlib.Path) -> tuple:
    """Return (report, member rows, identities of the evidence files read, recheck records) for one archive."""
    pattern, budget = handoff_id_pattern(), Budget(MAX_TOTAL_BYTES)
    (members, archive_ids, manifest), pinned, info = read_archive(archive, pattern, budget)
    root = common_root([row["name"] for row in members])
    by_sha, by_base = defaultdict(list), defaultdict(list)
    for row in members:
        by_sha[row["sha256"]].append(row["name"])
        by_base[PurePosixPath(row["name"]).name].append(row["name"])
    found = {name: evidence_files(handoff, name, budget, pattern if name == "recent" else None)
             for name in EVIDENCE_SETS}
    report = {
        "schema": SCHEMA,
        "archive": {**pinned, "members": len(members), "uncompressed_bytes": sum(r["bytes"] for r in members),
                    "root": root},
        "archive_manifest": manifest_check(members, root, manifest),
        "evidence": {name: compare_set(rows, by_sha, by_base, root) for name, (rows, _, _) in found.items()},
        "identifiers": id_overlap(found["recent"][1], archive_ids),
    }
    inputs = {row["id"] for rows, _, _ in found.values() for row in rows}
    checks = {"archive": (archive, info), "evidence": [record for _, _, record in found.values()]}
    return report, members, inputs, checks


def receipt_text(members: list) -> str:
    """Return the member receipt as TSV: name, bytes, sha256.

    ValueError if a name holds a tab, CR or LF, or once the receipt would
    pass ``tree_walk.MAX_RECEIPT_BYTES`` (the most ``check_tree.py`` reads).
    """
    lines, size = [RECEIPT_HEADER], len(RECEIPT_HEADER) + 1
    for row in members:
        if any(ch in row["name"] for ch in "\t\r\n"):
            raise ValueError(f"member name would break a receipt row: {row['name']!r}")
        lines.append(f"{row['name']}\t{row['bytes']}\t{row['sha256']}")
        size += len(lines[-1].encode("utf-8")) + 1
        if size > tree_walk.MAX_RECEIPT_BYTES:
            raise ValueError(f"member receipt would pass {tree_walk.MAX_RECEIPT_BYTES} bytes")
    return "\n".join(lines) + "\n"


def write_members(members: list, out: pathlib.Path) -> None:
    """Replace ``out`` with the member receipt; nothing is written when a name would break a row."""
    tree_walk.write_atomic(out, receipt_text(members))


def inside(path: pathlib.Path, folder: pathlib.Path) -> bool:
    """Return True when ``path`` is ``folder`` or lies below it, both with links resolved and case as the platform keeps it."""
    path_name, folder_name = (os.path.normcase(os.path.realpath(name)) for name in (path, folder))
    try:
        return os.path.commonpath([path_name, folder_name]) == folder_name
    except ValueError:
        return False


def output_folder(args: argparse.Namespace) -> pathlib.Path:
    """Return the one folder (links resolved) both outputs are in; ValueError when they are in two."""
    folder = os.path.realpath(args.members.parent)
    if os.path.normcase(folder) != os.path.normcase(os.path.realpath(args.out.parent)):
        raise ValueError("--members and --out must be in one folder (the pair is published under one plan there)")
    return pathlib.Path(folder)


def reserved(name: str) -> bool:
    """Return True for a name this tool keeps for itself in an output folder: lock, plan or staging names, any case."""
    return bool(RESERVED.fullmatch(fold_key(name)))


def output_names(args: argparse.Namespace) -> list:
    """Return the two output file names, the same check for a run and for ``--recover``; ValueError for any other name."""
    names = []
    for flag, path in (("--members", args.members), ("--out", args.out)):
        if not plain_rel(path.name) or reserved(path.name):
            raise ValueError(f"{flag}: {tree_walk.tsv_field(path.name)!r} is not a plain file name this tool may write "
                             "(its lock, plan and staging names are refused)")
        names.append(path.name)
    return names


def check_paths(args: argparse.Namespace) -> pathlib.Path:
    """Refuse aliased paths, outputs inside ``--handoff`` and a reserved archive name; return the output folder."""
    named = {"--archive": args.archive, "--members": args.members, "--out": args.out}
    for (left, first), (right, second) in itertools.combinations(named.items(), 2):
        if tree_walk.same_target(first, second):
            raise ValueError(f"{left} and {right} name the same file")
    folder = output_folder(args)
    if inside(folder, args.handoff):
        raise ValueError("--members and --out must be outside --handoff")
    if reserved(args.archive.name) and inside(args.archive.parent, folder) and inside(folder, args.archive.parent):
        raise ValueError("--archive: a name this tool keeps for itself in the output folder is refused")
    return folder


def present(fd: int, name: str) -> bool:
    """Return True when ``name`` exists in the folder open as ``fd`` (a link is not followed)."""
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def existed(fd: int, name: str) -> bool:
    """Return True when ``name`` is an existing regular file in the folder ``fd``, False when absent; ValueError otherwise."""
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{name}: exists and is not a regular file")
    return True


def check_links(fd: int, outputs: list, inputs: set) -> None:
    """Raise ValueError when an existing output is a hard link to an evidence file that was read."""
    for name, _ in outputs:
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if (info.st_dev, info.st_ino) in inputs:
            raise ValueError(f"{name} is a hard link to a handoff evidence file")


@contextlib.contextmanager
def open_output_folder(folder: pathlib.Path):
    """Yield a no-follow descriptor of the output folder; ValueError where a descriptor-relative publish is missing."""
    if not CAN_PUBLISH:
        raise ValueError("publishing is refused on this platform: it needs flock and no-follow, descriptor-relative "
                         "open, link, rename and unlink")
    fd = os.open(folder, tree_walk.DIR_FLAGS)
    try:
        if not tree_walk.same_file(os.fstat(fd), os.stat(folder)):
            raise ValueError(f"{folder}: changed while it was opened")
        yield fd
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


@contextlib.contextmanager
def hold_lock(fd: int):
    """Hold an exclusive ``flock`` on ``.reconcile.lock`` in the folder ``fd`` for the block; ValueError when held elsewhere."""
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    lock = os.open(LOCK, flags, 0o600, dir_fd=fd)
    try:
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise ValueError(f"{LOCK}: not a regular file")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(BUSY) from exc
        yield
    finally:
        with contextlib.suppress(OSError):
            os.close(lock)


def target_tag(target: str) -> str:
    """Return the 16 hex digits that stand for ``target`` in its staging names: the start of its name's SHA-256."""
    return hashlib.sha256(os.fsencode(target)).hexdigest()[:16]


def step_names(target: str, run: str) -> dict:
    """Return the names one publish step of run ``run`` uses for ``target``: the target, staged file and backup.

    The staged and backup names hold the run and the tag of the target,
    not the target itself, so they stay 56 bytes for any output name.
    """
    stem = f".reconcile.{run}.{target_tag(target)}"
    return {"target": target, "staged": f"{stem}.publish-new", "backup": f"{stem}.publish-old"}


def discard_at(fd: int, name: str) -> None:
    """Remove ``name`` from the folder ``fd``, ignoring one that is already gone."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(name, dir_fd=fd)


def restore(fd: int, step: dict) -> None:
    """Put one target back as the plan found it; safe to repeat.

    A staged file still present means its rename did not happen: the
    backup (a second name of the untouched target) and the staged file are
    removed. Otherwise the rename happened: an old target comes back from
    its backup (a backup already gone was moved back before), a new one is
    removed.
    """
    if present(fd, step["staged"]):
        discard_at(fd, step["backup"])
        discard_at(fd, step["staged"])
        return
    if step["old"]:
        if present(fd, step["backup"]):
            os.replace(step["backup"], step["target"], src_dir_fd=fd, dst_dir_fd=fd)
            discard_at(fd, step["backup"])
        return
    discard_at(fd, step["target"])


def calm() -> None:
    """Stop the run deadline before a clean-up that must run to its end.

    A timer that fires while it is being stopped is dropped here (the
    second call lets a pending handler run inside this block), so the
    clean-up is never cut short; the error that started it still raises.
    """
    with contextlib.suppress(TimeoutError):
        tree_walk.stop_alarm()
        tree_walk.stop_alarm()


def roll_back(fd: int, steps: list) -> list:
    """Stop the deadline, put every target back (see ``restore``) and sync the folder; return the names not put back.

    A folder sync that fails returns every name, so the caller keeps the
    plan and ``--recover`` can put the pair back again.
    """
    calm()
    stuck = []
    for step in steps:
        try:
            restore(fd, step)
        except OSError as exc:
            print(f"error: could not put back {step['target']} ({tree_walk.tsv_field(str(exc))})", file=sys.stderr)
            stuck.append(step["target"])
    if stuck:
        return stuck
    try:
        os.fsync(fd)
    except OSError as exc:
        print(f"error: the output folder could not be synced after the put back ({tree_walk.tsv_field(str(exc))})",
              file=sys.stderr)
        return [step["target"] for step in steps]
    return stuck


def warn(what: str, exc: OSError) -> None:
    """Print a warning about a step after the commit that failed; the published pair stands."""
    print(f"warning: {what} ({tree_walk.tsv_field(str(exc))}); run --recover to remove leftovers", file=sys.stderr)


def undo(fd: int, steps: list) -> None:
    """After a failed commit, roll back while the plan is still present; a removed plan means the pair was committed."""
    if not present(fd, PLAN):
        return
    if roll_back(fd, steps):
        print(f"error: {PLAN} stays in the output folder; run again with --recover", file=sys.stderr)
        return
    try:
        os.unlink(PLAN, dir_fd=fd)
        os.fsync(fd)
    except OSError as exc:
        print(f"error: {PLAN} could not be removed after the roll back ({tree_walk.tsv_field(str(exc))}); "
              "run again with --recover", file=sys.stderr)


def stage(fd: int, outputs: list, run: str, still) -> list:
    """Stage each text, check the inputs again, install the plan and sync the folder; return the plan steps.

    On failure the plan (when installed) is removed first, then every
    staged file, so no plan ever names a staged file already gone.
    """
    steps = []
    try:
        for name, text in outputs:
            step = {**step_names(name, run), "old": existed(fd, name)}
            tree_walk.write_new(step["staged"], text.encode("utf-8"), tree_walk.target_mode(name, fd), fd)
            steps.append(step)
        still()
        plan = {"schema": PLAN_SCHEMA, "run": run, "steps": steps}
        tree_walk.write_at(fd, PLAN, json.dumps(plan, sort_keys=True))
        os.fsync(fd)
    except BaseException:
        calm()
        discard_at(fd, PLAN)
        for step in steps:
            discard_at(fd, step["staged"])
        raise
    return steps


def publish(fd: int, outputs: list, still) -> None:
    """Publish the ``(name, text)`` outputs in the folder ``fd`` as one pair through the plan (see the module docstring)."""
    steps = stage(fd, outputs, secrets.token_hex(8), still)
    try:
        for step in steps:
            if step["old"]:
                os.link(step["target"], step["backup"], src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.fsync(fd)
        for step in steps:
            os.replace(step["staged"], step["target"], src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
        tree_walk.stop_alarm()
        os.unlink(PLAN, dir_fd=fd)
    except BaseException:
        calm()
        undo(fd, steps)
        raise
    try:
        os.fsync(fd)
        for step in steps:
            discard_at(fd, step["backup"])
    except OSError as exc:
        warn("the published pair stands, but a backup could not be removed", exc)


def plan_step(step, run: str) -> bool:
    """Return True for one plan step this tool writes for run ``run``: a target, a flag and the names derived from them."""
    if not isinstance(step, dict) or set(step) != {"target", "old", "staged", "backup"}:
        return False
    if not isinstance(step["old"], bool) or not isinstance(step["target"], str):
        return False
    return {**step_names(step["target"], run), "old": step["old"]} == step


def plan_steps(raw: bytes, names: list) -> list:
    """Return the steps of a plan this tool wrote for exactly the outputs ``names``; ValueError for any other plan."""
    refused = ValueError(f"{PLAN}: not a plan this tool wrote for {' and '.join(names)}; inspect it by hand")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except ValueError as exc:
        raise refused from exc
    if not isinstance(data, dict) or set(data) != {"schema", "run", "steps"} or data["schema"] != PLAN_SCHEMA:
        raise refused
    run, steps = data["run"], data["steps"]
    if not isinstance(run, str) or not RUN_ID.fullmatch(run) or not isinstance(steps, list):
        raise refused
    if not all(plan_step(step, run) for step in steps) or sorted(s["target"] for s in steps) != sorted(names):
        raise refused
    return steps


def read_plan(fd: int) -> bytes:
    """Return the bytes of the plan in the folder ``fd``, opened without following a link; ValueError past the bound."""
    handle = os.fdopen(os.open(PLAN, tree_walk.OPEN_FLAGS, dir_fd=fd), "rb")
    with handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError(f"{PLAN}: not a regular file")
        raw = handle.read(MAX_PLAN_BYTES + 1)
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError(f"{PLAN}: over {MAX_PLAN_BYTES} bytes")
    return raw


def leftover(name: str, targets: list) -> bool:
    """Return True for a name only this tool's publish leaves for ``targets``: a staged file, a backup, a plan's temporary file."""
    if PLAN_TMP.fullmatch(name):
        return True
    step = STEP_NAME.fullmatch(name)
    return bool(step) and step.group(1) in {target_tag(target) for target in targets}


def sweep(fd: int, targets: list) -> int:
    """Remove the regular files ``leftover`` names in the folder ``fd``; return how many were removed."""
    with os.scandir(fd) as listing:
        found = [(entry.name, entry.is_file(follow_symlinks=False)) for entry in itertools.islice(listing, MAX_SWEEP + 1)]
    if len(found) > MAX_SWEEP:
        raise ValueError(f"the output folder holds more than {MAX_SWEEP} entries; remove leftovers by hand")
    doomed = [name for name, regular in found if regular and leftover(name, targets)]
    for name in doomed:
        discard_at(fd, name)
    return len(doomed)


def recover(fd: int, names: list) -> str:
    """Put back the pair an unfinished run left, as its plan records it, then remove the publish leftovers."""
    said = []
    if present(fd, PLAN):
        steps = plan_steps(read_plan(fd), names)
        stuck = roll_back(fd, steps)
        if stuck:
            raise ValueError(f"could not put back {', '.join(stuck)}; {PLAN} stays")
        os.unlink(PLAN, dir_fd=fd)
        os.fsync(fd)
        said.append(f"put back {len(steps)} outputs")
    removed = sweep(fd, names)
    if removed:
        said.append(f"removed {removed} leftover files")
    return "; ".join(said) or "nothing to recover"


def recover_run(args: argparse.Namespace) -> str:
    """Check the output names, take the folder's lock and recover there."""
    names = output_names(args)
    with open_output_folder(output_folder(args)) as fd, hold_lock(fd):
        return recover(fd, names)


def run(args: argparse.Namespace) -> tuple:
    """Check the paths, take the lock, reconcile, publish both outputs as one pair; return (report, member rows)."""
    folder = check_paths(args)
    names = output_names(args)
    tree_walk.check_root(args.handoff)
    with open_output_folder(folder) as fd, hold_lock(fd):
        if present(fd, PLAN):
            raise ValueError(STOPPED)
        report, members, inputs, checks = reconcile(args.archive, args.handoff)
        receipt = receipt_text(members)
        data = receipt.encode("utf-8")
        report["receipt"] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        outputs = [(names[0], receipt), (names[1], json.dumps(report, indent=2, sort_keys=True) + "\n")]
        check_links(fd, outputs, inputs)
        publish(fd, outputs, lambda: still_same(args.handoff, checks))
    return report, members


def main(argv: list | None = None) -> int:
    """Parse arguments, reconcile (or recover) within RUN_SECONDS; return exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", type=pathlib.Path)
    parser.add_argument("--handoff", type=pathlib.Path, default=ROOT / "handoff")
    parser.add_argument("--members", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--recover", action="store_true",
                        help="put back the pair an unfinished run left, from the plan in the output folder")
    args = parser.parse_args(argv)
    if args.archive is None and not args.recover:
        parser.error("--archive is required unless --recover is given")
    if not tree_walk.can_alarm():
        print("reconcile: no run deadline here (needs setitimer in the main thread)", file=sys.stderr)
    try:
        with tree_walk.deadline(RUN_SECONDS, "the reconcile run", "real"):
            if args.recover:
                print(f"reconcile: {recover_run(args)}")
                return 0
            report, members = run(args)
    except READ_ERRORS as exc:
        print(f"error: {tree_walk.tsv_field(str(exc))}", file=sys.stderr)
        return 2
    print(json.dumps({"members": len(members), "sha256": report["archive"]["sha256"][:12]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

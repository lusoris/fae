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
  read and its sha256 is taken from that one handle, and a change to the
  file during the run (identity, size or times) fails it.
- A member name must be a plain relative path that every common disk
  stores as itself: no root, backslash, control character, ``<>:"|?*``,
  empty, ``.`` or ``..`` part, no part ending in a dot or space, and no
  Windows device name (``CON``, ``PRN``, ``AUX``, ``NUL``, ``COM1`` to
  ``COM9``, ``LPT1`` to ``LPT9`` and their superscript-digit forms, alone
  or before an extension, in any case). Names must stay apart after NFC
  normalisation and case folding, and no file member may sit where
  another member needs a folder (``R/a`` beside ``R/a/b``).
- ``manifest.json`` must be an object with a ``file_hashes`` object that
  maps names to strings, and no JSON object in it may repeat a key.
- Evidence files are listed and read through folder descriptors without
  following links (see ``tree_walk.py``); a link or special file in an
  evidence set is refused.
- ``--archive``, ``--members`` and ``--out`` must name three different files
  (by normalised, case-folded path, with links resolved, and by file
  identity). Both outputs must be in one folder, outside ``--handoff``,
  and neither may be a hard link to an evidence file.

The run stops with exit 2 past RUN_SECONDS of wall clock where a POSIX
interval timer is available, with a notice where it is not.

The receipt and report are published as one pair. A run first creates
the journal ``.reconcile.publish`` in the output folder exclusively, so a
second run on that folder exits 2 instead of interleaving with it. It
stages both texts beside their targets, writes the plan (each target,
whether it existed, its staged name) to the journal and flushes it,
hard-links each existing target to ``.<name>.publish-old``, renames the
staged files into place and removes the journal: removing the journal is
the commit. The deadline timer stops when the renames start, so a
deadline never cuts a publish in half. A failure before the commit puts
every target back from its backup (or removes a target that did not
exist) and removes the journal. A run killed before the commit leaves the
journal behind; the next run exits 2 and names ``--recover``, which puts
the earlier pair back as the journal records it. A backup with no
journal beside it is left from a committed run, and the next run removes
it. A file system without hard links can write new outputs but cannot
replace existing ones.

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
import stat
import sys
import unicodedata
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import PurePosixPath

SCHEMA = "fae.research.import-reconcile/1"
HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVIDENCE_SETS = ("recent", "recovered-early", "interrupted-XLVIII")
MAX_ENTRIES = 20_000
MAX_MEMBER_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_JOURNAL_BYTES = 64 * 1024
RUN_SECONDS = 600.0
TEXT_SUFFIXES = {".md", ".json", ".txt", ".py", ".csv", ".toml", ".yaml", ".yml"}
RECEIPT_HEADER = "name\tbytes\tsha256"
READ_ERRORS = (ValueError, OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError)
JOURNAL = ".reconcile.publish"
JOURNAL_SCHEMA = "fae.research.import-publish/1"
OLD_SUFFIX = ".publish-old"
BUSY = (f"{JOURNAL} exists in the output folder: another run is publishing there, or an earlier run stopped "
        "before it finished; when no other run is active, run again with --recover to put the earlier pair back")
WINDOWS_DEVICES = frozenset({"CON", "PRN", "AUX", "NUL",
                             *(f"{port}{digit}" for port in ("COM", "LPT") for digit in "123456789\u00b9\u00b2\u00b3")})
FORBIDDEN = frozenset('\\<>:"|?*\x7f') | frozenset(map(chr, range(32)))


def load_tree_walk():
    """Import the sibling tree_walk.py from this tracked folder (reused, not copied)."""
    sys.path.insert(0, str(HERE))
    try:
        import tree_walk  # noqa: PLC0415  (path set above)
    finally:
        sys.path.pop(0)
    return tree_walk


tree_walk = load_tree_walk()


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
    return part.split(".")[0].rstrip(" ").upper() not in WINDOWS_DEVICES


def plain_rel(name: str) -> bool:
    """Return True when ``name`` is a plain relative POSIX path of portable parts that stays one receipt field."""
    return bool(name) and not name.startswith("/") and all(portable_part(part) for part in name.split("/"))


def fold_key(name: str) -> str:
    """Return the key two names share when a case-blind disk would store them as one file: NFC form, case folded."""
    return unicodedata.normalize("NFC", name).casefold()


def safe_name(info: zipfile.ZipInfo) -> bool:
    """Return True when a member name (folder slash aside) is a plain relative path and not a link."""
    return not stat.S_ISLNK(info.external_attr >> 16) and plain_rel(info.filename.removesuffix("/"))


def check_shape(names: dict, files: set) -> None:
    """Raise ValueError when a file member sits where another member needs a folder (after NFC and case folding)."""
    for key, name in sorted(names.items()):
        parts = key.split("/")
        if any("/".join(parts[:end]) in files for end in range(1, len(parts))):
            raise ValueError(f"member below a file member: {name}")


def read_members(source) -> list:
    """Return sorted member rows of a ZIP (path or open handle); ValueError on unsafe, repeated or oversized input.

    Names repeat when equal after NFC composition and case folding, so two
    members that a case-blind disk would write to one file are refused.
    """
    rows, total, names, files = [], 0, {}, set()
    with zipfile.ZipFile(source) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError(f"too many members: {len(infos)}")
        for info in infos:
            if not safe_name(info):
                raise ValueError(f"unsafe member name: {info.filename}")
            key = fold_key(info.filename.removesuffix("/"))
            if key in names:
                raise ValueError(f"duplicate member name (ignoring case and Unicode form): {info.filename}")
            names[key] = info.filename
            if info.is_dir():
                continue
            files.add(key)
            total += info.file_size
            if info.file_size > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
                raise ValueError("uncompressed size limit exceeded")
            raw = zf.read(info)
            rows.append({"name": info.filename, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "raw": raw})
    check_shape(names, files)
    return sorted(rows, key=lambda row: row["name"])


def pin(info) -> tuple:
    """Return the identity, size and times of a status result, to tell whether a file changed."""
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_archive(archive: pathlib.Path) -> tuple:
    """Return (member rows, archive name, bytes and sha256), all read from one handle that must not change meanwhile."""
    handle, info = tree_walk.open_regular(archive)
    with handle:
        if not zipfile.is_zipfile(handle):
            raise ValueError(f"not a ZIP file: {archive.name}")
        rows = read_members(handle)
        handle.seek(0)
        size, digest = tree_walk.handle_digest(handle, info.st_size)
        after = os.fstat(handle.fileno())
    if size != info.st_size or pin(after) != pin(info):
        raise ValueError(f"{archive.name}: changed during the run")
    return rows, {"name": archive.name, "bytes": size, "sha256": digest}


def common_root(members: list) -> str:
    """Return the single top-level folder shared by all members, or ''."""
    tops = {PurePosixPath(row["name"]).parts[0] for row in members if "/" in row["name"]}
    flat = any("/" not in row["name"] for row in members)
    return f"{tops.pop()}/" if len(tops) == 1 and not flat else ""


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


def manifest_check(members: list, root: str) -> dict:
    """Compare the archive's own manifest.json file_hashes with the members."""
    by_rel = {row["name"][len(root):]: row for row in members}
    manifest = by_rel.get("manifest.json")
    if manifest is None:
        return {"present": False}
    listed = manifest_hashes(manifest["raw"])
    mismatched = sorted(rel for rel, sha in listed.items() if rel in by_rel and by_rel[rel]["sha256"] != sha)
    return {
        "present": True,
        "listed": len(listed),
        "matched": sum(1 for rel, sha in listed.items() if rel in by_rel and by_rel[rel]["sha256"] == sha),
        "mismatched": mismatched,
        "listed_not_in_archive": sorted(rel for rel in listed if rel not in by_rel),
        "in_archive_not_listed": sorted(rel for rel in by_rel if rel not in listed),
    }


def evidence_row(handoff: pathlib.Path, base: pathlib.Path, path: pathlib.Path, listed) -> dict:
    """Return one listed evidence file read from one checked handle: path, bytes, sha256, raw bytes, identity."""
    rel = path.relative_to(handoff).as_posix()
    if tree_walk.is_link(listed) or not stat.S_ISREG(listed.st_mode):
        raise ValueError(f"{rel}: a link or special file in the evidence is refused")
    if listed.st_size > MAX_MEMBER_BYTES:
        raise ValueError(f"{rel}: over {MAX_MEMBER_BYTES} bytes")
    handle, info = tree_walk.open_regular(path, listed, base)
    with handle:
        raw = handle.read(listed.st_size + 1)
    if len(raw) != listed.st_size:
        raise ValueError(f"{rel}: changed while reading")
    return {"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "raw": raw,
            "id": (info.st_dev, info.st_ino)}


def evidence_files(handoff: pathlib.Path, subset: str) -> list:
    """Return sorted rows for every file under one evidence set, none when the set is absent."""
    base = handoff / "evidence" / subset
    if not os.path.lexists(base):
        return []
    rows, total = [], 0
    for path, listed in tree_walk.entries(base, MAX_ENTRIES):
        if stat.S_ISDIR(listed.st_mode) and not tree_walk.is_link(listed):
            continue
        total += listed.st_size
        if total > MAX_TOTAL_BYTES:
            raise ValueError(f"evidence/{subset}: over {MAX_TOTAL_BYTES} bytes")
        rows.append(evidence_row(handoff, base, path, listed))
    return rows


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


def ids_in(texts: list, pattern: re.Pattern) -> set:
    """Return the identifiers found in a list of byte strings that decode as UTF-8."""
    found = set()
    for raw in texts[:MAX_ENTRIES]:
        try:
            found.update(pattern.findall(raw.decode("utf-8")))
        except UnicodeDecodeError:
            continue
    return found


def id_overlap(recent: list, members: list, pattern: re.Pattern) -> dict:
    """Count identifiers shared between the recent chain (its evidence rows) and the archive."""
    chain = [row["raw"] for row in recent if PurePosixPath(row["path"]).suffix in TEXT_SUFFIXES]
    archive = [row["raw"] for row in members if PurePosixPath(row["name"]).suffix in TEXT_SUFFIXES]
    left, right = ids_in(chain, pattern), ids_in(archive, pattern)
    return {"recent_chain": len(left), "archive": len(right), "shared": len(left & right),
            "recent_only": len(left - right), "archive_only": len(right - left)}


def reconcile(archive: pathlib.Path, handoff: pathlib.Path) -> tuple:
    """Return (report dict, member rows, identities of the evidence files read) for one archive."""
    members, pinned = read_archive(archive)
    root = common_root(members)
    by_sha, by_base = defaultdict(list), defaultdict(list)
    for row in members:
        by_sha[row["sha256"]].append(row["name"])
        by_base[PurePosixPath(row["name"]).name].append(row["name"])
    found = {name: evidence_files(handoff, name) for name in EVIDENCE_SETS}
    report = {
        "schema": SCHEMA,
        "archive": {**pinned, "members": len(members), "uncompressed_bytes": sum(r["bytes"] for r in members),
                    "root": root},
        "archive_manifest": manifest_check(members, root),
        "evidence": {name: compare_set(rows, by_sha, by_base, root) for name, rows in found.items()},
        "identifiers": id_overlap(found["recent"], members, handoff_id_pattern()),
    }
    return report, members, {row["id"] for rows in found.values() for row in rows}


def receipt_text(members: list) -> str:
    """Return the member receipt as TSV: name, bytes, sha256; ValueError if a name holds a tab, CR or LF."""
    broken = [r["name"] for r in members if any(ch in r["name"] for ch in "\t\r\n")]
    if broken:
        raise ValueError(f"member name would break a receipt row: {broken[0]!r}")
    lines = [RECEIPT_HEADER] + [f"{r['name']}\t{r['bytes']}\t{r['sha256']}" for r in members]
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
        raise ValueError("--members and --out must be in one folder (the pair is published under one journal there)")
    return pathlib.Path(folder)


def check_paths(args: argparse.Namespace) -> pathlib.Path:
    """Refuse aliased paths and outputs inside ``--handoff``; return the output folder."""
    named = {"--archive": args.archive, "--members": args.members, "--out": args.out}
    for (left, first), (right, second) in itertools.combinations(named.items(), 2):
        if tree_walk.same_target(first, second):
            raise ValueError(f"{left} and {right} name the same file")
    folder = output_folder(args)
    if inside(folder, args.handoff):
        raise ValueError("--members and --out must be outside --handoff")
    return folder


def check_links(outputs: list, inputs: set) -> None:
    """Raise ValueError when an existing output is a hard link to an evidence file that was read."""
    for target, _ in outputs:
        try:
            info = os.lstat(target)
        except FileNotFoundError:
            continue
        if (info.st_dev, info.st_ino) in inputs:
            raise ValueError(f"{target.name} is a hard link to a handoff evidence file")


def old_name(target: pathlib.Path) -> pathlib.Path:
    """Return the backup name of ``target`` while a publish runs: ``.<name>.publish-old`` beside it."""
    return target.parent / f".{target.name}{OLD_SUFFIX}"


def sync_folder(folder: pathlib.Path) -> None:
    """Flush a folder's entries to disk where a folder can be opened (POSIX); a no-op elsewhere."""
    if not hasattr(os, "O_DIRECTORY"):
        return
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def lock_journal(journal: pathlib.Path) -> int:
    """Create the journal exclusively and return its descriptor; ValueError when it already exists."""
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_BINARY", 0))
    try:
        return os.open(journal, flags, 0o600)
    except FileExistsError as exc:
        raise ValueError(BUSY) from exc


def existed(target: pathlib.Path) -> bool:
    """Return True when ``target`` is an existing regular file, False when absent; ValueError for anything else."""
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{target.name}: exists and is not a regular file")
    return True


def unstage(folder: pathlib.Path, plan: list) -> None:
    """Remove every staged file the plan names."""
    for step in plan:
        tree_walk.discard(folder / step["staged"])


def prepare(folder: pathlib.Path, outputs: list) -> list:
    """Stage each text beside its target and return the plan; a backup left by a committed run is removed first."""
    plan = []
    try:
        for target, text in outputs:
            tree_walk.discard(old_name(target))
            old = existed(target)
            staged = pathlib.Path(tree_walk.stage_text(target, text)).name
            plan.append({"target": target.name, "old": old, "staged": staged})
    except BaseException:
        unstage(folder, plan)
        raise
    return plan


def write_journal(fd: int, folder: pathlib.Path, plan: list) -> None:
    """Write the plan to the journal and flush it and its folder to disk."""
    data = json.dumps({"schema": JOURNAL_SCHEMA, "plan": plan}, sort_keys=True).encode()
    if os.write(fd, data) != len(data):
        raise OSError(f"{JOURNAL}: short write")
    os.fsync(fd)
    sync_folder(folder)


def commit(folder: pathlib.Path, plan: list, journal: pathlib.Path) -> None:
    """Stop the deadline, back up each existing target, rename each staged file into place, remove the journal."""
    tree_walk.stop_alarm()
    for step in plan:
        if step["old"]:
            os.link(folder / step["target"], old_name(folder / step["target"]))
    for step in plan:
        os.replace(folder / step["staged"], folder / step["target"])
    os.unlink(journal)


def roll_back(folder: pathlib.Path, plan: list) -> list:
    """Put every target back as the plan found it; return the names that could not be put back.

    Safe to repeat: a backup already moved back is gone and its target holds
    the old file again; a backup that is still a second name of its target
    (no rename reached it) is only removed.
    """
    tree_walk.stop_alarm()
    stuck = []
    for step in plan:
        target = folder / step["target"]
        try:
            if step["old"] and os.path.lexists(old_name(target)):
                os.replace(old_name(target), target)
                tree_walk.discard(old_name(target))
            elif not step["old"]:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(target)
        except OSError as exc:
            print(f"error: could not put back {target.name} ({tree_walk.tsv_field(str(exc))})", file=sys.stderr)
            stuck.append(target.name)
        tree_walk.discard(folder / step["staged"])
    return stuck


def undo(folder: pathlib.Path, plan: list, journal: pathlib.Path) -> None:
    """After a failed commit, roll back and remove the journal; a journal already gone means the pair was committed."""
    if not os.path.lexists(journal):
        return
    if roll_back(folder, plan):
        print(f"error: {JOURNAL} stays in the output folder; run again with --recover", file=sys.stderr)
        return
    tree_walk.discard(journal)


def publish(folder: pathlib.Path, outputs: list) -> None:
    """Publish the ``(target, text)`` outputs in ``folder`` as one pair through the journal (see the module docstring)."""
    journal = folder / JOURNAL
    fd = lock_journal(journal)
    plan = []
    try:
        try:
            plan = prepare(folder, outputs)
            write_journal(fd, folder, plan)
        finally:
            os.close(fd)
    except BaseException:
        unstage(folder, plan)
        tree_walk.discard(journal)
        raise
    try:
        commit(folder, plan, journal)
    except BaseException:
        undo(folder, plan, journal)
        raise
    with contextlib.suppress(OSError):
        sync_folder(folder)
    for step in plan:
        tree_walk.discard(old_name(folder / step["target"]))


def plan_step(step) -> bool:
    """Return True for one journal plan step this tool writes: two bare file names and a flag."""
    if not isinstance(step, dict) or set(step) != {"target", "old", "staged"} or not isinstance(step["old"], bool):
        return False
    return all(isinstance(step[key], str) and "/" not in step[key] and plain_rel(step[key]) for key in ("target", "staged"))


def journal_plan(raw: bytes) -> list:
    """Return the plan a journal holds ([] for an empty journal); ValueError unless this tool wrote it."""
    if not raw:
        return []
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    plan = data.get("plan") if isinstance(data, dict) and data.get("schema") == JOURNAL_SCHEMA else None
    if not isinstance(plan, list) or not all(plan_step(step) for step in plan):
        raise ValueError(f"{JOURNAL}: not a journal this tool wrote; inspect it by hand")
    return plan


def recover(folder: pathlib.Path) -> str:
    """Put back the pair an unfinished run left, as its journal records it, then remove the journal."""
    journal = folder / JOURNAL
    if not os.path.lexists(journal):
        return "nothing to recover"
    plan = journal_plan(tree_walk.read_regular(journal, MAX_JOURNAL_BYTES))
    stuck = roll_back(folder, plan)
    if stuck:
        raise ValueError(f"could not put back {', '.join(stuck)}; {JOURNAL} stays")
    os.unlink(journal)
    return f"put back {len(plan)} outputs"


def run(args: argparse.Namespace) -> tuple:
    """Check the paths, reconcile, publish both outputs as one pair; return (report, member rows)."""
    folder = check_paths(args)
    report, members, inputs = reconcile(args.archive, args.handoff)
    outputs = [(folder / args.members.name, receipt_text(members)),
               (folder / args.out.name, json.dumps(report, indent=2, sort_keys=True) + "\n")]
    check_links(outputs, inputs)
    publish(folder, outputs)
    return report, members


def main(argv: list | None = None) -> int:
    """Parse arguments, reconcile (or recover) within RUN_SECONDS; return exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", type=pathlib.Path)
    parser.add_argument("--handoff", type=pathlib.Path, default=ROOT / "handoff")
    parser.add_argument("--members", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--recover", action="store_true",
                        help="put back the pair an unfinished run left, from the journal in the output folder")
    args = parser.parse_args(argv)
    if args.archive is None and not args.recover:
        parser.error("--archive is required unless --recover is given")
    if not tree_walk.can_alarm():
        print("reconcile: no run deadline here (needs setitimer in the main thread)", file=sys.stderr)
    try:
        with tree_walk.deadline(RUN_SECONDS, "the reconcile run", "real"):
            if args.recover:
                print(f"reconcile: {recover(output_folder(args))}")
                return 0
            report, members = run(args)
    except READ_ERRORS as exc:
        print(f"error: {tree_walk.tsv_field(str(exc))}", file=sys.stderr)
        return 2
    print(json.dumps({"members": len(members), "sha256": report["archive"]["sha256"][:12]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

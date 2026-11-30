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
shared identifiers are counted, never merged. A member name must be a
plain relative path (no root, backslash, colon, NUL, tab, CR, LF, empty,
``.`` or ``..`` part) or the run exits 2 before any receipt is written.

Usage:
    python3 -I tools/research_import/reconcile.py --archive <zip>
        [--handoff <handoff dir>] --members <out.tsv> --out <out.json>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import stat
import sys
import zipfile
from collections import defaultdict
from pathlib import PurePosixPath

SCHEMA = "fae.research.import-reconcile/1"
ROOT = pathlib.Path(__file__).resolve().parents[2]
EVIDENCE_SETS = ("recent", "recovered-early", "interrupted-XLVIII")
MAX_ENTRIES = 20_000
MAX_MEMBER_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
TEXT_SUFFIXES = {".md", ".json", ".txt", ".py", ".csv", ".toml", ".yaml", ".yml"}
CHUNK = 1024 * 1024
RECEIPT_HEADER = "name\tbytes\tsha256"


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


def plain_rel(name: str) -> bool:
    """Return True when ``name`` is a plain relative POSIX path that stays one receipt field.

    Refused: a leading ``/``, a backslash, NUL, tab, CR or LF anywhere, and an
    empty, ``.``, ``..`` or colon-holding part.
    """
    if not name or name.startswith("/") or any(ch in name for ch in "\\\0\t\r\n"):
        return False
    return all(part not in ("", ".", "..") and ":" not in part for part in name.split("/"))


def safe_name(info: zipfile.ZipInfo) -> bool:
    """Return True when a member name (folder slash aside) is a plain relative path and not a link."""
    return not stat.S_ISLNK(info.external_attr >> 16) and plain_rel(info.filename.removesuffix("/"))


def file_sha256(path: pathlib.Path) -> str:
    """Return the sha256 hex digest of a file, read in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for _ in range(MAX_TOTAL_BYTES // CHUNK + 1):
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def read_members(archive: pathlib.Path) -> list:
    """Return sorted member rows; raise ValueError on unsafe or oversized input."""
    rows, total = [], 0
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError(f"too many members: {len(infos)}")
        for info in infos:
            if not safe_name(info):
                raise ValueError(f"unsafe member name: {info.filename}")
            if info.is_dir():
                continue
            total += info.file_size
            if info.file_size > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
                raise ValueError("uncompressed size limit exceeded")
            raw = zf.read(info)
            rows.append({"name": info.filename, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "raw": raw})
    return sorted(rows, key=lambda row: row["name"])


def common_root(members: list) -> str:
    """Return the single top-level folder shared by all members, or ''."""
    tops = {PurePosixPath(row["name"]).parts[0] for row in members if "/" in row["name"]}
    flat = any("/" not in row["name"] for row in members)
    return f"{tops.pop()}/" if len(tops) == 1 and not flat else ""


def manifest_check(members: list, root: str) -> dict:
    """Compare the archive's own manifest.json file_hashes with the members."""
    by_rel = {row["name"][len(root):]: row for row in members}
    manifest = by_rel.get("manifest.json")
    if manifest is None:
        return {"present": False}
    listed = json.loads(manifest["raw"].decode("utf-8")).get("file_hashes", {})
    mismatched = sorted(rel for rel, sha in listed.items() if rel in by_rel and by_rel[rel]["sha256"] != sha)
    return {
        "present": True,
        "listed": len(listed),
        "matched": sum(1 for rel, sha in listed.items() if rel in by_rel and by_rel[rel]["sha256"] == sha),
        "mismatched": mismatched,
        "listed_not_in_archive": sorted(rel for rel in listed if rel not in by_rel),
        "in_archive_not_listed": sorted(rel for rel in by_rel if rel not in listed),
    }


def evidence_files(handoff: pathlib.Path, subset: str) -> list:
    """Return sorted (relative path, bytes, sha256) rows under one evidence set."""
    base = handoff / "evidence" / subset
    paths = sorted(p for p in base.rglob("*") if p.is_file())[:MAX_ENTRIES] if base.is_dir() else []
    return [
        {"path": p.relative_to(handoff).as_posix(), "bytes": p.stat().st_size, "sha256": file_sha256(p)}
        for p in paths
    ]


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


def id_overlap(handoff: pathlib.Path, members: list, pattern: re.Pattern) -> dict:
    """Count identifiers shared between the recent chain and the archive."""
    base = handoff / "evidence" / "recent"
    chain = [p.read_bytes() for p in sorted(base.rglob("*"))[:MAX_ENTRIES] if p.is_file() and p.suffix in TEXT_SUFFIXES]
    archive = [row["raw"] for row in members if PurePosixPath(row["name"]).suffix in TEXT_SUFFIXES]
    left, right = ids_in(chain, pattern), ids_in(archive, pattern)
    return {"recent_chain": len(left), "archive": len(right), "shared": len(left & right),
            "recent_only": len(left - right), "archive_only": len(right - left)}


def reconcile(archive: pathlib.Path, handoff: pathlib.Path) -> tuple:
    """Return (report dict, member rows) for one archive."""
    members = read_members(archive)
    root = common_root(members)
    by_sha, by_base = defaultdict(list), defaultdict(list)
    for row in members:
        by_sha[row["sha256"]].append(row["name"])
        by_base[PurePosixPath(row["name"]).name].append(row["name"])
    sets = {name: compare_set(evidence_files(handoff, name), by_sha, by_base, root) for name in EVIDENCE_SETS}
    report = {
        "schema": SCHEMA,
        "archive": {"name": archive.name, "bytes": archive.stat().st_size, "sha256": file_sha256(archive),
                    "members": len(members), "uncompressed_bytes": sum(r["bytes"] for r in members),
                    "root": root},
        "archive_manifest": manifest_check(members, root),
        "evidence": sets,
        "identifiers": id_overlap(handoff, members, handoff_id_pattern()),
    }
    return report, members


def write_members(members: list, out: pathlib.Path) -> None:
    """Write the member receipt as TSV: name, bytes, sha256; ValueError before writing if a name holds a tab, CR or LF."""
    broken = [r["name"] for r in members if any(ch in r["name"] for ch in "\t\r\n")]
    if broken:
        raise ValueError(f"member name would break a receipt row: {broken[0]!r}")
    lines = [RECEIPT_HEADER] + [f"{r['name']}\t{r['bytes']}\t{r['sha256']}" for r in members]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list | None = None) -> int:
    """Parse arguments, reconcile, write the receipt and report; return exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", type=pathlib.Path, required=True)
    parser.add_argument("--handoff", type=pathlib.Path, default=ROOT / "handoff")
    parser.add_argument("--members", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    if not args.archive.is_file() or not zipfile.is_zipfile(args.archive):
        print(f"error: not a ZIP file: {args.archive.name}", file=sys.stderr)
        return 2
    try:
        report, members = reconcile(args.archive, args.handoff)
    except (ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    write_members(members, args.members)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"members": len(members), "sha256": report["archive"]["sha256"][:12]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read-only census of an installed Farming Simulator 25 (work package P01).

The census reads the Steam app manifest, the install tree, the SDK listing
and, when given, the game's user profile log. It writes JSON that names
what it found and which facts stay unknown. It never writes into the game
tree, never launches the game, and never copies game files or source.

Redaction is by allow-list: only the keys and log lines named below are
read. Absolute paths, account identifiers (the manifest's LastOwner),
licence keys (extraContent.xml), owned DLC names and settings are
never emitted; paid DLC is reported as a count only.

Usage:
    python3 -I tools/fs25_census/census.py --library <steam library root>
        [--profile <FS25 user directory>] [--out <file.json>]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys
# The Python 3.10 XML security notes describe ElementTree's external entity refusal and
# Expat's expansion protections. CPython 3.10.0 bundles Expat 2.4.1. The census rejects
# DTDs before parsing and feeds each size-checked XML file once.
import xml.etree.ElementTree as ET  # nosemgrep: use-defused-xml
import zipfile

SCHEMA = "fae.p01.census/1"
APPID = "2300320"
INSTALL_DIR = "Farming Simulator 25"
MAX_TEXT_BYTES = 8 * 1024 * 1024
MAX_LINES = 50_000
MAX_ENTRIES = 20_000
MAX_HEADER_LINES = 12

# Top-level AppState keys read from the manifest. Everything else,
# including LastOwner and the per-depot tables, is ignored.
MANIFEST_KEYS = {
    "appid": "appid",
    "name": "name",
    "buildid": "buildid",
    "TargetBuildID": "target_buildid",
    "StateFlags": "state_flags",
    "installdir": "installdir",
    "SizeOnDisk": "size_on_disk_bytes",
    "LastUpdated": "last_updated",
}
KV_LINE = re.compile(r'\s*"([^"]+)"\s+"([^"]*)"\s*')
GAME_HEADER = re.compile(r"Farming Simulator 25 \(([A-Za-z]+)\)\s*")
VERSION_NUMBER = r"(\d+\.\d+\.\d+\.\d+)"
LOG_VERSION = re.compile(rf"\s+Version: {VERSION_NUMBER}(?: b(\d+))?\s*")
LOG_GAME_VERSION = re.compile(rf"\s+Game-Version: {VERSION_NUMBER}\s*")
LOG_BUILD = re.compile(r"\s+Build-Id: b(\d+)\s*")
LOG_MODDESC = re.compile(r"\s+ModDesc Version: (\d+)\s*")
LOG_TIME = re.compile(r"\s+Time: (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*")
UNKNOWN = "unknown"


class CensusError(Exception):
    """Raised when a required input is missing or malformed."""


def read_text(path: pathlib.Path) -> str:
    """Return a bounded UTF-8 read of path, BOM stripped."""
    size = path.stat().st_size
    if size > MAX_TEXT_BYTES:
        raise CensusError(f"{path.name}: {size} bytes exceeds {MAX_TEXT_BYTES}")
    return path.read_text(encoding="utf-8-sig", errors="replace")


def reject_document_type(text: str) -> None:
    """Reject a DTD in the prolog, skipping whitespace, comments and processing instructions."""
    marker = "<!DOCTYPE"
    if marker not in text:
        return
    limit = len(text)
    offset = int(text.startswith("\ufeff"))
    # Each iteration advances at least one character within the document or stops.
    for _ in range(limit):
        if offset == limit:
            return
        if text[offset] in " \t\r\n":
            offset += 1
            continue
        if text.startswith(marker, offset):
            raise CensusError("XML document type declarations are not supported")
        if text.startswith("<!--", offset):
            opener, closer = "<!--", "-->"
        elif text.startswith("<?", offset):
            opener, closer = "<?", "?>"
        else:
            return
        end = text.find(closer, offset + len(opener))
        if end == -1:
            return
        offset = end + len(closer)


def read_xml(path: pathlib.Path) -> ET.Element:
    """Parse size-checked UTF-8 XML after checking its prolog for a DTD."""
    text = read_text(path)
    if "\0" in text:
        raise CensusError("XML input contains a NUL character")
    reject_document_type(text)
    # Expat must use the same encoding as the prolog check before it sees the text.
    return ET.fromstring(text, parser=ET.XMLParser(encoding="utf-8"))


def utc_from_epoch(value: str) -> str:
    """Format a Unix epoch string as ISO-8601 UTC, or unknown."""
    if not value.isdigit():
        return UNKNOWN
    stamp = dt.datetime.fromtimestamp(int(value), tz=dt.timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_manifest(text: str) -> dict:
    """Read the allow-listed top-level keys of an AppState manifest."""
    depth = 0
    found: dict = {}
    for line in text.splitlines()[:MAX_LINES]:
        stripped = line.strip()
        if stripped == "{":
            depth += 1
            continue
        if stripped == "}":
            depth -= 1
            continue
        match = KV_LINE.fullmatch(line)
        if depth == 1 and match and match.group(1) in MANIFEST_KEYS:
            found[MANIFEST_KEYS[match.group(1)]] = match.group(2)
    if found.get("appid") != APPID:
        raise CensusError(f"manifest appid is {found.get('appid')!r}, want {APPID}")
    if "size_on_disk_bytes" in found and found["size_on_disk_bytes"].isdigit():
        found["size_on_disk_bytes"] = int(found["size_on_disk_bytes"])
    found["last_updated_utc"] = utc_from_epoch(found.pop("last_updated", ""))
    return found


def sorted_names(path: pathlib.Path, suffix: str = "") -> list:
    """List entry names in a directory, optionally filtered by suffix."""
    if not path.is_dir():
        return []
    names = [p.name for p in list(path.iterdir())[:MAX_ENTRIES]]
    return sorted(n for n in names if n.endswith(suffix))


def map_dirs(path: pathlib.Path) -> list:
    """List the base map directories (map*) under data/maps."""
    if not path.is_dir():
        return []
    dirs = [p.name for p in list(path.iterdir())[:MAX_ENTRIES] if p.is_dir()]
    return sorted(n for n in dirs if n.startswith("map"))


def first_line(path: pathlib.Path) -> str:
    """Return the first line of a small text file, or unknown."""
    if not path.is_file():
        return UNKNOWN
    lines = read_text(path).splitlines()
    return lines[0].strip() if lines else UNKNOWN


def script_binding(path: pathlib.Path) -> dict:
    """Count engine script functions per category in scriptBinding.xml."""
    if not path.is_file():
        return {"present": False}
    root = read_xml(path)
    categories: dict = {}
    functions = root.findall("function")[:MAX_ENTRIES]
    for func in functions:
        cat = func.get("category", "") or "uncategorised"
        categories[cat] = categories.get(cat, 0) + 1
    return {
        "present": True,
        "functions": len(functions),
        "by_category": dict(sorted(categories.items())),
    }


def game_source(path: pathlib.Path) -> dict:
    """Count Lua files per script directory in gameSource.zip (names only)."""
    if not path.is_file():
        return {"present": False}
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()[:MAX_ENTRIES]
    dirs: dict = {}
    lua = 0
    for info in infos:
        parts = info.filename.split("/")
        if not info.filename.endswith(".lua"):
            continue
        lua += 1
        key = parts[2] if len(parts) > 3 and parts[:2] == ["dataS", "scripts"] else "other"
        dirs[key] = dirs.get(key, 0) + 1
    return {
        "present": True,
        "entries": len(infos),
        "lua_files": lua,
        "uncompressed_bytes": sum(i.file_size for i in infos),
        "lua_files_by_script_dir": dict(sorted(dirs.items())),
        "use": "local API reference only; never copied or redistributed",
    }


def named_elements(path: pathlib.Path, tag: str) -> list:
    """Return the sorted name attributes of all <tag> elements in an XML file."""
    if not path.is_file():
        return []
    root = read_xml(path)
    names = [e.get("name", "") for e in root.iter(tag)][:MAX_ENTRIES]
    return sorted(n for n in names if n)


def install_facts(game_dir: pathlib.Path) -> dict:
    """Collect version, maps, DLC and SDK facts from the install tree."""
    sdk = game_dir / "sdk"
    specs = named_elements(sdk / "xmlDoku" / "specializations.xml", "specialization")
    fill_types = named_elements(game_dir / "data" / "maps" / "maps_fillTypes.xml", "fillType")
    return {
        "version_file": first_line(game_dir / "VERSION"),
        "executables": sorted_names(game_dir, ".exe"),
        "dedicated_server_present": (game_dir / "dedicatedServer.exe").is_file(),
        "base_maps": map_dirs(game_dir / "data" / "maps"),
        "pdlc_count": len(sorted_names(game_dir / "pdlc", ".dlc")),
        "sdk": {
            "entries": sorted_names(sdk),
            "xml_docs": sorted_names(sdk / "xmlDoku", ".xml"),
            "script_binding": script_binding(sdk / "debugger" / "scriptBinding.xml"),
            "game_source": game_source(sdk / "debugger" / "gameSource.zip"),
            "specializations": {"count": len(specs), "names": specs},
        },
        "fill_types": {"count": len(fill_types), "names": fill_types},
    }


def log_header(text: str) -> dict:
    """Read the game header block of log.txt through allow-listed patterns."""
    lines = text.splitlines()[:MAX_LINES]
    for index, line in enumerate(lines):
        header = GAME_HEADER.fullmatch(line)
        if header:
            return header_fields(header.group(1), lines[index + 1 : index + 1 + MAX_HEADER_LINES])
    return {"game_header_found": False}


def header_fields(edition: str, block: list) -> dict:
    """Extract version, build, time and ModDesc version from a header block."""
    fields: dict = {"game_header_found": True, "edition": edition}
    # Prefer the explicit game version over a generic component version.
    game_version = None
    build_id = None
    for line in block:
        if not line.strip() or not line[0].isspace():
            break
        game_version = LOG_GAME_VERSION.fullmatch(line) or game_version
        build_id = LOG_BUILD.fullmatch(line) or build_id
        version = LOG_VERSION.fullmatch(line)
        moddesc = LOG_MODDESC.fullmatch(line)
        stamp = LOG_TIME.fullmatch(line)
        if version:
            fields["game_version"] = version.group(1)
            fields["game_build"] = version.group(2) or UNKNOWN
        elif moddesc:
            fields["moddesc_version"] = int(moddesc.group(1))
        elif stamp:
            fields["local_time"] = stamp.group(1)
    if game_version:
        fields["game_version"] = game_version.group(1)
        fields["game_build"] = build_id.group(1) if build_id else UNKNOWN
    return fields


def profile_facts(profile: pathlib.Path | None, installed_version: str) -> dict:
    """Collect log and directory counts from the user profile, if given."""
    if profile is None or not profile.is_dir():
        return {"present": False}
    log = profile / "log.txt"
    header = log_header(read_text(log)) if log.is_file() else {"game_header_found": False}
    observed = header.get("game_version", UNKNOWN)
    header["applies_to_installed_version"] = observed != UNKNOWN and observed == installed_version
    mods = profile / "mods"
    return {
        "present": True,
        "log": header,
        "mods_dir_entries": len(sorted_names(mods)) if mods.is_dir() else UNKNOWN,
        "savegame_slots": len([n for n in sorted_names(profile) if n.startswith("savegame")]),
    }


def unknowns(game: dict, profile: dict) -> list:
    """Name the facts this census could not observe for the installed build."""
    gaps = []
    log = profile.get("log", {})
    if not log.get("applies_to_installed_version") or "moddesc_version" not in log:
        gaps.append(
            "moddesc_version for installed version "
            f"{game['version_file']} (last observed: {log.get('moddesc_version', UNKNOWN)}"
            f" on {log.get('game_version', UNKNOWN)})"
        )
    gaps.extend(
        [
            "client/server role behaviour at runtime (needs a disposable save)",
            "native AI job types available in a running session",
            "mod script load order and event hooks on the installed build",
        ]
    )
    return gaps


def census(library: pathlib.Path, profile: pathlib.Path | None) -> dict:
    """Build the census document for one Steam library and profile."""
    apps = library / "steamapps"
    manifest_path = apps / f"appmanifest_{APPID}.acf"
    if not manifest_path.is_file():
        raise CensusError(f"no appmanifest_{APPID}.acf under the given library")
    manifest = parse_manifest(read_text(manifest_path))
    game_dir = apps / "common" / manifest.get("installdir", INSTALL_DIR)
    if not game_dir.is_dir():
        raise CensusError("install directory named by the manifest is missing")
    game = install_facts(game_dir)
    prof = profile_facts(profile, game["version_file"])
    return {
        "schema": SCHEMA,
        "generated_by": "tools/fs25_census/census.py",
        "manifest": manifest,
        "platform": {"proton_prefix_version": first_line(apps / "compatdata" / APPID / "version")},
        "install": game,
        "profile": prof,
        "unknown": unknowns(game, prof),
        "redaction": "allow-list read; no absolute paths, account ids, licence keys, DLC names or settings",
    }


def main(argv: list | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--library", required=True, type=pathlib.Path)
    parser.add_argument("--profile", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args(argv)
    try:
        doc = census(args.library, args.profile)
    except (CensusError, OSError, ET.ParseError, zipfile.BadZipFile) as exc:
        print(f"census: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(doc, indent=2, sort_keys=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Build the installable mod zip FS25_FAE.zip from the tar that pack.py captured from git archive.

The zip holds every file under ``mod/`` at its root, every ``lua/fae/*.lua`` under
``lua/fae/`` and the licence text ``LICENSES/EUPL-1.2.txt`` as ``LICENSE.txt``, read from
the committed tree in that tar, never from working files. The name carries no version
because the game takes the mod name from the file name. Entries are
sorted by name with timestamp 1980-01-01 00:00:00, mode 0644, create_system 3, deflate,
no directory entries and no extra fields; equal bytes hold for one commit packed with the
same zlib build.

Raises ``PackError`` for: no ``mod/modDesc.xml`` or no licence text; a symlink, submodule or other
non-regular entry at or under ``mod/``, ``lua/fae/`` or the licence path; two sources for one zip path; more than 512
entries or 64 MiB uncompressed; a ``modDesc.xml`` that exceeds 1 MiB, is not well-formed
UTF-8 XML, or contains a DOCTYPE or ENTITY declaration; a ``version`` that is not four
numeric parts, or whose first three parts differ from the tag version (cut before its first
``-`` or ``+``, so pre-release and build suffixes are ignored) when one is given; a
``sourceFile`` or ``iconFilename`` name the zip does not hold; a ``.lua`` file anywhere under
``lua/fae/`` that no ``sourceFile`` names.
"""

from __future__ import annotations

from pathlib import Path
import re
import stat
import tarfile
from typing import BinaryIO
from xml.etree import ElementTree
import zipfile

ZIP_NAME = "FS25_FAE.zip"
MOD_DIR = "mod"
LUA_DIR = "lua/fae"
DESC_NAME = "modDesc.xml"
LICENSE_SOURCE = "LICENSES/EUPL-1.2.txt"
LICENSE_NAME = "LICENSE.txt"
MAX_ENTRIES = 512
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_XML_BYTES = 1024 * 1024
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
ZIP_MODE = stat.S_IFREG | 0o644
ZIP_CREATE_SYSTEM_UNIX = 3
VERSION_PARTS_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+")
TAG_SUFFIX_RE = re.compile(r"[-+]")


class PackError(Exception):
    """Raised when release packing refuses an invalid argument, tree state, or command error."""


def _zip_path(rel: str) -> str | None:
    """Return the zip path for the licence text or a repository path under mod/ or lua/fae/, else None."""
    if rel == LICENSE_SOURCE:
        return LICENSE_NAME
    if rel.startswith(f"{MOD_DIR}/"):
        return rel[len(MOD_DIR) + 1:]
    if rel.startswith(f"{LUA_DIR}/"):
        return rel
    return None


def _is_zipped(rel: str) -> bool:
    """Return True for the licence text, every file under mod/ and the direct *.lua children of lua/fae/."""
    if rel == LICENSE_SOURCE or rel.startswith(f"{MOD_DIR}/"):
        return True
    return rel.endswith(".lua") and rel.rpartition("/")[0] == LUA_DIR


def _source_members(archive: tarfile.TarFile, prefix: str) -> dict[str, tarfile.TarInfo]:
    """Return {repository path: regular member} for mod/, lua/fae/ and the licence, refusing other entry types."""
    files: dict[str, tarfile.TarInfo] = {}
    directories: list[str] = []
    # One pass over the members; pack.py caps the tar at MAX_ARCHIVE_BYTES, 512 bytes or more each.
    for member in archive:
        rel = member.name.removeprefix(prefix)
        if rel not in (MOD_DIR, LUA_DIR) and _zip_path(rel) is None:
            continue
        if member.isdir():
            directories.append(rel)
        elif member.isreg() and rel not in (MOD_DIR, LUA_DIR):
            files[rel] = member
        else:
            raise PackError(f"mod source is not a regular file: {rel!r}")
    # A submodule appears as a directory with no file below it; Git trees hold no empty directories.
    parents: set[str] = set()
    for rel in files:  # bound: the members collected above
        parts = rel.split("/")
        parents.update("/".join(parts[:end]) for end in range(1, len(parts)))
    for rel in directories:  # bound: the members collected above
        if rel not in parents:
            raise PackError(f"mod source is not a regular file: {rel!r}")
    return files


def _select_entries(members: dict[str, tarfile.TarInfo]) -> dict[str, tarfile.TarInfo]:
    """Map zip paths to members, refusing duplicate paths and the entry and byte limits."""
    entries: dict[str, tarfile.TarInfo] = {}
    total = 0
    for rel, member in members.items():  # bound: the members of one capped tar
        path = _zip_path(rel)
        if path is None or not _is_zipped(rel):
            continue
        if path in entries:
            raise PackError(f"two sources for one mod zip path: {path!r}")
        entries[path] = member
        total += member.size
        if len(entries) > MAX_ENTRIES:
            raise PackError(f"mod zip exceeds {MAX_ENTRIES} entries")
        if total > MAX_TOTAL_BYTES:
            raise PackError(f"mod zip content exceeds {MAX_TOTAL_BYTES} bytes")
    return entries


def _read_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    """Return the bytes of one regular tar member, at most MAX_TOTAL_BYTES by the earlier check."""
    handle = archive.extractfile(member)
    # Not reachable here: extractfile returns None only for non-regular members, refused earlier.
    # Kept so the None in its return type is handled.
    if handle is None:
        raise PackError(f"cannot read mod source: {member.name!r}")
    with handle:
        return handle.read()


def _parse_desc(data: bytes) -> ElementTree.Element:
    """Parse modDesc.xml as UTF-8 XML after refusing oversize, DOCTYPE and ENTITY documents."""
    if len(data) > MAX_XML_BYTES:
        raise PackError(f"{DESC_NAME} exceeds {MAX_XML_BYTES} bytes")
    try:
        # Decode first: the declaration scan must see the same characters the parser sees.
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PackError(f"{DESC_NAME} is not UTF-8: {exc}") from exc
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise PackError(f"{DESC_NAME} contains a DOCTYPE or ENTITY declaration")
    try:
        return ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise PackError(f"{DESC_NAME} is not well-formed: {exc}") from exc


def _check_version(root: ElementTree.Element, tag_version: str | None) -> None:
    """Require one four-part numeric version matching tag_version when given.

    The first three parts must equal tag_version cut before its first '-' or '+'.
    """
    elements = root.findall("version")
    text = (elements[0].text or "") if len(elements) == 1 else ""
    if VERSION_PARTS_RE.fullmatch(text) is None:
        raise PackError(f"{DESC_NAME} needs one version of four numeric parts, got {text!r}")
    if tag_version is not None and text.rpartition(".")[0] != TAG_SUFFIX_RE.split(tag_version, maxsplit=1)[0]:
        raise PackError(f"{DESC_NAME} version {text} does not match tag version {tag_version!r}")


def _check_references(
    root: ElementTree.Element, entries: dict[str, tarfile.TarInfo], members: dict[str, tarfile.TarInfo],
) -> None:
    """Require every named file to be a zip entry and every lua/fae .lua file to be a sourceFile."""
    sources = [node.get("filename", "") for node in root.findall("extraSourceFiles/sourceFile")]
    icons = [node.text or "" for node in root.findall("iconFilename")]
    for name in [*sources, *icons]:  # bound: elements of a document of at most MAX_XML_BYTES
        if name not in entries:
            raise PackError(f"{DESC_NAME} names a file the mod zip does not hold: {name!r}")
    named = set(sources)
    for rel in sorted(members):  # bound: the members of one capped tar
        if rel.startswith(f"{LUA_DIR}/") and rel.endswith(".lua") and rel not in named:
            raise PackError(f"no sourceFile in {DESC_NAME} names {rel!r}")


def _write_zip(files: dict[str, bytes], dest: Path) -> None:
    """Write files to dest as a zip with sorted names and fixed per-entry metadata."""
    with zipfile.ZipFile(dest, "w") as archive:
        for name in sorted(files):  # bound: MAX_ENTRIES
            info = zipfile.ZipInfo(name, date_time=ZIP_TIMESTAMP)
            info.create_system = ZIP_CREATE_SYSTEM_UNIX
            info.external_attr = ZIP_MODE << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name], compresslevel=9)


def write_mod_zip(tar_tmp: BinaryIO, prefix: str, tag_version: str | None, dest: Path) -> None:
    """Build the mod zip at dest from the git archive tar in tar_tmp and rewind tar_tmp.

    prefix is the archive's --prefix value; tag_version is the release version on a tag
    build, or None to skip the version comparison.
    """
    try:
        tar_tmp.seek(0)
        with tarfile.open(fileobj=tar_tmp, mode="r:") as archive:
            members = _source_members(archive, prefix)
            if f"{MOD_DIR}/{DESC_NAME}" not in members:
                raise PackError(f"no {MOD_DIR}/{DESC_NAME} in the committed tree")
            if LICENSE_SOURCE not in members:
                raise PackError(f"no {LICENSE_SOURCE} in the committed tree")
            entries = _select_entries(members)
            # At most MAX_ENTRIES reads, MAX_TOTAL_BYTES in total.
            files = {name: _read_member(archive, member) for name, member in entries.items()}
        tar_tmp.seek(0)
        root = _parse_desc(files[DESC_NAME])
        _check_version(root, tag_version)
        _check_references(root, entries, members)
        _write_zip(files, dest)
    except (OSError, tarfile.TarError, ValueError) as exc:
        raise PackError(f"cannot build {ZIP_NAME}: {exc}") from exc

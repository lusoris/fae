# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Build the installable mod zip FS25_BullShift.zip from the tar that pack.py captured from git archive.

The zip holds every file under ``mod/`` at its root, every ``lua/bullshift/*.lua`` under
``lua/bullshift/`` and the licence text ``LICENSES/EUPL-1.2.txt`` as ``LICENSE.txt``, read from
the committed tree in that tar, never from working files. The name carries no version
because the game takes the mod name from the file name. Entries are
sorted by name with timestamp 1980-01-01 00:00:00, mode 0644, create_system 3, deflate,
no directory entries and no extra fields; equal bytes hold for one commit packed with the
same zlib build.

Raises ``PackError`` for: no ``mod/modDesc.xml`` or no licence text; a symlink, submodule or other
non-regular entry at or under ``mod/``, ``lua/bullshift/`` or the licence path; a ``.lua`` file in a folder below
``lua/bullshift/``, which the zip would drop; two sources for one zip path; more than 512 entries or 64 MiB uncompressed.

The content of ``modDesc.xml`` is not read here: ``release_pack/mod_desc.py`` checks it on the packed zip, so
that this module, and with it pack.py in the signing job, needs the standard library only.
"""

from __future__ import annotations

from pathlib import Path
import stat
import tarfile
from typing import BinaryIO
import zipfile

ZIP_NAME = "FS25_BullShift.zip"
MOD_DIR = "mod"
LUA_DIR = "lua/bullshift"
DESC_NAME = "modDesc.xml"
LICENSE_SOURCE = "LICENSES/EUPL-1.2.txt"
LICENSE_NAME = "LICENSE.txt"
MAX_ENTRIES = 512
MAX_TOTAL_BYTES = 64 * 1024 * 1024
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
ZIP_MODE = stat.S_IFREG | 0o644
ZIP_CREATE_SYSTEM_UNIX = 3


class PackError(Exception):
    """Raised when release packing refuses an invalid argument, tree state, or command error."""


def _zip_path(rel: str) -> str | None:
    """Return the zip path for the licence text or a repository path under mod/ or lua/bullshift/, else None."""
    if rel == LICENSE_SOURCE:
        return LICENSE_NAME
    if rel.startswith(f"{MOD_DIR}/"):
        return rel[len(MOD_DIR) + 1:]
    if rel.startswith(f"{LUA_DIR}/"):
        return rel
    return None


def _is_zipped(rel: str) -> bool:
    """Return True for the licence text, every file under mod/ and the direct *.lua children of lua/bullshift/."""
    if rel == LICENSE_SOURCE or rel.startswith(f"{MOD_DIR}/"):
        return True
    return rel.endswith(".lua") and rel.rpartition("/")[0] == LUA_DIR


def _source_members(archive: tarfile.TarFile, prefix: str) -> dict[str, tarfile.TarInfo]:
    """Return {repository path: regular member} for mod/, lua/bullshift/ and the licence, refusing other entry types."""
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
    """Map zip paths to members, refusing nested scripts, duplicate paths and both limits."""
    entries: dict[str, tarfile.TarInfo] = {}
    total = 0
    for rel, member in members.items():  # bound: the members of one capped tar
        path = _zip_path(rel)
        if path is None:
            continue
        if not _is_zipped(rel):
            if rel.endswith(".lua"):
                raise PackError(f"the mod zip holds {LUA_DIR}/*.lua only and would drop the nested script {rel!r}")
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


def _write_zip(files: dict[str, bytes], dest: Path) -> None:
    """Write files to dest as a zip with sorted names and fixed per-entry metadata."""
    with zipfile.ZipFile(dest, "w") as archive:
        for name in sorted(files):  # bound: MAX_ENTRIES
            info = zipfile.ZipInfo(name, date_time=ZIP_TIMESTAMP)
            info.create_system = ZIP_CREATE_SYSTEM_UNIX
            info.external_attr = ZIP_MODE << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name], compresslevel=9)


def write_mod_zip(tar_tmp: BinaryIO, prefix: str, dest: Path) -> None:
    """Build the mod zip at dest from the git archive tar in tar_tmp and rewind tar_tmp.

    prefix is the archive's --prefix value.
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
        _write_zip(files, dest)
    except (OSError, tarfile.TarError, ValueError) as exc:
        raise PackError(f"cannot build {ZIP_NAME}: {exc}") from exc

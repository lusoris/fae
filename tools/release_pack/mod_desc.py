#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check modDesc.xml inside a packed mod zip: ``python3 -I tools/release_pack/mod_desc.py <FS25_BullShift.zip>``.

This is apart from mod_zip.py so that the XML dependency stays out of the job that signs the release:
.github/workflows/release-build.yml runs it in a job that holds contents: read only.

Refuses: a path that is not a readable zip; more than 512 entries; no ``modDesc.xml``; a ``modDesc.xml``
that exceeds 1 MiB, is not well-formed UTF-8 XML, or contains a DOCTYPE or ENTITY declaration (refused by a
text scan and again by the parser); a ``version`` that is not four numeric parts, or, when ``GITHUB_REF_NAME``
is set, whose first three parts differ from the tag version pack.py resolves from it (cut before its first
``-`` or ``+``, so pre-release and build suffixes are ignored); a ``sourceFile`` or ``iconFilename`` name the
zip does not hold; a ``lua/bullshift/`` ``.lua`` entry that no ``sourceFile`` names.

Exit 0 with one line on success; exit 2 with one ``release-pack: <reason>`` line on stderr on refusal.
``modDesc.xml`` is parsed by defusedxml (pinned in .config/release/requirements.txt); without it the import of
this module raises ``ModuleNotFoundError``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import os
from pathlib import Path
import re
import sys
from typing import Protocol
import zipfile
import zlib

from defusedxml import DefusedXmlException, ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from release_pack import mod_zip, pack
finally:
    sys.path.pop(0)

PackError = mod_zip.PackError
DESC_NAME = mod_zip.DESC_NAME
MAX_XML_BYTES = 1024 * 1024
VERSION_PARTS_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+")
TAG_SUFFIX_RE = re.compile(r"[-+]")
DECLARATION_MARKERS = ("<!DOCTYPE", "<!ENTITY")


class _Element(Protocol):
    """The part of a parsed element read here; defusedxml exports no Element type."""

    text: str | None

    def get(self, key: str, default: str) -> str:
        """Return the attribute named key, else default."""

    def findall(self, path: str) -> list[_Element]:
        """Return the elements matching path."""


def _read_zip(path: Path) -> tuple[frozenset[str], bytes]:
    """Return the entry names of the zip at path and the bytes of its modDesc.xml, at most MAX_XML_BYTES + 1."""
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > mod_zip.MAX_ENTRIES:
                raise PackError(f"mod zip exceeds {mod_zip.MAX_ENTRIES} entries")
            names = frozenset(info.filename for info in infos)
            if DESC_NAME not in names:
                raise PackError(f"no {DESC_NAME} in the mod zip")
            info = archive.getinfo(DESC_NAME)
            if info.file_size > MAX_XML_BYTES:
                raise PackError(f"{DESC_NAME} exceeds {MAX_XML_BYTES} bytes")
            with archive.open(info) as handle:
                data = handle.read(MAX_XML_BYTES + 1)
    except (OSError, EOFError, RuntimeError, NotImplementedError, ValueError, zipfile.BadZipFile, zlib.error) as exc:
        raise PackError(f"cannot read mod zip {path.name!r}: {exc}") from exc
    return names, data


def _parse_desc(data: bytes) -> _Element:
    """Parse modDesc.xml as UTF-8 XML after refusing oversize, DOCTYPE and ENTITY documents."""
    if len(data) > MAX_XML_BYTES:
        raise PackError(f"{DESC_NAME} exceeds {MAX_XML_BYTES} bytes")
    try:
        # Decode first: the declaration scan must see the same characters the parser sees.
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PackError(f"{DESC_NAME} is not UTF-8: {exc}") from exc
    if any(marker in text for marker in DECLARATION_MARKERS):  # bound: two markers
        raise PackError(f"{DESC_NAME} contains a DOCTYPE or ENTITY declaration")
    try:
        return ElementTree.fromstring(text, forbid_dtd=True)
    except ElementTree.ParseError as exc:
        raise PackError(f"{DESC_NAME} is not well-formed: {exc}") from exc
    except DefusedXmlException as exc:
        raise PackError(f"{DESC_NAME} holds a forbidden XML construct: {exc}") from exc


def _check_version(root: _Element, tag_version: str | None) -> None:
    """Require one four-part numeric version matching tag_version when given.

    The first three parts must equal tag_version cut before its first '-' or '+'.
    """
    elements = root.findall("version")
    text = (elements[0].text or "") if len(elements) == 1 else ""
    if VERSION_PARTS_RE.fullmatch(text) is None:
        raise PackError(f"{DESC_NAME} needs one version of four numeric parts, got {text!r}")
    if tag_version is not None and text.rpartition(".")[0] != TAG_SUFFIX_RE.split(tag_version, maxsplit=1)[0]:
        raise PackError(f"{DESC_NAME} version {text} does not match tag version {tag_version!r}")


def _check_references(root: _Element, names: frozenset[str]) -> None:
    """Require every named file to be a zip entry and every lua/bullshift .lua entry to be a sourceFile."""
    sources = [node.get("filename", "") for node in root.findall("extraSourceFiles/sourceFile")]
    icons = [node.text or "" for node in root.findall("iconFilename")]
    for name in [*sources, *icons]:  # bound: elements of a document of at most MAX_XML_BYTES
        if name not in names:
            raise PackError(f"{DESC_NAME} names a file the mod zip does not hold: {name!r}")
    named = set(sources)
    for rel in sorted(names):  # bound: MAX_ENTRIES
        if rel.startswith(f"{mod_zip.LUA_DIR}/") and rel.endswith(".lua") and rel not in named:
            raise PackError(f"no sourceFile in {DESC_NAME} names {rel!r}")


def check_mod_zip(path: Path, environ: Mapping[str, str]) -> None:
    """Refuse the zip at path when its modDesc.xml fails a check named in the module docstring."""
    # pack.py's rule; the commit argument only serves a run without GITHUB_REF_NAME, which compares nothing.
    tag_version = pack.resolve_version("", environ) if "GITHUB_REF_NAME" in environ else None
    names, data = _read_zip(path)
    root = _parse_desc(data)
    _check_version(root, tag_version)
    _check_references(root, names)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning 0 on success or 2 with one 'release-pack: ' stderr line."""
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        if len(args) != 1:
            raise PackError("usage: mod_desc.py <mod zip>")
        check_mod_zip(Path(args[0]), os.environ)
    except PackError as exc:
        sys.stderr.write(pack.format_error_line(str(exc)))
        return 2
    sys.stdout.write(f"mod description ok: {DESC_NAME}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

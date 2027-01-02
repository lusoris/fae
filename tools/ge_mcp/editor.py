# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Install the ge-mcp editor scripts and run GIANTS Editor as a systemd user unit.

``install`` captures the upstream poller (``lua/ge_mcp_poller.lua``) from the
git-ignored checkout, verifies its bytes against ``pin.json``, and copies it and the bullshift wrapper
``tools/ge_mcp/editor/bullshift_ge_mcp_autoload.lua`` into the editor's
``scripts`` folder. The wrapper is marked ``AlwaysLoaded``, so the editor
runs it at every start. It arms nothing while it loads; it registers one
scene-open listener, which sources the poller each time a scene opens, so
the Scripts > GE-MCP Bridge click is gone.

``scene --new NAME`` writes an empty i3D 1.6 scene skeleton (Asset, Files,
Materials, Shapes, Scene; no Export element) to
``.cache/bullshift-scenes/NAME.i3d`` in this checkout, the git-ignored folder
``start`` opens scenes from, so a fresh checkout needs no hand-saved scene.
NAME is 1 to 64 ASCII letters, digits, ``_`` and ``-``, starting with a
letter or digit, with an optional ``.i3d``; a Windows device name is refused.
It requires O_TMPFILE and links the unnamed output through /proc/self/fd
without replacing or unlinking any entry. It follows symlinks to the
checkout root and opens each scene folder component without following
symlinks. It checks whether the checkout path still leads to the opened
folder before the link and again after closing the linked output. A close
failure after linking reports ``CLOSE_AFTER_LINK`` and skips the post-link
folder check. A mismatch after linking leaves the linked entry untouched.
Replacement of the linked name and in-place modification or truncation of
the linked file after linking go undetected. A folder move during or after
the final check can go undetected.
The command resolves the home folder before scene setup and refuses if
resolution fails.
The command needs no editor, settings, pin or lock.

The scene AST test checks call spellings in the bodies of cmd_scene and its
listed helpers and refuses bindings of allow-listed names and namespaces,
including parameters. For getattr, it requires os, an uppercase string
literal and an optional constant default. Its scope excludes module-level
code, code reached through passed-in objects and main()'s home lookup
before cmd_scene.

``start --scene PATH`` (Linux host, Proton through umu-run) starts the
editor in the systemd user unit ``bullshift-giants-editor`` with one ``.i3d``
scene inside this checkout, then waits for a fresh ``[GE-MCP] bridge
armed`` line with the update loop playing. Before the unit starts, the
previous ``editor_log.txt`` moves to ``editor_log.bullshift-prev.txt``, so every
armed line read after that comes from this start. A failed, interrupted or
terminated start stops the unit again, and a SIGTERM during that cleanup
waits until the stop request was sent. ``stop`` stops the unit; ``status``
reports the unit, the installed scripts and the last armed line. ``install``, ``start`` and
``stop`` take one lifecycle lock per user (``bullshift-giants-editor.lock`` in
``/run/user/<uid>``) and refuse while another holds it or without that
folder.

Trust boundary: the editor runs every ``AlwaysLoaded`` script in
``AppData/scripts`` unchecked, and that folder is writable by the same
user, so a hash check inside it would be no barrier. This tool checks the
installed scripts against the pin before each start and again once the
poller armed (a mismatch stops the unit), and ``status`` reports them.

Settings: ``BULLSHIFT_GE_APPDATA`` (as for the launcher), optional
``BULLSHIFT_GE_PROTONPATH`` or ``BULLSHIFT_GE_PROTON`` (a Proton folder name looked up
in the Steam libraries, default ``Proton 10.0``). A systemd user service
inherits the user manager's environment, so the unit runs ``env -i``
first: only WINEPREFIX, PROTONPATH and the variables in ``PASS_ENV``
reach the editor. Commands write a JSON report to stdout with the home folder
and Steam IDs masked. EPIPE from writing the report is suppressed. For
scene --new with buffered stdout and a closed pipe, the flush at interpreter
shutdown raises BrokenPipeError and the process exits 120. With unbuffered
stdout and a closed pipe, the report is absent and the command keeps its
exit status, including 0 on success.
Exit 1 on a refusal, a failed wait or a failed file or systemctl call, 143
on SIGTERM during start. Argparse usage errors exit 2
with a message on stderr and no JSON report. Argparse help prints to stdout and exits 0.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import functools
import importlib.util
import itertools
import json
import math
import os
import re
import shutil
import signal
import stat
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET  # nosemgrep: use-defused-xml
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import BinaryIO

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
UNIT = "bullshift-giants-editor"
POLLER_REL = "lua/ge_mcp_poller.lua"
WRAPPER = HERE / "editor" / "bullshift_ge_mcp_autoload.lua"
ARMED = "[GE-MCP] bridge armed"
PLAYING = "loop playing=true"
ARMED_RECORD = re.compile(
    rb"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{3})? )?"
    rb"(?:Info: )?\[GE-MCP\] bridge armed\. listener id=-?[0-9]+  loop playing=(?:true|false|nil)"
)
APPDATA_NAME = re.compile(r"GIANTS Editor 64bit (\d+(?:\.\d+){1,3})")
VDF_PATH = re.compile(r'^[ \t]*"path"[ \t]*"([^"\r\n]+)"', re.MULTILINE)
PASS_ENV = (
    "HOME", "PATH", "USER", "LANG", "DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
    "VK_DRIVER_FILES", "DXVK_FILTER_DEVICE_NAME", "VKD3D_FILTER_DEVICE_NAME", "PROTON_LOG", "PROTON_LOG_DIR",
)
DEFAULT_PROTON = "Proton 10.0"
PROTON_NOT_FOUND = "BULLSHIFT_GE_PROTON was not found in the Steam libraries; install it or set BULLSHIFT_GE_PROTONPATH"
DEFAULT_WAIT = 240
MAX_WAIT = 3600
POLL_S = 2
SYSTEMCTL_TIMEOUT = 60
# systemd-run --expand-environment=no is "Added in version 254" (systemd-run(1)).
MIN_SYSTEMD = 254
# One launcher name serves the version preflight and the launch, so both resolve the same executable.
LAUNCHER = "systemd-run"
SYSTEMD_VERSION = re.compile(r"systemd ([0-9]{1,6})(?: |\Z)")
SIGTERM_EXIT = 143
MAX_LIBRARIES = 32
MAX_READ = 8 * 1024 * 1024
CHUNK = 1024 * 1024
MAX_CHUNKS = 64
MAX_LINE = 64 * 1024
LOG_NAME = "editor_log.txt"
PREV_LOG_NAME = "editor_log.bullshift-prev.txt"
VDF_NAME = "libraryfolders.vdf"
LOCK_NAME = "bullshift-giants-editor.lock"
USER_RUNTIME_BASE = Path("/run/user")
INSTALLED = {"poller": "ok", "wrapper": "ok"}
# systemctl is-active prints one state word; an unknown or collected unit
# prints "inactive". No word at all (no user bus, a failed query) is no answer.
ACTIVE_STATES = frozenset({"active", "reloading", "activating", "deactivating", "refreshing"})
# Running unit states that count as ready; activating and deactivating are transitions.
READY_STATES = frozenset({"active", "reloading", "refreshing"})
INACTIVE_STATES = frozenset({"inactive", "failed"})
SCENE_DIR = (".cache", "bullshift-scenes")
SCENE_STEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
WINDOWS_DEVICES = frozenset({"CON", "PRN", "AUX", "NUL", *(f"{dev}{n}" for dev in ("COM", "LPT") for n in range(10))})
SCENE_PARTS = ("Asset", "Files", "Materials", "Shapes", "Scene")
DIR_OPEN = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
SCENE_STAT = os.stat
SCENE_FD_CALLS = frozenset({os.open, os.stat, os.mkdir, os.link})
MOVED_FOLDER = "the checkout path .cache/bullshift-scenes no longer leads to the folder scene --new opened"
MOVED_AFTER_LINK = f"{MOVED_FOLDER}; the scene was linked in the opened folder and left there"
NO_TMPFILE = (
    "scene --new needs O_TMPFILE in .cache/bullshift-scenes, which this platform or filesystem does not support; "
    "no scene was created"
)
CLOSE_AFTER_LINK = "the scene was linked, but closing its file failed; check its contents"
UNCHECKED_BEFORE = (
    "could not check that the scene folder .cache/bullshift-scenes is still in the checkout; no scene was created"
)
UNCHECKED_AFTER = (
    "the scene was linked, but whether the scene folder .cache/bullshift-scenes is still in the checkout could not be checked"
)
I3D_VERSION = "1.6"
I3D_SCHEMA = "http://i3d.giants.ch/schema/i3d-1.6.xsd"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
XML_HEAD = '<?xml version="1.0" encoding="iso-8859-1"?>\n'

class Terminated(BaseException):
    """SIGTERM arrived during start or its cleanup; outcome holds the stop result."""

    outcome: str = ""

    def diagnostic(self) -> str:
        """Return one line naming the termination and, once known, the unit stop outcome."""
        head = "editor start terminated by SIGTERM"
        return " ".join((f"{head}; {self.outcome}" if self.outcome else head).splitlines())


# Load fetch.py by path once; fetch.load_sibling is the one loader for the other siblings.
_FETCH = importlib.util.spec_from_file_location("ge_mcp_fetch", HERE / "fetch.py")
fetch = importlib.util.module_from_spec(_FETCH)
_FETCH.loader.exec_module(fetch)
launch = fetch.launch
emit = launch.emit
emit_error = emit.error
_read_before = launch._read_before
pinlib = fetch.pinlib
Runner = fetch.Runner


class EditorError(pinlib.DiagnosticError):
    """A refusal: settings, checkout, scene, scripts or unit state are wrong."""


def appdata_from_env(environ: Mapping[str, str]) -> Path:
    """Return the editor AppData folder from BULLSHIFT_GE_APPDATA, as the launcher reads it.

    Only BULLSHIFT_GE_APPDATA is read: the editor commands never use the game
    folder, so a stale BULLSHIFT_GE_GAME_DIR does not block them.
    """
    try:
        return launch.require_appdata(environ)
    except launch.LaunchError as exc:
        raise EditorError(f"{exc.diagnostic}") from exc


def editor_exe(prefix: Path, appdata: Path) -> Path:
    """Return editor.exe of the version the AppData folder name carries."""
    match = APPDATA_NAME.fullmatch(appdata.name)
    if match is None:
        raise EditorError("BULLSHIFT_GE_APPDATA folder name carries no editor version")
    exe = prefix / "drive_c" / "Program Files" / "GIANTS Software" / f"GIANTS_Editor_{match.group(1)}" / "editor.exe"
    if not exe.is_file():
        raise EditorError("no editor.exe for the AppData version in the Wine prefix")
    return exe


def wine_prefix(appdata: Path) -> Path:
    """Return the Wine prefix that holds the AppData folder."""
    prefix = launch.find_prefix(appdata)
    if prefix is None:
        raise EditorError("BULLSHIFT_GE_APPDATA is not inside a Wine prefix (drive_c next to dosdevices)")
    return prefix


def windows_path(path: Path, prefix: Path) -> str:
    """Return the editor's view of a host path through drive Z:, which must map to /."""
    if "\\" in str(path):
        raise EditorError("the scene path must not contain '\\'")
    if (prefix / "dosdevices" / "z:").resolve(strict=False) != Path("/"):
        raise EditorError("the Wine prefix maps no Z: drive to /")
    return "Z:" + str(path).replace("/", "\\")


def bullshift_scene(raw: str, root: Path) -> Path:
    """Return the resolved scene path when it is an existing .i3d file inside the bullshift checkout."""
    try:
        resolved = Path(raw).expanduser().absolute().resolve(strict=False)
        exists = resolved.is_file()
    except (OSError, RuntimeError) as exc:
        raise EditorError(f"cannot resolve the scene file: {pinlib.error_kind(exc)}") from exc
    if resolved.suffix.lower() != ".i3d":
        raise EditorError("the scene must be an .i3d file")
    if not exists:
        raise EditorError("the scene file does not exist")
    if not launch.inside(resolved, root):
        raise EditorError("the scene lies outside the bullshift checkout; only bullshift-owned scenes are opened")
    return resolved


def scene_stem(name: str) -> str:
    """Return the scene name without .i3d; refuse names that are no plain file name on Linux and Windows."""
    stem = name[:-4] if name.lower().endswith(".i3d") else name
    if SCENE_STEM.fullmatch(stem) is None:
        raise EditorError(
            "the scene name must be 1 to 64 ASCII letters, digits, _ or -, starting with a letter or digit"
        )
    if stem.upper() in WINDOWS_DEVICES:
        raise EditorError(f"the scene name {stem!r} is a Windows device name")
    return stem


def _close_after_error(fd: int) -> None:
    """Close the descriptor, suppressing OSError during cleanup of an earlier error."""
    with contextlib.suppress(OSError):
        os.close(fd)


def scene_folder(root: Path) -> int:
    """Open and return the descriptor for .cache/bullshift-scenes in the checkout.

    Require SCENE_FD_CALLS in os.supports_dir_fd and os.stat in os.supports_follow_symlinks before
    opening root (following symlinks to root, refusing on open failure). Use the parent descriptor
    for os.stat(..., follow_symlinks=False), mkdir and O_NOFOLLOW open. Refuse symlinks. ENOENT lets
    setup proceed to mkdir; other stat, mkdir, open or parent-close errors close the held descriptor
    and give a setup refusal with the part and error kind. Setup runs before any O_TMPFILE check, so
    a refusal can leave folders.
    """
    if not SCENE_FD_CALLS <= os.supports_dir_fd or SCENE_STAT not in os.supports_follow_symlinks:
        raise EditorError("scene --new needs dir_fd file calls, which this platform lacks")
    try:
        fd = os.open(root, DIR_OPEN)
    except OSError as exc:
        raise EditorError(f"cannot open the bullshift checkout: {pinlib.error_kind(exc)}") from exc
    try:
        # Bound: SCENE_DIR holds the two fixed scene folder components.
        for depth, part in enumerate(SCENE_DIR, 1):
            rel = "/".join(SCENE_DIR[:depth])
            try:
                entry = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except OSError as exc:
                if exc.errno != errno.ENOENT:
                    raise
            else:
                if stat.S_ISLNK(entry.st_mode):
                    raise EditorError(f"{rel} is a symlink; the scene folder must be a plain folder")
            with contextlib.suppress(FileExistsError):
                os.mkdir(part, 0o777, dir_fd=fd)
            child = os.open(part, DIR_OPEN | NOFOLLOW, dir_fd=fd)
            parent, fd = fd, child
            os.close(parent)
    except OSError as exc:
        _close_after_error(fd)
        raise EditorError(f"cannot create {rel}: {pinlib.error_kind(exc)}") from exc
    except BaseException:
        _close_after_error(fd)
        raise
    return fd


def scene_skeleton(file_name: str) -> bytes:
    """Return an empty i3D 1.6 scene in the form the editor saves, without the Export element naming it."""
    attrs = {"name": file_name, "version": I3D_VERSION, f"{{{XSI}}}noNamespaceSchemaLocation": I3D_SCHEMA}
    i3d = ET.Element("i3D", attrs)
    for part in SCENE_PARTS:
        ET.SubElement(i3d, part)
    ET.indent(i3d, space="  ")
    body = ET.tostring(i3d, encoding="unicode", short_empty_elements=False)
    return (XML_HEAD + "\n" + body + "\n").encode("iso-8859-1")


def _link_scene_output(folder_fd: int, fd: int, name: str) -> None:
    """Link the unnamed file via /proc/self/fd, preserving any existing entry and reporting link errors."""
    try:
        os.link(f"/proc/self/fd/{fd}", name, dst_dir_fd=folder_fd, follow_symlinks=True)
    except FileExistsError as exc:
        raise EditorError(f"the scene {name} already exists; scene --new never replaces a file") from exc
    except OSError as exc:
        raise EditorError(f"cannot create the scene {name}: {pinlib.error_kind(exc)}") from exc


def _check_scene_folder(folder_fd: int, root: Path, *, after_link: bool) -> None:
    """Refuse a folder mismatch or a failed lookup with the diagnostic for the current link phase."""
    try:
        in_place = folder_in_place(folder_fd, root)
    except OSError as exc:
        if after_link:
            raise EditorError(f"{UNCHECKED_AFTER}: {pinlib.error_kind(exc)}") from None
        raise EditorError(f"{UNCHECKED_BEFORE}: {pinlib.error_kind(exc)}") from None
    if not in_place:
        if after_link:
            raise EditorError(MOVED_AFTER_LINK)
        raise EditorError(MOVED_FOLDER)


def write_new(folder_fd: int, root: Path, name: str, data: bytes) -> None:
    """Write an unnamed O_TMPFILE in ``folder_fd`` and link it as ``name`` via /proc/self/fd.

    A missing flag gives NO_TMPFILE with the missing flag named. An open error of EOPNOTSUPP, EISDIR
    or EINVAL gives NO_TMPFILE with the error kind.
    An occupied name gives the already-exists refusal without an error kind and preserves the entry.
    Other open and link errors give a create refusal with the error kind. After a short write, write
    the remaining bytes. A write error gives a write refusal with its kind. A zero-byte write or an
    exhausted write loop with bytes remaining gives a write refusal with a fixed message. A folder
    mismatch or failed check before the link gives MOVED_FOLDER or UNCHECKED_BEFORE. These refusals
    publish no scene.

    Once the output descriptor is opened, one close is attempted. A close error during failure leaves
    the first error in force. After the link, a close error gives CLOSE_AFTER_LINK with the error kind
    and skips the final folder check. That check gives MOVED_AFTER_LINK on a mismatch or UNCHECKED_AFTER
    with the error kind on a held-folder fstat error or a lookup error.
    Each post-link refusal leaves the linked entry alone. This function never unlinks anything.
    Replacement of the linked name and in-place modification or truncation of the linked file after
    linking go undetected. A folder move during or after the final check can go undetected.
    """
    flags = getattr(os, "O_TMPFILE", 0)
    if not flags:
        raise EditorError(f"{NO_TMPFILE}: O_TMPFILE missing")
    try:
        fd = os.open(".", flags | os.O_WRONLY | getattr(os, "O_CLOEXEC", 0), 0o644, dir_fd=folder_fd)
    except OSError as exc:
        if exc.errno in (errno.EOPNOTSUPP, errno.EISDIR, errno.EINVAL):
            raise EditorError(f"{NO_TMPFILE}: {pinlib.error_kind(exc)}") from None
        raise EditorError(f"cannot create the scene {name}: {pinlib.error_kind(exc)}") from exc
    try:
        try:
            remaining = memoryview(data)
            # Each continuing iteration consumes at least one of the original len(data) bytes.
            for _ in range(len(data)):
                written = os.write(fd, remaining)
                if written == 0:
                    raise EditorError(f"writing the scene {name} failed: os.write returned zero bytes")
                remaining = remaining[written:]
                if not remaining:
                    break
        except OSError as exc:
            raise EditorError(f"writing the scene {name} failed: {pinlib.error_kind(exc)}") from exc
        if remaining:
            raise EditorError(f"writing the scene {name} failed: write loop ended with bytes remaining")
        _check_scene_folder(folder_fd, root, after_link=False)
        _link_scene_output(folder_fd, fd, name)
    except BaseException:
        _close_after_error(fd)
        raise
    try:
        os.close(fd)
    except OSError as exc:
        raise EditorError(f"{CLOSE_AFTER_LINK}: {pinlib.error_kind(exc)}") from None
    _check_scene_folder(folder_fd, root, after_link=True)


def _open_scene_folder_part(path: Path | str, flags: int, parent_fd: int | None = None) -> int | None:
    """Open a folder with the caller's flags, mapping ENOENT, ENOTDIR, ELOOP and EMLINK to None."""
    try:
        return os.open(path, flags, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EMLINK):
            return None
        raise


def scene_folder_identity(root: Path) -> tuple[int, int] | None:
    """Return the (st_dev, st_ino) pair of .cache/bullshift-scenes as the checkout path reaches it now.

    Follow symlinks to the checkout root as scene_folder does. Open each SCENE_DIR part relative to its
    parent with O_NOFOLLOW. An open error of ENOENT, ENOTDIR, ELOOP or EMLINK gives None. Other open
    errors and stat errors propagate. The lookup attempts to close each descriptor it opens. Close
    errors propagate during lookup or after a result, and are suppressed during error cleanup.
    The result describes the folder reached at lookup and can miss a move during or after that
    lookup. The lookup creates and unlinks nothing and never inspects the scene name.
    """
    fd = _open_scene_folder_part(root, DIR_OPEN)
    if fd is None:
        return None
    identity: tuple[int, int] | None = None
    try:
        for part in SCENE_DIR:
            child = _open_scene_folder_part(part, DIR_OPEN | NOFOLLOW, fd)
            if child is None:
                break
            parent, fd = fd, child
            os.close(parent)
        else:
            info = os.fstat(fd)
            identity = (info.st_dev, info.st_ino)
    except BaseException:
        _close_after_error(fd)
        raise
    os.close(fd)
    return identity


def folder_in_place(folder_fd: int, root: Path) -> bool:
    """Return whether the held folder's identity matches the folder reached by the checkout lookup.

    Compare fstat(folder_fd) with scene_folder_identity(root), which follows symlinks to the root and
    opens the scene folder parts with O_NOFOLLOW. A missing or different folder gives False. An OSError
    from fstat or the lookup propagates. The check creates and unlinks nothing. Replacement of the
    linked name and in-place modification or truncation of the linked file after linking go
    undetected. A folder move during or after the lookup can go undetected.
    """
    held = os.fstat(folder_fd)
    return scene_folder_identity(root) == (held.st_dev, held.st_ino)


def cmd_scene(name: str, root: Path) -> dict:
    """Write a new empty scene into .cache/bullshift-scenes and return its checkout-relative path and size.

    The CLI resolves the home folder before calling this function and refuses if resolution fails.
    Invalid names and failures opening or creating the scene folder refuse before writing, though folder
    setup can leave directories. write_new requires an unnamed O_TMPFILE and links it via /proc/self/fd.
    Missing or unsupported O_TMPFILE, open, write or link errors, a pre-link folder mismatch or check
    error, and an occupied name all refuse without publishing a scene. An existing entry stays intact.
    A cleanup close error after a write error keeps the write error and publishes nothing. A close
    error after linking reports CLOSE_AFTER_LINK and skips the post-link folder check. A post-link
    folder mismatch or check error also refuses. Each post-link refusal leaves the linked entry alone.
    The read-only folder descriptor is closed even on refusal and its close errors are suppressed.
    write_new never unlinks anything. Replacement of the linked name and in-place modification or
    truncation of the linked file after linking go undetected. A folder move during or after the
    final check can go undetected.
    """
    file_name = f"{scene_stem(name)}.i3d"
    data = scene_skeleton(file_name)
    folder_fd = scene_folder(root)
    try:
        write_new(folder_fd, root, file_name, data)
    finally:
        # Closing this read-only directory descriptor cannot flush scene data.
        with contextlib.suppress(OSError):
            os.close(folder_fd)
    return {"scene": Path(*SCENE_DIR, file_name).as_posix(), "bytes": len(data)}


def steam_libraries(vdf: Path) -> list[Path]:
    """Return the library folders listed in Steam's libraryfolders.vdf (at most MAX_LIBRARIES)."""
    try:
        opened = _open_regular(vdf, VDF_NAME)
        if opened is None:
            return []
        with opened as handle:
            raw_bytes = handle.read(MAX_READ)
    except OSError:
        return []
    text = raw_bytes.decode("utf-8", errors="replace")
    matches = itertools.islice(VDF_PATH.finditer(text), MAX_LIBRARIES)
    return [Path(match[1]) for match in matches]


def proton_path(environ: Mapping[str, str], home: Path) -> Path:
    """Return the Proton folder: BULLSHIFT_GE_PROTONPATH as an absolute path, else BULLSHIFT_GE_PROTON in the Steam libraries."""
    raw = environ.get("BULLSHIFT_GE_PROTONPATH", "")
    if raw:
        try:
            path = Path(raw).expanduser().absolute()
        except RuntimeError as exc:
            raise EditorError("BULLSHIFT_GE_PROTONPATH could not expand its home folder") from exc
        if not (path / "proton").is_file():
            raise EditorError("BULLSHIFT_GE_PROTONPATH holds no proton script")
        return path
    name = environ.get("BULLSHIFT_GE_PROTON", "") or DEFAULT_PROTON
    ignored = 0
    for library in steam_libraries(home / ".steam" / "root" / "steamapps" / "libraryfolders.vdf"):
        if not library.is_absolute():
            ignored += 1
            continue
        candidate = library / "steamapps" / "common" / name
        if (candidate / "proton").is_file():
            return candidate
    if ignored:
        raise EditorError(f"{PROTON_NOT_FOUND} (relative library entries ignored: {ignored})")
    raise EditorError(PROTON_NOT_FOUND)


def _sha(path: Path) -> str | None:
    """Hash the opened regular file, treating missing or symlinked scripts as absent."""
    if path.is_symlink():
        return None
    try:
        return pinlib.sha256_file(path)
    except FileNotFoundError:
        return None


def installed_state(appdata: Path, pin: dict) -> dict[str, str]:
    """Compare the installed poller and wrapper with the pin and the repo file."""
    scripts = appdata / "scripts"
    want = {
        "poller": pin["files"].get(POLLER_REL, {}).get("sha256", "").lower(),
        "wrapper": pinlib.sha256_file(WRAPPER),
    }
    names = {"poller": Path(POLLER_REL).name, "wrapper": WRAPPER.name}
    state = {}
    for key, name in names.items():
        got = _sha(scripts / name)
        state[key] = "missing" if got is None else ("ok" if got == want[key] else "differs")
    return state


def _copy(data: bytes, target: Path) -> None:
    """Flush the captured bytes to a temporary file before replacing target."""
    handle, raw = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".bullshift-tmp")
    temporary = Path(raw)
    try:
        try:
            dst = os.fdopen(handle, "wb")
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(handle)
            raise
        with dst:
            dst.write(data)
            dst.flush()
            os.fsync(dst.fileno())
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise


def _scripts_dir(appdata: Path) -> Path:
    """Return the scripts folder inside the resolved AppData folder, creating it when missing.

    A link, junction or non-directory at ``scripts`` is refused before any
    write, so a copy never lands in another folder. A link at a final script
    name stays allowed: _copy replaces it without following it.
    """
    scripts = appdata / "scripts"
    try:
        info = os.lstat(scripts)
    except FileNotFoundError:
        scripts.mkdir()
        info = os.lstat(scripts)
    junction = getattr(os.path, "isjunction", lambda _path: False)
    if not stat.S_ISDIR(info.st_mode) or junction(scripts):
        raise EditorError("AppData/scripts is a link or not a folder; remove it so install writes inside AppData")
    return scripts


def cmd_install(appdata: Path, checkout: Path, pin: dict) -> dict:
    """Verify and capture the pinned poller, then install it and the bullshift wrapper.

    A failed copy reports how many scripts were already copied.
    """
    if POLLER_REL not in pin["files"]:
        raise EditorError(f"pin.json does not list {POLLER_REL}")
    try:
        poller = launch._pinned_bytes(checkout, pin, POLLER_REL, "poller")
    except launch.LaunchError as exc:
        raise EditorError(f"checkout differs from pin.json: {exc.diagnostic}") from exc
    copied = 0
    try:
        appdata = appdata.resolve(strict=True)
        scripts = _scripts_dir(appdata)
        poller_name = Path(POLLER_REL).name
        _copy(poller, scripts / poller_name)
        copied += 1
        _copy(WRAPPER.read_bytes(), scripts / WRAPPER.name)
        copied += 1
    except OSError as exc:
        raise EditorError(f"copying into AppData/scripts failed after copying {copied} of 2 scripts: {pinlib.error_kind(exc)}") from exc
    state = installed_state(appdata, pin)
    if state != INSTALLED:
        raise EditorError("installed scripts do not match after the copy")
    return {"installed": state}


def systemctl(run: Runner, argv: list[str], root: Path, timeout: float = SYSTEMCTL_TIMEOUT) -> tuple[int, str, str]:
    """Run one systemctl or systemd-run call with its deadline; a timeout or start failure raises FetchError."""
    rc, out, err = fetch.guarded(run, argv, root, timeout)
    if not isinstance(out, str):
        raise fetch.FetchError(f"{fetch.command_label(argv)}: expected text output")
    return rc, out, err


def unit_state(run: Runner, root: Path, timeout: float = SYSTEMCTL_TIMEOUT) -> str:
    """Return the editor unit's systemctl is-active state word, or raise when none is known.

    Any other answer (no state word: no user bus, a failed query) raises, so
    a query error is never read as a stopped unit.
    """
    rc, out, _ = systemctl(run, ["systemctl", "--user", "is-active", f"{UNIT}.service"], root, timeout)
    state = (out.strip().splitlines() or [""])[0].strip()
    if state in ACTIVE_STATES or state in INACTIVE_STATES:
        return state
    raise EditorError(f"systemctl is-active gave no unit state (rc {rc})")


def unit_active(run: Runner, root: Path) -> bool:
    """True when the editor unit runs or changes state, False when it is inactive or failed."""
    return unit_state(run, root) in ACTIVE_STATES


def query_budget(
    deadline: float, clock: Callable[[], float], *,
    preparation_wait: int | None = None,
) -> float:
    """Return the seconds left until deadline (capped at SYSTEMCTL_TIMEOUT), or raise when none remain."""
    remaining = float(deadline - clock())
    if not remaining > 0:
        if preparation_wait is not None:
            raise EditorError(f"editor start preparation timed out after {preparation_wait} s; pass a longer --wait")
        raise EditorError("the --wait budget ran out before the unit state query; pass a longer --wait")
    return min(float(SYSTEMCTL_TIMEOUT), remaining)


def require_systemd(run: Runner, root: Path, timeout: float) -> None:
    """Refuse a systemd-run older than MIN_SYSTEMD, or one that reports no version, before any stop.

    The unit is launched with systemd-run --expand-environment=no; an older
    systemd-run rejects it only after a restart has stopped the running editor
    and rotated its log. The check runs the launcher itself (LAUNCHER), not
    systemctl, whose package version can differ on the same PATH.
    """
    rc, out, _ = systemctl(run, [LAUNCHER, "--version"], root, timeout)
    found = SYSTEMD_VERSION.match((out.splitlines() or [""])[0]) if rc == 0 else None
    if found is None:
        raise EditorError(f"{LAUNCHER} --version gave no systemd version (rc {rc}); start needs systemd {MIN_SYSTEMD}")
    if int(found[1]) < MIN_SYSTEMD:
        raise EditorError(f"start needs systemd {MIN_SYSTEMD} or later for systemd-run --expand-environment=no; "
                          "upgrade systemd or start the editor by hand")


def stop_unit(
    run: Runner, root: Path, *, timeout: float = SYSTEMCTL_TIMEOUT, verify_budget: Callable[[], float] | None = None,
) -> None:
    """Stop the unit and recalculate any startup budget before verifying its state."""
    rc, _, _ = systemctl(run, ["systemctl", "--user", "stop", f"{UNIT}.service"], root, timeout)
    if rc != 0:
        raise EditorError(f"systemctl stop failed (rc {rc})")
    if unit_state(run, root, SYSTEMCTL_TIMEOUT if verify_budget is None else verify_budget()) in ACTIVE_STATES:
        raise EditorError(f"{UNIT} is still active after systemctl stop")


def stop_if_active(run: Runner, root: Path) -> bool:
    """Stop the editor unit when it runs; return whether it ran."""
    if not unit_active(run, root):
        return False
    stop_unit(run, root)
    return True


def send_stop(run: Runner, root: Path) -> str:
    """Send one systemctl stop while the unit state is unknown; return the outcome text."""
    try:
        rc, _, _ = systemctl(run, ["systemctl", "--user", "stop", f"{UNIT}.service"], root)
    except fetch.FetchError as exc:
        return f"systemctl stop failed too: {exc.diagnostic}"
    if rc != 0:
        return f"systemctl stop failed too (rc {rc})"
    return "systemctl stop sent, state unverified"


def stop_after_failure(run: Runner, root: Path) -> str:
    """Stop the unit after a failed start, best effort; return the outcome for the refusal text.

    An unknown unit state still sends one stop, so a failed query never
    leaves the editor running.
    """
    try:
        active = unit_active(run, root)
    except (EditorError, fetch.FetchError) as exc:
        return f"{UNIT} state unknown ({exc.diagnostic}); {send_stop(run, root)}"
    if not active:
        return f"{UNIT} is not running"
    try:
        stop_unit(run, root)
    except (EditorError, fetch.FetchError) as exc:
        return f"stopping {UNIT} failed too: {exc.diagnostic}"
    return f"{UNIT} stopped"


def user_runtime() -> Path:
    """Return /run/user/<uid>, the runtime folder systemd creates for the user session."""
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        raise EditorError("install, start and stop need a POSIX user id for the lifecycle lock (systemd user session)")
    return USER_RUNTIME_BASE / str(getuid())


def lock_path(runtime: Path) -> Path:
    """Return the lifecycle lock file: one per user, whatever the checkout or the environment."""
    if not runtime.is_dir():
        raise EditorError("no user runtime folder; install, start and stop need a systemd user session")
    return runtime / LOCK_NAME


def hold_lifecycle(stack: contextlib.ExitStack, runtime: Path) -> None:
    """Take the lifecycle lock for the rest of the command, without waiting; a held lock refuses."""
    try:
        stack.enter_context(launch.exclusive_lock(lock_path(runtime), 0))
    except launch.LockBusy as exc:
        raise EditorError("another editor.py install, start or stop is running") from exc


def unit_argv(plan: Mapping[str, object], environ: Mapping[str, str]) -> list[str]:
    """Require absolute host paths and build the systemd-run argv.

    --expand-environment=no (systemd 254 and later) keeps $ literal. Pass
    env -i, WINEPREFIX, PROTONPATH and the set PASS_ENV names, then umu-run.
    """
    for key in ("env", "umu", "prefix", "proton", "exe"):
        if not os.path.isabs(str(plan[key])):
            raise EditorError(f"the unit's {key} path must be absolute")
    passed = [f"{name}={environ[name]}" for name in PASS_ENV if environ.get(name)]
    return [
        LAUNCHER, "--user", "--quiet", "--collect", "--expand-environment=no", f"--unit={UNIT}",
        str(plan["env"]), "-i", f"WINEPREFIX={plan['prefix']}", f"PROTONPATH={plan['proton']}", *passed,
        str(plan["umu"]), str(plan["exe"]), str(plan["scene_win"]),
    ]


def rotate_log(appdata: Path) -> Path:
    """Move the previous editor log aside before a start; return the log path the new editor writes.

    With the unit stopped and the lifecycle lock held, every armed line in
    the log after this move comes from the start that follows it.
    """
    log = appdata / LOG_NAME
    with contextlib.suppress(FileNotFoundError):
        os.replace(log, appdata / PREV_LOG_NAME)
    return log


def _open_regular(path: Path, name: str) -> BinaryIO | None:
    """Open ``path`` non-blocking when it is a regular file; return None when missing."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except IsADirectoryError as exc:
        raise EditorError(f"{name} is not a regular file: {pinlib.error_kind(exc)}") from exc
    except PermissionError as exc:
        if path.is_dir():
            raise EditorError(f"{name} is not a regular file: {pinlib.error_kind(exc)}") from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise EditorError(f"{name} is not a regular file")
        return os.fdopen(fd, "rb")
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise


def _armed_record(line: bytes) -> bool:
    """Match one complete poller record, allowing CRLF framing and known log prefixes."""
    body = line.removesuffix(b"\r")
    return len(body) <= MAX_LINE and ARMED_RECORD.fullmatch(body) is not None


def _scan_armed(handle: BinaryIO, size: int) -> Iterator[str]:
    """Scan only the fstat snapshot, retaining a bounded prefix of an unfinished line."""
    remaining, rest = size, b""
    cap = MAX_LINE + 2  # one possible CR and one byte that proves overflow
    for _ in range((size + CHUNK - 1) // CHUNK):
        chunk = handle.read(min(CHUNK, remaining))
        if not chunk:
            break
        remaining -= len(chunk)
        *lines, tail = chunk.split(b"\n")
        if lines:
            lines[0] = rest + lines[0]
            for line in lines:
                if _armed_record(line):
                    yield line.decode("ascii").removesuffix("\r")
            rest = tail[:cap]
        else:
            rest = (rest + tail)[:cap]


def armed_lines(log: Path) -> list[str]:
    """Return all complete armed records in the bounded startup log snapshot."""
    opened = _open_regular(log, LOG_NAME)
    if opened is None:
        return []
    with opened as handle:
        size = os.fstat(handle.fileno()).st_size
        if size > MAX_CHUNKS * CHUNK:
            raise EditorError(f"editor log is larger than {MAX_CHUNKS * CHUNK} bytes; "
                              "the next editor.py start moves it aside")
        return list(_scan_armed(handle, size))


def last_armed_line(log: Path) -> str | None:
    """Return the newest complete armed record in a bounded snapshot of the log."""
    last = None
    try:
        opened = _open_regular(log, LOG_NAME)
        if opened is not None:
            with opened as handle:
                for record in _scan_armed(handle, os.fstat(handle.fileno()).st_size):
                    last = record
    except OSError as exc:
        raise EditorError(f"cannot read {LOG_NAME}: {pinlib.error_kind(exc)}") from exc
    return last


def wait_armed(
    log: Path, wait_s: int, ctx: Mapping[str, object], query: Callable[[], str], deadline: float | None = None
) -> str:
    """Wait until wait_s passes for an armed line with the loop playing; stop early when the unit exits.

    Read immediately and poll every POLL_S seconds. Whenever a normal sleep
    would consume the rest of the budget, sleep half of it instead, so one
    final scan and readiness check runs before the deadline; a record that
    cannot be verified before the deadline is still refused.
    """
    sleep, clock = ctx["sleep"], ctx["clock"]
    if deadline is None:
        deadline = clock() + wait_s
    last = False
    for poll in range(math.ceil(wait_s / POLL_S) + 2):
        if clock() >= deadline:
            break
        armed = _read_before(functools.partial(armed_lines, log), deadline, clock, "ge-mcp-editor-log")
        if clock() >= deadline:
            break
        if armed:
            if PLAYING not in armed[-1]:
                raise EditorError("the poller armed with the update loop stopped")
            word = query()
            if word not in READY_STATES:
                raise EditorError(
                    f"{UNIT} is not ready after the poller armed; read {LOG_NAME} and journalctl --user -u {UNIT}"
                )
            return armed[-1]
        if poll and query() not in ACTIVE_STATES:
            raise EditorError(f"{UNIT} exited before the poller armed; read {LOG_NAME} and journalctl --user -u {UNIT}")
        remaining = deadline - clock()
        if last or remaining <= 0:
            break
        last = remaining <= POLL_S
        sleep(remaining / 2 if last else POLL_S)
    raise EditorError(f"no fresh '{ARMED}' line within {wait_s} s")


def start_plan(environ: Mapping[str, str], root: Path, scene_raw: str, home: Path) -> dict:
    """Resolve every path the unit needs; refuse before anything starts."""
    appdata = appdata_from_env(environ)
    prefix = wine_prefix(appdata)
    scene = bullshift_scene(scene_raw, root)
    umu, env = shutil.which("umu-run"), shutil.which("env")
    if umu is None:
        raise EditorError("umu-run is not on PATH")
    if env is None:
        raise EditorError("env is not on PATH; the unit needs env -i to drop the user manager's environment")
    umu = str(Path(umu).absolute())
    env = str(Path(env).absolute())
    if "=" in umu:
        raise EditorError("the umu-run path holds '='; env -i would read it as a variable")
    return {
        "appdata": appdata, "prefix": prefix, "exe": editor_exe(prefix, appdata), "scene": scene,
        "scene_win": windows_path(scene, prefix), "proton": proton_path(environ, home), "umu": umu, "env": env,
    }


class _StartSignals:
    """Track interrupts and termination deferred while stopping a failed start."""

    defer: bool = False
    terminated: bool = False
    interrupted: bool = False


@contextlib.contextmanager
def _start_signals() -> Iterator[_StartSignals]:
    """Handle signals in the main thread and restore the caller's handlers when start exits."""
    state = _StartSignals()
    if threading.current_thread() is not threading.main_thread():
        yield state
        return
    term = getattr(signal, "SIGTERM", None)
    previous_int = signal.getsignal(signal.SIGINT)

    def on_sigterm(_signum: int, _frame: object) -> None:
        """Record a deferred SIGTERM during cleanup, else raise Terminated."""
        if state.defer:
            state.terminated = True
            return
        raise Terminated("editor start terminated by SIGTERM")

    def on_sigint(signum: int, frame) -> None:
        """Record a deferred SIGINT or deliver it using the previous policy."""
        if state.defer:
            state.interrupted = True
        elif callable(previous_int):
            previous_int(signum, frame)
        else:
            signal.signal(signum, signal.SIG_DFL)
            signal.raise_signal(signum)

    with contextlib.ExitStack() as previous:
        if term is not None:
            saved = signal.signal(term, on_sigterm)
            previous.callback(signal.signal, term, signal.SIG_DFL if saved is None else saved)
        if previous_int != signal.SIG_IGN:
            signal.signal(signal.SIGINT, on_sigint)
            previous.callback(signal.signal, signal.SIGINT, signal.SIG_DFL if previous_int is None else previous_int)
        yield state


def _cleanup(run: Runner, root: Path, guard: _StartSignals, exc: BaseException) -> str:
    """Stop the unit before propagating a deferred SIGINT or SIGTERM; only a start past its launch try block calls this."""
    guard.defer = True
    try:
        outcome = stop_after_failure(run, root)
    finally:
        guard.defer = False
    if guard.interrupted and not isinstance(exc, KeyboardInterrupt):
        raise KeyboardInterrupt from exc
    if isinstance(exc, Terminated):
        exc.outcome = outcome
    elif guard.terminated:
        term = Terminated("editor start terminated by SIGTERM")
        term.outcome = outcome
        raise term from exc
    return outcome


def _prepare_unit(restart: bool, run: Runner, root: Path, budget: Callable[[], float]) -> None:
    """Check the systemd minimum first, then stop a running unit only when --restart asks."""
    require_systemd(run, root, budget())
    if unit_state(run, root, budget()) in ACTIVE_STATES:
        if not restart:
            raise EditorError(f"{UNIT} is already running; pass --restart to stop it first")
        stop_unit(run, root, timeout=budget(), verify_budget=budget)


def _start_command(args: argparse.Namespace, ctx: Mapping[str, object], deadline: float) -> dict:
    """Run start with the signal handlers installed before the pin wait and all other preparation.

    A SIGTERM before the replacement launch exits with the JSON report and
    stops no unit, because cleanup runs only inside cmd_start's launch try block.
    """
    clock = ctx["clock"]
    with _start_signals() as guard:
        pin_path = ctx["root"] / "tools" / "ge_mcp" / "pin.json"
        pin = _read_before(functools.partial(pinlib.load_pin, pin_path), deadline, clock, "ge-mcp-editor-pin")
        if pin is None:
            raise EditorError(f"reading the editor pin timed out after {args.wait} s; pass a longer --wait")
        return cmd_start(args, {**ctx, "pin": pin, "guard": guard}, deadline)


def cmd_start(args: argparse.Namespace, ctx: Mapping[str, object], deadline: float) -> dict:
    """Verify scripts, start the unit and wait for the poller, stopping a failed start."""
    environ, root, run, clock = ctx["environ"], ctx["root"], ctx["run"], ctx["clock"]
    plan = _read_before(functools.partial(start_plan, environ, root, args.scene, ctx["home"]),
                        deadline, clock, "ge-mcp-editor-paths")
    if plan is None:
        raise EditorError(f"resolving editor start paths timed out after {args.wait} s; pass a longer --wait")
    state = _read_before(functools.partial(installed_state, plan["appdata"], ctx["pin"]),
                         deadline, clock, "ge-mcp-editor-pre-start-scripts")
    if state is None:
        raise EditorError(f"pre-start installed script check timed out after {args.wait} s; pass a longer --wait")
    if state != INSTALLED:
        raise EditorError("editor scripts not installed as pinned; run editor.py install")
    preparation_budget = functools.partial(
        query_budget, deadline, clock,
        preparation_wait=args.wait,
    )
    _prepare_unit(args.restart, run, root, preparation_budget)
    preparation_budget()
    log = rotate_log(plan["appdata"])

    def query() -> str:
        """Return the unit state within the remaining start wait budget."""
        return unit_state(run, root, query_budget(deadline, clock))

    argv = unit_argv(plan, environ)
    guard, timeout = ctx["guard"], preparation_budget()
    try:
        rc, _, _ = systemctl(run, argv, root, timeout)
        if rc != 0:
            raise EditorError(f"systemd-run failed (rc {rc})")
        armed = wait_armed(log, args.wait, ctx, query, deadline=deadline)
        after = _read_before(functools.partial(installed_state, plan["appdata"], ctx["pin"]),
                             deadline, clock, "ge-mcp-editor-scripts")
        if after is None:
            raise EditorError(f"post-start installed script check exceeded the {args.wait} s --wait budget; "
                              "pass a longer --wait")
        if after != INSTALLED:
            raise EditorError("editor scripts changed during the start")
        word = query()
        if clock() >= deadline:
            raise EditorError("the --wait budget ran out during the unit state query; pass a longer --wait")
        if word not in READY_STATES:
            raise EditorError(
                f"{UNIT} is not ready during the start; read {LOG_NAME} and journalctl --user -u {UNIT}"
            )
    except (EditorError, fetch.FetchError, OSError) as exc:
        outcome = _cleanup(run, root, guard, exc)
        raise EditorError(f"{_failure_detail(exc)}; {outcome}") from exc
    except BaseException as exc:
        _cleanup(run, root, guard, exc)
        raise
    return {"unit": UNIT, "scene": str(plan["scene"]), "armed": armed}


def cmd_status(environ: Mapping[str, str], root: Path, run: Runner, pin: dict) -> dict:
    """Report the unit state, the installed scripts and the newest armed line in the log."""
    appdata = appdata_from_env(environ)
    return {
        "unit": "active" if unit_active(run, root) else "inactive",
        "scripts": installed_state(appdata, pin),
        "last_armed": last_armed_line(appdata / LOG_NAME),
    }


WAIT_TYPE_ERROR = "--wait must be a whole number of seconds"


class _ValueFreeArgumentParser(emit.ArgumentParser):
    """Emit fixed usage diagnostics for the editor and its subcommands."""

    output_mask = staticmethod(launch._lexical_mask)
    usage_error = emit.Message.EDITOR_USAGE

    def error(self, message: str) -> None:
        """Keep the fixed type error and withhold supplied option values."""
        if message == f"argument --wait: {WAIT_TYPE_ERROR}":
            self.usage_failure(emit.Message.WAIT_TYPE)
        self.exit(2, "editor.py: invalid arguments; see --help\n")


def _wait_seconds(value: str) -> int:
    """Parse an integer wait without reflecting the supplied string on failure."""
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(WAIT_TYPE_ERROR) from None


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the scene, install, start, stop and status commands; exit 2 on a usage error."""
    parser = _ValueFreeArgumentParser(prog="editor.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    scene = sub.add_parser("scene", help="write an empty scene skeleton into .cache/bullshift-scenes/")
    scene.add_argument("--new", required=True, metavar="NAME", help="1-64 of A-Z a-z 0-9 _ -, optional .i3d")
    sub.add_parser("install", help="copy the pinned poller and the autoload wrapper into AppData/scripts")
    start = sub.add_parser("start", help="start the editor unit with a bullshift-owned scene")
    start.add_argument("--scene", required=True, help=".i3d file inside this checkout")
    start.add_argument("--restart", action="store_true", help="stop a running editor unit first")
    start.add_argument("--wait", type=_wait_seconds, default=DEFAULT_WAIT, help="seconds to wait for the armed poller")
    sub.add_parser("stop", help="stop the editor unit")
    sub.add_parser("status", help="report unit, scripts and the last armed line")
    args = parser.parse_args(argv)
    wait = getattr(args, "wait", POLL_S)
    if wait < POLL_S:
        parser.usage_failure(emit.Message.WAIT_MIN, number=POLL_S)
    if wait > MAX_WAIT:
        parser.usage_failure(emit.Message.WAIT_MAX, number=MAX_WAIT)
    return args


def dispatch(args: argparse.Namespace, ctx: Mapping[str, object], deadline: float) -> dict:
    """Run one subcommand; every refusal raises EditorError.

    install, start and stop hold the lifecycle lock for the whole command
    (status only reads); stop needs no pin, so it runs before the pin loads.
    scene touches neither the editor nor its scripts, so it needs no lock.
    """
    root, run = ctx["root"], ctx["run"]
    if args.command == "scene":
        return cmd_scene(args.new, root)
    with contextlib.ExitStack() as stack:
        if args.command != "status":
            hold_lifecycle(stack, ctx.get("runtime") or user_runtime())
        if args.command == "stop":
            return {"unit": UNIT, "stopped": True, "was_active": stop_if_active(run, root)}
        if args.command == "start":
            return _start_command(args, ctx, deadline)
        pin = pinlib.load_pin(root / "tools" / "ge_mcp" / "pin.json")
        if args.command == "install":
            return cmd_install(appdata_from_env(ctx["environ"]), fetch.checkout_dir(root), pin)
        return cmd_status(ctx["environ"], root, run, pin)


def _failure_detail(exc: BaseException) -> str:
    """Return a checked diagnostic or describe an OS failure without its arguments."""
    if isinstance(exc, pinlib.DiagnosticError):
        return pinlib.checked_diagnostic(exc)
    return f"filesystem or process operation failed: {pinlib.error_kind(exc)}"


EDITOR_COMMAND_PREFIX = {
    "scene": emit.Message.EDITOR_SCENE,
    "install": emit.Message.EDITOR_INSTALL,
    "start": emit.Message.EDITOR_START,
    "stop": emit.Message.EDITOR_STOP,
    "status": emit.Message.EDITOR_STATUS,
}


def _command_failure(exc: BaseException, command: str, mask_text: emit.Mask) -> None:
    """Emit the checked diagnostic or the OS classification as a JSON refusal."""
    checked = isinstance(exc, pinlib.DiagnosticError)
    prefix = EDITOR_COMMAND_PREFIX[command] if not checked or pinlib.os_error_cause(exc) is not None else None
    emit_error(exc if checked else emit.Message.EDITOR_FILESYSTEM, mask_text,
               prefix=prefix, cause=exc, json_output=True)


def main(
    argv: list[str] | None = None,
    environ: Mapping[str, str] | None = None,
    root: Path = ROOT,
    run: Runner = fetch.subprocess_run,
    sleep: Callable[[float], None] = time.sleep,
    home: Path | None = None,
    clock: Callable[[], float] = time.monotonic,
    runtime: Path | None = None,
) -> int:
    """Parse, run one subcommand, print one masked JSON report."""
    args = parse_args(argv)
    wait = args.wait if args.command == "start" else DEFAULT_WAIT
    deadline = clock() + wait
    resolve = functools.partial(launch.resolve_startup_home, home)
    try:
        startup = _read_before(resolve, deadline, clock, "ge-mcp-editor-home")
    except (OSError, RuntimeError):
        return _home_refusal(emit.Message.HOME_UNRESOLVED)
    if startup is None:
        return _home_refusal(emit.Message.HOME_TIMEOUT, wait)
    home, home_re = startup
    if not home_re.raw_allowed:
        return _home_refusal(emit.Message.HOME_COMPONENTS)
    if not home_re.resolved:
        return _home_refusal(emit.Message.HOME_UNRESOLVED)
    ctx = {"environ": os.environ if environ is None else environ, "root": root, "run": run, "sleep": sleep,
           "clock": clock, "home": home, "runtime": runtime}
    mask_text = functools.partial(launch.mask, home_re=home_re)
    try:
        report = {"ok": True, **dispatch(args, ctx, deadline)}
    except (pinlib.DiagnosticError, OSError) as exc:
        _command_failure(exc, args.command, mask_text)
        return 1
    except Terminated as exc:
        emit_error(EditorError(f"{exc.diagnostic()}"), mask_text, json_output=True)
        return SIGTERM_EXIT
    emit.report(report, functools.partial(launch.mask_json, home_re=home_re), json_output=True)
    return 0


def _home_refusal(message: emit.Message, wait: int = 0) -> int:
    """Emit a fixed JSON refusal with the lexical home masker."""
    emit_error(message, launch._lexical_mask, number=wait, json_output=True)
    return 1


if __name__ == "__main__":
    emit.install_hooks(launch._lexical_mask, emit.Message.EDITOR_FAILURE)
    sys.exit(main())

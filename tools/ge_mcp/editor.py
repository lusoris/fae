# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Install the ge-mcp editor scripts and run GIANTS Editor as a systemd user unit.

``install`` checks the git-ignored checkout against ``pin.json`` and copies
the pinned upstream poller (``lua/ge_mcp_poller.lua``) and the fae wrapper
``tools/ge_mcp/editor/fae_ge_mcp_autoload.lua`` into the editor's
``scripts`` folder. The wrapper is marked ``AlwaysLoaded``, so the editor
runs it at every start. It arms nothing while it loads; it registers one
scene-open listener, which sources the poller each time a scene opens, so
the Scripts > GE-MCP Bridge click is gone.

``scene --new NAME`` writes an empty i3D 1.6 scene skeleton (Asset, Files,
Materials, Shapes, Scene; no Export element) to
``.cache/fae-scenes/NAME.i3d`` in this checkout, the git-ignored folder
``start`` opens scenes from, so a fresh checkout needs no hand-saved scene.
NAME is 1 to 64 ASCII letters, digits, ``_`` and ``-``, starting with a
letter or digit, with an optional ``.i3d``; a Windows device name is refused.
It never replaces a file and refuses a symlinked scene folder. It needs no
editor, settings, pin or lock.

``start --scene PATH`` (Linux host, Proton through umu-run) starts the
editor in the systemd user unit ``fae-giants-editor`` with one ``.i3d``
scene inside this checkout, then waits for a fresh ``[GE-MCP] bridge
armed`` line with the update loop playing. Before the unit starts, the
previous ``editor_log.txt`` moves to ``editor_log.fae-prev.txt``, so every
armed line read after that comes from this start. A failed, interrupted or
terminated start stops the unit again, and a SIGTERM during that cleanup
waits until the stop request was sent. ``stop`` stops the unit; ``status``
reports the unit, the installed scripts and the last armed line. ``install``, ``start`` and
``stop`` take one lifecycle lock per user (``fae-giants-editor.lock`` in
``/run/user/<uid>``) and refuse while another holds it or without that
folder.

Trust boundary: the editor runs every ``AlwaysLoaded`` script in
``AppData/scripts`` unchecked, and that folder is writable by the same
user, so a hash check inside it would be no barrier. This tool checks the
installed scripts against the pin before each start and again once the
poller armed (a mismatch stops the unit), and ``status`` reports them.

Settings: ``FAE_GE_APPDATA`` (as for the launcher), optional
``FAE_GE_PROTONPATH`` or ``FAE_GE_PROTON`` (a Proton folder name looked up
in the Steam libraries, default ``Proton 10.0``). A systemd user service
inherits the user manager's environment, so the unit runs ``env -i``
first: only WINEPREFIX, PROTONPATH and the variables in ``PASS_ENV``
reach the editor. Every run prints one JSON report with the home folder
and Steam ids masked. Exit 0 on success, 1 on a refusal, a failed wait or a failed
file or systemctl call, 2 on a usage error, 143 on SIGTERM during start.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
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
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import BinaryIO

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
UNIT = "fae-giants-editor"
POLLER_REL = "lua/ge_mcp_poller.lua"
WRAPPER = HERE / "editor" / "fae_ge_mcp_autoload.lua"
ARMED = "[GE-MCP] bridge armed"
PLAYING = "loop playing=true"
APPDATA_NAME = re.compile(r"^GIANTS Editor 64bit (\d+(?:\.\d+){1,3})$")
VDF_PATH = re.compile(r'^\s*"path"\s*"([^"\r\n]+)"', re.MULTILINE)
PASS_ENV = (
    "HOME", "PATH", "USER", "LANG", "DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
    "VK_DRIVER_FILES", "DXVK_FILTER_DEVICE_NAME", "VKD3D_FILTER_DEVICE_NAME", "PROTON_LOG", "PROTON_LOG_DIR",
)
DEFAULT_PROTON = "Proton 10.0"
DEFAULT_WAIT = 240
MAX_WAIT = 3600
POLL_S = 2
SYSTEMCTL_TIMEOUT = 60
SIGTERM_EXIT = 143
MAX_LIBRARIES = 32
MAX_READ = 8 * 1024 * 1024
CHUNK = 1024 * 1024
MAX_CHUNKS = 64
MAX_LINE = 64 * 1024
LOG_NAME = "editor_log.txt"
PREV_LOG_NAME = "editor_log.fae-prev.txt"
VDF_NAME = "libraryfolders.vdf"
LOCK_NAME = "fae-giants-editor.lock"
USER_RUNTIME_BASE = Path("/run/user")
INSTALLED = {"poller": "ok", "wrapper": "ok"}
# systemctl is-active prints one state word; an unknown or collected unit
# prints "inactive". No word at all (no user bus, a failed query) is no answer.
ACTIVE_STATES = frozenset({"active", "reloading", "activating", "deactivating", "refreshing"})
# Running unit states that count as ready; activating and deactivating are transitions.
READY_STATES = frozenset({"active", "reloading", "refreshing"})
INACTIVE_STATES = frozenset({"inactive", "failed"})
SCENE_DIR = (".cache", "fae-scenes")
SCENE_STEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
WINDOWS_DEVICES = frozenset({"CON", "PRN", "AUX", "NUL", *(f"{dev}{n}" for dev in ("COM", "LPT") for n in range(10))})
SCENE_PARTS = ("Asset", "Files", "Materials", "Shapes", "Scene")
I3D_VERSION = "1.6"
I3D_SCHEMA = "http://i3d.giants.ch/schema/i3d-1.6.xsd"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
XML_HEAD = '<?xml version="1.0" encoding="iso-8859-1"?>\n'

Runner = Callable[[list[str], Path, float], tuple[int, str, str]]


class EditorError(Exception):
    """A refusal: settings, checkout, scene, scripts or unit state are wrong."""


class Terminated(BaseException):
    """SIGTERM arrived during start or its cleanup; outcome holds the stop result."""

    outcome: str = ""

    def __str__(self) -> str:
        """Return one line naming the termination and, once known, the unit stop outcome."""
        head = super().__str__() or "editor start terminated by SIGTERM"
        return " ".join((f"{head}; {self.outcome}" if self.outcome else head).splitlines())


# Load fetch.py by path once; fetch.load_sibling is the one loader for the other siblings.
_FETCH = importlib.util.spec_from_file_location("ge_mcp_fetch", HERE / "fetch.py")
fetch = importlib.util.module_from_spec(_FETCH)
_FETCH.loader.exec_module(fetch)
launch = fetch.load_sibling("launch")
pinlib = fetch.pinlib


def appdata_from_env(environ: Mapping[str, str]) -> Path:
    """Return the editor AppData folder from FAE_GE_APPDATA, as the launcher reads it.

    Only FAE_GE_APPDATA is read: the editor commands never use the game
    folder, so a stale FAE_GE_GAME_DIR does not block them.
    """
    try:
        return launch.require_appdata(environ)
    except launch.LaunchError as exc:
        raise EditorError(str(exc)) from exc


def editor_exe(prefix: Path, appdata: Path) -> Path:
    """Return editor.exe of the version the AppData folder name carries."""
    match = APPDATA_NAME.match(appdata.name)
    if match is None:
        raise EditorError(f"AppData folder name {appdata.name!r} carries no editor version")
    exe = prefix / "drive_c" / "Program Files" / "GIANTS Software" / f"GIANTS_Editor_{match.group(1)}" / "editor.exe"
    if not exe.is_file():
        raise EditorError(f"no editor.exe for version {match.group(1)} in the Wine prefix")
    return exe


def wine_prefix(appdata: Path) -> Path:
    """Return the Wine prefix that holds the AppData folder."""
    prefix = launch.find_prefix(appdata)
    if prefix is None:
        raise EditorError("FAE_GE_APPDATA is not inside a Wine prefix (drive_c next to dosdevices)")
    return prefix


def windows_path(path: Path, prefix: Path) -> str:
    """Return the editor's view of a host path through drive Z:, which must map to /."""
    if "\\" in str(path):
        raise EditorError("the scene path must not contain '\\'")
    if (prefix / "dosdevices" / "z:").resolve(strict=False) != Path("/"):
        raise EditorError("the Wine prefix maps no Z: drive to /")
    return "Z:" + str(path).replace("/", "\\")


def fae_scene(raw: str, root: Path) -> Path:
    """Return the resolved scene path when it is an existing .i3d file inside the fae checkout."""
    try:
        resolved = Path(raw).expanduser().absolute().resolve(strict=False)
        exists = resolved.is_file()
    except (OSError, RuntimeError) as exc:
        raise EditorError(f"cannot resolve the scene file: {exc}") from exc
    if resolved.suffix.lower() != ".i3d":
        raise EditorError("the scene must be an .i3d file")
    if not exists:
        raise EditorError("the scene file does not exist")
    if not launch.inside(resolved, root):
        raise EditorError("the scene lies outside the fae checkout; only fae-owned scenes are opened")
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


def scene_folder(root: Path) -> Path:
    """Create .cache/fae-scenes in the checkout and return it; refuse a symlink or a folder elsewhere."""
    folder = root
    for part in SCENE_DIR:
        folder = folder / part
        rel = folder.relative_to(root).as_posix()
        if folder.is_symlink():
            raise EditorError(f"{rel} is a symlink; the scene folder must be a plain folder")
        try:
            folder.mkdir(exist_ok=True)
        except OSError as exc:
            raise EditorError(f"cannot create {rel}: {exc.strerror or exc}") from exc
    if folder.resolve() != root.resolve().joinpath(*SCENE_DIR):
        raise EditorError("the scene folder resolves outside the fae checkout")
    return folder


def scene_skeleton(file_name: str) -> bytes:
    """Return an empty i3D 1.6 scene in the form the editor saves, without the Export element naming it."""
    attrs = {"name": file_name, "version": I3D_VERSION, f"{{{XSI}}}noNamespaceSchemaLocation": I3D_SCHEMA}
    i3d = ET.Element("i3D", attrs)
    for part in SCENE_PARTS:
        ET.SubElement(i3d, part)
    ET.indent(i3d, space="  ")
    body = ET.tostring(i3d, encoding="unicode", short_empty_elements=False)
    return (XML_HEAD + "\n" + body + "\n").encode("iso-8859-1")


def write_new(path: Path, data: bytes) -> None:
    """Create ``path`` with ``data`` and remove a partial file on a failed write.

    O_CREAT with O_EXCL refuses any existing entry at ``path``, a symlink
    included (open fails with EEXIST and never follows it), so no scene is
    replaced and nothing outside the scene folder is written.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags, 0o644)
    except FileExistsError as exc:
        raise EditorError(f"the scene {path.name} already exists; scene --new never replaces a file") from exc
    except OSError as exc:
        raise EditorError(f"cannot create the scene {path.name}: {exc.strerror or exc}") from exc
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except OSError as exc:
        path.unlink(missing_ok=True)
        raise EditorError(f"writing the scene {path.name} failed: {exc.strerror or exc}") from exc


def cmd_scene(name: str, root: Path) -> dict:
    """Write a new empty scene into .cache/fae-scenes and return its checkout-relative path and size."""
    file_name = f"{scene_stem(name)}.i3d"
    data = scene_skeleton(file_name)
    write_new(scene_folder(root) / file_name, data)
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
    return [Path(raw) for raw in VDF_PATH.findall(text)[:MAX_LIBRARIES]]


def proton_path(environ: Mapping[str, str], home: Path) -> Path:
    """Return the Proton folder: FAE_GE_PROTONPATH as an absolute path, else FAE_GE_PROTON in the Steam libraries."""
    raw = environ.get("FAE_GE_PROTONPATH", "")
    if raw:
        path = Path(raw).expanduser().absolute()
        if not (path / "proton").is_file():
            raise EditorError("FAE_GE_PROTONPATH holds no proton script")
        return path
    name = environ.get("FAE_GE_PROTON", "") or DEFAULT_PROTON
    ignored = 0
    for library in steam_libraries(home / ".steam" / "root" / "steamapps" / "libraryfolders.vdf"):
        if not library.is_absolute():
            ignored += 1
            continue
        candidate = library / "steamapps" / "common" / name
        if (candidate / "proton").is_file():
            return candidate
    message = f"no {name} in the Steam libraries; install it or set FAE_GE_PROTONPATH"
    if ignored:
        entry = "entry" if ignored == 1 else "entries"
        message += f" (ignored {ignored} relative library {entry})"
    raise EditorError(message)


def _sha(path: Path) -> str | None:
    """Return the file's sha256, or None when it is missing or a symlink."""
    return pinlib.sha256_file(path) if path.is_file() and not path.is_symlink() else None


def installed_state(appdata: Path, pin: dict) -> dict[str, str]:
    """Compare the installed poller and wrapper with the pin and the repo file."""
    scripts = appdata / "scripts"
    want = {
        "poller": pin["files"].get(POLLER_REL, {}).get("sha256"),
        "wrapper": pinlib.sha256_file(WRAPPER),
    }
    names = {"poller": Path(POLLER_REL).name, "wrapper": WRAPPER.name}
    state = {}
    for key, name in names.items():
        got = _sha(scripts / name)
        state[key] = "missing" if got is None else ("ok" if got == want[key] else "differs")
    return state


def _copy(source: Path, target: Path) -> None:
    """Replace target with a copy of source through a temporary file in the same folder."""
    handle, raw = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".fae-tmp")
    temporary = Path(raw)
    try:
        try:
            dst = os.fdopen(handle, "wb")
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(handle)
            raise
        with dst, source.open("rb") as src:
            shutil.copyfileobj(src, dst)
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise


def cmd_install(appdata: Path, checkout: Path, pin: dict) -> dict:
    """Check the pinned checkout, then copy the poller and the wrapper into AppData/scripts.

    A failed copy is a refusal that names the scripts already copied; nothing is rolled back.
    """
    try:
        pinlib.verify_tree(checkout, pin)
    except pinlib.PinError as exc:
        raise EditorError(f"checkout differs from pin.json: {exc}") from exc
    if POLLER_REL not in pin["files"]:
        raise EditorError(f"pin.json does not list {POLLER_REL}")
    scripts = appdata / "scripts"
    copied: list[str] = []
    try:
        scripts.mkdir(exist_ok=True)
        for source in (checkout / POLLER_REL, WRAPPER):
            _copy(source, scripts / source.name)
            copied.append(source.name)
    except OSError as exc:
        raise EditorError(f"copying into AppData/scripts failed after copying {copied}: {exc}") from exc
    state = installed_state(appdata, pin)
    if state != INSTALLED:
        raise EditorError(f"installed scripts do not match after the copy: {state}")
    return {"installed": state}


def systemctl(run: Runner, argv: list[str], root: Path, timeout: float = SYSTEMCTL_TIMEOUT) -> tuple[int, str, str]:
    """Run one systemctl or systemd-run call with its deadline; a timeout or start failure raises FetchError."""
    return fetch.guarded(run, argv, root, timeout)


def unit_state(run: Runner, root: Path, timeout: float = SYSTEMCTL_TIMEOUT) -> str:
    """Return the editor unit's systemctl is-active state word, or raise when none is known.

    Any other answer (no state word: no user bus, a failed query) raises, so
    a query error is never read as a stopped unit.
    """
    rc, out, err = systemctl(run, ["systemctl", "--user", "is-active", f"{UNIT}.service"], root, timeout)
    state = (out.strip().splitlines() or [""])[0].strip()
    if state in ACTIVE_STATES or state in INACTIVE_STATES:
        return state
    raise EditorError(f"systemctl is-active gave no unit state (rc {rc}, stdout {state[:40]!r}): {err.strip()[:200]}")


def unit_active(run: Runner, root: Path) -> bool:
    """True when the editor unit runs or changes state, False when it is inactive or failed."""
    return unit_state(run, root) in ACTIVE_STATES


def query_budget(deadline: float, clock: Callable[[], float]) -> float:
    """Return the seconds left until deadline (capped at SYSTEMCTL_TIMEOUT), or raise when none remain."""
    remaining = float(deadline - clock())
    if not remaining > 0:
        raise EditorError("the --wait budget ran out before the unit state query; pass a longer --wait")
    return min(float(SYSTEMCTL_TIMEOUT), remaining)


def stop_unit(run: Runner, root: Path) -> None:
    """Stop the editor unit and check that it is no longer active."""
    rc, _, err = systemctl(run, ["systemctl", "--user", "stop", f"{UNIT}.service"], root)
    if rc != 0:
        raise EditorError(f"systemctl stop failed (rc {rc}): {err.strip()[:200]}")
    if unit_active(run, root):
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
        rc, _, err = systemctl(run, ["systemctl", "--user", "stop", f"{UNIT}.service"], root)
    except fetch.FetchError as exc:
        return f"systemctl stop failed too: {exc}"
    if rc != 0:
        return f"systemctl stop failed too (rc {rc}): {err.strip()[:200]}"
    return "systemctl stop sent, state unverified"


def stop_after_failure(run: Runner, root: Path) -> str:
    """Stop the unit after a failed start, best effort; return the outcome for the refusal text.

    An unknown unit state still sends one stop, so a failed query never
    leaves the editor running.
    """
    try:
        active = unit_active(run, root)
    except (EditorError, fetch.FetchError) as exc:
        return f"{UNIT} state unknown ({exc}); {send_stop(run, root)}"
    if not active:
        return f"{UNIT} is not running"
    try:
        stop_unit(run, root)
    except (EditorError, fetch.FetchError) as exc:
        return f"stopping {UNIT} failed too: {exc}"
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
        raise EditorError(f"no user runtime folder {runtime}; install, start and stop need a systemd user session")
    return runtime / LOCK_NAME


def hold_lifecycle(stack: contextlib.ExitStack, runtime: Path) -> None:
    """Take the lifecycle lock for the rest of the command, without waiting; a held lock refuses."""
    try:
        stack.enter_context(launch.exclusive_lock(lock_path(runtime), 0))
    except launch.LockBusy as exc:
        raise EditorError(f"another editor.py install, start or stop is running ({exc})") from exc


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
        "systemd-run", "--user", "--quiet", "--collect", "--expand-environment=no", f"--unit={UNIT}",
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
        raise EditorError(f"{name} is not a regular file") from exc
    except PermissionError as exc:
        if path.is_dir():
            raise EditorError(f"{name} is not a regular file") from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise EditorError(f"{name} is not a regular file")
        return os.fdopen(fd, "rb")
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise


def armed_lines(log: Path) -> list[str]:
    """Return the log's armed lines, read in CHUNK pieces; a missing log has none.

    A log past MAX_CHUNKS * CHUNK bytes is refused rather than read without
    a bound; the next editor.py start moves it aside.
    """
    opened = _open_regular(log, LOG_NAME)
    if opened is None:
        return []
    found: list[bytes] = []
    rest = b""
    with opened as handle:
        for _ in range(MAX_CHUNKS):
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            *lines, rest = (rest + chunk).split(b"\n")
            found += [line for line in lines if ARMED.encode() in line]
        else:
            if handle.read(1):
                raise EditorError(f"editor log is larger than {MAX_CHUNKS * CHUNK} bytes; "
                                  "the next editor.py start moves it aside")
    if ARMED.encode() in rest:
        found.append(rest)
    return [line.decode("utf-8", errors="replace").strip() for line in found]


class _LineScan:
    """Bounded carry state for the in-progress log line across CHUNK reads."""

    rest: bytes = b""
    rest_cut: bool = False
    window: bytes | None = None
    window_cut: bool = False


def _tail_bytes(raw: bytes, clipped: bool) -> bytes:
    """Keep at most the last MAX_LINE bytes of raw, dropping split UTF-8 continuation bytes."""
    trimmed = raw.rstrip(b"\r")
    was_cut = clipped or len(trimmed) > MAX_LINE
    tail = trimmed[-MAX_LINE:]
    if was_cut:
        for _ in range(3):
            if not tail or not (0x80 <= tail[0] < 0xC0):
                break
            tail = tail[1:]
    return tail


def _utf8_seq_len(lead: int) -> int:
    """Return the RFC 3629 byte length for UTF-8 starter ``lead``, or 1 otherwise."""
    if 0xC2 <= lead < 0xE0:
        return 2
    if 0xE0 <= lead < 0xF0:
        return 3
    if 0xF0 <= lead <= 0xF4:
        return 4
    return 1


def _trim_utf8_tail(window: bytes, clipped: bool) -> bytes:
    """Drop an incomplete multi-byte UTF-8 sequence split at the end of a clipped window."""
    if not clipped or not window:
        return window
    cont = 0
    for _ in range(3):
        if cont >= len(window) or not (0x80 <= window[-1 - cont] < 0xC0):
            break
        cont += 1
    if cont < 3 and cont < len(window) and 1 + cont < _utf8_seq_len(window[-1 - cont]):
        return window[:-1 - cont]
    return window


def _feed_segment(state: _LineScan, segment: bytes, marker: bytes) -> None:
    """Advance the carried tail and marker window of the current line by ``segment``."""
    overlap = state.rest[-(len(marker) - 1):] if len(marker) > 1 else b""
    combined = overlap + segment
    pos = combined.rfind(marker)
    candidate: bytes | None = None
    if pos >= 0:
        candidate = combined[pos:]
    elif state.window is not None and not state.window_cut:
        candidate = state.window + segment
    if candidate is not None:
        state.window_cut = len(candidate) > MAX_LINE
        state.window = candidate[:MAX_LINE]
    carry = max(MAX_LINE + 1, len(marker) - 1)
    joined = state.rest + segment
    state.rest_cut = state.rest_cut or len(joined) > carry
    state.rest = joined[-carry:]


def _finish_line(state: _LineScan, marker: bytes, last: bytes | None) -> bytes | None:
    """Pick the reported bytes for the completed line in ``state`` and reset ``state``."""
    tail = _tail_bytes(state.rest, state.rest_cut)
    if marker in tail:
        last = tail
    elif state.window is not None:
        last = _trim_utf8_tail(state.window, state.window_cut)
    state.rest, state.rest_cut, state.window, state.window_cut = b"", False, None, False
    return last


def _scan_chunk(state: _LineScan, chunk: bytes, marker: bytes, last: bytes | None) -> bytes | None:
    """Fold one log chunk into the carried line state and return the newest armed line."""
    *lines, tail_part = chunk.split(b"\n")
    for part in lines:
        _feed_segment(state, part, marker)
        last = _finish_line(state, marker, last)
    _feed_segment(state, tail_part, marker)
    return last


def last_armed_line(log: Path) -> str | None:
    """Return the newest armed line in a snapshot of ``log``, or None when missing or unarmed.

    Opens ``log`` once, takes its ``fstat`` byte size and scans at most that
    snapshot in ``CHUNK`` pieces, bounded by ``size // CHUNK + 2`` iterations;
    bytes appended after the ``fstat`` are not read. Only the newest match and
    at most ``MAX_LINE`` bytes (the line's tail when it holds the marker, else
    the window from its last marker) are kept.
    """
    marker = ARMED.encode()
    last: bytes | None = None
    state = _LineScan()
    try:
        opened = _open_regular(log, LOG_NAME)
        if opened is None:
            return None
        with opened as handle:
            size = os.fstat(handle.fileno()).st_size
            remaining = size
            for _ in range(size // CHUNK + 2):
                if remaining <= 0:
                    break
                chunk = handle.read(min(CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                last = _scan_chunk(state, chunk, marker, last)
    except OSError as exc:
        raise EditorError(f"cannot read {LOG_NAME}: {exc}") from exc
    last = _finish_line(state, marker, last)
    return None if last is None else last.decode("utf-8", errors="replace").strip()


def wait_armed(
    log: Path, wait_s: int, ctx: Mapping[str, object], query: Callable[[], str], deadline: float | None = None
) -> str:
    """Wait until wait_s passes for an armed line with the loop playing; stop early when the unit exits.

    Polls every POLL_S seconds against a deadline from ctx["clock"], with a
    final check at the deadline; the loop is bounded by the poll count too.
    """
    sleep, clock = ctx["sleep"], ctx["clock"]
    if deadline is None:
        deadline = clock() + wait_s
    for _ in range(math.ceil(wait_s / POLL_S) + 1):
        remaining = deadline - clock()
        if remaining > 0:
            sleep(min(POLL_S, remaining))
        armed = armed_lines(log)
        if armed:
            if PLAYING not in armed[-1]:
                raise EditorError(f"the poller armed with the update loop stopped: {armed[-1]}")
            word = query()
            if word not in READY_STATES:
                raise EditorError(
                    f"{UNIT} is {word} after the poller armed; read {LOG_NAME} and journalctl --user -u {UNIT}"
                )
            return armed[-1]
        if clock() >= deadline:
            break
        if query() not in ACTIVE_STATES:
            raise EditorError(f"{UNIT} exited before the poller armed; read {LOG_NAME} and journalctl --user -u {UNIT}")
    raise EditorError(f"no fresh '{ARMED}' line within {wait_s} s")


def start_plan(environ: Mapping[str, str], root: Path, scene_raw: str, home: Path) -> dict:
    """Resolve every path the unit needs; refuse before anything starts."""
    appdata = appdata_from_env(environ)
    prefix = wine_prefix(appdata)
    scene = fae_scene(scene_raw, root)
    umu, env = shutil.which("umu-run"), shutil.which("env")
    if umu is None:
        raise EditorError("umu-run is not on PATH")
    if env is None:
        raise EditorError("env is not on PATH; the unit needs env -i to drop the user manager's environment")
    umu = str(Path(umu).absolute())
    env = str(Path(env).absolute())
    if "=" in umu:
        raise EditorError(f"the umu-run path holds '='; env -i would read it as a variable: {umu}")
    return {
        "appdata": appdata, "prefix": prefix, "exe": editor_exe(prefix, appdata), "scene": scene,
        "scene_win": windows_path(scene, prefix), "proton": proton_path(environ, home), "umu": umu, "env": env,
    }


class _SigtermState:
    """State of one active _sigterm_guard block: defer cleanup signals until stop ran."""

    defer: bool = False
    received: bool = False


@contextlib.contextmanager
def _sigterm_guard() -> Iterator[_SigtermState]:
    """Raise Terminated on SIGTERM in the main thread (or record it while deferred) and restore after."""
    state = _SigtermState()
    sig = getattr(signal, "SIGTERM", None) if threading.current_thread() is threading.main_thread() else None
    previous = signal.getsignal(sig) if sig is not None else None

    def on_sigterm(_signum: int, _frame: object) -> None:
        """Record a deferred SIGTERM during cleanup, else raise Terminated."""
        if state.defer:
            state.received = True
            return
        raise Terminated("editor start terminated by SIGTERM")

    try:
        if sig is not None:
            signal.signal(sig, on_sigterm)
        yield state
    finally:
        if sig is not None:
            signal.signal(sig, signal.SIG_DFL if previous is None else previous)


def _cleanup(run: Runner, root: Path, guard: _SigtermState, exc: BaseException) -> str:
    """Stop the unit with SIGTERM deferred; raise Terminated if SIGTERM arrived during cleanup."""
    guard.defer = True
    outcome = stop_after_failure(run, root)
    if isinstance(exc, Terminated):
        exc.outcome = outcome
    elif guard.received:
        term = Terminated("editor start terminated by SIGTERM")
        term.outcome = outcome
        raise term from exc
    return outcome


def cmd_start(args: argparse.Namespace, ctx: Mapping[str, object]) -> dict:
    """Start the editor unit with a fae-owned scene and wait for the armed poller.

    The scripts are checked against the pin before the start and again
    after the poller armed; a failed, interrupted or terminated start
    stops the unit, and a refusal names that outcome.
    """
    environ, root, run, clock = ctx["environ"], ctx["root"], ctx["run"], ctx["clock"]
    plan = start_plan(environ, root, args.scene, ctx["home"])
    state = installed_state(plan["appdata"], ctx["pin"])
    if state != INSTALLED:
        raise EditorError(f"editor scripts not installed as pinned ({state}); run: editor.py install")
    if unit_active(run, root):
        if not args.restart:
            raise EditorError(f"{UNIT} is already running; pass --restart to stop it first")
        stop_unit(run, root)
    log = rotate_log(plan["appdata"])

    def query() -> str:
        """Return the unit state within the remaining start wait budget."""
        return unit_state(run, root, query_budget(deadline, clock))

    with _sigterm_guard() as guard:
        try:
            rc, _, err = systemctl(run, unit_argv(plan, environ), root)
            if rc != 0:
                raise EditorError(f"systemd-run failed (rc {rc}): {err.strip()[:200]}")
            deadline = clock() + args.wait
            armed = wait_armed(log, args.wait, ctx, query, deadline=deadline)
            after = installed_state(plan["appdata"], ctx["pin"])
            if after != INSTALLED:
                raise EditorError(f"editor scripts changed during the start ({after})")
            word = query()
            if word not in READY_STATES:
                raise EditorError(
                    f"{UNIT} exited during the start ({word}); read {LOG_NAME} and journalctl --user -u {UNIT}"
                )
        except (EditorError, fetch.FetchError, OSError) as exc:
            outcome = _cleanup(run, root, guard, exc)
            raise EditorError(f"{exc}; {outcome}") from exc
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the scene, install, start, stop and status commands; exit 2 on a usage error."""
    parser = argparse.ArgumentParser(prog="editor.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    scene = sub.add_parser("scene", help="write an empty scene skeleton into .cache/fae-scenes/")
    scene.add_argument("--new", required=True, metavar="NAME", help="1-64 of A-Z a-z 0-9 _ -, optional .i3d")
    sub.add_parser("install", help="copy the pinned poller and the autoload wrapper into AppData/scripts")
    start = sub.add_parser("start", help="start the editor unit with a fae-owned scene")
    start.add_argument("--scene", required=True, help=".i3d file inside this checkout")
    start.add_argument("--restart", action="store_true", help="stop a running editor unit first")
    start.add_argument("--wait", type=int, default=DEFAULT_WAIT, help="seconds to wait for the armed poller")
    sub.add_parser("stop", help="stop the editor unit")
    sub.add_parser("status", help="report unit, scripts and the last armed line")
    args = parser.parse_args(argv)
    wait = getattr(args, "wait", POLL_S)
    if wait < POLL_S:
        parser.error(f"--wait must be at least {POLL_S} s")
    if wait > MAX_WAIT:
        parser.error(f"--wait must be at most {MAX_WAIT} s")
    return args


def dispatch(args: argparse.Namespace, ctx: Mapping[str, object]) -> dict:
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
        pin = pinlib.load_pin(root / "tools" / "ge_mcp" / "pin.json")
        ctx = {**ctx, "pin": pin}
        if args.command == "install":
            return cmd_install(appdata_from_env(ctx["environ"]), fetch.checkout_dir(root), pin)
        if args.command == "start":
            return cmd_start(args, ctx)
        return cmd_status(ctx["environ"], root, run, pin)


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
    home = Path.home() if home is None else home
    ctx = {"environ": os.environ if environ is None else environ, "root": root, "run": run, "sleep": sleep,
           "clock": clock, "home": home, "runtime": runtime}
    try:
        report, rc = {"ok": True, **dispatch(args, ctx)}, 0
    except (EditorError, pinlib.PinError, fetch.FetchError, OSError) as exc:
        report, rc = {"ok": False, "error": str(exc)}, 1
    except Terminated as exc:
        report, rc = {"ok": False, "error": str(exc)}, SIGTERM_EXIT
    masked = launch.mask_json(report, launch.home_pattern(home))
    print(json.dumps(masked, indent=2, sort_keys=True))
    return rc


if __name__ == "__main__":
    sys.exit(main())

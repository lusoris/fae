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

``start --scene PATH`` (Linux host, Proton through umu-run) starts the
editor in the systemd user unit ``fae-giants-editor`` with one ``.i3d``
scene inside this checkout, then waits for a fresh ``[GE-MCP] bridge
armed`` line with the update loop playing. ``stop`` stops the unit;
``status`` reports the unit, the installed scripts and the last armed line.

Settings: ``FAE_GE_APPDATA`` (as for the launcher), optional
``FAE_GE_PROTONPATH`` or ``FAE_GE_PROTON`` (a Proton folder name looked up
in the Steam libraries, default ``Proton 10.0``). A systemd user service
inherits the user manager's environment, so the unit runs ``env -i``
first: only WINEPREFIX, PROTONPATH and the variables in ``PASS_ENV``
reach the editor. Every run prints one JSON report with the home folder
masked. Exit 0 on success, 1 on a refusal, a failed wait or a failed
file or systemctl call, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
UNIT = "fae-giants-editor"
POLLER_REL = "lua/ge_mcp_poller.lua"
WRAPPER = HERE / "editor" / "fae_ge_mcp_autoload.lua"
ARMED = "[GE-MCP] bridge armed"
PLAYING = "loop playing=true"
APPDATA_NAME = re.compile(r"^GIANTS Editor 64bit (\d+(?:\.\d+){1,3})$")
VDF_PATH = re.compile(r'^\s*"path"\s*"([^"\r\n]+)"', re.M)
PASS_ENV = (
    "HOME", "PATH", "USER", "LANG", "DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
    "VK_DRIVER_FILES", "DXVK_FILTER_DEVICE_NAME", "VKD3D_FILTER_DEVICE_NAME", "PROTON_LOG", "PROTON_LOG_DIR",
)
DEFAULT_PROTON = "Proton 10.0"
DEFAULT_WAIT = 240
POLL_S = 2
SYSTEMCTL_TIMEOUT = 60
MAX_LIBRARIES = 32
MAX_READ = 8 * 1024 * 1024
HEAD_BYTES = 512
CHUNK = 1024 * 1024
MAX_CHUNKS = 64

Runner = Callable[[list[str], Path, int], tuple[int, str, str]]


class EditorError(Exception):
    """A refusal: settings, checkout, scene, scripts or unit state are wrong."""


# Load fetch.py by path once; fetch.load_sibling is the one loader for the other siblings.
_FETCH = importlib.util.spec_from_file_location("ge_mcp_fetch", HERE / "fetch.py")
fetch = importlib.util.module_from_spec(_FETCH)
_FETCH.loader.exec_module(fetch)
launch = fetch.load_sibling("launch")
pinlib = fetch.pinlib


def appdata_from_env(environ: Mapping[str, str]) -> Path:
    """Return the editor AppData folder from FAE_GE_APPDATA, as the launcher reads it."""
    try:
        return launch.require_env(environ)[0]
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
    if (prefix / "dosdevices" / "z:").resolve(strict=False) != Path("/"):
        raise EditorError("the Wine prefix maps no Z: drive to /")
    return "Z:" + str(path).replace("/", "\\")


def fae_scene(raw: str, root: Path) -> Path:
    """Return the scene path when it is an existing .i3d file inside the fae checkout."""
    path = Path(raw).expanduser().absolute()
    if path.suffix.lower() != ".i3d":
        raise EditorError("the scene must be an .i3d file")
    if not path.is_file():
        raise EditorError("the scene file does not exist")
    if not launch.inside(path, root):
        raise EditorError("the scene lies outside the fae checkout; only fae-owned scenes are opened")
    return path.resolve()


def steam_libraries(vdf: Path) -> list[Path]:
    """Return the library folders listed in Steam's libraryfolders.vdf (at most MAX_LIBRARIES)."""
    try:
        with vdf.open("r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(MAX_READ)
    except OSError:
        return []
    return [Path(raw) for raw in VDF_PATH.findall(text)[:MAX_LIBRARIES]]


def proton_path(environ: Mapping[str, str], home: Path) -> Path:
    """Return the Proton folder: FAE_GE_PROTONPATH, else FAE_GE_PROTON looked up in the Steam libraries."""
    raw = environ.get("FAE_GE_PROTONPATH", "")
    if raw:
        if not (Path(raw) / "proton").is_file():
            raise EditorError("FAE_GE_PROTONPATH holds no proton script")
        return Path(raw)
    name = environ.get("FAE_GE_PROTON", "") or DEFAULT_PROTON
    for library in steam_libraries(home / ".steam" / "root" / "steamapps" / "libraryfolders.vdf"):
        candidate = library / "steamapps" / "common" / name
        if (candidate / "proton").is_file():
            return candidate
    raise EditorError(f"no {name} in the Steam libraries; install it or set FAE_GE_PROTONPATH")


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
    temporary = target.with_name(target.name + ".fae-tmp")
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    except OSError:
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
    if state != {"poller": "ok", "wrapper": "ok"}:
        raise EditorError(f"installed scripts do not match after the copy: {state}")
    return {"installed": state}


def systemctl(run: Runner, argv: list[str], root: Path) -> tuple[int, str, str]:
    """Run one systemctl or systemd-run call with its deadline; a timeout or start failure raises FetchError."""
    return fetch.guarded(run, argv, root, SYSTEMCTL_TIMEOUT)


def unit_active(run: Runner, root: Path) -> bool:
    """True when the editor unit is active."""
    rc, _, _ = systemctl(run, ["systemctl", "--user", "is-active", "--quiet", f"{UNIT}.service"], root)
    return rc == 0


def stop_unit(run: Runner, root: Path) -> None:
    """Stop the editor unit and check that it is no longer active."""
    rc, _, err = systemctl(run, ["systemctl", "--user", "stop", f"{UNIT}.service"], root)
    if rc != 0:
        raise EditorError(f"systemctl stop failed (rc {rc}): {err.strip()[:200]}")
    if unit_active(run, root):
        raise EditorError(f"{UNIT} is still active after systemctl stop")


def unit_argv(plan: Mapping[str, object], environ: Mapping[str, str]) -> list[str]:
    """Build the systemd-run argv: env -i, then WINEPREFIX, PROTONPATH and the set PASS_ENV names, then umu-run."""
    passed = [f"{name}={environ[name]}" for name in PASS_ENV if environ.get(name)]
    return [
        "systemd-run", "--user", "--quiet", "--collect", f"--unit={UNIT}",
        str(plan["env"]), "-i", f"WINEPREFIX={plan['prefix']}", f"PROTONPATH={plan['proton']}", *passed,
        str(plan["umu"]), str(plan["exe"]), str(plan["scene_win"]),
    ]


def log_snapshot(log: Path) -> tuple[int, bytes]:
    """Return the log size and its first HEAD_BYTES bytes, or (0, b'') when it is missing."""
    try:
        with log.open("rb") as handle:
            head = handle.read(HEAD_BYTES)
            return handle.seek(0, os.SEEK_END), head
    except OSError:
        return 0, b""


def armed_lines(log: Path, snapshot: tuple[int, bytes] = (0, b"")) -> list[str]:
    """Return the armed lines written after the snapshot, read in CHUNK pieces.

    The snapshot's own head bytes decide whether the log is the same file;
    a shorter log or a changed head counts from the start. Growth past
    MAX_CHUNKS * CHUNK bytes is refused rather than read without a bound.
    """
    offset, head = snapshot
    found: list[str] = []
    rest = b""
    try:
        with log.open("rb") as handle:
            if handle.read(len(head)) != head or handle.seek(0, os.SEEK_END) < offset:
                offset = 0
            handle.seek(offset)
            for _ in range(MAX_CHUNKS):
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                *lines, rest = (rest + chunk).split(b"\n")
                found += [line for line in lines if ARMED.encode() in line]
            else:
                if handle.read(1):
                    raise EditorError(f"editor log grew past {MAX_CHUNKS * CHUNK} bytes after the snapshot; "
                                      "rotate editor_log.txt")
    except OSError:
        return []
    if ARMED.encode() in rest:
        found.append(rest)
    return [line.decode("utf-8", errors="replace").strip() for line in found]


def wait_armed(
    log: Path, snapshot: tuple[int, bytes], wait_s: int, sleep: Callable[[float], None], alive: Callable[[], bool]
) -> str:
    """Wait (bounded) for a fresh armed line with the loop playing; stop early when the unit exits."""
    for _ in range(max(1, wait_s // POLL_S)):
        sleep(POLL_S)
        armed = armed_lines(log, snapshot)
        if armed:
            if PLAYING not in armed[-1]:
                raise EditorError(f"the poller armed with the update loop stopped: {armed[-1].strip()}")
            return armed[-1].strip()
        if not alive():
            raise EditorError(f"{UNIT} exited before the poller armed; read editor_log.txt and journalctl --user -u {UNIT}")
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
    if "=" in umu:
        raise EditorError(f"the umu-run path holds '='; env -i would read it as a variable: {umu}")
    return {
        "appdata": appdata, "prefix": prefix, "exe": editor_exe(prefix, appdata), "scene": scene,
        "scene_win": windows_path(scene, prefix), "proton": proton_path(environ, home), "umu": umu, "env": env,
    }


def cmd_start(args: argparse.Namespace, ctx: Mapping[str, object]) -> dict:
    """Start the editor unit with a fae-owned scene and wait for the armed poller."""
    environ, root, run = ctx["environ"], ctx["root"], ctx["run"]
    plan = start_plan(environ, root, args.scene, ctx["home"])
    state = installed_state(plan["appdata"], ctx["pin"])
    if state != {"poller": "ok", "wrapper": "ok"}:
        raise EditorError(f"editor scripts not installed as pinned ({state}); run: editor.py install")
    if unit_active(run, root):
        if not args.restart:
            raise EditorError(f"{UNIT} is already running; pass --restart to stop it first")
        stop_unit(run, root)
    log = plan["appdata"] / "editor_log.txt"
    snapshot = log_snapshot(log)
    rc, _, err = systemctl(run, unit_argv(plan, environ), root)
    if rc != 0:
        raise EditorError(f"systemd-run failed (rc {rc}): {err.strip()[:200]}")
    armed = wait_armed(log, snapshot, args.wait, ctx["sleep"], lambda: unit_active(run, root))
    return {"unit": UNIT, "scene": str(plan["scene"]), "armed": armed}


def cmd_status(environ: Mapping[str, str], root: Path, run: Runner, pin: dict) -> dict:
    """Report the unit state, the installed scripts and the last armed line."""
    appdata = appdata_from_env(environ)
    armed = armed_lines(appdata / "editor_log.txt")
    return {
        "unit": "active" if unit_active(run, root) else "inactive",
        "scripts": installed_state(appdata, pin),
        "last_armed": armed[-1] if armed else None,
    }


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the install, start, stop and status commands; exit 2 on a usage error."""
    parser = argparse.ArgumentParser(prog="editor.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install", help="copy the pinned poller and the autoload wrapper into AppData/scripts")
    start = sub.add_parser("start", help="start the editor unit with a fae-owned scene")
    start.add_argument("--scene", required=True, help=".i3d file inside this checkout")
    start.add_argument("--restart", action="store_true", help="stop a running editor unit first")
    start.add_argument("--wait", type=int, default=DEFAULT_WAIT, help="seconds to wait for the armed poller")
    sub.add_parser("stop", help="stop the editor unit")
    sub.add_parser("status", help="report unit, scripts and the last armed line")
    args = parser.parse_args(argv)
    if getattr(args, "wait", POLL_S) < POLL_S:
        parser.error(f"--wait must be at least {POLL_S} s")
    return args


def dispatch(args: argparse.Namespace, ctx: Mapping[str, object]) -> dict:
    """Run one subcommand; every refusal raises EditorError."""
    root, run = ctx["root"], ctx["run"]
    pin = pinlib.load_pin(root / "tools" / "ge_mcp" / "pin.json")
    ctx = {**ctx, "pin": pin}
    if args.command == "install":
        return cmd_install(appdata_from_env(ctx["environ"]), fetch.checkout_dir(root), pin)
    if args.command == "start":
        return cmd_start(args, ctx)
    if args.command == "stop":
        stop_unit(run, root)
        return {"unit": UNIT, "stopped": True}
    return cmd_status(ctx["environ"], root, run, pin)


def main(
    argv: list[str] | None = None,
    environ: Mapping[str, str] | None = None,
    root: Path = ROOT,
    run: Runner = fetch.subprocess_run,
    sleep: Callable[[float], None] = time.sleep,
    home: Path | None = None,
) -> int:
    """Parse, run one subcommand, print one masked JSON report."""
    args = parse_args(argv)
    home = Path.home() if home is None else home
    ctx = {"environ": os.environ if environ is None else environ, "root": root, "run": run, "sleep": sleep, "home": home}
    try:
        report, rc = {"ok": True, **dispatch(args, ctx)}, 0
    except (EditorError, pinlib.PinError, fetch.FetchError, OSError) as exc:
        report, rc = {"ok": False, "error": str(exc)}, 1
    print(launch.mask(json.dumps(report, indent=2, sort_keys=True), launch.home_pattern(home)))
    return rc


if __name__ == "__main__":
    sys.exit(main())

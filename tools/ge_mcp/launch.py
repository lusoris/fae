# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Serve the pinned GIANTS Editor MCP server (ge-mcp) read-only over stdio.

The upstream server's mailbox runs any Lua the client sends, so the only
read-only boundary is the tool set this launcher registers:

- 15 inspection tools (``ALLOW``); writers, ``run_lua`` and every tool that
  serves GIANTS material (scripts, schemas, API text, foliage layers) are
  never registered;
- action allow-lists for the three action-routed tools (``ACTIONS``), and a
  checkout-root guard on the one ``mod_ops`` path argument;
- a bridge hook that serves scene files only when the open scene lies inside
  this checkout, so a hosted client reads fae-owned scenes only;
- a cross-process lock (``mcp_mailbox.fae.lock`` in the editor AppData
  folder) around every bridge call, so two launchers never overwrite each
  other's request in the one shared mailbox;
- ``viewport_screenshot`` fixed to render mode and ``get_events`` fixed to
  ``clear=False``;
- every text result and error masked: home folder -> ``~``, Steam id ->
  ``<steam-id>``.

Before import, the git-ignored checkout under ``.cache/ge-mcp/src`` must
match ``tools/ge_mcp/pin.json`` byte for byte, and upstream modules load
from source only (no ``__pycache__`` bytecode read or written). See
``tools/ge_mcp/README.md`` and ``docs/adr/0001-giants-editor-mcp.md``.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import importlib.util
import inspect
import math
import os
import re
import stat
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
CHECKOUT = ROOT / ".cache" / "ge-mcp" / "src"

ALLOW: dict[str, str] = {
    "ping_editor": "core",
    "get_events": "core",
    "get_selection": "nodes",
    "get_scene_tree": "nodes",
    "find_nodes": "nodes",
    "node_info": "nodes",
    "list_splines": "splines",
    "spline_info": "splines",
    "terrain_stats": "terrain",
    "audit_ops": "hygiene",
    "i3d_query": "hygiene",
    "traffic_ops": "traffic",
    "mod_ops": "assets",
    "read_log": "vision",
    "viewport_screenshot": "vision",
}

ACTIONS: dict[str, tuple[str, ...]] = {
    "mod_ops": ("desc", "validate", "placeable_validate"),
    "audit_ops": ("scene", "file_refs", "textures", "collisions", "lights"),
    "traffic_ops": ("list", "validate"),
}

SCENE_CODE = "return getSceneFilename()"
STEAM_ID = re.compile(r"\b7656119\d{10}\b")
DRIVE = re.compile(r"^([A-Za-z]):[\\/](.*)$", re.S)
NEVER = re.compile(r"(?!)")
OUTSIDE = "fae launcher: the open scene is outside the fae checkout; only fae-owned scenes are served"
MOD_PATH_ERR = "[ERR] fae launcher: mod_ops reads fae-owned files inside the checkout only"
MOD_DESC_ACTIONS = ("desc", "validate")
RENDER_NOTE = "\n\n(fae launcher: mode is always render; window capture is not served.)"
EVENTS_NOTE = "\n\n(fae launcher: clear is always False; the editor event buffer is never wiped.)"
EVENTS_LIMIT_ERR = "[ERR] fae launcher: get_events limit must be an integer of 0 or more"
# The upstream mailbox is one request and one response file shared by every
# client of the editor; the launcher serialises its bridge calls across
# processes with this lock file next to it. The wait covers the upstream
# default bridge deadline (120 s) plus margin.
MAILBOX_LOCK = "mcp_mailbox.fae.lock"
MAILBOX_WAIT_S = 150.0
LOCK_POLL_S = 0.05
MAILBOX_BUSY = "[ERR] fae launcher: editor mailbox busy: "
MAILBOX_LOCK_ERR = "[ERR] fae launcher: cannot take the editor mailbox lock: "

# Upstream viewport_screenshot removes, requests and reads one fixed image
# file; only the request goes through the mailbox lock. This second lock
# spans the whole call. It is its own file because the call's editor request
# takes the mailbox lock.
SHOT_LOCK = "mcp_screenshot.fae.lock"
SHOT_BUSY = "[ERR] fae launcher: screenshot busy: "
SHOT_LOCK_ERR = "[ERR] fae launcher: cannot take the screenshot lock: "


class LaunchError(Exception):
    """The launcher refuses to start: environment, checkout or tool set is wrong."""


class LockBusy(Exception):
    """Another process held the lock for the whole wait."""


def _load_pinlib() -> ModuleType:
    """Load pinlib.py from this folder by path (tools/ge_mcp is not a package)."""
    spec = importlib.util.spec_from_file_location("ge_mcp_pinlib", HERE / "pinlib.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load pinlib.py next to launch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pinlib = _load_pinlib()


def require_appdata(environ: Mapping[str, str]) -> Path:
    """Return the editor AppData folder from FAE_GE_APPDATA; refuse an unset or missing folder."""
    raw = environ.get("FAE_GE_APPDATA", "")
    if not raw:
        raise LaunchError("FAE_GE_APPDATA is unset or empty; set it to the editor's AppData folder")
    appdata = Path(raw)
    if not appdata.is_dir():
        raise LaunchError(f"FAE_GE_APPDATA is not an existing folder: {raw}")
    return appdata


def require_env(environ: Mapping[str, str]) -> tuple[Path, Path | None]:
    """Return (editor AppData folder, game folder or None) from FAE_GE_* variables."""
    appdata = require_appdata(environ)
    game_raw = environ.get("FAE_GE_GAME_DIR", "")
    if not game_raw:
        return appdata, None
    game = Path(game_raw)
    if not game.is_dir():
        raise LaunchError(f"FAE_GE_GAME_DIR is not an existing folder: {game_raw}")
    return appdata, game


@contextlib.contextmanager
def source_only_imports() -> Iterator[None]:
    """Import from source only: ignore every __pycache__ and write no bytecode.

    verify_tree checks the .py bytes; an unchecked-hash .pyc planted next to
    them would otherwise load instead of the reviewed source.
    """
    saved = (sys.pycache_prefix, sys.dont_write_bytecode)
    with tempfile.TemporaryDirectory(prefix="ge-mcp-pyc-") as empty:
        sys.pycache_prefix, sys.dont_write_bytecode = empty, True
        try:
            yield
        finally:
            sys.pycache_prefix, sys.dont_write_bytecode = saved


def _import_group(group: str) -> ModuleType:
    """Import one upstream tool group module; wrap ImportError with context."""
    try:
        return importlib.import_module(f"ge_mcp.tools.{group}")
    except ImportError as exc:
        raise LaunchError(f"cannot import ge_mcp.tools.{group}: {exc}") from exc


@contextlib.contextmanager
def _on_path(checkout: Path) -> Iterator[None]:
    """Put the checkout first on sys.path for the block; remove it after."""
    entry = str(checkout)
    sys.path.insert(0, entry)
    try:
        yield
    finally:
        if entry in sys.path:
            sys.path.remove(entry)


def load_tools(
    checkout: Path, allow: Mapping[str, str]
) -> tuple[dict[str, Callable], dict[str, ModuleType]]:
    """Import the allow-listed functions from the checkout; sys.path is restored after."""
    with _on_path(checkout):
        modules: dict[str, ModuleType] = {}
        tools: dict[str, Callable] = {}
        for name, group in sorted(allow.items()):
            if group not in modules:
                modules[group] = _import_group(group)
            fn = getattr(modules[group], name, None)
            if not callable(fn):
                raise LaunchError(f"tool {name} is missing or not callable in ge_mcp.tools.{group}")
            tools[name] = fn
        return tools, modules


def upstream_bridge(checkout: Path) -> Callable:
    """Return the upstream mailbox function ge_mcp.bridge.bridge from the checkout."""
    with _on_path(checkout):
        try:
            module = importlib.import_module("ge_mcp.bridge")
        except ImportError as exc:
            raise LaunchError(f"cannot import ge_mcp.bridge: {exc}") from exc
    fn = getattr(module, "bridge", None)
    if not callable(fn):
        raise LaunchError("ge_mcp.bridge.bridge is missing or not callable")
    return fn


def _try_lock(fd: int) -> bool:
    """Take an exclusive lock on fd without blocking; False when another process holds it."""
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock(fd: int) -> None:
    """Release the lock _try_lock took on fd (Windows needs it before close)."""
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire(fd: int, wait_s: float, sleep: Callable[[float], None], clock: Callable[[], float]) -> None:
    """Poll _try_lock until it succeeds or wait_s passes; raise LockBusy after."""
    deadline = clock() + wait_s
    for _ in range(math.ceil(wait_s / LOCK_POLL_S) + 1):
        if _try_lock(fd):
            return
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(LOCK_POLL_S, remaining))
    raise LockBusy(f"another process held the lock for {wait_s:g} s")


@contextlib.contextmanager
def exclusive_lock(
    path: Path, wait_s: float, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic
) -> Iterator[None]:
    """Hold an exclusive cross-process lock on path for the block; wait up to wait_s.

    The lock file is created 0600, never followed through a symlink, never
    deleted, and must be a regular file. Raises LockBusy when another process
    holds it for the whole wait (wait_s 0 = one try), OSError when it cannot
    be opened or locked.
    """
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"lock path is not a regular file: {path.name}")
        _acquire(fd, wait_s, sleep, clock)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def home_pattern(home: Path) -> re.Pattern[str]:
    """Match the home folder in Linux form and in Wine drive form (Z:\\... or z:/...)."""
    parts = [part for part in home.parts if part not in ("/", "\\", home.anchor)]
    if not parts:
        return NEVER
    body = r"[\\/]" + r"[\\/]".join(re.escape(part) for part in parts)
    return re.compile(r"(?:[Zz]:)?" + body + r"(?![A-Za-z0-9_])", re.IGNORECASE)


def mask(text: str, home_re: re.Pattern[str]) -> str:
    """Replace the home folder with ~ and every Steam id with <steam-id>."""
    return STEAM_ID.sub("<steam-id>", home_re.sub("~", text))


def masked(fn: Callable, home_re: re.Pattern[str]) -> Callable:
    """Wrap a tool: mask str results and every error text; keep other results as they are."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        """Call the tool; mask a str result and turn any error into a masked RuntimeError."""
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            raise RuntimeError(mask(f"{type(exc).__name__}: {exc}", home_re)) from None
        if isinstance(result, str):
            return mask(result, home_re)
        return result

    return wrapper


def find_prefix(appdata: Path) -> Path | None:
    """Return the Wine prefix that holds appdata (parent of drive_c with dosdevices), or None."""
    for parent in appdata.absolute().parents:
        if parent.name.lower() == "drive_c" and (parent.parent / "dosdevices").is_dir():
            return parent.parent
    return None


def _drive_path(letter: str, rest: str, prefix: Path | None, text: str) -> Path | None:
    """Map a Windows drive path to the host through the Wine prefix's dosdevices links."""
    if prefix is None:
        return Path(text) if os.name == "nt" else None
    parts = [part for part in re.split(r"[\\/]+", rest) if part]
    return (prefix / "dosdevices" / (letter.lower() + ":")).joinpath(*parts).resolve(strict=False)


def host_path(raw: str, prefix: Path | None, home: Path) -> Path | None:
    """Convert an editor- or client-given path to a host path; None when it cannot be placed."""
    text = raw.strip()
    if not text:
        return None
    if text == "~":
        return home
    if text.startswith(("~/", "~\\")):
        text = str(home) + "/" + text[2:].replace("\\", "/")
    drive = DRIVE.match(text)
    if drive:
        return _drive_path(drive.group(1), drive.group(2), prefix, text)
    if text.startswith("/"):
        return Path(text)
    return None


def inside(path: Path, root: Path) -> bool:
    """True when path, symlinks resolved, lies inside root."""
    try:
        return path.resolve(strict=False).is_relative_to(root.resolve(strict=False))
    except (OSError, RuntimeError):
        return False


def scene_bridge(original: Callable, prefix: Path | None, home: Path, root: Path) -> Callable:
    """Wrap an upstream bridge: serve the open scene's file only when it lies inside root."""

    def bridge(code, *args, **kwargs):
        """Call the upstream bridge; convert or refuse the reply to the scene-path query."""
        reply = original(code, *args, **kwargs)
        if not isinstance(code, str) or code.strip() != SCENE_CODE:
            return reply
        if not isinstance(reply, dict) or not reply.get("ok"):
            return reply
        if not str(reply.get("result") or "").strip():
            return reply
        path = host_path(str(reply["result"]), prefix, home)
        if path is None or not inside(path, root):
            return {"ok": False, "result": OUTSIDE}
        return {"ok": True, "result": str(path.resolve(strict=False))}

    return bridge


def mailbox_bridge(original: Callable, lock_path: Path, wait_s: float = MAILBOX_WAIT_S) -> Callable:
    """Wrap an upstream bridge: one request at a time in the editor mailbox across launchers."""

    def bridge(code, *args, **kwargs):
        """Hold the mailbox lock around one upstream call; a busy or broken lock is a failed reply."""
        stack = contextlib.ExitStack()
        try:
            stack.enter_context(exclusive_lock(lock_path, wait_s))
        except LockBusy as exc:
            return {"ok": False, "result": MAILBOX_BUSY + str(exc)}
        except OSError as exc:
            return {"ok": False, "result": MAILBOX_LOCK_ERR + type(exc).__name__}
        with stack:
            return original(code, *args, **kwargs)

    return bridge


def patch_bridges(original: Callable, hook: Callable[[Callable], Callable]) -> list[str]:
    """Replace every reference to the upstream bridge in loaded ge_mcp modules; return them.

    Group modules, helpers.py (the call_helper path of nodes, splines,
    traffic and materials) and ge_mcp.bridge itself each bind their own
    name, so every module attribute that is ``original`` gets the one hooked
    function; later ``from .bridge import bridge`` imports see it too.
    """
    hooked = hook(original)
    patched = []
    for name, module in sorted(sys.modules.items()):
        if name != "ge_mcp" and not name.startswith("ge_mcp."):
            continue
        for attr, value in sorted(vars(module).items()):
            if value is original:
                setattr(module, attr, hooked)
                patched.append(f"{name}.{attr}")
    return patched


def narrow(tools: dict[str, Callable], *, shot_lock: Path, wait_s: float = MAILBOX_WAIT_S) -> dict[str, Callable]:
    """Pin viewport_screenshot to render mode and get_events to clear=False."""
    shot, events = tools["viewport_screenshot"], tools["get_events"]

    def viewport_screenshot(width: int = 1280, height: int = 720):
        """Call the upstream screenshot in render mode under the screenshot lock; the upstream text replaces this."""
        stack = contextlib.ExitStack()
        try:
            stack.enter_context(exclusive_lock(shot_lock, wait_s))
        except LockBusy as exc:
            return SHOT_BUSY + str(exc)
        except OSError as exc:
            return SHOT_LOCK_ERR + type(exc).__name__
        with stack:
            return shot(mode="render", width=width, height=height)

    def get_events(limit: int = 50, since: int = 0):
        """Call the upstream event read with clear=False; a limit that is no int of 0 or more is refused."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            return EVENTS_LIMIT_ERR
        return events(limit=limit, since=since, clear=False)

    viewport_screenshot.__doc__ = (shot.__doc__ or "") + RENDER_NOTE
    get_events.__doc__ = (events.__doc__ or "") + EVENTS_NOTE
    out = dict(tools)
    out["viewport_screenshot"] = viewport_screenshot
    out["get_events"] = get_events
    return out


def _mod_path(bound: inspect.BoundArguments, prefix: Path | None, home: Path, root: Path) -> str | None:
    """Check and convert mod_ops' path in place; return the refusal text or None.

    An empty path is refused: upstream then walks up from the open scene,
    which can leave the checkout. desc and validate read <path>/modDesc.xml,
    so that file, symlinks resolved, must lie inside the checkout too.
    """
    raw = str(bound.arguments.get("path", ""))
    if raw.strip() == "":
        return MOD_PATH_ERR
    path = host_path(raw, prefix, home)
    if path is None or not inside(path, root):
        return MOD_PATH_ERR
    if bound.arguments.get("action") in MOD_DESC_ACTIONS and not inside(path / "modDesc.xml", root):
        return MOD_PATH_ERR
    bound.arguments["path"] = str(path.resolve(strict=False))
    return None


def _guarded(name: str, original: Callable, allowed: tuple[str, ...], prefix, home: Path, root: Path) -> Callable:
    """Wrap one action-routed tool with its action allow-list (and mod_ops' path guard)."""
    signature = inspect.signature(original)

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        """Refuse an action off the allow-list or a mod path outside the root; else call the tool."""
        try:
            bound = signature.bind(*args, **kwargs)
        except TypeError as exc:
            return "[ERR] fae launcher: " + str(exc)
        bound.apply_defaults()
        if bound.arguments.get("action") not in allowed:
            return f"[ERR] fae launcher allows {name} actions: " + ", ".join(allowed)
        if name == "mod_ops":
            refusal = _mod_path(bound, prefix, home, root)
            if refusal is not None:
                return refusal
        return original(*bound.args, **bound.kwargs)

    return wrapper


def guard_actions(
    tools: dict[str, Callable], actions: Mapping[str, tuple[str, ...]], prefix, home: Path, root: Path
) -> dict[str, Callable]:
    """Return tools with every action-routed entry wrapped by its allow-list."""
    out = dict(tools)
    for name, allowed in sorted(actions.items()):
        if name in tools:
            out[name] = _guarded(name, tools[name], allowed, prefix, home, root)
    return out


def build(tools: dict[str, Callable], prefix, home: Path, root: Path, *, shot_lock: Path) -> dict[str, Callable]:
    """Compose narrow -> guard_actions -> masked (masking outermost) over every tool."""
    home_re = home_pattern(home)
    guarded = guard_actions(narrow(tools, shot_lock=shot_lock), ACTIONS, prefix, home, root)
    return {name: masked(fn, home_re) for name, fn in guarded.items()}


def register(server, tools: dict[str, Callable], annotations) -> list[str]:
    """Register exactly the allow-list on server; refuse any other tool set."""
    extra, missing = sorted(set(tools) - set(ALLOW)), sorted(set(ALLOW) - set(tools))
    if extra or missing:
        raise LaunchError(f"tool set differs from the allow-list: extra {extra}, missing {missing}")
    names = sorted(tools)
    for name in names:
        server.tool(name=name, annotations=annotations)(tools[name])
    return names


def _fail(exc: Exception, home: Path) -> int:
    """Print one masked refusal line on stderr (stdout is the MCP channel); return 2."""
    print(f"ge-mcp launch: {mask(str(exc), home_pattern(home))}", file=sys.stderr)
    return 2


def _set_editor_env(appdata: Path, game: Path | None) -> None:
    """Set the upstream variables from the FAE_GE_* ones before any upstream import."""
    os.environ["GE_APPDATA"] = str(appdata)
    if game is None:
        os.environ.pop("GE_GAME_DIR", None)
    else:
        os.environ["GE_GAME_DIR"] = str(game)


def main() -> int:
    """Check env and pin, load the allow-listed tools, serve them over stdio."""
    home = Path.home()
    try:
        appdata, game = require_env(os.environ)
        pinlib.verify_tree(CHECKOUT, pinlib.load_pin(HERE / "pin.json"))
    except (LaunchError, pinlib.PinError) as exc:
        return _fail(exc, home)
    _set_editor_env(appdata, game)
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    with source_only_imports():
        try:
            tools, _ = load_tools(CHECKOUT, ALLOW)
            prefix, lock = find_prefix(appdata), appdata / MAILBOX_LOCK
            patch_bridges(
                upstream_bridge(CHECKOUT),
                lambda original: scene_bridge(mailbox_bridge(original, lock), prefix, home, ROOT),
            )
            server = FastMCP("ge-mcp")
            hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
            register(server, build(tools, prefix, home, ROOT, shot_lock=appdata / SHOT_LOCK), hints)
        except LaunchError as exc:
            return _fail(exc, home)
        server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())

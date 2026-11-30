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
import os
import re
import sys
import tempfile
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
RENDER_NOTE = "\n\n(fae launcher: mode is always render; window capture is not served.)"
EVENTS_NOTE = "\n\n(fae launcher: clear is always False; the editor event buffer is never wiped.)"


class LaunchError(Exception):
    """The launcher refuses to start: environment, checkout or tool set is wrong."""


def _load_pinlib() -> ModuleType:
    """Load pinlib.py from this folder by path (tools/ge_mcp is not a package)."""
    spec = importlib.util.spec_from_file_location("ge_mcp_pinlib", HERE / "pinlib.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load pinlib.py next to launch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pinlib = _load_pinlib()


def require_env(environ: Mapping[str, str]) -> tuple[Path, Path | None]:
    """Return (editor AppData folder, game folder or None) from FAE_GE_* variables."""
    raw = environ.get("FAE_GE_APPDATA", "")
    if not raw:
        raise LaunchError("FAE_GE_APPDATA is unset or empty; set it to the editor's AppData folder")
    appdata = Path(raw)
    if not appdata.is_dir():
        raise LaunchError(f"FAE_GE_APPDATA is not an existing folder: {raw}")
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


def load_tools(
    checkout: Path, allow: Mapping[str, str]
) -> tuple[dict[str, Callable], dict[str, ModuleType]]:
    """Import the allow-listed functions from the checkout; sys.path is restored after."""
    entry = str(checkout)
    sys.path.insert(0, entry)
    try:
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
    finally:
        if entry in sys.path:
            sys.path.remove(entry)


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


def patch_bridges(modules: Mapping[str, ModuleType], hook: Callable[[Callable], Callable]) -> list[str]:
    """Replace the module-global bridge of each group module that has one; return their names."""
    patched = []
    for group, module in sorted(modules.items()):
        current = getattr(module, "bridge", None)
        if callable(current):
            setattr(module, "bridge", hook(current))
            patched.append(group)
    return patched


def narrow(tools: dict[str, Callable]) -> dict[str, Callable]:
    """Pin viewport_screenshot to render mode and get_events to clear=False."""
    shot, events = tools["viewport_screenshot"], tools["get_events"]

    def viewport_screenshot(width: int = 1280, height: int = 720):
        """Call the upstream screenshot in render mode; the upstream text replaces this."""
        return shot(mode="render", width=width, height=height)

    def get_events(limit: int = 50, since: int = 0):
        """Call the upstream event read with clear=False; the upstream text replaces this."""
        return events(limit=limit, since=since, clear=False)

    viewport_screenshot.__doc__ = (shot.__doc__ or "") + RENDER_NOTE
    get_events.__doc__ = (events.__doc__ or "") + EVENTS_NOTE
    out = dict(tools)
    out["viewport_screenshot"] = viewport_screenshot
    out["get_events"] = get_events
    return out


def _mod_path(bound: inspect.BoundArguments, prefix: Path | None, home: Path, root: Path) -> str | None:
    """Check and convert mod_ops' path in place; return the refusal text or None."""
    raw = bound.arguments.get("path", "")
    if raw == "":
        return None
    path = host_path(str(raw), prefix, home)
    if path is None or not inside(path, root):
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


def build(tools: dict[str, Callable], prefix, home: Path, root: Path) -> dict[str, Callable]:
    """Compose narrow -> guard_actions -> masked (masking outermost) over every tool."""
    home_re = home_pattern(home)
    guarded = guard_actions(narrow(tools), ACTIONS, prefix, home, root)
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
            tools, modules = load_tools(CHECKOUT, ALLOW)
            prefix = find_prefix(appdata)
            patch_bridges(modules, lambda original: scene_bridge(original, prefix, home, ROOT))
            server = FastMCP("ge-mcp")
            hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
            register(server, build(tools, prefix, home, ROOT), hints)
        except LaunchError as exc:
            return _fail(exc, home)
        server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())

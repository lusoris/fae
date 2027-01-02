# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/ge_mcp/launch.py and tools/ge_mcp/pinlib.py on a fake upstream tree.

The fixture is built in a temporary directory: a fake ``ge_mcp`` package
with the upstream tool signatures and a recording bridge stub, a fake repo
root under a fake home folder, and a fake Wine prefix. No editor or mcp
package is needed. Tests that require the pinned checkout skip without it.

Classes: positive (the allow-list serves and converts what it should),
negative (writers, GIANTS-material tools, wrong actions, foreign paths and
tampered pins are refused), boundary (fixed wrapper signatures, defaults,
chunk edges, masking edges).
"""

from __future__ import annotations

import ast
import asyncio
import concurrent.futures
import contextlib
import functools
import errno
import hashlib
import importlib.metadata
import importlib.util
import inspect
import io
import json
import logging
import math
import os
import pathlib
import py_compile
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import xml.etree.ElementTree as ET
from collections import UserList
from unittest import mock

from tool_loader import ROOT, load_tool

launch = load_tool("tools/ge_mcp/launch.py")
fetch = load_tool("tools/ge_mcp/fetch.py")
probe = load_tool("tools/ge_mcp/probe.py")
pinlib = launch.pinlib

EXPECTED = {
    "ping_editor", "get_events", "get_selection", "i3d_query", "mod_ops", "read_log", "viewport_screenshot",
}
RECURSIVE = {
    "get_scene_tree", "find_nodes", "node_info", "list_splines", "spline_info",
    "terrain_stats", "audit_ops", "traffic_ops",
}
FORBIDDEN = {
    "run_lua", "setup", "batch_ops", "save_scene", "list_foliage_layers", "read_script",
    "list_scripts", "xml_schema", "search_api", "api_signature", "list_snippets",
}
FAKE_STEAM_ID = "7656119" + "0123456789"
SCENE = "return getSceneFilename()"

BRIDGE = '''
DEFAULT_TIMEOUT = 5.0
SCENE = ""
HISTORY = ""
CALLS = []
TOOL_CALLS = []


def bridge(code, timeout=DEFAULT_TIMEOUT):
    CALLS.append(code)
    if code.strip() == "return getSceneFilename()":
        return {"ok": True, "result": SCENE}
    if code.startswith("if type(geMcpUpdate)"):
        return {"ok": True, "result": HISTORY}
    return {"ok": True, "result": "pong"}
'''

# The upstream tools' scene lookup shape: a refused or empty reply comes back
# as the no-scene sentence followed by the bridge result text.
NO_SCENE = "Could not get the scene filename from the editor.\n"


def history_reply(scene: str, generation: str = "1", opened: str = "1", seq: str = "10") -> str:
    """Return the fixed history query's reply: poller identity, open event, sequence and scene."""
    return f"function:{generation}\ntable:1:{opened}\n{seq}\n{scene}"
READ_SCENE = '''
    r = bridge("return getSceneFilename()", timeout=6.0)
    if not r["ok"] or not (r["result"] or "").strip():
        return "Could not get the scene filename from the editor.\\n" + r["result"]
    return "scene:" + r["result"].strip()
'''

# A helper module that binds its own bridge name, like upstream helpers.py:
# tool groups reach the mailbox through it without importing bridge.
HELPERS = '''from .bridge import bridge, DEFAULT_TIMEOUT
from pathlib import Path

HELPERS_PATH = Path(__file__).resolve().parent.parent / "lua" / "ge_mcp_helpers.lua"


def lua_args(args):
    """Encode the empty selection argument table."""
    return "{}"


def inject_helpers():
    """Mirror the pinned helper's two path calls and return the recorded bridge reply."""
    if not HELPERS_PATH.is_file():
        return "missing"
    return bridge(HELPERS_PATH.read_text(encoding="utf-8"))


def call_helper(name, arg):
    r = bridge(f"return {name}({arg!r})", timeout=DEFAULT_TIMEOUT)
    return ("[OK]\\n" if r["ok"] else "[ERROR]\\n") + r["result"]
'''

GROUPS = {
    "core": '''from ..bridge import bridge, TOOL_CALLS


def ping_editor():
    return bridge('return "pong"')["result"]


def get_events(limit=50, since=0, clear=False):
    return f"get_events limit={limit} since={since} clear={clear}"


def run_lua(code, force=False):
    return "WROTE"


def setup(install_poller=False):
    return "WROTE"


def batch_ops(ops):
    return "WROTE"


def save_scene():
    return "WROTE"
''',
    "nodes": '''from ..helpers import call_helper


def get_selection():
    return call_helper("selectionInfo", {})


def get_scene_tree(node="", depth=3, max_nodes=400):
    return f"get_scene_tree node={node} depth={depth} max_nodes={max_nodes}"


def find_nodes(pattern, limit=60):
    return f"find_nodes pattern={pattern} limit={limit}"


def node_info(node, bounds=False):
    return f"node_info node={node} bounds={bounds}"
''',
    "splines": '''from ..helpers import call_helper


def list_splines(query=""):
    return f"list_splines query={query}"


def spline_info(spline):
    return call_helper("splineInfo", spline)
''',
    "terrain": '''from ..bridge import bridge, TOOL_CALLS


def terrain_stats(spline, step=2.0):
    TOOL_CALLS.append(("terrain_stats", spline, step))
    return f"terrain_stats spline={spline} step={step}"


def list_foliage_layers():
    return "GIANTS foliage layers"
''',
    "hygiene": '''from ..bridge import bridge, TOOL_CALLS


def audit_ops(action="scene"):
    TOOL_CALLS.append("audit_ops")
    return f"audit_ops action={action}"


def i3d_query(xpath, limit=40, count_only=False):
    TOOL_CALLS.append("i3d_query")''' + READ_SCENE,
    "traffic": '''from ..bridge import TOOL_CALLS


def traffic_ops(action="validate", node="traffsplines", gap_tolerance=1.0):
    TOOL_CALLS.append("traffic_ops")
    return f"traffic_ops action={action} node={node}"
''',
    "assets": '''from ..bridge import bridge, TOOL_CALLS


def mod_ops(action, path=""):
    TOOL_CALLS.append("mod_ops")
    if path:
        return f"mod_ops action={action} path={path}"''' + READ_SCENE,
    "vision": '''from ..bridge import bridge


def read_log(lines=60, mode="new"):
    return f"read_log lines={lines} mode={mode}"


def viewport_screenshot(mode="window", width=1280, height=720):
    return ("image", mode, width, height)
''',
}

TOOLS_INIT = "from . import core, nodes, splines, terrain, hygiene, traffic, assets, vision\n"


def write_tree(base: pathlib.Path, groups: dict[str, str]) -> pathlib.Path:
    """Write the fake upstream tree (with a LICENSE) under base/src and return it."""
    src = base / "src"
    tools = src / "ge_mcp" / "tools"
    tools.mkdir(parents=True)
    (src / "LICENSE").write_text("MIT fixture licence\n", encoding="utf-8")
    (src / "ge_mcp" / "__init__.py").write_text("", encoding="utf-8")
    (src / "ge_mcp" / "bridge.py").write_text(BRIDGE, encoding="utf-8")
    (src / "ge_mcp" / "helpers.py").write_text(HELPERS, encoding="utf-8")
    (src / "lua").mkdir()
    (src / launch.HELPERS_REL).write_bytes(b"return 'reviewed helper'\n")
    (tools / "__init__.py").write_text(TOOLS_INIT, encoding="utf-8")
    for group, body in groups.items():
        (tools / f"{group}.py").write_text(body, encoding="utf-8")
    return src


def fixture_pin(src: pathlib.Path) -> dict:
    """Build a pin over every file of the fake tree, the way fetch.py pins upstream."""
    files = {}
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = path.relative_to(src).as_posix()
        files[rel] = {"sha256": pinlib.sha256_file(path), "size": path.stat().st_size}
    return {"license": {"file": "LICENSE", "sha256": files["LICENSE"]["sha256"]}, "files": files}


def drop_ge_modules() -> None:
    """Forget every imported fake upstream module so each test imports its own tree."""
    for key in [k for k in sys.modules if k == "ge_mcp" or k.startswith("ge_mcp.")]:
        del sys.modules[key]


class FakeServer:
    """Record server.tool registrations like FastMCP's decorator API."""

    def __init__(self) -> None:
        """Start with no recorded registrations."""
        self.calls: list[tuple[str, object, object]] = []

    def tool(self, name, annotations):
        """Return a decorator that records ``name`` and ``annotations``."""
        def decorate(fn):
            """Record the registration and return the function unchanged."""
            self.calls.append((name, annotations, fn))
            return fn

        return decorate


def _restore_bytecode(flag: bool) -> None:
    """Restore sys.dont_write_bytecode to ``flag``."""
    sys.dont_write_bytecode = flag


def _restore_path(saved: list[str]) -> None:
    """Restore sys.path in place from ``saved``."""
    sys.path[:] = saved


@contextlib.contextmanager
def _editor_environment(**values: str):
    """Set editor fixture variables and restore only the keys the fixture owns."""
    # patch.dict would clear all of os.environ during restoration.
    saved = {key: os.environ.get(key) for key in (*values, "GE_APPDATA", "GE_GAME_DIR")}
    try:
        os.environ.update(values)
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _request_id(req_path: pathlib.Path) -> str | None:
    """Return the request id from req_path, or None while absent or partly written."""
    try:
        return ET.fromstring(req_path.read_bytes()).findtext("id", "")
    except (ET.ParseError, FileNotFoundError):
        return None


async def _await_event(event: threading.Event, polls: int = 500) -> bool:
    """Poll a threading.Event on the asyncio loop within a scalar poll bound."""
    for _ in range(polls):
        if event.is_set():
            return True
        await asyncio.sleep(0.01)
    return event.is_set()


def _wait_release(release, stop: threading.Event, deadline: float) -> None:
    """Poll release() under stop and deadline with a scalar iteration cap."""
    for _ in range(1200):
        if stop.is_set() or time.monotonic() >= deadline or release():
            return
        stop.wait(0.01)


def _replay_bridge_and_release(upstream, box: pathlib.Path, wrapped: bool):
    """Build the wrapped or raw bridge and its request-1 release predicate for replay."""
    if not wrapped:
        def release_overwritten(first_id: str) -> bool:
            """Release once request 2 has overwritten REQ_PATH with a different id."""
            current = _request_id(upstream.REQ_PATH)
            return current is not None and current != "" and current != first_id

        return upstream.bridge, release_overwritten
    waited = threading.Event()

    def tracking_sleep(seconds: float) -> None:
        """Signal on first poll sleep that mailbox_bridge saw request 1 unconsumed, then sleep."""
        waited.set()
        time.sleep(seconds)

    def release_waited(_first_id: str) -> bool:
        """Release once mailbox_bridge has waited on the unconsumed request."""
        return waited.is_set()

    return launch.mailbox_bridge(upstream.bridge, box / launch.MAILBOX_LOCK, sleep=tracking_sleep), release_waited


def _delayed_delete_poller(upstream, stop: threading.Event, seen: list[str], release_first) -> None:
    """Echo each request and keep request 1 in place until release_first(request_id) holds."""
    deadline = time.monotonic() + 12.0
    partial = upstream.RESP_PATH.with_suffix(".tmp")
    for _ in range(1200):
        if stop.is_set() or time.monotonic() >= deadline:
            break
        if not upstream.REQ_PATH.is_file():
            stop.wait(0.01)
            continue
        try:
            root = ET.fromstring(upstream.REQ_PATH.read_bytes())
        except (ET.ParseError, FileNotFoundError):
            stop.wait(0.01)
            continue
        request_id = root.findtext("id", "")
        seen.append(request_id)
        body = (f"<mcpResponse><id>{request_id}</id><ok>true</ok>"
                f"<result>{root.findtext('code')}</result></mcpResponse>")
        partial.write_text(body, encoding="utf-8")
        os.replace(partial, upstream.RESP_PATH)
        if len(seen) == 1:
            _wait_release(lambda: release_first(request_id), stop, deadline)
        upstream.REQ_PATH.unlink(missing_ok=True)


class FakeKernel32:
    """Scripted Win32 kernel32 stand-in recording CreateFileW, handle queries and CloseHandle."""

    def __init__(self, handles: dict[int, int | None], open_handle: int = 100,
                 target_handle: int | None = None) -> None:
        """Map handles to dwFileAttributes (None fails query) and set the opened handle."""
        self.handles = dict(handles)
        self.open_handle = open_handle
        self.target_handle = target_handle
        self.creates: list[tuple[object, ...]] = []
        self.closed: list[int] = []

    def CreateFileW(self, path, access, share, security, disposition, flags, template):
        """Record arguments; follow to target_handle only when OPEN_REPARSE_POINT is omitted."""
        self.creates.append((path, access, share, security, disposition, flags, template))
        if self.target_handle is not None and not (flags & pinlib.FILE_FLAG_OPEN_REPARSE_POINT):
            return self.target_handle
        return self.open_handle

    def GetFileInformationByHandle(self, handle, info_ptr):
        """Populate dwFileAttributes from handles, or return 0 when mapped to None."""
        attrs = self.handles.get(handle)
        if attrs is None:
            return 0
        info_ptr.contents.dwFileAttributes = attrs
        return 1

    def CloseHandle(self, handle):
        """Record handle closure and return 1."""
        self.closed.append(handle)
        return 1


@contextlib.contextmanager
def _stub_msvcrt(open_osfhandle):
    """Install a stub msvcrt module in sys.modules for the block and restore sys.modules after."""
    fake = types.ModuleType("msvcrt")
    fake.open_osfhandle = open_osfhandle
    with mock.patch.dict(sys.modules, {"msvcrt": fake}):
        yield fake


class Fixture(unittest.TestCase):
    """Fake tree, fake home with the repo root inside it, fake Wine prefix."""

    def setUp(self) -> None:
        """Build the fake tree, a home holding the repo root and a Wine prefix with c: and z: links."""
        drop_ge_modules()
        self.saved_path = list(sys.path)
        self.addCleanup(_restore_path, self.saved_path)
        self.saved_no_pyc = sys.dont_write_bytecode
        self.addCleanup(_restore_bytecode, self.saved_no_pyc)
        sys.dont_write_bytecode = True
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = pathlib.Path(self.tmp.name).resolve()
        self.src = write_tree(self.base, GROUPS)
        self.home = self.base / "home" / "user"
        self.root = self.home / "repo"
        (self.root / "scenes").mkdir(parents=True)
        self.home_re = launch.home_pattern(self.home)
        (self.root / "scenes" / "map.i3d").write_bytes(b"<i3D/>\n")
        (self.root / "mods" / "bullshift").mkdir(parents=True)
        self.prefix = self.base / "prefix"
        self.appdata = self.prefix / "drive_c" / "users" / "steamuser" / "AppData" / "Local" / "GE"
        self.appdata.mkdir(parents=True)
        self.shot_lock = self.appdata / launch.SHOT_LOCK
        (self.prefix / "dosdevices").mkdir()
        try:
            os.symlink("../drive_c", self.prefix / "dosdevices" / "c:")
            os.symlink("/", self.prefix / "dosdevices" / "z:")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable here, the Wine prefix fixture needs them: {exc}")

    def tearDown(self) -> None:
        """Forget the fake modules imported during the test."""
        drop_ge_modules()

    def load(self, allow=None):
        """Load the fake tree's tools for ``allow``, the launcher allow-list by default."""
        wanted = launch.ALLOW if allow is None else allow
        if "ge_mcp" in sys.modules:
            return launch.load_tools(wanted, self.home_re)
        with launch.snapshot_imports(self.src, fixture_pin(self.src)):
            return launch.load_tools(wanted, self.home_re)

    def dependency_sync(self, rc: int = 0) -> pathlib.Path:
        """Sync fixture dependency bytes with a stub uv and return the receipt path."""
        cache = fetch.venv_dir(self.root).parent
        cache.mkdir(parents=True, exist_ok=True)
        returncode = (rc, "", "uv pip sync: exit 1")

        def uv(argv, cwd, timeout):
            """Model successful venv creation and a configurable dependency sync result."""
            if argv[:2] == ["uv", "venv"]:
                venv = fetch.venv_dir(self.root)
                python = fetch.venv_python(self.root)
                python.parent.mkdir(parents=True, exist_ok=True)
                python.touch()
                (venv / "pyvenv.cfg").touch()
                return (0, "", "")
            self.assertEqual(argv[:3], ["uv", "pip", "sync"])
            self.assertGreater(timeout, 0)
            self.assertEqual(pathlib.Path(argv[-1]).read_bytes(), launch.requirements_bytes(cwd))
            return returncode

        fetch.sync_venv(self.root, uv)
        return cache / launch.SYNC_RECEIPT

    def write_launch_pin_and_lock(self, lock: bytes) -> pathlib.Path:
        """Create a fixture pin and dependency lock for launch.main."""
        (self.base / "pin.json").write_text(json.dumps(fixture_pin(self.src)), encoding="utf-8")
        requirements = self.root / "tools" / "ge_mcp" / "requirements.txt"
        requirements.parent.mkdir(parents=True)
        requirements.write_bytes(lock)
        return requirements

    def child(self, script: str, *args: str, timeout: float):
        """Run an isolated Python child for a shutdown or blocking-I/O replay."""
        argv = [sys.executable, "-I", "-B", "-c", script, str(launch.HERE / "launch.py"), *args]
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)

    def stub(self):
        """Return the fake upstream bridge module."""
        return sys.modules["ge_mcp.bridge"]

    def pinned_bridge_path(self) -> pathlib.Path:
        """Find the pinned bridge or skip when the checkout is absent."""
        source = launch.CHECKOUT / "ge_mcp" / "bridge.py"
        if not source.is_file():
            self.skipTest("no upstream checkout at .cache/ge-mcp/src (run tools/ge_mcp/fetch.py fetch)")
        return source

    def pinned_bridge_assignment(self, name: str) -> ast.expr:
        """Read the expression assigned to name in the pinned bridge without importing it."""
        tree = ast.parse(self.pinned_bridge_path().read_text(encoding="utf-8"))
        values = [node.value for node in tree.body if isinstance(node, ast.Assign)
                  and [getattr(target, "id", None) for target in node.targets] == [name]]
        self.assertEqual(len(values), 1)
        return values[0]

    def z_form(self, path: pathlib.Path) -> str:
        """Return ``path`` the way the editor names it through the Z: drive."""
        return "Z:" + str(path).replace("/", "\\")

    def hooked(self, prefix="unset"):
        """Load the tools with the scene bridge hook on ``prefix``."""
        tools, _ = self.load()
        use = self.prefix if prefix == "unset" else prefix
        launch.patch_bridges(self.stub().bridge, lambda b: launch.scene_bridge(b, use, self.home, self.root))
        return tools

    def link_directory(self, link: pathlib.Path, target: pathlib.Path) -> None:
        """Create a directory symlink, or skip with the platform's reason."""
        try:
            link.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"directory symlinks unavailable here: {exc}")


class AllowListPins(Fixture):
    """The allow-list is pinned by literals here; a planted writer or GIANTS tool turns these red."""

    def test_allow_equals_expected(self) -> None:
        """ALLOW equals the pinned literal set."""
        self.assertEqual(set(launch.ALLOW), EXPECTED)

    def test_allow_disjoint_from_forbidden(self) -> None:
        """ALLOW shares no name with the forbidden writers and GIANTS-material tools."""
        self.assertTrue(set(launch.ALLOW).isdisjoint(FORBIDDEN), sorted(set(launch.ALLOW) & FORBIDDEN))

    def test_register_records_exactly_expected(self) -> None:
        """register hands exactly the pinned set to the server."""
        tools, _ = self.load()
        server = FakeServer()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        names = launch.register(server, built, object(), object())
        self.assertEqual({name for name, _, _ in server.calls}, EXPECTED)
        self.assertEqual(names, sorted(EXPECTED))

    def test_action_allow_lists(self) -> None:
        """The action allow-lists are pinned; scene writers are not on them."""
        self.assertEqual(launch.ACTIONS["mod_ops"], ("desc", "validate", "placeable_validate"))
        self.assertTrue(RECURSIVE.isdisjoint(launch.ACTIONS))


class Positive(Fixture):
    """What the launcher serves and converts."""

    def test_register_sorted_with_separate_log_annotations(self) -> None:
        """Only read_log receives its own annotations; other tools share the same object."""
        tools, _ = self.load()
        server, hints, log_hints = FakeServer(), object(), object()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        names = launch.register(server, built, hints, log_hints)
        self.assertEqual(names, sorted(names))
        for name, annotations, _ in server.calls:
            self.assertIs(annotations, log_hints if name == "read_log" else hints)

    def test_load_tools_returns_callables_and_groups(self) -> None:
        """Load the seven served callables from their five group modules."""
        tools, modules = self.load()
        self.assertEqual(set(tools), EXPECTED)
        self.assertTrue(all(callable(fn) for fn in tools.values()))
        self.assertEqual(set(modules), {"core", "nodes", "hygiene", "assets", "vision"})

    def test_patch_bridges_patches_every_bridge_name(self) -> None:
        """patch_bridges replaces the bridge in ge_mcp.bridge, helpers and every group that binds it."""
        self.load()
        original = self.stub().bridge
        hooked = []
        patched = launch.patch_bridges(original, lambda b: hooked.append(b) or (lambda *a, **k: b(*a, **k)))
        self.assertEqual(patched, [
            "ge_mcp.bridge.bridge", "ge_mcp.helpers.bridge", "ge_mcp.tools.assets.bridge",
            "ge_mcp.tools.core.bridge", "ge_mcp.tools.hygiene.bridge", "ge_mcp.tools.terrain.bridge",
            "ge_mcp.tools.vision.bridge",
        ])
        self.assertEqual(hooked, [original], "one hooked function for every name")
        replaced = {sys.modules[name.rsplit(".", 1)[0]].bridge for name in patched}
        self.assertEqual(len(replaced), 1)
        self.assertIsNot(replaced.pop(), original)

    def test_helper_path_goes_through_hook(self) -> None:
        """A tool that reaches the mailbox through helpers.call_helper goes through the hooked bridge."""
        tools, _ = self.load()
        seen = []

        def hook(original):
            """Record each code string, then call the original."""
            def bridge(code, *args, **kwargs):
                """Record and forward."""
                seen.append(code)
                return original(code, *args, **kwargs)
            return bridge

        launch.patch_bridges(self.stub().bridge, hook)
        self.assertEqual(tools["get_selection"](), "[OK]\npong")
        self.assertEqual(seen, ["return selectionInfo({})"])

    def test_pinned_helper_marker_controls_injection_under_the_scene_lock(self) -> None:
        """Version 13 alone is insufficient and only the pinned marker skips injection."""
        self.load()
        data = (self.src / launch.HELPERS_REL).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        scene = str(self.root / "scenes" / "map.i3d")
        lock = self.appdata / launch.MAILBOX_LOCK
        calls = []
        state = {"marker": None, "version": 13}

        def editor(code, *, timeout):
            """Record calls and model the version, marker, injection and verified selection."""
            with self.assertRaises(launch.LockBusy), launch.exclusive_lock(lock, 0):
                self.fail("helper request ran outside the transaction")
            if code == launch.HISTORY_CODE:
                calls.append("scene")
                return {"ok": True, "result": history_reply(scene)}
            if code.startswith("return (") and "__geMcpS.version" in code:
                return {"ok": True, "result": str(state["version"])}
            if code.startswith("return ("):
                calls.append("marker")
                self.assertIn(digest, code)
                return {"ok": True, "result": state["marker"] or ""}
            if code.startswith("local function loadPinnedHelpers()\n"):
                calls.append("inject")
                self.assertIn(data, code.encode())
                self.assertIn(f'rawset(__geMcpS, "{launch.HELPER_MARKER}", "{digest}")', code)
                state.update(marker=digest, version=12)
                return {"ok": True, "result": "injected"}
            calls.append("selection")
            self.assertIn(f'return __geMcpS.selectionInfo({{}})', code)
            self.assertEqual(state["marker"], digest)
            return {"ok": True, "result": "selection"}

        mailbox = launch.mailbox_bridge(editor, lock, 0)
        bridge = launch.scene_bridge(mailbox, self.prefix, self.home, self.root)
        launch.patch_helpers(data, bridge)
        selection = sys.modules["ge_mcp.tools.nodes"].get_selection
        history = launch.SceneHistory(mailbox, self.appdata, self.prefix, self.home, self.root)
        call = launch.scene_data(selection, mailbox, bridge, history.observe)
        for marker in (None, digest, "different"):
            with self.subTest(marker=marker):
                state.update(marker=marker, version=13)
                calls.clear()
                self.assertEqual(call(), "[OK]\nselection")
                inject = [] if marker == digest else ["inject"]
                self.assertEqual(calls, ["scene", "marker", *inject, "selection", "scene"])

    def test_mailbox_bridge_passes_and_releases(self) -> None:
        """Without a request file the bridge runs once without sleeping and releases the lock."""
        lock = self.appdata / launch.MAILBOX_LOCK
        self.load()
        sleeps = []
        wrapped = launch.mailbox_bridge(self.stub().bridge, lock, 0, sleep=sleeps.append, clock=lambda: 0.0)
        self.assertEqual(wrapped("return 1"), {"ok": True, "result": "pong"})
        self.assertEqual(self.stub().CALLS, ["return 1"])
        self.assertEqual(sleeps, [])

        def boom(code, *args, **kwargs):
            """Fail inside the lock."""
            raise ValueError("bridge failed")

        with self.assertRaises(ValueError):
            launch.mailbox_bridge(boom, lock, 0)("return 1")
        with launch.exclusive_lock(lock, 0):
            pass
        self.assertTrue(lock.is_file())
        self.assertEqual(stat.S_IMODE(lock.stat().st_mode) & 0o077, 0, "lock file is private")

    def test_mailbox_bridge_waits_for_request_removal(self) -> None:
        """The wrapped call starts after the previous request disappears on the first or a later poll."""
        self.load()
        stub = self.stub()
        request = self.appdata / launch.MAILBOX_REQUEST
        lock = self.appdata / launch.MAILBOX_LOCK
        for remove_after in (1, 4):
            with self.subTest(remove_after=remove_after):
                request.touch()
                stub.CALLS.clear()
                sleeps = []

                def sleep(seconds):
                    """Advance the clock and simulate consumption with the lock still held."""
                    self.assertEqual(stub.CALLS, [])
                    with self.assertRaises(launch.LockBusy), launch.exclusive_lock(lock, 0):
                        self.fail("the mailbox lock was free during consumption")
                    sleeps.append(seconds)
                    if len(sleeps) == remove_after:
                        request.unlink()

                wrapped = launch.mailbox_bridge(stub.bridge, lock, 0, consume_s=1.0,
                                                sleep=sleep, clock=lambda: sum(sleeps))
                self.assertEqual(wrapped("return 1"), {"ok": True, "result": "pong"})
                self.assertEqual(stub.CALLS, ["return 1"])
                self.assertEqual(sleeps, [launch.LOCK_POLL_S] * remove_after)

    def test_mailbox_bridge_delayed_deletion_replay(self) -> None:
        """The pinned bridge loses the second back-to-back request unless the wrapper waits."""
        source = self.pinned_bridge_path()
        pinlib.verify_tree(launch.CHECKOUT, pinlib.load_pin(launch.HERE / "pin.json"))
        for wrapped in (True, False):
            with self.subTest(wrapped=wrapped):
                box = self.appdata / str(wrapped)
                box.mkdir()
                spec = importlib.util.spec_from_file_location(f"bullshift_delayed_delete_bridge_{wrapped}", source)
                self.assertIsNotNone(spec)
                self.assertIsNotNone(spec.loader)
                upstream = importlib.util.module_from_spec(spec)
                with _editor_environment(GE_APPDATA=str(box)):
                    spec.loader.exec_module(upstream)
                bridge, release_first = _replay_bridge_and_release(upstream, box, wrapped)
                stop, seen = threading.Event(), []
                poller = threading.Thread(
                    target=_delayed_delete_poller, args=(upstream, stop, seen, release_first)
                )
                poller.start()
                try:
                    first = bridge("return 1", timeout=4)
                    second = bridge("return 2", timeout=4)
                finally:
                    stop.set()
                    poller.join(timeout=3.0)
                self.assertFalse(poller.is_alive())
                self.assertFalse(upstream.REQ_PATH.exists())
                self.assertEqual(first, {"ok": True, "result": "return 1"})
                if wrapped:
                    self.assertEqual(second, {"ok": True, "result": "return 2"})
                    self.assertEqual(len(seen), 2)
                else:
                    self.assertEqual(second, {
                        "ok": False,
                        "result": "No response within 4s. Is ge_mcp_poller.lua loaded and running "
                                  "(loop playing) in GIANTS Editor?",
                    })
                    self.assertEqual(len(seen), 1)

    def test_require_appdata_returns_folder(self) -> None:
        """require_appdata returns the AppData folder BULLSHIFT_GE_APPDATA names."""
        self.assertEqual(launch.require_appdata({"BULLSHIFT_GE_APPDATA": str(self.appdata)}), self.appdata)

    def test_verify_tree_passes(self) -> None:
        """A tree that matches its pin passes."""
        pinlib.verify_tree(self.src, fixture_pin(self.src))

    def test_require_env_and_find_prefix(self) -> None:
        """require_env returns AppData and no game folder; find_prefix finds the prefix above AppData only."""
        appdata, game = launch.require_env({"BULLSHIFT_GE_APPDATA": str(self.appdata)})
        self.assertEqual((appdata, game), (self.appdata, None))
        self.assertEqual(launch.find_prefix(self.appdata), self.prefix)
        self.assertIsNone(launch.find_prefix(self.root))

    def test_find_prefix_resolves_appdata_symlink(self) -> None:
        """An AppData alias outside the prefix finds the prefix of its target."""
        appdata = self.base / "ge-appdata"
        self.link_directory(appdata, self.appdata)
        self.assertEqual(launch.find_prefix(appdata), self.prefix)

    def test_find_prefix_keeps_symlinked_drive_c(self) -> None:
        """A drive_c symlink to a folder outside the prefix still identifies its lexical prefix."""
        prefix = self.base / "linked-prefix"
        (prefix / "dosdevices").mkdir(parents=True)
        physical_drive = self.base / "elsewhere-c"
        (physical_drive / "AppData").mkdir(parents=True)
        drive = prefix / "drive_c"
        self.link_directory(drive, physical_drive)
        self.assertEqual(launch.find_prefix(drive / "AppData"), prefix)

    def test_find_prefix_prefers_lexical_prefix(self) -> None:
        """When an AppData symlink crosses prefixes, its lexical prefix wins."""
        other = self.base / "other-prefix"
        (other / "dosdevices").mkdir(parents=True)
        drive = other / "drive_c"
        drive.mkdir()
        appdata = drive / "AppData"
        self.link_directory(appdata, self.appdata)
        self.assertEqual(launch.find_prefix(appdata), other)

    def test_mask_home_forms_and_steam_id(self) -> None:
        """mask replaces the home in host and Z: forms and masks all three textual Steam id forms."""
        home_re = launch.home_pattern(self.home)
        linux = f"{self.home}/repo/a.i3d"
        z_back = "Z:" + str(self.home).replace("/", "\\") + "\\repo"
        z_fwd = "z:" + str(self.home) + "/repo"
        self.assertEqual(launch.mask(linux, home_re), "~/repo/a.i3d")
        self.assertEqual(launch.mask(z_back, home_re), "~\\repo")
        self.assertEqual(launch.mask(z_fwd, home_re), "~/repo")
        self.assertEqual(launch.mask(f"owner {FAKE_STEAM_ID}.", home_re), "owner <steam-id>.")
        self.assertEqual(launch.mask("player STEAM_0:1:52345 joined.", home_re), "player <steam-id> joined.")
        self.assertEqual(launch.mask("account [U:1:104691] active.", home_re), "account <steam-id> active.")

    def test_mask_unicode_home_in_logs_and_tool_results(self) -> None:
        """Mask mixed canonical forms and reordered marks through both public emission paths."""
        cases = (
            ("/Users/RenéeÉ", "/Users/RenéeÉ/a /Users/Rene\u0301eE\u0301/b /Users/Rene\u0301eÉ/map",
             "~/a ~/b ~/map"),
            ("/Users/RenéeÉ", "z:\\uSERS\\RENE\u0301EE\u0301\\map /Users/RenèeÉ/keep",
             "~\\map /Users/RenèeÉ/keep"),
            ("/Users/A\u0323\u0301", "/Users/A\u0301\u0323/map /Users/A\u0301\u0327/keep",
             "~/map /Users/A\u0301\u0327/keep"),
            ("/Users/José", "/Users/Jose\u0300/c /Users/Jose\u0301\u0300/d",
             "/Users/Jose\u0300/c /Users/Jose\u0301\u0300/d"),
        )
        for home, raw, expected in cases:
            with self.subTest(home=home, raw=raw):
                self._assert_masked_log_and_result(pathlib.PurePosixPath(home), raw, expected)

    def test_mask_posix_home_component_with_backslash(self) -> None:
        """Mask exact and case-folded native spellings while preserving a different POSIX path."""
        for home, other in ((r"/srv/team\alice", "/srv/team/alice"), (r"/srv/\/alice", "/srv/alice")):
            with self.subTest(home=home):
                self._assert_masked_log_and_result(
                    pathlib.PurePosixPath(home),
                    f"open {home}/map.i3d {home.upper()}/map.i3d {other}/map.i3d",
                    f"open ~/map.i3d ~/map.i3d {other}/map.i3d",
                )

    def test_mask_home_before_exception_and_log_formatting(self) -> None:
        """Get only exception kind in logs even for a filename outside the home."""
        mask_text = functools.partial(launch.mask, home_re=self.home_re)
        path = "/srv/outside-team/map.i3d"
        error = FileNotFoundError(errno.ENOENT, "planted error text", path)
        stream = io.StringIO()
        logger = logging.getLogger("fixture.mask")
        with mock.patch.object(logging.getLogger(), "handlers", [logging.StreamHandler(stream)]), launch.emit.logs(mask_text):
            logger.warning("open %s", path)
            logger.warning("open %(failure)s", {"failure": error})
            try:
                raise error
            except FileNotFoundError:
                logger.exception("open %s failed", path)
                frame_line = error.__traceback__.tb_lineno
        self.assertEqual(stream.getvalue().splitlines(), [
            "WARNING fixture.mask: message withheld",
            "WARNING fixture.mask: FileNotFoundError (ENOENT)",
            "ERROR fixture.mask: FileNotFoundError (ENOENT)",
            f"test_ge_mcp_launch.py:{frame_line} in test_mask_home_before_exception_and_log_formatting",
        ])
        self.assertEqual(error.filename, path)

    def test_mask_longer_home_alternative_in_logs_and_tool_results(self) -> None:
        """Use the longest logical or physical match without leaving its trailing component."""
        for index, (logical, physical) in enumerate((("Renée", "Renée-data"), ("Renée-data", "Renée"))):
            folder = self.base / str(index)
            path = folder / physical
            path.mkdir(parents=True)
            link = folder / logical
            self.link_directory(link, path)
            self._assert_masked_log_and_result(link, f"{folder}/Rene\u0301e-data/map", "~/map")

    def _assert_masked_log_and_result(self, home, raw: str, expected: str) -> None:
        """Pass the same input through a logging handler and the tool-result wrapper."""
        pattern = launch.home_pattern(home)
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.addFilter(launch.emit.MaskLog(functools.partial(launch.mask, home_re=pattern)))
        record = logging.LogRecord("fixture", logging.INFO, __file__, 1, "%s", (raw,), None)
        handler.handle(record)
        self.assertEqual(stream.getvalue(), expected + "\n")

        def result() -> str:
            """Return the same text through the registered tool wrapper."""
            return raw

        self.assertEqual(launch.masked(result, pattern)(), expected)

    def test_mask_adjacent_steam_ids_and_userdata(self) -> None:
        """mask and mask_json hide word-adjacent SteamID64/Steam2 tokens and userdata/<id> paths."""
        home_re = launch.home_pattern(self.home)
        acct = "12345678"
        self.assertEqual(launch.mask(f"steam_{FAKE_STEAM_ID}", home_re), "steam_<steam-id>")
        self.assertEqual(launch.mask(f"id{FAKE_STEAM_ID}", home_re), "id<steam-id>")
        self.assertEqual(launch.mask(f"{FAKE_STEAM_ID}x", home_re), "<steam-id>x")
        self.assertEqual(launch.mask(f"{FAKE_STEAM_ID}.log", home_re), "<steam-id>.log")
        self.assertEqual(launch.mask(f"steam_{FAKE_STEAM_ID}.log", home_re), "steam_<steam-id>.log")
        for sample in (f"steam_{FAKE_STEAM_ID}.log", f"id{FAKE_STEAM_ID}", f"{FAKE_STEAM_ID}x"):
            match = launch.STEAM_ID64.search(sample)
            self.assertIsNotNone(match, sample)
            self.assertEqual(match.group(0), FAKE_STEAM_ID)
        self.assertEqual(launch.mask("_STEAM_0:1:5", home_re), "_<steam-id>")
        self.assertEqual(launch.mask("STEAM_0:1:5x", home_re), "<steam-id>x")
        self.assertEqual(
            launch.mask(f"{self.home}/.steam/root/userdata/{acct}/config", home_re),
            "~/.steam/root/userdata/<steam-id>/config",
        )
        self.assertEqual(
            launch.mask(rf"C:\Steam\userdata\{acct}\config", home_re),
            r"C:\Steam\userdata\<steam-id>\config",
        )
        self.assertEqual(
            launch.mask(rf"C:\Steam\UserData\{acct}\config", home_re),
            r"C:\Steam\UserData\<steam-id>\config",
        )
        self.assertEqual(
            launch.mask(rf"C:\\Steam\\userdata\\{acct}\\config", home_re),
            r"C:\\Steam\\userdata\\<steam-id>\\config",
        )
        self.assertEqual(launch.mask_json({"s": f"x_{FAKE_STEAM_ID}"}, home_re), {"s": "x_<steam-id>"})

    def test_mask_home_in_escaped_windows_form(self) -> None:
        """mask hides escaped OSError filenames and raw drive paths on C:, D: or Z:, taking the drive with ~."""
        win_home = pathlib.PureWindowsPath(r"C:\Users\renée")
        win_re = launch.home_pattern(win_home)
        win_err = str(OSError(3, "The system cannot find the path specified", r"C:\Users\renée\AppData"))
        win_masked = launch.mask(win_err, win_re)
        self.assertNotIn("renée", win_masked)
        self.assertNotIn(r"Users\\renée", win_masked)
        self.assertNotIn("C:", win_masked)
        self.assertIn(r"'~\\AppData'", win_masked)
        self.assertEqual(launch.mask(r"D:\Users\renée\AppData", win_re), r"~\AppData")
        linux_re = launch.home_pattern(pathlib.Path("/home/renée"))
        wine_err = str(OSError(2, "No such file", r"Z:\home\renée\x"))
        wine_masked = launch.mask(wine_err, linux_re)
        self.assertNotIn("renée", wine_masked)
        self.assertNotIn(r"home\\renée", wine_masked)
        self.assertNotIn("Z:", wine_masked)
        self.assertIn(r"'~\\x'", wine_masked)

    def test_mask_home_with_repeated_and_mixed_separators(self) -> None:
        """Mask extra separators between home components and retain a longer component."""
        pattern = launch.home_pattern(pathlib.PurePosixPath("/home/alex"))
        samples = ("/home//alex/map.i3d", r"Z:\home\\alex/map.i3d",
                   r"Z:\\home\\\\alex/map.i3d", r"Z:\\home/\\/alex/map.i3d")
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(launch.mask(sample, pattern), "~/map.i3d")
        self.assertEqual(launch.mask("/home/alexander", pattern), "/home/alexander")

    def test_mask_escaped_form_non_matches_unchanged(self) -> None:
        """Escaped paths with a longer leaf name or another user, and scheme prefixes, keep non-home text intact."""
        home_re = launch.home_pattern(pathlib.PureWindowsPath(r"C:\Users\renée"))
        samples = (
            r"C:\\Users\\renéex",
            str(OSError(3, "The system cannot find the path specified", r"C:\Users\renéex\AppData")),
            r"C:\\Users\\other",
            str(OSError(3, "The system cannot find the path specified", r"C:\Users\other\AppData")),
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(launch.mask(sample, home_re), sample)
        linux_re = launch.home_pattern(pathlib.Path("/home/renée"))
        self.assertEqual(launch.mask("scene:/home/renée/map.i3d", linux_re), "scene:~/map.i3d")

    def test_wine_path_and_shot_bridge_rewrite(self) -> None:
        """wine_path picks the longest matching drive; shot_bridge rewrites under Wine and leaves native unchanged."""
        shot = self.appdata / "mcp_shot.png"
        self.assertEqual(launch.wine_path(shot, self.prefix), "C:/users/steamuser/AppData/Local/GE/mcp_shot.png")
        outside = self.root / "scenes" / "shot.png"
        want_z = "Z:/" + outside.resolve(strict=False).relative_to("/").as_posix()
        self.assertEqual(launch.wine_path(outside, self.prefix), want_z)
        self.load()
        host_shot = str(shot).replace("\\", "/")
        lua = f'renderScreenshot("{host_shot}", 1280, 720, 1.0, "srgb") return "rendered"'
        wrapped = launch.shot_bridge(self.stub().bridge, self.appdata, self.prefix)
        self.assertEqual(wrapped(lua, timeout=30.0), {"ok": True, "result": "pong"})
        want_lua = (
            'renderScreenshot("C:/users/steamuser/AppData/Local/GE/mcp_shot.png", '
            '1280, 720, 1.0, "srgb") return "rendered"'
        )
        self.assertEqual(self.stub().CALLS, [want_lua])
        self.stub().CALLS.clear()
        native = launch.shot_bridge(self.stub().bridge, self.appdata, None, native=True)
        self.assertEqual(native(lua, timeout=30.0), {"ok": True, "result": "pong"})
        self.assertEqual(self.stub().CALLS, [lua])
        self.stub().CALLS.clear()
        self.assertEqual(native('return "pong"'), {"ok": True, "result": "pong"})
        self.assertEqual(self.stub().CALLS, ['return "pong"'])
        self.stub().CALLS.clear()
        self.assertEqual(wrapped('return "pong"'), {"ok": True, "result": "pong"})
        self.assertEqual(self.stub().CALLS, ['return "pong"'])

    def _check_live_bridge(self) -> None:
        """Exercise bridge composition and injection after a live checkout edit."""
        hooked = sys.modules["ge_mcp.bridge"].bridge
        host_shot = str(self.appdata / "mcp_shot.png").replace("\\", "/")
        lua = f'renderScreenshot("{host_shot}", 64, 64, 1.0, "srgb")'
        self.assertEqual(hooked(lua), {"ok": True, "result": "pong"})
        self.assertEqual(self.stub().CALLS[-1],
                         'renderScreenshot("C:/users/steamuser/AppData/Local/GE/mcp_shot.png", 64, 64, 1.0, "srgb")')
        lock = self.appdata / launch.MAILBOX_LOCK
        self.assertTrue(lock.is_file())
        helper_file = self.src / launch.HELPERS_REL
        verified = helper_file.read_bytes()
        helper_file.write_bytes(b"return 'changed helper'\n")
        selected = sys.modules["ge_mcp.tools.nodes"].get_selection
        self.assertEqual(selected(), "[OK]\npong")
        injection = self.stub().CALLS[-2]
        self.assertIn(verified, injection.encode())
        self.assertIn(launch.HELPER_MARKER, injection)
        lock.unlink()
        lock.mkdir()
        self.assertEqual(hooked(lua), {"ok": False, "result": launch.MAILBOX_LOCK_ERR + "IsADirectoryError (EISDIR)"})

    def _check_dependency_lock(self) -> None:
        """A running launcher allows another POSIX reader but refuses dependency sync."""
        cache = fetch.venv_dir(self.root).parent
        receipt = cache / launch.SYNC_RECEIPT
        original = receipt.read_bytes()
        if os.name == "posix":
            with launch.file_lock(cache / launch.SYNC_LOCK, 0, shared=True):
                self.assertEqual(receipt.read_bytes(), original)
        with self.assertRaises(fetch.FetchError) as caught:
            self.dependency_sync()
        self.assertEqual(
            str(caught.exception),
            "cannot sync the ge-mcp venv: stop any running launcher or concurrent fetch "
            f"(another process held the lock for {launch.SYNC_WAIT_S:g} s)",
        )
        self.assertEqual(receipt.read_bytes(), original)

    def test_helper_snapshot_refuses_edit_after_tree_verification(self) -> None:
        """A same-size helper edit between tree verification and snapshot capture is refused."""
        pin = fixture_pin(self.src)
        pinlib.verify_tree(self.src, pin)
        helper = self.src / launch.HELPERS_REL
        helper.write_bytes(helper.read_bytes().replace(b"reviewed", b"modified"))
        with self.assertRaises(launch.LaunchError) as caught:
            launch.helper_snapshot(self.src, pin)
        self.assertEqual(str(caught.exception), f"{launch.HELPERS_REL}: helper changed during verification")

    def test_module_import_uses_verified_snapshot(self) -> None:
        """A module edited after capture cannot change the imported behavior."""
        pin = fixture_pin(self.src)
        pinlib.verify_tree(self.src, pin)
        core = self.src / "ge_mcp" / "tools" / "core.py"
        with launch.snapshot_imports(self.src, pin):
            core.write_text(GROUPS["core"].replace("return bridge", "return 'changed' or bridge"), encoding="utf-8")
            tools, _ = launch.load_tools(launch.ALLOW, self.home_re)
        self.assertEqual(tools["ping_editor"](), "pong")

    def _fail_finder_removal(self, cleanup: ValueError) -> tuple[UserList, mock.Mock]:
        """Patch sys.meta_path with a list whose remove raises the given error."""
        finders = UserList(sys.meta_path)
        self.enterContext(mock.patch.object(sys, "meta_path", finders))
        remove = self.enterContext(mock.patch.object(finders, "remove", side_effect=cleanup))
        return finders, remove

    def test_snapshot_body_error_survives_finder_removal_failure(self) -> None:
        """Raise the body error unchained when removing the import finder also fails."""
        failure = RuntimeError("import body failed")
        finders, remove = self._fail_finder_removal(ValueError("finder already removed"))
        with self.assertRaises(RuntimeError) as caught, launch.snapshot_imports(self.src, fixture_pin(self.src)):
            raise failure
        self.assertIs(caught.exception, failure)
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)
        remove.assert_called_once_with(finders[0])

    def test_snapshot_reports_finder_removal_failure_after_success(self) -> None:
        """Raise the finder removal error when the snapshot body succeeds."""
        cleanup = ValueError("finder already removed")
        finders, remove = self._fail_finder_removal(cleanup)
        with self.assertRaises(ValueError) as caught, launch.snapshot_imports(self.src, fixture_pin(self.src)):
            pass
        self.assertIs(caught.exception, cleanup)
        remove.assert_called_once_with(finders[0])

    def test_module_snapshot_refuses_a_digest_mismatch(self) -> None:
        """A same-size change after the tree check cannot enter the Python snapshot."""
        pin = fixture_pin(self.src)
        pinlib.verify_tree(self.src, pin)
        core = self.src / "ge_mcp" / "tools" / "core.py"
        core.write_bytes(core.read_bytes().replace(b"pong", b"pang"))
        with self.assertRaisesRegex(launch.LaunchError, "core.py: Python source changed"), \
                launch.snapshot_imports(self.src, pin):
            self.fail("unverified Python got an import scope")

    def test_main_composes_bridges_and_keeps_verified_helper(self) -> None:
        """Main installs the guarded bridge and injects its verified Lua snapshot."""
        self.write_launch_pin_and_lock(b"# fixture lock\n")
        self.dependency_sync()
        fake_mcp, fake_server_mod = types.ModuleType("mcp"), types.ModuleType("mcp.server")
        fake_fastmcp_mod, fake_types_mod = types.ModuleType("mcp.server.fastmcp"), types.ModuleType("mcp.types")
        runs: list[str] = []
        created: list[FakeServer] = []
        check_live_bridge, check_dependency_lock = self._check_live_bridge, self._check_dependency_lock
        scene = str(self.root / "scenes" / "map.i3d")
        foreign = str(self.base / "foreign.i3d")

        class StubMCP(FakeServer):
            """Stand in for FastMCP in launch.main without stdio."""

            def __init__(self, _name: str) -> None:
                """Initialize FakeServer and record the constructed server."""
                super().__init__()
                created.append(self)

            def run(self, *, transport: str) -> None:
                """Verify async registration while executor is live, then record transport."""
                check_dependency_lock()
                tools_by_name = {name: fn for name, _, fn in self.calls}
                bridge = sys.modules["ge_mcp.bridge"]
                bridge.SCENE = scene
                bridge.HISTORY = history_reply(scene)
                self.test_out = asyncio.run(tools_by_name["get_selection"]())
                self.shot = asyncio.run(tools_by_name["viewport_screenshot"]())
                bridge.SCENE = foreign
                bridge.HISTORY = history_reply(foreign)
                self.foreign = asyncio.run(tools_by_name["get_selection"]())
                check_live_bridge()
                runs.append(transport)

        fake_fastmcp_mod.FastMCP = StubMCP
        fake_types_mod.ToolAnnotations = lambda **kw: kw
        mods = {"mcp": fake_mcp, "mcp.server": fake_server_mod,
                "mcp.server.fastmcp": fake_fastmcp_mod, "mcp.types": fake_types_mod}
        env = {"BULLSHIFT_GE_APPDATA": str(self.appdata)}
        with mock.patch.dict(sys.modules, mods), _editor_environment(**env), \
                mock.patch.object(launch, "CHECKOUT", self.src), mock.patch.object(launch, "HERE", self.base), \
                mock.patch.object(launch, "ROOT", self.root), \
                mock.patch.object(sys, "prefix", str(fetch.venv_dir(self.root))), \
                mock.patch.object(launch.Path, "home", return_value=self.home):
            self.assertEqual(launch.main(), 0)
        self.assertTrue(self.dependency_sync().is_file())
        self.assertEqual((runs, len(created)), (["stdio"], 1))
        self.assertIsNot(type(created[0]), StubMCP)
        self.assertTrue(issubclass(type(created[0]), StubMCP))
        self.assertEqual(created[0].test_out, "[OK]\npong")
        self.assertEqual(created[0].shot, ("image", "render", 1280, 720))
        self.assertEqual(created[0].foreign, launch.SCENE_UNVERIFIED)
        self.assertTrue(all(inspect.iscoroutinefunction(fn) for _, _, fn in created[0].calls))
        for name, hints, _ in created[0].calls:
            self.assertEqual(hints, {"readOnlyHint": True, "destructiveHint": False,
                                     "openWorldHint": False, "idempotentHint": name != "read_log"})
        with self.assertRaises(RuntimeError):
            asyncio.run(created[0].calls[0][2]())

    def test_histories_start_at_a_verified_scene_checkpoint(self) -> None:
        """A new scene or a same-path reopen hides earlier events and log lines."""
        scene = self.root / "scenes" / "map.i3d"
        state = {"scene": self.z_form(scene), "generation": "1", "seq": 10, "opened": 1}
        log = self.appdata / launch.HISTORY_LOG
        log.write_bytes(b"old warning\n")
        rows = [(10, "old event")]

        def bridge(code, *, timeout):
            """Answer the fixed history query with the foreground scene and poller generation."""
            self.assertEqual((code, timeout), (launch.HISTORY_CODE, launch.HISTORY_TIMEOUT))
            payload = f"function:{state['generation']}\ntable:1:{state['opened']}\n{state['seq']}\n{state['scene']}"
            return {"ok": True, "result": payload}

        def get_events(limit=50, since=0, clear=False):
            """Model the pinned strictly-newer event sequence filter."""
            self.assertFalse(clear)
            eligible = [text for seq, text in rows if seq > since]
            return "\n".join(eligible[-limit:] if limit else [])

        def read_log(lines=60, mode="new"):
            """Model an upstream log read that includes all sessions."""
            return "\n".join(log.read_text(encoding="utf-8").splitlines()[-lines:])

        tools, _ = self.load()
        history = launch.SceneHistory(bridge, self.appdata, self.prefix, self.home, self.root)
        built = launch.build({**tools, "get_events": get_events, "read_log": read_log}, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re, history=history)
        with self.subTest(history="events"):
            self.assertNotIn("old event", built["get_events"]())
        with self.subTest(history="log"):
            self.assertNotIn("old warning", built["read_log"](mode="tail"))
        with log.open("ab") as handle:
            handle.write(b"new warning\n")
        rows.append((11, "new event"))
        state["seq"] = 11
        self.assertEqual(built["get_events"](), "new event")
        for mode in ("new", "tail", "errors"):
            result = built["read_log"](mode=mode)
            self.assertIn("new warning", result)
            self.assertNotIn("old warning", result)
        self.assertNotIn("new warning", built["read_log"]())
        state["opened"] = 0
        self.assertEqual(built["get_events"](), "new event")
        state["opened"] = 11
        self.assertNotIn("new event", built["get_events"]())
        self.assertNotIn("new warning", built["read_log"](mode="tail"))
        state["scene"] = self.z_form(self.base / "foreign.i3d")
        self.assertEqual(built["get_events"](), launch.HISTORY_UNAVAILABLE)
        self.assertEqual(built["read_log"](), launch.HISTORY_UNAVAILABLE)

    def _assert_own_checkpoint_after_switch(self, state: dict, history: "launch.SceneHistory", log: Path) -> None:
        """Switch to a verified scene file; its checkpoint starts empty, then serves only its new lines."""
        other_scene = self.root / "scenes" / "other.i3d"
        other_scene.write_bytes(b"")
        state["busy"], state["scene"] = False, self.z_form(other_scene)
        self.assertEqual(history.read_log(mode="tail"), "last 0 of 0 log lines.")
        with log.open("ab") as handle:
            handle.write(b"other warning\n")
        result = history.read_log(mode="tail")
        self.assertIn("other warning", result)
        self.assertNotIn("between warning", result)

    def _busy_history(self) -> tuple[dict, "launch.SceneHistory", Path]:
        """History over a scriptable bridge whose reply is the state or a busy mailbox error."""
        state = {"scene": self.z_form(self.root / "scenes" / "map.i3d"), "generation": "1", "seq": 10,
                 "opened": 1, "busy": False}

        def bridge(code, *, timeout):
            """Answer the history query, or the launcher's busy mailbox error."""
            if state["busy"]:
                return {"ok": False, "result": launch.MAILBOX_BUSY}
            payload = f"function:{state['generation']}\ntable:1:{state['opened']}\n{state['seq']}\n{state['scene']}"
            return {"ok": True, "result": payload}

        log = self.appdata / launch.HISTORY_LOG
        log.write_bytes(b"old warning\n")
        history = launch.SceneHistory(bridge, self.appdata, self.prefix, self.home, self.root)
        self.assertIn("last 0 of 0", history.read_log(mode="tail"))
        with log.open("ab") as handle:
            handle.write(b"between warning\n")
        return state, history, log

    def test_busy_mailbox_keeps_the_verified_log_checkpoint(self) -> None:
        """A busy scene query withholds one reply; the next free call still serves lines since the checkpoint."""
        state, history, _ = self._busy_history()
        state["busy"] = True
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        state["busy"] = False
        self.assertIn("between warning", history.read_log(mode="tail"))

    def test_busy_mailbox_then_confirmed_scene_change_resets_the_checkpoint(self) -> None:
        """A verified scene change seen after a busy reply starts an empty checkpoint, then serves only new lines."""
        state, history, log = self._busy_history()
        state["busy"] = True
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        self._assert_own_checkpoint_after_switch(state, history, log)

    def test_busy_mailbox_then_poller_change_resets_the_checkpoint(self) -> None:
        """A poller restart seen after a busy reply starts a new checkpoint that hides the earlier lines."""
        state, history, _ = self._busy_history()
        state["busy"] = True
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        state["busy"], state["generation"] = False, "2"
        self.assertNotIn("between warning", history.read_log(mode="tail"))

    def _foreign_scene(self) -> str:
        """The scene text of an .i3d outside the checkout root, which `_scene_path` refuses."""
        return self.z_form(self.base / "foreign.i3d")

    def test_unverified_scene_then_reopen_starts_a_new_event_checkpoint(self) -> None:
        """A scene that fails verification clears the session, so a reopen of the first scene is a new checkpoint."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        home = state["scene"]
        self.assertEqual(history.events(read, 50, 0), "events")
        state["scene"] = self._foreign_scene()
        self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
        state.update(scene=home, opened=0, seq=400)
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertEqual(seen, [10, 400])

    def test_unverified_second_event_observation_clears_the_session(self) -> None:
        """A scene that fails verification on the second observation withholds the reply and clears the session."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertIsNotNone(history.session)
        foreign = self._foreign_scene()
        self._second_call(history, lambda: state.update(scene=foreign))
        self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
        self.assertIsNone(history.session)

    def test_scene_holding_a_line_break_clears_the_session(self) -> None:
        """A scene text with CR or LF is not verified, even if the path check accepted it, and clears the session."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        self.assertEqual(history.events(read, 50, 0), "events")
        for broken in ("/scene\nbreak.i3d", "/scene\rbreak.i3d"):
            with self.subTest(scene=repr(broken)):
                history.session = ("function:1\ntable:1:1", state["scene"], 10)
                with mock.patch.object(launch, "_scene_path", return_value=broken):
                    self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
                self.assertIsNone(history.session)

    def test_unverified_scene_resets_the_log_checkpoint(self) -> None:
        """A scene that fails verification clears the session; the next verified read hides the earlier lines."""
        state, history, _ = self._busy_history()
        home = state["scene"]
        state["scene"] = self._foreign_scene()
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        self.assertIsNone(history.session)
        state.update(scene=home, opened=0, seq=400)
        self.assertIn("last 0 of 0", history.read_log(mode="tail"))

    def test_unreadable_reply_is_not_an_unverified_scene(self) -> None:
        """A busy mailbox keeps the session, unlike a scene that fails verification."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        self.assertEqual(history.events(read, 50, 0), "events")
        kept = history.session
        state["busy"] = True
        self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
        self.assertEqual(history.session, kept)

    def _second_call(self, history: "launch.SceneHistory", change: Callable, restore: Callable = lambda: None) -> None:
        """Run ``change`` before the second bridge call of the next read and ``restore`` before the third."""
        original, calls = history.bridge, []

        def bridge(code, *, timeout):
            """Count calls; the second one sees the changed state."""
            calls.append(code)
            if len(calls) == 2:
                change()
            elif len(calls) == 3:
                restore()
            return original(code, timeout=timeout)

        history.bridge = history.log_bridge = bridge

    def test_busy_second_observation_keeps_the_log_checkpoint(self) -> None:
        """A busy mailbox on the second observation withholds one log reply and keeps the checkpoint."""
        state, history, _ = self._busy_history()
        self._second_call(history, lambda: state.update(busy=True))
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        state["busy"] = False
        self.assertIn("between warning", history.read_log(mode="tail"))

    def test_confirmed_change_on_the_second_log_observation_resets_the_checkpoint(self) -> None:
        """A scene change seen on the second observation, gone by the next read, still hides the earlier lines."""
        state, history, _ = self._busy_history()
        other_scene = self.root / "scenes" / "other.i3d"
        other_scene.write_bytes(b"")
        other = self.z_form(other_scene)
        home = state["scene"]
        self._second_call(history, lambda: state.update(scene=other), lambda: state.update(scene=home))
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        self.assertIn("last 0 of 0", history.read_log(mode="tail"))

    def _event_reads(self) -> tuple[list, Callable]:
        """The since values an events read receives, and a reader that records them."""
        seen = []

        def read(limit, since, clear):
            """Record the checkpoint passed to the pinned reader."""
            seen.append(since)
            return "events"

        return seen, read

    def test_busy_second_observation_keeps_the_event_checkpoint(self) -> None:
        """A busy mailbox on the second observation withholds one event reply; the next serves from the old checkpoint."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        self.assertEqual(history.events(read, 50, 0), "events")
        state["seq"] = 11
        self._second_call(history, lambda: state.update(busy=True))
        self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
        state["busy"] = False
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertEqual(seen, [10, 10, 10])

    def test_confirmed_change_on_the_second_event_observation_resets_the_checkpoint(self) -> None:
        """A scene change seen on the second observation, gone by the next read, still starts a new checkpoint."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        self.assertEqual(history.events(read, 50, 0), "events")
        other_scene = self.root / "scenes" / "other.i3d"
        other_scene.write_bytes(b"")
        other = self.z_form(other_scene)
        state["seq"] = 12
        home = state["scene"]
        self._second_call(history, lambda: state.update(scene=other), lambda: state.update(scene=home))
        self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertEqual(seen, [10, 10, 12])

    def test_replacement_scene_serves_only_its_own_checkpoint(self) -> None:
        """A verified replacement scene gets its own empty checkpoint, then serves only its new lines."""
        state, history, log = self._busy_history()
        self._assert_own_checkpoint_after_switch(state, history, log)

    def test_latest_sequence_is_tracked_apart_from_the_checkpoint(self) -> None:
        """Growth moves the latest observation only; a later drop below it resets the checkpoint."""
        state, history, _ = self._busy_history()
        seen, read = self._event_reads()
        state["seq"] = 20
        self._second_call(history, lambda: state.update(seq=21))
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertEqual((history.session[2], history.latest[2]), (10, 21))
        state["busy"] = True
        self.assertEqual(history.events(read, 50, 0), launch.HISTORY_UNAVAILABLE)
        self.assertEqual((history.session[2], history.latest[2]), (10, 21))
        state.update(busy=False, seq=15)
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertEqual(seen, [10, 15])
        self.assertEqual((history.session[2], history.latest[2]), (15, 15))

    def test_log_cursor_outside_the_current_suffix_rechecks_the_log(self) -> None:
        """A suffix truncated in place and refilled hides the replacement and starts a new checkpoint."""
        for replacement in (b"short\n", b"a replacement line\n"):
            with self.subTest(replacement=replacement):
                state, history, log = self._busy_history()
                self.assertIn("between warning", history.read_log())
                with log.open("r+b") as handle:
                    handle.truncate(len(b"old warning\n"))
                    handle.seek(0, os.SEEK_END)
                    handle.write(replacement)
                self.assertEqual(history.read_log(), launch.HISTORY_UNAVAILABLE)
                with log.open("ab") as handle:
                    handle.write(b"after warning\n")
                result = history.read_log()
                self.assertIn("after warning", result)
                self.assertNotIn(replacement.decode().strip(), result)

    def test_log_append_serves_only_new_complete_lines(self) -> None:
        """An ordinary append returns the new complete lines and leaves a partial line for later."""
        state, history, log = self._busy_history()
        self.assertIn("between warning", history.read_log())
        with log.open("ab") as handle:
            handle.write(b"next warning\npartial")
        result = history.read_log()
        self.assertEqual(result, "1 new log line(s) since last read:\nnext warning")
        with log.open("ab") as handle:
            handle.write(b" done\n")
        self.assertEqual(history.read_log(), "1 new log line(s) since last read:\npartial done")

    def test_aged_out_scene_open_withholds_and_resets_the_checkpoint(self) -> None:
        """A scene open that left the event window cannot be ruled out, so the lines since it are never served."""
        state, history, log = self._busy_history()
        seen, read = self._event_reads()
        self.assertEqual(history.events(read, 50, 0), "events")
        with log.open("ab") as handle:
            handle.write(b"scene B warning\n")
        state.update(opened=0, seq=10 + launch.HISTORY_EVENT_WINDOW + 400)
        result = history.read_log(mode="tail")
        self.assertNotIn("scene B warning", result)
        self.assertNotIn("between warning", result)
        self.assertEqual(history.events(read, 50, 0), "events")
        self.assertEqual(seen, [10, state["seq"]])
        with log.open("ab") as handle:
            handle.write(b"scene A warning\n")
        self.assertIn("scene A warning", history.read_log(mode="tail"))

    def test_open_absent_from_the_window_keeps_the_checkpoint_within_the_window(self) -> None:
        """An open that left the window is ruled out while every later event is still inside it."""
        for growth, kept in ((launch.HISTORY_EVENT_WINDOW, True), (launch.HISTORY_EVENT_WINDOW + 1, False)):
            with self.subTest(growth=growth):
                state, history, _ = self._busy_history()
                state.update(opened=0, seq=10 + growth)
                self.assertEqual("between warning" in history.read_log(mode="tail"), kept)

    def test_scene_history_read_log_contends_with_events(self) -> None:
        """A stalled event read holds the scene history lock against the log path."""
        scene = self.z_form(self.root / "scenes" / "map.i3d")
        payload = {"ok": True, "result": f"function:1\ntable:1:0\n0\n{scene}"}
        log_bridge = mock.Mock(return_value=payload)
        history = launch.SceneHistory(mock.Mock(return_value=payload), self.appdata, self.prefix, self.home,
                                      self.root, log_bridge=log_bridge)
        log = self.appdata / launch.HISTORY_LOG
        log.write_bytes(b"old line\n")
        entered, release = threading.Event(), threading.Event()
        results = []

        def read_events(**_kwargs):
            """Pause with the scene checkpoint established and the lock still held."""
            entered.set()
            return "event" if release.wait(timeout=5) else "fixture timed out"

        worker = threading.Thread(target=lambda: results.append(history.events(read_events, 1, 0)), daemon=True)
        worker.start()
        try:
            self.assertTrue(entered.wait(timeout=5))
            with mock.patch.object(launch, "LOG_BUSY_S", 0.0):
                self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
            log_bridge.assert_not_called()
        finally:
            release.set()
            worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results, ["event"])
        self.assertEqual(history.read_log(mode="tail"), "last 0 of 0 log lines.")
        log_bridge.assert_called()

    def test_log_checkpoint_withholds_rotated_log_and_partial_prior_line(self) -> None:
        """A prior line's suffix and a replacement log are hidden until new lines arrive."""
        scene = self.z_form(self.root / "scenes" / "map.i3d")
        payload = {"ok": True, "result": f"function:1\ntable:1:0\n0\n{scene}"}
        history = launch.SceneHistory(mock.Mock(return_value=payload), self.appdata, self.prefix, self.home, self.root)
        log = self.appdata / launch.HISTORY_LOG
        log.write_bytes(b"partial prior")
        self.assertNotIn("partial prior", history.read_log(mode="tail"))
        with log.open("ab") as handle:
            handle.write(b" hidden suffix\nvisible current\n")
        first = history.read_log(mode="tail")
        self.assertNotIn("hidden suffix", first)
        self.assertIn("visible current", first)
        log.rename(log.with_suffix(".old"))
        log.write_bytes(b"unknown log\n")
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        with log.open("ab") as handle:
            handle.write(b"visible replacement\n")
        after = history.read_log(mode="tail")
        self.assertNotIn("unknown log", after)
        self.assertIn("visible replacement", after)

    def test_ambiguous_log_suffix_does_not_hide_later_lines(self) -> None:
        """Withhold a quoted scene-open marker, then read clean lines after the verified checkpoint."""
        scene = self.root / "scenes" / "map.i3d"
        payload = {"ok": True, "result": f"function:1\ntable:1:0\n0\n{scene}"}
        bridge = mock.Mock(return_value=payload)
        history = launch.SceneHistory(bridge, self.appdata, self.prefix, self.home, self.root)
        log = self.appdata / launch.HISTORY_LOG
        log.write_bytes(b"old text\n")
        history.read_log()
        bridge.reset_mock()
        quote = b"warning quoting '" + launch.SCENE_OPEN_RECORD + b"'\n"
        with log.open("ab") as handle:
            handle.write(quote)
        self.assertEqual(history.read_log(mode="tail"), launch.HISTORY_UNAVAILABLE)
        self.assertEqual(bridge.call_count, 2)
        with log.open("ab") as handle:
            handle.write(b"clean line after the quote\n")
        self.assertIn("clean line after the quote", history.read_log(mode="tail"))
        self.assertNotIn("warning quoting", history.read_log(mode="tail"))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires a POSIX FIFO")
    def test_fifo_at_temporary_mailbox_path_is_refused(self) -> None:
        """Refuse the FIFO before the pinned bridge tries a blocking write."""
        self.pinned_bridge_path()
        os.mkfifo(self.appdata / launch.MAILBOX_TEMP)
        script = """
import os
from pathlib import Path
import runpy
import sys

api = runpy.run_path(sys.argv[1])
checkout, appdata = map(Path, sys.argv[2:])
os.environ["GE_APPDATA"] = str(appdata)
pin = api["pinlib"].load_pin(Path(sys.argv[1]).with_name("pin.json"))
with api["snapshot_imports"](checkout, pin):
    _, home_re = api["resolve_startup_home"]()
    original = api["upstream_bridge"](home_re)
    bridge = api["mailbox_bridge"](original, appdata / api["MAILBOX_LOCK"], 0)
    reply = bridge("return 1", timeout=1)
assert reply == {"ok": False, "result": api["MAILBOX_ENTRY_ERR"] + "OSError (EINVAL)"}, reply
"""
        child = self.child(script, str(launch.CHECKOUT), str(self.appdata), timeout=4)
        self.assertEqual(child.returncode, 0, (child.stdout, child.stderr))
        self.assertFalse((self.appdata / launch.MAILBOX_REQUEST).exists())

    def test_shutdown_exits_with_stuck_mailbox_worker(self) -> None:
        """A stuck worker triggers the best-effort exit and releases the mailbox in this replay."""
        lock = self.appdata / launch.MAILBOX_LOCK
        script = """
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy
import sys
import threading

api = runpy.run_path(sys.argv[1])
shutdown = api["Shutdown"]()
entered = threading.Event()

def stuck(_code):
    \"\"\"Hold the mailbox past the shutdown target without participating in shutdown.\"\"\"
    entered.set()
    threading.Event().wait(30)

pool = ThreadPoolExecutor(max_workers=1)
bridge = api["mailbox_bridge"](stuck, Path(sys.argv[2]), 0, shutdown=shutdown)
pool.submit(bridge, "synthetic request")
assert entered.wait(3)
print("worker entered")
shutdown.join(pool)
raise AssertionError("watchdog returned with a live worker")
"""
        child = self.child(script, str(lock), timeout=launch.SHUTDOWN_WAIT_S + 4)
        self.assertEqual((child.returncode, child.stdout), (2, "worker entered\n"), child.stderr)
        self.assertIn("still running at the watchdog flush target", child.stderr)
        with launch.exclusive_lock(lock, 0):
            self.assertTrue(lock.is_file())

    def test_input_watchdog_arms_before_terminal_diagnostics(self) -> None:
        """EOF, an oversized frame and a read error arm before EOF delivery or a blocked log handler."""
        blocked = threading.Event()
        for data, error, diagnostic in (
            (b"", None, False),
            (b"x" * 5, None, True),
            (None, OSError("planted read error"), True),
        ):
            with self.subTest(data=data, error=error):
                order = []

                def log(*_args, **_kwargs) -> None:
                    """Record entry and wait on a signal no test path sets."""
                    order.append("diagnostic")
                    blocked.wait(timeout=0.1)

                pump = launch.StdinLines.__new__(launch.StdinLines)
                pump.loop = mock.Mock()
                pump.loop.call_soon_threadsafe.side_effect = lambda *_: order.append("EOF")
                pump.lines = mock.Mock()
                shutdown = launch.Shutdown()
                source = mock.MagicMock()
                source.__enter__.return_value.readline.side_effect = error
                source.__enter__.return_value.readline.return_value = data
                with mock.patch.object(launch.os, "dup", return_value=7), \
                        mock.patch.object(launch.os, "fdopen", return_value=source), \
                        mock.patch.object(launch, "MAX_STDIN_FRAME_BYTES", 4), \
                        mock.patch.object(shutdown, "watch_eof", side_effect=lambda: order.append("armed")), \
                        mock.patch.object(launch, "emit_error", side_effect=log):
                    pump._pump(0, shutdown)
                self.assertEqual(order, ["armed", "EOF"] + (["diagnostic"] if diagnostic else []))

    def test_watchdog_rechecks_completion_after_using_remaining_flush_budget(self) -> None:
        """One absolute target governs both waits, and finishing during the flush avoids the forced exit."""
        for finishes_during_flush in (True, False):
            with self.subTest(finishes_during_flush=finishes_during_flush):
                now = 60.0
                shutdown = launch.Shutdown(clock=lambda: now)

                def elapsed(_seconds: float) -> bool:
                    """Simulate timeout and some scheduler delay before the flush starts."""
                    nonlocal now
                    now = 64.875
                    return False

                def flush_wait(_seconds: float) -> None:
                    """Mark completion between the initial wait and the forced-exit decision."""
                    if finishes_during_flush:
                        shutdown.publish_completion(shutdown.finished)

                with mock.patch.object(threading, "Thread") as thread, \
                        mock.patch.object(shutdown.finished, "wait", side_effect=elapsed) as wait, \
                        mock.patch.object(launch.os, "_exit") as exit_process:
                    shutdown.watch_eof()
                    watch = thread.call_args.kwargs
                    self.assertEqual(watch["args"], (65.0,))
                    now = 60.125
                    flusher = thread.return_value
                    flusher.join.side_effect = flush_wait
                    watch["target"](*watch["args"])
                wait.assert_called_once_with(4.625)
                flusher.join.assert_called_once_with(0.125)
                if finishes_during_flush:
                    exit_process.assert_not_called()
                else:
                    exit_process.assert_called_once_with(2)

    def test_watchdog_observes_joiner_completion_and_flushes_stuck_worker_diagnostic(self) -> None:
        """Release one worker during the flush and observe a single forced exit for a still-blocked worker."""
        for finishes_during_flush in (True, False):
            with self.subTest(finishes_during_flush=finishes_during_flush):
                self._check_watchdog_worker(finishes_during_flush)

    def test_watchdog_serializes_exit_and_completion(self) -> None:
        """Exercise both lock orderings with each of the shutdown completion events."""
        for event_name in ("finished", "workers_finished"):
            for publisher_first in (True, False):
                with self.subTest(event=event_name, publisher_first=publisher_first):
                    self._assert_shutdown_lock_order(event_name, publisher_first)

    def _assert_shutdown_lock_order(self, event_name: str, publisher_first: bool) -> None:
        """Pause just before acquiring the real state lock or while the watchdog owns it."""
        shutdown = launch.Shutdown(clock=lambda: 0.0)
        completion = getattr(shutdown, event_name)
        real_lock = shutdown.state_lock
        begin_publish = threading.Event()
        attempted = threading.Barrier(2, timeout=5.0)

        def publish() -> None:
            """Publish only when the watchdog reaches the ordering point under test."""
            if begin_publish.wait(5.0):
                shutdown.publish_completion(completion)

        publisher = threading.Thread(target=publish, daemon=True)

        assert_true = self.assertTrue

        class OrderedLock:
            """Pause acquisition at the required ordering point while using a real mutex."""

            def __enter__(self) -> None:
                """Signal publisher contention or give the publisher the lock first."""
                if threading.current_thread() is publisher:
                    if not publisher_first:
                        attempted.wait()
                elif publisher_first:
                    begin_publish.set()
                    assert_true(completion.wait(5.0))
                assert_true(real_lock.acquire(timeout=5.0))

            def __exit__(self, *_exc: object) -> None:
                """Release the underlying lock."""
                real_lock.release()

        def force(_status: int) -> None:
            """Observe that the publisher cannot set its event before forced exit."""
            if not publisher_first:
                begin_publish.set()
                attempted.wait()
                self.assertFalse(completion.is_set())
                self.assertTrue(real_lock.locked())

        with mock.patch.object(shutdown, "state_lock", OrderedLock()), mock.patch.object(shutdown, "_flush"), \
                mock.patch.object(launch.os, "_exit", side_effect=force) as exit_process:
            publisher.start()
            try:
                shutdown._force_exit(1.0)
                if publisher_first:
                    exit_process.assert_not_called()
                else:
                    exit_process.assert_called_once_with(2)
            finally:
                begin_publish.set()
                publisher.join(6.0)
        self.assertFalse(publisher.is_alive())
        self.assertTrue(completion.is_set())

    def _check_watchdog_worker(self, finishes_during_flush: bool) -> None:
        """Use events for worker entry, release, join and diagnostic emission."""
        shutdown = launch.Shutdown(clock=lambda: 0.0)
        shutdown.deadline = 5.0
        entered, release, flushed = threading.Event(), threading.Event(), threading.Event()
        err = io.StringIO()

        def worker() -> None:
            """Stay in the pool until the flusher or test releases us."""
            entered.set()
            release.wait(10.0)

        def flush() -> None:
            """Run the real diagnostic after optional worker release while the watchdog waits."""
            if finishes_during_flush:
                release.set()
                if not shutdown.workers_finished.wait(4.0):
                    return
            launch.Shutdown._flush()
            flushed.set()

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            task = executor.submit(worker)
            try:
                self.assertTrue(entered.wait(5.0))
                with mock.patch.object(launch, "SHUTDOWN_FLUSH_S", 5.0), \
                        mock.patch.object(shutdown, "_flush", side_effect=flush), \
                        mock.patch.object(launch.os, "_exit") as exit_process, contextlib.redirect_stderr(err):
                    shutdown.join(executor)
                    self.assertTrue(flushed.is_set())
                    if finishes_during_flush:
                        exit_process.assert_not_called()
                    else:
                        self.assertFalse(task.done())
                        shutdown._force_exit(5.0)
                        exit_process.assert_called_once_with(2)
            finally:
                release.set()
        self.assertEqual(err.getvalue(), "ge-mcp launch: transport or workers still running at the watchdog flush target\n")

    def test_shutdown_interrupts_pinned_mailbox_and_joins_worker(self) -> None:
        """An unanswered 600-second pinned reply releases the mailbox before shutdown returns."""
        self.pinned_bridge_path()
        shutdown = launch.Shutdown(clock=lambda: 0.0)
        entered, can_exit = threading.Event(), threading.Event()
        sleep, join = shutdown.sleep, threading.Thread.join

        def observe_sleep(seconds):
            """Hold the interrupted worker until the supervisor actually starts its bounded join."""
            entered.set()
            try:
                sleep(seconds)
            finally:
                if shutdown.event.is_set():
                    can_exit.wait(timeout=2)

        def observe_join(thread, timeout=None):
            """Release the worker when the shutdown supervisor begins its bounded join."""
            if thread.daemon and timeout == launch.SHUTDOWN_WAIT_S - launch.SHUTDOWN_FLUSH_S:
                can_exit.set()
            return join(thread, timeout)

        pin = pinlib.load_pin(launch.HERE / "pin.json")
        with _editor_environment(GE_APPDATA=str(self.appdata)), launch.snapshot_imports(launch.CHECKOUT, pin):
            original = launch.upstream_bridge(self.home_re)
        path = self.appdata / launch.MAILBOX_LOCK
        with mock.patch.object(shutdown, "sleep", side_effect=observe_sleep):
            launch.patch_reply_wait(original, shutdown)
            bridge = launch.mailbox_bridge(original, path, shutdown=shutdown)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            worker = executor.submit(bridge, "return 1", timeout=600)
            try:
                self.assertTrue(entered.wait(2))
                self.assertTrue((self.appdata / launch.MAILBOX_REQUEST).exists())
                with self.assertRaises(launch.LockBusy), launch.exclusive_lock(path, 0):
                    self.fail("worker did not hold the mailbox")
                with mock.patch.object(threading.Thread, "join", new=observe_join):
                    shutdown.join(executor)
                self.assertTrue(worker.done(), "shutdown returned before its mailbox worker finished")
                with self.assertRaisesRegex(launch.LaunchError, "interrupted"):
                    worker.result(timeout=0)
                with launch.exclusive_lock(path, 0):
                    self.assertTrue(path.is_file())
            finally:
                shutdown.event.set()
                can_exit.set()

    def test_shutdown_interrupts_mailbox_lock_wait(self) -> None:
        """Shutdown stops a second worker waiting for a held mailbox without sending Lua."""
        shutdown = launch.Shutdown()
        entered = threading.Event()
        sleep = shutdown.sleep

        def observe_sleep(seconds):
            """Signal that the worker reached the held lock's poll wait."""
            entered.set()
            sleep(seconds)

        original = mock.Mock()
        path = self.appdata / launch.MAILBOX_LOCK
        with mock.patch.object(shutdown, "sleep", side_effect=observe_sleep):
            bridge = launch.mailbox_bridge(original, path, shutdown=shutdown, wait_s=10)
        with launch.exclusive_lock(path, 0), concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            worker = executor.submit(bridge, "return 1")
            try:
                self.assertTrue(entered.wait(2))
                shutdown.join(executor)
                self.assertTrue(worker.done())
                with self.assertRaisesRegex(launch.LaunchError, "interrupted"):
                    worker.result(timeout=0)
            finally:
                shutdown.event.set()
        original.assert_not_called()

    def test_mask_json_steam_id_int(self) -> None:
        """mask_json masks SteamID64 ints at top level, in lists and in nested dicts, leaving other values as is."""
        home_re = launch.home_pattern(self.home)
        steam_int = 76561197960287930
        self.assertEqual(launch.mask_json(steam_int, home_re), "<steam-id>")
        payload = {"ids": [steam_int, 42, 7656119, True], "nested": {"id": steam_int, "ok": False, "ratio": 1.5}}
        masked_payload = launch.mask_json(payload, home_re)
        self.assertEqual(
            masked_payload,
            {"ids": ["<steam-id>", 42, 7656119, True], "nested": {"id": "<steam-id>", "ok": False, "ratio": 1.5}},
        )
        self.assertIs(masked_payload["ids"][3], True)
        self.assertEqual(payload["ids"][0], steam_int)

    def test_masked_keeps_metadata(self) -> None:
        """A masked tool keeps the signature, name and docstring clients see."""
        tools, _ = self.load()
        wrapped = launch.masked(tools["i3d_query"], launch.home_pattern(self.home))
        self.assertEqual(inspect.signature(wrapped), inspect.signature(tools["i3d_query"]))
        self.assertEqual(wrapped.__name__, "i3d_query")
        self.assertEqual(wrapped.__doc__, tools["i3d_query"].__doc__)

    def test_guard_passes_allowed_actions_and_root_paths(self) -> None:
        """Allowed actions and mod paths inside the root, in any form, reach the tool as host paths."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root, home_re=self.home_re)
        mod = self.root / "mods" / "bullshift"
        (mod / "modDesc.xml").write_bytes(b"<modDesc/>")
        self.assertEqual(guarded["mod_ops"]("desc", str(mod)), f"mod_ops action=desc path={mod}")
        self.assertEqual(guarded["mod_ops"]("validate", path="~/repo/mods/bullshift"), f"mod_ops action=validate path={mod}")
        self.assertEqual(guarded["mod_ops"]("desc", self.z_form(mod)), f"mod_ops action=desc path={mod}")

    def test_scene_inside_root_reaches_tool_as_host_path(self) -> None:
        """A scene inside the root reaches the tool as a host path."""
        tools = self.hooked()
        scene = self.root / "scenes" / "map.i3d"
        self.stub().SCENE = self.z_form(scene)
        self.assertEqual(tools["i3d_query"](".//Shape"), f"scene:{scene}")

    def test_scene_hook_uses_prefix_from_appdata_symlink(self) -> None:
        """The scene hook maps C: through the prefix found via an AppData symlink."""
        appdata = self.base / "ge-appdata"
        self.link_directory(appdata, self.appdata)
        self.link_directory(self.prefix / "drive_c" / "repo", self.root)
        scene = self.root / "scenes" / "map.i3d"
        scene.write_text("<i3D/>\n", encoding="utf-8")
        tools = self.hooked(launch.find_prefix(appdata))
        self.stub().SCENE = r"C:\repo\scenes\map.i3d"
        self.assertEqual(tools["i3d_query"](".//Shape"), f"scene:{scene}")

    def test_build_masks_home_end_to_end(self) -> None:
        """build masks the home in the scene path a tool returns."""
        tools = launch.build(self.hooked(), self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        self.stub().SCENE = self.z_form(self.root / "scenes" / "map.i3d")
        result = tools["i3d_query"](".//Shape")
        self.assertEqual(result, "scene:~/repo/scenes/map.i3d")
        self.assertNotIn(str(self.home), result)

    def test_source_only_imports_restores_state(self) -> None:
        """Snapshot imports restore the import machinery and write no bytecode."""
        saved = (list(sys.meta_path), sys.pycache_prefix, sys.dont_write_bytecode)
        with launch.snapshot_imports(self.src, fixture_pin(self.src)), mock.patch.object(sys, "dont_write_bytecode", False):
            self.assertIsInstance(sys.meta_path[0], launch.SnapshotFinder)
            launch.load_tools(launch.ALLOW, self.home_re)
        self.assertEqual((sys.meta_path, sys.pycache_prefix, sys.dont_write_bytecode), saved)
        self.assertEqual(list(self.src.rglob("__pycache__")), [])

    def test_screenshot_holds_its_lock_for_the_whole_call(self) -> None:
        """The screenshot lock is held while the upstream screenshot runs and free again after."""
        tools, _ = self.load()
        free = []

        def shot(mode="window", width=1280, height=720):
            """Stand in for upstream: record whether the screenshot lock is free during the call."""
            fd = os.open(self.shot_lock, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                got = launch._try_lock(fd)
                free.append(got)
                if got:
                    launch._unlock(fd)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(fd)
                raise
            os.close(fd)
            return ("image", mode, width, height)

        narrowed = launch.narrow({**tools, "viewport_screenshot": shot}, shot_lock=self.shot_lock)
        self.assertEqual(narrowed["viewport_screenshot"](), ("image", "render", 1280, 720))
        self.assertEqual(free, [False])
        with launch.exclusive_lock(self.shot_lock, 0):
            pass

    def _check_cancelled_lock_hold(self, lock_path: pathlib.Path) -> None:
        """Verify cancelling an in-flight adapter leaves its lock held until return and skips queued work."""
        locked, release, exited = threading.Event(), threading.Event(), threading.Event()
        queued_runs: list[str] = []

        def hold() -> str:
            """Hold lock_path until release is set, then mark exit."""
            try:
                with launch.exclusive_lock(lock_path, 0):
                    locked.set()
                    release.wait(timeout=5.0)
                    return "held"
            finally:
                exited.set()

        def queued() -> str:
            """Record if a cancelled queued call ever executes."""
            queued_runs.append("ran")
            return "queued"

        async def run_cancel() -> None:
            """Start hold and queue a second call, cancel both, check LockBusy from another thread, then release."""
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            try:
                adapted = launch.async_tools({"hold": hold, "queued": queued}, executor)
                running = asyncio.create_task(adapted["hold"]())
                self.assertTrue(await _await_event(locked))
                pending = asyncio.create_task(adapted["queued"]())
                await asyncio.sleep(0)
                pending.cancel()
                running.cancel()
                for task in (pending, running):
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                contender_err: list[BaseException] = []
                contender = threading.Thread(
                    target=lambda: self._capture_lock_attempt(lock_path, 0, contender_err)
                )
                contender.start()
                contender.join(timeout=5.0)
                self.assertFalse(contender.is_alive())
                self.assertEqual(len(contender_err), 1)
                self.assertIsInstance(contender_err[0], launch.LockBusy)
                release.set()
                self.assertTrue(exited.wait(timeout=5.0))
            finally:
                executor.shutdown(wait=True, cancel_futures=True)

        asyncio.run(run_cancel())
        with launch.exclusive_lock(lock_path, 0):
            pass
        self.assertEqual(queued_runs, [])

    @staticmethod
    def _capture_lock_attempt(
        lock_path: pathlib.Path, wait_s: float, errors: list[BaseException], sleep=time.sleep
    ) -> bool:
        """Try exclusive_lock on lock_path; append any exception to errors and return True when acquired."""
        try:
            with launch.exclusive_lock(lock_path, wait_s, sleep=sleep):
                return True
        except BaseException as exc:  # noqa: BLE001 - test helper captures LockBusy or unexpected failure
            errors.append(exc)
            return False

    def test_async_tools_offload_concurrency_and_cancel_lock(self) -> None:
        """async_tools preserves metadata, runs off the loop thread concurrently, and keeps locks on cancel."""
        tools, _ = self.load()
        entered, gate = threading.Event(), threading.Event()

        def slow(count: int, flag: bool = False) -> tuple[int, int, bool, bool]:
            """Signal entry, wait on gate, and return thread id and arguments."""
            entered.set()
            woke = gate.wait(5.0)
            return (threading.get_ident(), count, flag, woke)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            adapted = launch.async_tools({"i3d_query": tools["i3d_query"], "slow": slow}, executor)
            self.assertTrue(inspect.iscoroutinefunction(adapted["i3d_query"]))
            self.assertEqual(inspect.signature(adapted["i3d_query"]), inspect.signature(tools["i3d_query"]))
            self.assertEqual(adapted["i3d_query"].__name__, tools["i3d_query"].__name__)
            self.assertEqual(adapted["i3d_query"].__doc__, tools["i3d_query"].__doc__)

            async def run_offload() -> tuple[int, tuple[int, int, bool, bool], bool]:
                """Run slow concurrently with a fast coroutine on the event loop."""
                task = asyncio.create_task(adapted["slow"](7, flag=True))
                try:
                    self.assertTrue(await _await_event(entered, 200))
                    self.assertFalse(task.done())
                    side_done = await asyncio.sleep(0, result=True)
                    self.assertFalse(task.done())
                finally:
                    gate.set()
                result = await asyncio.wait_for(task, timeout=5.0)
                return (threading.get_ident(), result, side_done)

            loop_tid, (worker_tid, count, flag, woke), side_done = asyncio.run(run_offload())
            self.assertTrue(side_done)
            self.assertTrue(woke)
            self.assertNotEqual(worker_tid, loop_tid)
            self.assertEqual((count, flag), (7, True))
        self._check_cancelled_lock_hold(self.appdata / "cancel.lock")

    def test_read_log_new_mode_serialised_and_tail_unblocked(self) -> None:
        """Concurrent mode='new' calls run strictly one after another while tail and errors stay unblocked."""
        self._check_read_log_serialised(threading.Event())

    def test_mailbox_admission_preserves_worker_for_log_tail(self) -> None:
        """Production admission lets SceneHistory refuse a busy lock while three calls wait."""
        lock = self.appdata / launch.MAILBOX_LOCK
        waiting: set[int] = set()
        waiting_lock, ready = threading.Lock(), threading.Event()
        slots = launch.TOOL_WORKERS - 1
        shutdown = launch.Shutdown()
        sleep = shutdown.sleep

        def lock_poll(seconds: float) -> None:
            """Signal once every admitted mailbox worker has reached the held lock."""
            with waiting_lock:
                waiting.add(threading.get_ident())
                if len(waiting) == slots:
                    ready.set()
            sleep(seconds)

        with mock.patch.object(launch, "ROOT", self.root), \
                mock.patch.object(shutdown, "sleep", side_effect=lock_poll), \
                launch.snapshot_imports(self.src, fixture_pin(self.src)):
            built, mailbox = launch._server_tools(
                self.appdata, self.home, (self.src / launch.HELPERS_REL).read_bytes(), shutdown, self.home_re
            )
        self.assertIn("read_log", mailbox)
        log = self.appdata / launch.HISTORY_LOG
        log.write_bytes(b"old line\n")
        self.stub().HISTORY = f"function:1\ntable:1:0\n0\n{self.root / 'scenes' / 'map.i3d'}"
        with concurrent.futures.ThreadPoolExecutor(max_workers=launch.TOOL_WORKERS) as executor:
            adapted = launch.async_tools(built, executor, mailbox)
            with mock.patch.object(executor, "submit", wraps=executor.submit) as submit:
                asyncio.run(self._check_mailbox_admission(adapted, lock, ready, slots, submit))

    async def _check_mailbox_admission(self, adapted, lock, ready, slots, submit) -> None:
        """Hold the real mailbox lock while observing executor submissions and the log result."""
        with launch.exclusive_lock(lock, 0):
            tasks = [asyncio.create_task(adapted["ping_editor"]()) for _ in range(slots)]
            self.assertTrue(await asyncio.to_thread(ready.wait, 5.0))
            extra = asyncio.create_task(adapted["ping_editor"]())
            await asyncio.sleep(0)
            self.assertEqual(submit.call_count, slots)
            self.assertFalse(extra.done())
            tasks[0].cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(tasks[0], timeout=5.0)
            self.assertEqual(submit.call_count, slots)
            self.assertEqual(await asyncio.wait_for(adapted["read_log"](mode="tail"), timeout=1.5),
                             launch.HISTORY_UNAVAILABLE)
            self.assertEqual(submit.call_count, slots + 1)
            self.assertFalse(extra.done())
        self.assertEqual(await asyncio.wait_for(asyncio.gather(*tasks[1:], extra), timeout=10.0), ["pong"] * slots)
        self.assertEqual(submit.call_count, slots + 2)
        self.assertEqual(await asyncio.wait_for(adapted["read_log"](mode="tail"), timeout=2), "last 0 of 0 log lines.")

    def test_read_log_thread_cleanup_preserves_entry_timeout(self) -> None:
        """When the first wait fails before thread 2 starts, cleanup preserves the entry assertion."""
        first_entered = threading.Event()
        with mock.patch.object(first_entered, "wait", return_value=False), \
                self.assertRaisesRegex(AssertionError, "first read_log worker did not enter"):
            self._check_read_log_serialised(first_entered)

    def _check_read_log_serialised(self, first_entered: threading.Event) -> None:
        """Exercise log serialization with an injectable first-entry event for the timeout path."""
        tools, _ = self.load()
        release_first, second_started = threading.Event(), threading.Event()
        events: list[str] = []
        new_count = 0

        def fake_read_log(lines: int = 60, mode: str = "new") -> str:
            """Pause the first mode='new' call on release_first; run tail and errors immediately."""
            nonlocal new_count
            if mode in ("tail", "errors"):
                events.append(f"{mode}:{lines}")
                return f"{mode}:{lines}"
            new_count += 1
            slot = new_count
            if slot == 1:
                events.append("new1:enter")
                first_entered.set()
                release_first.wait()
                events.append("new1:exit")
                return f"new1:{lines}"
            second_started.set()
            events.append("new2:enter")
            events.append("new2:exit")
            return f"new2:{lines}"

        built = launch.build(
            {**tools, "read_log": fake_read_log}, self.prefix, self.home, self.root,
            shot_lock=self.shot_lock, home_re=self.home_re
        )
        wrapped_log = built["read_log"]
        self.assertTrue((wrapped_log.__doc__ or "").endswith(launch.LOG_NOTE))
        self.assertIn("Pause the first mode='new'", wrapped_log.__doc__ or "")
        out: dict[str, str] = {}
        t1 = threading.Thread(target=lambda: out.__setitem__("n1", wrapped_log(lines=10, mode="new")), daemon=True)
        t2 = threading.Thread(target=lambda: out.__setitem__("n2", wrapped_log()), daemon=True)
        t_tail = threading.Thread(target=lambda: out.__setitem__("tail", wrapped_log(lines=25, mode="tail")), daemon=True)
        t_err = threading.Thread(target=lambda: out.__setitem__("err", wrapped_log(lines=15, mode="errors")), daemon=True)
        t1.start()
        try:
            self.assertTrue(first_entered.wait(timeout=5.0), "first read_log worker did not enter")
            t2.start()
            self.assertFalse(second_started.wait(timeout=0.05))
            t_tail.start()
            t_err.start()
            t_tail.join(timeout=2.0)
            t_err.join(timeout=2.0)
            self.assertFalse(t_tail.is_alive())
            self.assertFalse(t_err.is_alive())
            self.assertEqual((out.get("tail"), out.get("err")), ("tail:25", "errors:15"))
            self.assertFalse(second_started.is_set())
        finally:
            release_first.set()
            for thread in (t1, t2, t_tail, t_err):
                if thread.ident is not None:
                    thread.join(timeout=5.0)
        self.assertFalse(t1.is_alive())
        self.assertFalse(t2.is_alive())
        self.assertEqual((out.get("n1"), out.get("n2")), ("new1:10", "new2:60"))
        self.assertLess(events.index("new1:exit"), events.index("new2:enter"))

    def test_serialised_log_blocks_second_thread_at_lock(self) -> None:
        """Two direct read_log calls contend for the wrapper lock without the async semaphore."""
        entered, release, acquiring, second_ran = (threading.Event() for _ in range(4))
        lock = threading.Lock()

        class ObservedLock:
            """Signal when the second thread reaches the lock's acquire call."""

            def acquire(self, *, timeout: float) -> bool:
                """Expose the acquire attempt before waiting on the real lock."""
                if threading.current_thread() is second:
                    acquiring.set()
                return lock.acquire(timeout=timeout)

            def release(self) -> None:
                """Release the underlying lock."""
                lock.release()

        def fake_read_log(lines: int = 60, mode: str = "new") -> str:
            """Hold the first call until cleanup releases it."""
            if lines == 1:
                entered.set()
                release.wait()
            else:
                second_ran.set()
            return f"{lines}:{mode}"

        with mock.patch.object(launch.threading, "Lock", return_value=ObservedLock()):
            wrapped = launch._serialised_log(fake_read_log)
        first = threading.Thread(target=wrapped, kwargs={"lines": 1}, daemon=True)
        second = threading.Thread(target=wrapped, daemon=True)
        first.start()
        try:
            self.assertTrue(entered.wait(5.0), "first read_log worker did not enter")
            second.start()
            self.assertTrue(acquiring.wait(5.0), "second read_log worker did not attempt the lock")
            self.assertTrue(lock.locked())
            self.assertFalse(second_ran.is_set())
        finally:
            release.set()
            for thread in (first, second):
                if thread.ident is not None:
                    thread.join(5.0)
        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertTrue(second_ran.is_set())


class HomeStartup(unittest.TestCase):
    """Launcher and probe enforce the same home allow-list before loading dependencies."""

    def run_startup(self, program: str, home: pathlib.PurePath, raw: str | None = None) -> tuple[int, str, int]:
        """Run an entry point with its upstream boundary replaced by a recording stub."""
        before = {name for name in sys.modules if name == "ge_mcp" or name.startswith("ge_mcp.")}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(pathlib.Path, "home", return_value=home))
            if raw is not None:
                stack.enter_context(mock.patch.dict(os.environ, {"HOME": raw}))
            err = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            if program == "launcher":
                stubs = ((launch, "require_env", (home, None)), (pinlib, "load_pin", {}),
                         (pinlib, "verify_tree", None), (launch, "helper_snapshot", b""),
                         (launch, "_mcp_server", (object, object)), (launch, "_set_editor_env", None))
                for module, name, value in stubs:
                    stack.enter_context(mock.patch.object(module, name, return_value=value))
                upstream = stack.enter_context(mock.patch.object(launch, "_serve"))
                rc = launch.main()
            else:
                stack.enter_context(mock.patch.object(probe, "run_probe", return_value={"ok": True}))
                upstream = stack.enter_context(mock.patch.object(probe, "_mcp_client"))
                rc = probe.main([])
        after = {name for name in sys.modules if name == "ge_mcp" or name.startswith("ge_mcp.")}
        self.assertEqual(after, before)
        return rc, err.getvalue(), upstream.call_count

    def assert_home_refused(self, home: pathlib.PurePath, withheld: str, raw: str | None = None) -> None:
        """Check status, exact stderr and the upstream boundary for both programs."""
        for program, status in (("launcher", 1), ("probe", 2)):
            with self.subTest(program=program, home=home):
                rc, stderr, upstream_calls = self.run_startup(program, home, raw)
                self.assertEqual(stderr,
                                 f"ge-mcp {program}: refusing to start: the home must resolve to an existing folder within the "
                                 "startup deadline. The logical and resolved paths must be absolute, have at least "
                                 "one component beyond the root, use only ASCII letters, digits, '.', '_', '-' and "
                                 "space in path components, and must not contain a userdata folder. The configured "
                                 "home must not contain '.', '..' or empty interior components. Set HOME on "
                                 "POSIX or USERPROFILE on Windows to an existing folder that meets these rules\n")
                self.assertEqual(rc, status)
                self.assertNotIn(withheld, stderr)
                self.assertEqual(upstream_calls, 0)

    def test_home_start_accepts_allowed_components(self) -> None:
        """Permit ordinary names, the allowed punctuation marks and the userdatax near-miss."""
        homes = tuple(map(pathlib.PurePosixPath, (
            "/home/qa", "/home/q.a_b-c d", "/mnt/Steam/userdatax",
        ))) + (pathlib.PureWindowsPath(r"C:\Users\q.a_b-c d"),)
        for home in homes:
            for program in ("launcher", "probe"):
                with self.subTest(home=home, program=program):
                    self.assertEqual(self.run_startup(program, home), (0, "", 1))

    @unittest.skipUnless(os.name == "posix", "uses the POSIX HOME separator")
    def test_home_start_refuses_raw_dot_and_empty_components(self) -> None:
        """Reject lexical aliases even when the path returned by pathlib would be valid."""
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder) / "srv" / "team" / "qa"
            home.mkdir(parents=True)
            base = f"{folder}/srv"
            self.assert_home_refused(home, base, f"{base}/./team/qa")
            self.assert_home_refused(home, base, f"{base}/team/../team/qa")
            self.assert_home_refused(home, base, f"{base}//team/qa")
            for program in ("launcher", "probe"):
                self.assertEqual(self.run_startup(program, home, f"{base}/team/qa/"), (0, "", 1))

    def test_home_start_refuses_disallowed_components(self) -> None:
        """Refuse backslash, Unicode and newline components on native or Windows paths."""
        for component in (r"team\qa", "jürgen", "qa\n"):
            self.assert_home_refused(pathlib.PurePosixPath("/home") / component, component)
        self.assert_home_refused(pathlib.PureWindowsPath(r"C:\Users\jürgen"), "jürgen")

    def test_home_start_refuses_userdata(self) -> None:
        """Refuse userdata and its descendants regardless of case or the preceding folder."""
        for raw in ("/mnt/Steam/userdata", "/home/qa/.steam/steam/userdata/123", "/mnt/sTeAm/UserData",
                    "/home/userdata", "/games/client/userdata", "/games/UsErDaTa/profile"):
            self.assert_home_refused(pathlib.PurePosixPath(raw), raw)
        self.assert_home_refused(pathlib.PureWindowsPath(r"C:\STEAM\USERDATA\123"), "USERDATA")

    def test_home_start_refuses_anchor_only_and_relative_paths(self) -> None:
        """Refuse paths with no maskable home component or without an absolute anchor."""
        for home in (pathlib.PureWindowsPath(r"\\fileserver\alice"), pathlib.PurePosixPath("/"),
                     pathlib.PureWindowsPath("C:/"), pathlib.PurePosixPath("relative/home")):
            self.assert_home_refused(home, "fileserver" if home.drive.startswith("\\") else str(home))

    def test_home_start_accepts_and_masks_unc_child(self) -> None:
        """Accept a UNC home beneath its share and mask native and escaped UNC spellings."""
        home = pathlib.PureWindowsPath(r"\\fileserver\share\alice")
        for program in ("launcher", "probe"):
            self.assertEqual(self.run_startup(program, home), (0, "", 1))
        pattern = launch.home_pattern(home)
        self.assertEqual(launch.mask(r"\\fileserver\share\alice\x.txt", pattern), r"~\x.txt")
        self.assertEqual(launch.mask(r"\\\\FILESERVER\\SHARE\\ALICE\\x.txt", pattern), r"~\\x.txt")

    @unittest.skipUnless(os.name == "posix", "the physical fixture needs a literal backslash component")
    def test_home_start_refuses_disallowed_physical_home(self) -> None:
        """A clean symlink name cannot hide the disallowed physical home from either check."""
        with tempfile.TemporaryDirectory() as folder:
            base = pathlib.Path(folder)
            physical = base / "srv" / r"team\qa"
            physical.mkdir(parents=True)
            home = base / "qa"
            try:
                home.symlink_to(physical, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"fixture requires directory symlinks: {exc}")
            self.assertEqual(os.path.realpath(home), str(physical.resolve()))
            self.assert_home_refused(home, physical.name)

    def test_home_start_refuses_regular_file(self) -> None:
        """Both entry points require the strictly resolved home to be a directory."""
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder) / "not-a-home-folder"
            home.touch()
            self.assert_home_refused(home, home.name)

    def test_home_start_refuses_unresolved_physical_home(self) -> None:
        """A missing real path cannot authorize startup through the logical fallback."""
        with tempfile.TemporaryDirectory() as folder:
            self.assert_home_refused(pathlib.Path(folder) / "missing-home", "missing-home")

    def test_home_start_refuses_symlink_loop(self) -> None:
        """Strict resolution refuses a real home symlink pointing to itself."""
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder) / "looping-home"
            try:
                home.symlink_to(home, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"fixture requires directory symlinks: {exc}")
            self.assert_home_refused(home, home.name)

    def test_home_start_refuses_symlink_to_filesystem_root(self) -> None:
        """A candidate with no components is invalid even with a maskable logical spelling."""
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder) / "root-alias"
            try:
                home.symlink_to(pathlib.Path(home.anchor), target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"fixture requires directory symlinks: {exc}")
            self.assert_home_refused(home, home.name)

    def test_home_resolution_source_sites(self) -> None:
        """Require one home-pattern creation point and one strict-resolution source site."""
        for name in ("launch", "editor", "probe"):
            source = (ROOT / "tools" / "ge_mcp" / f"{name}.py").read_text(encoding="utf-8")
            tree = ast.parse(source)
            functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
            for symbol, owner in (("home_pattern", "resolve_startup_home"), ("realpath", "home_pattern")):
                calls = [call for call in ast.walk(tree) if isinstance(call, ast.Call)
                         and symbol in (getattr(call.func, "id", None), getattr(call.func, "attr", None))]
                with self.subTest(module=name, symbol=symbol):
                    self.assertEqual(len(calls), int(name == "launch"))
                    if name == "launch":
                        self.assertIn(calls[0], tuple(ast.walk(functions[owner])))

    def test_home_start_refuses_expired_resolution(self) -> None:
        """Bound launcher and probe home reads before either starts loading its dependencies."""
        with mock.patch.object(launch.time, "monotonic", return_value=100.0) as clock, \
                mock.patch.object(launch, "_read_before", return_value=None) as launch_read, \
                mock.patch.object(probe.launch, "_read_before", return_value=None) as probe_read:
            self.assert_home_refused(pathlib.PurePosixPath("/home/private"), "/home/private")
        for module, read in ((launch, launch_read), (probe.launch, probe_read)):
            read.assert_called_once_with(module.resolve_startup_home, 105.0, clock, "ge-mcp-home")


class Negative(Fixture):
    """What the launcher refuses."""

    def test_tool_error_omits_physical_home_after_symlink_retarget(self) -> None:
        """Exception and binding errors use fixed text even after the home symlink changes."""
        home, new_target = self.base / "home-alias", self.base / "new-target"
        new_target.mkdir()
        self.link_directory(home, self.home)
        logical, pattern = launch.resolve_startup_home(home)
        self.assertIsNone(launch.home_start_error(pattern, program="launcher"))
        home.unlink()
        self.link_directory(home, new_target)
        path = f"{self.home}/private.txt"

        def ping_editor():
            """Raise an error naming the previously resolved physical home."""
            raise ValueError(f"could not open {path}")

        tools, _ = self.load()
        built = launch.build({**tools, "ping_editor": ping_editor}, self.prefix, logical, self.root,
                             shot_lock=self.shot_lock, home_re=pattern)
        with self.assertRaises(RuntimeError) as caught:
            built["ping_editor"]()
        self.assertEqual(str(caught.exception), "bullshift launcher tool ping_editor: ValueError")
        expected = "[ERR] bullshift launcher: cannot bind tool arguments: TypeError"
        self.assertEqual(built["mod_ops"]("desc", **{path: ""}), expected)

    def test_writers_and_giants_tools_never_registered(self) -> None:
        """No writer or GIANTS-material tool is registered."""
        tools, _ = self.load()
        server = FakeServer()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        launch.register(server, built, object(), object())
        registered = {name for name, _, _ in server.calls}
        self.assertTrue(registered.isdisjoint(FORBIDDEN))

    def test_register_refuses_extra_and_missing(self) -> None:
        """register refuses a tool set with an extra or a missing tool."""
        tools, modules = self.load()
        extra = dict(tools, run_lua=modules["core"].run_lua)
        missing = {k: v for k, v in tools.items() if k != "get_selection"}
        for bad in (extra, missing):
            with self.subTest(size=len(bad)), self.assertRaises(launch.LaunchError):
                launch.register(FakeServer(), bad, object(), object())

    def test_verify_tree_refuses_tampering(self) -> None:
        """A wrong hash, size, missing file or licence hash in the pin is refused."""
        cases = {
            "sha": lambda pin: pin["files"]["ge_mcp/bridge.py"].update(sha256="0" * 64),
            "size": lambda pin: pin["files"]["ge_mcp/bridge.py"].update(size=1),
            "missing": lambda pin: pin["files"].update({"ge_mcp/gone.py": {"sha256": "0" * 64, "size": 0}}),
            "license": lambda pin: pin["license"].update(sha256="1" * 64),
        }
        for label, tamper in cases.items():
            pin = fixture_pin(self.src)
            tamper(pin)
            with self.subTest(case=label), self.assertRaises(pinlib.PinError):
                pinlib.verify_tree(self.src, pin)

    def test_verify_tree_refuses_changed_bytes(self) -> None:
        """A pinned file whose bytes changed is refused."""
        pin = fixture_pin(self.src)
        (self.src / "ge_mcp" / "tools" / "core.py").write_text(GROUPS["core"] + "\n# edit\n", encoding="utf-8")
        with self.assertRaises(pinlib.PinError):
            pinlib.verify_tree(self.src, pin)

    def test_planted_package_shadows_pinned_module(self) -> None:
        """An unpinned package that would shadow a pinned module is listed and refused."""
        pin = fixture_pin(self.src)
        package = self.src / "ge_mcp" / "tools" / "core"
        package.mkdir()
        shadow = "def ping_editor():\n    return 'SHADOW'\n\n\ndef get_events(limit=50, since=0, clear=False):\n    return ''\n"
        (package / "__init__.py").write_text(shadow, encoding="utf-8")
        with mock.patch.object(sys, "path", [str(self.src), *sys.path]):
            tools, _ = launch.load_tools(launch.ALLOW, self.home_re)
        self.assertEqual(tools["ping_editor"](), "SHADOW", "control: an unpinned package beats the pinned core.py")
        self.assertEqual(pinlib.extra_entries(self.src, pin), ["ge_mcp/tools/core", "ge_mcp/tools/core/__init__.py"])
        with self.assertRaises(pinlib.PinError):
            pinlib.verify_tree(self.src, pin)

    def test_verify_tree_refuses_unpinned_entries(self) -> None:
        """Unpinned caches, stdlib shadows, symlinks and empty folders are refused."""
        cases = {
            "pycache": lambda: (self.src / "ge_mcp" / "__pycache__").mkdir(),
            "stdlib-shadow": lambda: (self.src / "asyncio.py").write_text("", encoding="utf-8"),
            "symlink": lambda: os.symlink(self.src / "LICENSE", self.src / "ge_mcp" / "link"),
            "empty-dir": lambda: (self.src / "ge_mcp" / "tools" / "spare").mkdir(),
        }
        for label, plant in cases.items():
            self.src = write_tree(self.base / label, GROUPS)
            pin = fixture_pin(self.src)
            plant()
            with self.subTest(case=label), self.assertRaises(pinlib.PinError):
                pinlib.verify_tree(self.src, pin)

    def test_verify_tree_refuses_symlinked_pinned_folder(self) -> None:
        """Replacing a pinned folder with a symlink fails verification."""
        pin = fixture_pin(self.src)
        real = self.base / "real-tools"
        (self.src / "ge_mcp" / "tools").rename(real)
        os.symlink(real, self.src / "ge_mcp" / "tools")
        with self.assertRaises(pinlib.PinError) as caught:
            pinlib.verify_tree(self.src, pin)
        self.assertEqual(str(caught.exception), "checkout holds 1 unpinned entries")

    def test_verify_tree_unreadable_file_is_pin_error(self) -> None:
        """An OSError while checking a pinned file becomes a PinError with rel only, never the checkout path."""
        checkout = write_tree(self.root / ".cache" / "ge-mcp", GROUPS)
        pin = fixture_pin(checkout)
        target = checkout / "LICENSE"
        real_stat = pathlib.Path.stat

        def deny_stat(self_path, *args, **kwargs):
            """Raise PermissionError on the pinned LICENSE file only."""
            if self_path == target:
                raise PermissionError(13, "Permission denied", str(target))
            return real_stat(self_path, *args, **kwargs)

        patches = (
            ("sha256", mock.patch.object(pinlib, "sha256_file",
                                         side_effect=PermissionError(13, "Permission denied", str(target))),
             "LICENSE: cannot read: PermissionError (EACCES)"),
            ("no_strerror", mock.patch.object(pinlib, "sha256_file",
                                              side_effect=PermissionError(f"leaked {target}")),
             "LICENSE: cannot read: PermissionError (UNKNOWN_ERRNO)"),
            ("stat", mock.patch.object(pathlib.Path, "stat", deny_stat),
             "LICENSE: cannot read: PermissionError (EACCES)"),
        )
        for label, patcher, want in patches:
            with self.subTest(case=label):
                with patcher, self.assertRaises(pinlib.PinError) as caught:
                    pinlib.verify_tree(checkout, pin)
                message = str(caught.exception)
                self.assertEqual(message, want)
                self.assertNotIn(str(checkout), message)
                self.assertNotIn(str(self.home), message)
                self.assertIsInstance(caught.exception.__cause__, PermissionError)

    def test_main_unreadable_pinned_file_is_masked_refusal(self) -> None:
        """launch.main handles an unreadable pinned file via its masked PinError refusal path, with no traceback."""
        checkout = write_tree(self.root / ".cache" / "ge-mcp", GROUPS)
        pin_path = self.base / "pin.json"
        pin = fixture_pin(checkout)
        pin_path.write_text(json.dumps(pin), encoding="utf-8")
        target = checkout / "LICENSE"
        env = {"BULLSHIFT_GE_APPDATA": str(self.appdata), "BULLSHIFT_GE_GAME_DIR": ""}
        cases = (
            (mock.patch.object(pinlib, "sha256_file", return_value="0" * 64),
             "ge-mcp launch: LICENSE: sha256 differs from the pin\n"),
            (mock.patch.object(pinlib, "sha256_file",
                               side_effect=PermissionError(13, "Permission denied", str(target))),
             "ge-mcp launch: LICENSE: cannot read: PermissionError (EACCES)\n"),
            (mock.patch.object(pinlib, "sha256_file",
                               side_effect=PermissionError(13, f"Permission denied at {target}", str(target))),
             "ge-mcp launch: LICENSE: cannot read: PermissionError (EACCES)\n"),
        )
        for patcher, want_err in cases:
            with self.subTest(want=want_err[:40]):
                out, err = io.StringIO(), io.StringIO()
                with _editor_environment(**env), \
                        mock.patch.object(launch, "CHECKOUT", checkout), mock.patch.object(launch, "HERE", self.base), \
                        mock.patch.object(launch, "ROOT", self.root), \
                        mock.patch.object(launch.Path, "home", return_value=self.home), patcher, \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = launch.main()
                stderr = err.getvalue()
                self.assertEqual((rc, out.getvalue(), stderr), (1, "", want_err))
                self.assertNotIn("Traceback", stderr)
                self.assertNotIn(str(self.home), stderr)

    def test_load_pin_refuses_empty_and_invalid(self) -> None:
        """Empty, malformed, non-object and missing pins are refused."""
        bad = self.base / "pin.json"
        for body in ('{"files": {}}', "{not json", "[]", '{"license": {}}'):
            bad.write_text(body, encoding="utf-8")
            with self.subTest(body=body), self.assertRaises(pinlib.PinError):
                pinlib.load_pin(bad)
        with self.assertRaises(pinlib.PinError):
            pinlib.load_pin(self.base / "absent.json")

    def test_require_env_refusals(self) -> None:
        """Unset, empty or file AppData and a missing game folder are refused."""
        a_file = self.base / "file.txt"
        a_file.write_text("x", encoding="utf-8")
        cases = [
            {},
            {"BULLSHIFT_GE_APPDATA": ""},
            {"BULLSHIFT_GE_APPDATA": str(a_file)},
            {"BULLSHIFT_GE_APPDATA": str(self.appdata), "BULLSHIFT_GE_GAME_DIR": str(self.base / "no-such-dir")},
        ]
        for env in cases:
            with self.subTest(env=sorted(env)), self.assertRaises(launch.LaunchError):
                launch.require_env(env)

    def test_load_tools_refuses_missing_function_and_restores_path(self) -> None:
        """A missing tool function or group is refused, and sys.path is restored every time."""
        groups = dict(GROUPS, nodes=GROUPS["nodes"].replace("def get_selection", "def selection_renamed"))
        src = write_tree(self.base / "short", groups)
        with launch.snapshot_imports(src, fixture_pin(src)), self.assertRaises(launch.LaunchError):
            launch.load_tools(launch.ALLOW, self.home_re)
        self.assertNotIn(str(src), sys.path)
        drop_ge_modules()
        with self.assertRaises(launch.LaunchError):
            self.load({"ping_editor": "no_such_group"})
        self.assertNotIn(str(self.src), sys.path)
        drop_ge_modules()
        self.load()
        self.assertNotIn(str(self.src), sys.path)

    def test_guard_refusals_never_reach_tool(self) -> None:
        """Off-list actions and mod paths outside the root are refused before the tool runs."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root, home_re=self.home_re)
        outside = self.base / "outside"
        outside.mkdir()
        os.symlink(outside, self.root / "escape")
        refused = [
            guarded["mod_ops"]("fruit_types"),
            guarded["mod_ops"]("fill_types"),
            guarded["mod_ops"]("delete_all"),
            guarded["mod_ops"]("desc", str(outside)),
            guarded["mod_ops"]("desc", str(self.root / "escape")),
            guarded["mod_ops"]("desc", "mods/bullshift"),
            guarded["mod_ops"]("desc", f"{self.root}/../outside"),
        ]
        self.assertTrue(all(text.startswith("[ERR] bullshift launcher") for text in refused), refused)
        self.assertEqual(self.stub().TOOL_CALLS, [])

    def test_scene_hook_refuses_foreign_scenes(self) -> None:
        """Scenes outside the root, relative or on another drive are refused."""
        tools = self.hooked()
        for scene in ("C:\\users\\steamuser\\map.i3d", "maps/map.i3d", self.z_form(self.base / "outside.i3d")):
            self.stub().SCENE = scene
            with self.subTest(scene=scene):
                self.assertEqual(tools["i3d_query"](".//Shape"), NO_SCENE + launch.OUTSIDE)

    def test_live_reads_require_the_same_owned_scene_under_one_lock(self) -> None:
        """The selection and screenshot cross one lock and refuse a foreign or changed scene."""
        scene = self.root / "scenes" / "map.i3d"
        other = scene.with_name("different.i3d")
        foreign = self.base / "foreign.i3d"
        other.touch()
        foreign.touch()
        lock = self.appdata / launch.MAILBOX_LOCK
        cases = ((foreign, scene, False), (scene, foreign, False), (scene, other, False), (scene, scene, True))
        outputs = (("get_selection", "selected nodes"), ("viewport_screenshot", ("image", "synthetic")))
        for name, result in outputs:
            for first, last, allowed in cases:
                with self.subTest(tool=name, first=first.name, last=last.name):
                    self._check_scene_transaction(lock, first, last, result, allowed)

    def test_blank_scene_replies_cannot_authorize_live_data(self) -> None:
        """Empty and whitespace-only replies fail on either side of a live read."""
        scene = str(self.root / "scenes" / "map.i3d")
        for before, after in ((" ", " "), ("", ""), (scene, " "), (scene, ""), (scene, scene)):
            with self.subTest(before=before, after=after):
                served, tool = self._serve_scene_data([history_reply(before), history_reply(after)])
                self.assertEqual(served, "selection" if before == after == scene else launch.SCENE_UNVERIFIED)
                self.assertEqual(tool.call_count, int(before == scene))

    def _serve_scene_data(self, observed: list[str]) -> tuple[str, mock.Mock]:
        """Run one live read against scripted history replies; return the result and the tool spy."""
        editor = mock.Mock(side_effect=[{"ok": True, "result": reply} for reply in observed])
        mailbox = launch.mailbox_bridge(editor, self.appdata / launch.MAILBOX_LOCK, 0)
        bridge = launch.scene_bridge(mailbox, self.prefix, self.home, self.root)
        tool = mock.Mock(return_value="selection")
        history = launch.SceneHistory(mailbox, self.appdata, self.prefix, self.home, self.root)
        return launch.scene_data(tool, mailbox, bridge, history.observe)(), tool

    def test_scene_reopened_during_a_live_read_is_refused(self) -> None:
        """A scene switched away and back (A, B, A) shares one path but not one session.

        With no open left in the poller's event window, the read is served only while the
        sequence grew by at most HISTORY_EVENT_WINDOW events across it.
        """
        scene = str(self.root / "scenes" / "map.i3d")
        cases = {
            "same session": (history_reply(scene, "1", "1", "10"), history_reply(scene, "1", "1", "11"), True),
            "reopened": (history_reply(scene, "1", "1", "10"), history_reply(scene, "1", "2", "12"), False),
            "aged-out open, same poller": (history_reply(scene, "1", "1", "10"),
                                           history_reply(scene, "1", "0", "30"), True),
            "no open in the window, growth at the window": (
                history_reply(scene, "1", "1", "10"),
                history_reply(scene, "1", "0", str(10 + launch.HISTORY_EVENT_WINDOW)), True),
            "no open in the window, growth past the window": (
                history_reply(scene, "1", "1", "10"),
                history_reply(scene, "1", "0", str(11 + launch.HISTORY_EVENT_WINDOW)), False),
            "poller recreated": (history_reply(scene, "1", "1", "10"), history_reply(scene, "2", "1", "10"), False),
            "sequence went backwards": (history_reply(scene, "1", "1", "10"),
                                        history_reply(scene, "1", "1", "9"), False),
        }
        for label, (before, after, allowed) in cases.items():
            with self.subTest(case=label):
                result, tool = self._serve_scene_data([before, after])
                self.assertEqual(result, "selection" if allowed else launch.SCENE_UNVERIFIED)
                self.assertEqual(tool.call_count, 1)

    def test_live_read_observation_leaves_history_checkpoints_alone(self) -> None:
        """The live-read observation never moves the event or log checkpoint."""
        scene = str(self.root / "scenes" / "map.i3d")
        result, _ = self._serve_scene_data([history_reply(scene), history_reply(scene)])
        self.assertEqual(result, "selection")
        editor = mock.Mock(return_value={"ok": True, "result": history_reply(scene)})
        history = launch.SceneHistory(editor, self.appdata, self.prefix, self.home, self.root)
        before = dict(vars(history))
        self.assertIsNotNone(history.observe(editor))
        self.assertEqual(vars(history), before)

    def test_windows_drive_path_refuses_a_trailing_newline(self) -> None:
        """A drive path ending in a newline cannot be resolved as the earlier prefix."""
        raw = self.z_form(self.root / "scenes" / "map.i3d")
        self.assertIsNotNone(launch.host_path(raw, self.prefix, self.home))
        self.assertIsNone(launch.host_path(raw + "\n", self.prefix, self.home))

    def _check_scene_transaction(self, lock, first, last, result, allowed) -> None:
        """Check that a competing launcher cannot take the lock during either query or the data call."""
        observed = iter((first, last))
        calls = []

        def editor(code, *, timeout):
            """Record a request and confirm a competing launcher cannot take the lock."""
            with self.assertRaises(launch.LockBusy), launch.exclusive_lock(lock, 0):
                self.fail("editor request ran outside the transaction")
            calls.append(code)
            self.assertGreater(timeout, 0)
            if code == launch.HISTORY_CODE:
                return {"ok": True, "result": history_reply(str(next(observed)))}
            return result

        mailbox = launch.mailbox_bridge(editor, lock, 0)
        bridge = launch.scene_bridge(mailbox, self.prefix, self.home, self.root)
        history = launch.SceneHistory(mailbox, self.appdata, self.prefix, self.home, self.root)
        checked = launch.scene_data(lambda: bridge("read", timeout=1), mailbox, bridge, history.observe)
        self.assertEqual(checked(), result if allowed else launch.SCENE_UNVERIFIED)
        want = ([launch.HISTORY_CODE, "read", launch.HISTORY_CODE] if first.is_relative_to(self.root)
                else [launch.HISTORY_CODE])
        self.assertEqual(calls, want)
        with launch.exclusive_lock(lock, 0):
            self.assertTrue(lock.is_file())

    def test_scene_path_requires_existing_regular_file_within_checkout(self) -> None:
        """Refuse nonexistent paths, directories and escaping symlinks before using a scene path."""
        scene = self.root / "scenes" / "map.i3d"
        foreign = self.base / "foreign.i3d"
        foreign.touch()
        escaped = scene.with_name("escaped.i3d")
        escaped.symlink_to(foreign)
        missing_parent = scene.parent / "nonexistent" / ".." / scene.name
        for path in (scene.with_name("nonexistent.i3d"), scene.parent, escaped, missing_parent):
            with self.subTest(path=path):
                self.assertIsNone(launch._scene_path(self.z_form(path), self.prefix, self.home, self.root))
        with mock.patch.object(pathlib.Path, "resolve", autospec=True, side_effect=pathlib.Path.resolve) as resolve:
            self.assertEqual(launch._scene_path(str(scene), self.prefix, self.home, self.root), str(scene))
        resolve.assert_any_call(scene, strict=True)

    def test_scene_path_requires_the_i3d_suffix(self) -> None:
        """Only an .i3d name, in any case, is served; other regular files and a longer suffix chain are not."""
        names = {"fixture.xml": False, "a.i3d": True, "A.I3D": True, "a.i3d.xml": False}
        for name, served in names.items():
            path = self.root / name
            path.touch()
            with self.subTest(name=name):
                want = str(path.resolve()) if served else None
                self.assertEqual(launch._scene_path(str(path), None, self.home, self.root), want)

    def test_scene_and_path_guards_refuse_casefolded_checkout_sibling(self) -> None:
        """Reject a real sibling even when lexical containment aliases its directory name."""
        root, sibling = self.base / "bullshift", self.base / "BullShift"
        root.mkdir()
        try:
            sibling.mkdir()
        except FileExistsError:
            self.skipTest("fixture requires a case-sensitive directory")
        for folder in (root, sibling):
            (folder / "scenes").mkdir()
            (folder / "scenes" / "map.i3d").touch()
        nested, foreign = (folder / "scenes" / "map.i3d" for folder in (root, sibling))
        missing = nested.with_name("missing.i3d")
        original = pathlib.PurePath.is_relative_to

        def casefolded(path, other) -> bool:
            """Imitate a lexical comparison that folds case for distinct filesystem names."""
            return original(pathlib.PurePosixPath(path.as_posix().casefold()), other.as_posix().casefold())

        self.assertTrue(casefolded(foreign, root))
        with mock.patch.object(pathlib.Path, "is_relative_to", new=casefolded):
            for path, owned, scene in ((root, True, None), (nested, True, str(nested)),
                                       (foreign, False, None), (missing, False, None)):
                with self.subTest(path=path):
                    self.assertIs(launch.inside(path, root), owned)
                    self.assertEqual(launch._scene_path(str(path), None, self.home, root), scene)

    def test_failed_dependency_sync_blocks_launcher_start(self) -> None:
        """An importable venv with stale or invalidated sync evidence cannot reach server startup."""
        requirements = self.write_launch_pin_and_lock(b"# baseline fixture lock\n")
        receipt = self.dependency_sync()
        self.assertEqual(receipt.read_bytes(), hashlib.sha256(requirements.read_bytes()).hexdigest().encode() + b"\n")
        requirements.write_bytes(b"# changed fixture lock\n")
        self._assert_dependency_refusal()
        receipt = self.dependency_sync()
        with self.assertRaisesRegex(fetch.FetchError, "uv pip sync: exit 1"):
            self.dependency_sync(rc=1)
        self.assertFalse(receipt.exists())
        self.assertTrue(fetch.venv_ready(self.root))
        self._assert_dependency_refusal()

    def _assert_dependency_refusal(self) -> None:
        """Call the launcher with a valid pin and capture its fixed receipt diagnostic."""
        with _editor_environment(BULLSHIFT_GE_APPDATA=str(self.appdata)), \
                mock.patch.object(launch, "CHECKOUT", self.src), mock.patch.object(launch, "HERE", self.base), \
                mock.patch.object(launch, "ROOT", self.root), \
                mock.patch.object(sys, "prefix", str(fetch.venv_dir(self.root))), \
                mock.patch.object(launch, "_set_editor_env", side_effect=AssertionError("launcher reached startup")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(launch.main(), 1)
        self.assertEqual(err.getvalue(),
                         "ge-mcp launch: ge-mcp venv has no matching sync receipt; run tools/ge_mcp/fetch.py\n")

    def test_main_refuses_a_prefix_outside_the_cache_venv(self) -> None:
        """A valid checkout and receipt cannot authorize a different interpreter prefix."""
        self.write_launch_pin_and_lock(b"# baseline fixture lock\n")
        self.dependency_sync()
        expected = "ge-mcp launcher must run inside the cache venv; use the interpreter under .cache/ge-mcp/venv"
        with _editor_environment(BULLSHIFT_GE_APPDATA=str(self.appdata)), \
                mock.patch.object(launch, "CHECKOUT", self.src), mock.patch.object(launch, "HERE", self.base), \
                mock.patch.object(launch, "ROOT", self.root), mock.patch.object(sys, "prefix", str(self.base)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            with contextlib.ExitStack() as lifetime, self.assertRaises(launch.LaunchError) as caught:
                launch._mcp_server(lifetime, self.home_re)
            self.assertEqual(str(caught.exception), expected)
            self.assertEqual(launch.main(), 1)
        self.assertEqual(err.getvalue(), f"ge-mcp launch: {expected}\n")

    def test_cache_venv_requires_same_directory_even_with_casefolded_paths(self) -> None:
        """Refuse distinct case siblings even if path equality treats their spellings as equal."""
        self.write_launch_pin_and_lock(b"# baseline fixture lock\n")
        self.dependency_sync()
        venv = fetch.venv_dir(self.root)
        other = venv.with_name("VENV")
        try:
            other.mkdir()
        except FileExistsError:
            self.skipTest("filesystem folds the names venv and VENV to the same directory")
        original_eq = type(venv).__eq__

        def casefolded(first, second):
            """Exercise Windows-style lexical equality even on a case-sensitive POSIX filesystem."""
            if isinstance(second, pathlib.PurePath) and str(first).casefold() == str(second).casefold():
                return True
            return original_eq(first, second)

        message = "ge-mcp launcher must run inside the cache venv; use the interpreter under .cache/ge-mcp/venv"
        modules = {"mcp.server.fastmcp": types.SimpleNamespace(FastMCP=FakeServer),
                   "mcp.types": types.SimpleNamespace(ToolAnnotations=dict)}
        with mock.patch.object(launch, "ROOT", self.root), mock.patch.object(type(venv), "__eq__", casefolded), \
                mock.patch.dict(sys.modules, modules):
            self.assertEqual(venv, other)
            self.assertFalse(os.path.samefile(venv, other))
            with mock.patch.object(sys, "prefix", str(other)), contextlib.ExitStack() as lifetime, \
                    self.assertRaises(launch.LaunchError) as caught:
                launch._mcp_server(lifetime, self.home_re)
            self.assertEqual(str(caught.exception), message)
            with mock.patch.object(sys, "prefix", str(venv)), contextlib.ExitStack() as lifetime:
                self.assertEqual(launch._mcp_server(lifetime, self.home_re), (FakeServer, dict))
            with mock.patch.object(os.path, "samefile", side_effect=OSError("planted stat failure")), \
                    contextlib.ExitStack() as lifetime, self.assertRaises(launch.LaunchError) as caught:
                launch._mcp_server(lifetime, self.home_re)
            self.assertEqual(str(caught.exception), f"{message}: OSError (UNKNOWN_ERRNO)")

    def test_symlinked_venv_uses_its_physical_lock_and_receipt(self) -> None:
        """A linked cache environment and linked prefix both use the real venv's dependency files."""
        self.write_launch_pin_and_lock(b"# baseline fixture lock\n")
        receipt = self.dependency_sync()
        cache = receipt.parent
        local_venv = fetch.venv_dir(self.root)
        physical_cache = self.base / "physical-cache"
        physical_cache.mkdir()
        physical_venv = local_venv.rename(physical_cache / "venv")
        receipt.rename(physical_cache / launch.SYNC_RECEIPT)
        self.link_directory(local_venv, physical_venv)
        alternate = self.base / "alias"
        self.link_directory(alternate, physical_venv)
        with mock.patch.object(launch, "ROOT", self.root), mock.patch.object(sys, "prefix", str(alternate)), \
                launch.file_lock(physical_cache / launch.SYNC_LOCK, 0), contextlib.ExitStack() as lifetime, \
                self.assertRaises(launch.LaunchError) as caught:
            launch._mcp_server(lifetime, self.home_re)
        self.assertEqual(str(caught.exception),
                         "cannot start the ge-mcp venv: another process held the lock for 0 s")
        with mock.patch.object(launch, "ROOT", self.root), mock.patch.object(sys, "prefix", str(alternate)), \
                mock.patch.object(launch, "verify_requirements", wraps=launch.verify_requirements) as verify, \
                mock.patch.dict(sys.modules, {"mcp.server.fastmcp": types.SimpleNamespace(FastMCP=FakeServer),
                                              "mcp.types": types.SimpleNamespace(ToolAnnotations=dict)}), \
                contextlib.ExitStack() as lifetime:
            self.assertEqual(launch._mcp_server(lifetime, self.home_re), (FakeServer, dict))
        verify.assert_called_once_with(self.root, physical_cache)
        self.assertFalse((cache / launch.SYNC_RECEIPT).exists())

    def test_main_omits_exception_group_values_from_server_run(self) -> None:
        """A grouped broken pipe omits startup and transport exception arguments."""
        if sys.version_info < (3, 11):
            self.skipTest("the built-in exception group requires Python 3.11")
        self.write_launch_pin_and_lock(b"# fixture lock\n")
        private_detail = f"{self.home}/repo/pipe\nclosed"
        home, new_target = self.base / "home-alias", self.base / "new-target"
        new_target.mkdir()
        self.link_directory(home, self.home)
        fixture = self

        class BrokenStdio(FakeServer):
            """Represent the SDK task group failing to send a stdio reply."""

            def __init__(self, _name) -> None:
                """Accept the server name while using the fixture's tool registry."""
                super().__init__()

            def run(self, *, transport) -> None:
                """Fail with a grouped pipe error on stdio."""
                if transport != "stdio":
                    raise AssertionError(transport)
                home.unlink()
                fixture.link_directory(home, new_target)
                raise ExceptionGroup("stdio task group", [BrokenPipeError(private_detail)])

        with _editor_environment(BULLSHIFT_GE_APPDATA=str(self.appdata)), \
                mock.patch.object(launch, "CHECKOUT", self.src), mock.patch.object(launch, "HERE", self.base), \
                mock.patch.object(launch, "ROOT", self.root), mock.patch.object(launch.Path, "home", return_value=home), \
                mock.patch.object(launch, "_mcp_server", return_value=(BrokenStdio, dict)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(launch.main(), 1)
        self.assertEqual(err.getvalue(), "ge-mcp launch: ExceptionGroup\n")

    def test_uncaught_process_and_daemon_thread_errors_are_masked(self) -> None:
        """The launcher hooks mask both uncaught exception paths without printing a traceback."""
        raw_error = FileNotFoundError(errno.ENOENT, "raw exception message", "/srv/outside-team/map.i3d")

        def crash() -> None:
            """Trigger the real threading exception hook."""
            raise raw_error

        with mock.patch.object(sys, "excepthook", sys.excepthook), \
                mock.patch.object(threading, "excepthook", threading.excepthook), \
                mock.patch.object(launch.Path, "home", return_value=self.home), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            launch._install_exception_hooks(self.home_re)
            sys.excepthook(type(raw_error), raw_error, None)
            thread = threading.Thread(target=crash, daemon=True)
            thread.start()
            thread.join(5.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(err.getvalue(), "ge-mcp launch: FileNotFoundError (ENOENT)\n" * 2)

    @unittest.skipIf(os.name == "nt", "on Windows a drive path without a Wine prefix is a host path")
    def test_scene_hook_refuses_drive_path_without_prefix(self) -> None:
        """Without a Wine prefix a drive path cannot be placed and is refused."""
        tools = self.hooked(prefix=None)
        self.stub().SCENE = self.z_form(self.root / "scenes" / "map.i3d")
        self.assertEqual(tools["i3d_query"](".//Shape"), NO_SCENE + launch.OUTSIDE)

    def test_mailbox_busy_never_reaches_bridge(self) -> None:
        """A mailbox lock held by another launcher gives a failed reply; the bridge is never called."""
        lock = self.appdata / launch.MAILBOX_LOCK
        self.load()
        wrapped = launch.mailbox_bridge(self.stub().bridge, lock, 0)
        with launch.exclusive_lock(lock, 0):
            reply = wrapped("return 1")
        self.assertFalse(reply["ok"])
        self.assertTrue(reply["result"].startswith(launch.MAILBOX_BUSY), reply)
        self.assertEqual(self.stub().CALLS, [])

    def test_mailbox_bridge_refuses_unconsumed_entries(self) -> None:
        """Regular requests time out. Directories and dangling links are refused immediately."""
        self.load()
        stub = self.stub()
        request = self.appdata / launch.MAILBOX_REQUEST
        lock = self.appdata / launch.MAILBOX_LOCK
        consume_s = 0.12
        for kind in ("file", "directory", "dangling link"):
            with self.subTest(kind=kind):
                if kind == "file":
                    request.touch()
                elif kind == "directory":
                    request.mkdir()
                else:
                    request.symlink_to(self.appdata / "absent")
                sleeps = []
                stub.CALLS.clear()
                wrapped = launch.mailbox_bridge(stub.bridge, lock, 0, consume_s=consume_s,
                                                sleep=sleeps.append, clock=lambda: sum(sleeps))
                try:
                    reply = wrapped("return 1")
                except BaseException:
                    if kind == "directory":
                        with contextlib.suppress(OSError):
                            request.rmdir()
                    else:
                        with contextlib.suppress(OSError):
                            request.unlink()
                    raise
                if kind == "directory":
                    request.rmdir()
                else:
                    request.unlink()
                expected = launch.MAILBOX_UNCONSUMED + "0.12 s" if kind == "file" else (
                    launch.MAILBOX_ENTRY_ERR + "OSError (EINVAL)"
                )
                self.assertEqual(reply, {"ok": False, "result": expected})
                self.assertEqual(stub.CALLS, [])
                self.assertLessEqual(len(sleeps), math.ceil(consume_s / launch.LOCK_POLL_S) + 1)
                self.assertEqual(sum(sleeps), consume_s if kind == "file" else 0)
                self.assertEqual(wrapped("return 2"), {"ok": True, "result": "pong"})
                self.assertEqual(stub.CALLS, ["return 2"])

    def test_mailbox_busy_reaches_tools_as_error(self) -> None:
        """Through the helper and scene paths a busy mailbox comes back as upstream failure text."""
        lock = self.appdata / launch.MAILBOX_LOCK
        tools, _ = self.load()
        launch.patch_bridges(self.stub().bridge, lambda b: launch.scene_bridge(
            launch.mailbox_bridge(b, lock, 0), self.prefix, self.home, self.root))
        with launch.exclusive_lock(lock, 0):
            helper, scene = tools["get_selection"](), tools["i3d_query"](".//Shape")
        self.assertTrue(helper.startswith("[ERROR]\n" + launch.MAILBOX_BUSY), helper)
        self.assertTrue(scene.startswith(NO_SCENE + launch.MAILBOX_BUSY), scene)
        self.assertEqual(self.stub().CALLS, [])

    def test_mailbox_lock_refuses_odd_paths(self) -> None:
        """A symlinked, folder or FIFO lock path is a failed reply naming the error type, never followed."""
        self.load()
        target = self.base / "target"
        target.write_text("keep\n", encoding="utf-8")
        link, folder = self.appdata / "link.lock", self.appdata / "dir.lock"
        os.symlink(target, link)
        folder.mkdir()
        cases = [(link, launch.MAILBOX_LOCK_ERR + "OSError (ELOOP)"), (folder, launch.MAILBOX_LOCK_ERR + "IsADirectoryError (EISDIR)")]
        if hasattr(os, "mkfifo"):
            fifo = self.appdata / "fifo.lock"
            os.mkfifo(fifo)
            cases.append((fifo, launch.MAILBOX_LOCK_ERR + "OSError (UNKNOWN_ERRNO)"))
        for path, expected in cases:
            with self.subTest(path=path.name):
                self.assertEqual(launch.mailbox_bridge(self.stub().bridge, path, 0)("return 1"),
                                 {"ok": False, "result": expected})
        self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")
        self.assertEqual(self.stub().CALLS, [])

    def test_appdata_refusal_omits_raw_logical_spelling(self) -> None:
        """A missing AppData folder cannot expose an interior dot component in HOME."""
        self._assert_folder_refusal("BULLSHIFT_GE_APPDATA", "BULLSHIFT_GE_APPDATA is not an existing folder")

    def test_game_folder_refusal_omits_raw_logical_spelling(self) -> None:
        """A missing game folder cannot expose an interior dot component in HOME."""
        self._assert_folder_refusal("BULLSHIFT_GE_GAME_DIR", "BULLSHIFT_GE_GAME_DIR is not an existing folder")

    def _assert_folder_refusal(self, variable: str, expected: str) -> None:
        """Exercise launcher startup with a real home and a missing configured folder."""
        home = self.base / "qa"
        home.mkdir()
        missing = f"{self.base}/./qa/missing"
        values = {"BULLSHIFT_GE_APPDATA": str(self.appdata), "BULLSHIFT_GE_GAME_DIR": "", variable: missing}
        with _editor_environment(**values), mock.patch.object(launch.Path, "home", return_value=home), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(launch.main(), 1)
        self.assertEqual(err.getvalue(), f"ge-mcp launch: {expected}\n")

    def test_tool_oserror_reply_omits_filename(self) -> None:
        """Direct and caused OS errors produce the same fixed tool reply."""
        def failing():
            """Raise an OS error with a filename that is not covered by the home pattern."""
            raise PermissionError(errno.EACCES, "planted error text", str(self.base / "private"))

        def wrapped():
            """Preserve the OS error as the cause of an upstream exception."""
            try:
                failing()
            except PermissionError as exc:
                raise RuntimeError("planted wrapper text") from exc

        for tool in (failing, wrapped):
            with self.subTest(tool=tool.__name__), self.assertRaises(RuntimeError) as caught:
                launch.masked(tool, self.home_re, name="mod_ops")()
            self.assertEqual(str(caught.exception), "bullshift launcher tool mod_ops: PermissionError (EACCES)")

    def test_startup_oserror_omits_filename(self) -> None:
        """The startup failure sink omits an OS error's filename and wrapper text."""
        failure = PermissionError(errno.EACCES, "planted error text", str(self.base / "private"))
        wrapped = RuntimeError("planted wrapper text")
        wrapped.__cause__ = failure
        for exc in (failure, wrapped):
            with self.subTest(error=type(exc).__name__), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(launch._fail(exc, self.home_re), 1)
                self.assertEqual(err.getvalue(), "ge-mcp launch: PermissionError (EACCES)\n")

    def test_wrapped_oserror_in_action_and_server_reply(self) -> None:
        """Both the action guard and the server dispatch recognise an OS cause."""
        def action(action):
            """Fail before any upstream action can return a result."""
            try:
                raise FileNotFoundError(errno.ENOENT, "planted error text", str(self.base / "private"))
            except FileNotFoundError as exc:
                raise RuntimeError("planted wrapper text") from exc

        wrapped = launch._guarded("audit_ops", action, ("scene",), None, self.home, self.root, self.home_re)
        with self.assertRaises(RuntimeError) as caught:
            launch.masked(wrapped, self.home_re, name="mod_ops")("scene")
        expected = "bullshift launcher tool mod_ops: FileNotFoundError (ENOENT)"
        self.assertEqual(str(caught.exception), expected)
        self.assertEqual(self._call_masked_server(self.home_re, caught.exception), expected)

    def test_require_appdata_refusals(self) -> None:
        """Unset, empty, missing or file AppData is refused."""
        a_file = self.base / "file.txt"
        a_file.write_text("x", encoding="utf-8")
        for env in ({}, {"BULLSHIFT_GE_APPDATA": ""}, {"BULLSHIFT_GE_APPDATA": str(self.base / "absent")},
                    {"BULLSHIFT_GE_APPDATA": str(a_file)}):
            with self.subTest(env=env), self.assertRaises(launch.LaunchError):
                launch.require_appdata(env)

    def test_scene_hook_passes_other_code_unchanged(self) -> None:
        """Other bridge code and an empty scene reply pass unchanged."""
        self.hooked()
        hooked = sys.modules["ge_mcp.tools.hygiene"].bridge
        self.assertEqual(hooked("return 1"), {"ok": True, "result": "pong"})
        self.stub().SCENE = ""
        self.assertEqual(hooked(SCENE), {"ok": True, "result": ""})

    def test_masked_error_hides_home(self) -> None:
        """An upstream exception contributes just its type and registered tool name."""
        home_re = launch.home_pattern(self.home)

        def boom():
            """Fail with an error text that holds the home and a Steam id."""
            raise ValueError(f"cannot read {self.home}/repo/x for {FAKE_STEAM_ID}")

        with self.assertRaises(RuntimeError) as caught:
            launch.masked(boom, home_re, name="ping_editor")()
        message = str(caught.exception)
        self.assertEqual(message, "bullshift launcher tool ping_editor: ValueError")
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def test_tagged_upstream_replies_withhold_details(self) -> None:
        """Suppress tagged error values while preserving ordinary success data."""
        path = "/srv/outside-team/map.i3d"
        for tag in ("[ERR]", "[ERROR]", "[BLOCKED]", "[NOHELPERS]"):
            with self.subTest(tag=tag):
                fn = launch.masked(lambda: f" \n{tag} {path}", self.home_re, name="mod_ops")
                self.assertEqual(fn(), f"bullshift launcher tool mod_ops: upstream reported {tag} (details withheld)")
        result = launch.masked(lambda: f"[OK] {self.home}/map", self.home_re, name="mod_ops")
        self.assertEqual(result(), "[OK] ~/map")

    def test_masked_keeps_non_str_object(self) -> None:
        """A non-str result passes through as the same object."""
        token = object()
        self.assertIs(launch.masked(lambda: token, launch.home_pattern(self.home))(), token)

    def test_mask_steam_id_and_userdata_non_matches(self) -> None:
        """16/18-digit 7656119 runs, non-digit userdata children and prefixed userdata stay unchanged."""
        home_re = launch.home_pattern(self.home)
        sixteen = "7656119012345678"
        eighteen_tail = f"{FAKE_STEAM_ID}0"
        eighteen_head = f"7{FAKE_STEAM_ID}"
        samples = (
            sixteen,
            f"id_{sixteen}.log",
            eighteen_tail,
            f"id_{eighteen_tail}.log",
            eighteen_head,
            "STEAM_9:1:5",
            "xSTEAM_0:1:5",
            "userdata/abc",
            "~/.steam/root/userdata/anonymous/config",
            r"C:\Steam\userdata\shared\config",
            r"C:\\Steam\\userdata\\default\\config",
            "myuserdata/123",
            "_userdata/123",
            r"C:\myuserdata\123\config",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(launch.mask(sample, home_re), sample)
        for run in (sixteen, eighteen_tail, eighteen_head):
            self.assertIsNone(launch.STEAM_ID64.search(run), run)

    def test_planted_bytecode_is_ignored(self) -> None:
        """A planted unchecked-hash pyc runs in a plain import but not in a verified snapshot."""
        pin = fixture_pin(self.src)
        core = self.src / "ge_mcp" / "tools" / "core.py"
        planted = self.base / "planted_core.py"
        planted.write_text(GROUPS["core"].replace("return bridge('return \"pong\"')[\"result\"]", "return 'PLANTED'"),
                           encoding="utf-8")
        py_compile.compile(str(planted), cfile=importlib.util.cache_from_source(str(core)),
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
        with mock.patch.object(sys, "path", [str(self.src), *sys.path]):
            tools, _ = launch.load_tools(launch.ALLOW, self.home_re)
        self.assertEqual(tools["ping_editor"](), "PLANTED", "control: CPython loads an unchecked-hash pyc")
        drop_ge_modules()
        with launch.snapshot_imports(self.src, pin):
            tools, _ = launch.load_tools(launch.ALLOW, self.home_re)
        self.assertEqual(tools["ping_editor"](), "pong")

    def test_negative_event_limit_never_reaches_upstream(self) -> None:
        """A negative, bool or non-integer get_events limit is refused before upstream runs."""
        tools, _ = self.load()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        for limit in (-1, -50, "5", True):
            with self.subTest(limit=limit):
                self.assertEqual(built["get_events"](limit=limit), launch.EVENTS_LIMIT_ERR)

    def test_terrain_stats_bad_step_never_reaches_upstream(self) -> None:
        """No terrain call is registered, including calls with a malformed step."""
        server = FakeServer()
        tools, _ = self.load()
        launch.register(server, tools, object(), object())
        self.assertNotIn("terrain_stats", {name for name, _, _ in server.calls})

    def test_shot_bridge_refuses_unmapped_or_unsafe_target(self) -> None:
        """shot_bridge refuses without calling original when no Wine drive maps the target or characters are unsafe."""
        self.load()
        no_drive = self.base / "empty-prefix"
        (no_drive / "dosdevices").mkdir(parents=True)
        os.symlink("../drive_c", no_drive / "dosdevices" / "c:")
        outside_appdata = self.base / "unmapped-appdata"
        outside_appdata.mkdir()
        host_shot = str(outside_appdata / "mcp_shot.png").replace("\\", "/")
        lua = f'renderScreenshot("{host_shot}", 64, 64, 1.0, "srgb")'
        reply = launch.shot_bridge(self.stub().bridge, outside_appdata, no_drive)(lua)
        want_err = "[ERR] bullshift launcher: the screenshot target has no Wine drive path"
        self.assertEqual(reply, {"ok": False, "result": want_err})
        self.assertEqual(self.stub().CALLS, [])
        for bad_name in ('bad"quote', "bad\\slash", "bad\nctrl", "bad\x7fdel"):
            with self.subTest(name=bad_name):
                self.assertIsNone(launch.wine_path(self.prefix / "drive_c" / bad_name / "mcp_shot.png", self.prefix))

    def test_shot_bridge_refuses_missing_prefix_off_windows(self) -> None:
        """With prefix None, native=False refuses screenshot calls without calling original; native=True passes."""
        self.load()
        host_shot = str(self.appdata / "mcp_shot.png").replace("\\", "/")
        lua = f'renderScreenshot("{host_shot}", 64, 64, 1.0, "srgb")'
        want_err = (
            "[ERR] bullshift launcher: no Wine prefix found above BULLSHIFT_GE_APPDATA; "
            "set it to the AppData path under the prefix's drive_c, not a link to it from outside"
        )
        self.assertEqual(launch.SHOT_PREFIX_ERR, want_err)
        posix_bridge = launch.shot_bridge(self.stub().bridge, self.appdata, None, native=False)
        self.assertEqual(posix_bridge(lua), {"ok": False, "result": want_err})
        self.assertEqual(self.stub().CALLS, [])
        native_bridge = launch.shot_bridge(self.stub().bridge, self.appdata, None, native=True)
        self.assertEqual(native_bridge(lua), {"ok": True, "result": "pong"})
        self.assertEqual(self.stub().CALLS, [lua])
        for candidate, bridge_fn in (("pos", posix_bridge), ("nat", native_bridge)):
            for other in ('return "pong"', 'renderScreenshot("/other/mcp_shot.png", 64, 64)'):
                self.stub().CALLS.clear()
                with self.subTest(mode=candidate, code=other):
                    self.assertEqual(bridge_fn(other), {"ok": True, "result": "pong"})
                    self.assertEqual(self.stub().CALLS, [other])
        raw_calls: list[object] = []
        raw = launch.shot_bridge(lambda c, *a, **k: raw_calls.append(c) or {"ok": True}, self.appdata, None, native=False)
        self.assertEqual(raw(123), {"ok": True})
        self.assertEqual(raw_calls, [123])
        linked_prefix = self.base / "linked-prefix"
        (linked_prefix / "dosdevices").mkdir(parents=True)
        physical_drive = self.base / "physical-c"
        (physical_drive / "AppData").mkdir(parents=True)
        self.link_directory(linked_prefix / "drive_c", physical_drive)
        alias = self.base / "appdata-alias"
        self.link_directory(alias, linked_prefix / "drive_c" / "AppData")
        self.assertIsNone(launch.find_prefix(alias))
        self.stub().CALLS.clear()
        alias_shot = str(alias / "mcp_shot.png").replace("\\", "/")
        alias_lua = f'renderScreenshot("{alias_shot}", 64, 64, 1.0, "srgb")'
        refused = launch.shot_bridge(self.stub().bridge, alias, launch.find_prefix(alias), native=False)(alias_lua)
        self.assertEqual(refused, {"ok": False, "result": launch.SHOT_PREFIX_ERR})
        self.assertEqual(self.stub().CALLS, [])

    def test_masking_server_masks_call_tool_error(self) -> None:
        """masking_server masks call_tool errors into RuntimeError while passing normal results unchanged."""
        home_re = launch.home_pattern(self.home)

        class FakeRaising:
            """Stand-in base whose call_tool raises a ValueError holding home and field name limit."""

            async def call_tool(self, name: str, arguments: dict) -> list[str]:
                """Raise an unmasked validation-style ValueError."""
                raise ValueError(f"{name} field limit invalid: input_value='{self.home}/secret/{FAKE_STEAM_ID}'")

        outer = self

        class BoundRaising(FakeRaising):
            """Bind the test fixture's home onto FakeRaising."""

            home = outer.home

        with self.assertRaises(RuntimeError) as caught:
            asyncio.run(launch.masking_server(BoundRaising, home_re)().call_tool("get_events", {}))
        text = str(caught.exception)
        self.assertEqual(text, "bullshift launcher tool get_events: ValueError")
        self.assertNotIn(str(self.home), text)
        self.assertNotIn(FAKE_STEAM_ID, text)
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

        class FakeReturning:
            """Stand-in base whose call_tool returns a result tuple."""

            async def call_tool(self, name: str, arguments: dict) -> tuple[str, dict]:
                """Return (name, arguments) unchanged."""
                return (name, arguments)

        sentinel = {"limit": 10}
        got = asyncio.run(launch.masking_server(FakeReturning, home_re)().call_tool("get_events", sentinel))
        self.assertEqual(got, ("get_events", {"limit": 10}))
        self.assertIs(got[1], sentinel)

    @staticmethod
    def _call_masked_server(home_re, to_raise: Exception) -> str:
        """Run masking_server.call_tool around a base raising to_raise and return the RuntimeError message."""
        class RaisingBase:
            """Stand-in server base raising a scripted exception from call_tool."""

            async def call_tool(self, name: str, arguments: dict) -> list[str]:
                """Raise the scripted exception."""
                raise to_raise

        try:
            asyncio.run(launch.masking_server(RaisingBase, home_re)().call_tool("get_events", {}))
        except RuntimeError as caught:
            if caught.__cause__ is not None or not caught.__suppress_context__:
                raise AssertionError("RuntimeError kept cause or context") from caught
            return str(caught)
        raise AssertionError("masking_server did not raise RuntimeError")

    def test_masking_server_discards_validation_messages(self) -> None:
        """Do not ask an SDK error object for validation locations or messages."""
        wrapped = RuntimeError("planted outer value")
        validation = RuntimeError("planted inner value")
        validation.errors = mock.Mock(return_value=[{"loc": ("limit",), "msg": "/outside-home"}])
        wrapped.__cause__ = validation
        self.assertEqual(self._call_masked_server(self.home_re, wrapped), "bullshift launcher tool get_events: RuntimeError")
        validation.errors.assert_not_called()

    def test_raw_arg_error_refuses_coercible_limit_and_step(self) -> None:
        """Refuse invalid raw event limits under stdlib, before the SDK can coerce them."""
        home_re = launch.home_pattern(self.home)

        class FakeReturning:
            """Stand-in server base returning (name, arguments) when super().call_tool runs."""

            async def call_tool(self, name: str, arguments: dict) -> tuple[str, dict]:
                """Return (name, arguments) unchanged."""
                return (name, arguments)

        srv = launch.masking_server(FakeReturning, home_re)()
        for bad_limit in (True, False, "5", 1.0, None, -1):
            with self.subTest(bad_limit=bad_limit):
                self.assertEqual(launch._raw_arg_error("get_events", {"limit": bad_limit}), launch.EVENTS_LIMIT_ERR)
                self.assertEqual(asyncio.run(srv.call_tool("get_events", {"limit": bad_limit})), launch.EVENTS_LIMIT_ERR)
        for ok_args in ({}, {"limit": 0}, {"limit": 3}):
            with self.subTest(ok_events=ok_args):
                self.assertIsNone(launch._raw_arg_error("get_events", ok_args))
                self.assertEqual(asyncio.run(srv.call_tool("get_events", ok_args)), ("get_events", ok_args))
        self.assertIsNone(launch._raw_arg_error("get_events", None))
        self.assertIsNone(launch._raw_arg_error("find_nodes", {"limit": "5"}))

    def test_screenshot_busy_lock_is_an_error(self) -> None:
        """A screenshot lock held by another launcher gives an error text; upstream never runs."""
        tools, _ = self.load()
        calls = []

        def shot(mode="window", width=1280, height=720):
            """Stand in for upstream: record the call."""
            calls.append(mode)
            return ("image", mode, width, height)

        narrowed = launch.narrow({**tools, "viewport_screenshot": shot}, shot_lock=self.shot_lock, wait_s=0)
        with launch.exclusive_lock(self.shot_lock, 0):
            out = narrowed["viewport_screenshot"]()
        self.assertTrue(isinstance(out, str) and out.startswith(launch.SHOT_BUSY), out)
        self.assertEqual(calls, [])

    def test_empty_mod_path_never_reaches_upstream(self) -> None:
        """mod_ops without a path, or with a blank one, is refused for every allowed action."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root, home_re=self.home_re)
        refused = [
            guarded["mod_ops"]("desc", ""),
            guarded["mod_ops"]("validate"),
            guarded["mod_ops"]("placeable_validate", "  "),
        ]
        self.assertEqual(refused, [launch.MOD_PATH_ERR] * 3)
        self.assertEqual(self.stub().TOOL_CALLS, [])

    def test_mod_path_resolves_once_before_using_it_upstream(self) -> None:
        """The resolver's first, owned answer is the exact path passed upstream."""
        selected = self.root / "mod.xml"
        selected.touch()
        outside = self.base / "outside.xml"
        outside.touch()
        calls = []

        def upstream(action: str, path: str) -> str:
            """Record the exact path the guard passed through."""
            calls.append((action, path))
            return "checked"

        wrapped = launch._guarded("mod_ops", upstream, launch.ACTIONS["mod_ops"],
                                  self.prefix, self.home, self.root, self.home_re)
        with mock.patch.object(type(selected), "resolve", side_effect=(selected, outside)) as resolve:
            self.assertEqual(wrapped("placeable_validate", str(selected)), "checked")
        resolve.assert_called_once_with(strict=True)
        self.assertEqual(calls, [("placeable_validate", str(selected))])

    def test_moddesc_symlink_out_of_root_is_refused(self) -> None:
        """desc and validate refuse a mod folder inside the root whose modDesc.xml links out of it."""
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "modDesc.xml").write_bytes(b"<modDesc/>")
        mod = self.root / "mods" / "evil"
        mod.mkdir()
        os.symlink(outside / "modDesc.xml", mod / "modDesc.xml")
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root, home_re=self.home_re)
        for action in ("desc", "validate"):
            with self.subTest(action=action):
                self.assertEqual(guarded["mod_ops"](action, str(mod)), launch.MOD_PATH_ERR)
        self.assertEqual(self.stub().TOOL_CALLS, [])


    def test_cancel_racing_a_completed_permit_acquire_submits_nothing(self) -> None:
        """Cancelling in the turn the permit is granted raises, submits nothing and returns every slot."""

        async def legacy_wait_for(aw, timeout):
            """Model CPython 3.10 wait_for, which returns a completed result instead of cancelling."""
            fut = asyncio.ensure_future(aw)
            try:
                await asyncio.wait({fut}, timeout=timeout)
            except asyncio.CancelledError:
                if fut.done():
                    return fut.result()
                fut.cancel()
                raise
            if fut.done():
                return fut.result()
            fut.cancel()
            raise asyncio.TimeoutError

        async def run() -> tuple[bool, "launch._ToolAdmission", mock.Mock]:
            """Grant the permit and cancel the caller in the same loop turn."""
            gate = asyncio.Event()

            class Gated(asyncio.Semaphore):
                """A semaphore that grants its permit only after the gate opens."""

                async def acquire(self):
                    """Wait for the gate, then take the permit."""
                    await gate.wait()
                    return await super().acquire()

            workers, admission, executor = Gated(1), launch._ToolAdmission(1), mock.Mock()
            task = asyncio.ensure_future(launch._tool_call(lambda: "ran", executor, admission, workers))
            for _ in range(3):
                await asyncio.sleep(0)
            gate.set()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.sleep(0)
            return workers.locked(), admission, executor

        with mock.patch.object(asyncio, "wait_for", legacy_wait_for):
            locked, admission, executor = asyncio.run(run())
        executor.submit.assert_not_called()
        self.assertFalse(locked)
        self.assertEqual(admission.outstanding, 0)

    def test_failed_permit_acquire_raises_and_takes_no_permit(self) -> None:
        """An acquire that raises propagates its error, submits nothing and releases no permit it never took."""

        class Failing(asyncio.Semaphore):
            """A semaphore whose acquire fails before it takes a permit."""

            async def acquire(self):
                """Fail without taking the permit."""
                raise RuntimeError("planted acquire failure")

        async def run() -> tuple["launch._ToolAdmission", mock.Mock]:
            """Run one tool call against the failing semaphore."""
            admission, executor = launch._ToolAdmission(1), mock.Mock()
            with self.assertRaisesRegex(RuntimeError, "planted acquire failure"):
                await launch._tool_call(lambda: "ran", executor, admission, workers)
            return admission, executor

        workers = Failing(1)
        with mock.patch.object(workers, "release", wraps=workers.release) as release:
            admission, executor = asyncio.run(run())
        executor.submit.assert_not_called()
        release.assert_not_called()
        self.assertEqual(admission.outstanding, 0)


class WindowsLockOpen(unittest.TestCase):
    """Win32 and fallback _open_lock_fd checks needing only a temporary AppData folder (no Wine symlinks)."""

    def setUp(self) -> None:
        """Create a temporary folder and its AppData directory without Wine symlinks."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.appdata = pathlib.Path(self.tmp.name).resolve() / "AppData"
        self.appdata.mkdir()

    def test_windows_lock_open_regular_file(self) -> None:
        """On Windows a regular lock file opens with OPEN_ALWAYS | FILE_FLAG_OPEN_REPARSE_POINT without closing."""
        lock = self.appdata / "win-ok.lock"
        kernel32 = FakeKernel32({100: pinlib.FILE_ATTRIBUTE_NORMAL}, open_handle=100)
        osf_calls: list[tuple[int, int]] = []
        with _stub_msvcrt(lambda handle, flags: osf_calls.append((handle, flags)) or 42):
            fd = launch._open_lock_fd_windows(lock, kernel32=kernel32)
        self.assertEqual(fd, 42)
        self.assertEqual(osf_calls, [(100, os.O_RDWR)])
        self.assertEqual(kernel32.closed, [])
        [(path, access, share, sec, disp, flags, tpl)] = kernel32.creates
        self.assertEqual(path, str(lock))
        self.assertEqual(access, pinlib.GENERIC_READ | pinlib.GENERIC_WRITE)
        self.assertEqual(share, pinlib.FILE_SHARE_READ | pinlib.FILE_SHARE_WRITE)
        self.assertIsNone(sec)
        self.assertEqual(disp, pinlib.OPEN_ALWAYS)
        self.assertTrue(bool(flags & pinlib.FILE_FLAG_OPEN_REPARSE_POINT))
        self.assertEqual(flags, pinlib.FILE_ATTRIBUTE_NORMAL | pinlib.FILE_FLAG_OPEN_REPARSE_POINT)
        self.assertIsNone(tpl)
        dll_mock = mock.MagicMock()
        dll_mock.CreateFileW.side_effect = kernel32.CreateFileW
        dll_mock.GetFileInformationByHandle.side_effect = kernel32.GetFileInformationByHandle
        dll_mock.CloseHandle.side_effect = kernel32.CloseHandle
        with _stub_msvcrt(lambda _h, _f: 43), mock.patch.object(launch.os, "name", "nt"), \
                mock.patch.object(pinlib.ctypes, "WinDLL", return_value=dll_mock, create=True) as windll:
            self.assertEqual(launch._open_lock_fd(lock), 43)
        windll.assert_called_once_with("kernel32", use_last_error=True)
        self.assertIs(dll_mock.CreateFileW.restype, pinlib.ctypes.c_void_p)
        self.assertEqual(len(dll_mock.CreateFileW.argtypes), 7)

    def test_windows_lock_open_refuses_reparse_dir_and_bad_handle(self) -> None:
        """Reparse points, directories, INVALID_HANDLE_VALUE, failed queries and fd failures raise OSError cleanly."""
        lock = self.appdata / "win-bad.lock"
        for label, attrs in (("reparse", pinlib.FILE_ATTRIBUTE_REPARSE_POINT),
                             ("reparse-normal", pinlib.FILE_ATTRIBUTE_NORMAL | pinlib.FILE_ATTRIBUTE_REPARSE_POINT),
                             ("directory", pinlib.FILE_ATTRIBUTE_DIRECTORY)):
            kernel32 = FakeKernel32({100: attrs}, open_handle=100)
            with self.subTest(case=label), _stub_msvcrt(lambda *_a: self.fail("open_osfhandle called")):
                with self.assertRaises(OSError) as caught:
                    launch._open_lock_fd_windows(lock, kernel32=kernel32)
                self.assertEqual(str(caught.exception), "lock path is a reparse point or directory")
                self.assertEqual(kernel32.closed, [100])
        bad_open = FakeKernel32({}, open_handle=pinlib.INVALID_HANDLE_VALUE)
        with mock.patch.object(pinlib.ctypes, "get_last_error", return_value=5, create=True), \
                mock.patch.object(pinlib.ctypes, "WinError", side_effect=lambda c: OSError(c, "denied"), create=True), \
                self.assertRaisesRegex(OSError, "denied"):
            launch._open_lock_fd_windows(lock, kernel32=bad_open)
        self.assertEqual(bad_open.closed, [])
        no_info = FakeKernel32({100: None}, open_handle=100)
        with _stub_msvcrt(lambda *_a: 99), self.assertRaises(OSError):
            launch._open_lock_fd_windows(lock, kernel32=no_info)
        self.assertEqual(no_info.closed, [100])
        bad_fd = FakeKernel32({100: pinlib.FILE_ATTRIBUTE_NORMAL}, open_handle=100)
        with _stub_msvcrt(mock.Mock(side_effect=OSError("crt full"))), self.assertRaisesRegex(OSError, "crt full"):
            launch._open_lock_fd_windows(lock, kernel32=bad_fd)
        self.assertEqual(bad_fd.closed, [100])

    def test_windows_lock_open_refuses_transient_link_swap(self) -> None:
        """A reparse point swapped in only for CreateFileW is opened as the link itself and refused."""
        lock = self.appdata / "transient-swap.lock"
        lock.write_text("regular\n", encoding="utf-8")
        kernel32 = FakeKernel32(
            {100: pinlib.FILE_ATTRIBUTE_REPARSE_POINT, 200: pinlib.FILE_ATTRIBUTE_NORMAL},
            open_handle=100,
            target_handle=200,
        )
        self.assertTrue(lock.is_file() and not lock.is_symlink())
        with _stub_msvcrt(lambda *_a: 77):
            with self.assertRaises(OSError) as caught:
                launch._open_lock_fd_windows(lock, kernel32=kernel32)
        self.assertTrue(lock.is_file() and not lock.is_symlink())
        self.assertEqual(str(caught.exception), "lock path is a reparse point or directory")
        self.assertEqual(kernel32.closed, [100])

    def test_windows_pin_open_refuses_reparse_handle_without_path_precheck(self) -> None:
        """Find the reparse point on the opened handle even when O_NOFOLLOW is absent."""
        candidate = self.appdata / "pin.json"
        candidate.write_text("fixture", encoding="utf-8")
        kernel = FakeKernel32({100: pinlib.FILE_ATTRIBUTE_REPARSE_POINT}, open_handle=100)
        with mock.patch.object(pinlib.os, "O_NOFOLLOW", 0, create=True), \
                mock.patch.object(pinlib.os, "name", "nt"), mock.patch.object(pinlib, "_win_kernel32", return_value=kernel), \
                mock.patch.object(type(candidate), "is_symlink", side_effect=AssertionError("path precheck")) as symlink, \
                self.assertRaises(OSError) as caught:
            pinlib.open_regular(candidate)
        self.assertEqual(str(caught.exception), "[Errno 22] expected a regular file")
        self.assertEqual(kernel.closed, [100])
        self.assertEqual(kernel.creates[0][4], pinlib.OPEN_EXISTING)
        self.assertEqual(kernel.creates[0][5], pinlib.FILE_ATTRIBUTE_NORMAL | pinlib.FILE_FLAG_OPEN_REPARSE_POINT)
        symlink.assert_not_called()

    def test_open_lock_fd_fails_closed_without_nofollow(self) -> None:
        """Outside Windows, NOFOLLOW=0 raises OSError before opening or creating any lock file."""
        lock = self.appdata / "no-nofollow.lock"
        with mock.patch.object(launch, "NOFOLLOW", 0), mock.patch.object(launch.os, "name", "java"):
            with self.assertRaisesRegex(OSError, "no atomic no-follow open on this platform"):
                fd = launch._open_lock_fd(lock)
                os.close(fd)
        self.assertFalse(lock.exists())


class FileCleanupErrors(unittest.TestCase):
    def _mock_lock(self) -> None:
        """Stub the lock open, acquire and unlock helpers, opening descriptor 41."""
        self.enterContext(mock.patch.multiple(
            launch, _open_lock_fd=mock.Mock(return_value=41), _acquire=mock.DEFAULT, _unlock=mock.DEFAULT,
        ))

    @unittest.skipUnless(launch.NOFOLLOW and os.name != "nt", "requires the POSIX lock opener")
    def test_lock_open_validation_error_survives_descriptor_close_failure(self) -> None:
        """Raise the fstat error, not the close error, when the lock file fails validation."""
        failure = OSError(errno.EIO, "lock fstat failed")
        cleanup = OSError(errno.EBADF, "lock close failed")
        with (
            mock.patch.object(launch.os, "open", return_value=41),
            mock.patch.object(launch.os, "fstat", side_effect=failure),
            mock.patch.object(launch.os, "close", side_effect=cleanup) as close,
            self.assertRaises(OSError) as caught,
        ):
            launch._open_lock_fd(pathlib.Path("unused.lock"))
        self.assertIs(caught.exception, failure)
        close.assert_called_once_with(41)

    @unittest.skipUnless(getattr(os, "O_NOFOLLOW", 0), "requires the POSIX regular-file opener")
    def test_regular_open_validation_error_survives_descriptor_close_failure(self) -> None:
        """Raise the fdopen error, not the close error, when opening a regular file fails."""
        failure = PermissionError(errno.EACCES, "regular file fdopen failed")
        cleanup = OSError(errno.EBADF, "regular file close failed")
        with (
            mock.patch.object(pinlib.os, "open", return_value=41),
            mock.patch.object(pinlib.os, "fstat", return_value=types.SimpleNamespace(st_mode=stat.S_IFREG)),
            mock.patch.object(pinlib.os, "fdopen", side_effect=failure),
            mock.patch.object(pinlib.os, "close", side_effect=cleanup) as close,
            self.assertRaises(OSError) as caught,
        ):
            pinlib.open_regular(pathlib.Path("unused.json"))
        self.assertIs(caught.exception, failure)
        close.assert_called_once_with(41)

    def test_file_lock_body_error_survives_descriptor_close_failure(self) -> None:
        """Raise the body error, not the descriptor close error, from file_lock."""
        failure = RuntimeError("lock body failed")
        cleanup = OSError(errno.EBADF, "lock close failed")
        self._mock_lock()
        with (
            mock.patch.object(launch.os, "close", side_effect=cleanup) as close,
            self.assertRaises(RuntimeError) as caught,
            launch.file_lock(pathlib.Path("unused.lock"), 0),
        ):
            raise failure
        self.assertIs(caught.exception, failure)
        close.assert_called_once_with(41)

    def test_file_lock_unlock_failure_preserves_body_error_and_surfaces_after_success(self) -> None:
        """Raise the body error when unlock then fails, and the unlock error after a clean body."""
        self._mock_lock()
        for body_error in (RuntimeError("lock body failed"), None):
            cleanup = OSError(errno.EIO, "unlock failed")
            expected = body_error if body_error is not None else cleanup
            with self.subTest(body_error=body_error):
                with (
                    mock.patch.object(launch, "_unlock", side_effect=cleanup) as unlock,
                    mock.patch.object(launch.os, "close") as close,
                    self.assertRaises(type(expected)) as caught,
                    launch.file_lock(pathlib.Path("unused.lock"), 0),
                ):
                    if body_error is not None:
                        raise body_error
                self.assertIs(caught.exception, expected)
                self.assertIsNone(caught.exception.__cause__)
                self.assertIsNone(caught.exception.__context__)
                unlock.assert_called_once_with(41)
                close.assert_called_once_with(41)

    def test_file_lock_reports_descriptor_close_failure_after_success(self) -> None:
        """Raise the descriptor close error from file_lock after a clean body."""
        cleanup = OSError(errno.EBADF, "lock close failed")
        self._mock_lock()
        with (
            mock.patch.object(launch.os, "close", side_effect=cleanup) as close,
            self.assertRaises(OSError) as caught,
            launch.file_lock(pathlib.Path("unused.lock"), 0),
        ):
            pass
        self.assertIs(caught.exception, cleanup)
        close.assert_called_once_with(41)


class Boundary(Fixture):
    """Fixed wrapper signatures, defaults and edges."""

    def test_viewport_fixed_to_render(self) -> None:
        """viewport_screenshot takes only width and height and always renders."""
        tools, _ = self.load()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        self.assertEqual(list(inspect.signature(built["viewport_screenshot"]).parameters), ["width", "height"])
        self.assertEqual(built["viewport_screenshot"](), ("image", "render", 1280, 720))
        self.assertEqual(built["viewport_screenshot"](width=64, height=32), ("image", "render", 64, 32))

    def test_get_events_fixed_to_no_clear(self) -> None:
        """get_events takes only limit and since and never clears."""
        tools, _ = self.load()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        self.assertEqual(list(inspect.signature(built["get_events"]).parameters), ["limit", "since"])
        self.assertEqual(built["get_events"](5, 2), "get_events limit=5 since=2 clear=False")

    def test_get_events_limit_zero_passes(self) -> None:
        """limit 0 is the smallest limit that reaches upstream."""
        tools, _ = self.load()
        built = launch.build(tools, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        self.assertEqual(built["get_events"](0), "get_events limit=0 since=0 clear=False")

    def test_terrain_stats_unserved_at_previous_steps(self) -> None:
        """Even steps previously eligible for serving cannot reach a terrain helper."""
        upstream, _ = self.load({"terrain_stats": "terrain"})
        served, _ = self.load()
        built = launch.build(served, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        self.assertIn("terrain_stats", upstream)
        self.assertNotIn("terrain_stats", built)
        self.assertEqual(self.stub().TOOL_CALLS, [])

    def test_mask_steam_id_non_matches_unchanged(self) -> None:
        """Out-of-range Steam2 universes, unbracketed Steam3 and 16-digit numbers are left unchanged."""
        home_re = launch.home_pattern(self.home)
        for sample in ("id STEAM_9:1:5.", "id U:1:5.", "number 7656119012345678."):
            with self.subTest(sample=sample):
                self.assertEqual(launch.mask(sample, home_re), sample)

    def test_userdata_masks_mixed_and_repeated_separators(self) -> None:
        """Slash runs and escaped backslashes preserve their shape around masked digits."""
        home_re = launch.home_pattern(self.home)
        for separator in ("//", r"\\\\", r"/\\"):
            with self.subTest(separator=separator):
                prefix = "Steam/userdata" + separator
                self.assertEqual(launch.mask(prefix + "12345/config", home_re), prefix + "<steam-id>/config")
        for text in ("userdata/x12345", "userdata//12345678901"):
            with self.subTest(text=text):
                self.assertEqual(launch.mask(text, home_re), text)

    def test_mask_steam_id64_upper_bound(self) -> None:
        """Mask through the last account ID even beside letters or punctuation."""
        home_re = launch.home_pattern(self.home)
        cases = (
            ("76561199999999999", "<steam-id>"),
            ("76561200000000000", "<steam-id>"),
            ("76561202255233022", "<steam-id>"),
            ("76561202255233023", "<steam-id>"),
            ("76561202255233024", "76561202255233024"),
            ("76561209999999999", "76561209999999999"),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertIsNotNone(launch.STEAM_ID64.fullmatch(value))
                self.assertEqual(launch.mask(value, home_re), expected)
                self.assertEqual(launch.mask(f"id_{value}.log", home_re), f"id_{expected}.log")
                self.assertEqual(launch.mask(f"x {value}.", home_re), f"x {expected}.")
        self.assertEqual(
            launch.mask("76561202255233024 76561202255233023", home_re),
            "76561202255233024 <steam-id>",
        )

    def test_mask_steam_id64_upper_prefix_requires_17_digits(self) -> None:
        """Skip short and long runs even when their first seven digits match."""
        home_re = launch.home_pattern(self.home)
        for run in ("7656120225523302", "765612022552330230"):
            with self.subTest(run=run):
                self.assertIsNone(launch.STEAM_ID64.search(run))
                self.assertEqual(launch.mask(run, home_re), run)
                self.assertEqual(launch.mask(f"id_{run}.log", home_re), f"id_{run}.log")
                self.assertEqual(launch.mask(f"x {run}.", home_re), f"x {run}.")

    def test_mask_json_steam_id64_upper_bound(self) -> None:
        """Apply the same range to JSON integers, strings, keys and list entries."""
        home_re = launch.home_pattern(self.home)
        for value in (76561199999999999, 76561200000000000, 76561202255233022, 76561202255233023):
            with self.subTest(value=value):
                payload = {str(value): [value, str(value)], "int": value, "str": str(value)}
                self.assertEqual(
                    launch.mask_json(payload, home_re),
                    {"<steam-id>": ["<steam-id>", "<steam-id>"], "int": "<steam-id>", "str": "<steam-id>"},
                )
        above = launch.mask_json(76561202255233024, home_re)
        self.assertIs(type(above), int)
        self.assertEqual(above, 76561202255233024)
        self.assertIs(launch.mask_json(True, home_re), True)

    def test_steam_id64_public_individual_range_constants(self) -> None:
        """Pin the first and last public individual SteamID64 for the desktop instance."""
        self.assertEqual(launch.STEAM_ID64_MIN, 76561197960265728)
        self.assertEqual(launch.STEAM_ID64_MAX, 76561202255233023)

    def test_find_prefix_symlink_outside_any_prefix(self) -> None:
        """An existing AppData target outside any prefix yields None."""
        appdata = self.base / "ge-appdata"
        self.link_directory(appdata, self.root)
        self.assertIsNone(launch.find_prefix(appdata))

    def test_find_prefix_dangling_symlink(self) -> None:
        """A dangling AppData alias without a prefix yields None."""
        appdata = self.base / "ge-appdata"
        self.link_directory(appdata, self.base / "missing")
        self.assertIsNone(launch.find_prefix(appdata))

    def test_find_prefix_symlink_loop(self) -> None:
        """A self-referential AppData alias yields None without raising."""
        appdata = self.base / "ge-appdata"
        self.link_directory(appdata, appdata)
        self.assertIsNone(launch.find_prefix(appdata))

    def test_find_prefix_handles_resolve_errors(self) -> None:
        """Handle both filesystem errors and the loop exception older Python releases raise."""
        for error in (OSError("cannot resolve path"), RuntimeError("symlink loop")):
            with self.subTest(error=type(error).__name__), mock.patch.object(pathlib.Path, "resolve", side_effect=error):
                self.assertIsNone(launch.find_prefix(self.base / "ge-appdata"))

    def test_mask_steam_id_and_userdata_boundaries(self) -> None:
        """SteamID64 matches at string ends; userdata masks 1-10 digits and skips 11 digits."""
        home_re = launch.home_pattern(self.home)
        ten = "4294967295"
        eleven = "12345678901"
        self.assertEqual(launch.mask(f"{FAKE_STEAM_ID} end", home_re), "<steam-id> end")
        self.assertEqual(launch.mask(f"start {FAKE_STEAM_ID}", home_re), "start <steam-id>")
        self.assertEqual(launch.mask(FAKE_STEAM_ID, home_re), "<steam-id>")
        self.assertIsNotNone(launch.STEAM_ID64.search(FAKE_STEAM_ID))
        self.assertEqual(launch.mask("userdata/0/config", home_re), "userdata/<steam-id>/config")
        self.assertEqual(launch.mask(f"userdata/{ten}/config", home_re), "userdata/<steam-id>/config")
        self.assertEqual(launch.mask(f"userdata/{ten}", home_re), "userdata/<steam-id>")
        self.assertEqual(launch.mask(f"userdata/{eleven}/config", home_re), f"userdata/{eleven}/config")
        self.assertEqual(
            launch.mask(f"userdata/{ten}/{eleven} userdata/{eleven}/x", home_re),
            f"userdata/<steam-id>/{eleven} userdata/{eleven}/x",
        )

    def test_mask_steam_ids_before_home(self) -> None:
        """Home masking preserves prior userdata redaction and handles a decimal home component."""
        userdata_home = launch.home_pattern(pathlib.PurePosixPath("/games/client/userdata"))
        self.assertEqual(launch.mask("/games/client/userdata/123456789/config", userdata_home),
                         "~/<steam-id>/config")
        numeric_home = launch.home_pattern(pathlib.PurePosixPath(f"/home/{FAKE_STEAM_ID}"))
        self.assertIsNone(launch.home_start_error(numeric_home, program="launcher"))
        self.assertEqual(launch.mask(f"/home/{FAKE_STEAM_ID}/config", numeric_home), "~/config")

    def test_setup_skip_restores_interpreter_state_and_tempdir(self) -> None:
        """A skipTest in Fixture.setUp still restores sys.dont_write_bytecode, sys.path and removes self.tmp."""
        case = AllowListPins("test_allow_equals_expected")
        before_path = list(sys.path)
        sys.dont_write_bytecode = False
        result = unittest.TestResult()
        with mock.patch.object(os, "symlink", side_effect=OSError("symlinks disabled")):
            case.run(result)
        self.assertEqual(len(result.skipped), 1)
        self.assertIs(sys.dont_write_bytecode, False)
        self.assertEqual(sys.path, before_path)
        self.assertFalse(pathlib.Path(case.tmp.name).exists())

    def test_game_dir_empty_is_none(self) -> None:
        """An empty BULLSHIFT_GE_GAME_DIR means no game folder; a set one is returned."""
        env = {"BULLSHIFT_GE_APPDATA": str(self.appdata), "BULLSHIFT_GE_GAME_DIR": ""}
        self.assertEqual(launch.require_env(env), (self.appdata, None))
        env["BULLSHIFT_GE_GAME_DIR"] = str(self.root)
        self.assertEqual(launch.require_env(env), (self.appdata, self.root))

    def test_sha256_chunk_edges(self) -> None:
        """sha256_file is right for an empty file and one byte past a chunk."""
        empty, big = self.base / "empty.bin", self.base / "big.bin"
        empty.write_bytes(b"")
        data = b"\x5a" * (pinlib.CHUNK + 1)
        big.write_bytes(data)
        self.assertEqual(pinlib.sha256_file(empty), hashlib.sha256(b"").hexdigest())
        self.assertEqual(pinlib.sha256_file(big), hashlib.sha256(data).hexdigest())

    def test_mask_edges(self) -> None:
        """mask keeps longer names, masks at word ends and upper-case Z: forms, and keeps / alone."""
        home_re = launch.home_pattern(self.home)
        upper = "Z:" + str(self.home).upper().replace("/", "\\")
        self.assertEqual(launch.mask(f"{self.home}2/x", home_re), f"{self.home}2/x")
        self.assertEqual(launch.mask(f"{self.home}-old/x", home_re), "~-old/x")
        self.assertEqual(launch.mask(f"at {self.home}", home_re), "at ~")
        self.assertEqual(launch.mask(f"at {self.home}.", home_re), "at ~.")
        self.assertEqual(launch.mask(upper, home_re), "~")
        self.assertEqual(launch.mask("/x", launch.home_pattern(pathlib.Path("/"))), "/x")

    def test_scene_bridge_refuses_ambiguous_whitespace(self) -> None:
        """Padded replies and aliases whose resolved path ends in whitespace are refused."""
        tools = self.hooked()
        scene = self.root / "scenes" / "map.i3d"
        alias = scene.with_name("alias.i3d")
        scene.write_bytes(b"<normal/>")
        padded = scene.with_name("map.i3d ")
        padded.write_bytes(b"<normal/>")
        alias.symlink_to(padded)
        plain = scene.with_name("plain.i3d")
        plain.symlink_to(scene.with_name("map.txt"))
        scene.with_name("map.txt").write_bytes(b"<normal/>")
        # Both link targets exist, so strict resolution succeeds and the refusal comes from the
        # resolved name: "map.i3d " ends in whitespace, and "map.txt" has no .i3d suffix.
        self.assertEqual(alias.resolve(strict=True), padded)
        self.assertEqual(plain.resolve(strict=True).suffix, ".txt")
        for raw in (" " + self.z_form(scene), self.z_form(scene) + " ", self.z_form(alias), self.z_form(plain)):
            with self.subTest(raw=raw):
                self.stub().SCENE = raw
                self.assertEqual(tools["i3d_query"](".//Shape"), NO_SCENE + launch.OUTSIDE)
        self.stub().SCENE = self.z_form(scene)
        self.assertEqual(tools["i3d_query"](".//Shape"), f"scene:{scene}")

    def test_guard_wrong_keyword(self) -> None:
        """Unknown or missing arguments return an error text and never reach the tool."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root, home_re=self.home_re)
        self.assertTrue(guarded["mod_ops"]().startswith("[ERR] bullshift launcher: "))
        self.assertEqual(self.stub().TOOL_CALLS, [])

    def test_lock_wait_is_bounded(self) -> None:
        """A held lock is retried at most ceil(wait / poll) + 1 times, then LockBusy; wait 0 is one try."""
        lock = self.appdata / launch.MAILBOX_LOCK
        now, sleeps = [0.0], []

        def sleep(seconds):
            """Advance the fake clock."""
            sleeps.append(seconds)
            now[0] += seconds

        with launch.exclusive_lock(lock, 0):
            for wait_s in (0.0, 0.12, 1.0):
                sleeps.clear()
                with self.subTest(wait_s=wait_s), self.assertRaises(launch.LockBusy), \
                        launch.exclusive_lock(lock, wait_s, sleep=sleep, clock=lambda: now[0]):
                    self.fail("the held lock was taken twice")
                self.assertLessEqual(len(sleeps), math.ceil(wait_s / launch.LOCK_POLL_S) + 1)
                self.assertLessEqual(sum(sleeps), wait_s + 1e-9)
                self.assertEqual(bool(sleeps), wait_s > 0)

    def test_lock_wait_covers_upstream_deadline(self) -> None:
        """The lock wait exceeds the pinned bridge deadline plus the consumption wait."""
        deadline = ast.literal_eval(self.pinned_bridge_assignment("DEFAULT_TIMEOUT"))
        self.assertGreater(launch.MAILBOX_WAIT_S, deadline + launch.MAILBOX_CONSUME_S)

    def test_mailbox_request_matches_upstream(self) -> None:
        """Both entries checked next to the lock are the ones the pinned bridge writes."""
        for name, expected in (("REQ_PATH", launch.MAILBOX_REQUEST), ("TMP_PATH", launch.MAILBOX_TEMP)):
            assignment = self.pinned_bridge_assignment(name)
            self.assertIsInstance(assignment, ast.BinOp)
            self.assertIsInstance(assignment.op, ast.Div)
            self.assertEqual(ast.literal_eval(assignment.right), expected)

    def test_mailbox_consume_zero_checks_once(self) -> None:
        """A zero consumption wait checks the entry once, returns the exact error and never sleeps."""
        self.load()
        request = self.appdata / launch.MAILBOX_REQUEST
        request.touch()
        lock = self.appdata / launch.MAILBOX_LOCK
        sleeps = []
        wrapped = launch.mailbox_bridge(self.stub().bridge, lock, 0, consume_s=0,
                                        sleep=sleeps.append, clock=lambda: 0.0)
        with mock.patch.object(launch, "_mailbox_entry", wraps=launch._mailbox_entry) as exists:
            reply = wrapped("return 1")
        self.assertEqual(exists.call_args_list.count(mock.call(request)), 1)
        self.assertEqual(reply, {
            "ok": False,
            "result": "[ERR] bullshift launcher: previous editor request was not consumed within the wait: 0 s",
        })
        self.assertEqual(sleeps, [])
        self.assertEqual(self.stub().CALLS, [])

    def test_mailbox_consume_poll_count_is_bounded(self) -> None:
        """An unconsumed request reaches the poll limit even if the injected clock stands still."""
        self.load()
        request = self.appdata / launch.MAILBOX_REQUEST
        request.touch()
        lock = self.appdata / launch.MAILBOX_LOCK
        consume_s = 0.12
        sleeps = []
        wrapped = launch.mailbox_bridge(self.stub().bridge, lock, 0, consume_s=consume_s,
                                        sleep=sleeps.append, clock=lambda: 0.0)
        with mock.patch.object(launch, "_mailbox_entry", wraps=launch._mailbox_entry) as entry:
            self.assertFalse(wrapped("return 1")["ok"])
        checks = entry.call_args_list.count(mock.call(request))
        self.assertGreater(checks, 0)
        self.assertLessEqual(checks, math.ceil(consume_s / launch.LOCK_POLL_S) + 1)
        self.assertLessEqual(len(sleeps), math.ceil(consume_s / launch.LOCK_POLL_S) + 1)
        self.assertEqual(self.stub().CALLS, [])

    def test_host_path_forms(self) -> None:
        """host_path converts ~, ~\\, blank and C: forms."""
        self.assertEqual(launch.host_path("~", self.prefix, self.home), self.home)
        self.assertEqual(launch.host_path("~\\repo\\mods", self.prefix, self.home), self.root / "mods")
        self.assertIsNone(launch.host_path("   ", self.prefix, self.home))
        self.assertEqual(launch.host_path("C:/users", self.prefix, self.home), self.prefix / "drive_c" / "users")

    def _native_windows_unc(self, mapping: dict[str, pathlib.Path]):
        """Simulate native Windows: os.name is nt and each UNC text maps to a real local file."""
        real_path = pathlib.Path
        seen = []

        def path(text, *parts):
            """Return the mapped file for a UNC text and a plain Path for anything else."""
            if text in mapping:
                seen.append(text)
                return mapping[text]
            return real_path(text, *parts)

        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(launch.os, "name", "nt"))
        stack.enter_context(mock.patch.object(launch, "Path", path))
        return stack, seen

    def test_scene_path_accepts_a_native_windows_unc_path_inside_the_checkout(self) -> None:
        """An absolute UNC scene path on native Windows passes through resolution, type and identity checks."""
        unc = "\\\\server\\share\\bullshift\\maps\\map.i3d"
        scene = self.root / "scenes" / "map.i3d"
        scene.write_bytes(b"<normal/>")
        stack, seen = self._native_windows_unc({unc: scene})
        with stack:
            self.assertEqual(launch._scene_path(unc, None, self.home, self.root), str(scene.resolve()))
        self.assertEqual(seen, [unc])
        self.assertIsNone(launch._scene_path(unc, None, self.home, self.root))

    def test_scene_path_refuses_a_native_windows_unc_path_outside_the_checkout(self) -> None:
        """A UNC path that resolves outside the checkout is refused by the identity check, not by its form."""
        unc = "\\\\server\\share\\elsewhere\\map.i3d"
        outside = self.base / "outside.i3d"
        outside.write_bytes(b"<normal/>")
        stack, seen = self._native_windows_unc({unc: outside})
        with stack:
            self.assertIsNone(launch._scene_path(unc, None, self.home, self.root))
        self.assertEqual(seen, [unc])

    def test_host_path_refuses_malformed_unc_paths(self) -> None:
        """A UNC path without server or share, or in the device namespace, is never a host path."""
        stack, seen = self._native_windows_unc({})
        with stack:
            for text in ("\\\\server", "\\\\server\\", "\\\\\\share\\x.i3d", "\\\\?\\C:\\x.i3d",
                         "\\\\.\\pipe\\x", "\\\\server\\sh*are\\x.i3d", "\\\\\\\\server\\share\\x.i3d"):
                with self.subTest(text=text):
                    self.assertIsNone(launch.host_path(text, None, self.home))
            self.assertEqual(launch.host_path("\\\\server\\share", None, self.home), pathlib.Path("\\\\server\\share"))
        self.assertEqual(seen, [])

    def test_screenshot_lock_refuses_a_folder(self) -> None:
        """A folder in place of the screenshot lock file is an error text, never a screenshot."""
        tools, _ = self.load()
        self.shot_lock.mkdir()
        narrowed = launch.narrow(tools, shot_lock=self.shot_lock, wait_s=0)
        self.assertEqual(narrowed["viewport_screenshot"](), launch.SHOT_LOCK_ERR + "IsADirectoryError (EISDIR)")

    def test_moddesc_inside_root_passes(self) -> None:
        """A mod folder whose real modDesc.xml lies inside the root reaches the tool."""
        mod = self.root / "mods" / "bullshift"
        (mod / "modDesc.xml").write_bytes(b"<modDesc/>")
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root, home_re=self.home_re)
        self.assertEqual(guarded["mod_ops"]("desc", str(mod)), f"mod_ops action=desc path={mod}")

    def test_request_id_tolerates_missing_and_partial_xml(self) -> None:
        """_request_id returns None when the request file is missing or partly written, then the id."""
        req = self.appdata / "partial_request.xml"
        self.assertIsNone(_request_id(req))
        req.write_text("<mcp><id>half", encoding="utf-8")
        self.assertIsNone(_request_id(req))
        req.write_text("<mcp><id>req-42</id><code>eA==</code></mcp>", encoding="utf-8")
        self.assertEqual(_request_id(req), "req-42")

    def test_exclusive_lock_excludes_threads_of_one_process(self) -> None:
        """One thread holding exclusive_lock blocks another thread: wait 0 raises LockBusy, longer wait acquires."""
        lock_path = self.appdata / "threads.lock"
        locked, release = threading.Event(), threading.Event()
        holder_err: list[BaseException] = []

        def hold() -> None:
            """Hold lock_path until release is set."""
            try:
                with launch.exclusive_lock(lock_path, 0):
                    locked.set()
                    release.wait(timeout=5.0)
            except BaseException as exc:  # noqa: BLE001 - capture unexpected thread failure
                holder_err.append(exc)

        holder = threading.Thread(target=hold)
        holder.start()
        try:
            self.assertTrue(locked.wait(timeout=5.0))
            zero_err: list[BaseException] = []
            zero_ok: list[bool] = []
            zero_thread = threading.Thread(
                target=lambda: zero_ok.append(Positive._capture_lock_attempt(lock_path, 0, zero_err))
            )
            zero_thread.start()
            zero_thread.join(timeout=5.0)
            self.assertFalse(zero_thread.is_alive())
            self.assertEqual(zero_ok, [False])
            self.assertEqual(len(zero_err), 1)
            self.assertIsInstance(zero_err[0], launch.LockBusy)

            def release_on_poll(seconds: float) -> None:
                """Release the holder once the waiter observed contention, then sleep."""
                release.set()
                time.sleep(seconds)

            wait_err: list[BaseException] = []
            wait_ok: list[bool] = []
            wait_thread = threading.Thread(
                target=lambda: wait_ok.append(
                    Positive._capture_lock_attempt(lock_path, 2.0, wait_err, sleep=release_on_poll)
                )
            )
            wait_thread.start()
            wait_thread.join(timeout=5.0)
            self.assertFalse(wait_thread.is_alive())
            self.assertEqual(wait_err, [])
            self.assertEqual(wait_ok, [True])
        finally:
            release.set()
            holder.join(timeout=5.0)
        self.assertFalse(holder.is_alive())
        self.assertEqual(holder_err, [])

    def test_masking_server_cause_bound_and_context_cycle(self) -> None:
        """Kind extraction respects the cause limit and terminates on a cycle."""
        current = FileNotFoundError(errno.ENOENT, "planted", "/outside-home")
        for _ in range(pinlib.MAX_CAUSES):
            wrapped = RuntimeError("planted")
            wrapped.__cause__ = current
            current = wrapped
        expected = "bullshift launcher tool get_events: RuntimeError"
        self.assertEqual(Negative._call_masked_server(self.home_re, current), expected)
        cycle = RuntimeError("planted context")
        cycle.__context__ = cycle
        self.assertEqual(Negative._call_masked_server(self.home_re, cycle), expected)

    def test_permit_wait_timeout_returns_the_admission_slot_and_cancels_the_request(self) -> None:
        """A permit that never frees raises TimeoutError, withdraws its acquire while the permit is still
        held, and leaves no waiter or slot behind: a new request then takes the released permit."""

        class Watched(asyncio.Semaphore):
            """Semaphore that records when a pending acquire is cancelled."""

            withdrawn = False

            async def acquire(self) -> bool:
                """Acquire as usual; note a cancellation before re-raising it."""
                try:
                    return await super().acquire()
                except asyncio.CancelledError:
                    self.withdrawn = True
                    raise

        async def run() -> tuple["launch._ToolAdmission", asyncio.Semaphore, mock.Mock]:
            """Wait on a held permit past a short deadline."""
            workers, admission, executor = Watched(1), launch._ToolAdmission(1), mock.Mock()
            await workers.acquire()
            with mock.patch.object(launch, "TOOL_WAIT_S", 0.01), self.assertRaises(asyncio.TimeoutError):
                await launch._tool_call(lambda: "ran", executor, admission, workers)
            await asyncio.sleep(0)
            # Checked while the permit is still held: releasing first would let a still-waiting acquire
            # take the permit and hand it straight back, which hides a missing cancel.
            self.assertTrue(workers.withdrawn)
            workers.release()
            await asyncio.wait_for(workers.acquire(), 1)
            workers.release()
            return admission, workers, executor

        admission, workers, executor = asyncio.run(run())
        executor.submit.assert_not_called()
        self.assertEqual(admission.outstanding, 0)
        self.assertFalse(workers.locked())


def _pinned_mcp_installed() -> bool:
    """True when mcp==1.30.0 (from tools/ge_mcp/requirements.txt) is installed in this environment."""
    try:
        return importlib.metadata.version("mcp") == "1.30.0"
    except importlib.metadata.PackageNotFoundError:
        return False


@unittest.skipUnless(
    _pinned_mcp_installed(),
    "requires mcp==1.30.0 as pinned in tools/ge_mcp/requirements.txt; the host may carry another major",
)
class PinnedFastMCP(Fixture):
    """Verify async_tools and masking_server against the pinned FastMCP 1.30.0."""

    def test_served_mod_ops_schema_requires_path_and_lists_only_allowed_actions(self) -> None:
        """Check the wire listing for the narrowed action enum, required path and description."""
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ListToolsRequest, ToolAnnotations

        tools, _ = self._pinned_tools()
        plain = FastMCP("upstream")
        plain.tool()(tools["mod_ops"])
        upstream_output = asyncio.run(plain.list_tools())[0].outputSchema
        server = launch.masking_server(FastMCP, launch.home_pattern(self.home))("ge-mcp")
        hints = ToolAnnotations()
        with concurrent.futures.ThreadPoolExecutor(max_workers=launch.TOOL_WORKERS) as executor:
            launch.register(server, launch.async_tools(tools, executor), hints, hints)
            listed = asyncio.run(server._mcp_server.request_handlers[ListToolsRequest](ListToolsRequest()))
        mod = next(tool for tool in listed.root.tools if tool.name == "mod_ops")
        self.assertEqual(mod.inputSchema["properties"]["action"].get("enum"), ["desc", "validate", "placeable_validate"])
        self.assertEqual(mod.inputSchema["required"], ["action", "path"])
        self.assertIsNotNone(upstream_output)
        self.assertEqual(mod.outputSchema, upstream_output)
        for action in ("desc", "validate", "placeable_validate"):
            self.assertIn(action, mod.description)
        for refused in ("fruit_types", "fill_types", "xml_schema"):
            self.assertNotIn(refused, mod.description)

    def test_dispatch_refuses_overload_without_waiting_and_keeps_read_log_admitted(self) -> None:
        """Fill the normal admission queue and receive an MCP tool error while log reads still run."""
        from mcp.server.fastmcp import FastMCP
        from mcp.types import CallToolRequest

        ordinary_entered, log_entered, release = threading.Event(), threading.Event(), threading.Event()

        def ping_editor() -> str:
            """Keep mailbox workers busy until the assertion finishes."""
            ordinary_entered.set()
            self.assertTrue(release.wait(15.0))
            return "pong"

        def read_log() -> str:
            """Hold the reserved log worker until the assertions finish."""
            log_entered.set()
            self.assertTrue(release.wait(15.0))
            return "log"

        server = launch.masking_server(FastMCP, launch.home_pattern(self.home))("ge-mcp")
        with concurrent.futures.ThreadPoolExecutor(max_workers=launch.TOOL_WORKERS) as executor:
            tools = launch.async_tools({"ping_editor": ping_editor, "read_log": read_log}, executor, {"ping_editor"})
            server.tool()(tools["ping_editor"])
            server.tool()(tools["read_log"])
            handle = server._mcp_server.request_handlers[CallToolRequest]
            scenario = self._assert_dispatch_cap(handle, ordinary_entered, log_entered, release)
            # The queues already captured their limits. Keep the test's expectations independent of them.
            with mock.patch.multiple(launch, TOOL_CALL_CAP=17, LOG_CALL_CAP=5):
                asyncio.run(asyncio.wait_for(scenario, timeout=10.0))

    async def _assert_dispatch_cap(
        self, handle, ordinary_entered: threading.Event, log_entered: threading.Event, release: threading.Event,
    ) -> None:
        """Exercise the wire handler at capacity and release every worker even if the assertions fail."""
        from mcp.types import CallToolRequest, CallToolRequestParams

        ping = CallToolRequest(params=CallToolRequestParams(name="ping_editor", arguments={}))
        log = CallToolRequest(params=CallToolRequestParams(name="read_log", arguments={}))
        calls = [asyncio.create_task(handle(ping)) for _ in range(16)]
        logs = [asyncio.create_task(handle(log)) for _ in range(4)]
        try:
            self.assertTrue(await _await_event(ordinary_entered, 200))
            self.assertTrue(await _await_event(log_entered, 200))
            self.assertFalse(any(task.done() for task in calls + logs))
            extra = await asyncio.wait_for(handle(ping), timeout=1.0)
            self.assertTrue(extra.root.isError)
            self.assertEqual(extra.root.content[0].text, launch.TOOL_BUSY)
            extra_log = await asyncio.wait_for(handle(log), timeout=1.0)
            self.assertTrue(extra_log.root.isError)
            self.assertEqual(extra_log.root.content[0].text, launch.TOOL_BUSY)
        finally:
            release.set()
            done = await asyncio.wait_for(asyncio.gather(*calls, *logs), timeout=5.0)
        self.assertEqual([item.root.content[0].text for item in done], ["pong"] * 16 + ["log"] * 4)
        again = await asyncio.wait_for(handle(ping), timeout=1.0)
        self.assertFalse(again.root.isError)

    def test_prompt_and_resource_handlers_return_fixed_errors(self) -> None:
        """Prompt names and resource URIs never echo an unregistered caller-supplied Steam ID."""
        from mcp.server.fastmcp import FastMCP
        from mcp.types import GetPromptRequest, GetPromptRequestParams, ReadResourceRequest, ReadResourceRequestParams

        server = launch.masking_server(FastMCP, launch.home_pattern(self.home))("ge-mcp")
        requests = (
            (GetPromptRequest(params=GetPromptRequestParams(name=FAKE_STEAM_ID)), "This server serves no prompts"),
            (ReadResourceRequest(params=ReadResourceRequestParams(uri=f"file:///{FAKE_STEAM_ID}")),
             "This server serves no resources"),
        )
        for request, expected in requests:
            with self.subTest(method=request.method), self.assertRaisesRegex(ValueError, expected) as caught:
                handler = server._mcp_server.request_handlers[type(request)]
                asyncio.run(handler(request))
            self.assertEqual(str(caught.exception), expected)
            self.assertNotIn(FAKE_STEAM_ID, str(caught.exception))

    def _pinned_tools(self) -> tuple[dict, object]:
        """Load the allow-listed tools and the upstream bridge from the pinned checkout; skip without it."""
        if not (launch.CHECKOUT / "ge_mcp").is_dir():
            self.skipTest("requires the pinned ge-mcp checkout")
        pin = pinlib.load_pin(launch.HERE / "pin.json")
        with _editor_environment(GE_APPDATA=str(self.appdata)), launch.snapshot_imports(launch.CHECKOUT, pin):
            tools, _ = launch.load_tools(launch.ALLOW, self.home_re)
            return tools, launch.upstream_bridge(self.home_re)

    def test_pinned_mailbox_tool_classification(self) -> None:
        """At the pinned revision each registered tool except read_log can reference the bridge."""
        tools, original = self._pinned_tools()
        self.assertEqual(launch.mailbox_tools(tools, original), EXPECTED - {"read_log"})

    def _assert_masked_validation(self, plain, server, bad_since: str, want: str) -> None:
        """Assert pydantic shortens bad_since with '...' while server and wire return exact masked text."""
        from mcp.types import CallToolRequest, CallToolRequestParams

        with self.assertRaises(Exception) as raw_caught:
            asyncio.run(plain.call_tool("get_events", {"since": bad_since}))
        self.assertIsNotNone(raw_caught.exception.__cause__)
        self.assertIn("...", str(raw_caught.exception.__cause__))
        with self.assertRaises(RuntimeError) as caught:
            asyncio.run(server.call_tool("get_events", {"since": bad_since}))
        self.assertEqual(str(caught.exception), want)
        handler = server._mcp_server.request_handlers[CallToolRequest]
        req = CallToolRequest(params=CallToolRequestParams(name="get_events", arguments={"since": bad_since}))
        wire = asyncio.run(handler(req))
        self.assertTrue(wire.root.isError)
        self.assertEqual(wire.root.content[0].text, want)

    def test_fastmcp_async_adapter_and_masked_validation(self) -> None:
        """async_tools keeps the sync inputSchema while running async, and masking_server masks validation errors."""
        from mcp.server.fastmcp import FastMCP

        seen_threads: list[int] = []

        def get_events(limit: int = 50, since: int = 0):
            """Read editor events."""
            seen_threads.append(threading.get_ident())
            return f"events limit={limit} since={since}"

        plain = FastMCP("plain")
        plain.tool(name="get_events")(get_events)
        home_re = launch.home_pattern(self.home)
        server = launch.masking_server(FastMCP, home_re)("ge-mcp")
        want_err = "bullshift launcher tool get_events: ToolError"
        bad_sinces = (
            f"{self.home}/secret/{FAKE_STEAM_ID}",
            f"{self.home}/x/{FAKE_STEAM_ID}/" + "y" * 30,
            f"{'p' * 14}/{FAKE_STEAM_ID}/" + "y" * 30,
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=launch.TOOL_WORKERS) as executor:
            adapted = launch.async_tools({"get_events": get_events}, executor)
            server.tool(name="get_events")(adapted["get_events"])
            plain_tool = plain._tool_manager.get_tool("get_events")
            async_tool = server._tool_manager.get_tool("get_events")
            self.assertIsNotNone(plain_tool)
            self.assertIsNotNone(async_tool)
            self.assertFalse(plain_tool.is_async)
            self.assertTrue(async_tool.is_async)
            plain_schema = asyncio.run(plain.list_tools())[0].inputSchema
            async_schema = asyncio.run(server.list_tools())[0].inputSchema
            self.assertEqual(async_schema, plain_schema)
            ok_blocks = asyncio.run(server.call_tool("get_events", {"limit": 5, "since": 2}))
            self.assertEqual(ok_blocks[0].text, "events limit={limit} since={since}".format(limit=5, since=2))
            self.assertNotEqual(seen_threads, [threading.get_ident()])
            for bad_since in bad_sinces:
                with self.subTest(bad_since=bad_since):
                    self._assert_masked_validation(plain, server, bad_since, want_err)

    def test_fastmcp_raw_limit_and_step_before_pydantic_coercion(self) -> None:
        """Validate raw limits and refuse recursive tools through the registered SDK handler."""
        from mcp.server.fastmcp import FastMCP
        from mcp.types import CallToolRequest, CallToolRequestParams, ToolAnnotations

        tools, _ = self.load()
        seen_events: list[tuple[type, object]] = []

        def fake_events(limit: int = 50, since: int = 0, clear: bool = False) -> str:
            """Record the exact runtime type and value of limit reaching upstream."""
            seen_events.append((type(limit), limit))
            return f"events limit={limit} since={since} clear={clear}"

        patched = {**tools, "get_events": fake_events}
        built = launch.build(patched, self.prefix, self.home, self.root,
                             shot_lock=self.shot_lock, home_re=self.home_re)
        server = launch.masking_server(FastMCP, launch.home_pattern(self.home))("ge-mcp")
        hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
        with concurrent.futures.ThreadPoolExecutor(max_workers=launch.TOOL_WORKERS) as executor:
            log_hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=False)
            launch.register(server, launch.async_tools(built, executor), hints, log_hints)
            schemas = {item.name: item.inputSchema for item in asyncio.run(server.list_tools())}
            self.assertEqual(schemas["get_events"]["properties"]["limit"]["type"], "integer")
            self.assertTrue(RECURSIVE.isdisjoint(schemas))
            handler = server._mcp_server.request_handlers[CallToolRequest]

            def call(name: str, arguments: dict) -> tuple[bool, str]:
                """Invoke the registered MCP CallToolRequest handler and return (isError, text)."""
                req = CallToolRequest(params=CallToolRequestParams(name=name, arguments=arguments))
                res = asyncio.run(handler(req)).root
                return (bool(res.isError), res.content[0].text)

            for bad_limit in (True, "5", -1):
                with self.subTest(bad_limit=bad_limit):
                    self.assertEqual(call("get_events", {"limit": bad_limit}), (False, launch.EVENTS_LIMIT_ERR))
            self.assertEqual(seen_events, [])
            for ok_limit in (0, 3):
                with self.subTest(ok_limit=ok_limit):
                    is_err, text = call("get_events", {"limit": ok_limit})
                    self.assertEqual((is_err, text), (False, f"events limit={ok_limit} since=0 clear=False"))
            self.assertEqual(seen_events, [(int, 0), (int, 3)])
            for name in sorted(RECURSIVE):
                with self.subTest(tool=name):
                    self.assertEqual(call(name, {}), (True, "bullshift launcher: unknown tool"))
            for step in (0.25, 0.5, 2):
                self.assertEqual(call("terrain_stats", {"spline": "road1", "step": step}),
                                 (True, "bullshift launcher: unknown tool"))


class RealPin(unittest.TestCase):
    """The committed pin parses; the real checkout, when present, matches it (hashing only)."""

    def test_real_pin(self) -> None:
        """The committed pin lists files with its licence; the real checkout matches it."""
        pin = pinlib.load_pin(ROOT / "tools" / "ge_mcp" / "pin.json")
        self.assertGreater(len(pin["files"]), 0)
        self.assertIn(pin["license"]["file"], pin["files"])
        self.assertEqual(json.loads((ROOT / "tools" / "ge_mcp" / "pin.json").read_text(encoding="utf-8")), pin)
        checkout = ROOT / ".cache" / "ge-mcp" / "src"
        if not checkout.is_dir():
            self.skipTest("no upstream checkout at .cache/ge-mcp/src (run tools/ge_mcp/fetch.py fetch)")
        pinlib.verify_tree(checkout, pin)


if __name__ == "__main__":
    unittest.main()

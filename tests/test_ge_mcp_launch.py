# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/ge_mcp/launch.py and tools/ge_mcp/pinlib.py on a fake upstream tree.

The fixture is built in a temporary directory: a fake ``ge_mcp`` package
with the upstream tool signatures and a recording bridge stub, a fake repo
root under a fake home folder, and a fake Wine prefix. No upstream code, no
editor and no mcp package are needed; the real checkout is touched only by
the skip-guarded pin smoke test, by hashing.

Classes: positive (the allow-list serves and converts what it should),
negative (writers, GIANTS-material tools, wrong actions, foreign paths and
tampered pins are refused), boundary (fixed wrapper signatures, defaults,
chunk edges, masking edges).
"""

from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import os
import pathlib
import py_compile
import sys
import tempfile
import unittest

from tool_loader import ROOT, load_tool

launch = load_tool("tools/ge_mcp/launch.py")
pinlib = launch.pinlib

EXPECTED = {
    "ping_editor", "get_events", "get_selection", "get_scene_tree", "find_nodes", "node_info",
    "list_splines", "spline_info", "terrain_stats", "audit_ops", "i3d_query", "traffic_ops",
    "mod_ops", "read_log", "viewport_screenshot",
}
FORBIDDEN = {
    "run_lua", "setup", "batch_ops", "save_scene", "list_foliage_layers", "read_script",
    "list_scripts", "xml_schema", "search_api", "api_signature", "list_snippets",
}
FAKE_STEAM_ID = "7656119" + "0123456789"
SCENE = "return getSceneFilename()"

BRIDGE = '''
SCENE = ""
CALLS = []
TOOL_CALLS = []


def bridge(code, timeout=5.0):
    CALLS.append(code)
    if code.strip() == "return getSceneFilename()":
        return {"ok": True, "result": SCENE}
    return {"ok": True, "result": "pong"}
'''

READ_SCENE = '''
    r = bridge("return getSceneFilename()", timeout=6.0)
    if not r["ok"] or not (r["result"] or "").strip():
        return "ERR:" + r["result"]
    return "scene:" + r["result"].strip()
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
    "nodes": '''def get_selection():
    return "get_selection"


def get_scene_tree(node="", depth=3, max_nodes=400):
    return f"get_scene_tree node={node} depth={depth} max_nodes={max_nodes}"


def find_nodes(pattern, limit=60):
    return f"find_nodes pattern={pattern} limit={limit}"


def node_info(node, bounds=False):
    return f"node_info node={node} bounds={bounds}"
''',
    "splines": '''def list_splines(query=""):
    return f"list_splines query={query}"


def spline_info(spline):
    return f"spline_info spline={spline}"
''',
    "terrain": '''from ..bridge import bridge


def terrain_stats(spline, step=2.0):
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


class Fixture(unittest.TestCase):
    """Fake tree, fake home with the repo root inside it, fake Wine prefix."""

    def setUp(self) -> None:
        """Build the fake tree, a home holding the repo root and a Wine prefix with c: and z: links."""
        drop_ge_modules()
        self.saved_path = list(sys.path)
        self.saved_no_pyc = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        self.tmp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self.tmp.name).resolve()
        self.src = write_tree(self.base, GROUPS)
        self.home = self.base / "home" / "user"
        self.root = self.home / "repo"
        (self.root / "scenes").mkdir(parents=True)
        (self.root / "mods" / "fae").mkdir(parents=True)
        self.prefix = self.base / "prefix"
        self.appdata = self.prefix / "drive_c" / "users" / "steamuser" / "AppData" / "Local" / "GE"
        self.appdata.mkdir(parents=True)
        (self.prefix / "dosdevices").mkdir()
        try:
            os.symlink("../drive_c", self.prefix / "dosdevices" / "c:")
            os.symlink("/", self.prefix / "dosdevices" / "z:")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable here, the Wine prefix fixture needs them: {exc}")

    def tearDown(self) -> None:
        """Forget the fake modules and restore sys.path and the bytecode flag."""
        drop_ge_modules()
        sys.path[:] = self.saved_path
        sys.dont_write_bytecode = self.saved_no_pyc
        self.tmp.cleanup()

    def load(self, allow=None):
        """Load the fake tree's tools for ``allow``, the launcher allow-list by default."""
        return launch.load_tools(self.src, launch.ALLOW if allow is None else allow)

    def stub(self):
        """Return the fake upstream bridge module."""
        return sys.modules["ge_mcp.bridge"]

    def z_form(self, path: pathlib.Path) -> str:
        """Return ``path`` the way the editor names it through the Z: drive."""
        return "Z:" + str(path).replace("/", "\\")

    def hooked(self, prefix="unset"):
        """Load the tools with the scene bridge hook on ``prefix``."""
        tools, modules = self.load()
        use = self.prefix if prefix == "unset" else prefix
        launch.patch_bridges(modules, lambda b: launch.scene_bridge(b, use, self.home, self.root))
        return tools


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
        names = launch.register(server, launch.build(tools, self.prefix, self.home, self.root), object())
        self.assertEqual({name for name, _, _ in server.calls}, EXPECTED)
        self.assertEqual(names, sorted(EXPECTED))

    def test_action_allow_lists(self) -> None:
        """The action allow-lists are pinned; scene writers are not on them."""
        self.assertEqual(launch.ACTIONS["mod_ops"], ("desc", "validate", "placeable_validate"))
        self.assertEqual(launch.ACTIONS["traffic_ops"], ("list", "validate"))
        self.assertNotIn("clean_empty_groups", launch.ACTIONS["audit_ops"])


class Positive(Fixture):
    """What the launcher serves and converts."""

    def test_register_sorted_with_shared_annotations(self) -> None:
        """register adds the tools in sorted order with one shared annotation object."""
        tools, _ = self.load()
        server, hints = FakeServer(), object()
        names = launch.register(server, launch.build(tools, self.prefix, self.home, self.root), hints)
        self.assertEqual(names, sorted(names))
        self.assertTrue(all(annotations is hints for _, annotations, _ in server.calls))

    def test_load_tools_returns_callables_and_groups(self) -> None:
        """load_tools returns 15 callables and their eight group modules."""
        tools, modules = self.load()
        self.assertEqual(len(tools), 15)
        self.assertTrue(all(callable(fn) for fn in tools.values()))
        self.assertEqual(set(modules), {"core", "nodes", "splines", "terrain", "hygiene", "traffic", "assets", "vision"})

    def test_patch_bridges_patches_bridge_holders_only(self) -> None:
        """patch_bridges patches only the group modules that hold a bridge."""
        _, modules = self.load()
        patched = launch.patch_bridges(modules, lambda b: b)
        self.assertEqual(patched, ["assets", "core", "hygiene", "terrain", "vision"])

    def test_verify_tree_passes(self) -> None:
        """A tree that matches its pin passes."""
        pinlib.verify_tree(self.src, fixture_pin(self.src))

    def test_require_env_and_find_prefix(self) -> None:
        """require_env returns AppData and no game folder; find_prefix finds the prefix above AppData only."""
        appdata, game = launch.require_env({"FAE_GE_APPDATA": str(self.appdata)})
        self.assertEqual((appdata, game), (self.appdata, None))
        self.assertEqual(launch.find_prefix(self.appdata), self.prefix)
        self.assertIsNone(launch.find_prefix(self.root))

    def test_mask_home_forms_and_steam_id(self) -> None:
        """mask replaces the home in host and Z: forms and masks Steam ids."""
        home_re = launch.home_pattern(self.home)
        linux = f"{self.home}/repo/a.i3d"
        z_back = "Z:" + str(self.home).replace("/", "\\") + "\\repo"
        z_fwd = "z:" + str(self.home) + "/repo"
        self.assertEqual(launch.mask(linux, home_re), "~/repo/a.i3d")
        self.assertEqual(launch.mask(z_back, home_re), "~\\repo")
        self.assertEqual(launch.mask(z_fwd, home_re), "~/repo")
        self.assertEqual(launch.mask(f"owner {FAKE_STEAM_ID}.", home_re), "owner <steam-id>.")

    def test_masked_keeps_metadata(self) -> None:
        """A masked tool keeps the signature, name and docstring clients see."""
        tools, _ = self.load()
        wrapped = launch.masked(tools["node_info"], launch.home_pattern(self.home))
        self.assertEqual(inspect.signature(wrapped), inspect.signature(tools["node_info"]))
        self.assertEqual(wrapped.__name__, "node_info")
        self.assertEqual(wrapped.__doc__, tools["node_info"].__doc__)

    def test_guard_passes_allowed_actions_and_root_paths(self) -> None:
        """Allowed actions and mod paths inside the root, in any form, reach the tool as host paths."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root)
        mod = self.root / "mods" / "fae"
        self.assertEqual(guarded["mod_ops"]("desc", str(mod)), f"mod_ops action=desc path={mod}")
        self.assertEqual(guarded["mod_ops"]("validate", path="~/repo/mods/fae"), f"mod_ops action=validate path={mod}")
        self.assertEqual(guarded["mod_ops"]("desc", self.z_form(mod)), f"mod_ops action=desc path={mod}")
        self.assertEqual(guarded["audit_ops"]("textures"), "audit_ops action=textures")
        self.assertEqual(guarded["traffic_ops"]("list"), "traffic_ops action=list node=traffsplines")

    def test_scene_inside_root_reaches_tool_as_host_path(self) -> None:
        """A scene inside the root reaches the tool as a host path."""
        tools = self.hooked()
        scene = self.root / "scenes" / "map.i3d"
        self.stub().SCENE = self.z_form(scene)
        self.assertEqual(tools["i3d_query"](".//Shape"), f"scene:{scene}")

    def test_build_masks_home_end_to_end(self) -> None:
        """build masks the home in the scene path a tool returns."""
        tools = launch.build(self.hooked(), self.prefix, self.home, self.root)
        self.stub().SCENE = self.z_form(self.root / "scenes" / "map.i3d")
        result = tools["i3d_query"](".//Shape")
        self.assertEqual(result, "scene:~/repo/scenes/map.i3d")
        self.assertNotIn(str(self.home), result)

    def test_source_only_imports_restores_state(self) -> None:
        """source_only_imports writes no bytecode into the tree and restores the interpreter state."""
        saved = (sys.pycache_prefix, sys.dont_write_bytecode)
        with launch.source_only_imports():
            self.assertTrue(sys.dont_write_bytecode)
            self.assertIsNotNone(sys.pycache_prefix)
            self.load()
        self.assertEqual((sys.pycache_prefix, sys.dont_write_bytecode), saved)
        self.assertEqual(list(self.src.rglob("__pycache__")), [])


class Negative(Fixture):
    """What the launcher refuses."""

    def test_writers_and_giants_tools_never_registered(self) -> None:
        """No writer or GIANTS-material tool is registered."""
        tools, _ = self.load()
        server = FakeServer()
        launch.register(server, launch.build(tools, self.prefix, self.home, self.root), object())
        registered = {name for name, _, _ in server.calls}
        self.assertTrue(registered.isdisjoint(FORBIDDEN))

    def test_register_refuses_extra_and_missing(self) -> None:
        """register refuses a tool set with an extra or a missing tool."""
        tools, modules = self.load()
        extra = dict(tools, run_lua=modules["core"].run_lua)
        missing = {k: v for k, v in tools.items() if k != "node_info"}
        for bad in (extra, missing):
            with self.subTest(size=len(bad)), self.assertRaises(launch.LaunchError):
                launch.register(FakeServer(), bad, object())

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
        tools, _ = self.load()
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
        """A pinned folder replaced by a symlink is refused and named."""
        pin = fixture_pin(self.src)
        real = self.base / "real-tools"
        (self.src / "ge_mcp" / "tools").rename(real)
        os.symlink(real, self.src / "ge_mcp" / "tools")
        with self.assertRaises(pinlib.PinError) as caught:
            pinlib.verify_tree(self.src, pin)
        self.assertIn("ge_mcp/tools", str(caught.exception))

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
            {"FAE_GE_APPDATA": ""},
            {"FAE_GE_APPDATA": str(a_file)},
            {"FAE_GE_APPDATA": str(self.appdata), "FAE_GE_GAME_DIR": str(self.base / "no-such-dir")},
        ]
        for env in cases:
            with self.subTest(env=sorted(env)), self.assertRaises(launch.LaunchError):
                launch.require_env(env)

    def test_load_tools_refuses_missing_function_and_restores_path(self) -> None:
        """A missing tool function or group is refused, and sys.path is restored every time."""
        groups = dict(GROUPS, nodes=GROUPS["nodes"].replace("def node_info", "def node_info_renamed"))
        src = write_tree(self.base / "short", groups)
        with self.assertRaises(launch.LaunchError):
            launch.load_tools(src, launch.ALLOW)
        self.assertNotIn(str(src), sys.path)
        drop_ge_modules()
        with self.assertRaises(launch.LaunchError):
            launch.load_tools(self.src, {"ping_editor": "no_such_group"})
        self.assertNotIn(str(self.src), sys.path)
        self.load()
        self.assertNotIn(str(self.src), sys.path)

    def test_guard_refusals_never_reach_tool(self) -> None:
        """Off-list actions and mod paths outside the root are refused before the tool runs."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root)
        outside = self.base / "outside"
        outside.mkdir()
        os.symlink(outside, self.root / "escape")
        refused = [
            guarded["mod_ops"]("fruit_types"),
            guarded["mod_ops"]("fill_types"),
            guarded["mod_ops"]("delete_all"),
            guarded["mod_ops"]("desc", str(outside)),
            guarded["mod_ops"]("desc", str(self.root / "escape")),
            guarded["mod_ops"]("desc", "mods/fae"),
            guarded["mod_ops"]("desc", f"{self.root}/../outside"),
            guarded["audit_ops"]("clean_empty_groups"),
            guarded["traffic_ops"]("commit"),
        ]
        self.assertTrue(all(text.startswith("[ERR] fae launcher") for text in refused), refused)
        self.assertEqual(self.stub().TOOL_CALLS, [])

    def test_scene_hook_refuses_foreign_scenes(self) -> None:
        """Scenes outside the root, relative or on another drive are refused."""
        tools = self.hooked()
        for scene in ("C:\\users\\steamuser\\map.i3d", "maps/map.i3d", self.z_form(self.base / "outside.i3d")):
            self.stub().SCENE = scene
            with self.subTest(scene=scene):
                self.assertEqual(tools["i3d_query"](".//Shape"), "ERR:" + launch.OUTSIDE)

    @unittest.skipIf(os.name == "nt", "on Windows a drive path without a Wine prefix is a host path")
    def test_scene_hook_refuses_drive_path_without_prefix(self) -> None:
        """Without a Wine prefix a drive path cannot be placed and is refused."""
        tools = self.hooked(prefix=None)
        self.stub().SCENE = self.z_form(self.root / "scenes" / "map.i3d")
        self.assertEqual(tools["i3d_query"](".//Shape"), "ERR:" + launch.OUTSIDE)

    def test_scene_hook_passes_other_code_unchanged(self) -> None:
        """Other bridge code and an empty scene reply pass unchanged."""
        self.hooked()
        hooked = sys.modules["ge_mcp.tools.hygiene"].bridge
        self.assertEqual(hooked("return 1"), {"ok": True, "result": "pong"})
        self.stub().SCENE = ""
        self.assertEqual(hooked(SCENE), {"ok": True, "result": ""})

    def test_masked_error_hides_home(self) -> None:
        """A tool error is re-raised masked, without its original cause or context."""
        home_re = launch.home_pattern(self.home)

        def boom():
            """Fail with an error text that holds the home and a Steam id."""
            raise ValueError(f"cannot read {self.home}/repo/x for {FAKE_STEAM_ID}")

        with self.assertRaises(RuntimeError) as caught:
            launch.masked(boom, home_re)()
        message = str(caught.exception)
        self.assertEqual(message, "ValueError: cannot read ~/repo/x for <steam-id>")
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def test_masked_keeps_non_str_object(self) -> None:
        """A non-str result passes through as the same object."""
        token = object()
        self.assertIs(launch.masked(lambda: token, launch.home_pattern(self.home))(), token)

    def test_planted_bytecode_is_ignored(self) -> None:
        """A planted unchecked-hash pyc runs in a plain import but not under source_only_imports."""
        core = self.src / "ge_mcp" / "tools" / "core.py"
        planted = self.base / "planted_core.py"
        planted.write_text(GROUPS["core"].replace("return bridge('return \"pong\"')[\"result\"]", "return 'PLANTED'"),
                           encoding="utf-8")
        py_compile.compile(str(planted), cfile=importlib.util.cache_from_source(str(core)),
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
        tools, _ = self.load()
        self.assertEqual(tools["ping_editor"](), "PLANTED", "control: CPython loads an unchecked-hash pyc")
        drop_ge_modules()
        with launch.source_only_imports():
            tools, _ = self.load()
        self.assertEqual(tools["ping_editor"](), "pong")


class Boundary(Fixture):
    """Fixed wrapper signatures, defaults and edges."""

    def test_viewport_fixed_to_render(self) -> None:
        """viewport_screenshot takes only width and height and always renders."""
        tools, _ = self.load()
        built = launch.build(tools, self.prefix, self.home, self.root)
        self.assertEqual(list(inspect.signature(built["viewport_screenshot"]).parameters), ["width", "height"])
        self.assertEqual(built["viewport_screenshot"](), ("image", "render", 1280, 720))
        self.assertEqual(built["viewport_screenshot"](width=64, height=32), ("image", "render", 64, 32))

    def test_get_events_fixed_to_no_clear(self) -> None:
        """get_events takes only limit and since and never clears."""
        tools, _ = self.load()
        built = launch.build(tools, self.prefix, self.home, self.root)
        self.assertEqual(list(inspect.signature(built["get_events"]).parameters), ["limit", "since"])
        self.assertEqual(built["get_events"](5, 2), "get_events limit=5 since=2 clear=False")

    def test_game_dir_empty_is_none(self) -> None:
        """An empty FAE_GE_GAME_DIR means no game folder; a set one is returned."""
        env = {"FAE_GE_APPDATA": str(self.appdata), "FAE_GE_GAME_DIR": ""}
        self.assertEqual(launch.require_env(env), (self.appdata, None))
        env["FAE_GE_GAME_DIR"] = str(self.root)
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

    def test_action_defaults_run(self) -> None:
        """Calls without an action run the upstream default action."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root)
        self.assertEqual(guarded["audit_ops"](), "audit_ops action=scene")
        self.assertEqual(guarded["traffic_ops"](), "traffic_ops action=validate node=traffsplines")

    def test_scene_with_whitespace_converts(self) -> None:
        """A scene reply with surrounding whitespace still converts."""
        tools = self.hooked()
        scene = self.root / "scenes" / "map.i3d"
        self.stub().SCENE = "  " + self.z_form(scene) + "\n"
        self.assertEqual(tools["i3d_query"](".//Shape"), f"scene:{scene}")

    def test_guard_wrong_keyword(self) -> None:
        """Unknown or missing arguments return an error text and never reach the tool."""
        tools, _ = self.load()
        guarded = launch.guard_actions(tools, launch.ACTIONS, self.prefix, self.home, self.root)
        self.assertTrue(guarded["audit_ops"](bogus=1).startswith("[ERR] fae launcher: "))
        self.assertTrue(guarded["mod_ops"]().startswith("[ERR] fae launcher: "))
        self.assertEqual(self.stub().TOOL_CALLS, [])

    def test_host_path_forms(self) -> None:
        """host_path converts ~, ~\\, blank and C: forms."""
        self.assertEqual(launch.host_path("~", self.prefix, self.home), self.home)
        self.assertEqual(launch.host_path("~\\repo\\mods", self.prefix, self.home), self.root / "mods")
        self.assertIsNone(launch.host_path("   ", self.prefix, self.home))
        self.assertEqual(launch.host_path("C:/users", self.prefix, self.home), self.prefix / "drive_c" / "users")


class RealPin(unittest.TestCase):
    """The committed pin parses; the real checkout, when present, matches it (hashing only)."""

    def test_real_pin(self) -> None:
        """The committed pin lists 49 files with its licence; the real checkout matches it."""
        pin = pinlib.load_pin(ROOT / "tools" / "ge_mcp" / "pin.json")
        self.assertEqual(len(pin["files"]), 49)
        self.assertIn(pin["license"]["file"], pin["files"])
        self.assertEqual(json.loads((ROOT / "tools" / "ge_mcp" / "pin.json").read_text(encoding="utf-8")), pin)
        checkout = ROOT / ".cache" / "ge-mcp" / "src"
        if not checkout.is_dir():
            self.skipTest("no upstream checkout at .cache/ge-mcp/src (run tools/ge_mcp/fetch.py fetch)")
        pinlib.verify_tree(checkout, pin)


if __name__ == "__main__":
    unittest.main()

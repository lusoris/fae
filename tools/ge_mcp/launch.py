# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Serve the pinned GIANTS Editor MCP server (ge-mcp) read-only over stdio.

The upstream server's mailbox runs any Lua the client sends, so the only
read-only boundary is the tool set this launcher registers:

- 7 inspection tools (``ALLOW``); writers, ``run_lua``, every tool that
  serves GIANTS material (scripts, schemas, API text, foliage layers) and
  every tool whose pinned Lua reaches a recursive scene helper are never
  registered;
- an action allow-list for the one action-routed tool, ``mod_ops``
  (``ACTIONS``), and a checkout-root guard on its one path argument;
- ownership checks that verify scene files inside this checkout and bracket
  live scene reads with matching scene queries under one mailbox lock;
- a cross-process lock (``mcp_mailbox.fae.lock`` in the editor AppData
  folder) around every bridge call, so two launchers never overwrite each
  other's request in the one shared mailbox;
- ``viewport_screenshot`` fixed to render mode (with its target path mapped to
  a Wine drive path under Proton) and ``get_events`` fixed to
  ``clear=False``;
- editor events and log lines scoped to a verified scene checkpoint;
- synchronous tools dispatched on at most ``TOOL_WORKERS`` worker threads so
  the asyncio loop stays responsive while a bridge call waits, and editor
  lock and reply polls interrupted when stdio closes;
- every text result, validation error, tool error and JSON report masked:
  home folder -> ``~``, Steam ids -> ``<steam-id>``.

Before import, the git-ignored checkout under ``.cache/ge-mcp/src`` must
match ``tools/ge_mcp/pin.json`` byte for byte, and upstream modules load
from source only (no ``__pycache__`` bytecode read or written). Each helper
injection uses the verified startup snapshot. See
``tools/ge_mcp/README.md`` and ``docs/adr/0001-giants-editor-mcp.md``.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import ctypes
import errno
import functools
import hashlib
import importlib
import importlib.abc
import importlib.util
import inspect
import logging
import math
import os
import re
import stat
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence, Set
from pathlib import Path, PurePath, PureWindowsPath
from types import FunctionType, ModuleType, SimpleNamespace
from typing import BinaryIO, Literal, TypeVar, get_args

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
CHECKOUT = ROOT / ".cache" / "ge-mcp" / "src"

ALLOW: dict[str, str] = {
    "ping_editor": "core",
    "get_events": "core",
    "get_selection": "nodes",
    "i3d_query": "hygiene",
    "mod_ops": "assets",
    "read_log": "vision",
    "viewport_screenshot": "vision",
}

ModAction = Literal["desc", "validate", "placeable_validate"]
ACTIONS: dict[str, tuple[str, ...]] = {"mod_ops": get_args(ModAction)}

MAX_LEAVES = 100
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_ALWAYS = 4
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
DRIVE_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
SCENE_CODE = "return getSceneFilename()"
HELPERS_REL = "lua/ge_mcp_helpers.lua"
LIVE_SCENE_TOOLS = frozenset({"get_selection", "viewport_screenshot"})
HELPER_MARKER = "__faePinnedSha256"
SYNC_LOCK = "venv-sync.fae.lock"
SYNC_WAIT_S = 2.0
SYNC_RECEIPT = "requirements.sha256"
MAX_REQUIREMENTS_BYTES = 1024 * 1024
# SteamID64 is universe << 56 | type << 52 | instance << 32 | account ID.
# Public universe, individual type and desktop instance are each 1. The account ID is 32 bits.
STEAM_ID64_MIN = 0x0110000100000000
STEAM_ID64_MAX = STEAM_ID64_MIN + 0xFFFFFFFF
STEAM_ID64 = re.compile(r"(?<!\d)76561(?:19|20)\d{10}(?!\d)")
STEAM_ID = re.compile(STEAM_ID64.pattern + r"|(?<![A-Za-z0-9])STEAM_[0-5]:[01]:\d+(?!\d)|\[U:1:\d+\]")
# A bare 32-bit Steam account id cannot be told from other numbers; as the 1-10
# digit folder name after a Steam userdata component (/, \ or JSON-escaped \\)
# it is identifiable, so mask replaces the digits and keeps userdata + separator.
STEAM_USERDATA = re.compile(r"(?<![A-Za-z0-9_])(userdata[\\/]+)\d{1,10}(?![0-9])", re.IGNORECASE)
DRIVE = re.compile(r"([A-Za-z]):[\\/]([^\r\n]*)")
HOME_START = re.compile(r"(?=((?:(?<![A-Za-z0-9_])[A-Za-z]:)?(?:\\\\|[\\/])))")
HOME_POSIX_SEPARATOR = re.compile(r"/+")
HOME_WINDOWS_SEPARATOR = re.compile(r"[\\/]+")
HOME_WINE_SEPARATOR = re.compile(r"\\+")
HOME_CONTINUATION = re.compile(r"[\w\u0300-\u036f]")
HOME_ALLOWED_COMPONENT = re.compile(r"[A-Za-z0-9._ -]+\Z")
HOME_RESOLVE_TIMEOUT = 5
OUTSIDE = "fae launcher: the open scene is outside the fae checkout; only fae-owned scenes are served"
SCENE_UNVERIFIED = "[ERR] fae launcher: open scene could not be verified before and after the read"
MOD_PATH_ERR = "[ERR] fae launcher: mod_ops reads fae-owned files inside the checkout only"
MOD_DESC_ACTIONS = ("desc", "validate")
RENDER_NOTE = "\n\n(fae launcher: mode is always render; window capture is not served.)"
EVENTS_NOTE = "\n\n(fae launcher: clear is always False; the editor event buffer is never wiped.)"
EVENTS_LIMIT_ERR = "[ERR] fae launcher: get_events limit must be an integer of 0 or more"
LOG_NOTE = "\n\n(fae launcher: mode='new' runs under a process-local lock across worker threads.)"
HISTORY_UNAVAILABLE = "[ERR] fae launcher: editor history withheld until a fae scene session is verified"
HISTORY_TIMEOUT = 6.0
LOG_BUSY_S = 0.25
HISTORY_LOG = "editor_log.txt"
HISTORY_LOG_MAX = 8 * 1024 * 1024
HISTORY_EVENT_WINDOW = 300
SCENE_OPEN_RECORD = b"[fae] scene opened, arming the GE-MCP poller:"
LOG_ERRORS = re.compile(r"error|warning|exception|failed|callstack", re.IGNORECASE)
# These objects are recreated by the pinned poller on each successful arm.
HISTORY_CODE = (
    "if type(geMcpUpdate) ~= 'function' or type(__geMcpEventHandles) ~= 'table' "
    "or not __geMcpEventsArmed then return '' end "
    "local events = __geMcpEvents or {} local opened = 0 "
    f"for i=#events,math.max(1,#events-{HISTORY_EVENT_WINDOW - 1}),-1 do "
    "if events[i].kind == 'FILE_OPEN' then opened = events[i].seq break end end "
    "return tostring(geMcpUpdate)..'\\n'..tostring(__geMcpEventHandles)..':'..tostring(opened)..'\\n'.."
    "tostring(__geMcpSeq or 0)..'\\n'..(getSceneFilename() or '')"
)
# The editor publishes its response before it deletes the request. Under the
# mailbox lock, wait up to 10 s for the previous request to disappear before
# writing, or return an error. This also covers a bridge timeout while Lua
# still runs and a killed launcher's stale request, which the poller clears
# at startup. The lock wait exceeds the upstream default deadline (120 s)
# plus the consumption wait.
MAILBOX_LOCK = "mcp_mailbox.fae.lock"
MAILBOX_REQUEST = "mcp_request.xml"
MAILBOX_TEMP = "mcp_request.tmp"
MAILBOX_WAIT_S = 150.0
MAILBOX_CONSUME_S = 10.0
LOCK_POLL_S = 0.05
MAILBOX_BUSY = "[ERR] fae launcher: editor mailbox busy: "
MAILBOX_UNCONSUMED = "[ERR] fae launcher: previous editor request was not consumed within the wait: "
MAILBOX_LOCK_ERR = "[ERR] fae launcher: cannot take the editor mailbox lock: "
MAILBOX_ENTRY_ERR = "[ERR] fae launcher: editor mailbox entry is not a regular file or is unreadable: "

# Upstream viewport_screenshot removes, requests and reads one fixed image
# file; only the request goes through the mailbox lock. This second lock
# spans the whole call. It is its own file because the call's editor request
# takes the mailbox lock.
SHOT_FILE = "mcp_shot.png"
SHOT_LOCK = "mcp_screenshot.fae.lock"
SHOT_BUSY = "[ERR] fae launcher: screenshot busy: "
SHOT_LOCK_ERR = "[ERR] fae launcher: cannot take the screenshot lock: "
SHOT_WINE_ERR = "[ERR] fae launcher: the screenshot target has no Wine drive path"
SHOT_PREFIX_ERR = (
    "[ERR] fae launcher: no Wine prefix found above FAE_GE_APPDATA; "
    "set it to the AppData path under the prefix's drive_c, not a link to it from outside"
)
# HISS-06 scalar upper bound on the worker pool running synchronous tools off the event loop.
TOOL_WORKERS = 4
TOOL_CALL_CAP = 16
LOG_CALL_CAP = 4
TOOL_BUSY = "fae launcher: tool admission is busy; retry after an outstanding call completes"
TOOL_WAIT_S = 3600.0
MAX_ERROR_PARTS = 32
SHUTDOWN_WAIT_S = 5.0  # Best-effort shutdown target, including the flush.
SHUTDOWN_FLUSH_S = 0.25  # Time reserved in the target for a best-effort flush.
MAX_STDIN_FRAMES = 2**31 - 1
MAX_STDIN_FRAME_BYTES = 1024 * 1024
MAX_PENDING_STDIN = 32
MAX_BRIDGE_FUNCTIONS = 128
# HISS-02 scalar upper bound on exception-chain links walked in _validation_text.
MAX_CAUSES = 8
VALIDATION_WITHHELD = "validation failed; details withheld"
VENV_REQUIRED = "ge-mcp launcher must run inside the cache venv; use the interpreter under .cache/ge-mcp/venv"


class Shutdown:
    """Interrupt lock and reply polling when the stdio transport closes."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Create a stop signal shared by the server and its workers."""
        self.event = threading.Event()
        self.finished = threading.Event()
        self.workers_finished = threading.Event()
        self.state_lock = threading.Lock()
        self.exit_requested = False
        self.clock = clock
        self.deadline: float | None = None

    def check(self) -> None:
        """Refuse to start another request after shutdown."""
        if self.event.is_set():
            raise LaunchError("editor request interrupted by launcher shutdown")

    def sleep(self, seconds: float) -> None:
        """Wake a polling worker immediately when shutdown is signalled."""
        self.event.wait(seconds)
        self.check()

    def join(self, executor: concurrent.futures.ThreadPoolExecutor) -> None:
        """Signal active requests, cancel queued work and wait for the pool up to the flush target."""
        self.event.set()
        deadline = self.deadline if self.deadline is not None else self.clock() + SHUTDOWN_WAIT_S
        joiner = threading.Thread(target=self._join_workers, args=(executor,), daemon=True)
        joiner.start()
        joiner.join(max(0.0, deadline - SHUTDOWN_FLUSH_S - self.clock()))
        if joiner.is_alive():
            self._force_exit(deadline)

    def _join_workers(self, executor: concurrent.futures.ThreadPoolExecutor) -> None:
        """Publish completion from the joiner as soon as the worker pool shuts down."""
        executor.shutdown(wait=True, cancel_futures=True)
        self.publish_completion(self.workers_finished)

    def publish_completion(self, completed: threading.Event) -> None:
        """Publish a completion event while excluding the forced-exit decision."""
        with self.state_lock:
            completed.set()

    def watch_eof(self) -> None:
        """Arm a best-effort watchdog independently of the SDK writer."""
        deadline = self.clock() + SHUTDOWN_WAIT_S
        self.deadline = deadline
        threading.Thread(target=self._watch, args=(deadline,), daemon=True, name="ge-mcp-eof-watchdog").start()

    def _watch(self, deadline: float) -> None:
        """Allow normal shutdown until the time reserved for flushing."""
        if not self.finished.wait(max(0.0, deadline - SHUTDOWN_FLUSH_S - self.clock())):
            self._force_exit(deadline)

    def _force_exit(self, deadline: float) -> None:
        """Attempt a flush with the remaining time and exit if shutdown is still incomplete."""
        if self._completed() or self.exit_requested:
            return
        flusher = threading.Thread(target=self._flush, daemon=True)
        flusher.start()
        flusher.join(min(SHUTDOWN_FLUSH_S, max(0.0, deadline - self.clock())))
        with self.state_lock:
            if not self._completed() and not self.exit_requested:
                self.exit_requested = True
                os._exit(2)

    def _completed(self) -> bool:
        """Report whether either the server or its worker pool has completed shutdown."""
        return self.finished.is_set() or self.workers_finished.is_set()

    @staticmethod
    def _flush() -> None:
        """Report a stalled shutdown and attempt to flush both streams."""
        with contextlib.suppress(OSError, ValueError):
            print("ge-mcp launch: transport or workers still running at the watchdog flush target", file=sys.stderr)
            sys.stderr.flush()
        with contextlib.suppress(OSError, ValueError):
            sys.stdout.flush()


class StdinLines:
    """Pump UTF-8 frames independently of the SDK's input and output backpressure."""

    def __init__(self, fd: int, shutdown: Shutdown) -> None:
        """Start a daemon reader and bound the frames pending delivery to the SDK."""
        self.loop = asyncio.get_running_loop()
        self.lines: asyncio.Queue[str | None] = asyncio.Queue()
        self.slots = threading.BoundedSemaphore(MAX_PENDING_STDIN)
        threading.Thread(target=self._pump, args=(fd, shutdown), daemon=True, name="ge-mcp-stdin").start()

    def _pump(self, fd: int, shutdown: Shutdown) -> None:
        """Forward input until EOF or a transport limit, then start the watchdog."""
        diagnostic = None
        try:
            # A private descriptor lets a blocked daemon reader leave sys.stdin unlocked.
            with os.fdopen(os.dup(fd), "rb") as source:
                for _ in range(MAX_STDIN_FRAMES):
                    data = source.readline(MAX_STDIN_FRAME_BYTES + 1)
                    if not data or shutdown.finished.is_set():
                        return
                    if len(data) > MAX_STDIN_FRAME_BYTES or not self.slots.acquire(blocking=False):
                        diagnostic = "ge-mcp launch: stdio input frame or pending queue exceeds its limit"
                        return
                    self.loop.call_soon_threadsafe(self.lines.put_nowait, data.decode("utf-8", errors="replace"))
        except (OSError, ValueError, RuntimeError):
            diagnostic = "ge-mcp launch: stdio input closed unexpectedly"
        finally:
            if not shutdown.finished.is_set():
                shutdown.watch_eof()
                with contextlib.suppress(RuntimeError):
                    self.loop.call_soon_threadsafe(self.lines.put_nowait, None)
            if diagnostic is not None:
                logging.error(diagnostic)

    def __aiter__(self) -> StdinLines:
        """Supply the SDK with an asynchronous iterator over JSON-RPC lines."""
        return self

    async def __anext__(self) -> str:
        """Receive a queued frame, or close the SDK reader on EOF."""
        line = await self.lines.get()
        if line is None:
            raise StopAsyncIteration
        self.slots.release()
        return line


def _load_pinlib() -> ModuleType:
    """Load pinlib.py from this folder by path (tools/ge_mcp is not a package)."""
    spec = importlib.util.spec_from_file_location("ge_mcp_pinlib", HERE / "pinlib.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load pinlib.py next to launch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pinlib = _load_pinlib()


class LaunchError(pinlib.DiagnosticError):
    """The launcher refuses to start: environment, checkout or tool set is wrong."""


class LockBusy(pinlib.DiagnosticError):
    """Another process held the lock for the whole wait."""


def require_appdata(environ: Mapping[str, str]) -> Path:
    """Return the editor AppData folder from FAE_GE_APPDATA; refuse an unset or missing folder."""
    raw = environ.get("FAE_GE_APPDATA", "")
    if not raw:
        raise LaunchError("FAE_GE_APPDATA is unset or empty; set it to the editor's AppData folder")
    appdata = Path(raw)
    if not appdata.is_dir():
        raise LaunchError("FAE_GE_APPDATA is not an existing folder")
    return appdata


def require_env(environ: Mapping[str, str]) -> tuple[Path, Path | None]:
    """Return (editor AppData folder, game folder or None) from FAE_GE_* variables."""
    appdata = require_appdata(environ)
    game_raw = environ.get("FAE_GE_GAME_DIR", "")
    if not game_raw:
        return appdata, None
    game = Path(game_raw)
    if not game.is_dir():
        raise LaunchError("FAE_GE_GAME_DIR is not an existing folder")
    return appdata, game


def _import_group(group: str, home_re: HomePattern) -> ModuleType:
    """Import one upstream tool group module; wrap ImportError with context."""
    try:
        return importlib.import_module(f"ge_mcp.tools.{group}")
    except ImportError as exc:
        raise LaunchError(f"cannot import an allow-listed ge_mcp tool module: {pinlib.error_kind(exc)}") from exc


@contextlib.contextmanager
def snapshot_imports(checkout: Path, pin: dict) -> Iterator[None]:
    """Keep imports within the pinned ge_mcp namespace on verified source snapshots."""
    finder = SnapshotFinder(checkout, pin)
    if any(_upstream_module(name) for name in sys.modules):
        raise LaunchError("upstream ge_mcp modules were loaded before verification")
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)


def load_tools(allow: Mapping[str, str], home_re: HomePattern) -> tuple[dict[str, Callable], dict[str, ModuleType]]:
    """Import the allow-listed functions under the caller's verified import scope."""
    modules: dict[str, ModuleType] = {}
    tools: dict[str, Callable] = {}
    for name, group in sorted(allow.items()):
        if group not in modules:
            modules[group] = _import_group(group, home_re)
        fn = getattr(modules[group], name, None)
        if not callable(fn):
            raise LaunchError("an allow-listed ge_mcp tool is missing or not callable")
        tools[name] = fn
    return tools, modules


def upstream_bridge(home_re: HomePattern) -> Callable:
    """Return the upstream mailbox function under the caller's verified import scope."""
    try:
        module = importlib.import_module("ge_mcp.bridge")
    except ImportError as exc:
        raise LaunchError(f"cannot import ge_mcp.bridge: {pinlib.error_kind(exc)}") from exc
    fn = getattr(module, "bridge", None)
    if not callable(fn):
        raise LaunchError("ge_mcp.bridge.bridge is missing or not callable")
    return fn


def _open_regular(path: Path) -> BinaryIO:
    """Open a regular file in binary mode without blocking on a FIFO."""
    return pinlib.open_regular(path)


def _pinned_bytes(checkout: Path, pin: dict, rel: str, kind: str) -> bytes:
    """Read bounded bytes from one regular file and check their size and digest."""
    record = pin["files"].get(rel)
    if not isinstance(record, dict) or type(record.get("size")) is not int or record["size"] < 0:
        raise LaunchError(f"{rel}: missing or invalid pin")
    try:
        with _open_regular(checkout / rel) as handle:
            data = handle.read(record["size"] + 1)
    except OSError as exc:
        raise LaunchError(f"{rel}: cannot read pinned {kind}: {pinlib.error_kind(exc)}") from exc
    if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != str(record.get("sha256", "")).lower():
        raise LaunchError(f"{rel}: {kind} changed during verification")
    return data


def helper_snapshot(checkout: Path, pin: dict) -> bytes:
    """Read the exact helper bytes that match the pin and retain them for injection."""
    data = _pinned_bytes(checkout, pin, HELPERS_REL, "helper")
    try:
        data.decode("utf-8")
    except UnicodeError as exc:
        raise LaunchError(f"{HELPERS_REL}: helper is not UTF-8") from exc
    return data


def _upstream_module(name: str) -> bool:
    """Identify imports for which the pin is the only allowed source."""
    return name == "ge_mcp" or name.startswith("ge_mcp.")


class SnapshotLoader(importlib.abc.SourceLoader):
    """Load one module from its verified bytes without a bytecode cache."""

    def __init__(self, filename: str, data: bytes) -> None:
        """Retain the source location for upstream resource paths and its bytes for import."""
        self.filename, self.data = filename, data

    def get_filename(self, fullname: str) -> str:
        """Return the original source path for the module."""
        return self.filename

    def get_data(self, path: str) -> bytes:
        """Serve the verified in-memory source for exactly its original path."""
        if path != self.filename:
            raise FileNotFoundError("source is outside the pinned module snapshot")
        return self.data


class SnapshotFinder(importlib.abc.MetaPathFinder):
    """Find only pinned Python files in the upstream ge_mcp namespace."""

    def __init__(self, checkout: Path, pin: dict) -> None:
        """Snapshot the pinned package, including dependencies imported by its initializers."""
        self.sources: dict[str, tuple[SnapshotLoader, bool]] = {}
        for rel in sorted(pin["files"]):
            if not rel.startswith("ge_mcp/") or not rel.endswith(".py"):
                continue
            package = rel.endswith("/__init__.py")
            source = rel.removesuffix("/__init__.py") if package else rel.removesuffix(".py")
            name = source.replace("/", ".")
            if name in self.sources:
                raise LaunchError(f"ambiguous pinned Python module from {rel}")
            data = _pinned_bytes(checkout, pin, rel, "Python source")
            self.sources[name] = (SnapshotLoader(str(checkout / rel), data), package)

    def find_spec(self, fullname, path=None, target=None):
        """Create a source spec; refuse any upstream import absent from the pin."""
        if not _upstream_module(fullname):
            return None
        if fullname not in self.sources:
            raise ModuleNotFoundError("requested ge_mcp module is not in the upstream snapshot", name=fullname)
        loader, package = self.sources[fullname]
        return importlib.util.spec_from_file_location(
            fullname, loader.filename, loader=loader, submodule_search_locations=[] if package else None
        )


def requirements_bytes(root: Path) -> bytes:
    """Read a bounded snapshot of the repository's hashed dependency lock."""
    try:
        with _open_regular(root / "tools" / "ge_mcp" / "requirements.txt") as handle:
            data = handle.read(MAX_REQUIREMENTS_BYTES + 1)
    except OSError as exc:
        raise LaunchError(f"cannot read ge-mcp requirements.txt: {pinlib.error_kind(exc)}") from exc
    if not 0 < len(data) <= MAX_REQUIREMENTS_BYTES:
        raise LaunchError("ge-mcp requirements.txt has an invalid size")
    return data


def requirements_receipt(data: bytes) -> bytes:
    """Render the receipt for the exact bytes passed to dependency sync."""
    return hashlib.sha256(data).hexdigest().encode("ascii") + b"\n"


def verify_requirements(root: Path, cache: Path) -> None:
    """Refuse an environment without a completed sync for the current lock."""
    expected = requirements_receipt(requirements_bytes(root))
    try:
        with _open_regular(cache / SYNC_RECEIPT) as handle:
            if handle.read(len(expected) + 1) == expected:
                return
    except OSError:
        pass
    raise LaunchError("ge-mcp venv has no matching sync receipt; run tools/ge_mcp/fetch.py")


def patch_helpers(data: bytes, bridge: Callable) -> None:
    """Replace version-only helper dispatch with a digest check and pinned injection."""
    helpers = sys.modules["ge_mcp.helpers"]
    digest = hashlib.sha256(data).hexdigest()
    guard = f'type(__geMcpS) == "table" and rawget(__geMcpS, "{HELPER_MARKER}") == "{digest}"'
    marker = f'return ({guard}) and "{digest}" or ""'
    inject = (
        f"local function loadPinnedHelpers()\n{data.decode('utf-8')}\nend\n"
        f'local report = loadPinnedHelpers()\nrawset(__geMcpS, "{HELPER_MARKER}", "{digest}")\nreturn report'
    )
    lua_args = helpers.lua_args

    def call_helper(fn, args, timeout=sys.modules["ge_mcp.bridge"].DEFAULT_TIMEOUT):
        """Check, inject if required, and call under the live scene's mailbox hold."""
        reply = bridge(marker, timeout=8.0)
        if not reply["ok"]:
            return "[ERROR]\n" + reply["result"]
        if reply["result"] != digest:
            reply = bridge(inject, timeout=30.0)
            if not reply["ok"]:
                return "[ERROR]\nhelper injection failed:\n" + reply["result"]
        code = (f'if not ({guard}) then return "[ERR] fae helper table changed" end '
                f"return __geMcpS.{fn}({lua_args(args)})")
        reply = bridge(code, timeout=timeout)
        return ("[OK]\n" if reply["ok"] else "[ERROR]\n") + reply["result"]

    patch_bridges(helpers.call_helper, lambda _original: call_helper)


def patch_reply_wait(poller: Callable, shutdown: Shutdown) -> None:
    """Use a monotonic clock and interruptible sleep in the pinned polling module."""
    poller.__globals__["time"] = SimpleNamespace(time=time.monotonic, sleep=shutdown.sleep)


def _try_lock(fd: int, shared: bool = False) -> bool:
    """Take a nonblocking lock on fd, using exclusive locking on Windows."""
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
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


def _poll_until(
    ready: Callable[[], bool], wait_s: float, sleep: Callable[[float], None], clock: Callable[[], float]
) -> bool:
    """Poll ready within the deadline and attempt limit, with one try at wait_s zero."""
    deadline = clock() + wait_s
    for _ in range(math.ceil(wait_s / LOCK_POLL_S) + 1):
        if ready():
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(LOCK_POLL_S, remaining))
    return False


def _acquire(
    fd: int, wait_s: float, sleep: Callable[[float], None], clock: Callable[[], float], *, shared: bool
) -> None:
    """Take the lock within wait_s or raise LockBusy."""
    if not _poll_until(lambda: _try_lock(fd, shared), wait_s, sleep, clock):
        raise LockBusy(f"another process held the lock for {wait_s:g} s")


class _FileTime(ctypes.Structure):
    """Win32 FILETIME (minwinbase.h): low and high 32-bit words of a timestamp."""

    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _ByHandleFileInformation(ctypes.Structure):
    """Win32 BY_HANDLE_FILE_INFORMATION (fileapi.h) filled by GetFileInformationByHandle."""

    _fields_ = [
        ("dwFileAttributes", ctypes.c_uint32),
        ("ftCreationTime", _FileTime),
        ("ftLastAccessTime", _FileTime),
        ("ftLastWriteTime", _FileTime),
        ("dwVolumeSerialNumber", ctypes.c_uint32),
        ("nFileSizeHigh", ctypes.c_uint32),
        ("nFileSizeLow", ctypes.c_uint32),
        ("nNumberOfLinks", ctypes.c_uint32),
        ("nFileIndexHigh", ctypes.c_uint32),
        ("nFileIndexLow", ctypes.c_uint32),
    ]


def _win_kernel32():
    """Load kernel32 with use_last_error=True and set argtypes and restype for lock-open calls."""
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.CreateFileW.argtypes = (
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    )
    dll.CreateFileW.restype = ctypes.c_void_p
    dll.GetFileInformationByHandle.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(_ByHandleFileInformation),
    )
    dll.GetFileInformationByHandle.restype = ctypes.c_int32
    dll.CloseHandle.argtypes = (ctypes.c_void_p,)
    dll.CloseHandle.restype = ctypes.c_int32
    return dll


def _win_oserror(fallback: str) -> OSError:
    """Build an OSError via ctypes.WinError(ctypes.get_last_error()) on Windows, else fallback."""
    win_error = getattr(ctypes, "WinError", None)
    get_last = getattr(ctypes, "get_last_error", None)
    if win_error is not None and get_last is not None:
        return win_error(get_last())
    return OSError(fallback)


def _open_lock_fd_windows(path: Path, kernel32=None) -> int:
    """Open path on Windows without following reparse points, validate the handle and return an fd."""
    dll = _win_kernel32() if kernel32 is None else kernel32
    handle = dll.CreateFileW(
        str(path),
        GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_ALWAYS,
        FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle in (None, -1, INVALID_HANDLE_VALUE):
        raise _win_oserror("cannot open lock path")
    try:
        info = _ByHandleFileInformation()
        if not dll.GetFileInformationByHandle(handle, ctypes.pointer(info)):
            raise _win_oserror("cannot inspect lock handle")
        if info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY):
            raise OSError("lock path is a reparse point or directory")
        import msvcrt

        fd = msvcrt.open_osfhandle(handle, os.O_RDWR)
        if fd < 0:
            raise OSError("open_osfhandle failed for lock path")
        return fd
    except BaseException:
        dll.CloseHandle(handle)
        raise


def _open_lock_fd(path: Path) -> int:
    """Open path as a regular file without following a symlink or reparse point, or fail closed."""
    if os.name == "nt":
        return _open_lock_fd_windows(path)
    if NOFOLLOW == 0:
        raise OSError("no atomic no-follow open on this platform")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("lock path is not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def file_lock(
    path: Path, wait_s: float, sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic, *, shared: bool = False
) -> Iterator[None]:
    """Hold a lock across processes and threads; shared is available on POSIX.

    The lock file is created 0600 on POSIX, never followed through a symlink
    or reparse point, never deleted, and must be a regular file. Every call
    opens its own descriptor: POSIX flock(2) treats separately opened file
    descriptors independently even within one process, and Win32 LockFile
    keeps a region locked against a second handle of the same process, so
    two threads exclude each other without an extra in-process lock. Raises
    LockBusy when held for the whole wait (wait_s 0 = one try), OSError when
    it cannot be opened or locked.
    """
    fd = _open_lock_fd(path)
    try:
        _acquire(fd, wait_s, sleep, clock, shared=shared)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


exclusive_lock = file_lock


def _home_parts(path: PurePath) -> tuple[str, ...]:
    """Return the non-anchor path components of path."""
    return path.parts[1:] if path.anchor else path.parts


def _unc_parts(path: PurePath) -> tuple[str, ...]:
    """Return the server and share components of a Windows UNC path."""
    if isinstance(path, PureWindowsPath) and path.drive.startswith("\\\\"):
        return tuple(path.drive[2:].split("\\"))
    return ()


def _allowed_home(path: PurePath) -> bool:
    """Allow absolute paths with a maskable non-root spelling and no userdata component."""
    parts = _home_parts(path)
    if not path.is_absolute() or not parts:
        return False
    return all(HOME_ALLOWED_COMPONENT.fullmatch(part) and part.casefold() != "userdata"
               for part in _unc_parts(path) + parts)


def home_start_error(home_re: HomePattern | None, *, program: str) -> str | None:
    """Refuse an unresolved or disallowed home without disclosing any path."""
    if home_re is not None and home_re.resolved and home_re.paths and all(_allowed_home(path) for path in home_re.paths):
        return None
    label = "ge-mcp probe" if program == "probe" else "ge-mcp launcher"
    return (f"{label}: refusing to start: the home must resolve to an existing folder within the startup deadline. "
            "The logical and resolved paths must be absolute, have at least one component beyond the root, "
            "use only ASCII letters, digits, '.', '_', '-' and space in path components, and must not contain "
            "a userdata folder. Set HOME on POSIX or USERPROFILE on Windows to an existing folder that meets these rules")


def _canonical_component(part: str) -> str:
    """Compare path components in canonical decomposed, case-folded form."""
    return unicodedata.normalize("NFD", part).casefold()


def _component_end(text: str, start: int, expected: str, separator: re.Pattern[str]) -> int | None:
    """Find the original end of a component prefix with the expected canonical length and text."""
    remaining = len(expected)
    for index in range(start, min(len(text), start + remaining)):
        char = text[index]
        if separator.fullmatch(char):
            break
        # Decomposition and folding may expand each code point. Reordering
        # combining marks changes their order but keeps the total length.
        remaining -= len(_canonical_component(char))
        if remaining <= 0:
            end = index + 1
            if remaining == 0 and _canonical_component(text[start:end]) == expected:
                return end
            break
    return None


def _home_boundary(text: str, end: int) -> bool:
    """Keep the original word and combining-mark boundary at the end of a home span."""
    return end == len(text) or (
        not HOME_CONTINUATION.match(text, end) and not unicodedata.category(text[end]).startswith("M")
    )


def _home_end(text: str, start: int, parts: tuple[str, ...], separator: re.Pattern[str]) -> int:
    """Match one candidate span component by component, keeping the original final boundary."""
    for index, expected in enumerate(parts):
        end = _component_end(text, start, expected, separator)
        if end is None:
            return 0
        if index + 1 == len(parts):
            return end if _home_boundary(text, end) else 0
        gap = separator.match(text, end)
        if gap is None:
            return 0
        start = gap.end()
    return 0


class HomePattern:
    """Find home spans using path syntax and replace their original, unnormalized text."""

    def __init__(self, paths: tuple[PurePath, ...], *, windows: bool, resolved: bool) -> None:
        """Store the candidate paths and the forms used when masking text."""
        self.paths = paths
        self.resolved = resolved
        # A Steam ID in a home component has already been redacted when matching begins.
        forms = tuple(type(path)(_mask_steam(str(path))) for path in paths if _home_parts(path))
        self.spellings = tuple(map(str, forms))
        self.alternatives = tuple(tuple(map(_canonical_component, _home_parts(path)))
                                  for path in forms if not _unc_parts(path))
        self.unc_alternatives = tuple(tuple(map(_canonical_component, _unc_parts(path) + _home_parts(path)))
                                      for path in forms if _unc_parts(path))
        self.windows = windows

    def _unc_end(self, text: str, start: int) -> int:
        """Match a UNC path after its leading separators and include the server and share."""
        prefix = HOME_WINDOWS_SEPARATOR.match(text, start)
        if prefix is None or prefix.end() - start < 2:
            return 0
        return max((_home_end(text, prefix.end(), parts, HOME_WINDOWS_SEPARATOR)
                    for parts in self.unc_alternatives), default=0)

    def _span_end(self, text: str, prefix: re.Match[str]) -> int:
        """Find the longest exact or canonical home starting at this path prefix."""
        start = prefix.start()
        end = max((start + len(path) for path in self.spellings
                   if text.startswith(path, start) and _home_boundary(text, start + len(path))), default=0)
        anchor = prefix[1]
        if self.windows:
            separators = (HOME_WINDOWS_SEPARATOR,)
            if self.unc_alternatives:
                end = max(end, self._unc_end(text, start))
        elif len(anchor) >= 2 and anchor[1] == ":":
            separators = (HOME_WINE_SEPARATOR, HOME_WINDOWS_SEPARATOR)
        elif anchor == "/":
            separators = (HOME_POSIX_SEPARATOR,)
        else:
            return end
        for parts in self.alternatives:
            for separator in separators:
                # Legacy mixed drive paths remain unambiguous when no component contains a backslash.
                if not self.windows and separator is HOME_WINDOWS_SEPARATOR and any("\\" in part for part in parts):
                    continue
                end = max(end, _home_end(text, prefix.end(1), parts, separator))
        return end

    def sub(self, replacement: str, text: str) -> str:
        """Replace home spans without changing any surrounding text or path separators."""
        if not self.spellings:
            return text
        chunks = []
        cursor = 0
        for prefix in HOME_START.finditer(text):
            if prefix.start() < cursor:
                continue
            end = self._span_end(text, prefix)
            if end:
                chunks.extend((text[cursor:prefix.start()], replacement))
                cursor = end
        chunks.append(text[cursor:])
        return "".join(chunks)


def home_pattern(home: PurePath) -> HomePattern:
    """Match the logical and physical home in native, Windows or Wine form, longest first."""
    candidates = [home] if _home_parts(home) else []
    resolved = True
    if candidates and isinstance(home, Path):
        try:
            physical = Path(os.path.realpath(home, strict=True))
            resolved = stat.S_ISDIR(physical.stat().st_mode)
        except (OSError, RuntimeError):
            resolved = False
            physical = home
        if str(physical) != str(home):
            candidates.append(physical)
    return HomePattern(tuple(candidates), windows=isinstance(home, PureWindowsPath), resolved=resolved)


_ReadResult = TypeVar("_ReadResult")


def _read_before(
    read: Callable[[], _ReadResult], deadline: float, clock: Callable[[], float], name: str
) -> _ReadResult | None:
    """Return a filesystem read's result only before the deadline, allowing cleanup if it stalls."""
    result: concurrent.futures.Future[_ReadResult] = concurrent.futures.Future()

    def worker() -> None:
        """Publish the result or raise the read failure on the lifecycle thread."""
        try:
            result.set_result(read())
        except BaseException as exc:
            result.set_exception(exc)

    if clock() >= deadline:
        return None
    threading.Thread(target=worker, daemon=True, name=name).start()
    try:
        value = result.result(timeout=max(0.0, deadline - clock()))
    except (TimeoutError, concurrent.futures.TimeoutError):
        if not result.done():
            return None
        value = result.result(timeout=0)
    return value if clock() < deadline else None


def resolve_startup_home(home: Path | None = None) -> tuple[Path, HomePattern]:
    """Get the logical home and resolve its masking pattern once in the startup worker."""
    logical = Path.home() if home is None else home
    return logical, home_pattern(logical)


def read_startup_home() -> tuple[Path, HomePattern] | None:
    """Bound launcher and probe home resolution and withhold values on OS failure."""
    deadline = time.monotonic() + HOME_RESOLVE_TIMEOUT
    try:
        return _read_before(resolve_startup_home, deadline, time.monotonic, "ge-mcp-home")
    except (OSError, RuntimeError):
        return None


def _steam_id64_value(value: int) -> bool:
    """Accept the legacy 7656119 range through the last public individual SteamID64."""
    return 7656119_0000000000 <= value <= STEAM_ID64_MAX


def _mask_steam_id(match: re.Match[str]) -> str:
    """Mask a Steam ID match after checking numeric candidates against the range."""
    token = match.group(0)
    if token.isdecimal() and not _steam_id64_value(int(token)):
        return token
    return "<steam-id>"


def _mask_steam(text: str) -> str:
    """Replace textual Steam IDs, including account folders under userdata."""
    return STEAM_ID.sub(_mask_steam_id, STEAM_USERDATA.sub(r"\1<steam-id>", text))


def mask(text: str, home_re: HomePattern) -> str:
    """Replace the home folder with ~ and textual Steam ids (userdata/<id> included) with <steam-id>."""
    return home_re.sub("~", _mask_steam(text))


def _mask_string(value, home_re: HomePattern):
    """Mask a string value and preserve other values for their formatter."""
    return mask(value, home_re) if isinstance(value, str) else value


def _diagnostic_home() -> HomePattern:
    """Use only the configured logical home for diagnostics before startup resolution."""
    if os.name == "nt":
        raw = os.environ.get("USERPROFILE") or os.environ.get("HOMEDRIVE", "") + os.environ.get("HOMEPATH", "")
    else:
        raw = os.environ.get("HOME", "")
    home = PurePath(raw)
    return HomePattern((home,), windows=isinstance(home, PureWindowsPath), resolved=False)


def mask_exception(exc: BaseException, home_re: HomePattern) -> str:
    """Render a masked exception without modifying it or constructing its original type."""
    args = tuple(_mask_string(value, home_re) for value in exc.args)
    if isinstance(exc, OSError) and (exc.filename is not None or exc.filename2 is not None):
        first = _mask_string(exc.filename, home_re)
        second = _mask_string(exc.filename2, home_re)
        text = str(OSError(exc.errno, _mask_string(exc.strerror, home_re), first,
                           getattr(exc, "winerror", None), second))
    elif args == exc.args:
        text = str(exc)
    elif isinstance(exc, OSError):
        text = str(OSError(*args))
    elif isinstance(exc, KeyError):
        text = str(KeyError(*args))
    elif isinstance(getattr(exc, "exceptions", None), tuple):
        count = len(exc.exceptions)
        text = f"{args[0]} ({count} sub-exception{'s' if count != 1 else ''})"
    else:
        text = str(BaseException(*args))
    return mask(text, home_re)


def _is_steam_id64(value: object) -> bool:
    """True for a non-boolean integer in the SteamID64 masking range."""
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return _steam_id64_value(value)


def mask_json(value, home_re: HomePattern):
    """Return a copy of a decoded JSON value with every string, key and SteamID64 int masked.

    Walks containers without recursion and gives up after MAX_LEAVES of them,
    returning a marker instead of a partly masked value.
    """
    top = [value]
    stack: list = [top]
    for _ in range(MAX_LEAVES):
        if not stack:
            break
        box = stack.pop()
        for key, item in list(box.items() if isinstance(box, dict) else enumerate(box)):
            if isinstance(item, str):
                box[key] = mask(item, home_re)
            elif _is_steam_id64(item):
                box[key] = "<steam-id>"
            elif isinstance(item, dict):
                box[key] = {mask(str(name), home_re): inner for name, inner in item.items()}
                stack.append(box[key])
            elif isinstance(item, list):
                box[key] = list(item)
                stack.append(box[key])
    return f"<masked: nested past {MAX_LEAVES} containers>" if stack else top[0]


def masked(fn: Callable, home_re: HomePattern) -> Callable:
    """Wrap a tool: mask str results and every error text; keep other results as they are."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        """Call the tool; mask a str result and turn any error into a masked RuntimeError."""
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - mask every tool error text before FastMCP serialises it
            if pinlib.os_error_cause(exc) is not None:
                raise RuntimeError(f"fae launcher tool: {pinlib.error_kind(exc)}") from None
            raise RuntimeError(f"{type(exc).__name__}: {mask_exception(exc, home_re)}") from None
        if isinstance(result, str):
            return mask(result, home_re)
        return result

    return wrapper


def _prefix_above(path: Path) -> Path | None:
    """Find the nearest drive_c ancestor with a dosdevices directory beside it."""
    parents = path.parents
    for index in range(len(parents)):
        parent = parents[index]
        if parent.name.lower() == "drive_c" and (parent.parent / "dosdevices").is_dir():
            return parent.parent
    return None


def find_prefix(appdata: Path) -> Path | None:
    """Find the Wine prefix above AppData, checking lexical ancestors first."""
    lexical = _prefix_above(appdata.absolute())
    if lexical is not None:
        return lexical
    try:
        resolved = appdata.resolve(strict=False)
    except (OSError, RuntimeError):
        return None
    return _prefix_above(resolved)


def _drive_path(letter: str, rest: str, prefix: Path | None, text: str, resolve: bool) -> Path | None:
    """Map a Windows drive path through dosdevices, optionally leaving resolution to the caller."""
    if prefix is None:
        return Path(text) if os.name == "nt" else None
    parts = [part for part in re.split(r"[\\/]+", rest) if part]
    path = (prefix / "dosdevices" / (letter.lower() + ":")).joinpath(*parts)
    return path.resolve(strict=False) if resolve else path


def host_path(raw: str, prefix: Path | None, home: Path, *, resolve_drive: bool = True) -> Path | None:
    """Convert an editor- or client-given path to a host path; None when it cannot be placed."""
    text = raw.strip(" \t")
    if not text:
        return None
    if text == "~":
        return home
    if text.startswith(("~/", "~\\")):
        text = str(home) + "/" + text[2:].replace("\\", "/")
    drive = DRIVE.fullmatch(text)
    if drive:
        return _drive_path(drive.group(1), drive.group(2), prefix, text, resolve_drive)
    if text.startswith("/"):
        return Path(text)
    return None


def _owned_path(path: Path, info: os.stat_result, root: Path) -> bool:
    """Compare the resolved path and its ancestors to the checkout's filesystem identity."""
    checkout = os.stat(root)
    if not stat.S_ISDIR(checkout.st_mode):
        return False
    ancestors = path.parents
    return os.path.samestat(info, checkout) or any(
        os.path.samestat(os.stat(ancestors[index]), checkout) for index in range(len(ancestors))
    )


def inside(path: Path, root: Path) -> bool:
    """True when an existing path, symlinks resolved, lies inside the checkout."""
    try:
        resolved = path.resolve(strict=True)
        return _owned_path(resolved, os.stat(resolved), root)
    except (OSError, RuntimeError, ValueError):
        return False


def _scene_path(raw: str, prefix: Path | None, home: Path, root: Path) -> str | None:
    """Verify an existing regular scene file and preserve its exact whitespace."""
    if raw != raw.strip():
        return None
    try:
        path = host_path(raw, prefix, home, resolve_drive=False)
        if path is None:
            return None
        resolved = path.resolve(strict=True)
        text = str(resolved)
        info = os.stat(resolved)
        if text == text.strip() and stat.S_ISREG(info.st_mode) and _owned_path(resolved, info, root):
            return text
    except (OSError, RuntimeError, ValueError):
        pass
    return None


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
        scene = _scene_path(str(reply["result"]), prefix, home, root)
        if scene is None:
            return {"ok": False, "result": OUTSIDE}
        return {"ok": True, "result": scene}

    return bridge


def scene_data(tool: Callable, mailbox: Mailbox, bridge: Callable) -> Callable:
    """Serve live scene data only between matching ownership queries under one mailbox lock."""

    @functools.wraps(tool)
    def checked(*args, **kwargs):
        """Check the verified scene on both sides of the tool call."""
        with mailbox.hold() as error:
            if error is not None:
                return SCENE_UNVERIFIED
            before = bridge(SCENE_CODE, timeout=HISTORY_TIMEOUT)
            if not before["ok"] or not before["result"].strip():
                return SCENE_UNVERIFIED
            data = tool(*args, **kwargs)
            after = bridge(SCENE_CODE, timeout=HISTORY_TIMEOUT)
            if after != before:
                return SCENE_UNVERIFIED
            return data

    return checked


def _unsafe_wine(text: str) -> bool:
    """True when text holds a quote, backslash, control character or UTF-16 surrogate."""
    for ch in text:
        code = ord(ch)
        if ch in '"\\' or code < 0x20 or 0x7F <= code <= 0x9F or 0xD800 <= code <= 0xDFFF:
            return True
    return False


def wine_path(host: Path, prefix: Path | None) -> str | None:
    """Map a host path to its longest-matching <LETTER>:/... Wine drive path, or None."""
    if prefix is None:
        return None
    dosdevices = prefix / "dosdevices"
    resolved = host.resolve(strict=False)
    best: tuple[str, Path] | None = None
    best_len = 0
    for ch in DRIVE_LETTERS:
        entry = dosdevices / f"{ch}:"
        if not entry.is_symlink():
            continue
        try:
            target = entry.resolve(strict=False)
        except (OSError, RuntimeError):
            continue
        if target != resolved and resolved.is_relative_to(target) and len(target.parts) > best_len:
            best = (ch.upper(), target)
            best_len = len(target.parts)
    if best is None:
        return None
    letter, base = best
    result = f"{letter}:/{resolved.relative_to(base).as_posix()}"
    return None if _unsafe_wine(result) else result


def shot_bridge(
    original: Callable, appdata: Path, prefix: Path | None, *, native: bool = os.name == "nt"
) -> Callable:
    """Wrap an upstream bridge: rewrite the renderScreenshot host path to its Wine drive path."""
    shot = appdata / SHOT_FILE
    host_shot = str(shot).replace("\\", "/")
    needle = f'renderScreenshot("{host_shot}"'

    def bridge(code, *args, **kwargs):
        """Pass non-screenshot or native Windows calls through; under Wine rewrite the path or refuse."""
        if not isinstance(code, str) or needle not in code:
            return original(code, *args, **kwargs)
        if prefix is None:
            if native:
                return original(code, *args, **kwargs)
            return {"ok": False, "result": SHOT_PREFIX_ERR}
        mapped = wine_path(shot, prefix)
        if mapped is None:
            return {"ok": False, "result": SHOT_WINE_ERR}
        return original(code.replace(needle, f'renderScreenshot("{mapped}"'), *args, **kwargs)

    return bridge


class Mailbox:
    """Keep the editor mailbox serialized across requests or one complete live tool call."""

    def __init__(
        self, original: Callable, lock_path: Path, wait_s: float, consume_s: float,
        sleep: Callable[[float], None], clock: Callable[[], float], shutdown: Shutdown | None,
    ) -> None:
        """Bind the pinned request paths, waits and this worker's transaction state."""
        self.original, self.lock_path, self.wait_s, self.consume_s = original, lock_path, wait_s, consume_s
        self.request = lock_path.with_name(MAILBOX_REQUEST)
        self.temp = lock_path.with_name(MAILBOX_TEMP)
        self.sleep, self.clock, self.shutdown = shutdown.sleep if shutdown else sleep, clock, shutdown
        self.local = threading.local()

    @contextlib.contextmanager
    def hold(self, busy_s: float | None = None) -> Iterator[str | None]:
        """Take the cross-process lock and allow nested sends on the same thread."""
        if self.shutdown is not None:
            self.shutdown.check()
        stack = contextlib.ExitStack()
        try:
            wait_s = self.wait_s if busy_s is None else min(busy_s, self.wait_s)
            stack.enter_context(exclusive_lock(self.lock_path, wait_s, sleep=self.sleep, clock=self.clock))
        except LockBusy as exc:
            yield MAILBOX_BUSY + exc.diagnostic
            return
        except OSError as exc:
            yield MAILBOX_LOCK_ERR + pinlib.error_kind(exc)
            return
        with stack:
            self.local.held = True
            try:
                yield None
            finally:
                self.local.held = False

    def _send(self, code, args, kwargs, busy_s: float | None) -> dict:
        """Check the request and its temporary sibling before handing off to upstream."""
        consume_s = self.consume_s if busy_s is None else min(busy_s, self.consume_s)
        try:
            _mailbox_entry(self.temp)
            if not _poll_until(lambda: not _mailbox_entry(self.request), consume_s, self.sleep, self.clock):
                return {"ok": False, "result": MAILBOX_UNCONSUMED + f"{consume_s:g} s"}
            _mailbox_entry(self.temp)
        except OSError as exc:
            return {"ok": False, "result": MAILBOX_ENTRY_ERR + pinlib.error_kind(exc)}
        if self.shutdown is not None:
            self.shutdown.check()
        return self.original(code, *args, **kwargs)

    def __call__(self, code, *args, busy_s: float | None = None, **kwargs) -> dict:
        """Send a request with the lock already held, or acquire it for this request."""
        if getattr(self.local, "held", False):
            return self._send(code, args, kwargs, busy_s)
        deadline = None if busy_s is None else self.clock() + busy_s
        with self.hold(busy_s) as error:
            if error is not None:
                return {"ok": False, "result": error}
            remaining = None if deadline is None else max(0.0, deadline - self.clock())
            return self._send(code, args, kwargs, remaining)


def _mailbox_entry(path: Path) -> bool:
    """Check a mailbox entry without following it. Raise if it exists and is not regular."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise OSError(errno.EINVAL, "expected a regular mailbox file")
    return True


def mailbox_bridge(
    original: Callable,
    lock_path: Path,
    wait_s: float = MAILBOX_WAIT_S,
    *,
    consume_s: float = MAILBOX_CONSUME_S,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    shutdown: Shutdown | None = None,
) -> Mailbox:
    """Wrap an upstream bridge: one request at a time in the editor mailbox across launchers."""
    return Mailbox(original, lock_path, wait_s, consume_s, sleep, clock, shutdown)


def patch_bridges(original: Callable, hook: Callable[[Callable], Callable]) -> list[str]:
    """Replace references to an upstream bridge or helper callable in loaded modules.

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


def _references_bridge(tool: Callable, original: Callable) -> bool:
    """Follow global function references within the pinned upstream, including helper aliases."""
    if not isinstance(tool, FunctionType):
        raise LaunchError("cannot classify an upstream callable as a tool function")
    pending = [tool]
    seen = {tool}
    for _ in range(MAX_BRIDGE_FUNCTIONS):
        if not pending:
            return False
        fn = pending.pop()
        for name in fn.__code__.co_names:
            target = fn.__globals__.get(name)
            if target is original:
                return True
            if isinstance(target, FunctionType) and target.__module__.startswith("ge_mcp.") and target not in seen:
                seen.add(target)
                pending.append(target)
    if pending:
        raise LaunchError("cannot classify upstream tool: too many upstream function references")
    return False


def mailbox_tools(tools: Mapping[str, Callable], original: Callable) -> set[str]:
    """Derive admission from the bridge identity patch_bridges replaces.

    The pinned tools all have a bridge reference except read_log. This also
    counts mod_ops, whose empty-path fallback is refused by the action guard.
    """
    return {name for name, tool in tools.items() if _references_bridge(tool, original)}


def _bad_limit(limit: object) -> bool:
    """True when limit is not a non-boolean int of 0 or more."""
    return isinstance(limit, bool) or not isinstance(limit, int) or limit < 0


class SceneHistory:
    """Checkpoint event sequences and log offsets within a verified open scene."""

    def __init__(
        self, bridge: Callable, appdata: Path, prefix: Path | None, home: Path, root: Path,
        *, log_bridge: Callable | None = None,
    ) -> None:
        """Bind this launcher's history to one editor mailbox and checkout."""
        self.bridge, self.prefix, self.home, self.root = bridge, prefix, home, root
        self.log_bridge = bridge if log_bridge is None else log_bridge
        self.path = appdata / HISTORY_LOG
        self.lock = threading.Lock()
        self.session: tuple[str, str, int] | None = None
        self.log_key: tuple[int, int] | None = None
        self.log_start = 0
        self.log_anchor = b""
        self.cursor: int | None = None

    def _observe(self, bridge: Callable) -> tuple[str, str, int] | None:
        """Read poller identity, sequence and scene together and verify the host scene path."""
        reply = bridge(HISTORY_CODE, timeout=HISTORY_TIMEOUT)
        if not reply["ok"]:
            return None
        fields = reply["result"].split("\n", 3)
        if len(fields) != 4:
            return None
        update, hooks, sequence, raw = fields
        if not update or not hooks or re.fullmatch(r"[0-9]{1,16}", sequence) is None:
            return None
        scene = _scene_path(raw, self.prefix, self.home, self.root)
        if scene is None or any(ch in scene for ch in "\r\n"):
            return None
        return (update + "\n" + hooks, scene, int(sequence))

    def _checkpoint_log(self, handle: BinaryIO, info: os.stat_result) -> None:
        """Record the end of the current file, with a suffix to detect truncation or replacement."""
        self.log_start = info.st_size
        handle.seek(max(0, self.log_start - 128))
        self.log_anchor = handle.read(min(self.log_start, 128))
        self.log_key = (info.st_dev, info.st_ino)
        self.cursor = None

    def _observe_session(self, bridge: Callable) -> tuple[str, str, int] | None:
        """Keep the original checkpoint until the editor changes scene, poller or event sequence."""
        observed = self._observe(bridge)
        if not _same_history(self.session, observed):
            self.session = observed
            self.log_key = None
            if observed is not None:
                try:
                    with _open_regular(self.path) as handle:
                        self._checkpoint_log(handle, os.fstat(handle.fileno()))
                except OSError:
                    pass  # The log stays withheld until a regular file can be checkpointed.
        return observed

    def events(self, read: Callable, limit: int, since: int) -> str:
        """Serve only events after the checkpoint, discarding replies across a scene change."""
        if not self.lock.acquire(timeout=HISTORY_TIMEOUT):
            return HISTORY_UNAVAILABLE
        try:
            observed = self._observe_session(self.bridge)
            if observed is None or self.session is None:
                return HISTORY_UNAVAILABLE
            result = read(limit=limit, since=max(since, self.session[2]), clear=False)
            if _same_history(observed, self._observe(self.bridge)):
                return result
            self.session = None
            return HISTORY_UNAVAILABLE
        finally:
            self.lock.release()

    def read_log(self, lines: int = 60, mode: str = "new") -> str:
        """Serve complete log lines appended in the verified scene session."""
        if not self.lock.acquire(timeout=LOG_BUSY_S):
            return HISTORY_UNAVAILABLE
        try:
            observed = self._observe_session(self.log_bridge)
            if observed is None:
                return HISTORY_UNAVAILABLE
            with _open_regular(self.path) as handle:
                data = self._log_data(handle, observed)
            if data is None:
                return HISTORY_UNAVAILABLE
            return self._format_log(data, max(0, lines), mode)
        except OSError:
            self.log_key = None
            return HISTORY_UNAVAILABLE
        finally:
            self.lock.release()

    def _log_data(self, handle: BinaryIO, observed: tuple[str, str, int]) -> bytes | None:
        """Read a bounded suffix of the checkpointed log, refusing an unverified boundary."""
        info = os.fstat(handle.fileno())
        key = (info.st_dev, info.st_ino)
        suffix_size = info.st_size - self.log_start
        handle.seek(self.log_start - len(self.log_anchor))
        if (key != self.log_key or not 0 <= suffix_size <= HISTORY_LOG_MAX
                or handle.read(len(self.log_anchor)) != self.log_anchor):
            self._checkpoint_log(handle, info)
            return None
        suffix = handle.read(suffix_size)
        if len(suffix) != suffix_size:
            return None
        if not _same_history(observed, self._observe(self.log_bridge)):
            self.session = None
            return None
        if SCENE_OPEN_RECORD in suffix:
            self._checkpoint_log(handle, info)
            return None
        if self.log_anchor and not self.log_anchor.endswith(b"\n"):
            suffix = suffix.partition(b"\n")[2]
        end = suffix.rfind(b"\n") + 1
        return suffix[:end]

    def _format_log(self, data: bytes, lines: int, mode: str) -> str:
        """Apply the upstream tail, errors and incremental modes within the scoped suffix."""
        offset = None
        if mode not in ("tail", "errors"):
            offset = self.cursor
            self.cursor = len(data)
            if offset is not None:
                data = data[offset:]
        rows = data.decode("utf-8", errors="replace").splitlines()
        shown = min(lines, len(rows))
        if mode == "errors":
            rows = [row for row in rows if LOG_ERRORS.search(row)]
            head = f"{len(rows)} error/warning line(s) in the log; showing last {min(lines, len(rows))}"
        elif mode == "tail":
            head = f"last {shown} of {len(rows)} log lines"
        elif offset is None:
            head = f"(first read) last {shown} log lines"
        else:
            head = f"{len(rows)} new log line(s) since last read"
            if shown < len(rows):
                head += f" (showing last {shown})"
        return head + (":\n" + "\n".join(rows[-lines:]) if rows and lines else ".")


def _same_history(previous: tuple[str, str, int] | None, current: tuple[str, str, int] | None) -> bool:
    """Compare scene, poller and open sequence, allowing the open event to age out."""
    if previous is None or current is None or previous[1] != current[1] or previous[2] > current[2]:
        return False
    old_poller, _, old_open = previous[0].rpartition(":")
    new_poller, _, new_open = current[0].rpartition(":")
    return old_poller == new_poller and new_open in ("0", old_open)


def _serialised_log(log_fn: Callable) -> Callable:
    """Wrap read_log so stateful cursor calls (modes other than tail and errors) hold one lock."""
    log_lock = threading.Lock()

    @functools.wraps(log_fn)
    def read_log(lines: int = 60, mode: str = "new"):
        """Call upstream read_log; hold log_lock across mode='new' cursor reads and updates."""
        if mode in ("tail", "errors"):
            return log_fn(lines=lines, mode=mode)
        if not log_lock.acquire(timeout=HISTORY_TIMEOUT):
            return HISTORY_UNAVAILABLE
        try:
            return log_fn(lines=lines, mode=mode)
        finally:
            log_lock.release()

    read_log.__doc__ = (log_fn.__doc__ or "") + LOG_NOTE
    return read_log


def narrow(
    tools: dict[str, Callable], *, shot_lock: Path, wait_s: float = MAILBOX_WAIT_S,
    history: SceneHistory | None = None, shutdown: Shutdown | None = None
) -> dict[str, Callable]:
    """Pin screenshot and event modes and serialize read_log."""
    shot, events = tools["viewport_screenshot"], tools["get_events"]

    def viewport_screenshot(width: int = 1280, height: int = 720):
        """Call the upstream screenshot in render mode under the screenshot lock; the upstream text replaces this."""
        stack = contextlib.ExitStack()
        try:
            stack.enter_context(exclusive_lock(shot_lock, wait_s, sleep=shutdown.sleep if shutdown else time.sleep))
        except LockBusy as exc:
            return SHOT_BUSY + exc.diagnostic
        except OSError as exc:
            return SHOT_LOCK_ERR + pinlib.error_kind(exc)
        with stack:
            return shot(mode="render", width=width, height=height)

    def get_events(limit: int = 50, since: int = 0):
        """Call the upstream event read with clear=False; a limit that is no int of 0 or more is refused."""
        if _bad_limit(limit):
            return EVENTS_LIMIT_ERR
        if history is not None:
            return history.events(events, limit, since)
        return events(limit=limit, since=since, clear=False)

    viewport_screenshot.__doc__ = (shot.__doc__ or "") + RENDER_NOTE
    get_events.__doc__ = (events.__doc__ or "") + EVENTS_NOTE
    return {
        **tools,
        "viewport_screenshot": viewport_screenshot,
        "get_events": get_events,
        "read_log": history.read_log if history is not None else _serialised_log(tools["read_log"]),
    }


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


def _guarded(
    name: str, original: Callable, allowed: tuple[str, ...], prefix, home: Path, root: Path, home_re: HomePattern
) -> Callable:
    """Wrap one action-routed tool with its action allow-list (and mod_ops' path guard)."""
    signature = inspect.signature(original)

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        """Refuse an action off the allow-list or a mod path outside the root; else call the tool."""
        try:
            bound = signature.bind(*args, **kwargs)
        except TypeError as exc:
            return f"[ERR] fae launcher: cannot bind tool arguments: {pinlib.error_kind(exc)}"
        bound.apply_defaults()
        if bound.arguments.get("action") not in allowed:
            return f"[ERR] fae launcher allows {name} actions: " + ", ".join(allowed)
        if name == "mod_ops":
            refusal = _mod_path(bound, prefix, home, root)
            if refusal is not None:
                return refusal
        try:
            return original(*bound.args, **bound.kwargs)
        except Exception as exc:
            if pinlib.os_error_cause(exc) is None:
                raise
            raise LaunchError(f"fae launcher tool: {pinlib.error_kind(exc)}") from exc

    return wrapper


def guard_actions(
    tools: dict[str, Callable], actions: Mapping[str, tuple[str, ...]], prefix, home: Path, root: Path, *,
    home_re: HomePattern
) -> dict[str, Callable]:
    """Return tools with every action-routed entry wrapped by its allow-list."""
    out = dict(tools)
    for name, allowed in sorted(actions.items()):
        if name in tools:
            out[name] = _guarded(name, tools[name], allowed, prefix, home, root, home_re)
    return out


def build(
    tools: dict[str, Callable], prefix, home: Path, root: Path, *, shot_lock: Path, home_re: HomePattern,
    history: SceneHistory | None = None, shutdown: Shutdown | None = None
) -> dict[str, Callable]:
    """Compose narrow -> guard_actions -> masked (masking outermost) over every tool."""
    narrowed = narrow(tools, shot_lock=shot_lock, history=history, shutdown=shutdown)
    guarded = guard_actions(narrowed, ACTIONS, prefix, home, root, home_re=home_re)
    return {name: masked(fn, home_re) for name, fn in guarded.items()}


def _format_validation_item(item: object) -> str | None:
    """Format one {'loc': ..., 'msg': ...} mapping as 'loc: msg', or None when malformed."""
    if not isinstance(item, Mapping) or "loc" not in item or "msg" not in item:
        return None
    raw_loc, msg = item["loc"], item["msg"]
    if not isinstance(raw_loc, Sequence) or isinstance(raw_loc, (str, bytes, bytearray)) or not isinstance(msg, str):
        return None
    try:
        loc = ".".join(str(raw_loc[index]) for index in range(len(raw_loc)))
    except Exception:  # noqa: BLE001 - broken __str__ on a loc part falls back to withheld text
        return None
    return f"{loc}: {msg}"


def _format_validation_errors(errors_fn: Callable) -> str:
    """Call a Pydantic-2-compatible errors() without inputs and join field messages, or withhold details.

    Keyword arguments follow pydantic_core.ValidationError.errors
    (pydantic-core==2.50.5, pydantic_core/_pydantic_core/__init__.pyi:750-763).
    """
    try:
        items = errors_fn(include_url=False, include_input=False, include_context=False)
    except Exception:  # noqa: BLE001 - any incompatible or failing errors() falls back to withheld text
        return VALIDATION_WITHHELD
    if not isinstance(items, list) or not items:
        return VALIDATION_WITHHELD
    formatted: list[str] = []
    for index in range(len(items)):
        rendered = _format_validation_item(items[index])
        if rendered is None:
            return VALIDATION_WITHHELD
        formatted.append(rendered)
    return "validation failed: " + "; ".join(formatted)


def _validation_text(exc: BaseException) -> str | None:
    """Walk exc, then __cause__ (else __context__), at most MAX_CAUSES links, for a callable errors()."""
    current: BaseException | None = exc
    for _ in range(MAX_CAUSES + 1):
        if current is None:
            return None
        try:
            errors_fn = getattr(current, "errors", None)
        except Exception:  # noqa: BLE001 - broken descriptor on an exception falls back to withheld text
            return VALIDATION_WITHHELD
        if callable(errors_fn):
            return _format_validation_errors(errors_fn)
        current = current.__cause__ if current.__cause__ is not None else current.__context__
    return None


def _raw_arg_error(name: object, arguments: object) -> str | None:
    """Refuse a raw get_events limit before FastMCP/Pydantic lax coercion.

    FastMCP disables jsonschema input validation and validates arguments with a
    default lax Pydantic BaseModel (mcp==1.30.0: mcp/server/fastmcp/server.py:324,359-362,
    mcp/server/fastmcp/utilities/func_metadata.py:83-85,106-108,277-281;
    pydantic==2.14.4: pydantic/main.py:748-800), coercing booleans and numeric
    strings to int/float before the tool wrapper runs.
    """
    if not isinstance(arguments, Mapping):
        return None
    if name == "get_events" and "limit" in arguments and _bad_limit(arguments["limit"]):
        return EVENTS_LIMIT_ERR
    return None


def _raw_tool_result(server: object, name: object, text: str):
    """Convert a pre-validation refusal string the way FastMCP converts a tool text return."""
    manager = getattr(server, "_tool_manager", None)
    if manager is None:
        return text
    tool = manager.get_tool(name) if isinstance(name, str) else None
    return None if tool is None else tool.fn_metadata.convert_result(text)


def masking_server(base: type, home_re: HomePattern, shutdown: Shutdown | None = None) -> type:
    """Return a subclass of base checking raw args before coercion and masking every error text."""

    class MaskingServer(base):
        """Server subclass checking raw tool args and masking exceptions raised before wrappers."""

        async def run_stdio_async(self) -> None:
            """Use the pinned SDK stdio transport with independently observed input."""
            from mcp.server.stdio import stdio_server

            if shutdown is None:
                await super().run_stdio_async()
                return
            stdin = StdinLines(sys.stdin.fileno(), shutdown)
            async with stdio_server(stdin=stdin) as (read_stream, write_stream):
                await self._mcp_server.run(
                    read_stream, write_stream, self._mcp_server.create_initialization_options()
                )

        async def call_tool(self, name, arguments):
            """Refuse non-strict raw numeric args, else await super().call_tool with masked errors."""
            raw_err = _raw_arg_error(name, arguments)
            if raw_err is not None:
                converted = _raw_tool_result(self, name, mask(raw_err, home_re))
                if converted is not None:
                    return converted
            try:
                return await super().call_tool(name, arguments)
            except Exception as exc:  # noqa: BLE001 - mask validation and dispatch errors before MCP serialises them
                if pinlib.os_error_cause(exc) is not None:
                    raise RuntimeError(f"fae launcher tool: {pinlib.error_kind(exc)}") from None
                detail = _validation_text(exc)
                text = f"Error executing tool {name}: {detail}" if detail is not None else mask_exception(exc, home_re)
                raise RuntimeError(mask(text, home_re)) from None

        async def get_prompt(self, name, arguments=None):
            """Reject the unused prompt method with a fixed, input-free message."""
            raise ValueError("This server serves no prompts")

        async def read_resource(self, uri):
            """Reject the unused resource method with a fixed, input-free message."""
            raise ValueError("This server serves no resources")

    return MaskingServer


class MaskLog(logging.Filter):
    """Redact interpolated messages, including exception and stack text, before emission."""

    def __init__(self, home_re: HomePattern) -> None:
        """Use the same home and Steam masking as the protocol responses."""
        super().__init__()
        self.home_re = home_re

    def filter(self, record: logging.LogRecord) -> bool:
        """Replace raw message fields with masked text and retain the record."""
        if isinstance(record.args, Mapping):
            record.args = {key: _mask_string(value, self.home_re) for key, value in record.args.items()}
        elif record.args:
            record.args = tuple(_mask_string(value, self.home_re) for value in record.args)
        if isinstance(record.msg, BaseException):
            record.msg = mask_exception(record.msg, self.home_re)
        fields = [record.getMessage()]
        if record.exc_info:
            _, exc, trace = record.exc_info
            for _ in range(MAX_ERROR_PARTS):
                if trace is None:
                    break
                code = trace.tb_frame.f_code
                fields.append(f'  File "{code.co_filename}", line {trace.tb_lineno}, in {code.co_name}')
                trace = trace.tb_next
            if exc is not None:
                fields.append(f"{type(exc).__name__}: {_exception_text(exc, self.home_re, include_masked_text=True)}")
        elif record.exc_text:
            fields.append(record.exc_text)
        if record.stack_info:
            fields.append(record.stack_info)
        record.msg = mask("\n".join(fields), self.home_re)
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


@contextlib.contextmanager
def mask_logs(home_re: HomePattern) -> Iterator[None]:
    """Filter root handlers before SDK construction and throughout stdio shutdown."""
    root = logging.getLogger()
    level = root.level
    own = logging.StreamHandler() if not root.handlers else None
    if own is not None:
        root.addHandler(own)
        root.setLevel(logging.INFO)
    handlers = tuple(root.handlers)
    redactor = MaskLog(home_re)
    for handler in handlers:
        handler.addFilter(redactor)
    try:
        yield
    finally:
        for handler in handlers:
            handler.removeFilter(redactor)
        if own is not None:
            root.removeHandler(own)
            root.setLevel(level)
            own.close()


class _ToolAdmission:
    """Track running and waiting calls for one dispatch queue on the event-loop thread."""

    def __init__(self, limit: int) -> None:
        """Set the number of calls the queue can admit."""
        self.limit = limit
        self.outstanding = 0

    def reserve(self) -> None:
        """Reject a new call immediately if all slots are already reserved."""
        if self.outstanding >= self.limit:
            raise RuntimeError(TOOL_BUSY)
        self.outstanding += 1

    def release(self) -> None:
        """Free a slot when a waiting call is cancelled or its worker returns."""
        self.outstanding -= 1


async def _tool_call(call: Callable, executor, admission: _ToolAdmission, workers: asyncio.Semaphore | None):
    """Keep both reservations until the actual worker finishes, including after request cancellation."""
    loop = asyncio.get_running_loop()
    admission.reserve()
    try:
        if workers is not None:
            await asyncio.wait_for(workers.acquire(), TOOL_WAIT_S)
    except BaseException:
        admission.release()
        raise

    def release() -> None:
        """Return the worker permit, if held, along with the outstanding slot."""
        if workers is not None:
            workers.release()
        admission.release()

    def worker_done(_worker) -> None:
        """Release on the event-loop thread, unless it has already shut down."""
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(release)

    try:
        worker = executor.submit(call)
    except BaseException:
        release()
        raise
    worker.add_done_callback(worker_done)
    return await asyncio.wait_for(asyncio.wrap_future(worker), TOOL_WAIT_S)


def _async_tool(fn: Callable, executor, admission: _ToolAdmission, workers: asyncio.Semaphore | None) -> Callable:
    """Wrap one sync tool in a coroutine with bounded executor admission."""

    @functools.wraps(fn)
    async def adapter(*args, **kwargs):
        """Await the tool, leaving a running worker in charge of its own locks."""
        return await _tool_call(functools.partial(fn, *args, **kwargs), executor, admission, workers)

    return adapter


def async_tools(tools: dict[str, Callable], executor, mailbox: Set[str] = frozenset()) -> dict[str, Callable]:
    """Cap outstanding calls and keep an independent queue and worker permit for read_log."""
    admission = _ToolAdmission(TOOL_CALL_CAP)
    mailbox_workers = asyncio.Semaphore(TOOL_WORKERS - 1)
    queues = {"read_log": (_ToolAdmission(LOG_CALL_CAP), asyncio.Semaphore(1))}
    return {
        name: _async_tool(fn, executor, *queues.get(name, (admission, mailbox_workers if name in mailbox else None)))
        for name, fn in tools.items()
    }


def _served_mod_ops(fn: Callable) -> Callable:
    """Publish the guarded actions and required path as the FastMCP signature."""

    async def mod_ops(action: ModAction, path: str) -> str:
        """Use desc or validate with a mod folder, or placeable_validate with a placeable XML path."""
        return await fn(action=action, path=path)

    return mod_ops


def register(server, tools: dict[str, Callable], annotations, log_annotations) -> list[str]:
    """Register exactly the allow-list on server; refuse any other tool set."""
    extra, missing = sorted(set(tools) - set(ALLOW)), sorted(set(ALLOW) - set(tools))
    if extra or missing:
        raise LaunchError(f"tool set differs from the allow-list: {len(extra)} extra, {len(missing)} missing")
    names = sorted(tools)
    for name in names:
        hints = log_annotations if name == "read_log" else annotations
        tool = _served_mod_ops(tools[name]) if name == "mod_ops" else tools[name]
        server.tool(name=name, annotations=hints)(tool)
    return names


def _exception_text(exc: BaseException, home_re: HomePattern, *, include_masked_text: bool = False) -> str:
    """Describe ordinary errors and group leaves in a bounded list without their tracebacks."""
    pending = [exc]
    parts = []
    for _ in range(MAX_ERROR_PARTS):
        if not pending:
            break
        current = pending.pop()
        if include_masked_text:
            parts.append(mask_exception(current, home_re) or type(current).__name__)
        elif isinstance(current, (LaunchError, pinlib.PinError)):
            parts.append(pinlib.checked_diagnostic(current))
        else:
            parts.append(pinlib.error_kind(current))
        # Both the Python 3.11 group and the pinned 3.10 backport expose this tuple.
        children = getattr(current, "exceptions", ())
        if isinstance(children, tuple):
            pending.extend(reversed(children[:MAX_ERROR_PARTS]))
    return ": ".join(parts)


def _print_failure(detail: str, home_re: HomePattern) -> None:
    """Mask a launcher diagnostic and keep it on one stderr line."""
    try:
        line = " ".join(mask(detail, home_re).splitlines())
    except Exception:  # noqa: BLE001 - malformed diagnostics must not escape the reporting boundary
        line = "diagnostic unavailable"
    with contextlib.suppress(OSError, ValueError):
        print(f"ge-mcp launch: {line}", file=sys.stderr)


def _fail(exc: BaseException, home_re: HomePattern) -> int:
    """Report one launcher failure and return its exit status."""
    try:
        if pinlib.os_error_cause(exc) is not None:
            detail = (pinlib.checked_diagnostic(exc) if isinstance(exc, (LaunchError, pinlib.PinError))
                      else pinlib.error_kind(exc))
        else:
            detail = _exception_text(exc, home_re)
    except Exception:  # noqa: BLE001 - malformed exceptions must not escape the reporting boundary
        detail = type(exc).__name__
    _print_failure(detail, home_re)
    return 1


def _install_exception_hooks(home_re: HomePattern | None = None) -> None:
    """Mask uncaught exceptions on the main thread and on launcher background threads."""

    def report(_kind, exc: BaseException, _traceback) -> None:
        """Use the startup pattern, or a lexical fallback if startup has yet to resolve it."""
        startup_pattern = home_re if home_re is not None else _diagnostic_home()
        try:
            detail = _exception_text(exc, startup_pattern, include_masked_text=True)
        except Exception:  # noqa: BLE001 - malformed exceptions must not escape the hook
            detail = type(exc).__name__
        _print_failure(detail, startup_pattern)

    def report_thread(args: threading.ExceptHookArgs) -> None:
        """Mask an uncaught thread exception while keeping the default silence for SystemExit."""
        if not isinstance(args.exc_value, SystemExit):
            report(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = report
    threading.excepthook = report_thread


def _set_editor_env(appdata: Path, game: Path | None) -> None:
    """Set the upstream variables from the FAE_GE_* ones before any upstream import."""
    os.environ["GE_APPDATA"] = str(appdata)
    if game is None:
        os.environ.pop("GE_GAME_DIR", None)
    else:
        os.environ["GE_GAME_DIR"] = str(game)


def _server_tools(
    appdata: Path, home: Path, helpers: bytes, shutdown: Shutdown, home_re: HomePattern
) -> tuple[dict[str, Callable], set[str]]:
    """Load the pin and compose the production mailbox, scene and history guards."""
    tools, _ = load_tools(ALLOW, home_re)
    prefix, lock = find_prefix(appdata), appdata / MAILBOX_LOCK
    original = upstream_bridge(home_re)
    mailbox = mailbox_tools(tools, original) | LIVE_SCENE_TOOLS
    patch_reply_wait(original, shutdown)
    patch_reply_wait(tools["viewport_screenshot"], shutdown)
    serialized = mailbox_bridge(original, lock, shutdown=shutdown)
    hooked = scene_bridge(shot_bridge(serialized, appdata, prefix), prefix, home, ROOT)
    patch_bridges(original, lambda _original: hooked)
    patch_helpers(helpers, hooked)
    for name in LIVE_SCENE_TOOLS:
        tools[name] = scene_data(tools[name], serialized, hooked)
    history = SceneHistory(serialized, appdata, prefix, home, ROOT,
                           log_bridge=functools.partial(serialized, busy_s=LOG_BUSY_S))
    built = build(tools, prefix, home, ROOT, shot_lock=appdata / SHOT_LOCK, home_re=home_re,
                  history=history, shutdown=shutdown)
    return built, mailbox | {"read_log"}


def _mcp_server(lifetime: contextlib.ExitStack, home_re: HomePattern) -> tuple:
    """Import the MCP dependency only after verifying the completed sync under its lock."""
    expected = ROOT / ".cache" / "ge-mcp" / "venv"
    try:
        same = os.path.samefile(sys.prefix, expected)
    except OSError as exc:
        raise LaunchError(f"{VENV_REQUIRED}: {pinlib.error_kind(exc)}") from exc
    if not same:
        raise LaunchError(VENV_REQUIRED)
    try:
        cache = expected.resolve(strict=True).parent
        lifetime.enter_context(file_lock(cache / SYNC_LOCK, 0, shared=True))
        verify_requirements(ROOT, cache)
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except LockBusy as exc:
        raise LaunchError(f"cannot start the ge-mcp venv: {exc.diagnostic}") from exc
    except (OSError, ImportError) as exc:
        raise LaunchError(f"cannot start the ge-mcp venv: {pinlib.error_kind(exc)}") from exc
    return FastMCP, ToolAnnotations


def main(*, install_hooks: bool = False) -> int:
    """Check env and pin, load the allow-listed tools, serve them over stdio."""
    home_re = None
    try:
        startup = read_startup_home()
        if startup is not None:
            home, home_re = startup
        if error := home_start_error(home_re, program="launcher"):
            print(error, file=sys.stderr)
            return 1
        if install_hooks:
            _install_exception_hooks(home_re)
        with contextlib.ExitStack() as lifetime:
            appdata, game = require_env(os.environ)
            pin = pinlib.load_pin(HERE / "pin.json")
            pinlib.verify_tree(CHECKOUT, pin)
            helpers = helper_snapshot(CHECKOUT, pin)
            with mask_logs(home_re):
                FastMCP, ToolAnnotations = _mcp_server(lifetime, home_re)
                _set_editor_env(appdata, game)
                _serve(appdata, home, pin, helpers, FastMCP, ToolAnnotations, home_re)
    except Exception as exc:  # noqa: BLE001 - all launcher failures go through the masking boundary
        return _fail(exc, home_re if home_re is not None else _diagnostic_home())
    return 0


def _serve(
    appdata: Path, home: Path, pin: dict, helpers: bytes, FastMCP: type, ToolAnnotations: type, home_re: HomePattern
) -> None:
    """Run stdio and finish shutdown while imports and dependencies are still protected."""
    shutdown = Shutdown()
    with snapshot_imports(CHECKOUT, pin):
        executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=TOOL_WORKERS, thread_name_prefix="ge-mcp-tool"
        )
        try:
            built, mailbox = _server_tools(appdata, home, helpers, shutdown, home_re)
            server = masking_server(FastMCP, home_re, shutdown)("ge-mcp")
            read_only = dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
            hints = ToolAnnotations(**read_only, idempotentHint=True)
            log_hints = ToolAnnotations(**read_only, idempotentHint=False)
            register(server, async_tools(built, executor, mailbox), hints, log_hints)
            server.run(transport="stdio")
        finally:
            shutdown.join(executor)
            shutdown.publish_completion(shutdown.finished)


if __name__ == "__main__":
    _install_exception_hooks()
    sys.exit(main(install_hooks=True))

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/ge_mcp/editor.py and the autoload wrapper, without an editor or systemd.

A temporary folder holds a repo root with a fake pinned checkout, a fake
Wine prefix (AppData folder, editor.exe, a Z: link to /), a fake home with
two Steam libraries and a bullshift-owned scene. systemctl and systemd-run go
through a fake runner that prints the state words systemd prints; the wait
loop gets a fake sleep and clock that write the editor log.

Classes: positive (install copies the pinned bytes, start rotates the log,
builds the unit argv and returns the fresh armed line, stop runs without a
pin), negative (tampered checkout, foreign scenes, a running unit, missing
scripts, a stopped loop, a held lifecycle lock, a systemctl query without
a state word, failed systemd calls are refused; a failed, interrupted or terminated start
stops the unit), boundary (wrapper header, symlinked scripts, the log size cap, the
wait deadline, armed lines from before the start, the library cap,
argument limits). NewScene covers scene --new on all three: a fresh checkout
gets the skeleton in the editor-saved shape without Export; an existing file,
a symlink at the name, bad and device names, a symlinked or misplaced scene
folder and a failed write are refused; 1, 64 and 65 character names. Tests
that need a symlink skip with the reason where the
platform or user may not create one.
"""

from __future__ import annotations

import ast
import concurrent.futures
import contextlib
import errno
import io
import json
import math
import os
import pathlib
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import lua_spec
from tool_loader import ROOT, load_tool

editor = load_tool("tools/ge_mcp/editor.py")
pinlib = editor.pinlib

VERSION = "10.0.14"
POLLER = "-- poller fixture\nprint('[GE-MCP] bridge armed')\n"
PROTON_SCRIPT = "#!/bin/sh\n"
FILES = {"LICENSE": "MIT fixture\n", "lua/ge_mcp_poller.lua": POLLER, "ge_mcp/__init__.py": ""}
OLD_ARMED = "[GE-MCP] bridge armed. listener id=1  loop playing=true"
NEW_ARMED = "[GE-MCP] bridge armed. listener id=7  loop playing=true"
STOPPED = "[GE-MCP] bridge armed. listener id=8  loop playing=false"
FIXTURE_BIN = pathlib.Path(tempfile.gettempdir(), "bullshift-fixture-bin").absolute()
UMU = str(FIXTURE_BIN / "umu-run")
ENV = str(FIXTURE_BIN / "env")
WHICH = {"umu-run": UMU, "env": ENV}
NAME_RULE = "the scene name must be 1 to 64 ASCII letters, digits, _ or -, starting with a letter or digit"
BIG = 9 * 1024 * 1024
WINE_PATHS = unittest.skipUnless(
    os.name == "posix", "Wine Z: paths map a POSIX host path; a native Windows path keeps its own drive letter")
NO_BUS = "Failed to connect to user scope bus via local transport: No such file or directory"


def always_alive() -> str:
    """Stand in for the unit state query: the editor unit stays active."""
    return "active"


def _capture_call(fn, arg, outcome: list) -> None:
    """Call ``fn(arg)`` and append ``("ok", result)`` or the raised Exception to ``outcome``."""
    try:
        outcome.append(("ok", fn(arg)))
    except Exception as exc:
        outcome.append(exc)


FIFO_WAKE_POLL_S = 0.01


def _wake_fifo_reader(path: pathlib.Path, timeout_s: float) -> bool:
    """Open ``path`` non-blocking for writing to wake a FIFO reader, retrying ENXIO up to ``timeout_s``."""
    nonblock = getattr(os, "O_NONBLOCK", 0)
    if not nonblock:
        return False
    flags = os.O_WRONLY | nonblock
    budget = max(0.0, timeout_s)
    deadline = time.monotonic() + budget
    for _ in range(math.ceil(budget / FIFO_WAKE_POLL_S) * 2 + 2):
        try:
            fd = os.open(path, flags)
        except OSError as exc:
            if exc.errno != errno.ENXIO:
                return False
        else:
            with contextlib.suppress(OSError):
                os.close(fd)
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(FIFO_WAKE_POLL_S, remaining))
    return False


def _release_fifo_threads(path: pathlib.Path, threads: list[threading.Thread], timeout_s: float = 2.0) -> None:
    """Wake any reader thread still blocked on ``path`` and join every thread within ``timeout_s``."""
    for index in range(len(threads)):
        if threads[index].is_alive():
            _wake_fifo_reader(path, timeout_s)
        threads[index].join(timeout=timeout_s)


def write_files(base: pathlib.Path, files: dict) -> None:
    """Write each relative path in ``files`` under ``base`` as UTF-8 bytes, so no host rewrites line endings."""
    for rel, body in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8"))


def make_pin(checkout: pathlib.Path, files: dict) -> dict:
    """Build a pin over ``files`` in the fake checkout, the way fetch.py pins upstream."""
    pinned = {rel: {"sha256": pinlib.sha256_file(checkout / rel), "size": (checkout / rel).stat().st_size}
              for rel in sorted(files)}
    return {"schema": 1, "name": "ge-mcp", "commit": "ab" * 20, "files": pinned,
            "license": {"spdx": "MIT", "file": "LICENSE", "sha256": pinned["LICENSE"]["sha256"]}}


def make_symlink(link: pathlib.Path, target: pathlib.Path) -> str | None:
    """Create ``link`` pointing at ``target``; return None, or the reason this platform or user cannot."""
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError) as exc:
        return f"cannot create a symlink here ({type(exc).__name__}: {exc})"
    return None


def vdf(paths) -> str:
    """Render a libraryfolders.vdf that lists ``paths`` as Steam libraries."""
    rows = "".join(f'  "{index}"\n  {{\n    "path"    "{path}"\n  }}\n' for index, path in enumerate(paths))
    return '"libraryfolders"\n{\n' + rows + "}\n"


def failed_start_calls() -> list[tuple[list[str], float]]:
    """Return the unit calls of a start that never arms: version, check, start, one poll, check, stop, check."""
    return [
        (["systemd-run", "--version"], 2.0),
        (["systemctl", "--user", "is-active"], 2.0),
        (["systemd-run", "--user", "--quiet"], 2.0),
        (["systemctl", "--user", "is-active"], 1.0),
        (["systemctl", "--user", "is-active"], editor.SYSTEMCTL_TIMEOUT),
        (["systemctl", "--user", "stop"], editor.SYSTEMCTL_TIMEOUT),
        (["systemctl", "--user", "is-active"], editor.SYSTEMCTL_TIMEOUT),
    ]


class Units:
    """Fake systemctl / systemd-run that records every call.

    is-active prints the state word systemd prints ("active", or "inactive"
    with rc 3). With ``no_bus`` every systemctl call fails the way it does
    without a user bus: nothing on stdout, rc 1.
    """

    def __init__(self, active: bool = False, stop_works: bool = True, run_rc: int = 0,
                 no_bus: bool = False, stop_rc: int = 0) -> None:
        """Set the unit state, the stop behaviour and the systemd-run exit code the fake answers with."""
        self.active, self.stop_works, self.run_rc = active, stop_works, run_rc
        self.no_bus, self.stop_rc = no_bus, stop_rc
        self.run_rc_kills = False
        self.systemd = 262
        self.systemctl_version = 262
        self.calls: list[tuple[list[str], float]] = []

    def __call__(self, argv, cwd, timeout):
        """Record the call and answer --version, is-active, stop or systemd-run; anything else is rc 99."""
        self.calls.append((list(argv), timeout))
        if argv[1:] == ["--version"] and argv[0] in ("systemd-run", "systemctl"):
            number = self.systemd if argv[0] == "systemd-run" else self.systemctl_version
            return (0, f"systemd {number} ({number}.1-1-arch)\n+PAM +AUDIT\n", "")
        if self.no_bus and argv[0] == "systemctl":
            return (1, "", NO_BUS)
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return (0, "active\n", "") if self.active else (3, "inactive\n", "")
        if argv[:3] == ["systemctl", "--user", "stop"]:
            if self.stop_rc:
                return (self.stop_rc, "", "stop refused")
            self.active = self.active and not self.stop_works
            return (0, "", "")
        if argv[0] == "systemd-run":
            self.active = self.run_rc == 0 and not self.run_rc_kills
            return (self.run_rc, "", "unit failed" if self.run_rc else "")
        return (99, "", "unexpected command")

    def heads(self) -> list[str]:
        """Return the first three words of every recorded command."""
        return [" ".join(argv[:3]) for argv, _ in self.calls]


class TimeoutOnRun(Units):
    """systemd-run starts the unit, then times out on the client side."""

    def __call__(self, argv, cwd, timeout):
        """Mark the unit active and raise TimeoutExpired for systemd-run; else as Units."""
        if argv[0] == "systemd-run" and argv[1:] != ["--version"]:
            self.calls.append((list(argv), timeout))
            self.active = True
            raise subprocess.TimeoutExpired(argv, timeout)
        return super().__call__(argv, cwd, timeout)


class NoStateAfterRun(Units):
    """systemd-run starts the unit; every later is-active query fails without a state word."""

    def __call__(self, argv, cwd, timeout):
        """Answer is-active with the no-bus failure once systemd-run ran; else as Units."""
        started = any(call[0][0] == "systemd-run" and call[0][1:] != ["--version"] for call in self.calls)
        if started and argv[:3] == ["systemctl", "--user", "is-active"]:
            self.calls.append((list(argv), timeout))
            return (1, "", NO_BUS)
        return super().__call__(argv, cwd, timeout)


class _UnexpectedSigterm(BaseException):
    """Raised if the caller's SIGTERM handler is invoked during start."""


class SigtermOnCleanup(Units):
    """systemd-run starts the unit; the first cleanup query inside an except handler sends SIGTERM."""

    def __init__(self) -> None:
        """Start with no cleanup signal sent yet."""
        super().__init__()
        self.signal_index: int | None = None

    def __call__(self, argv, cwd, timeout):
        """Answer as Units, and send SIGTERM on the first is-active after systemd-run during cleanup."""
        started = any(call[0][0] == "systemd-run" and call[0][1:] != ["--version"] for call in self.calls)
        answer = super().__call__(argv, cwd, timeout)
        if (started and self.signal_index is None
                and argv[:3] == ["systemctl", "--user", "is-active"]
                and sys.exc_info()[1] is not None):
            self.signal_index = len(self.calls) - 1
            os.kill(os.getpid(), signal.SIGTERM)
        return answer


class StateUnits(Units):
    """Fake runner whose active unit reports a chosen systemd state word until stopped."""

    def __init__(self, state_word: str = "active") -> None:
        """Start inactive; once systemd-run succeeds, report ``state_word`` until stop."""
        super().__init__()
        self.state_word = state_word

    def __call__(self, argv, cwd, timeout):
        """Answer is-active with ``self.state_word`` while active; else delegate to Units."""
        if argv[:3] == ["systemctl", "--user", "is-active"] and self.active:
            self.calls.append((list(argv), timeout))
            rc = 0 if self.state_word in ("active", "reloading", "refreshing") else 3
            return (rc, f"{self.state_word}\n", "")
        return super().__call__(argv, cwd, timeout)


class Sleeper:
    """Fake sleep and clock: each sleep moves the clock; call number ``at`` appends ``line`` to the log.

    ``then`` runs right after that write, for a change during the start.
    """

    def __init__(self, log: pathlib.Path | None = None, line: str = "", at: int = 1, then=None) -> None:
        """Set the log, the line to write, the call number that writes it and the follow-up."""
        self.log, self.line, self.at, self.then = log, line, at, then
        self.calls = 0
        self.now = 0.0
        self.slept: list[float] = []

    def clock(self) -> float:
        """Return the fake time: the sum of every sleep so far."""
        return self.now

    def __call__(self, seconds: float) -> None:
        """Count the call and move the clock; on call ``at`` append the line, then run the follow-up."""
        self.calls += 1
        self.slept.append(seconds)
        self.now += seconds
        if self.calls != self.at:
            return
        if self.log is not None:
            with self.log.open("a", encoding="utf-8") as handle:
                handle.write(self.line + "\n")
        if self.then is not None:
            self.then()

    def ctx(self) -> dict:
        """Return the sleep and clock entries wait_armed reads from the command context."""
        return {"sleep": self, "clock": self.clock}


class Fixture(unittest.TestCase):
    """Repo root with a pinned checkout, a Wine prefix, a home with two Steam libraries, a scene."""

    def setUp(self) -> None:
        """Build the repo root, pinned checkout, Wine prefix, Steam home, scene and old log."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = pathlib.Path(self.tmp.name).resolve()
        self.root = self.base / "repo"
        self.checkout = editor.fetch.checkout_dir(self.root)
        write_files(self.checkout, FILES)
        self.pin = make_pin(self.checkout, FILES)
        write_files(self.root, {"tools/ge_mcp/pin.json": json.dumps(self.pin, indent=2) + "\n"})
        self.prefix = self.base / "prefix"
        local = self.prefix / "drive_c" / "users" / "u" / "AppData" / "Local"
        self.appdata = local / f"GIANTS Editor 64bit {VERSION}"
        self.appdata.mkdir(parents=True)
        (self.prefix / "dosdevices").mkdir()
        self.no_symlink = make_symlink(self.prefix / "dosdevices" / "z:", pathlib.Path("/"))
        self.exe = self.prefix / "drive_c" / "Program Files" / "GIANTS Software" / f"GIANTS_Editor_{VERSION}" / "editor.exe"
        write_files(self.exe.parent, {"editor.exe": "MZ"})
        self.home = self.base / "home"
        self.proton = self.base / "lib2" / "steamapps" / "common" / "Proton 10.0"
        write_files(self.proton, {"proton": PROTON_SCRIPT})
        write_files(self.home, {".steam/root/steamapps/libraryfolders.vdf": vdf([self.base / "lib1", self.base / "lib2"])})
        self.scene = self.root / ".cache" / "bullshift-scenes" / "s.i3d"
        write_files(self.scene.parent, {"s.i3d": "<i3D/>\n"})
        self.log = self.appdata / editor.LOG_NAME
        self.log.write_text(f"old line\n{OLD_ARMED}\n", encoding="utf-8")
        self.env = {"BULLSHIFT_GE_APPDATA": str(self.appdata), "DISPLAY": ":0", "BULLSHIFT_PLANTED_SECRET": "planted"}
        self.runtime = self.base / "run"
        self.runtime.mkdir()

    def symlink(self, link: pathlib.Path, target: pathlib.Path) -> None:
        """Create a symlink, or skip the test with the reason this platform or user cannot."""
        reason = make_symlink(link, target)
        if reason is not None:
            self.skipTest(reason)

    def main(self, argv, run=None, sleep=None, env=None, home=None) -> tuple[int, dict]:
        """Run editor.main with the fakes and return its exit code and JSON report; keep the raw text in self.raw."""
        out = io.StringIO()
        sleep = Sleeper() if sleep is None else sleep
        with contextlib.redirect_stdout(out), mock.patch.object(editor.shutil, "which", side_effect=WHICH.get):
            rc = editor.main(argv, environ=self.env if env is None else env, root=self.root,
                             run=run or Units(), sleep=sleep, home=home or self.home, clock=sleep.clock,
                             runtime=self.runtime)
        self.raw = out.getvalue()
        return rc, json.loads(self.raw)

    def install(self) -> None:
        """Run editor.py install and require exit 0."""
        self.assertEqual(self.main(["install"])[0], 0)

    def start(self, run, sleep, *extra) -> tuple[int, dict]:
        """Run editor.py start on the fixture scene with a 10 s wait; skip where the Z: link is missing."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        return self.main(["start", "--scene", str(self.scene), "--wait", "10", *extra], run=run, sleep=sleep)


class Wrapper(unittest.TestCase):
    TEXT = editor.WRAPPER.read_text(encoding="utf-8")

    def test_header_marks_always_loaded_and_hidden(self) -> None:
        """The wrapper header loads it at editor start, hides it from the menu and carries the licence."""
        for line in ("-- AlwaysLoaded: yes", "-- Hide: yes", "-- Name:bullshift GE-MCP autoload",
                     "-- SPDX-" + "License-Identifier: EUPL-1.2"):  # split so reuse lint skips it
            self.assertIn(line + "\n", self.TEXT)

    def test_sources_only_the_pinned_poller(self) -> None:
        """The wrapper names one .lua file, the pinned poller, and sources it in one place."""
        self.assertEqual(re.findall(r'"([^"]+\.lua)"', self.TEXT), [pathlib.Path(editor.POLLER_REL).name])
        self.assertEqual(self.TEXT.count("source("), 1)

    def test_one_guarded_scene_open_listener(self) -> None:
        """The wrapper registers one scene-open listener, guarded against a second load."""
        self.assertEqual(self.TEXT.count("addEventListener("), 1)
        self.assertIn("HookType.ON_FILE_OPEN", self.TEXT)
        self.assertIn('rawget(_G, "__bullshiftGeMcpOpenHandle") ~= nil', self.TEXT)

    def test_arms_nothing_while_loading(self) -> None:
        """No top-level statement arms or sources the poller; only the scene-open listener does."""
        top = [line for line in self.TEXT.splitlines() if line and not line[0].isspace() and not line.startswith("--")]
        self.assertFalse([line for line in top if "bullshiftGeMcpArm(" in line and "function" not in line or "source(" in line])
        self.assertIn("addEventListener(HookType.ON_FILE_OPEN, bullshiftGeMcpArm)", self.TEXT)

    def test_never_touches_the_mailbox(self) -> None:
        """The wrapper never opens files, reads the mailbox or runs loaded code itself."""
        for word in ("mcp_request", "mcp_response", "io.open", "loadstring", "dofile"):
            self.assertNotIn(word, self.TEXT)


class Install(Fixture):
    def test_appdata_version_refuses_a_trailing_newline(self) -> None:
        """The AppData name must match the complete version-bearing folder name."""
        appdata = self.appdata.with_name(self.appdata.name + "\n")
        with self.assertRaises(editor.EditorError) as caught:
            editor.editor_exe(self.prefix, appdata)
        self.assertEqual(str(caught.exception), "BULLSHIFT_GE_APPDATA folder name carries no editor version")

    def test_copies_pinned_bytes(self) -> None:
        """Install copies the pinned poller and the committed wrapper byte for byte, nothing else."""
        rc, report = self.main(["install"])
        self.assertEqual((rc, report["installed"]), (0, {"poller": "ok", "wrapper": "ok"}))
        scripts = self.appdata / "scripts"
        self.assertEqual((scripts / "ge_mcp_poller.lua").read_text(encoding="utf-8"), POLLER)
        self.assertEqual((scripts / editor.WRAPPER.name).read_bytes(), editor.WRAPPER.read_bytes())
        self.assertEqual(sorted(path.name for path in scripts.iterdir()), sorted(["ge_mcp_poller.lua", editor.WRAPPER.name]))

    def test_replaces_outdated_poller(self) -> None:
        """An installed poller that differs from the pin is reported and replaced."""
        write_files(self.appdata / "scripts", {"ge_mcp_poller.lua": "-- old\n"})
        self.assertEqual(editor.installed_state(self.appdata, self.pin)["poller"], "differs")
        self.install()
        self.assertEqual(editor.installed_state(self.appdata, self.pin), {"poller": "ok", "wrapper": "ok"})

    def test_tampered_checkout_writes_nothing(self) -> None:
        """A checkout that differs from the pin stops install before any script is written."""
        (self.checkout / editor.POLLER_REL).write_text(POLLER + "planted()\n", encoding="utf-8")
        rc, report = self.main(["install"])
        self.assertEqual(rc, 1)
        self.assertIn("checkout differs from pin.json", report["error"])
        self.assertFalse((self.appdata / "scripts").exists())

    def test_poller_install_uses_the_captured_bytes_once(self) -> None:
        """A source edit during installation cannot change the captured payload."""
        source = self.checkout / editor.POLLER_REL
        read = editor.launch._open_regular
        opened = []

        def capture(path):
            """Record each snapshot open."""
            handle = read(path)
            opened.append(path)
            return handle

        copy = editor._copy

        def swap_source(data, path):
            """Replace the source as the verified bytes are passed to the writer."""
            source.write_bytes(b"changed after capture")
            return copy(data, path)

        with mock.patch.object(editor.launch, "_open_regular", side_effect=capture), \
                mock.patch.object(editor, "_copy", side_effect=swap_source):
            self.install()
        self.assertEqual(opened, [source])
        self.assertEqual((self.appdata / "scripts" / source.name).read_bytes(), POLLER.encode())

    def test_install_refuses_snapshot_size_above_limit(self) -> None:
        """A malicious integer length is refused before reaching the file read."""
        self.pin["files"][editor.POLLER_REL]["size"] = 9223372036854775807
        write_files(self.root, {"tools/ge_mcp/pin.json": json.dumps(self.pin)})
        self.assertEqual(self.main(["install"]), (1, {
            "ok": False, "error": "checkout differs from pin.json: pinned snapshot exceeds its size limit",
        }))
        self.assertNotIn("OverflowError", self.raw)

    def test_bad_poller_digest_keeps_installed_bytes(self) -> None:
        """A same-size source with a bad digest leaves the previous poller installed."""
        self.install()
        source = self.checkout / editor.POLLER_REL
        source.write_bytes(b"x" * len(POLLER.encode()))
        rc, report = self.main(["install"])
        self.assertEqual(rc, 1)
        self.assertEqual((self.appdata / "scripts" / source.name).read_bytes(), POLLER.encode())
        self.assertEqual(report["error"], f"checkout differs from pin.json: {editor.POLLER_REL}: "
                                        "poller changed during verification")

    def test_pin_without_poller_refused(self) -> None:
        """A pin that does not list the poller is refused."""
        (self.checkout / editor.POLLER_REL).unlink()
        (self.checkout / editor.POLLER_REL).parent.rmdir()
        files = {rel: body for rel, body in FILES.items() if rel != editor.POLLER_REL}
        write_files(self.root, {"tools/ge_mcp/pin.json": json.dumps(make_pin(self.checkout, files))})
        rc, report = self.main(["install"])
        self.assertEqual(rc, 1)
        self.assertIn("does not list lua/ge_mcp_poller.lua", report["error"])

    def test_missing_appdata_refused(self) -> None:
        """Install without BULLSHIFT_GE_APPDATA is refused and names the variable."""
        rc, report = self.main(["install"], env={})
        self.assertEqual(rc, 1)
        self.assertIn("BULLSHIFT_GE_APPDATA", report["error"])

    def test_stale_game_dir_does_not_block(self) -> None:
        """A BULLSHIFT_GE_GAME_DIR that no longer exists blocks neither install nor status: only the launcher reads it."""
        self.env["BULLSHIFT_GE_GAME_DIR"] = str(self.base / "gone")
        self.assertEqual(self.main(["install"])[0], 0)
        rc, report = self.main(["status"])
        self.assertEqual((rc, report["scripts"]), (0, editor.INSTALLED))

    def test_symlinked_script_counts_as_missing(self) -> None:
        """A symlinked installed script counts as missing and is replaced by a regular file."""
        scripts = self.appdata / "scripts"
        scripts.mkdir()
        self.symlink(scripts / "ge_mcp_poller.lua", self.checkout / editor.POLLER_REL)
        self.assertEqual(editor.installed_state(self.appdata, self.pin)["poller"], "missing")
        self.install()
        self.assertFalse((scripts / "ge_mcp_poller.lua").is_symlink())

    def test_linked_scripts_folder_is_refused_before_any_write(self) -> None:
        """A scripts link to another folder is refused; nothing lands at the link target."""
        other = self.base / "other-editor-scripts"
        other.mkdir()
        self.symlink(self.appdata / "scripts", other)
        rc, report = self.main(["install"])
        self.assertEqual((rc, report["ok"]), (1, False))
        self.assertIn("link or not a folder", report["error"])
        self.assertEqual(list(other.iterdir()), [])

    def test_scripts_file_is_refused_and_a_plain_folder_installs(self) -> None:
        """A non-directory at scripts is refused; a missing or plain scripts folder installs both scripts."""
        scripts = self.appdata / "scripts"
        scripts.write_bytes(b"not a folder")
        rc, report = self.main(["install"])
        self.assertEqual((rc, report["ok"]), (1, False))
        self.assertEqual(scripts.read_bytes(), b"not a folder")
        scripts.unlink()
        self.assertEqual(self.main(["install"])[0], 0)
        self.assertEqual(self.main(["install"])[0], 0)
        self.assertEqual(editor.installed_state(self.appdata, self.pin), editor.INSTALLED)

    def test_copy_ignores_symlink_at_fixed_temp_name(self) -> None:
        """A symlink at <target>.bullshift-tmp leaves its outside target untouched while _copy writes target."""
        outside = self.base / "outside.lua"
        outside.write_bytes(b"outside bytes untouched\n")
        scripts = self.appdata / "scripts"
        scripts.mkdir()
        target = scripts / "ge_mcp_poller.lua"
        self.symlink(scripts / "ge_mcp_poller.lua.bullshift-tmp", outside)
        source = self.checkout / editor.POLLER_REL
        editor._copy(source.read_bytes(), target)
        self.assertEqual(outside.read_bytes(), b"outside bytes untouched\n")
        self.assertEqual(target.read_bytes(), source.read_bytes())
        self.assertFalse(target.is_symlink())

    def test_copy_cleans_temp_on_failure_and_sets_posix_mode(self) -> None:
        """A failed _copy leaves no *.bullshift-tmp entry or leaked fd, and POSIX installs use mode 0600."""
        folder = self.base / "stage"
        folder.mkdir()
        leaked: list[int] = []
        real_mkstemp = tempfile.mkstemp

        def track_mkstemp(*args, **kwargs):
            """Record the file descriptor mkstemp returns so the test can check it closed."""
            fd, raw = real_mkstemp(*args, **kwargs)
            leaked.append(fd)
            return fd, raw

        with mock.patch.object(editor.tempfile, "mkstemp", side_effect=track_mkstemp), \
                mock.patch.object(editor.os, "fdopen", side_effect=OSError("fdopen failed")), \
                self.assertRaisesRegex(OSError, r"fdopen failed\Z"):
            editor._copy(POLLER.encode(), folder / "ge_mcp_poller.lua")
        self.assertEqual(len(leaked), 1)
        with self.assertRaises(OSError):
            os.fstat(leaked[0])
        self.assertEqual([entry.name for entry in folder.iterdir() if entry.name.endswith(".bullshift-tmp")], [])
        self.install()
        if os.name == "posix":
            scripts = self.appdata / "scripts"
            for name in ("ge_mcp_poller.lua", editor.WRAPPER.name):
                with self.subTest(script=name):
                    self.assertEqual(stat.S_IMODE((scripts / name).stat().st_mode), 0o600)


class Start(Fixture):
    def test_start_filesystem_checks_use_deadline_worker(self) -> None:
        """Every installed-state and readiness-log reference goes into a deadline-bound partial."""
        module = ast.parse(pathlib.Path(editor.__file__).read_text(encoding="utf-8"))
        watched = {"installed_state", "armed_lines"}
        for function in module.body:
            if not isinstance(function, ast.FunctionDef) or function.name not in {"cmd_start", "wait_armed"}:
                continue
            names = {node for node in ast.walk(function) if isinstance(node, ast.Name) and node.id in watched}
            guarded = set()
            for node in ast.walk(function):
                match node:
                    case ast.Call(func=ast.Name(id="_read_before"), args=[ast.Call(
                        func=ast.Attribute(value=ast.Name(id="functools"), attr="partial"),
                        args=[ast.Name() as target, *_],
                    ), *_]) if target.id in watched:
                        guarded.add(target)
            self.assertEqual(names, guarded, f"{function.name}: installed script and log reads must use _read_before")
            expected = 2 if function.name == "cmd_start" else 1
            self.assertEqual(len(guarded), expected, function.name)

    def assert_stalled_start_read(self, owner, name: str, reply, prior: int, refusal: str) -> None:
        """Advance the clock at the stalled read and reacquire the lock before releasing the worker."""
        entered, release = threading.Event(), threading.Event()
        run, sleeper = Units(), Sleeper()
        future_type = concurrent.futures.Future

        def stalled(*_args):
            """Keep the worker inside the read until the fixture has checked the lock."""
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            entered.set()
            self.assertTrue(release.wait(timeout=10))
            return reply

        class DeadlineFuture(future_type):
            """Finish the caller's wait at the injected deadline while the read stays blocked."""

            def result(future, timeout=None):
                """Verify the lifecycle lock is held, then deliver the timed-out wait."""
                self.assertEqual(timeout, 2.0)
                self.assertTrue(entered.wait(timeout=3))
                with contextlib.ExitStack() as contender, self.assertRaises(editor.EditorError):
                    editor.hold_lifecycle(contender, self.runtime)
                sleeper.now = 2.0
                raise concurrent.futures.TimeoutError()

        stalled_result = DeadlineFuture()
        futures = [future_type() for _ in range(prior + 1)] + [stalled_result]
        with mock.patch.object(owner, name, side_effect=stalled), \
                mock.patch.object(editor.launch.concurrent.futures, "Future", side_effect=futures):
            try:
                result = self.main(["start", "--scene", str(self.scene), "--wait", "2"], run=run, sleep=sleeper)
                self.assertEqual(result, (1, {"ok": False, "error": refusal}))
                self.assertTrue(entered.is_set())
                self.assertFalse(stalled_result.done())
                with contextlib.ExitStack() as contender:
                    editor.hold_lifecycle(contender, self.runtime)
                    self.assertFalse(stalled_result.done())
                self.assertEqual(run.calls, [])
            finally:
                release.set()
                if entered.is_set():
                    self.assertEqual(future_type.result(stalled_result, timeout=3), reply)

    def test_stalled_pre_start_pin_times_out_and_releases_lock(self) -> None:
        """A stalled pin read refuses start without calling systemd."""
        self.assert_stalled_start_read(pinlib, "load_pin", self.pin, 0,
                                       "reading the editor pin timed out after 2 s; pass a longer --wait")

    def test_stalled_start_plan_times_out_and_releases_lock(self) -> None:
        """A stalled path resolution refuses start without calling systemd."""
        self.assert_stalled_start_read(editor, "start_plan", None, 1,
                                       "resolving editor start paths timed out after 2 s; pass a longer --wait")

    def test_stalled_pre_start_script_hash_times_out_and_releases_lock(self) -> None:
        """A stalled hash refuses start while the worker is still blocked."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.assert_stalled_start_read(editor, "installed_state", editor.INSTALLED, 2,
                                       "pre-start installed script check timed out after 2 s; pass a longer --wait")

    def test_future_timeout_returns_json_refusal(self) -> None:
        """A stub Future raises the futures timeout type, including on Python 3.10."""
        future = mock.Mock()
        future.result.side_effect = concurrent.futures.TimeoutError
        future.done.return_value = False
        run = Units()
        with mock.patch.object(editor.launch.concurrent.futures, "Future",
                               side_effect=[concurrent.futures.Future(), future]), \
                mock.patch.object(pinlib, "load_pin", return_value=self.pin):
            result = self.main(["start", "--scene", str(self.scene), "--wait", "2"], run=run)
        self.assertEqual(result, (1, {"ok": False, "error":
                                     "reading the editor pin timed out after 2 s; pass a longer --wait"}))
        future.result.assert_called_once_with(timeout=2.0)
        self.assertEqual(run.calls, [])

    def test_stalled_home_resolution_respects_command_deadline(self) -> None:
        """A stalled home read fails all four commands before any systemd call."""
        for argv, budget in ((["start", "--scene", "x", "--wait", "2"], 2), (["install"], editor.DEFAULT_WAIT),
                             (["stop"], editor.DEFAULT_WAIT), (["status"], editor.DEFAULT_WAIT)):
            with self.subTest(command=argv[0]):
                self._assert_stalled_home_resolution(argv, budget)

    def _assert_stalled_home_resolution(self, argv: list[str], budget: int) -> None:
        """Move the injected clock to the command deadline while the home worker is still stalled."""
        run, sleeper = Units(), Sleeper()
        entered, release = threading.Event(), threading.Event()
        real = editor.launch.resolve_startup_home
        pattern = real(self.home)
        future_type = concurrent.futures.Future

        def stalled(home):
            """Keep the resolver stalled until cleanup explicitly releases it."""
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            self.assertEqual(home, self.home)
            entered.set()
            release.wait()
            return pattern

        class DeadlineFuture(future_type):
            """Expire the caller's wait at the injected deadline."""

            def result(future, timeout=None):
                """Verify the read budget before expiring it without releasing the worker."""
                self.assertEqual(timeout, float(budget))
                self.assertTrue(entered.wait(timeout=3))
                sleeper.now = float(budget)
                raise concurrent.futures.TimeoutError()

        result = DeadlineFuture()
        with mock.patch.object(editor.launch, "resolve_startup_home", side_effect=stalled), \
                mock.patch.object(editor.launch.concurrent.futures, "Future", return_value=result):
            try:
                self.assertEqual(self.main(argv, run=run, sleep=sleeper), (
                    1, {"ok": False, "error": f"resolving the home folder timed out after {budget} s"},
                ))
                self.assertEqual(run.calls, [])
                self.assertFalse(result.done())
            finally:
                release.set()
                if entered.is_set():
                    self.assertIs(future_type.result(result, timeout=3), pattern)

    @unittest.skipUnless(os.name == "posix", "uses the POSIX HOME separator")
    def test_editor_refuses_raw_home_aliases(self) -> None:
        """Reject dots and empty interior components before dispatching, but accept a trailing slash."""
        base = self.base / "srv"
        home = base / "team" / "qa"
        home.mkdir(parents=True)
        for raw in (f"{base}/./team/qa", f"{base}/team/../team/qa", f"{base}//team/qa", f"{home}/"):
            output = io.StringIO()
            status = {"unit": "inactive", "scripts": {}, "last_armed": None}
            with self.subTest(raw=raw), contextlib.redirect_stdout(output), \
                    mock.patch.dict(os.environ, {"HOME": raw}), \
                    mock.patch.object(editor, "dispatch", return_value=status) as dispatch:
                rc = editor.main(["status"])
            if raw.endswith("/"):
                self.assertEqual((rc, json.loads(output.getvalue())), (0, {"ok": True, **status}))
                dispatch.assert_called_once()
            else:
                self.assertEqual((rc, json.loads(output.getvalue())), (1, {
                    "ok": False, "error": "The configured home must not contain '.', '..' or empty interior components",
                }))
                dispatch.assert_not_called()

    def test_home_resolution_just_before_deadline_uses_original_budget(self) -> None:
        """A home returned before the deadline proceeds with the remaining start budget."""
        run, sleeper = Units(), Sleeper()
        pattern = editor.launch.resolve_startup_home(self.home)

        class CompletionFuture(concurrent.futures.Future):
            """Expose the completed result just before the deadline on the injected clock."""

            def result(future, timeout=None):
                """Wait for the worker within the test watchdog, then advance the injected clock."""
                self.assertEqual(timeout, 2.0)
                value = super().result(timeout=3)
                sleeper.now = math.nextafter(2.0, 0.0)
                return value

        with mock.patch.object(editor.launch, "resolve_startup_home", return_value=pattern) as resolve, \
                mock.patch.object(editor.launch.concurrent.futures, "Future", return_value=CompletionFuture()), \
                mock.patch.object(editor, "dispatch", return_value={}) as dispatch:
            self.assertEqual(self.main(["start", "--scene", "x", "--wait", "2"], run=run, sleep=sleeper),
                             (0, {"ok": True}))
        args, ctx, deadline = dispatch.call_args.args
        self.assertEqual(args.command, "start")
        self.assertEqual(ctx["home"], self.home)
        self.assertEqual(deadline, 2.0)
        self.assertEqual(sleeper.now, math.nextafter(deadline, 0.0))
        resolve.assert_called_once_with(self.home)

    def test_unresolved_home_refuses_before_systemd(self) -> None:
        """Strict home resolution refuses a missing path before dispatch."""
        run = Units()
        self.assertEqual(self.main(["status"], home=self.home / "missing", run=run),
                         (1, {"ok": False, "error": "could not resolve the home folder"}))
        self.assertEqual(run.calls, [])

    def test_unit_argv_and_fresh_armed_line(self) -> None:
        """Start builds the unit argv with the prefix, Proton, display and scene, and returns the new armed line."""
        self.install()
        run = Units()
        rc, report = self.start(run, Sleeper(self.log, NEW_ARMED, at=2))
        self.assertEqual((rc, report["armed"], report["unit"]), (0, NEW_ARMED, editor.UNIT))
        argv = next(argv for argv, _ in run.calls if argv[:2] == ["systemd-run", "--user"])
        self.assertEqual(argv[:8], ["systemd-run", "--user", "--quiet", "--collect", "--expand-environment=no",
                                    f"--unit={editor.UNIT}", ENV, "-i"])
        self.assertIn(f"WINEPREFIX={self.prefix}", argv)
        self.assertIn(f"PROTONPATH={self.proton}", argv)
        self.assertIn("DISPLAY=:0", argv)
        self.assertEqual(argv[-3:], [UMU, str(self.exe), "Z:" + str(self.scene).replace("/", "\\")])
        self.assertFalse([word for word in argv if "PLANTED" in word or "BULLSHIFT_GE_APPDATA" in word or "--setenv" in word])
        self.assertEqual(
            [timeout for _, timeout in run.calls],
            [10.0, 10.0, 10.0, 8, 6, 6],
        )

    def test_unit_argv_keeps_dollar_signs_literal(self) -> None:
        """systemd-run gets --expand-environment=no, so a $ in a path or variable stays literal."""
        prefix = FIXTURE_BIN / "p$HOME"
        proton = FIXTURE_BIN / "q"
        exe = FIXTURE_BIN / "e"
        plan = {"env": ENV, "prefix": prefix, "proton": proton, "umu": UMU, "exe": exe, "scene_win": "Z:\\a${b}c"}
        self.assertTrue(all(os.path.isabs(str(plan[key])) for key in ("env", "umu", "prefix", "proton", "exe")))
        argv = editor.unit_argv(plan, {"DISPLAY": ":$0"})
        self.assertEqual(argv.index("--expand-environment=no"), 4)
        self.assertIn(f"WINEPREFIX={prefix}", argv)
        self.assertIn(f"PROTONPATH={proton}", argv)
        self.assertIn("DISPLAY=:$0", argv)
        self.assertEqual(argv[-3:], [UMU, str(exe), "Z:\\a${b}c"])

    def test_unit_argv_refuses_each_relative_host_path(self) -> None:
        """Any relative host path is refused with its plan key in the error."""
        paths = {"env": ENV, "umu": UMU, "prefix": self.prefix, "proton": self.proton, "exe": self.exe}
        for key in paths:
            with self.subTest(key=key), self.assertRaisesRegex(editor.EditorError, rf"\b{key}\b.*must be absolute"):
                editor.unit_argv({**paths, "scene_win": "Z:\\s.i3d", key: "relative/path"}, {})

    def test_unit_environment_is_only_the_allow_list(self) -> None:
        """The unit command runs env -i, so a variable the user manager holds never reaches the editor.

        systemd user services inherit the manager's environment; the test runs
        the unit's env -i prefix for real under a parent environment that holds
        the planted variable and reads the names the child process sees.
        """
        real_env = shutil.which("env")
        if real_env is None:
            self.skipTest("no env on PATH: the effective-environment check needs env(1)")
        self.install()
        run = Units()
        self.env.update({"HOME": str(self.home), "PATH": "/usr/bin:/bin"})
        self.assertEqual(self.start(run, Sleeper(self.log, NEW_ARMED))[0], 0)
        argv = next(argv for argv, _ in run.calls if argv[:2] == ["systemd-run", "--user"])
        command = argv[argv.index(ENV):-3]
        child = [real_env, *command[1:], sys.executable, "-I", "-c", "import os; print(' '.join(sorted(os.environ)))"]
        parent = {"BULLSHIFT_PLANTED_SECRET": "planted", "BULLSHIFT_GE_APPDATA": str(self.appdata), "PATH": "/usr/bin:/bin"}
        done = subprocess.run(child, env=parent, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        # PEP 538: CPython itself sets LC_CTYPE when the child starts under the C locale.
        self.assertEqual(set(done.stdout.split()) - {"LC_CTYPE"}, {"WINEPREFIX", "PROTONPATH", "DISPLAY", "HOME", "PATH"})

    def test_command_path_with_equals_refused(self) -> None:
        """An umu-run path holding '=' is refused before systemd-run, since env would read it as a variable."""
        self.install()
        run = Units()
        with mock.patch.dict(WHICH, {"umu-run": str(FIXTURE_BIN / "a=b" / "umu-run")}):
            rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("holds '='", report["error"])
        self.assertNotIn("systemd-run --user --quiet", run.heads())

    def test_relative_commands_become_absolute(self) -> None:
        """Commands found through a relative PATH entry become absolute strings in the plan."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        with _chdir(self.base), mock.patch.dict(WHICH, {"umu-run": "bin/umu-run", "env": "bin/env"}), \
                mock.patch.object(editor.shutil, "which", side_effect=WHICH.get):
            plan = editor.start_plan(self.env, self.root, str(self.scene), self.home)
        self.assertEqual(plan["umu"], str(self.base / "bin" / "umu-run"))
        self.assertEqual(plan["env"], str(self.base / "bin" / "env"))

    def test_relative_umu_path_with_equals_in_cwd_refused(self) -> None:
        """The absolute umu-run path can contain '=' even when the PATH result does not."""
        self.install()
        run = Units()
        cwd = self.base / "a=b"
        cwd.mkdir()
        with _chdir(cwd), mock.patch.dict(WHICH, {"umu-run": "bin/umu-run"}):
            rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("holds '='", report["error"])
        self.assertEqual(run.calls, [])

    def test_missing_env_refused(self) -> None:
        """Start without env(1) on PATH is refused before any systemd call."""
        self.install()
        run = Units()
        with mock.patch.dict(WHICH, {"env": None}):
            rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("env is not on PATH", report["error"])
        self.assertEqual(run.calls, [])

    def test_running_unit_needs_restart(self) -> None:
        """A running unit without --restart is refused before systemd-run."""
        self.install()
        run = Units(active=True)
        rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("--restart", report["error"])
        self.assertNotIn("systemd-run --user --quiet", run.heads())

    def test_restart_stops_then_starts(self) -> None:
        """--restart stops the unit, checks it is gone, then starts it."""
        self.install()
        run = Units(active=True)
        rc, _ = self.start(run, Sleeper(self.log, NEW_ARMED), "--restart")
        self.assertEqual(rc, 0)
        self.assertEqual(run.heads(), ["systemd-run --version", "systemctl --user is-active",
                                       "systemctl --user stop", "systemctl --user is-active",
                                       "systemd-run --user --quiet", "systemctl --user is-active",
                                       "systemctl --user is-active"])

    def test_late_initial_state_leaves_running_editor_and_log_untouched(self) -> None:
        """A late active reply cannot spend an expired restart budget on stopping or rotating."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run, sleeper = Units(active=True), Sleeper()
        original_log = self.log.read_bytes()

        def late_reply(argv, cwd, timeout):
            """Return the initial state one second past the deadline."""
            result = run(argv, cwd, timeout)
            if len(run.calls) == 2:
                sleeper.now = 3.0
            return result

        with mock.patch.object(editor, "rotate_log", wraps=editor.rotate_log) as rotate:
            result = self.main(["start", "--restart", "--scene", str(self.scene), "--wait", "2"],
                               run=late_reply, sleep=sleeper)
        self.assertEqual(result, (1, {"ok": False, "error":
                                     "editor start preparation timed out after 2 s; pass a longer --wait"}))
        self.assertEqual(run.heads(), ["systemd-run --version", "systemctl --user is-active"])
        self.assertEqual([timeout for _, timeout in run.calls], [2.0, 2.0])
        self.assertTrue(run.active)
        rotate.assert_not_called()
        self.assertEqual(self.log.read_bytes(), original_log)

    def test_restart_with_time_remaining_caps_every_systemd_call(self) -> None:
        """An active reply just before the deadline leaves time to restart and confirm readiness."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run, sleeper = Units(active=True), Sleeper(self.log, NEW_ARMED)

        def slow_reply(argv, cwd, timeout):
            """Spend most of the start budget on the initial active reply."""
            result = run(argv, cwd, timeout)
            if len(run.calls) == 2:
                sleeper.now = 1.75
            return result

        rc, report = self.main(["start", "--restart", "--scene", str(self.scene), "--wait", "2"],
                               run=slow_reply, sleep=sleeper)
        self.assertEqual((rc, report["armed"]), (0, NEW_ARMED))
        self.assertEqual(run.heads(), ["systemd-run --version", "systemctl --user is-active",
                                       "systemctl --user stop", "systemctl --user is-active",
                                       "systemd-run --user --quiet", "systemctl --user is-active",
                                       "systemctl --user is-active"])
        self.assertEqual([timeout for _, timeout in run.calls], [2.0, 2.0, 0.25, 0.25, 0.25, 0.125, 0.125])

    def test_late_restart_confirmation_leaves_log_untouched(self) -> None:
        """Do not rotate the log when the restart stop confirmation consumed the budget."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run, sleeper = Units(active=True), Sleeper()
        original_log = self.log.read_bytes()

        def late_confirmation(argv, cwd, timeout):
            """Return the stop verification at the deadline."""
            result = run(argv, cwd, timeout)
            if len(run.calls) == 4:
                sleeper.now = 2.0
            return result

        with mock.patch.object(editor, "rotate_log", wraps=editor.rotate_log) as rotate:
            result = self.main(["start", "--restart", "--scene", str(self.scene), "--wait", "2"],
                               run=late_confirmation, sleep=sleeper)
        self.assertEqual(result, (1, {"ok": False, "error":
                                     "editor start preparation timed out after 2 s; pass a longer --wait"}))
        self.assertEqual(run.heads(), ["systemd-run --version", "systemctl --user is-active",
                                       "systemctl --user stop", "systemctl --user is-active"])
        rotate.assert_not_called()
        self.assertEqual(self.log.read_bytes(), original_log)

    def test_stop_that_leaves_unit_active_refused(self) -> None:
        """A stop that leaves the unit active is refused."""
        self.install()
        run = Units(active=True, stop_works=False)
        rc, report = self.start(run, Sleeper(), "--restart")
        self.assertEqual(rc, 1)
        self.assertIn("still active", report["error"])

    def test_scripts_not_installed_refused(self) -> None:
        """Start without installed scripts is refused before any systemd call."""
        run = Units()
        rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("editor.py install", report["error"])
        self.assertEqual(run.calls, [])

    def test_foreign_scenes_refused(self) -> None:
        """Scenes outside the checkout, of another type or missing are refused before any systemd call."""
        self.install()
        outside = self.base / "elsewhere.i3d"
        outside.write_text("<i3D/>\n", encoding="utf-8")
        cases = {str(outside): "outside the bullshift checkout", str(self.scene) + ".xml": "must be an .i3d",
                 str(self.scene.with_name("gone.i3d")): "does not exist"}
        for raw, text in cases.items():
            with self.subTest(raw=raw):
                run = Units()
                rc, report = self.main(["start", "--scene", raw], run=run)
                self.assertEqual(rc, 1)
                self.assertIn(text, report["error"])
                self.assertEqual(run.calls, [])

    def test_scene_symlink_out_of_checkout_refused(self) -> None:
        """A scene symlink that points out of the checkout is refused."""
        self.install()
        outside = self.base / "elsewhere.i3d"
        outside.write_text("<i3D/>\n", encoding="utf-8")
        link = self.scene.with_name("link.i3d")
        self.symlink(link, outside)
        rc, report = self.main(["start", "--scene", str(link)])
        self.assertEqual(rc, 1)
        self.assertIn("outside the bullshift checkout", report["error"])

    def test_bullshift_scene_resolves_before_suffix_and_accepts_valid_alias(self) -> None:
        """bullshift_scene rejects an in-checkout .i3d alias to non-.i3d and returns the resolved path for a valid alias."""
        notes = self.scene.with_name("notes.xml")
        notes.write_text("<notes/>\n", encoding="utf-8")
        bad_alias = self.scene.with_name("alias.i3d")
        self.symlink(bad_alias, notes)
        with self.assertRaises(editor.EditorError) as caught:
            editor.bullshift_scene(str(bad_alias), self.root)
        self.assertEqual(str(caught.exception), "the scene must be an .i3d file")
        self.install()
        run = Units()
        rc, report = self.main(["start", "--scene", str(bad_alias)], run=run)
        self.assertEqual(rc, 1)
        self.assertEqual(report["error"], "the scene must be an .i3d file")
        self.assertEqual(run.calls, [])
        good_alias = self.scene.with_name("valid-alias.i3d")
        self.symlink(good_alias, self.scene)
        self.assertEqual(editor.bullshift_scene(str(good_alias), self.root), self.scene.resolve())

    def test_windows_path_maps_nested_ordinary_path(self) -> None:
        """windows_path maps a nested ordinary host path to Z:\\... exactly."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        nested = self.root / "maps" / "region" / "spring.i3d"
        self.assertEqual(editor.windows_path(nested, self.prefix), "Z:" + str(nested).replace("/", "\\"))

    @unittest.skipIf(os.name == "nt", "Windows uses backslash as a path separator, not a filename byte")
    def test_windows_path_refuses_literal_backslash_in_basename(self) -> None:
        """On POSIX a host scene path holding a literal backslash in its basename is refused."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        tricky = self.scene.parent / r"maps\spring.i3d"
        tricky.write_text("<i3D/>\n", encoding="utf-8")
        with self.assertRaises(editor.EditorError) as caught:
            editor.windows_path(tricky, self.prefix)
        self.assertEqual(str(caught.exception), "the scene path must not contain '\\'")
        self.install()
        run = Units()
        rc, report = self.main(["start", "--scene", str(tricky), "--wait", "10"], run=run)
        self.assertEqual(rc, 1)
        self.assertEqual(report["error"], "the scene path must not contain '\\'")
        self.assertEqual(run.calls, [])

    def test_z_drive_not_root_refused(self) -> None:
        """A Z: drive that is not / is refused, since the scene path is built through it."""
        self.install()
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        (self.prefix / "dosdevices" / "z:").unlink()
        self.symlink(self.prefix / "dosdevices" / "z:", self.base)
        rc, report = self.start(Units(), Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("Z: drive", report["error"])

    def test_failed_systemd_run_refused(self) -> None:
        """A failed systemd-run is reported with its exit code and stderr."""
        self.install()
        rc, report = self.start(Units(run_rc=1), Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("systemd-run failed (rc 1)", report["error"])


class Wait(Fixture):
    """The armed-line wait: log rotation, the deadline, the size cap, the last line deciding."""

    def wait(self, wait_s: int, sleeper: Sleeper, query=always_alive) -> str:
        """Run wait_armed on the fixture log with the fake sleep and clock."""
        return editor.wait_armed(self.log, wait_s, sleeper.ctx(), query)

    def test_rotate_moves_the_previous_log(self) -> None:
        """rotate_log moves the log to the previous-log name; with no log it is a no-op that keeps the old copy."""
        self.assertEqual(editor.rotate_log(self.appdata), self.log)
        previous = self.appdata / editor.PREV_LOG_NAME
        self.assertFalse(self.log.exists())
        self.assertEqual(previous.read_text(encoding="utf-8"), f"old line\n{OLD_ARMED}\n")
        self.assertEqual(editor.rotate_log(self.appdata), self.log)
        self.assertEqual(previous.read_text(encoding="utf-8"), f"old line\n{OLD_ARMED}\n")
        self.log.write_text(NEW_ARMED + "\n", encoding="utf-8")
        editor.rotate_log(self.appdata)
        self.assertEqual(previous.read_text(encoding="utf-8"), NEW_ARMED + "\n")

    def test_previous_armed_line_does_not_count(self) -> None:
        """After the rotation an armed line from before the start is gone; the wait polls until its deadline."""
        editor.rotate_log(self.appdata)
        sleeper = Sleeper()
        with self.assertRaisesRegex(editor.EditorError, "within 10 s"):
            self.wait(10, sleeper)
        self.assertEqual((sleeper.calls, sum(sleeper.slept)), (10 // editor.POLL_S, 10 - editor.POLL_S / 2))

    def test_deadline_not_a_multiple_of_the_poll(self) -> None:
        """A wait that is no multiple of POLL_S sleeps half the remainder last and never past the deadline."""
        editor.rotate_log(self.appdata)
        sleeper = Sleeper()
        with self.assertRaisesRegex(editor.EditorError, "within 5 s"):
            self.wait(5, sleeper)
        self.assertEqual(sleeper.slept, [editor.POLL_S, editor.POLL_S, (5 - 2 * editor.POLL_S) / 2])

    def test_line_armed_in_the_last_sleep_is_found_by_the_final_scan(self) -> None:
        """--wait 4: the record lands at the end of the last, halved sleep (3 s on the fake clock) and the final scan finds it."""
        editor.rotate_log(self.appdata)
        sleeper = Sleeper(self.log, NEW_ARMED, at=2)
        self.assertEqual(self.wait(4, sleeper), NEW_ARMED)
        self.assertEqual(sleeper.slept, [editor.POLL_S, editor.POLL_S / 2])
        self.assertLess(sleeper.clock(), 4)

    def test_line_after_the_final_scan_is_too_late(self) -> None:
        """A record that lands after the final scan, at the deadline, cannot be verified and is refused."""
        editor.rotate_log(self.appdata)
        sleeper = Sleeper()
        real_read = editor.armed_lines
        scans: list[float] = []

        def read_then_publish(log: pathlib.Path) -> list[str]:
            """Scan, then publish the record once the final scan is done."""
            found = real_read(log)
            scans.append(sleeper.clock())
            if sleeper.clock() >= 3:
                self.log.write_text(NEW_ARMED + "\n", encoding="utf-8")
            return found

        with mock.patch.object(editor, "armed_lines", side_effect=read_then_publish):
            with self.assertRaisesRegex(editor.EditorError, r"within 4 s\Z"):
                self.wait(4, sleeper)
        self.assertEqual(scans, [0.0, 2.0, 3.0])

    def test_stalled_readiness_scan_times_out_and_stops_unit(self) -> None:
        """The two-second readiness deadline stops the unit while its scan is stalled."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run = Units()
        entered, release = threading.Event(), threading.Event()
        outcome = {}

        def stalled(_path):
            """Simulate a mounted log read that stays blocked through the deadline."""
            entered.set()
            release.wait(12)
            return []

        def start() -> None:
            """Run the lifecycle with its real clock and a fake systemd runner."""
            argv = ["start", "--scene", str(self.scene), "--wait", "2"]
            outcome["rc"] = editor.main(argv, environ=self.env, root=self.root, run=run,
                                        home=self.home, runtime=self.runtime)

        worker = threading.Thread(target=start, daemon=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(editor, "armed_lines", side_effect=stalled), \
                mock.patch.object(editor.shutil, "which", side_effect=WHICH.get):
            try:
                worker.start()
                self.assertTrue(entered.wait(5))
                worker.join(6)
                self.assertFalse(worker.is_alive(), "cleanup waited for the stalled log read")
                self.assertFalse(release.is_set())
                self.assertEqual(outcome, {"rc": 1})
                self.assertIn("within 2 s", json.loads(out.getvalue())["error"])
                self.assertIn("systemctl --user stop", run.heads())
            finally:
                release.set()
                worker.join(5)

    def test_stopped_loop_is_an_error(self) -> None:
        """A fresh armed line with a stopped update loop is an error."""
        editor.rotate_log(self.appdata)
        with self.assertRaisesRegex(editor.EditorError, "update loop stopped"):
            self.wait(10, Sleeper(self.log, STOPPED))

    def test_armed_line_past_eight_mib_is_seen(self) -> None:
        """An armed line after more than 8 MiB of log text is seen."""
        editor.rotate_log(self.appdata)
        self.assertEqual(self.wait(4, Sleeper(self.log, "y" * BIG + "\n" + NEW_ARMED)), NEW_ARMED)

    def test_armed_line_across_chunks_and_without_newline(self) -> None:
        """A split armed record counts only after its newline arrives."""
        self.log.write_text("editor started\n" + NEW_ARMED, encoding="utf-8")
        with mock.patch.object(editor, "CHUNK", 7):
            self.assertEqual(editor.armed_lines(self.log), [])
            with self.log.open("ab") as handle:
                handle.write(b"\n")
            self.assertEqual(editor.armed_lines(self.log), [NEW_ARMED])

    def test_size_cap(self) -> None:
        """A log of MAX_CHUNKS * CHUNK bytes is read; one byte more is refused."""
        with mock.patch.object(editor, "CHUNK", 64), mock.patch.object(editor, "MAX_CHUNKS", 2):
            body = (NEW_ARMED + "\n" + "z" * (126 - len(NEW_ARMED)) + "\n").encode("utf-8")
            self.log.write_bytes(body)
            self.assertEqual(self.log.stat().st_size, 128)
            self.assertEqual(editor.armed_lines(self.log), [NEW_ARMED])
            with self.log.open("ab") as handle:
                handle.write(b"z")
            self.assertEqual(self.log.stat().st_size, 129)
            with self.assertRaisesRegex(editor.EditorError, "larger than 128 bytes"):
                editor.armed_lines(self.log)

    def test_missing_log_has_no_lines(self) -> None:
        """A missing log has no armed lines."""
        self.log.unlink()
        self.assertEqual(editor.armed_lines(self.log), [])

    def test_last_armed_line_wins(self) -> None:
        """The last armed line decides, so a later stopped loop is an error."""
        editor.rotate_log(self.appdata)
        with self.assertRaisesRegex(editor.EditorError, "the poller armed with the update loop stopped"):
            self.wait(4, Sleeper(self.log, NEW_ARMED + "\n" + STOPPED))

    def test_exited_unit_stops_the_wait_early(self) -> None:
        """An exited unit ends the wait after one poll."""
        editor.rotate_log(self.appdata)
        sleeper = Sleeper()
        with self.assertRaisesRegex(editor.EditorError, "exited before the poller armed"):
            self.wait(240, sleeper, lambda: "inactive")
        self.assertEqual(sleeper.calls, 1)

    def test_start_rotates_the_log(self) -> None:
        """Start moves the old log aside, so only the new editor's armed line counts."""
        self.install()
        rc, report = self.start(Units(), Sleeper(self.log, NEW_ARMED))
        self.assertEqual((rc, report["armed"]), (0, NEW_ARMED))
        self.assertEqual(editor.armed_lines(self.log), [NEW_ARMED])
        self.assertEqual(editor.armed_lines(self.appdata / editor.PREV_LOG_NAME), [OLD_ARMED])

    def test_start_reports_a_crashed_editor(self) -> None:
        """Start reports an editor that exits before the poller arms, and that the unit is not running."""
        self.install()
        run = Units()
        run.run_rc_kills = True
        rc, report = self.start(run, Sleeper(), "--wait", "240")
        self.assertEqual(rc, 1)
        self.assertIn("exited before the poller armed", report["error"])
        self.assertIn(f"{editor.UNIT} is not running", report["error"])
        self.assertEqual(run.heads().count("systemctl --user is-active"), 3)
        self.assertNotIn("systemctl --user stop", run.heads())

    def test_wait_below_poll_interval_is_a_usage_error(self) -> None:
        """A --wait below the poll interval is a usage error."""
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            editor.parse_args(["start", "--scene", "x.i3d", "--wait", "1"])
        self.assertEqual(caught.exception.code, 2)

    def test_invalid_wait_masks_home_in_usage_error(self) -> None:
        """Invalid wait, subcommand and option values cannot echo a home with a newline."""
        home = self.home / "private\nuser"
        token = f"{home}\nx"
        cases = (
            (["start", "--scene", "x", "--wait", token], "usage: editor.py start",
             "editor.py start: error: argument --wait: --wait must be a whole number of seconds"),
            ([token], "", "editor.py: invalid arguments; see --help"),
            (["status", token], "", "editor.py: invalid arguments; see --help"),
        )
        for argv, usage, diagnostic in cases:
            with self.subTest(argv=argv):
                self._assert_value_free_usage(argv, home, usage, diagnostic)

    def _assert_value_free_usage(self, argv: list[str], home: pathlib.Path, usage: str, diagnostic: str) -> None:
        """Check exact diagnostic text and ensure parse errors never resolve the home or call systemd."""
        err, run = io.StringIO(), Units()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught, \
                mock.patch.object(editor.launch, "resolve_startup_home") as resolve:
            editor.main(argv, environ=self.env, root=self.root, run=run, home=home, runtime=self.runtime)
        self.assertEqual(caught.exception.code, 2)
        if usage:
            self.assertTrue(err.getvalue().startswith(usage))
        else:
            self.assertEqual(err.getvalue(), diagnostic + "\n")
        self.assertEqual(err.getvalue().splitlines()[-1], diagnostic)
        self.assertNotIn(str(home.parent), err.getvalue())
        self.assertNotIn("private", err.getvalue())
        self.assertNotIn("user", err.getvalue())
        self.assertEqual(run.calls, [])
        resolve.assert_not_called()

    def test_usage_does_not_render_a_partial_argv_value(self) -> None:
        """Argparse's attached option value must stay out even when HOME uses a symlink."""
        physical = self.base / "physical"
        physical.mkdir()
        logical = self.base / "logical"
        self.symlink(logical, physical)
        with mock.patch.object(editor.launch.Path, "home", return_value=logical):
            self._assert_value_free_usage(
                ["start", "--scene", "map.i3d", f"--restart={physical}"], logical, "",
                "editor.py: invalid arguments; see --help",
            )

    def test_wait_upper_bound_and_overflow_are_usage_errors(self) -> None:
        """--wait MAX_WAIT is accepted; MAX_WAIT + 1 and 1 followed by 400 zeros exit 2 without touching the unit."""
        ok_args = editor.parse_args(["start", "--scene", "x.i3d", "--wait", str(editor.MAX_WAIT)])
        self.assertEqual(ok_args.wait, editor.MAX_WAIT)
        for bad in (str(editor.MAX_WAIT + 1), "1" + "0" * 400):
            with self.subTest(wait=bad[:16]):
                run = Units(active=True)
                err = io.StringIO()
                with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(err):
                    editor.main(["start", "--restart", "--scene", str(self.scene), "--wait", bad],
                                environ=self.env, root=self.root, run=run, home=self.home, runtime=self.runtime)
                self.assertEqual(caught.exception.code, 2)
                self.assertIn(f"--wait must be at most {editor.MAX_WAIT} s", err.getvalue())
                self.assertEqual(run.calls, [])
                self.assertTrue(run.active)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX mkfifo is required to test Fixture LIFO FIFO cleanup")
    def test_fixture_cleanup_runs_lifo_before_tempdir_removal(self) -> None:
        """A FIFO release registered via addCleanup runs before Fixture removes self.tmp, waking a blocked reader."""
        state: dict[str, object] = {}
        with tempfile.TemporaryDirectory() as spare_dir:
            spare_fifo = pathlib.Path(spare_dir) / "spare.fifo"

            class InnerCase(Fixture):
                """Nested Fixture test registering a blocking FIFO reader and a cleanup release."""

                def test_fifo_cleanup(self) -> None:
                    """Block a daemon thread in open(O_RDONLY) and register release_fifo on self."""
                    fifo = self.base / "blocked.fifo"
                    os.mkfifo(fifo)
                    os.link(fifo, spare_fifo)
                    started = threading.Event()

                    def read_blocking() -> None:
                        """Signal start and block in open() until a writer opens the FIFO."""
                        started.set()
                        with contextlib.suppress(OSError):
                            os.close(os.open(fifo, os.O_RDONLY))

                    reader = threading.Thread(target=read_blocking, daemon=True)
                    state["reader"] = reader
                    state["base"] = self.base
                    reader.start()
                    self.assertTrue(started.wait(timeout=2.0))

                    def release_fifo() -> None:
                        """Wake the reader through fifo inside self.tmp and record whether it exited."""
                        state["fifo_existed"] = fifo.exists()
                        state["woke"] = _wake_fifo_reader(fifo, 2.0)
                        reader.join(timeout=2.0)
                        state["alive_after_cleanup"] = reader.is_alive()

                    self.addCleanup(release_fifo)

            result = unittest.TestResult()
            try:
                InnerCase("test_fifo_cleanup").run(result)
            finally:
                reader = state.get("reader")
                if isinstance(reader, threading.Thread) and reader.is_alive() and spare_fifo.exists():
                    _wake_fifo_reader(spare_fifo, 2.0)
                    reader.join(timeout=2.0)
        self.assertEqual((result.errors, result.failures), ([], []))
        self.assertIs(state.get("fifo_existed"), True)
        self.assertIs(state.get("woke"), True)
        self.assertIs(state.get("alive_after_cleanup"), False)
        self.assertFalse(pathlib.Path(str(state["base"])).exists())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX mkfifo is required to test _wake_fifo_reader")
    def test_wake_fifo_reader_wakes_and_joins_real_reader(self) -> None:
        """A nonblocking writer wakes a reader blocked in a real FIFO open."""
        fifo = self.base / "delayed.fifo"
        os.mkfifo(fifo)
        started = threading.Event()
        threads: list[threading.Thread] = []
        self.addCleanup(_release_fifo_threads, fifo, threads, 5.0)

        def reader_open() -> None:
            """Signal thread start, then block in open(O_RDONLY) until woken."""
            started.set()
            with contextlib.suppress(OSError):
                os.close(os.open(fifo, os.O_RDONLY))

        reader = threading.Thread(target=reader_open, daemon=True)
        threads.append(reader)
        reader.start()
        self.assertTrue(started.wait(timeout=5.0))
        self.assertTrue(_wake_fifo_reader(fifo, 5.0))
        reader.join(timeout=5.0)
        self.assertFalse(reader.is_alive())

    def test_wake_fifo_reader_retries_enxio_and_obeys_deadline(self) -> None:
        """ENXIO retries once after 0.01 s, at zero budget it stops, and ENOENT never retries."""
        fifo = self.base / "fake.fifo"
        flags = os.O_WRONLY | 0x800
        no_reader = OSError(errno.ENXIO, "no reader")
        for label, script, budget, woke, pauses in (
            ("retry", [no_reader, 17], 0.03, True, [0.01]),
            ("expired", [no_reader], 0.0, False, []),
            ("missing", [OSError(errno.ENOENT, "missing")], 0.03, False, []),
        ):
            with self.subTest(case=label):
                sleeper = Sleeper()
                with mock.patch.object(os, "O_NONBLOCK", 0x800, create=True), \
                        mock.patch.object(os, "open", side_effect=script) as opened, \
                        mock.patch.object(os, "close") as closed, \
                        mock.patch.object(time, "sleep", sleeper), \
                        mock.patch.object(time, "monotonic", sleeper.clock):
                    self.assertIs(_wake_fifo_reader(fifo, budget), woke)
                self.assertEqual(opened.call_args_list, [mock.call(fifo, flags)] * len(script))
                self.assertEqual(closed.call_args_list, [mock.call(17)] if woke else [])
                self.assertEqual(sleeper.slept, pauses)

    def test_wait_armed_checks_the_unit_after_the_armed_line(self) -> None:
        """wait_armed refuses an armed line when the unit is gone."""
        log = self.base / "x.log"
        log.write_text(NEW_ARMED + "\n", encoding="utf-8")
        with self.assertRaisesRegex(editor.EditorError, "is not ready after the poller armed"):
            editor.wait_armed(log, 10, Sleeper().ctx(), lambda: "inactive")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX mkfifo is required to test a named pipe at the log path")
    def test_fifo_log_refused_without_blocking(self) -> None:
        """A FIFO at editor_log.txt is refused as non-regular by both readers within 5 s without blocking."""
        self.log.unlink()
        os.mkfifo(self.log)
        threads: list[threading.Thread] = []
        self.addCleanup(_release_fifo_threads, self.log, threads)
        for reader in (editor.armed_lines, editor.last_armed_line):
            with self.subTest(reader=reader.__name__):
                outcome: list = []
                thread = threading.Thread(
                    target=lambda fn=reader, box=outcome: _capture_call(fn, self.log, box), daemon=True
                )
                threads.append(thread)
                thread.start()
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive(), f"{reader.__name__} blocked on FIFO past 5 s")
                self.assertEqual(len(outcome), 1)
                self.assertIsInstance(outcome[0], editor.EditorError)
                self.assertIn(f"{editor.LOG_NAME} is not a regular file", str(outcome[0]))

    def test_directory_and_missing_log_across_readers(self) -> None:
        """Both log readers refuse a folder as non-regular on every platform and keep missing-log results."""
        self.log.unlink()
        self.assertEqual(editor.armed_lines(self.log), [])
        self.assertIsNone(editor.last_armed_line(self.log))
        self.log.mkdir()
        for reader in (editor.armed_lines, editor.last_armed_line):
            with self.subTest(reader=reader.__name__), self.assertRaisesRegex(
                editor.EditorError, rf"{re.escape(editor.LOG_NAME)} is not a regular file"
            ):
                reader(self.log)

    def test_query_budget_boundaries(self) -> None:
        """query_budget returns remaining seconds as a float capped at SYSTEMCTL_TIMEOUT, and refuses <= 0."""
        cases = ((0.4, 0.4), (2.2, 2.2), (59.5, 59.5), (60.0, 60.0), (61.0, 60.0), (240.0, 60.0))
        now = 100.0
        for remaining, want in cases:
            with self.subTest(remaining=remaining):
                got = editor.query_budget(now + remaining, lambda: now)
                self.assertIsInstance(got, float)
                self.assertAlmostEqual(got, want)
        for exhausted in (0.0, -5.0):
            with self.subTest(remaining=exhausted), self.assertRaisesRegex(editor.EditorError, r"--wait"):
                editor.query_budget(now + exhausted, lambda: now)

    def test_start_wait_keeps_cleanup_timeout(self) -> None:
        """A missing armed line spends 2 s polling, then cleanup still gets 60 s per call."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run_fail = Units()
        rc_fail, report_fail = self.main(
            ["start", "--scene", str(self.scene), "--wait", "2"], run=run_fail, sleep=Sleeper()
        )
        self.assertEqual(rc_fail, 1)
        self.assertIn("within 2 s", report_fail["error"])
        self.assertEqual(
            [(argv[:3], timeout) for argv, timeout in run_fail.calls],
            failed_start_calls(),
        )

    def test_stalled_post_arm_script_hash_times_out_and_stops(self) -> None:
        """A stalled hash after readiness consumes only the remaining wait and still sends stop."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run = Units()
        entered, stalled = threading.Event(), threading.Event()
        real = editor.installed_state

        def verify(appdata, pin):
            """Keep the pre-start hash normal and stall only the installed check after arming."""
            if run.active:
                entered.set()
                stalled.wait(timeout=4)
                return editor.INSTALLED
            return real(appdata, pin)

        sleeper = Sleeper(self.log, NEW_ARMED)
        with mock.patch.object(editor, "installed_state", side_effect=verify):
            rc, report = self.main(["start", "--scene", str(self.scene), "--wait", "2"], run=run, sleep=sleeper)
        self.assertTrue(entered.is_set())
        self.assertEqual(rc, 1)
        self.assertEqual(
            report["error"],
            f"post-start installed script check exceeded the 2 s --wait budget; "
            f"pass a longer --wait; {editor.UNIT} stopped",
        )
        self.assertEqual(run.heads()[-2:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def test_start_polls_again_before_two_second_deadline(self) -> None:
        """An arm at 0.2 s is observed at 1 s, leaving 1 s for each readiness query."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run_ok = Units()
        now = 0.0
        reads = []
        real_read = editor.armed_lines

        def read_log(log: pathlib.Path) -> list[str]:
            """Record when the start checks the fixture log."""
            reads.append(now)
            return real_read(log)

        def subsecond_sleep(seconds: float) -> None:
            """Advance by the requested sleep and publish the arm when the clock crosses 0.2 s."""
            nonlocal now
            if now < 0.2 <= now + seconds:
                self.log.write_text(NEW_ARMED + "\n", encoding="utf-8")
            now += seconds

        subsecond_sleep.clock = lambda: now
        with mock.patch.object(editor, "armed_lines", side_effect=read_log):
            rc_ok, _ = self.main(["start", "--scene", str(self.scene), "--wait", "2"], run=run_ok, sleep=subsecond_sleep)
        self.assertEqual(rc_ok, 0)
        self.assertEqual(reads, [0.0, 1.0])
        readiness = [timeout for argv, timeout in run_ok.calls[2:] if argv[:3] == ["systemctl", "--user", "is-active"]]
        self.assertEqual(len(readiness), 2)
        for timeout in readiness:
            self.assertIsInstance(timeout, float)
            self.assertEqual(timeout, 1.0)

    def test_armed_line_at_exhausted_deadline_refuses_without_readiness_query(self) -> None:
        """The final scan delivers an armed record at the exhausted deadline; no readiness query follows it."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        run = Units()
        sleeper = Sleeper()
        delivered: list[float] = []

        def late_record(_log: pathlib.Path) -> list[str]:
            """Return no record on the first scan; on the final scan deliver NEW_ARMED as the clock hits the deadline."""
            if sleeper.clock() < 1.0:
                return []
            sleeper.now = 2.0
            delivered.append(sleeper.clock())
            return [NEW_ARMED]

        with mock.patch.object(editor, "armed_lines", side_effect=late_record):
            rc, report = self.main(["start", "--scene", str(self.scene), "--wait", "2"], run=run, sleep=sleeper)
        self.assertEqual(delivered, [2.0])
        self.assertEqual(rc, 1)
        self.assertIn("within 2 s", report["error"])
        self.assertIn(f"{editor.UNIT} stopped", report["error"])
        self.assertFalse(run.active)
        expected = [call for call in failed_start_calls() if call != (["systemctl", "--user", "is-active"], 1.0)]
        self.assertEqual([(argv[:3], timeout) for argv, timeout in run.calls], expected)

    def test_wait_armed_skips_query_at_deadline_without_armed_line(self) -> None:
        """Without an armed line, wait_armed raises naming within N s and never calls query at or past the deadline."""
        for wait_s, want_times in ((2, [1.0]), (4, [2.0, 3.0]), (5, [2.0, 4.0, 4.5])):
            with self.subTest(wait_s=wait_s):
                editor.rotate_log(self.appdata)
                sleeper = Sleeper()
                query_times: list[float] = []

                def record_query(clock=sleeper.clock, seen=query_times) -> str:
                    """Record the fake clock at each readiness query and report active."""
                    seen.append(clock())
                    return "active"

                with self.assertRaisesRegex(editor.EditorError, f"within {wait_s} s"):
                    editor.wait_armed(self.log, wait_s, sleeper.ctx(), record_query)
                self.assertEqual(query_times, want_times)
                self.assertTrue(all(stamp < wait_s for stamp in query_times))

    def test_wait_armed_requires_ready_state_after_arm(self) -> None:
        """After an armed playing line, only READY_STATES allow a successful start."""
        log = self.base / "ready.log"
        log.write_text(NEW_ARMED + "\n", encoding="utf-8")
        for word in ("deactivating", "activating", "inactive", "failed"):
            with self.subTest(word=word), self.assertRaises(editor.EditorError) as caught:
                editor.wait_armed(log, 10, Sleeper().ctx(), lambda w=word: w)
            self.assertEqual(str(caught.exception), f"{editor.UNIT} is not ready after the poller armed; "
                             f"read {editor.LOG_NAME} and journalctl --user -u {editor.UNIT}")
        for word in ("active", "reloading", "refreshing"):
            with self.subTest(word=word):
                self.assertEqual(editor.wait_armed(log, 10, Sleeper().ctx(), lambda w=word: w), NEW_ARMED)

    def test_wait_armed_keeps_polling_for_transitions_before_arm(self) -> None:
        """Before the armed line, activating and deactivating keep polling while inactive and failed stop early."""
        for transition in ("activating", "deactivating"):
            with self.subTest(transition=transition):
                editor.rotate_log(self.appdata)
                states = iter([transition, "active"])
                sleeper = Sleeper(self.log, NEW_ARMED, at=2)
                self.assertEqual(self.wait(10, sleeper, lambda it=states: next(it)), NEW_ARMED)
                self.assertEqual(sleeper.calls, 2)
        for stopped in ("inactive", "failed"):
            with self.subTest(stopped=stopped):
                editor.rotate_log(self.appdata)
                sleeper = Sleeper()
                with self.assertRaisesRegex(editor.EditorError, "exited before the poller armed"):
                    self.wait(10, sleeper, lambda w=stopped: w)
                self.assertEqual(sleeper.calls, 1)


class FailedStart(Fixture):
    """A start that fails, is interrupted or is terminated after systemd-run stops the unit again."""

    def test_timeout_stops_the_unit(self) -> None:
        """A wait past its deadline stops the unit and says so."""
        self.install()
        run = Units()
        rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("within 10 s", report["error"])
        self.assertIn(f"{editor.UNIT} stopped", report["error"])
        self.assertEqual(run.heads()[-2:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def test_final_active_reply_past_deadline_still_stops_the_unit(self) -> None:
        """A late active response cannot turn a timed-out start into success."""
        self.install()
        run = Units()
        sleeper = Sleeper()
        active_queries = 0

        def late_reply(argv, cwd, timeout):
            """Let the final successful readiness query consume the rest of the wait."""
            nonlocal active_queries
            result = run(argv, cwd, timeout)
            if argv[:3] == ["systemctl", "--user", "is-active"] and run.active:
                active_queries += 1
                if active_queries == 2:
                    sleeper.now += timeout + 1
            return result

        def armed(_log, _wait, _ctx, query, *, deadline):
            """Return the armed line after the first successful readiness query."""
            self.assertGreater(deadline, sleeper.now)
            self.assertEqual(query(), "active")
            return NEW_ARMED

        with mock.patch.object(editor, "wait_armed", side_effect=armed):
            rc, report = self.start(late_reply, sleeper)
        self.assertEqual(rc, 1)
        self.assertEqual(
            report["error"],
            f"the --wait budget ran out during the unit state query; pass a longer --wait; {editor.UNIT} stopped",
        )
        self.assertIn("systemctl --user stop", run.heads())
        self.assertFalse(run.active)

    def test_stopped_loop_stops_the_unit(self) -> None:
        """An armed line with the loop stopped stops the unit."""
        self.install()
        run = Units()
        rc, report = self.start(run, Sleeper(self.log, STOPPED))
        self.assertEqual(rc, 1)
        self.assertIn("update loop stopped", report["error"])
        self.assertIn(f"{editor.UNIT} stopped", report["error"])
        self.assertFalse(run.active)

    def test_script_change_during_start_stops_the_unit(self) -> None:
        """A poller changed while the editor started is caught after the arm and stops the unit."""
        self.install()
        poller = self.appdata / "scripts" / "ge_mcp_poller.lua"

        def tamper() -> None:
            """Change the installed poller the way a second writer would."""
            poller.write_text(POLLER + "planted()\n", encoding="utf-8")

        run = Units()
        rc, report = self.start(run, Sleeper(self.log, NEW_ARMED, then=tamper))
        self.assertEqual(rc, 1)
        self.assertIn("editor scripts changed during the start", report["error"])
        self.assertIn(f"{editor.UNIT} stopped", report["error"])
        self.assertFalse(run.active)

    def test_failed_stop_is_named(self) -> None:
        """A stop that fails after a failed wait keeps both causes in the refusal."""
        self.install()
        rc, report = self.start(Units(stop_works=False), Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("within 10 s", report["error"])
        self.assertIn(f"stopping {editor.UNIT} failed too", report["error"])
        self.assertIn("still active after systemctl stop", report["error"])

    def test_armed_line_from_an_exited_unit_is_refused(self) -> None:
        """An armed line whose unit already exited is no success."""
        self.install()
        run = Units()
        run.run_rc_kills = True
        rc, report = self.start(run, Sleeper(self.log, NEW_ARMED))
        self.assertEqual(rc, 1)
        self.assertIn("is not ready after the poller armed", report["error"])
        self.assertIn(f"{editor.UNIT} is not running", report["error"])

    def test_exit_during_post_arm_script_check_is_refused(self) -> None:
        """A unit that leaves READY_STATES during the post-arm script check fails start and runs cleanup."""
        self.install()
        real = editor.installed_state
        for post_word, want_tail, want_outcome in (
            ("inactive", ["systemctl --user is-active", "systemctl --user is-active"], f"{editor.UNIT} is not running"),
            ("deactivating", ["systemctl --user stop", "systemctl --user is-active"], f"{editor.UNIT} stopped"),
        ):
            with self.subTest(post_word=post_word):
                run = StateUnits("active")
                calls = 0

                def flip_on_post_arm(appdata, pin, runner=run, word=post_word):
                    """Keep the unit active until the post-arm script check, then switch its state."""
                    nonlocal calls
                    calls += 1
                    result = real(appdata, pin)
                    if calls == 2:
                        runner.state_word = word
                        if word == "inactive":
                            runner.active = False
                    return result

                with mock.patch.object(editor, "installed_state", side_effect=flip_on_post_arm):
                    rc, report = self.start(run, Sleeper(self.log, NEW_ARMED))
                self.assertEqual(calls, 2)
                self.assertEqual(rc, 1)
                self.assertIn(f"{editor.UNIT} is not ready during the start", report["error"])
                self.assertIn(want_outcome, report["error"])
                self.assertEqual(run.heads()[-2:], want_tail)
                self.assertFalse(run.active)

    def test_unknown_state_after_failed_start_still_sends_stop(self) -> None:
        """A failed start whose is-active query fails still sends systemctl stop and says so."""
        self.install()
        run = NoStateAfterRun()
        rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("systemctl --user stop", run.heads())
        self.assertIn("state unknown", report["error"])
        self.assertIn("systemctl stop sent, state unverified", report["error"])

    def test_systemd_run_timeout_stops_the_unit(self) -> None:
        """A systemd-run timeout after the unit started still stops it."""
        self.install()
        run = TimeoutOnRun()
        rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("systemctl --user stop", run.heads())
        self.assertIn(f"{editor.UNIT} stopped", report["error"])
        self.assertFalse(run.active)

    def test_unreadable_script_after_arm_stops_the_unit(self) -> None:
        """A script that turns unreadable during the start stops the unit."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root reads mode-0 files")
        self.install()
        poller = self.appdata / "scripts" / "ge_mcp_poller.lua"
        run = Units()
        try:
            rc, report = self.start(run, Sleeper(self.log, NEW_ARMED, then=lambda: poller.chmod(0)))
        finally:
            poller.chmod(0o644)
        self.assertEqual(rc, 1)
        self.assertIn("systemctl --user stop", run.heads())
        self.assertIn(f"{editor.UNIT} stopped", report["error"])

    def test_failed_systemd_run_goes_through_cleanup(self) -> None:
        """A systemd-run with a non-zero exit keeps its text and reports the unit state."""
        self.install()
        rc, report = self.start(Units(run_rc=1), Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("systemd-run failed (rc 1)", report["error"])
        self.assertIn(f"{editor.UNIT} is not running", report["error"])

    def test_interrupt_during_wait_stops_the_unit(self) -> None:
        """Ctrl-C during the armed-line wait stops the unit and re-raises KeyboardInterrupt."""
        self.install()
        run = Units()

        def interrupt() -> None:
            """Stand in for Ctrl-C while start waits for the armed line."""
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.start(run, Sleeper(self.log, NEW_ARMED, then=interrupt))
        self.assertEqual(run.heads()[-2:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def test_interrupt_after_arm_before_pin_check_stops_the_unit(self) -> None:
        """Ctrl-C from the post-arm installed_state check stops the unit and re-raises KeyboardInterrupt."""
        self.install()
        run = Units()
        real = editor.installed_state
        calls = 0

        def interrupt_on_second(appdata, pin):
            """Pass the pre-start check, then raise KeyboardInterrupt on the post-arm check."""
            nonlocal calls
            calls += 1
            if calls == 2:
                raise KeyboardInterrupt
            return real(appdata, pin)

        with mock.patch.object(editor, "installed_state", side_effect=interrupt_on_second), \
                self.assertRaises(KeyboardInterrupt):
            self.start(run, Sleeper(self.log, NEW_ARMED))
        self.assertEqual(calls, 2)
        self.assertEqual(run.heads()[-2:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def assert_terminated_report(self, rc: int, report: dict) -> None:
        """A SIGTERM start exits 143 with one error line naming the termination and the stop outcome."""
        self.assertEqual(rc, 143)
        self.assertFalse(report["ok"])
        self.assertNotIn("\n", report["error"])
        self.assertIn("terminated", report["error"])
        self.assertIn(f"{editor.UNIT} stopped", report["error"])

    def test_sigterm_during_wait_stops_the_unit(self) -> None:
        """SIGTERM during the wait stops the unit, restores the handler and exits 143 with a one-line refusal."""
        if os.name == "nt" or not hasattr(signal, "SIGTERM"):
            self.skipTest("POSIX SIGTERM self-delivery needs a POSIX host")
        self.install()
        saved = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, saved)
        prior_calls: list[int] = []

        def prior(signum: int, _frame: object) -> None:
            """Stand in for the caller's previous SIGTERM handler."""
            prior_calls.append(signum)

        signal.signal(signal.SIGTERM, prior)
        before = signal.getsignal(signal.SIGTERM)
        run = Units()
        rc, report = self.start(run, Sleeper(self.log, NEW_ARMED, then=lambda: os.kill(os.getpid(), signal.SIGTERM)))
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        self.assertEqual(prior_calls, [])
        self.assert_terminated_report(rc, report)
        self.assertEqual(run.heads()[-2:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def test_sigterm_before_launch_reports_and_stops_nothing(self) -> None:
        """SIGTERM during the pin wait, path resolution or pre-start script check gives JSON and no stop call."""
        if os.name == "nt" or not hasattr(signal, "SIGTERM"):
            self.skipTest("POSIX SIGTERM self-delivery needs a POSIX host")
        self.install()
        real = {"load_pin": editor.pinlib.load_pin, "start_plan": editor.start_plan,
                "installed_state": editor.installed_state}
        for owner, name in ((editor.pinlib, "load_pin"), (editor, "start_plan"), (editor, "installed_state")):
            with self.subTest(phase=name):
                def terminate(*args, _real=real[name], **kwargs):
                    """Deliver SIGTERM to this process, then run the real step."""
                    os.kill(os.getpid(), signal.SIGTERM)
                    return _real(*args, **kwargs)

                before = self._install_test_sigterm()
                run = Units(active=True)
                with mock.patch.object(owner, name, side_effect=terminate):
                    rc, report = self.start(run, Sleeper())
                self.assertEqual((rc, report), (143, {"ok": False, "error": "editor start terminated by SIGTERM"}))
                self.assertEqual(signal.getsignal(signal.SIGTERM), before)
                self.assertNotIn("systemctl --user stop", run.heads())
                self.assertNotIn("systemd-run --user --quiet", run.heads())
                self.assertTrue(run.active)

    def test_systemd_minimum_is_checked_before_any_stop(self) -> None:
        """A manager older than 254, or one without a parsable version, is refused before stop and log rotation."""
        self.install()
        original_log = self.log.read_bytes()
        for version, text in ((252, None), (253, None), (None, "no version here\n"), (None, "")):
            with self.subTest(version=version, text=text):
                run = Units(active=True)
                if version is not None:
                    run.systemd = version
                else:
                    plain = run.__call__

                    def unparsable(argv, cwd, timeout, _plain=plain, _text=text):
                        """Answer --version with text that carries no systemd version."""
                        return (0, _text, "") if argv == ["systemd-run", "--version"] else _plain(argv, cwd, timeout)

                    run = unparsable
                with mock.patch.object(editor, "rotate_log", wraps=editor.rotate_log) as rotate:
                    rc, report = self.start(run, Sleeper(), "--restart")
                self.assertEqual((rc, report["ok"]), (1, False))
                self.assertIn("systemd 254", report["error"])
                rotate.assert_not_called()
                self.assertEqual(self.log.read_bytes(), original_log)
        run = Units(active=True)
        run.systemd = 252
        self.start(run, Sleeper(), "--restart")
        self.assertEqual(run.heads(), ["systemd-run --version"])

    def test_systemd_minimum_reads_the_launcher_not_systemctl(self) -> None:
        """A newer systemctl does not excuse a systemd-run 253: refused before stop and log rotation."""
        self.install()
        original_log = self.log.read_bytes()
        run = Units(active=True)
        run.systemd, run.systemctl_version = 253, 262
        with mock.patch.object(editor, "rotate_log", wraps=editor.rotate_log) as rotate:
            rc, report = self.start(run, Sleeper(), "--restart")
        self.assertEqual((rc, report["ok"]), (1, False))
        self.assertIn("systemd 254", report["error"])
        self.assertEqual(run.heads(), ["systemd-run --version"])
        self.assertNotIn(["systemctl", "--version"], [argv for argv, _ in run.calls])
        rotate.assert_not_called()
        self.assertEqual(self.log.read_bytes(), original_log)

    def test_systemd_minimum_and_newer_start(self) -> None:
        """systemd-run 254 (the documented minimum, literal) and 262 pass the prerequisite and start the unit."""
        self.install()
        for version in (254, 262):
            with self.subTest(version=version):
                run = Units()
                run.systemd = version
                rc, report = self.start(run, Sleeper(self.log, NEW_ARMED))
                self.assertEqual((rc, report["armed"]), (0, NEW_ARMED))
                self.assertEqual(run.heads()[0], "systemd-run --version")
                self.assertIn("systemd-run --user --quiet", run.heads())

    def test_sigterm_handler_restored_after_success(self) -> None:
        """A normal successful start leaves the SIGTERM handler unchanged, and a worker thread needs none."""
        if not hasattr(signal, "SIGTERM"):
            self.skipTest("platform has no SIGTERM")
        self.install()
        saved = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, saved)

        def prior(_signum: int, _frame: object) -> None:
            """Stand in for a caller-installed SIGTERM handler."""

        signal.signal(signal.SIGTERM, prior)
        before = signal.getsignal(signal.SIGTERM)
        rc, report = self.start(Units(), Sleeper(self.log, NEW_ARMED))
        self.assertEqual((rc, report["armed"]), (0, NEW_ARMED))
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        worker_rc: list[int] = []
        thread = threading.Thread(target=lambda: worker_rc.append(
            self.start(Units(), Sleeper(self.log, NEW_ARMED))[0]))
        thread.start()
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(worker_rc, [0])
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def _install_test_sigterm(self):
        """Install a test-owned SIGTERM handler that raises _UnexpectedSigterm; restore the original on cleanup."""
        if os.name == "nt" or not hasattr(signal, "SIGTERM"):
            self.skipTest("POSIX SIGTERM self-delivery needs a POSIX host")
        saved = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, saved)

        def on_unexpected_sigterm(_signum: int, _frame: object) -> None:
            """Fail the test rather than letting default SIGTERM kill the runner."""
            raise _UnexpectedSigterm("SIGTERM reached the caller's handler during cleanup")

        signal.signal(signal.SIGTERM, on_unexpected_sigterm)
        return signal.getsignal(signal.SIGTERM)

    def test_sigterm_during_cleanup_is_deferred_until_the_stop(self) -> None:
        """SIGTERM during failed-start cleanup waits until stop ran, restores the handler and exits 143."""
        before = self._install_test_sigterm()
        self.install()
        run = SigtermOnCleanup()
        rc, report = self.start(run, Sleeper())
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        self.assert_terminated_report(rc, report)
        self.assertIsNotNone(run.signal_index)
        self.assertEqual(run.heads()[run.signal_index + 1:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def test_sigint_during_cleanup_is_deferred_until_the_stop(self) -> None:
        """Deliver a second Ctrl-C during is-active and observe stop before the interrupt propagates."""
        self.install()
        run = Units()
        received_at = []
        # A runner that inherited SIG_IGN would drop the second SIGINT whether or not cleanup defers it.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        prior = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))

        def interrupt() -> None:
            """Start cleanup with one Ctrl-C while waiting for the armed line."""
            raise KeyboardInterrupt

        def interrupt_cleanup(argv, cwd, timeout):
            """Deliver a second SIGINT from the cleanup probe before its active reply."""
            answer = run(argv, cwd, timeout)
            if run.active and not received_at and argv[:3] == ["systemctl", "--user", "is-active"]:
                received_at.append(len(run.calls))
                signal.raise_signal(signal.SIGINT)
            return answer

        with self.assertRaises(KeyboardInterrupt):
            self.start(interrupt_cleanup, Sleeper(then=interrupt))
        self.assertEqual(len(received_at), 1)
        self.assertEqual(run.heads()[received_at[0]:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)
        self.assertEqual((signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)), prior)

    def test_inherited_ignored_sigint_preserves_readiness_failure(self) -> None:
        """Sending SIGINT during failed-start cleanup respects the inherited ignore handler."""
        self.install()
        run = Units()
        received_at = []
        prior = signal.signal(signal.SIGINT, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGINT, prior)

        def interrupt_cleanup(argv, cwd, timeout):
            """Raise SIGINT from the first active query during failed-start cleanup."""
            result = run(argv, cwd, timeout)
            if run.active and not received_at and argv[:3] == ["systemctl", "--user", "is-active"]:
                received_at.append(len(run.calls))
                signal.raise_signal(signal.SIGINT)
            return result

        with mock.patch.object(editor, "wait_armed", side_effect=editor.EditorError("planted readiness failure")):
            try:
                rc, report = self.start(interrupt_cleanup, Sleeper())
            except KeyboardInterrupt:
                self.fail("the inherited SIG_IGN was replaced during cleanup")
        self.assertEqual((rc, report["error"]), (1, f"planted readiness failure; {editor.UNIT} stopped"))
        self.assertEqual(len(received_at), 1)
        self.assertEqual(run.heads()[received_at[0]:], ["systemctl --user stop", "systemctl --user is-active"])
        self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)

    def test_sigterm_during_interrupt_cleanup_chains_terminated(self) -> None:
        """SIGTERM during Ctrl-C cleanup stops the unit and raises Terminated chained from KeyboardInterrupt."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        before = self._install_test_sigterm()
        self.install()

        def interrupt() -> None:
            """Stand in for Ctrl-C while start waits for the armed line."""
            raise KeyboardInterrupt

        run = SigtermOnCleanup()
        sleeper = Sleeper(self.log, NEW_ARMED, then=interrupt)
        args = editor.parse_args(["start", "--scene", str(self.scene), "--wait", "10"])
        ctx = {"environ": self.env, "root": self.root, "run": run, "sleep": sleeper,
               "clock": sleeper.clock, "home": self.home, "runtime": self.runtime}
        with mock.patch.object(editor.shutil, "which", side_effect=WHICH.get), \
                self.assertRaises(editor.Terminated) as caught:
            editor.dispatch(args, ctx, sleeper.clock() + args.wait)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        self.assertIsInstance(caught.exception.__cause__, KeyboardInterrupt)
        self.assertEqual(caught.exception.outcome, f"{editor.UNIT} stopped")
        self.assertIsNotNone(run.signal_index)
        self.assertIn("systemctl --user stop", run.heads()[run.signal_index + 1:])
        self.assertFalse(run.active)
        run2 = SigtermOnCleanup()
        rc, report = self.start(run2, Sleeper(self.log, NEW_ARMED, then=lambda: os.kill(os.getpid(), signal.SIGTERM)))
        self.assertEqual((rc, signal.getsignal(signal.SIGTERM)), (143, before))
        self.assertIn(f"{editor.UNIT} stopped", report["error"])
        self.assertIn("systemctl --user stop", run2.heads()[run2.signal_index + 1:])
        self.assertFalse(run2.active)


class Lifecycle(Fixture):
    """The lifecycle lock, stop before the pin loads, systemctl state words."""

    def held(self):
        """Hold the lifecycle lock the way a second editor.py run would."""
        return editor.launch.exclusive_lock(editor.lock_path(self.runtime), 0)

    def test_held_lock_refuses_install_start_and_stop(self) -> None:
        """install, start and stop refuse while another run holds the lock, before any systemd call or copy."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        argvs = (["install"], ["stop"], ["start", "--scene", str(self.scene), "--wait", "10"])
        with self.held():
            for argv in argvs:
                with self.subTest(command=argv[0]):
                    run = Units(active=True)
                    rc, report = self.main(argv, run=run)
                    self.assertEqual(rc, 1)
                    self.assertIn("another editor.py install, start or stop is running", report["error"])
                    self.assertEqual(run.calls, [])

    def test_lock_is_shared_without_xdg_runtime_dir_and_across_checkouts(self) -> None:
        """Default runtime selection ignores XDG_RUNTIME_DIR and the checkout: every run meets the per-user lock."""
        if not hasattr(os, "getuid"):
            self.skipTest("the per-user runtime folder /run/user/<uid> needs a POSIX user id")
        base = self.base / "run-user"
        per_user = base / str(os.getuid())
        per_user.mkdir(parents=True)
        decoy = self.base / "decoy-runtime"
        decoy.mkdir()
        repo2 = self.base / "repo2"
        # (label, environ passed to main, checkout, process XDG_RUNTIME_DIR; None = removed from os.environ)
        cases = (("no-xdg", {}, self.root, None),
                 ("env-xdg", {**self.env, "XDG_RUNTIME_DIR": str(decoy)}, self.root, str(decoy)),
                 ("second-checkout", self.env, repo2, str(decoy)), ("process-xdg", None, self.root, str(decoy)))
        with mock.patch.object(editor, "USER_RUNTIME_BASE", base), \
                editor.launch.exclusive_lock(editor.lock_path(per_user), 0):
            for label, environ, root, process_xdg in cases:
                with self.subTest(case=label), mock.patch.dict(os.environ):
                    os.environ.pop("XDG_RUNTIME_DIR", None)
                    if process_xdg is not None:
                        os.environ["XDG_RUNTIME_DIR"] = process_xdg
                    run = Units(active=True)
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        rc = editor.main(["stop"], environ=environ, root=root, run=run, home=self.home)
                    self.assertEqual(rc, 1)
                    self.assertIn("another editor.py install, start or stop is running",
                                  json.loads(out.getvalue())["error"])
                    self.assertEqual(run.calls, [])

    def test_status_runs_while_the_lock_is_held(self) -> None:
        """status only reads, so it takes no lock and runs while another run holds it."""
        with self.held():
            rc, report = self.main(["status"], run=Units())
        self.assertEqual((rc, report["unit"]), (0, "inactive"))

    def test_lock_released_after_a_refusal(self) -> None:
        """A refused command releases the lock, so the next one runs."""
        self.assertEqual(self.main(["stop"], run=Units(no_bus=True))[0], 1)
        self.assertEqual(self.main(["stop"], run=Units())[0], 0)

    def test_lock_path(self) -> None:
        """The lock lives in the user runtime folder, whatever the environment or checkout."""
        self.assertEqual(editor.lock_path(self.runtime), self.runtime / editor.LOCK_NAME)

    def test_lock_path_refuses_a_missing_runtime_folder(self) -> None:
        """Without the user runtime folder install, start and stop refuse before any systemd call."""
        self.runtime.rmdir()
        run = Units(active=True)
        rc, report = self.main(["stop"], run=run)
        self.assertEqual(rc, 1)
        self.assertIn("no user runtime folder", report["error"])
        self.assertEqual(run.calls, [])

    def test_user_runtime(self) -> None:
        """The runtime folder is /run/user/<uid>; a platform without a POSIX uid is refused."""
        if hasattr(os, "getuid"):
            self.assertEqual(editor.user_runtime(), pathlib.Path("/run/user") / str(os.getuid()))
        with mock.patch.object(editor.os, "getuid", None, create=True), \
                self.assertRaisesRegex(editor.EditorError, "POSIX user id"):
            editor.user_runtime()

    def test_stop_runs_without_a_pin(self) -> None:
        """stop needs no pin.json, so a missing pin never keeps the editor running."""
        (self.root / "tools" / "ge_mcp" / "pin.json").unlink()
        run = Units(active=True)
        report = {"ok": True, "unit": editor.UNIT, "stopped": True, "was_active": True}
        self.assertEqual(self.main(["stop"], run=run), (0, report))
        self.assertFalse(run.active)

    def test_stop_of_a_stopped_unit(self) -> None:
        """stop of a stopped unit only asks systemd and reports that it was not active."""
        run = Units()
        self.assertEqual(self.main(["stop"], run=run)[1]["was_active"], False)
        self.assertEqual(run.heads(), ["systemctl --user is-active"])

    def test_failed_stop_refused(self) -> None:
        """A stop with a non-zero exit or a unit still active afterwards is refused."""
        cases = ((Units(active=True, stop_rc=1), "systemctl stop failed (rc 1)"),
                 (Units(active=True, stop_works=False), "still active after systemctl stop"))
        for run, text in cases:
            with self.subTest(text=text):
                rc, report = self.main(["stop"], run=run)
                self.assertEqual(rc, 1)
                self.assertIn(text, report["error"])

    def test_query_without_a_state_word_refused(self) -> None:
        """A systemctl is-active with no state word (no user bus) is a refusal, never a stopped unit."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        argvs = (["status"], ["stop"], ["start", "--scene", str(self.scene), "--wait", "10"])
        for argv in argvs:
            with self.subTest(command=argv[0]):
                run = Units(no_bus=True)
                rc, report = self.main(argv, run=run)
                self.assertEqual(rc, 1)
                self.assertEqual(report["error"], "systemctl is-active gave no unit state (rc 1)")
                self.assertNotIn("systemd-run --user --quiet", run.heads())

    def test_state_words(self) -> None:
        """Each state word systemd prints maps to running or stopped; anything else raises."""
        answers = {(0, "active\n"): True, (0, "reloading\n"): True, (3, "activating\n"): True,
                   (3, "deactivating\n"): True, (0, "refreshing\n"): True, (3, "inactive\n"): False,
                   (3, "failed\n"): False, (4, "inactive\n"): False}
        for (rc, out), want in answers.items():
            with self.subTest(out=out, rc=rc):
                self.assertIs(editor.unit_active(lambda argv, cwd, timeout, a=(rc, out): (*a, ""), self.root), want)
        for rc, out in ((1, ""), (0, "\n"), (0, "maybe\n"), (0, "Active\n")):
            with self.subTest(out=out, rc=rc), self.assertRaisesRegex(editor.EditorError, "gave no unit state"):
                editor.unit_active(lambda argv, cwd, timeout, a=(rc, out): (*a, ""), self.root)


class Failures(Fixture):
    """Operational failures still end in one masked JSON report."""

    @unittest.skipUnless(os.name == "posix", "a newline in a home component requires POSIX filenames")
    def test_status_oserror_omits_filename_with_newline(self) -> None:
        """An unreadable installed poller produces the same refusal for an escaped filename."""
        home = self.base / "a\nb"
        home.mkdir()
        scripts = home / "scripts"
        scripts.mkdir()
        target = scripts / pathlib.Path(editor.POLLER_REL).name
        target.touch()
        digest = editor.pinlib.sha256_file

        def unreadable(path):
            """Refuse the installed poller and hash the other input normally."""
            if path == target:
                raise PermissionError(errno.EACCES, "planted path text", str(target))
            return digest(path)

        with mock.patch.object(editor.pinlib, "sha256_file", side_effect=unreadable):
            result = self.main(["status"], env={"BULLSHIFT_GE_APPDATA": str(home)}, home=home)
        self.assertEqual(result, (1, {"ok": False, "error":
            "editor.py status: filesystem or process operation failed: PermissionError (EACCES)"}))

    def test_status_refuses_invalid_pin_entries(self) -> None:
        """Invalid metadata fails while loading the pin, before status queries systemd."""
        rel = editor.POLLER_REL
        template = self.pin["files"]
        cases = (None, [], "value", {"size": 1}, {"sha256": "a" * 64, "size": True},
                 {"sha256": "g" * 64, "size": 1}, {"sha256": "a" * 64, "size": -1})
        expected = f"pin.json entry {rel} must be an object with a 64-hex sha256 and a non-negative integer size"
        path = self.root / "tools/ge_mcp/pin.json"
        for entry in cases:
            with self.subTest(entry=entry):
                path.write_text(json.dumps({**self.pin, "files": {**template, rel: entry}}), encoding="utf-8")
                with self.assertRaises(editor.pinlib.PinError) as caught:
                    editor.pinlib.load_pin(path)
                self.assertEqual(str(caught.exception), expected)
                run = Units()
                self.assertEqual(self.main(["status"], run=run), (1, {"ok": False, "error": expected}))
                self.assertEqual(run.calls, [])

    def test_copy_failure_names_what_was_copied(self) -> None:
        """A copy that fails after the poller landed reports a partial copy."""
        real = os.replace

        def flaky(source, target):
            """Fail the wrapper replace with a permission error; replace everything else."""
            if pathlib.Path(target).name == editor.WRAPPER.name:
                raise PermissionError(13, "Permission denied", str(target))
            return real(source, target)

        with mock.patch.object(editor.os, "replace", side_effect=flaky):
            rc, report = self.main(["install"], home=self.base)
        self.assertEqual(rc, 1)
        self.assertEqual(report["error"], "editor.py install: copying into AppData/scripts failed after copying "
                                          "1 of 2 scripts: PermissionError (EACCES)")
        self.assertNotIn(str(self.base), self.raw)
        scripts = self.appdata / "scripts"
        self.assertEqual(sorted(path.name for path in scripts.iterdir()), ["ge_mcp_poller.lua"])

    @WINE_PATHS
    def test_masks_non_ascii_and_wine_home_before_json(self) -> None:
        """An OS failure leaves non-ASCII and Wine paths out of the report."""
        home = self.base / "home" / "renée"
        home.mkdir()
        wine_home = "Z:" + str(home).replace("/", "\\") + "\\repo\\s.i3d"
        linux_home = f"{home}/repo/s.i3d"

        def failing(argv, cwd, timeout):
            """Fail with an error holding both the Linux and the Wine backslash forms of the non-ASCII home."""
            raise OSError(f"cannot open {linux_home} or {wine_home}")

        rc, report = self.main(["stop"], run=failing, home=home)
        self.assertEqual(rc, 1)
        self.assertFalse(report["ok"])
        self.assertNotIn("renée", report["error"])
        self.assertNotIn(str(self.base), report["error"])
        self.assertNotIn("ren\\u00e9e", self.raw)
        self.assertNotIn(str(self.base), self.raw)
        self.assertEqual(report["error"], "editor.py stop: systemctl --user is-active: cannot start the command: "
                                          "OSError (UNKNOWN_ERRNO)")

    def test_systemctl_timeout_is_a_json_refusal(self) -> None:
        """A systemctl call past its deadline is a JSON refusal, not a traceback."""
        def hang(argv, cwd, timeout):
            """Stand in for a systemctl that never answers."""
            raise subprocess.TimeoutExpired(argv, timeout)

        rc, report = self.main(["stop"], run=hang)
        self.assertEqual(rc, 1)
        self.assertIn(f"timed out after {editor.SYSTEMCTL_TIMEOUT} s", report["error"])

    def test_missing_systemctl_is_a_json_refusal(self) -> None:
        """A systemctl that cannot start is a JSON refusal that names the program."""
        def missing(argv, cwd, timeout):
            """Stand in for a host without systemctl."""
            raise FileNotFoundError(2, "No such file or directory", argv[0])

        rc, report = self.main(["status"], run=missing)
        self.assertEqual(rc, 1)
        self.assertEqual(report["error"], "editor.py status: systemctl --user is-active: cannot start the command: "
                                          "FileNotFoundError (ENOENT)")


class SymlinkHomeMask(Fixture):
    """Masking of logical and physical home paths when the home folder is a symlink."""

    def _symlink_home(self) -> tuple[pathlib.Path, pathlib.Path]:
        """Create <tmp>/real/u and symlink <tmp>/link/u -> <tmp>/real/u; return (real, link)."""
        real = self.base / "real" / "u"
        real.mkdir(parents=True)
        link = self.base / "link" / "u"
        link.parent.mkdir()
        self.symlink(link, real)
        return real, link

    @WINE_PATHS
    def test_mask_symlink_home_logical_physical_and_wine(self) -> None:
        """home_pattern(Path(link)) masks both logical and physical Linux, Wine and escaped home paths."""
        real, link = self._symlink_home()
        home_re = editor.launch.home_pattern(pathlib.Path(str(link)))
        self.assertEqual(editor.launch.mask(f"{link}/x.i3d", home_re), "~/x.i3d")
        self.assertEqual(editor.launch.mask(f"{real}/x.i3d", home_re), "~/x.i3d")
        wine_real = "Z:" + str(real).replace("/", "\\") + "\\x"
        wine_link = "Z:" + str(link).replace("/", "\\") + "\\x"
        self.assertEqual(editor.launch.mask(wine_real, home_re), r"~\x")
        self.assertEqual(editor.launch.mask(wine_link, home_re), r"~\x")
        self.assertEqual(editor.launch.mask("z:" + str(real) + "/x", home_re), "~/x")
        masked_err = editor.launch.mask(str(OSError(2, "No such file", wine_real)), home_re)
        self.assertIn(r"'~\\x'", masked_err)
        self.assertNotIn(str(real), masked_err)
        self.assertNotIn(str(real).replace("/", r"\\"), masked_err)
        var_home = self.base / "var" / "home" / "u"
        var_home.mkdir(parents=True)
        home_root = self.base / "ostree-home"
        self.symlink(home_root, self.base / "var" / "home")
        ostree_re = editor.launch.home_pattern(home_root / "u")
        self.assertEqual(editor.launch.mask(f"{home_root}/u/x.i3d", ostree_re), "~/x.i3d")
        self.assertEqual(editor.launch.mask(f"{var_home}/x.i3d", ostree_re), "~/x.i3d")

    def test_mask_symlink_home_leaves_longer_leaf_names_unchanged(self) -> None:
        """Sibling paths with longer leaf names (<tmp>/real/u2/x, <tmp>/real/uu/x) stay unmasked."""
        real, link = self._symlink_home()
        home_re = editor.launch.home_pattern(link)
        samples = [
            f"{real.parent}/u2/x",
            f"{real.parent}/uu/x",
            f"{link.parent}/u2/x",
            f"{link.parent}/uu/x",
        ]
        if os.name == "posix":  # Wine Z: forms of a POSIX host path
            samples += ["Z:" + str(real.parent / leaf / "x").replace("/", "\\") for leaf in ("u2", "uu")]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(editor.launch.mask(sample, home_re), sample)

    def test_mask_symlink_home_longer_first_and_non_symlink_unchanged(self) -> None:
        """Longer home alternative matches first with no -data tail; non-symlink homes match existing output."""
        real_data = self.base / "real" / "u-data"
        real_data.mkdir(parents=True)
        short_link = self.base / "u"
        self.symlink(short_link, real_data)
        re_cross = editor.launch.home_pattern(short_link)
        self.assertEqual(editor.launch.mask(f"{real_data}/x", re_cross), "~/x")
        self.assertEqual(editor.launch.mask(f"{short_link}/x", re_cross), "~/x")
        same_dir = self.base / "h"
        phys_long = same_dir / "u-data"
        phys_long.mkdir(parents=True)
        log_short = same_dir / "u"
        self.symlink(log_short, phys_long)
        re_same = editor.launch.home_pattern(log_short)
        self.assertEqual(editor.launch.mask(f"{phys_long}/x", re_same), "~/x")
        self.assertEqual(editor.launch.mask(f"{log_short}/x", re_same), "~/x")
        if os.name == "posix":  # Wine Z: form of a POSIX host path
            self.assertEqual(editor.launch.mask("Z:" + str(phys_long).replace("/", "\\") + "\\x", re_same), r"~\x")
        phys_short = self.base / "h2" / "u"
        phys_short.mkdir(parents=True)
        log_long = self.base / "h2" / "u-link"
        self.symlink(log_long, phys_short)
        re_rev = editor.launch.home_pattern(log_long)
        self.assertEqual(editor.launch.mask(f"{log_long}/x", re_rev), "~/x")
        self.assertEqual(editor.launch.mask(f"{phys_short}/x", re_rev), "~/x")
        root_link = self.base / "root-home"
        self.symlink(root_link, pathlib.Path("/"))
        re_root = editor.launch.home_pattern(root_link)
        self.assertEqual(editor.launch.mask(f"{root_link}/x", re_root), "~/x")
        self.assertEqual(editor.launch.mask("/etc/hosts", re_root), "/etc/hosts")
        plain = self.base / "plain" / "u"
        plain.mkdir(parents=True)
        plain_re = editor.launch.home_pattern(plain)
        pure_re = editor.launch.home_pattern(pathlib.PurePath(plain))
        self.assertEqual(plain_re.alternatives, pure_re.alternatives)
        existing = [
            f"{plain}/repo/a.i3d",
            f"{plain}2/x",
            f"{plain}-old/x",
            f"at {plain}.",
            "owner 76561190123456789 and userdata/12345/config",
        ]
        if os.name == "posix":  # Wine Z: forms of a POSIX host path
            existing += ["Z:" + str(plain).replace("/", "\\") + "\\repo", "z:" + str(plain) + "/repo"]
        for sample in existing:
            with self.subTest(sample=sample):
                self.assertEqual(editor.launch.mask(sample, plain_re), editor.launch.mask(sample, pure_re))

    def test_home_pattern_realpath_errors_fall_back_to_logical(self) -> None:
        """When os.path.realpath raises OSError or RuntimeError, home_pattern keeps the logical pattern."""
        real, link = self._symlink_home()
        pure_re = editor.launch.home_pattern(pathlib.PurePath(link))
        for exc in (OSError(40, "Too many levels of symbolic links"), RuntimeError("Symlink loop")):
            with self.subTest(exc=type(exc).__name__):
                with mock.patch.object(editor.launch.os.path, "realpath", side_effect=exc):
                    home_re = editor.launch.home_pattern(link)
                self.assertEqual(home_re.alternatives, pure_re.alternatives)
                self.assertEqual(editor.launch.mask(f"{link}/x.i3d", home_re), "~/x.i3d")
                self.assertEqual(editor.launch.mask(f"{real}/x.i3d", home_re), f"{real}/x.i3d")

    @WINE_PATHS
    def test_editor_main_masks_symlink_home_physical_path(self) -> None:
        """An OS failure leaves physical home paths out of the report after symlink resolution."""
        real, link = self._symlink_home()
        wine_real = "Z:" + str(real).replace("/", "\\") + "\\repo\\s.i3d"

        def failing(argv, cwd, timeout):
            """Fail with an error holding both Linux and Wine forms of the physical home path."""
            raise OSError(f"cannot open {real}/repo/s.i3d or {wine_real}")

        rc, report = self.main(["stop"], run=failing, home=link)
        self.assertEqual(rc, 1)
        self.assertEqual(report["error"], "editor.py stop: systemctl --user is-active: cannot start the command: "
                                          "OSError (UNKNOWN_ERRNO)")
        self.assertNotIn(str(real), self.raw)
        self.assertNotIn(str(link), self.raw)

    def test_editor_main_masks_symlink_home_start_report(self) -> None:
        """editor.main with home set to a symlink masks the physical scene path in start reports."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)
        self.install()
        with tempfile.TemporaryDirectory() as link_tmp:
            link_home = pathlib.Path(link_tmp).resolve() / "u"
            self.symlink(link_home, self.base)
            sym_scene = link_home / "repo" / ".cache" / "bullshift-scenes" / "s.i3d"
            env = {**self.env, "BULLSHIFT_GE_PROTONPATH": str(self.proton)}
            rc, report = self.main(
                ["start", "--scene", str(sym_scene), "--wait", "10"],
                run=Units(),
                sleep=Sleeper(self.log, NEW_ARMED),
                env=env,
                home=link_home,
            )
        self.assertEqual((rc, report["scene"]), (0, "~/repo/.cache/bullshift-scenes/s.i3d"))
        self.assertNotIn(str(self.base), self.raw)
        self.assertNotIn(str(link_home), self.raw)

    def test_home_pattern_pure_path_stays_lexical(self) -> None:
        """PurePath inputs match only the logical path, leave the physical path unchanged and never call realpath."""
        real, link = self._symlink_home()
        pure_native = editor.launch.home_pattern(pathlib.PurePath(link))
        self.assertEqual(editor.launch.mask(f"{link}/x.i3d", pure_native), "~/x.i3d")
        self.assertEqual(editor.launch.mask(f"{real}/x.i3d", pure_native), f"{real}/x.i3d")
        if os.name == "posix":  # Wine Z: form of a POSIX host path
            wine_real = "Z:" + str(real).replace("/", "\\") + "\\x.i3d"
            self.assertEqual(editor.launch.mask(wine_real, pure_native), wine_real)
        with mock.patch.object(
            editor.launch.os.path, "realpath", side_effect=AssertionError("PurePath touched the file system")
        ):
            editor.launch.home_pattern(pathlib.PurePath(link))
            pure_win = editor.launch.home_pattern(pathlib.PureWindowsPath(r"C:\Users\u"))
        self.assertEqual(editor.launch.mask(r"C:\Users\u\x.i3d", pure_win), r"~\x.i3d")


@contextlib.contextmanager
def _chdir(target: pathlib.Path):
    """Change the working directory to ``target`` for the block and restore the previous one after."""
    saved = os.getcwd()
    os.chdir(target)
    try:
        yield
    finally:
        os.chdir(saved)


class Proton(Fixture):
    @unittest.skipUnless(os.name == "posix", "named-user expansion uses the POSIX account lookup")
    def test_start_refuses_unexpandable_proton_home(self) -> None:
        """A missing named Proton home produces the fixed JSON error."""
        if self.no_symlink is not None:
            self.skipTest(self.no_symlink)  # without the Z: link, start_plan stops at windows_path first
        env = {**self.env, "BULLSHIFT_GE_PROTONPATH": "~bullshift-ge-test-nonexistent-user/Proton"}
        rc, report = self.main(["start", "--scene", str(self.scene)], env=env)
        self.assertEqual((rc, report), (1, {"ok": False, "error": "BULLSHIFT_GE_PROTONPATH could not expand its home folder"}))
        self.assertNotIn("Traceback", self.raw)


    def test_found_in_second_library(self) -> None:
        """Proton is found in the second Steam library."""
        self.assertEqual(editor.proton_path({}, self.home), self.proton)

    def test_relative_library_is_skipped_for_absolute_library(self) -> None:
        """An earlier relative library is ignored even when it contains Proton."""
        relative = pathlib.Path("relative-lib")
        write_files(self.base / relative, {f"steamapps/common/{editor.DEFAULT_PROTON}/proton": PROTON_SCRIPT})
        write_files(self.home, {".steam/root/steamapps/libraryfolders.vdf": vdf([relative, self.base / "lib2"])})
        with _chdir(self.base):
            self.assertEqual(editor.proton_path({}, self.home), self.proton)

    def test_only_relative_library_reports_ignored_entry(self) -> None:
        """A relative library alone cannot supply Proton and is counted in the error."""
        write_files(self.home, {".steam/root/steamapps/libraryfolders.vdf": vdf([pathlib.Path("lib2")])})
        with _chdir(self.base), self.assertRaisesRegex(
            editor.EditorError, r"relative library entries ignored: 1"
        ):
            editor.proton_path({}, self.home)

    def test_explicit_path_wins_and_is_checked(self) -> None:
        """BULLSHIFT_GE_PROTONPATH wins and must hold a proton script."""
        self.assertEqual(editor.proton_path({"BULLSHIFT_GE_PROTONPATH": str(self.proton)}, self.home), self.proton)
        with self.assertRaisesRegex(editor.EditorError, "no proton script"):
            editor.proton_path({"BULLSHIFT_GE_PROTONPATH": str(self.base)}, self.home)

    def test_relative_protonpath_becomes_absolute(self) -> None:
        """A relative BULLSHIFT_GE_PROTONPATH resolves against cwd to an absolute path in proton_path and unit_argv."""
        before = pathlib.Path.cwd()
        env = {**self.env, "BULLSHIFT_GE_PROTONPATH": self.proton.name}
        with _chdir(self.proton.parent):
            got = editor.proton_path({"BULLSHIFT_GE_PROTONPATH": self.proton.name}, self.home)
            self.assertTrue(got.is_absolute())
            self.assertEqual(got, self.proton)
            self.assertEqual(editor.proton_path({"BULLSHIFT_GE_PROTONPATH": self.proton.name}, self.base / "nohome"),
                             self.proton)
            if self.no_symlink is None:
                with mock.patch.object(editor.shutil, "which", side_effect=WHICH.get):
                    plan = editor.start_plan(env, self.root, str(self.scene), self.home)
            else:
                plan = {"env": ENV, "prefix": self.prefix, "proton": got, "umu": UMU, "exe": self.exe,
                        "scene_win": "Z:\\s.i3d"}
            argv = editor.unit_argv(plan, env)
        self.assertEqual(pathlib.Path.cwd(), before)
        self.assertEqual(plan["proton"], self.proton)
        self.assertIn(f"PROTONPATH={self.proton}", argv)

    def test_unknown_name_refused(self) -> None:
        """A Proton name found in no library is refused."""
        with self.assertRaisesRegex(editor.EditorError, "BULLSHIFT_GE_PROTON was not found in the Steam libraries"):
            editor.proton_path({"BULLSHIFT_GE_PROTON": "Proton 9.0"}, self.home)

    def test_library_cap(self) -> None:
        """Only the first MAX_LIBRARIES libraries are read, so a later Proton is not found."""
        paths = [self.base / f"none{index}" for index in range(editor.MAX_LIBRARIES)] + [self.base / "lib2"]
        write_files(self.home, {".steam/root/steamapps/libraryfolders.vdf": vdf(paths)})
        self.assertEqual(len(editor.steam_libraries(self.home / ".steam/root/steamapps/libraryfolders.vdf")), editor.MAX_LIBRARIES)
        with self.assertRaises(editor.EditorError):
            editor.proton_path({}, self.home)

    def test_library_path_must_be_on_one_line(self) -> None:
        """After 128 blank lines, an indented row matches alone; its match starts at its own indentation."""
        library = self.base / "lib2"
        blank = "\n" * 128
        row = f' \t"path"\t"{library}"'
        path = self.base / editor.VDF_NAME
        path.write_text(f'{blank}{row}\n  "path"\n    "/foreign"\n', encoding="utf-8")
        self.assertEqual(editor.steam_libraries(path), [library])
        self.assertEqual(editor.VDF_PATH.search(blank + row).span(), (128, 128 + len(row)))

    def test_missing_vdf_refused(self) -> None:
        """A home without libraryfolders.vdf is refused."""
        with self.assertRaisesRegex(editor.EditorError, "Steam libraries"):
            editor.proton_path({}, self.base / "nohome")

    def test_steam_libraries_missing_directory_and_regular(self) -> None:
        """steam_libraries returns [] when missing, refuses a directory, parses regular files and keeps override."""
        vdf_path = self.home / ".steam" / "root" / "steamapps" / "libraryfolders.vdf"
        self.assertEqual(editor.steam_libraries(vdf_path), [self.base / "lib1", self.base / "lib2"])
        self.assertEqual(editor.steam_libraries(self.base / "missing.vdf"), [])
        vdf_path.unlink()
        vdf_path.mkdir()
        with self.assertRaises(editor.EditorError) as caught:
            editor.steam_libraries(vdf_path)
        required = "libraryfolders.vdf is not a regular file"
        self.assertTrue(str(caught.exception).startswith(required), str(caught.exception))
        if os.name != "nt":  # Windows adds ": <error kind>" for a directory it refuses to open.
            self.assertEqual(str(caught.exception), required)
        self.assertEqual(editor.proton_path({"BULLSHIFT_GE_PROTONPATH": str(self.proton)}, self.home), self.proton)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX mkfifo is required to test a named pipe at libraryfolders.vdf")
    def test_steam_libraries_fifo_refused_without_blocking(self) -> None:
        """A FIFO at libraryfolders.vdf raises the non-regular error within 5 s without blocking; override skips it."""
        vdf_path = self.home / ".steam" / "root" / "steamapps" / "libraryfolders.vdf"
        vdf_path.unlink()
        os.mkfifo(vdf_path)
        threads: list[threading.Thread] = []
        self.addCleanup(_release_fifo_threads, vdf_path, threads)
        with mock.patch.object(editor, "steam_libraries", side_effect=AssertionError("override must not read the vdf")):
            self.assertEqual(editor.proton_path({"BULLSHIFT_GE_PROTONPATH": str(self.proton)}, self.home), self.proton)
        outcome: list[object] = []
        thread = threading.Thread(
            target=lambda: _capture_call(lambda h: editor.proton_path({}, h), self.home, outcome), daemon=True
        )
        threads.append(thread)
        thread.start()
        thread.join(timeout=1.5)
        self.assertFalse(thread.is_alive(), "proton_path blocked on FIFO libraryfolders.vdf")
        self.assertEqual(len(outcome), 1)
        self.assertIsInstance(outcome[0], editor.EditorError)
        self.assertEqual(str(outcome[0]), "libraryfolders.vdf is not a regular file")


class Exe(Fixture):
    def test_wine_prefix_resolves_appdata_symlink(self) -> None:
        """An AppData alias outside the prefix uses the prefix of its target."""
        appdata = self.base / self.appdata.name
        self.symlink(appdata, self.appdata)
        self.assertEqual(editor.wine_prefix(appdata), self.prefix)

    def test_wine_prefix_refuses_dangling_appdata_symlink(self) -> None:
        """A dangling AppData alias reports the Wine prefix requirement exactly."""
        appdata = self.base / self.appdata.name
        self.symlink(appdata, self.base / "missing")
        with self.assertRaises(editor.EditorError) as caught:
            editor.wine_prefix(appdata)
        self.assertEqual(
            str(caught.exception), "BULLSHIFT_GE_APPDATA is not inside a Wine prefix (drive_c next to dosdevices)"
        )

    def test_version_from_appdata_name(self) -> None:
        """The editor.exe path follows the version in the AppData folder name."""
        self.assertEqual(editor.editor_exe(self.prefix, self.appdata), self.exe)

    def test_appdata_without_version_refused(self) -> None:
        """An AppData folder name without a version is refused."""
        with self.assertRaisesRegex(editor.EditorError, "carries no editor version"):
            editor.editor_exe(self.prefix, self.appdata.with_name("GIANTS Editor 64bit"))

    def test_missing_exe_refused(self) -> None:
        """A missing editor.exe for that version is refused."""
        self.exe.unlink()
        with self.assertRaisesRegex(editor.EditorError, "no editor.exe for the AppData version in the Wine prefix"):
            editor.editor_exe(self.prefix, self.appdata)


class StatusStop(Fixture):
    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is unavailable on this platform")
    def test_status_refuses_fifo_instead_of_waiting_for_a_writer(self) -> None:
        """Hash a FIFO from status in a child whose wait is independently bounded."""
        scripts = self.appdata / "scripts"
        scripts.mkdir()
        os.mkfifo(scripts / pathlib.Path(editor.POLLER_REL).name)
        script = """
import pathlib, runpy, sys
api = runpy.run_path(sys.argv[1])
root, home, appdata = map(pathlib.Path, sys.argv[2:])
sys.exit(api['main'](['status'], environ={'BULLSHIFT_GE_APPDATA': str(appdata)}, root=root,
                    run=lambda *_: (3, 'inactive\\n', ''), home=home))
"""
        command = [sys.executable, "-I", "-B", "-c", script, str(ROOT / "tools/ge_mcp/editor.py"),
                   str(self.root), str(self.home), str(self.appdata)]
        result = subprocess.run(command, env={"PATH": os.defpath}, capture_output=True, text=True, timeout=5, check=False)
        self.assertEqual((result.returncode, result.stderr, json.loads(result.stdout)), (1, "", {
            "ok": False, "error": "editor.py status: filesystem or process operation failed: OSError (EINVAL)",
        }))


    def test_status_reports_unit_scripts_and_last_armed(self) -> None:
        """Status reports the unit state, the installed scripts and the last armed line."""
        rc, report = self.main(["status"], run=Units(active=True))
        self.assertEqual(rc, 0)
        self.assertEqual(report, {"ok": True, "unit": "active", "last_armed": OLD_ARMED,
                                  "scripts": {"poller": "missing", "wrapper": "missing"}})

    def test_status_reads_past_eight_mib(self) -> None:
        """Status reports the last armed line of a log longer than 8 MiB, so a later stopped loop shows."""
        self.log.write_text(OLD_ARMED + "\n" + "y" * BIG + "\n" + STOPPED + "\n", encoding="utf-8")
        rc, report = self.main(["status"], run=Units(active=True))
        self.assertEqual((rc, report["last_armed"]), (0, STOPPED))

    def test_status_reports_last_armed_past_growth_cap(self) -> None:
        """Status scans past MAX_CHUNKS * CHUNK in bounded chunks and reports the newest armed line."""
        filler = ("y" * 90 + "\n") * 8
        self.log.write_text(OLD_ARMED + "\n" + filler + STOPPED + "\ntrailer\n", encoding="utf-8")
        with mock.patch.object(editor, "CHUNK", 128), mock.patch.object(editor, "MAX_CHUNKS", 4), \
                mock.patch.object(editor, "MAX_LINE", 256):
            self.assertGreater(self.log.stat().st_size, editor.MAX_CHUNKS * editor.CHUNK)
            rc, report = self.main(["status"], run=Units(active=True))
            self.assertEqual((rc, report["last_armed"]), (0, STOPPED))
            with self.assertRaisesRegex(editor.EditorError, "larger than 512 bytes"):
                editor.wait_armed(self.log, 4, Sleeper().ctx(), always_alive)

    def test_status_armed_line_across_chunk_edge(self) -> None:
        """A terminated armed line straddling a chunk boundary is reported whole."""
        prefix = OLD_ARMED + "\n" + "p" * 18 + "\n"
        self.log.write_text(prefix + NEW_ARMED + "\n", encoding="utf-8")
        with mock.patch.object(editor, "CHUNK", 32), mock.patch.object(editor, "MAX_CHUNKS", 2), \
                mock.patch.object(editor, "MAX_LINE", 256):
            edge = len(prefix.encode("utf-8")) % editor.CHUNK
            self.assertGreater(edge, 0)
            self.assertLess(edge, editor.CHUNK - 4)
            rc, report = self.main(["status"], run=Units(active=True))
        self.assertEqual((rc, report["last_armed"]), (0, NEW_ARMED))

    def test_armed_record_requires_a_newline(self) -> None:
        """A live partial record can become a ready line or an invalid suffixed line."""
        for suffix, ready in (("", False), ("\n", True), (" extra\n", False)):
            with self.subTest(suffix=suffix):
                self.log.write_bytes((NEW_ARMED + suffix).encode())
                self.assertEqual(editor.armed_lines(self.log), [NEW_ARMED] if ready else [])
                self.assertEqual(editor.last_armed_line(self.log), NEW_ARMED if ready else None)
                if ready:
                    self.assertEqual(editor.wait_armed(self.log, 2, Sleeper().ctx(), always_alive), NEW_ARMED)
                else:
                    with self.assertRaisesRegex(editor.EditorError, "no fresh"):
                        editor.wait_armed(self.log, 2, Sleeper().ctx(), always_alive)

    def test_armed_record_refuses_scene_filename_and_trailing_text(self) -> None:
        """Both readers reject a spoofed load message and any suffix on a valid record."""
        load = "[bullshift] scene opened, arming the GE-MCP poller: "
        spoofed = (
            load + "[GE-MCP] bridge armed loop playing=true.i3d",
            load + NEW_ARMED + ".i3d",
            NEW_ARMED + " extra",
            NEW_ARMED + "\rjunk",
            "x" * 300 + NEW_ARMED,
            NEW_ARMED + "z" * 300,
        )
        self.log.write_text("\n".join(spoofed) + "\n", encoding="utf-8")
        with mock.patch.object(editor, "CHUNK", 64), mock.patch.object(editor, "MAX_LINE", 96):
            self.assertEqual(editor.armed_lines(self.log), [])
            self.assertIsNone(editor.last_armed_line(self.log))
            with self.assertRaisesRegex(editor.EditorError, "no fresh"):
                editor.wait_armed(self.log, 2, Sleeper().ctx(), always_alive)

    def test_armed_record_accepts_supported_prefixes_and_crlf(self) -> None:
        """Bare, informational and timestamped poller records are accepted as complete lines."""
        prefixes = ("", "Info: ", "2026-12-02 17:20:00.123 ", "2026-12-02T17:20:00 Info: ")
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                record = prefix + NEW_ARMED
                self.log.write_bytes((record + "\r\n").encode())
                self.assertEqual(editor.armed_lines(self.log), [record])
                self.assertEqual(editor.last_armed_line(self.log), record)
                self.assertEqual(editor.wait_armed(self.log, 2, Sleeper().ctx(), always_alive), record)

    def test_status_overlong_line_keeps_previous_armed(self) -> None:
        """An invalid overlong line cannot supply a match from any chunk offset."""
        for offset in range(64):
            self.log.write_text(OLD_ARMED + "\n" + "x" * (300 + offset) + NEW_ARMED + "\n", encoding="utf-8")
            with mock.patch.object(editor, "CHUNK", 64), mock.patch.object(editor, "MAX_LINE", 96):
                self.assertEqual(editor.last_armed_line(self.log), OLD_ARMED, offset)

    def test_status_reads_fstat_snapshot_only(self) -> None:
        """Bytes beyond the initial fstat size are ignored so status reads a bounded snapshot."""
        head = (OLD_ARMED + "\n").encode("utf-8")
        self.log.write_bytes(head + (STOPPED + "\n").encode("utf-8"))
        real_fstat = editor.os.fstat
        with mock.patch.object(
            editor.os, "fstat", side_effect=lambda fd: mock.Mock(st_size=len(head), st_mode=real_fstat(fd).st_mode)
        ):
            rc, report = self.main(["status"], run=Units(active=True))
        self.assertEqual((rc, report["last_armed"]), (0, OLD_ARMED))

    def test_status_refuses_directory_log(self) -> None:
        """When editor_log.txt is a folder (IsADirectoryError), status exits 1 with ok false, not last_armed null."""
        self.log.unlink()
        self.log.mkdir()
        rc, report = self.main(["status"], run=Units(active=True))
        self.assertEqual(rc, 1)
        self.assertFalse(report["ok"])
        self.assertNotIn("last_armed", report)
        self.assertTrue(report["error"])

    def test_stop(self) -> None:
        """Stop stops the unit, checks it is gone and reports that it was active."""
        run = Units(active=True)
        report = {"ok": True, "unit": editor.UNIT, "stopped": True, "was_active": True}
        self.assertEqual(self.main(["stop"], run=run), (0, report))
        self.assertEqual(run.heads(), ["systemctl --user is-active", "systemctl --user stop", "systemctl --user is-active"])
        self.assertFalse(run.active)

    def test_committed_wrapper_is_licensed_and_tracked_path(self) -> None:
        """The wrapper is read from its tracked path under tools/ge_mcp/editor."""
        self.assertEqual(editor.WRAPPER, ROOT / "tools" / "ge_mcp" / "editor" / "bullshift_ge_mcp_autoload.lua")


# Runs the committed wrapper in a Lua 5.1 interpreter with stub editor
# functions. The harness is bullshift test code: it loads the wrapper the way the
# editor does (user scripts first, the editor's hook globals after), then
# opens scenes and prints one key=value line per observation.
HARNESS = r"""
local wrapper, mode, appdata = arg[1], arg[2], arg[3]
local out = {}
local function note(key, value) out[#out + 1] = key .. "=" .. tostring(value) end
local sourced = {}
local printed = {}
local realPrint = print
function getAppDataPath() return appdata end
function source(path) sourced[#sourced + 1] = path end
print = function(text) printed[#printed + 1] = tostring(text) end
local listeners = {}
local function defineHooks()
    HookType = {}
    HookType.ON_FILE_OPEN = 0
    function addEventListener(hookType, func)
        listeners[hookType] = listeners[hookType] or {}
        table.insert(listeners[hookType], func)
        return func
    end
    function openScene(path)
        for _, func in ipairs(listeners[HookType.ON_FILE_OPEN] or {}) do func(path) end
    end
end
local foreign = {}
if mode == "hooks-first" then defineHooks() end
if mode == "foreign-metatable" then setmetatable(_G, foreign) end
if mode == "protected-metatable" then
    foreign = "locked"
    setmetatable(_G, {__metatable = foreign})
end
dofile(wrapper)
note("sourced_at_load", #sourced)
note("metatable_while_waiting", getmetatable(_G) ~= nil and getmetatable(_G) ~= foreign)
if mode == "twice" then dofile(wrapper) end
if mode ~= "hooks-first" then defineHooks() end
note("metatable_after_hooks", getmetatable(_G) == nil and "none" or (getmetatable(_G) == foreign and "foreign" or "bullshift"))
note("listeners", #(listeners[0] or {}))
openScene("C:/scene.i3d")
openScene("C:/scene.i3d")
note("sourced_after_two_opens", #sourced)
for _, path in ipairs(sourced) do note("source", path) end
for _, text in ipairs(printed) do note("print", text) end
realPrint(table.concat(out, "\n"))
"""


def lua_interpreters() -> list:
    """Return the lua5.1 and luajit interpreters found on PATH."""
    import shutil
    return [path for path in (shutil.which(name) for name in ("lua5.1", "luajit")) if path]


# GIANTS Editor 10.0.14 saved this empty scene (2026-11-30, File > New, File > Save As bullshift-audit.i3d);
# the Export element naming the editor is left out here, as scene --new leaves it out.
EDITOR_SAVED = """<?xml version="1.0" encoding="iso-8859-1"?>

<i3D name="bullshift-audit.i3d" version="1.6" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" \
xsi:noNamespaceSchemaLocation="http://i3d.giants.ch/schema/i3d-1.6.xsd">
  <Asset>
  </Asset>

  <Files>
  </Files>


  <Materials>
  </Materials>


  <Shapes>
  </Shapes>

  <Scene>
  </Scene>

</i3D>
"""


def xml_shape(root) -> list[tuple]:
    """Return tag, attributes, stripped text and child tags of every element in document order."""
    return [(el.tag, sorted(el.attrib.items()), (el.text or "").strip(), [c.tag for c in el]) for el in root.iter()]


class NewScene(Fixture):
    """editor.py scene --new writes an empty scene skeleton into .cache/bullshift-scenes/ only."""

    MOVED_FOLDER_MESSAGE = "the checkout path .cache/bullshift-scenes no longer leads to the folder scene --new opened"
    MOVED_AFTER_LINK_MESSAGE = f"{MOVED_FOLDER_MESSAGE}; the scene was linked in the opened folder and left there"

    def setUp(self) -> None:
        """Start from a fresh checkout: no .cache folder, a folder outside the checkout to watch."""
        super().setUp()
        shutil.rmtree(self.root / ".cache")
        self.folder = self.root / ".cache" / "bullshift-scenes"
        self.outside = self.base / "outside"
        self.outside.mkdir()

    def new_scene(self, name: str, **kwargs) -> tuple[int, dict]:
        """Run editor.py scene --new=<name> with no settings and a runner that records calls."""
        self.run = Units()
        return self.main(["scene", f"--new={name}"], run=self.run, env={}, **kwargs)

    def test_new_scene_on_fresh_checkout(self) -> None:
        """A fresh checkout gets .cache/bullshift-scenes/<name>.i3d; no settings, pin, lock or systemd call is used."""
        self.require_unnamed_scene_output()
        self.assertFalse((self.root / ".cache").exists())
        (self.root / "tools" / "ge_mcp" / "pin.json").unlink()
        rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 0, report)
        data = (self.folder / "bullshift-audit.i3d").read_bytes()
        self.assertEqual(report, {"ok": True, "scene": ".cache/bullshift-scenes/bullshift-audit.i3d", "bytes": len(data)})
        self.assertEqual(data, editor.scene_skeleton("bullshift-audit.i3d"))
        self.assertEqual(self.run.calls, [])
        self.assertFalse((self.runtime / editor.LOCK_NAME).exists())
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["bullshift-audit.i3d"])

    def test_new_scene_in_a_4090_byte_checkout(self) -> None:
        """Publish the complete scene when appending /.cache to the checkout would exceed Linux PATH_MAX."""
        depth = 20
        root = self.root
        width, extra = divmod(4090 - len(os.fsencode(root)), depth)
        # Bound: depth is 20 fixed directory levels.
        for level in range(depth):
            root /= "d" * (width - 1 + (level < extra))
            root.mkdir()
        self.assertEqual(len(os.fsencode(root)), 4090)
        self.root = root
        self.require_unnamed_scene_output()

        rc, report = self.new_scene("bullshift-audit")
        expected = editor.scene_skeleton("bullshift-audit.i3d")
        scene = ".cache/bullshift-scenes/bullshift-audit.i3d"
        self.assertEqual((rc, report), (0, {"ok": True, "scene": scene, "bytes": len(expected)}))
        root_fd = os.open(root, editor.DIR_OPEN)
        self.addCleanup(os.close, root_fd)
        scene_fd = os.open(scene, os.O_RDONLY, dir_fd=root_fd)
        self.addCleanup(os.close, scene_fd)
        self.assertEqual(os.read(scene_fd, len(expected) + 1), expected)

    def test_new_scene_matches_the_editor_saved_shape(self) -> None:
        """The skeleton parses to the editor-saved scene minus Export: same tags, order, attributes, no text."""
        data = editor.scene_skeleton("bullshift-audit.i3d")
        self.assertTrue(data.startswith(b'<?xml version="1.0" encoding="iso-8859-1"?>\n'))
        made = ET.fromstring(data)
        saved = ET.fromstring(EDITOR_SAVED.encode("iso-8859-1"))
        self.assertEqual(xml_shape(made), xml_shape(saved))
        self.assertEqual([child.tag for child in made], list(editor.SCENE_PARTS))
        self.assertEqual(list(made.iter("Export")), [])
        self.assertNotIn(b"GIANTS", data)

    def test_new_scene_passes_the_start_scene_check(self) -> None:
        """start's own scene check accepts the written file as a bullshift-owned .i3d scene."""
        self.require_unnamed_scene_output()
        rc, report = self.new_scene("bullshift-audit.i3d")
        self.assertEqual(rc, 0, report)
        self.assertEqual(editor.bullshift_scene(str(self.root / report["scene"]), self.root),
                         (self.folder / "bullshift-audit.i3d").resolve())

    def test_new_scene_follows_a_symlink_to_the_checkout_root(self) -> None:
        """A checkout alias yields the scene at the same path under the real root."""
        alias = self.base / "checkout-alias"
        self.symlink(alias, self.root)
        self.root = alias
        self.require_unnamed_scene_output()
        rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report.get("scene")), (0, ".cache/bullshift-scenes/bullshift-audit.i3d"), report)
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))

    def test_i3d_suffix_is_optional_and_case_free(self) -> None:
        """NAME.i3d and NAME.I3D write NAME.i3d with the skeleton; mixed case, digits, _ and - are kept."""
        self.require_unnamed_scene_output()
        # Bound: two valid .i3d suffix-case inputs.
        for name, file_name in (("BullShift_Audit-2.i3d", "BullShift_Audit-2.i3d"), ("x9.I3D", "x9.i3d")):
            with self.subTest(name=name):
                rc, report = self.new_scene(name)
                self.assertEqual((rc, report.get("scene")), (0, f".cache/bullshift-scenes/{file_name}"), report)
                self.assertEqual((self.folder / file_name).read_bytes(), editor.scene_skeleton(file_name))

    def test_existing_scene_is_never_replaced(self) -> None:
        """An existing file of that name stays byte-identical and the command exits 1."""
        self.require_unnamed_scene_output()
        self.folder.mkdir(parents=True)
        (self.folder / "bullshift-audit.i3d").write_bytes(b"keep\n")
        rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 1)
        self.assertEqual(report["error"], "editor.py scene: the scene bullshift-audit.i3d already exists; "
                         "scene --new never replaces a file: FileExistsError (EEXIST)")
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), b"keep\n")

    def test_write_new_link_refusals(self) -> None:
        """Refuse an occupied name with its message and EEXIST cause, keep the entry's bytes and create no scene."""
        self.require_unnamed_scene_output()
        fd = editor.scene_folder(self.root)
        self.addCleanup(os.close, fd)
        occupied = self.folder / "bullshift-audit.i3d"
        occupied.write_bytes(b"keep\n")
        with self.assertRaises(editor.EditorError) as raised:
            editor.write_new(fd, self.root, occupied.name, b"new scene")
        self.assertEqual(str(raised.exception),
                         "the scene bullshift-audit.i3d already exists; scene --new never replaces a file")
        self.assertEqual(raised.exception.__cause__.errno, errno.EEXIST)
        self.assertEqual(occupied.read_bytes(), b"keep\n")
        self.assertEqual(list(self.folder.iterdir()), [occupied])

    def test_link_scene_output_reports_other_link_errors(self) -> None:
        """A link refusal other than EEXIST names the scene and the error kind and keeps the OSError as its cause.

        os.link is mocked, so this runs without O_TMPFILE or a /proc/self/fd link on the host."""
        refusal = OSError(errno.EXDEV, "injected link error")
        with mock.patch.object(editor.os, "link", side_effect=refusal) as link, \
                self.assertRaises(editor.EditorError) as raised:
            editor._link_scene_output(7, 9, "other.i3d")
        link.assert_called_once_with("/proc/self/fd/9", "other.i3d", dst_dir_fd=7, follow_symlinks=True)
        self.assertEqual(str(raised.exception), "cannot create the scene other.i3d: OSError (EXDEV)")
        self.assertIs(raised.exception.__cause__, refusal)

    def test_every_command_has_an_error_prefix(self) -> None:
        """Each subcommand parse_args adds has an EDITOR_COMMAND_PREFIX entry, so an OS-caused refusal names it."""
        module = ast.parse(pathlib.Path(editor.__file__).read_text(encoding="utf-8"))
        parse_args = next(
            node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == "parse_args"
        )
        commands = {
            call.args[0].value
            for call in ast.walk(parse_args)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "add_parser"
        }
        self.assertEqual(commands, {"scene", "install", "start", "stop", "status"})
        self.assertEqual(set(editor.EDITOR_COMMAND_PREFIX), commands)

    def test_scene_xml_is_built_never_parsed(self) -> None:
        """editor.py touches only the ElementTree names that build the scene, so it parses no XML input."""
        module = ast.parse(pathlib.Path(editor.__file__).read_text(encoding="utf-8"))
        used = {
            node.attr
            for node in ast.walk(module)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "ET"
        }
        self.assertEqual(used, {"Element", "SubElement", "indent", "tostring"})

    @staticmethod
    def scene_binding(node: ast.AST) -> str | None:
        """Return the name introduced by a binding node."""
        match node:
            case ast.Name(id=name, ctx=ast.Store()) | ast.arg(arg=name):
                return name
            case ast.alias(name=name, asname=alias):
                return alias or name.partition(".")[0]
            case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
                return name
            case ast.ExceptHandler(name=name) | ast.MatchAs(name=name) | ast.MatchStar(name=name):
                return name
            case ast.MatchMapping(rest=name):
                return name
        if isinstance(node, getattr(ast, "type_param", ())):
            return node.name
        return None

    @staticmethod
    def scene_flag_getattr(call: ast.Call) -> bool:
        """Accept only a positional lookup of an uppercase os name with an optional literal default."""
        if call.keywords or len(call.args) not in (2, 3):
            return False
        namespace, name, *default = call.args
        return (
            isinstance(namespace, ast.Name) and namespace.id == "os"
            and isinstance(name, ast.Constant) and isinstance(name.value, str) and name.value.isupper()
            and (not default or isinstance(default[0], ast.Constant))
        )

    def scene_guard_violations(
        self, function: ast.FunctionDef | ast.AsyncFunctionDef, allowed: set[str], protected: set[str],
    ) -> list[tuple[int, str]]:
        """Find disallowed calls and bindings in the body and protected names in the parameter list."""
        parameters = (
            *(node for node in ast.iter_child_nodes(function.args) if isinstance(node, ast.arg)),
            *getattr(function, "type_params", ()),
        )
        violations = [
            (node.lineno, f"rebinding {binding}")
            for node in parameters
            if (binding := self.scene_binding(node)) in protected
        ]
        for statement in function.body:
            # ast.walk visits at most the number of AST nodes in this statement.
            for node in ast.walk(statement):
                binding = self.scene_binding(node)
                if binding in protected:
                    violations.append((node.lineno, f"rebinding {binding}"))
                if isinstance(node, ast.Call):
                    callee = ast.unparse(node.func)
                    if callee not in allowed or (callee == "getattr" and not self.scene_flag_getattr(node)):
                        violations.append((node.lineno, f"disallowed call {ast.unparse(node)}"))
        return violations

    def test_scene_io_uses_editor_os(self) -> None:
        """Check scene call spellings, flag lookups and bindings in the listed functions."""
        checked = (
            "cmd_scene", "scene_stem", "scene_skeleton", "scene_folder", "write_new", "_link_scene_output",
            "_check_scene_folder", "folder_in_place", "scene_folder_identity", "_open_scene_folder_part",
            "_close_after_error",
        )
        non_io = {
            "EditorError",  # Construct an editor refusal.
            "contextlib.suppress",  # Set up exception handling for cleanup.
            "enumerate",  # Number the fixed scene folder components.
            "len",  # Count bytes in the scene skeleton.
            "range",  # Bound the write loop by the number of bytes.
            "memoryview",  # View the unwritten bytes without copying them.
            "getattr",  # Read optional flag constants from os.
            "pinlib.error_kind",  # Format the exception type and errno.
            "stat.S_ISLNK",  # Inspect the mode bits from stat.
            "'/'.join",  # Join the folder components for diagnostics.
            "name.lower",  # Fold the input for the suffix check.
            "name.lower().endswith",  # Check for the optional .i3d suffix.
            "SCENE_STEM.fullmatch",  # Validate the scene name against the compiled pattern.
            "stem.upper",  # Fold the validated stem for the device-name check.
            "ET.Element",  # Build the root XML element in memory.
            "ET.SubElement",  # Append a scene element in memory.
            "ET.indent",  # Format the in-memory XML tree.
            "ET.tostring",  # Serialize the in-memory XML tree to text.
            "(XML_HEAD + '\\n' + body + '\\n').encode",  # Encode the XML text as scene bytes.
            "Path",  # Construct the scene's checkout-relative report path.
            "Path(*SCENE_DIR, file_name).as_posix",  # Format that report path with forward slashes.
        }
        traced = {f"os.{name}" for name, value in vars(editor.os).items() if callable(value)}
        module = ast.parse(pathlib.Path(editor.__file__).read_text(encoding="utf-8"))
        functions = {
            node.name: node for node in module.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        scope = f"Scene functions checked: {', '.join(checked)}"
        self.assertLessEqual(set(checked), functions.keys(), scope)
        allowed = traced | set(checked) | (non_io - functions.keys())
        protected = allowed | {"os", "stat", "pinlib", "contextlib", "ET", "Path"}
        bypasses = []
        for name in checked:
            bypasses.extend(
                f"{name}:{line}: {violation}"
                for line, violation in self.scene_guard_violations(functions[name], allowed, protected)
            )
        self.assertEqual(bypasses, [], scope)

    def test_scene_guard_refuses_bindings(self) -> None:
        """Check that AST bindings of protected names are reported for each supported syntax."""
        cases = (
            ("len = callback", "len"),
            ("len += 1", "len"),
            ("for os in (os,): pass", "os"),
            ("with lock as pinlib: pass", "pinlib"),
            ("(stat := callback)", "stat"),
            ("try: pass\n    except OSError as ET: pass", "ET"),
            ("import os.path", "os"),
            ("from pkg import callback as contextlib", "contextlib"),
            ("def getattr(): pass", "getattr"),
            ("async def getattr(): pass", "getattr"),
            ("class Path: pass", "Path"),
            ("match names:\n        case len: pass", "len"),
            ("match names:\n        case [*len]: pass", "len"),
            ("match names:\n        case {**len}: pass", "len"),
        )
        for statement, name in cases:
            with self.subTest(statement=statement):
                function, = ast.parse(f"def sample():\n    {statement}").body
                violations = self.scene_guard_violations(function, set(), {name})
                self.assertEqual([message for _, message in violations], [f"rebinding {name}"])
        function, = ast.parse("def sample(len, /, *os, stat=None, **Path): pass").body
        protected = {"len", "os", "stat", "Path"}
        violations = self.scene_guard_violations(function, set(), protected)
        self.assertCountEqual([message for _, message in violations], [f"rebinding {name}" for name in protected])

    def test_scene_guard_limits_getattr_to_os_flag_lookups(self) -> None:
        """Check allowed and refused getattr argument forms with the result unused."""
        accepted = ("os, 'O_TMPFILE'", "os, 'O_TMPFILE', 0")
        refused = (
            "os.path, 'getsize'", "os, 'open'", "os, flag", "os, 0", "os",
            "os, 'O_TMPFILE', default", "os, 'O_TMPFILE', 0, 0", "os, 'O_TMPFILE', default=0",
        )
        for args in (*accepted, *refused):
            with self.subTest(args=args):
                call = f"getattr({args})"
                function, = ast.parse(f"def sample():\n    {call}").body
                violations = self.scene_guard_violations(function, {"getattr"}, {"os", "getattr"})
                expected = [] if args in accepted else [(2, f"disallowed call {call}")]
                self.assertEqual(violations, expected)

    def test_symlink_at_the_scene_name_is_not_followed(self) -> None:
        """A dangling symlink at <name>.i3d is refused as existing; its target is never created."""
        self.require_unnamed_scene_output()
        self.folder.mkdir(parents=True)
        target = self.outside / "target.i3d"
        self.symlink(self.folder / "bullshift-audit.i3d", target)
        rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 1)
        self.assertIn("already exists", report["error"])
        self.assertFalse(target.exists())
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_bad_names_are_refused(self) -> None:
        """Separators, dots, spaces, non-ASCII, a leading _ or -, empty and device names exit 1, write nothing."""
        names = ("", "-x", "_x", ".x", "a b", "a/b", "../x", "..", "/tmp/x", "a\\b", "x.i3d.i3d", "x.txt",
                 "renée", "a\tb", "a\nb", "con", "NUL", "Com1", "lpt9.i3d", "aux.I3D", "COM0")
        for name in names:
            with self.subTest(name=name):
                rc, report = self.new_scene(name)
                self.assertEqual(rc, 1, report)
                self.assertFalse(self.folder.exists() and any(self.folder.iterdir()))
        self.assertEqual(list(self.outside.iterdir()), [])
        self.assertEqual([p.name for p in self.base.iterdir() if p.suffix == ".i3d"], [])

    def test_symlinked_scene_folder_is_refused(self) -> None:
        """A .cache or bullshift-scenes symlink to a folder outside the checkout is refused; nothing is made there."""
        for link in (self.root / ".cache", self.folder):
            with self.subTest(link=link.name):
                shutil.rmtree(self.root / ".cache", ignore_errors=True)
                (self.root / ".cache").unlink(missing_ok=True)
                link.parent.mkdir(parents=True, exist_ok=True)
                self.symlink(link, self.outside)
                rc, report = self.new_scene("bullshift-audit")
                self.assertEqual(rc, 1)
                self.assertIn("symlink", report["error"])
                self.assertEqual(list(self.outside.iterdir()), [])
                link.unlink()

    def test_scene_folder_swapped_after_check_is_not_followed(self) -> None:
        """A .cache symlink that stat misses fails the no-follow open and leaves the target empty."""
        self.symlink(self.root / ".cache", self.outside)
        outside_stat = os.stat(self.outside)
        real_stat = os.stat

        def stat_entry(path, *, dir_fd=None, follow_symlinks=True):
            """Report the outside folder for the dir_fd check on .cache and delegate other stat calls."""
            if path == ".cache" and dir_fd is not None and not follow_symlinks:
                return outside_stat
            return real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

        with mock.patch.object(editor.os, "stat", side_effect=stat_entry):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 1)
        self.assertIn("cannot create .cache: ", report["error"])
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_scene_stat_checks_each_component_from_its_parent(self) -> None:
        """Trace each no-follow stat path and the identity of the directory descriptor supplied with it."""
        self.require_unnamed_scene_output()
        real_stat = os.stat
        lookups = []

        def stat_entry(path, *, dir_fd=None, follow_symlinks=True):
            """Record the parent while its descriptor is still open, then perform the lookup."""
            parent = os.fstat(dir_fd) if dir_fd is not None else None
            lookups.append((path, parent, follow_symlinks))
            return real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

        with mock.patch.object(editor.os, "stat", side_effect=stat_entry):
            editor.cmd_scene("trace", self.root)
        self.assertEqual([(path, follow) for path, _, follow in lookups], [(".cache", False), ("bullshift-scenes", False)])
        # Bound: SCENE_DIR holds the two fixed components (.cache and bullshift-scenes).
        for (_, parent, _), expected in zip(lookups, (self.root, self.root / ".cache"), strict=True):
            self.assertIsNotNone(parent)
            self.assertTrue(os.path.samestat(parent, expected.stat()))

    def test_scene_folder_symlink_refusal_survives_cleanup_close_error(self) -> None:
        """A cleanup EIO leaves the symlink refusal in force and the symlink target empty."""
        self.symlink(self.root / ".cache", self.outside)
        with self.scene_io(3) as calls, self.assertRaises(editor.EditorError) as raised:
            editor.cmd_scene("bullshift-audit", self.root)
        self.assertEqual(str(raised.exception), ".cache is a symlink; the scene folder must be a plain folder")
        self.assertEqual(calls, ["open", "stat", "close"])
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_scene_folder_part_swapped_after_mkdir_is_not_followed(self) -> None:
        """bullshift-scenes replaced by a symlink between its mkdir and its open is refused; nothing is made outside."""
        real_mkdir = os.mkdir

        def swap(path, mode=0o777, *, dir_fd=None):
            """Make the part, then swap bullshift-scenes for a symlink to the outside folder."""
            real_mkdir(path, mode, dir_fd=dir_fd)
            if path == "bullshift-scenes":
                os.rmdir(self.folder)
                self.symlink(self.folder, self.outside)

        with mock.patch.object(editor.os, "mkdir", swap):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 1)
        self.assertIn("cannot create .cache/bullshift-scenes: ", report["error"])
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_scene_folder_that_is_a_file_is_refused(self) -> None:
        """A file named bullshift-scenes where the folder belongs is a refusal naming the folder, not a traceback."""
        (self.root / ".cache").mkdir()
        self.folder.write_bytes(b"not a folder\n")
        rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 1)
        self.assertIn("cannot create .cache/bullshift-scenes", report["error"])

    def test_failed_write_leaves_no_partial_scene(self) -> None:
        """ENOSPC after a short write leaves no scene and survives an output close EIO."""
        self.require_unnamed_scene_output()
        real_write = os.write
        size = len(editor.scene_skeleton("bullshift-audit.i3d"))

        def write(fd, data):
            """Write ten bytes on the full request, then raise ENOSPC on the remaining bytes."""
            if len(data) == size:
                return real_write(fd, data[:10])
            raise OSError(errno.ENOSPC, "No space left on device")

        # Bound: two output-close outcomes (clean close and EIO).
        for fail_close in (False, True):
            with self.subTest(fail_close=fail_close), self.record_output_closes(fail_close=fail_close) as closed, \
                    mock.patch.object(editor.os, "write", write):
                rc, report = self.new_scene("bullshift-audit")
                self.assertEqual(
                    (rc, report.get("error")),
                    (1, "editor.py scene: writing the scene bullshift-audit.i3d failed: OSError (ENOSPC)"),
                )
                self.assertEqual(len(closed), 1)
                self.assertEqual(list(self.folder.iterdir()), [])

    def test_zero_byte_write_refuses_to_publish(self) -> None:
        """A zero-byte write refuses with the fixed message and leaves the scene folder empty."""
        self.require_unnamed_scene_output()
        with mock.patch.object(editor.os, "write", return_value=0) as write:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report.get("error")),
                         (1, "writing the scene bullshift-audit.i3d failed: os.write returned zero bytes"))
        write.assert_called_once()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_one_byte_writes_publish_the_complete_scene(self) -> None:
        """One-byte writes still publish every byte of the scene skeleton."""
        self.require_unnamed_scene_output()
        real_write = os.write

        def write_byte(fd, data):
            """Write at most the first byte of this request."""
            return real_write(fd, data[:1])

        with mock.patch.object(editor.os, "write", side_effect=write_byte):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 0, report)
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))

    def test_one_byte_writes_use_one_call_per_byte(self) -> None:
        """A writer reporting one byte of progress uses exactly the length of the skeleton in calls."""
        self.require_unnamed_scene_output()
        data = editor.scene_skeleton("bullshift-audit.i3d")
        with mock.patch.object(editor.os, "write", return_value=1) as write:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(write.call_count, len(data))
        self.assertEqual(rc, 0, report)

    def test_exhausted_write_loop_refuses_to_publish(self) -> None:
        """When the loop runs out of iterations before the data, refuse and leave the folder empty."""
        self.require_unnamed_scene_output()
        with mock.patch.object(editor, "range", return_value=(0,), create=True), \
                mock.patch.object(editor.os, "write", return_value=1) as write:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report.get("error")),
                         (1, "writing the scene bullshift-audit.i3d failed: write loop ended with bytes remaining"))
        write.assert_called_once()
        self.assertEqual(list(self.folder.iterdir()), [])

    @contextlib.contextmanager
    def record_output_closes(self, *, fail_close=False):
        """Record regular-file closes and optionally report EIO after releasing each regular descriptor."""
        real_close = os.close
        closed = []

        def close(fd):
            """Record the output by descriptor type since the folder lookup can reuse its number."""
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                real_close(fd)
                return
            closed.append(fd)
            real_close(fd)
            if fail_close:
                raise OSError(errno.EIO, "injected output close error")

        with mock.patch.object(editor.os, "close", wraps=close):
            yield closed

    @contextlib.contextmanager
    def scene_io(self, failing_call=0, number=errno.EIO, *, fail_cleanup=False):
        """Trace editor.os calls, optionally failing one call and its immediate cleanup close."""
        calls = []

        def intercept(operation, real_call):
            """Wrap an operation, releasing descriptors before reporting close errors."""
            def call(*args, **kwargs):
                """Record the operation, inject any scheduled error and delegate successful calls."""
                calls.append(operation)
                result = real_call(*args, **kwargs) if operation == "close" else None
                if len(calls) == failing_call:
                    raise OSError(number, "injected scene I/O error")
                if operation == "close" and fail_cleanup and len(calls) == failing_call + 1:
                    calls[-1] = "cleanup close (EIO)"
                    raise OSError(errno.EIO, "injected cleanup close error")
                return result if operation == "close" else real_call(*args, **kwargs)

            return call

        def write(fd, data):
            """Limit each write to 200 bytes so the scene needs two writes."""
            return os.write(fd, data[:200])

        operations = vars(editor.os) | {"write": write}
        # Add at most one wrapper per attribute of the installed os module.
        scene_os = types.SimpleNamespace(**{
            operation: intercept(operation, value) if callable(value) else value
            for operation, value in operations.items()
        })
        with mock.patch.object(editor, "os", scene_os):
            yield calls

    SCENE_SETUP_IO_CASES = (
        ("open", "setup checkout", errno.ENFILE, "cannot open the bullshift checkout"),
        ("stat", "setup .cache", errno.EIO, "cannot create .cache"),
        ("mkdir", "setup .cache", errno.ENOSPC, "cannot create .cache"),
        ("open", "setup .cache", errno.ENODEV, "cannot create .cache"),
        ("close", "setup checkout", errno.EBADF, "cannot create .cache"),
        ("stat", "setup bullshift-scenes", errno.EIO, "cannot create .cache/bullshift-scenes"),
        ("mkdir", "setup bullshift-scenes", errno.EDQUOT, "cannot create .cache/bullshift-scenes"),
        ("open", "setup bullshift-scenes", errno.EREMOTE, "cannot create .cache/bullshift-scenes"),
        ("close", "setup .cache", errno.ESTALE, "cannot create .cache/bullshift-scenes"),
    )
    SCENE_WRITE_IO_CASES = (
        ("open", "unnamed output", errno.EFBIG, "cannot create the scene bullshift-audit.i3d"),
        ("write", "unnamed output first part", errno.ECOMM, "writing the scene bullshift-audit.i3d failed"),
        ("write", "unnamed output remainder", errno.ENOSPC, "writing the scene bullshift-audit.i3d failed"),
        ("fstat", "before: held folder", errno.EOVERFLOW, editor.UNCHECKED_BEFORE),
        ("open", "before: lookup checkout", errno.ENOMEM, editor.UNCHECKED_BEFORE),
        ("open", "before: lookup .cache", errno.EMFILE, editor.UNCHECKED_BEFORE),
        ("close", "before: lookup checkout", errno.EBUSY, editor.UNCHECKED_BEFORE),
        ("open", "before: lookup bullshift-scenes", errno.ENXIO, editor.UNCHECKED_BEFORE),
        ("close", "before: lookup .cache", errno.ERANGE, editor.UNCHECKED_BEFORE),
        ("fstat", "before: lookup bullshift-scenes", errno.EPROTO, editor.UNCHECKED_BEFORE),
        ("close", "before: lookup bullshift-scenes", errno.EILSEQ, editor.UNCHECKED_BEFORE),
        ("link", "unnamed output", errno.EXDEV, "cannot create the scene bullshift-audit.i3d"),
        ("close", "linked output", errno.ENOLCK, editor.CLOSE_AFTER_LINK),
        ("fstat", "after: held folder", errno.EFAULT, editor.UNCHECKED_AFTER),
        ("open", "after: lookup checkout", errno.ENOMSG, editor.UNCHECKED_AFTER),
        ("open", "after: lookup .cache", errno.EBADMSG, editor.UNCHECKED_AFTER),
        ("close", "after: lookup checkout", errno.EMLINK, editor.UNCHECKED_AFTER),
        ("open", "after: lookup bullshift-scenes", errno.ETXTBSY, editor.UNCHECKED_AFTER),
        ("close", "after: lookup .cache", errno.EDEADLK, editor.UNCHECKED_AFTER),
        ("fstat", "after: lookup bullshift-scenes", errno.ENODATA, editor.UNCHECKED_AFTER),
        ("close", "after: lookup bullshift-scenes", errno.ECANCELED, editor.UNCHECKED_AFTER),
        ("close", "held folder", errno.ENOSYS, None),
    )

    def assert_scene_io_cases(
        self, cases: tuple, *, start_ordinal: int, link_call: int, total_calls: int,
    ) -> None:
        """Inject each case's error and any interior cleanup-close EIO; check the refusal and scene entries."""
        # Bound: cases is a fixed tuple of traced scene I/O steps.
        for ordinal, (operation, target, number, message) in enumerate(cases, start_ordinal):
            cleanup_modes = (False, True) if 1 < ordinal < total_calls else (False,)
            # Bound: at most two cleanup modes (False and True).
            for fail_cleanup in cleanup_modes:
                with self.subTest(operation=operation, target=target, fail_cleanup=fail_cleanup):
                    self.assert_scene_io_failure(ordinal, number, message, fail_cleanup, ordinal > link_call)

    def test_scene_setup_io_failures_keep_the_first_error(self) -> None:
        """Each scene_folder setup error keeps its first refusal, survives cleanup-close EIO and writes nothing."""
        total = len(self.SCENE_SETUP_IO_CASES) + len(self.SCENE_WRITE_IO_CASES)
        self.assert_scene_io_cases(
            self.SCENE_SETUP_IO_CASES, start_ordinal=1, link_call=total + 1, total_calls=total,
        )

    def test_scene_io_failures_keep_the_first_error(self) -> None:
        """Trace cmd_scene's editor.os calls and skeleton bytes, then check post-setup I/O and cleanup-close errors.

        Pre-link failures publish nothing; post-link failures and a held-folder close error keep the linked scene.
        """
        self.require_unnamed_scene_output()
        all_cases = (*self.SCENE_SETUP_IO_CASES, *self.SCENE_WRITE_IO_CASES)
        with self.scene_io() as calls:
            editor.cmd_scene("trace", self.root)
        self.assertEqual(tuple(calls), tuple(row[0] for row in all_cases))
        self.assertEqual((self.folder / "trace.i3d").read_bytes(), editor.scene_skeleton("trace.i3d"))
        self.assert_scene_io_cases(
            self.SCENE_WRITE_IO_CASES,
            start_ordinal=len(self.SCENE_SETUP_IO_CASES) + 1,
            link_call=calls.index("link") + 1,
            total_calls=len(all_cases),
        )

    def assert_scene_io_failure(self, ordinal, number, message, fail_cleanup, linked) -> None:
        """Inject the selected failure in a fresh checkout and check the result, cleanup and scene entries."""
        root = self.root / f"{ordinal}-{fail_cleanup}"
        root.mkdir()
        with self.scene_io(ordinal, number, fail_cleanup=fail_cleanup) as calls:
            if message is None:
                result = editor.cmd_scene("bullshift-audit", root)
                self.assertEqual(result["scene"], ".cache/bullshift-scenes/bullshift-audit.i3d")
            else:
                with self.assertRaises(editor.EditorError) as raised:
                    editor.cmd_scene("bullshift-audit", root)
                self.assertEqual(str(raised.exception), f"{message}: OSError ({errno.errorcode[number]})")
        self.assertGreaterEqual(len(calls), ordinal)
        if fail_cleanup:
            self.assertEqual(calls[ordinal:ordinal + 1], ["cleanup close (EIO)"])
        folder = root / ".cache" / "bullshift-scenes"
        entries = os.listdir(folder) if folder.exists() else []
        self.assertCountEqual(entries, ["bullshift-audit.i3d"] if linked else [])

    def test_successful_link_closes_output_once(self) -> None:
        """A successful link closes its output descriptor once and leaves the skeleton."""
        self.require_unnamed_scene_output()
        with self.record_output_closes() as closed:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 0, report)
        self.assertEqual(len(closed), 1)
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))

    def test_output_close_error_after_link_keeps_scene(self) -> None:
        """EIO closing the linked output is reported once and the skeleton stays in place."""
        self.require_unnamed_scene_output()
        with self.record_output_closes(fail_close=True) as closed:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report.get("error")), (1, f"{editor.CLOSE_AFTER_LINK}: OSError (EIO)"))
        self.assertEqual(len(closed), 1)
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))

    def test_read_only_folder_close_error_keeps_success(self) -> None:
        """An EIO closing cmd_scene's read-only folder descriptor leaves the successful result intact."""
        self.require_unnamed_scene_output()
        folder_fd = editor.scene_folder(self.root)
        real_close = os.close

        def close(fd):
            """Release each descriptor, reporting EIO only for the folder held by cmd_scene."""
            real_close(fd)
            if fd == folder_fd:
                raise OSError(errno.EIO, "injected folder close error")

        with mock.patch.object(editor, "scene_folder", return_value=folder_fd), \
                mock.patch.object(editor.os, "close", wraps=close) as close_calls:
            result = editor.cmd_scene("bullshift-audit", self.root)
        self.assertEqual(close_calls.call_args_list.count(mock.call(folder_fd)), 1)
        self.assertEqual(result["scene"], ".cache/bullshift-scenes/bullshift-audit.i3d")
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))

    def require_unnamed_scene_output(self) -> None:
        """Skip when O_TMPFILE is absent or unnamed open or /proc/self/fd link is unsupported.

        Probe in a temporary folder under self.root and remove it so .cache stays absent. Skip on
        EOPNOTSUPP, EISDIR or EINVAL from os.open and on EOPNOTSUPP, EXDEV, ENOENT (absent /proc) or
        EPERM from os.link through /proc/self/fd; re-raise any other error.
        """
        if not hasattr(os, "O_TMPFILE"):
            self.skipTest("os does not provide O_TMPFILE")
        probe_dir, probe_file = ".bullshift-scene-probe", "probe.i3d"
        with contextlib.ExitStack() as cleanup:
            root_fd = os.open(self.root, editor.DIR_OPEN)
            cleanup.callback(os.close, root_fd)
            os.mkdir(probe_dir, 0o700, dir_fd=root_fd)
            cleanup.callback(os.rmdir, probe_dir, dir_fd=root_fd)
            probe_fd = os.open(probe_dir, editor.DIR_OPEN | editor.NOFOLLOW, dir_fd=root_fd)
            cleanup.callback(os.close, probe_fd)
            try:
                fd = os.open(".", os.O_TMPFILE | os.O_WRONLY, 0o644, dir_fd=probe_fd)
            except OSError as exc:
                if exc.errno in (errno.EOPNOTSUPP, errno.EISDIR, errno.EINVAL):
                    self.skipTest(f"fixture checkout does not support O_TMPFILE: {editor.pinlib.error_kind(exc)}")
                raise
            cleanup.callback(os.close, fd)
            try:
                os.link(f"/proc/self/fd/{fd}", probe_file, dst_dir_fd=probe_fd, follow_symlinks=True)
            except OSError as exc:
                if exc.errno in (errno.EOPNOTSUPP, errno.EXDEV, errno.ENOENT, errno.EPERM):
                    self.skipTest(f"fixture checkout cannot link O_TMPFILE: {editor.pinlib.error_kind(exc)}")
                raise
            cleanup.callback(os.unlink, probe_file, dir_fd=probe_fd)

    def test_unnamed_scene_probe_skips_when_link_is_unsupported(self) -> None:
        """require_unnamed_scene_output skips on link EOPNOTSUPP, EXDEV, ENOENT or EPERM, re-raises other link
        errors, and removes its temporary probe folder without creating .cache."""
        # Bound: four missing-feature link errnos.
        for number in (errno.EOPNOTSUPP, errno.EXDEV, errno.ENOENT, errno.EPERM):
            with self.subTest(number=number), \
                    mock.patch.object(os, "link", side_effect=OSError(number, "injected link unsupported")) as link:
                with self.assertRaises(unittest.SkipTest) as skipped:
                    self.require_unnamed_scene_output()
                if "cannot link" not in str(skipped.exception):
                    self.skipTest(str(skipped.exception))
                link.assert_called_once()
                self.assertFalse((self.root / ".cache").exists())
                self.assertEqual([p.name for p in self.root.iterdir()], ["tools"])
        with mock.patch.object(os, "link", side_effect=OSError(errno.ENOSPC, "injected link failure")), \
                self.assertRaises(OSError) as raised:
            self.require_unnamed_scene_output()
        self.assertEqual(raised.exception.errno, errno.ENOSPC)
        self.assertFalse((self.root / ".cache").exists())
        self.assertEqual([p.name for p in self.root.iterdir()], ["tools"])

    def assert_interrupted_write_leaves_folder_empty(self) -> None:
        """Assert the interrupted write propagates, leaves the folder empty and allows a retry to create the scene."""
        real_write = os.write

        def interrupt(fd, data):
            """Write ten bytes, then raise KeyboardInterrupt."""
            real_write(fd, data[:10])
            raise KeyboardInterrupt

        with mock.patch.object(editor.os, "write", interrupt), self.assertRaises(KeyboardInterrupt):
            self.new_scene("bullshift-audit")
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.new_scene("bullshift-audit")[0], 0)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["bullshift-audit.i3d"])

    def test_interrupted_unnamed_write_leaves_no_scene_and_never_unlinks(self) -> None:
        """An interrupted unnamed write propagates, leaves an empty folder and permits a retry without unlinking."""
        self.require_unnamed_scene_output()
        with mock.patch.object(editor.os, "unlink", wraps=os.unlink) as unlink:
            self.assert_interrupted_write_leaves_folder_empty()
        unlink.assert_not_called()

    def test_unnamed_scene_appears_only_at_the_link(self) -> None:
        """The first check sees an empty folder, the final check sees only the scene, and nothing is unlinked.

        The command succeeds and the scene contains the skeleton bytes.
        """
        self.require_unnamed_scene_output()
        real_check = editor.folder_in_place
        contents = []

        def check(folder_fd, root):
            """Record the folder entries at each check and run the real check."""
            contents.append(sorted(os.listdir(self.folder)))
            return real_check(folder_fd, root)

        with mock.patch.object(editor, "folder_in_place", check), mock.patch.object(editor.os, "unlink") as unlink:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 0, report)
        self.assertEqual(contents, [[], ["bullshift-audit.i3d"]])
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))
        unlink.assert_not_called()

    def test_unnamed_open_refuses_with_the_kind_for_each_errno(self) -> None:
        """Unsupported flags and other open failures have distinct messages and leave the folder empty."""
        if not hasattr(os, "O_TMPFILE"):
            self.skipTest("os does not provide O_TMPFILE to inject an open error against")
        real_open = os.open
        unsupported_kind = f"OSError ({errno.errorcode[errno.EOPNOTSUPP]})"
        for number, expected in (
            (errno.EOPNOTSUPP, f"{editor.NO_TMPFILE}: {unsupported_kind}"),
            (errno.EISDIR, f"{editor.NO_TMPFILE}: OSError (EISDIR)"),
            (errno.EINVAL, f"{editor.NO_TMPFILE}: OSError (EINVAL)"),
            (errno.EACCES, "editor.py scene: cannot create the scene bullshift-audit.i3d: OSError (EACCES)"),
            (errno.EMFILE, "editor.py scene: cannot create the scene bullshift-audit.i3d: OSError (EMFILE)"),
        ):
            with self.subTest(number=number):
                def open_file(path, flags, mode=0o777, *, dir_fd=None):
                    """Fail only the unnamed open with the injected base OSError and errno."""
                    if path == "." and flags & os.O_TMPFILE == os.O_TMPFILE:
                        error = OSError("injected unnamed open error")
                        error.errno = number
                        raise error
                    return real_open(path, flags, mode, dir_fd=dir_fd)

                with mock.patch.object(editor.os, "open", side_effect=open_file):
                    rc, report = self.new_scene("bullshift-audit")
                self.assertEqual((rc, report.get("error")), (1, expected))
                self.assertEqual(list(self.folder.iterdir()), [])

    def test_missing_tmpfile_flag_refuses_without_creating_a_scene(self) -> None:
        """Missing O_TMPFILE reports the missing flag and leaves an empty scene folder."""
        scene_os = types.SimpleNamespace(**vars(os))
        if hasattr(scene_os, "O_TMPFILE"):
            del scene_os.O_TMPFILE
        with mock.patch.object(editor, "os", scene_os):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report.get("error")), (1, f"{editor.NO_TMPFILE}: O_TMPFILE missing"))
        self.assertEqual(list(self.folder.iterdir()), [])

    def move_during_link(self, after=None, *, moved=None):
        """Return a link stand-in and rename destination, which defaults to outside/moved.

        The stand-in renames the scene folder, runs the optional callback, then calls the real link.
        """
        real_link = os.link
        if moved is None:
            moved = self.outside / "moved"

        def link(src, dst, **kwargs):
            """Rename bullshift-scenes, run the optional callback and link the scene."""
            os.rename(self.folder, moved)
            if after is not None:
                after()
            real_link(src, dst, **kwargs)

        return link, moved

    def assert_move_refused(self, link, error: str) -> None:
        """Run scene --new bullshift-audit with ``link`` standing in for os.link and check the moved-folder refusal:
        rc 1 and ``error``."""
        with mock.patch.object(editor.os, "link", link):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report["error"]), (1, error))

    def move_after_scene_folder(self):
        """Return a scene_folder stand-in that opens the folder as editor.py does, then renames it to
        outside/moved before write_new runs, and the moved folder's path with it."""
        real_scene_folder = editor.scene_folder
        moved = self.outside / "moved"

        def scene_folder(root):
            """Open .cache/bullshift-scenes, then move it out of the checkout."""
            fd = real_scene_folder(root)
            os.rename(self.folder, moved)
            return fd

        return scene_folder, moved

    def test_scene_folder_moved_at_the_link_keeps_the_scene_there(self) -> None:
        """Renaming bullshift-scenes at the link gives MOVED_AFTER_LINK for either destination.

        The opened folder still holds the scene skeleton, including when renamed within the checkout.
        """
        self.require_unnamed_scene_output()
        # Bound: two rename destinations (outside and inside the checkout).
        for destination in (self.outside / "moved", self.folder.with_name("bullshift-scenes-renamed")):
            with self.subTest(destination=destination):
                link, moved = self.move_during_link(moved=destination)
                self.assert_move_refused(link, self.MOVED_AFTER_LINK_MESSAGE)
                self.assertEqual(os.listdir(moved), ["bullshift-audit.i3d"])
                self.assertEqual((moved / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))
                self.assertFalse(self.folder.exists())

    def test_scene_folder_replaced_during_write_is_refused(self) -> None:
        """bullshift-scenes renamed out and a new empty folder made in its place right before the link is refused
        with MOVED_AFTER_LINK; the new folder stays empty and the moved folder holds only the scene."""
        self.require_unnamed_scene_output()
        link, moved = self.move_during_link(after=self.folder.mkdir)
        self.assert_move_refused(link, self.MOVED_AFTER_LINK_MESSAGE)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(sorted(p.name for p in moved.iterdir()), ["bullshift-audit.i3d"])

    def test_moved_folder_keeps_a_scene_it_did_not_write(self) -> None:
        """The lookup mismatch gives MOVED_AFTER_LINK and leaves the replacement scene untouched."""
        self.require_unnamed_scene_output()
        link, moved = self.move_during_link()
        real_check = editor.folder_in_place

        def check(folder_fd, root):
            """Replace the linked scene at the final folder check, then check the folder."""
            if moved.exists():
                replacement = self.outside / "replacement"
                replacement.write_bytes(b"theirs")
                os.replace(replacement, moved / "bullshift-audit.i3d")
            return real_check(folder_fd, root)

        with mock.patch.object(editor, "folder_in_place", check):
            self.assert_move_refused(link, self.MOVED_AFTER_LINK_MESSAGE)
        self.assertEqual((moved / "bullshift-audit.i3d").read_bytes(), b"theirs")
        self.assertEqual(sorted(p.name for p in moved.iterdir()), ["bullshift-audit.i3d"])

    def test_unnamed_scene_in_moved_folder_before_link_leaves_no_file(self) -> None:
        """A move before the link gives MOVED_FOLDER, closes the output once and leaves an empty folder."""
        self.require_unnamed_scene_output()
        scene_folder, moved = self.move_after_scene_folder()
        with self.record_output_closes() as closed, mock.patch.object(editor, "scene_folder", scene_folder), \
                mock.patch.object(editor.os, "unlink") as unlink:
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual((rc, report.get("error")), (1, self.MOVED_FOLDER_MESSAGE))
        self.assertEqual(list(moved.iterdir()), [])
        self.assertEqual(len(closed), 1)
        unlink.assert_not_called()

    def test_moved_folder_refusal_for_unnamed_scene_never_unlinks(self) -> None:
        """A move at the unnamed link gives MOVED_AFTER_LINK, keeps the linked skeleton and calls no unlink."""
        self.require_unnamed_scene_output()
        link, moved = self.move_during_link()
        with mock.patch.object(editor.os, "unlink") as unlink:
            self.assert_move_refused(link, self.MOVED_AFTER_LINK_MESSAGE)
        self.assertEqual((moved / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))
        unlink.assert_not_called()

    def test_folder_lookup_emfile_refusals_report_when_the_link_happened(self) -> None:
        """EMFILE gives UNCHECKED_BEFORE with no scene, or UNCHECKED_AFTER with the linked skeleton in place."""
        self.require_unnamed_scene_output()
        self.folder.mkdir(parents=True)
        identity = editor.scene_folder_identity(self.root)
        error = OSError(errno.EMFILE, "too many open files")
        # Bound: two lookup-failure phases (before and after linking).
        for stem, results, expected in (
            ("before", (error,), editor.UNCHECKED_BEFORE),
            ("after", (identity, error), editor.UNCHECKED_AFTER),
        ):
            with self.subTest(stem=stem), mock.patch.object(editor, "scene_folder_identity", side_effect=results):
                rc, report = self.new_scene(stem)
                self.assertEqual((rc, report.get("error")), (1, f"{expected}: OSError (EMFILE)"))
        self.assertEqual(sorted(os.listdir(self.folder)), ["after.i3d"])
        self.assertEqual((self.folder / "after.i3d").read_bytes(), editor.scene_skeleton("after.i3d"))

    def test_write_new_folder_fstat_errors_report_when_the_link_happened(self) -> None:
        """EIO on the held folder descriptor leaves no scene before the link and keeps it afterwards."""
        self.require_unnamed_scene_output()
        self.assert_write_new_fstat_errors(lookup=False)

    def test_write_new_lookup_fstat_errors_report_when_the_link_happened(self) -> None:
        """EIO on the lookup descriptor gives UNCHECKED_BEFORE without a scene and UNCHECKED_AFTER with one."""
        self.require_unnamed_scene_output()
        self.assert_write_new_fstat_errors(lookup=True)

    def assert_write_new_fstat_errors(self, *, lookup: bool) -> None:
        """Fail fstat on the selected descriptor before and after the link and check the message and scene."""
        fd = editor.scene_folder(self.root)
        self.addCleanup(os.close, fd)
        real_fstat = os.fstat
        for phase, stem, expected in (
            (1, "before", editor.UNCHECKED_BEFORE),
            (2, "after", editor.UNCHECKED_AFTER),
        ):
            checks = 0

            def fstat(descriptor):
                """Inject EIO for the selected descriptor and phase, delegating the other calls."""
                nonlocal checks
                is_lookup = descriptor != fd
                if is_lookup == lookup:
                    checks += 1
                    if checks == phase:
                        raise OSError(errno.EIO, "injected folder fstat error")
                return real_fstat(descriptor)

            name = f"{stem}.i3d"
            with self.subTest(phase=phase), mock.patch.object(editor.os, "fstat", side_effect=fstat):
                with self.assertRaises(editor.EditorError) as raised:
                    editor.write_new(fd, self.root, name, editor.scene_skeleton(name))
                self.assertEqual(str(raised.exception), f"{expected}: OSError (EIO)")
                self.assertEqual(sorted(os.listdir(self.folder)), [] if phase == 1 else [name])
        self.assertEqual((self.folder / "after.i3d").read_bytes(), editor.scene_skeleton("after.i3d"))

    def test_scene_folder_identity_distinguishes_open_errors(self) -> None:
        """Opening the checkout or scene folder maps ENOENT, ENOTDIR, ELOOP and EMLINK to None, and raises EMFILE."""
        self.folder.mkdir(parents=True)
        real_open = os.open
        for failing_path in (self.root, "bullshift-scenes"):
            for number in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EMLINK, errno.EMFILE):
                with self.subTest(path=failing_path, number=number):

                    def open_file(path, flags, mode=0o777, *, dir_fd=None):
                        """Fail the selected path's open with the injected errno and delegate other opens."""
                        if path == failing_path:
                            raise OSError(number, "injected folder open error")
                        return real_open(path, flags, mode, dir_fd=dir_fd)

                    with mock.patch.object(editor.os, "open", side_effect=open_file):
                        if number == errno.EMFILE:
                            with self.assertRaises(OSError) as raised:
                                editor.scene_folder_identity(self.root)
                            self.assertEqual(raised.exception.errno, errno.EMFILE)
                        else:
                            self.assertIsNone(editor.scene_folder_identity(self.root))

    @staticmethod
    def _fail_close_for(target_stat):
        """Return an os.close stand-in that closes each descriptor and raises EIO when its fstat matches target_stat."""
        real_close = os.close

        def close_fd(descriptor):
            """Release descriptor and raise EIO when its fstat matches target_stat."""
            matched = os.path.samestat(os.fstat(descriptor), target_stat)
            real_close(descriptor)
            if matched:
                raise OSError(errno.EIO, "injected lookup close error")

        return close_fd

    def _held_folder_moved_away(self) -> int:
        """Open the scene folder, close it on cleanup, move it outside the checkout and return its descriptor."""
        fd = editor.scene_folder(self.root)
        self.addCleanup(os.close, fd)
        os.rename(self.folder, self.outside / "moved")
        return fd

    def _cache_close_error(self) -> contextlib.AbstractContextManager:
        """Patch editor.os.close to raise EIO after closing the checkout's .cache descriptor."""
        return mock.patch.object(editor.os, "close", side_effect=self._fail_close_for((self.root / ".cache").stat()))

    def test_scene_folder_identity_missing_part_propagates_close_error(self) -> None:
        """EIO closing the held parent descriptor after a missing .cache or bullshift-scenes lookup part propagates."""
        with mock.patch.object(editor.os, "close", side_effect=self._fail_close_for(self.root.stat())), \
                self.assertRaises(OSError) as direct:
            editor.scene_folder_identity(self.root)
        self.assertEqual(direct.exception.errno, errno.EIO)

        self._held_folder_moved_away()
        with self._cache_close_error(), self.assertRaises(OSError) as nested:
            editor.scene_folder_identity(self.root)
        self.assertEqual(nested.exception.errno, errno.EIO)

    def test_write_new_missing_part_close_error_gives_unchecked_before(self) -> None:
        """EIO closing .cache after a missing bullshift-scenes lookup in write_new raises UNCHECKED_BEFORE, writing none."""
        self.require_unnamed_scene_output()
        fd = self._held_folder_moved_away()
        with self._cache_close_error(), self.assertRaises(editor.EditorError) as wrapped:
            editor.write_new(fd, self.root, "bullshift-audit.i3d", b"new scene")
        self.assertEqual(str(wrapped.exception), f"{editor.UNCHECKED_BEFORE}: OSError (EIO)")
        self.assertEqual(os.listdir(self.outside / "moved"), [])

    def test_folder_in_place_boundaries(self) -> None:
        """folder_in_place is True for the folder scene_folder opened, False once it is renamed away, and still
        False when a new empty folder takes its path. A closed descriptor raises EBADF."""
        fd = editor.scene_folder(self.root)
        try:
            self.assertTrue(editor.folder_in_place(fd, self.root))
            os.rename(self.folder, self.outside / "moved")
            self.assertFalse(editor.folder_in_place(fd, self.root))
            self.folder.mkdir()
            self.assertFalse(editor.folder_in_place(fd, self.root))
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
        with self.assertRaises(OSError) as raised:
            editor.folder_in_place(fd, self.root)
        self.assertEqual(raised.exception.errno, errno.EBADF)

    def test_scene_folder_identity_creates_nothing(self) -> None:
        """scene_folder_identity on a fresh checkout returns None and makes no .cache folder."""
        self.assertIsNone(editor.scene_folder_identity(self.root))
        self.assertFalse((self.root / ".cache").exists())

    def test_scene_folder_identity_after_scene_write(self) -> None:
        """After scene --new writes a scene, scene_folder_identity returns (st_dev, st_ino); a symlink gives None."""
        self.require_unnamed_scene_output()
        self.assertEqual(self.new_scene("bullshift-audit")[0], 0)
        info = self.folder.stat()
        self.assertEqual(editor.scene_folder_identity(self.root), (info.st_dev, info.st_ino))
        os.rename(self.folder, self.outside / "real")
        self.symlink(self.folder, self.outside / "real")
        self.assertIsNone(editor.scene_folder_identity(self.root))

    def test_scene_needs_dir_fd_calls(self) -> None:
        """Refuse before setup without dir_fd or follow_symlinks stat support; create the scene without dir_fd lstat."""
        refusals = (
            ("empty_dir_fd", "supports_dir_fd", set()),
            ("no_dir_fd_stat", "supports_dir_fd", os.supports_dir_fd - {os.stat}),
            ("no_nofollow_stat", "supports_follow_symlinks", os.supports_follow_symlinks - {os.stat}),
        )
        # Bound: three missing-support refusal cases.
        for label, attr, supported in refusals:
            with self.subTest(case=label), self.scene_io() as calls, mock.patch.object(editor.os, attr, supported):
                rc, report = self.new_scene(label)
                self.assertEqual(rc, 1)
                self.assertIn("scene --new needs dir_fd file calls", report["error"])
                self.assertEqual(calls, [])
                self.assertFalse((self.root / ".cache").exists())
        self.require_unnamed_scene_output()
        with mock.patch.object(editor.os, "supports_dir_fd", os.supports_dir_fd - {os.lstat}):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(rc, 0, report)
        self.assertEqual((self.folder / "bullshift-audit.i3d").read_bytes(), editor.scene_skeleton("bullshift-audit.i3d"))

    def test_scene_needs_dir_fd_link(self) -> None:
        """Refuse the command without calling scene I/O when only link support is missing."""
        supported = editor.os.supports_dir_fd - {editor.os.link}
        with self.scene_io() as calls, mock.patch.object(editor.os, "supports_dir_fd", supported):
            rc, report = self.new_scene("bullshift-audit")
        self.assertEqual(
            (rc, report), (1, {"ok": False, "error": "scene --new needs dir_fd file calls, which this platform lacks"}),
        )
        self.assertEqual(calls, [])
        self.assertFalse((self.root / ".cache").exists())

    def test_overlong_scene_name_is_refused(self) -> None:
        """A 65-character scene name is refused by the name check before any folder exists: exit 1, its message.

        Runs without O_TMPFILE: a name check that let 65 characters through would reach the folder step and
        fail on its message or on the .cache folder it creates."""
        rc, report = self.new_scene("d" * 65)
        self.assertEqual((rc, report.get("error")), (1, NAME_RULE))
        self.assertFalse((self.root / ".cache").exists())

    def test_name_length_boundaries(self) -> None:
        """1- and 64-character names (with or without .i3d) and device-like longer names exit 0 and write scenes."""
        self.require_unnamed_scene_output()
        # Bound: seven accepted boundary and device-like scene names.
        for name in ("a", "b" * 64, "c" * 64 + ".i3d", "COM10", "console", "nul_x", "9"):
            with self.subTest(name=name):
                stem = name[:-4] if name.lower().endswith(".i3d") else name
                self.assertEqual(self.new_scene(name)[0], 0)
                self.assertTrue((self.folder / f"{stem}.i3d").is_file())

    def test_scene_file_mode(self) -> None:
        """The scene is created 0644 under the process umask."""
        if os.name != "posix":
            self.skipTest("POSIX file modes only")
        self.require_unnamed_scene_output()
        umask = os.umask(0)
        os.umask(umask)
        self.assertEqual(self.new_scene("bullshift-audit")[0], 0)
        self.assertEqual(stat.S_IMODE((self.folder / "bullshift-audit.i3d").stat().st_mode), 0o644 & ~umask)

    def test_scene_needs_its_name(self) -> None:
        """scene without --new is a usage error, exit 2."""
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            editor.parse_args(["scene"])
        self.assertEqual(caught.exception.code, 2)


def _swap_member(items: set | frozenset, old, new):
    """Return a copy of items with old replaced by new when old is present, or items unchanged otherwise."""
    if old not in items:
        return items
    return type(items)((items - {old}) | {new})


@contextlib.contextmanager
def _simulate_missing_o_tmpfile():
    """Remove os.O_TMPFILE for one simulation run (S1) and restore the original attribute state afterwards."""
    had_tmpfile = hasattr(os, "O_TMPFILE")
    real_tmpfile = getattr(os, "O_TMPFILE", None)
    if had_tmpfile:
        delattr(os, "O_TMPFILE")
    try:
        yield
    finally:
        if had_tmpfile:
            setattr(os, "O_TMPFILE", real_tmpfile)
        elif hasattr(os, "O_TMPFILE"):
            delattr(os, "O_TMPFILE")


@contextlib.contextmanager
def _simulate_tmpfile_open_refused():
    """Patch os.open and fd-support sets for one run (S2) so flags containing O_TMPFILE raise OSError(EOPNOTSUPP)."""
    real_open = os.open
    tmpfile_flag = getattr(os, "O_TMPFILE", 0)

    def open_refusing_tmpfile(path, flags, mode=0o777, *, dir_fd=None):
        """Raise OSError(EOPNOTSUPP) when all O_TMPFILE bits are set in flags; delegate all other opens."""
        if tmpfile_flag and (flags & tmpfile_flag) == tmpfile_flag:
            raise OSError(errno.EOPNOTSUPP, "simulated O_TMPFILE open EOPNOTSUPP")
        return real_open(path, flags, mode, dir_fd=dir_fd)

    supports_dir = _swap_member(os.supports_dir_fd, real_open, open_refusing_tmpfile)
    scene_fd = _swap_member(editor.SCENE_FD_CALLS, real_open, open_refusing_tmpfile)
    with mock.patch.object(os, "open", open_refusing_tmpfile), \
            mock.patch.object(os, "supports_dir_fd", supports_dir), \
            mock.patch.object(editor, "SCENE_FD_CALLS", scene_fd):
        yield


SIMULATED_LINK_ERROR = "simulated /proc/self/fd link EOPNOTSUPP"


@contextlib.contextmanager
def _simulate_proc_fd_link_refused():
    """Patch os.link and fd-support sets for one run (S3) so /proc/self/fd sources raise OSError(EOPNOTSUPP)."""
    real_link = os.link

    def link_refusing_proc_fd(src, dst, *, src_dir_fd=None, dst_dir_fd=None, follow_symlinks=True):
        """Raise OSError(EOPNOTSUPP) when src is /proc/self/fd or under it; delegate all other links."""
        source = os.fsdecode(os.fspath(src))
        if source == "/proc/self/fd" or source.startswith("/proc/self/fd/"):
            raise OSError(errno.EOPNOTSUPP, SIMULATED_LINK_ERROR)
        return real_link(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=follow_symlinks)

    supports_dir = _swap_member(os.supports_dir_fd, real_link, link_refusing_proc_fd)
    supports_follow = _swap_member(os.supports_follow_symlinks, real_link, link_refusing_proc_fd)
    scene_fd = _swap_member(editor.SCENE_FD_CALLS, real_link, link_refusing_proc_fd)
    with mock.patch.object(os, "link", link_refusing_proc_fd), \
            mock.patch.object(os, "supports_dir_fd", supports_dir), \
            mock.patch.object(os, "supports_follow_symlinks", supports_follow), \
            mock.patch.object(editor, "SCENE_FD_CALLS", scene_fd):
        yield


def _build_simulation_probe_cases() -> tuple[tuple[str, str, type[unittest.TestCase]], ...]:
    """Build three synthetic TestCase classes that fail in S1, fail in S2, or error in S3 respectively."""
    class FlagGapCase(unittest.TestCase):
        """Synthetic case failing when os.O_TMPFILE is absent."""

        def test_flag_gap(self) -> None:
            """Fail when os has no O_TMPFILE attribute."""
            self.assertTrue(hasattr(os, "O_TMPFILE"))

    class OpenGapCase(unittest.TestCase):
        """Synthetic case failing only when os.open refuses O_TMPFILE with EOPNOTSUPP."""

        def test_open_gap(self) -> None:
            """Skip without O_TMPFILE; fail when os.open with O_TMPFILE raises EOPNOTSUPP."""
            if not hasattr(os, "O_TMPFILE"):
                self.skipTest("no O_TMPFILE")
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    fd = os.open(os.path.join(tmp, "absent"), os.O_TMPFILE | os.O_WRONLY, 0o600)
                except FileNotFoundError:
                    return
                except OSError as exc:
                    if exc.errno == errno.EOPNOTSUPP:
                        self.fail("O_TMPFILE open refused with EOPNOTSUPP")
                    raise
                os.close(fd)

    class LinkGapCase(unittest.TestCase):
        """Synthetic case raising an uncaught OSError only when /proc/self/fd linking is refused."""

        def test_link_gap(self) -> None:
            """Skip under S1 and S2; let os.link from /proc/self/fd raise OSError under S3."""
            if not hasattr(os, "O_TMPFILE"):
                self.skipTest("no O_TMPFILE")
            with tempfile.TemporaryDirectory() as tmp:
                absent = os.path.join(tmp, "absent")
                try:
                    fd = os.open(absent, os.O_TMPFILE | os.O_WRONLY, 0o600)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    if exc.errno == errno.EOPNOTSUPP:
                        self.skipTest("O_TMPFILE open refused")
                    raise
                else:
                    os.close(fd)
                os.link("/proc/self/fd/0", absent)

    return (
        ("S1", "FAIL", FlagGapCase),
        ("S2", "FAIL", OpenGapCase),
        ("S3", "ERROR", LinkGapCase),
    )


class UnnamedSceneOutputGuard(unittest.TestCase):
    """Behaviour guard for NewScene across simulated missing O_TMPFILE and /proc/self/fd link support.

    Runs a loaded TestCase suite three times: S1 (os has no O_TMPFILE attribute), S2 (os.open with
    O_TMPFILE in its flags raises OSError EOPNOTSUPP) and S3 (os.link from a /proc/self/fd path raises
    OSError EOPNOTSUPP). A failure or an error in any run fails the guard and names each failing or
    erroring test; synthetic cases verify S1/S2 failures and S3 errors are caught.
    """

    SIMULATIONS = (
        ("S1 (no os.O_TMPFILE)", _simulate_missing_o_tmpfile),
        ("S2 (O_TMPFILE open EOPNOTSUPP)", _simulate_tmpfile_open_refused),
        ("S3 (/proc/self/fd link EOPNOTSUPP)", _simulate_proc_fd_link_refused),
    )

    def assert_simulations_clean(self, case_type: type[unittest.TestCase]) -> list[tuple[str, int, int]]:
        """Load case_type with a fresh unittest loader for S1, S2 and S3; fail naming every failure or error.

        A fresh loader, because a -k run sets its name filter on unittest.defaultTestLoader, which would load
        none of case_type's tests."""
        loader = unittest.TestLoader()
        summaries = []
        problems = []
        # Bound: three missing-feature simulations in SIMULATIONS.
        for label, simulate in self.SIMULATIONS:
            suite = loader.loadTestsFromTestCase(case_type)
            result = unittest.TestResult()
            with simulate():
                suite.run(result)
            self.assertGreater(result.testsRun, 0, label)
            summaries.append((label, result.testsRun, len(result.skipped)))
            if result.failures or result.errors:
                problems.append(
                    f"{label}: ran={result.testsRun} failures={len(result.failures)} "
                    f"errors={len(result.errors)} skipped={len(result.skipped)}"
                )
            # Bound: two outcome lists (failures and errors).
            for kind, entries in (("FAIL", result.failures), ("ERROR", result.errors)):
                # Bound: at most one entry per executed test or subTest failure/error in this run.
                for failed_test, trace in entries:
                    detail = (trace.strip().splitlines() or [""])[-1]
                    problems.append(f"{label} {kind} {failed_test.id()}: {detail}")
        if problems:
            self.fail("\n".join(problems))
        return summaries

    def test_new_scene_passes_or_skips_without_unnamed_output(self) -> None:
        """Run NewScene under S1 (os has no O_TMPFILE attribute), S2 (os.open with O_TMPFILE in its flags raises
        OSError EOPNOTSUPP) and S3 (os.link from a /proc/self/fd path raises OSError EOPNOTSUPP); any failure or
        error in any run fails this guard, and all patched attributes are restored afterwards."""
        snapshot = (
            hasattr(os, "O_TMPFILE"), getattr(os, "O_TMPFILE", None), os.open, os.link,
            os.supports_dir_fd, os.supports_follow_symlinks, editor.SCENE_FD_CALLS,
        )
        self.assert_simulations_clean(NewScene)
        restored = (
            hasattr(os, "O_TMPFILE"), getattr(os, "O_TMPFILE", None), os.open, os.link,
            os.supports_dir_fd, os.supports_follow_symlinks, editor.SCENE_FD_CALLS,
        )
        self.assertEqual(restored, snapshot)

    def test_guard_ignores_the_default_loader_name_filter(self) -> None:
        """A -k name filter set on unittest.defaultTestLoader still lets the guard load and run each case."""
        class PassingCase(unittest.TestCase):
            """Synthetic case that passes under every simulation."""

            def test_passes(self) -> None:
                """Pass whatever the simulation."""

        default = unittest.defaultTestLoader
        self.addCleanup(setattr, default, "testNamePatterns", default.testNamePatterns)
        default.testNamePatterns = ["*no_such_test_name*"]
        summaries = self.assert_simulations_clean(PassingCase)
        self.assertEqual([ran for _, ran, _ in summaries], [1, 1, 1])

    def test_guard_reports_failures_and_errors_from_each_simulation(self) -> None:
        """Check assert_simulations_clean fails on an S1 failure, and when os.O_TMPFILE exists, S2 FAIL and S3 ERROR.

        Each case must give exactly one entry naming its run, kind and class; the S3 entry must carry the injected
        link error, so a real filesystem error from an unpatched os.link cannot pass for it."""
        cases = _build_simulation_probe_cases()
        # Bound: three synthetic probe-gap cases (one per simulation).
        for sim_prefix, expected_kind, case_type in cases:
            if sim_prefix != "S1" and not hasattr(os, "O_TMPFILE"):
                continue
            with self.subTest(simulation=sim_prefix):
                with self.assertRaises(AssertionError) as raised:
                    self.assert_simulations_clean(case_type)
                message = str(raised.exception)
                # Bound: one line per problem the guard reported for this case.
                entries = [line for line in message.splitlines()
                           if line.startswith(sim_prefix) and f" {expected_kind} " in line and case_type.__name__ in line]
                self.assertEqual(len(entries), 1, message)
                if sim_prefix == "S3":
                    self.assertIn(SIMULATED_LINK_ERROR, entries[0])


class WrapperLua(unittest.TestCase):
    """Behaviour of the wrapper itself.

    Without a Lua 5.1 interpreter it fails for BULLSHIFT_LUA_REQUIRED=1 and skips with the reason otherwise.
    """

    def run_wrapper(self, mode: str, appdata: str = "C:/AppData/GIANTS Editor 64bit 10.0.14/") -> list:
        """Run the harness in every interpreter found, require equal output and return its rows."""
        interpreters = lua_interpreters()
        if not interpreters:
            lua_spec.missing_runtime(
                self, "no lua5.1 or luajit on PATH: the wrapper behaviour test needs a Lua 5.1 interpreter")
        import subprocess
        results = []
        with tempfile.TemporaryDirectory() as tmp:
            harness = pathlib.Path(tmp) / "harness.lua"
            harness.write_text(HARNESS, encoding="utf-8")
            for lua in interpreters:
                proc = subprocess.run([lua, str(harness), str(editor.WRAPPER), mode, appdata],
                                      capture_output=True, text=True, timeout=30, check=False)
                self.assertEqual((proc.returncode, proc.stderr), (0, ""), lua)
                results.append([line.split("=", 1) for line in proc.stdout.splitlines()])
        self.assertTrue(all(result == results[0] for result in results), results)
        return results[0]

    @staticmethod
    def values(rows: list, key: str) -> list:
        """Return the values of every row named ``key``."""
        return [value for name, value in rows if name == key]

    def test_waits_for_hooks_then_arms_on_each_open(self) -> None:
        """In the editor's load order the wrapper waits for the hooks, then sources the poller at each open."""
        rows = self.run_wrapper("editor-order")
        self.assertEqual(self.values(rows, "sourced_at_load"), ["0"])
        self.assertEqual(self.values(rows, "metatable_while_waiting"), ["true"])
        self.assertEqual(self.values(rows, "metatable_after_hooks"), ["none"])
        self.assertEqual(self.values(rows, "listeners"), ["1"])
        self.assertEqual(self.values(rows, "sourced_after_two_opens"), ["2"])
        poller = "C:/AppData/GIANTS Editor 64bit 10.0.14/scripts/ge_mcp_poller.lua"
        self.assertEqual(self.values(rows, "source"), [poller, poller])

    def test_hooks_already_defined_registers_at_once(self) -> None:
        """With the hooks already defined the wrapper registers at once and sets no metatable."""
        rows = self.run_wrapper("hooks-first")
        self.assertEqual(self.values(rows, "metatable_while_waiting"), ["false"])
        self.assertEqual(self.values(rows, "metatable_after_hooks"), ["none"])
        self.assertEqual(self.values(rows, "listeners"), ["1"])
        self.assertEqual(self.values(rows, "sourced_after_two_opens"), ["2"])

    def test_foreign_metatable_is_left_alone(self) -> None:
        """A foreign _G metatable is left alone; the wrapper says the poller is not armed."""
        rows = self.run_wrapper("foreign-metatable")
        self.assertEqual(self.values(rows, "metatable_after_hooks"), ["foreign"])
        self.assertEqual(self.values(rows, "listeners"), ["0"])
        self.assertEqual(self.values(rows, "sourced_after_two_opens"), ["0"])
        self.assertIn("[bullshift] _G already has a metatable: the GE-MCP poller is not armed", self.values(rows, "print"))

    def test_protected_foreign_metatable_is_left_alone(self) -> None:
        """A non-table protection marker survives and the Lua wrapper reports a refusal."""
        rows = self.run_wrapper("protected-metatable")
        self.assertEqual(self.values(rows, "metatable_after_hooks"), ["foreign"])
        self.assertEqual(self.values(rows, "listeners"), ["0"])
        self.assertEqual(self.values(rows, "sourced_after_two_opens"), ["0"])
        self.assertEqual(self.values(rows, "print"),
                         ["[bullshift] _G already has a metatable: the GE-MCP poller is not armed"])

    def test_loaded_twice_keeps_one_listener(self) -> None:
        """Loading the wrapper twice keeps one listener."""
        rows = self.run_wrapper("twice")
        self.assertEqual(self.values(rows, "listeners"), ["1"])
        self.assertEqual(self.values(rows, "sourced_after_two_opens"), ["2"])
        self.assertIn("[bullshift] GE-MCP autoload already waiting for the editor hooks", self.values(rows, "print"))

    def test_appdata_without_trailing_slash(self) -> None:
        """An AppData path without a trailing slash still gets one separator before scripts/."""
        rows = self.run_wrapper("editor-order", appdata="C:\\AppData\\GE")
        self.assertEqual(self.values(rows, "source")[0], "C:\\AppData\\GE/scripts/ge_mcp_poller.lua")


if __name__ == "__main__":
    unittest.main()

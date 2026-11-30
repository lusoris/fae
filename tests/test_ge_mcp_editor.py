# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/ge_mcp/editor.py and the autoload wrapper, without an editor or systemd.

A temporary folder holds a repo root with a fake pinned checkout, a fake
Wine prefix (AppData folder, editor.exe, a Z: link to /), a fake home with
two Steam libraries and a fae-owned scene. systemctl and systemd-run go
through a fake runner; the wait loop gets a fake sleep that writes the
editor log.

Classes: positive (install copies the pinned bytes, start builds the unit
argv and returns the fresh armed line), negative (tampered checkout,
foreign scenes, a running unit, missing scripts, a stopped loop, failed
systemd calls are refused), boundary (wrapper header, symlinked scripts,
truncated logs, old armed lines, the library cap, argument limits).
"""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tool_loader import ROOT, load_tool

editor = load_tool("tools/ge_mcp/editor.py")
pinlib = editor.pinlib

VERSION = "10.0.14"
POLLER = "-- poller fixture\nprint('[GE-MCP] bridge armed')\n"
FILES = {"LICENSE": "MIT fixture\n", "lua/ge_mcp_poller.lua": POLLER, "ge_mcp/__init__.py": ""}
OLD_ARMED = "[GE-MCP] bridge armed. listener id=1  loop playing=true"
NEW_ARMED = "[GE-MCP] bridge armed. listener id=7  loop playing=true"
STOPPED = "[GE-MCP] bridge armed. listener id=8  loop playing=false"
UMU = "/usr/bin/umu-run"
ENV = "/usr/bin/env"
WHICH = {"umu-run": UMU, "env": ENV}
BIG = 9 * 1024 * 1024


def always_alive() -> bool:
    """Stand in for the unit check: the editor unit never exits."""
    return True


def write_files(base: pathlib.Path, files: dict) -> None:
    """Write each relative path in ``files`` under ``base`` with its text."""
    for rel, body in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def make_pin(checkout: pathlib.Path, files: dict) -> dict:
    """Build a pin over ``files`` in the fake checkout, the way fetch.py pins upstream."""
    pinned = {rel: {"sha256": pinlib.sha256_file(checkout / rel), "size": (checkout / rel).stat().st_size}
              for rel in sorted(files)}
    return {"schema": 1, "name": "ge-mcp", "commit": "ab" * 20, "files": pinned,
            "license": {"spdx": "MIT", "file": "LICENSE", "sha256": pinned["LICENSE"]["sha256"]}}


def vdf(paths) -> str:
    """Render a libraryfolders.vdf that lists ``paths`` as Steam libraries."""
    rows = "".join(f'  "{index}"\n  {{\n    "path"    "{path}"\n  }}\n' for index, path in enumerate(paths))
    return '"libraryfolders"\n{\n' + rows + "}\n"


class Units:
    """Fake systemctl / systemd-run: is-active answers from self.active; records every call."""

    def __init__(self, active: bool = False, stop_works: bool = True, run_rc: int = 0) -> None:
        """Set the unit state and the systemd-run exit code the fake answers with."""
        self.active, self.stop_works, self.run_rc = active, stop_works, run_rc
        self.run_rc_kills = False
        self.calls: list[tuple[list[str], int]] = []

    def __call__(self, argv, cwd, timeout):
        """Record the call and answer is-active, stop or systemd-run; anything else is rc 99."""
        self.calls.append((list(argv), timeout))
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return (0 if self.active else 3, "", "")
        if argv[:3] == ["systemctl", "--user", "stop"]:
            self.active = self.active and not self.stop_works
            return (0, "", "")
        if argv[0] == "systemd-run":
            self.active = self.run_rc == 0 and not self.run_rc_kills
            return (self.run_rc, "", "unit failed" if self.run_rc else "")
        return (99, "", "unexpected command")

    def heads(self) -> list[str]:
        """Return the first three words of every recorded command."""
        return [" ".join(argv[:3]) for argv, _ in self.calls]


class Sleeper:
    """Fake sleep: on call number ``at`` append ``line`` to the log (or replace the log)."""

    def __init__(self, log: pathlib.Path | None = None, line: str = "", at: int = 1, replace: bool = False) -> None:
        """Set the log, the line to write and the call number that writes it."""
        self.log, self.line, self.at, self.replace = log, line, at, replace
        self.calls = 0

    def __call__(self, seconds: float) -> None:
        """Count the call; on call ``at`` append the line to the log or replace the log."""
        self.calls += 1
        if self.log is not None and self.calls == self.at:
            if self.replace:
                self.log.write_text(self.line + "\n", encoding="utf-8")
            else:
                with self.log.open("a", encoding="utf-8") as handle:
                    handle.write(self.line + "\n")


class Fixture(unittest.TestCase):
    """Repo root with a pinned checkout, a Wine prefix, a home with two Steam libraries, a scene."""

    def setUp(self) -> None:
        """Build the repo root, pinned checkout, Wine prefix, Steam home, scene and old log."""
        self.tmp = tempfile.TemporaryDirectory()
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
        (self.prefix / "dosdevices" / "z:").symlink_to("/")
        self.exe = self.prefix / "drive_c" / "Program Files" / "GIANTS Software" / f"GIANTS_Editor_{VERSION}" / "editor.exe"
        write_files(self.exe.parent, {"editor.exe": "MZ"})
        self.home = self.base / "home"
        self.proton = self.base / "lib2" / "steamapps" / "common" / "Proton 10.0"
        write_files(self.proton, {"proton": "#!/bin/sh\n"})
        write_files(self.home, {".steam/root/steamapps/libraryfolders.vdf": vdf([self.base / "lib1", self.base / "lib2"])})
        self.scene = self.root / ".cache" / "fae-scenes" / "s.i3d"
        write_files(self.scene.parent, {"s.i3d": "<i3D/>\n"})
        self.log = self.appdata / "editor_log.txt"
        self.log.write_text(f"old line\n{OLD_ARMED}\n", encoding="utf-8")
        self.env = {"FAE_GE_APPDATA": str(self.appdata), "DISPLAY": ":0", "FAE_PLANTED_SECRET": "planted"}

    def tearDown(self) -> None:
        """Remove the temporary folder."""
        self.tmp.cleanup()

    def main(self, argv, run=None, sleep=None, env=None, home=None) -> tuple[int, dict]:
        """Run editor.main with the fakes and return its exit code and JSON report; keep the raw text in self.raw."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(editor.shutil, "which", side_effect=WHICH.get):
            rc = editor.main(argv, environ=self.env if env is None else env, root=self.root,
                             run=run or Units(), sleep=sleep or Sleeper(), home=home or self.home)
        self.raw = out.getvalue()
        return rc, json.loads(self.raw)

    def install(self) -> None:
        """Run editor.py install and require exit 0."""
        self.assertEqual(self.main(["install"])[0], 0)

    def start(self, run, sleep, *extra) -> tuple[int, dict]:
        """Run editor.py start on the fixture scene with a 10 s wait."""
        return self.main(["start", "--scene", str(self.scene), "--wait", "10", *extra], run=run, sleep=sleep)


class Wrapper(unittest.TestCase):
    TEXT = editor.WRAPPER.read_text(encoding="utf-8")

    def test_header_marks_always_loaded_and_hidden(self) -> None:
        """The wrapper header loads it at editor start, hides it from the menu and carries the licence."""
        for line in ("-- AlwaysLoaded: yes", "-- Hide: yes", "-- Name:fae GE-MCP autoload",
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
        self.assertIn('rawget(_G, "__faeGeMcpOpenHandle") ~= nil', self.TEXT)

    def test_arms_nothing_while_loading(self) -> None:
        """No top-level statement arms or sources the poller; only the scene-open listener does."""
        top = [line for line in self.TEXT.splitlines() if line and not line[0].isspace() and not line.startswith("--")]
        self.assertFalse([line for line in top if "faeGeMcpArm(" in line and "function" not in line or "source(" in line])
        self.assertIn("addEventListener(HookType.ON_FILE_OPEN, faeGeMcpArm)", self.TEXT)

    def test_never_touches_the_mailbox(self) -> None:
        """The wrapper never opens files, reads the mailbox or runs loaded code itself."""
        for word in ("mcp_request", "mcp_response", "io.open", "loadstring", "dofile"):
            self.assertNotIn(word, self.TEXT)


class Install(Fixture):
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
        """Install without FAE_GE_APPDATA is refused and names the variable."""
        rc, report = self.main(["install"], env={})
        self.assertEqual(rc, 1)
        self.assertIn("FAE_GE_APPDATA", report["error"])

    def test_symlinked_script_counts_as_missing(self) -> None:
        """A symlinked installed script counts as missing and is replaced by a regular file."""
        scripts = self.appdata / "scripts"
        scripts.mkdir()
        (scripts / "ge_mcp_poller.lua").symlink_to(self.checkout / editor.POLLER_REL)
        self.assertEqual(editor.installed_state(self.appdata, self.pin)["poller"], "missing")
        self.install()
        self.assertFalse((scripts / "ge_mcp_poller.lua").is_symlink())


class Start(Fixture):
    def test_unit_argv_and_fresh_armed_line(self) -> None:
        """Start builds the unit argv with the prefix, Proton, display and scene, and returns the new armed line."""
        self.install()
        run = Units()
        rc, report = self.start(run, Sleeper(self.log, NEW_ARMED, at=2))
        self.assertEqual((rc, report["armed"], report["unit"]), (0, NEW_ARMED, editor.UNIT))
        argv = next(argv for argv, _ in run.calls if argv[0] == "systemd-run")
        self.assertEqual(argv[:7], ["systemd-run", "--user", "--quiet", "--collect", f"--unit={editor.UNIT}", ENV, "-i"])
        self.assertIn(f"WINEPREFIX={self.prefix}", argv)
        self.assertIn(f"PROTONPATH={self.proton}", argv)
        self.assertIn("DISPLAY=:0", argv)
        self.assertEqual(argv[-3:], [UMU, str(self.exe), "Z:" + str(self.scene).replace("/", "\\")])
        self.assertFalse([word for word in argv if "PLANTED" in word or "FAE_GE_APPDATA" in word or "--setenv" in word])
        self.assertEqual({timeout for _, timeout in run.calls}, {editor.SYSTEMCTL_TIMEOUT})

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
        argv = next(argv for argv, _ in run.calls if argv[0] == "systemd-run")
        command = argv[argv.index(ENV):-3]
        child = [real_env, *command[1:], sys.executable, "-I", "-c", "import os; print(' '.join(sorted(os.environ)))"]
        parent = {"FAE_PLANTED_SECRET": "planted", "FAE_GE_APPDATA": str(self.appdata), "PATH": "/usr/bin:/bin"}
        done = subprocess.run(child, env=parent, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        # PEP 538: CPython itself sets LC_CTYPE when the child starts under the C locale.
        self.assertEqual(set(done.stdout.split()) - {"LC_CTYPE"}, {"WINEPREFIX", "PROTONPATH", "DISPLAY", "HOME", "PATH"})

    def test_command_path_with_equals_refused(self) -> None:
        """An umu-run path holding '=' is refused before systemd-run, since env would read it as a variable."""
        self.install()
        run = Units()
        with mock.patch.dict(WHICH, {"umu-run": "/opt/a=b/umu-run"}):
            rc, report = self.start(run, Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("holds '='", report["error"])
        self.assertNotIn("systemd-run --user --quiet", run.heads())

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
        self.assertEqual(run.heads(), ["systemctl --user is-active", "systemctl --user stop",
                                       "systemctl --user is-active", "systemd-run --user --quiet"])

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
        cases = {str(outside): "outside the fae checkout", str(self.scene) + ".xml": "must be an .i3d",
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
        link.symlink_to(outside)
        rc, report = self.main(["start", "--scene", str(link)])
        self.assertEqual(rc, 1)
        self.assertIn("outside the fae checkout", report["error"])

    def test_z_drive_not_root_refused(self) -> None:
        """A Z: drive that is not / is refused, since the scene path is built through it."""
        self.install()
        (self.prefix / "dosdevices" / "z:").unlink()
        (self.prefix / "dosdevices" / "z:").symlink_to(self.base)
        rc, report = self.start(Units(), Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("Z: drive", report["error"])

    def test_failed_systemd_run_refused(self) -> None:
        """A failed systemd-run is reported with its exit code and stderr."""
        self.install()
        rc, report = self.start(Units(run_rc=1), Sleeper())
        self.assertEqual(rc, 1)
        self.assertIn("systemd-run failed (rc 1): unit failed", report["error"])


class Wait(Fixture):
    def snapshot(self) -> tuple[int, bytes]:
        """Return the log's length and head bytes, as start records them."""
        data = self.log.read_bytes()
        return len(data), data[: editor.HEAD_BYTES]

    def test_stopped_loop_is_an_error(self) -> None:
        """A fresh armed line with a stopped update loop is an error."""
        with self.assertRaisesRegex(editor.EditorError, "update loop stopped"):
            editor.wait_armed(self.log, self.snapshot(), 10, Sleeper(self.log, STOPPED), always_alive)

    def test_old_armed_line_does_not_count(self) -> None:
        """An armed line from before the start does not count; the wait polls until its deadline."""
        sleeper = Sleeper()
        with self.assertRaisesRegex(editor.EditorError, "within 10 s"):
            editor.wait_armed(self.log, self.snapshot(), 10, sleeper, always_alive)
        self.assertEqual(sleeper.calls, 10 // editor.POLL_S)

    def test_truncated_log_scanned_from_start(self) -> None:
        """A log that shrank is read from its start."""
        line = self.snapshot()
        self.assertEqual(editor.wait_armed(self.log, line, 10, Sleeper(self.log, NEW_ARMED, replace=True), always_alive), NEW_ARMED)

    def test_new_log_with_same_length_scanned_from_start(self) -> None:
        """A new log of the old length is told apart by its head bytes and read from its start."""
        old = self.log.read_bytes()
        fresh = NEW_ARMED.ljust(len(old) - 1, " ") + "\n"
        line = editor.wait_armed(self.log, self.snapshot(), 4, Sleeper(self.log, fresh.rstrip("\n"), replace=True), always_alive)
        self.assertEqual(line, NEW_ARMED.strip())

    def test_small_log_append_keeps_the_offset(self) -> None:
        """Startup text appended to a log shorter than HEAD_BYTES keeps the offset, so the old armed line does not count."""
        self.assertLess(self.log.stat().st_size, editor.HEAD_BYTES)
        with self.assertRaisesRegex(editor.EditorError, "within 4 s"):
            editor.wait_armed(self.log, self.snapshot(), 4, Sleeper(self.log, "editor started"), always_alive)

    def test_armed_line_past_eight_mib_is_seen(self) -> None:
        """An armed line appended after more than 8 MiB of new log text is seen."""
        self.log.write_text("x" * 600 + "\n" + OLD_ARMED + "\n", encoding="utf-8")
        sleeper = Sleeper(self.log, "y" * BIG + "\n" + NEW_ARMED)
        self.assertEqual(editor.wait_armed(self.log, self.snapshot(), 4, sleeper, always_alive), NEW_ARMED)

    def test_armed_line_across_chunks_and_without_newline(self) -> None:
        """An armed line split over chunk borders, with no newline at the end of the log, is found."""
        snapshot = self.snapshot()
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write(NEW_ARMED)
        with mock.patch.object(editor, "CHUNK", 7):
            self.assertEqual(editor.armed_lines(self.log, snapshot), [NEW_ARMED])

    def test_growth_cap(self) -> None:
        """Growth up to MAX_CHUNKS * CHUNK bytes after the snapshot is read; one byte more is refused."""
        snapshot = self.snapshot()
        with mock.patch.object(editor, "CHUNK", 64), mock.patch.object(editor, "MAX_CHUNKS", 2):
            with self.log.open("a", encoding="utf-8") as handle:
                handle.write("z" * 127 + "\n")
            self.assertEqual(editor.armed_lines(self.log, snapshot), [])
            with self.log.open("a", encoding="utf-8") as handle:
                handle.write("z")
            with self.assertRaisesRegex(editor.EditorError, "grew past 128 bytes"):
                editor.armed_lines(self.log, snapshot)

    def test_missing_log_has_no_lines(self) -> None:
        """A missing log has no armed lines and an empty snapshot."""
        self.log.unlink()
        self.assertEqual((editor.armed_lines(self.log), editor.log_snapshot(self.log)), ([], (0, b"")))

    def test_last_armed_line_wins(self) -> None:
        """The last armed line decides, so a later stopped loop is an error."""
        sleeper = Sleeper(self.log, NEW_ARMED + "\n" + STOPPED)
        with self.assertRaisesRegex(editor.EditorError, "listener id=8"):
            editor.wait_armed(self.log, self.snapshot(), 4, sleeper, always_alive)

    def test_exited_unit_stops_the_wait_early(self) -> None:
        """An exited unit ends the wait after one poll."""
        sleeper = Sleeper()
        with self.assertRaisesRegex(editor.EditorError, "exited before the poller armed"):
            editor.wait_armed(self.log, self.snapshot(), 240, sleeper, lambda: False)
        self.assertEqual(sleeper.calls, 1)

    def test_start_reports_a_crashed_editor(self) -> None:
        """Start reports an editor that exits before the poller arms."""
        self.install()
        run = Units()
        run.run_rc_kills = True
        rc, report = self.start(run, Sleeper(), "--wait", "240")
        self.assertEqual(rc, 1)
        self.assertIn("exited before the poller armed", report["error"])
        self.assertEqual(run.heads().count("systemctl --user is-active"), 2)

    def test_wait_below_poll_interval_is_a_usage_error(self) -> None:
        """A --wait below the poll interval is a usage error."""
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            editor.parse_args(["start", "--scene", "x.i3d", "--wait", "1"])
        self.assertEqual(caught.exception.code, 2)


class Failures(Fixture):
    """Operational failures still end in one masked JSON report."""

    def test_copy_failure_names_what_was_copied(self) -> None:
        """A copy that fails after the poller landed is a masked JSON refusal that says the poller was copied."""
        real = shutil.copyfile

        def flaky(source, target, *args, **kwargs):
            """Fail the wrapper copy with a permission error; copy everything else."""
            if pathlib.Path(source).name == editor.WRAPPER.name:
                raise PermissionError(13, "Permission denied", str(target))
            return real(source, target, *args, **kwargs)

        with mock.patch.object(editor.shutil, "copyfile", side_effect=flaky):
            rc, report = self.main(["install"], home=self.base)
        self.assertEqual(rc, 1)
        self.assertIn("after copying ['ge_mcp_poller.lua']", report["error"])
        self.assertIn("Permission denied", report["error"])
        self.assertNotIn(str(self.base), self.raw)
        scripts = self.appdata / "scripts"
        self.assertEqual(sorted(path.name for path in scripts.iterdir()), ["ge_mcp_poller.lua"])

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
        self.assertIn("cannot run systemctl", report["error"])


class Proton(Fixture):
    def test_found_in_second_library(self) -> None:
        """Proton is found in the second Steam library."""
        self.assertEqual(editor.proton_path({}, self.home), self.proton)

    def test_explicit_path_wins_and_is_checked(self) -> None:
        """FAE_GE_PROTONPATH wins and must hold a proton script."""
        self.assertEqual(editor.proton_path({"FAE_GE_PROTONPATH": str(self.proton)}, self.home), self.proton)
        with self.assertRaisesRegex(editor.EditorError, "no proton script"):
            editor.proton_path({"FAE_GE_PROTONPATH": str(self.base)}, self.home)

    def test_unknown_name_refused(self) -> None:
        """A Proton name found in no library is refused."""
        with self.assertRaisesRegex(editor.EditorError, "no Proton 9.0 in the Steam libraries"):
            editor.proton_path({"FAE_GE_PROTON": "Proton 9.0"}, self.home)

    def test_library_cap(self) -> None:
        """Only the first MAX_LIBRARIES libraries are read, so a later Proton is not found."""
        paths = [self.base / f"none{index}" for index in range(editor.MAX_LIBRARIES)] + [self.base / "lib2"]
        write_files(self.home, {".steam/root/steamapps/libraryfolders.vdf": vdf(paths)})
        self.assertEqual(len(editor.steam_libraries(self.home / ".steam/root/steamapps/libraryfolders.vdf")), editor.MAX_LIBRARIES)
        with self.assertRaises(editor.EditorError):
            editor.proton_path({}, self.home)

    def test_missing_vdf_refused(self) -> None:
        """A home without libraryfolders.vdf is refused."""
        with self.assertRaisesRegex(editor.EditorError, "Steam libraries"):
            editor.proton_path({}, self.base / "nohome")


class Exe(Fixture):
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
        with self.assertRaisesRegex(editor.EditorError, "no editor.exe for version 10.0.14"):
            editor.editor_exe(self.prefix, self.appdata)


class StatusStop(Fixture):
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

    def test_stop(self) -> None:
        """Stop stops the unit and reports it."""
        run = Units(active=True)
        self.assertEqual(self.main(["stop"], run=run), (0, {"ok": True, "unit": editor.UNIT, "stopped": True}))
        self.assertFalse(run.active)

    def test_committed_wrapper_is_licensed_and_tracked_path(self) -> None:
        """The wrapper is read from its tracked path under tools/ge_mcp/editor."""
        self.assertEqual(editor.WRAPPER, ROOT / "tools" / "ge_mcp" / "editor" / "fae_ge_mcp_autoload.lua")


# Runs the committed wrapper in a Lua 5.1 interpreter with stub editor
# functions. The harness is fae test code: it loads the wrapper the way the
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
dofile(wrapper)
note("sourced_at_load", #sourced)
note("metatable_while_waiting", getmetatable(_G) ~= nil and getmetatable(_G) ~= foreign)
if mode == "twice" then dofile(wrapper) end
if mode ~= "hooks-first" then defineHooks() end
note("metatable_after_hooks", getmetatable(_G) == nil and "none" or (getmetatable(_G) == foreign and "foreign" or "fae"))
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


class WrapperLua(unittest.TestCase):
    """Behaviour of the wrapper itself; skipped with a reason where no Lua 5.1 interpreter exists."""

    def run_wrapper(self, mode: str, appdata: str = "C:/AppData/GIANTS Editor 64bit 10.0.14/") -> list:
        """Run the harness in every interpreter found, require equal output and return its rows."""
        interpreters = lua_interpreters()
        if not interpreters:
            self.skipTest("no lua5.1 or luajit on PATH: the wrapper behaviour test needs a Lua 5.1 interpreter")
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
        self.assertIn("[fae] _G already has a metatable: the GE-MCP poller is not armed", self.values(rows, "print"))

    def test_loaded_twice_keeps_one_listener(self) -> None:
        """Loading the wrapper twice keeps one listener."""
        rows = self.run_wrapper("twice")
        self.assertEqual(self.values(rows, "listeners"), ["1"])
        self.assertEqual(self.values(rows, "sourced_after_two_opens"), ["2"])
        self.assertIn("[fae] GE-MCP autoload already waiting for the editor hooks", self.values(rows, "print"))

    def test_appdata_without_trailing_slash(self) -> None:
        """An AppData path without a trailing slash still gets one separator before scripts/."""
        rows = self.run_wrapper("editor-order", appdata="C:\\AppData\\GE")
        self.assertEqual(self.values(rows, "source")[0], "C:\\AppData\\GE/scripts/ge_mcp_poller.lua")


if __name__ == "__main__":
    unittest.main()

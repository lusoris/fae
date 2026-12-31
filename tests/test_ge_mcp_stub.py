# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay the ADR-0001 live check without an editor: probe -> launcher -> pinned upstream -> stub mailbox.

The probe runs under the venv interpreter and starts the launcher over
stdio, exactly as a client would; the launcher checks the pin and serves
the allow-list from the git-ignored upstream checkout. A stub poller
thread in this process stands in for the editor: it answers the upstream
ping Lua in a temporary mailbox folder and refuses any other Lua.
Skipped when the checkout or the venv is absent
(``python3 -I tools/ge_mcp/fetch.py`` makes both).

Positive: clean listing and an answered ping. Negative: an unset
BULLSHIFT_GE_APPDATA stops the launcher; an off-list tool never reaches the
mailbox. Boundary: the call deadline starts after listing, and the probe
also has a separate whole-session deadline.
"""

from __future__ import annotations

import asyncio
import array
import base64
import contextlib
import json
import os
import pathlib
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from tool_loader import ROOT, load_tool

fetch = load_tool("tools/ge_mcp/fetch.py")
launch = fetch.load_sibling("launch")

PING_LUA = 'return "pong from GIANTS Editor"'
STUB_SECONDS = 60.0
RUN_TIMEOUT = 120
LAUNCHER_PING_TIMEOUT = 5
LAUNCHER_TIMEOUT_MARGIN = 2
CLIENT_CALL_TIMEOUT = 10
PROTOCOL_VERSION = "2025-11-25"


def stub_poller(
    box: pathlib.Path, stop: threading.Event, seen: list[str], pong: str = "pong from GIANTS Editor"
) -> None:
    """Answer mailbox requests like the editor poller: the ping gets its pong, any other Lua is refused."""
    request, response = box / "mcp_request.xml", box / "mcp_response.xml"
    deadline = time.monotonic() + STUB_SECONDS
    for _ in range(int(STUB_SECONDS / 0.02)):
        if stop.is_set() or time.monotonic() >= deadline:
            return
        if not request.exists():
            time.sleep(0.02)
            continue
        root = ET.fromstring(request.read_bytes())
        request.unlink()
        code = base64.b64decode(root.findtext("code") or "").decode("utf-8")
        seen.append(code)
        ok = code == PING_LUA
        result = pong if ok else "stub refuses non-ping Lua"
        body = (f"<mcp><id>{root.findtext('id')}</id><ok>{'true' if ok else 'false'}</ok>"
                f"<result>{base64.b64encode(result.encode()).decode()}</result></mcp>")
        partial = box / "mcp_response.tmp"
        partial.write_text(body, encoding="utf-8")
        os.replace(partial, response)


async def stop_launcher(process: asyncio.subprocess.Process, *, preserve_error: bool = False) -> None:
    """Kill a running launcher and wait up to ten seconds for its pipes, optionally suppressing OSError."""
    ignored = (OSError,) if preserve_error else ()
    if process.returncode is None:
        with contextlib.suppress(*ignored):
            process.kill()
    with contextlib.suppress(*ignored):
        await asyncio.wait_for(process.communicate(), timeout=10)


class StubReplay(unittest.TestCase):
    def setUp(self) -> None:
        """Skip without the pinned checkout and venv; set up the mailbox folder and the stub poller."""
        self.python = fetch.venv_python(ROOT)
        if not (fetch.checkout_dir(ROOT) / ".git").exists() or not self.python.exists():
            self.skipTest("no upstream checkout or venv under .cache/ge-mcp (run tools/ge_mcp/fetch.py)")
        physical_cache = self.python.parent.parent.resolve().parent
        if not (physical_cache / launch.SYNC_RECEIPT).is_file():
            self.skipTest("no completed sync receipt beside the pinned venv (run tools/ge_mcp/fetch.py)")
        self.tmp = tempfile.TemporaryDirectory(prefix="ge-stub-")
        self.addCleanup(self.tmp.cleanup)
        base = pathlib.Path(self.tmp.name)
        self.box = base / "mailbox"
        self.box.mkdir()
        self.root = base / "fixture"
        self.tools = self.root / "tools" / "ge_mcp"
        shutil.copytree(ROOT / "tools" / "ge_mcp", self.tools, ignore=shutil.ignore_patterns("__pycache__"))
        cache = fetch.venv_dir(self.root).parent
        cache.mkdir(parents=True)
        try:
            fetch.checkout_dir(self.root).symlink_to(fetch.checkout_dir(ROOT), target_is_directory=True)
            fetch.venv_dir(self.root).symlink_to(fetch.venv_dir(ROOT), target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"fixture requires directory symlinks: {exc}")
        # The installed dependencies and the receipt for them are shared read-only.
        launch.verify_requirements(self.root, physical_cache)
        self.stop, self.seen = threading.Event(), []
        self.thread = threading.Thread(target=stub_poller, args=(self.box, self.stop, self.seen), daemon=True)

    def tearDown(self) -> None:
        """Stop the stub poller."""
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join(5)

    def probe(self, *argv: str, appdata: str | None = None) -> tuple[int, dict | None, str]:
        """Run probe.py under the venv python with AppData on the mailbox; return code, report, stderr."""
        env = self.editor_environment(appdata)
        done = subprocess.run([str(self.python), "-I", "-B", str(self.tools / "probe.py"), *argv],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT, check=False)
        report = json.loads(done.stdout) if done.stdout.strip() else None
        return done.returncode, report, done.stderr

    def editor_environment(self, appdata: str | None = None) -> dict[str, str]:
        """Set the synthetic AppData path without reading outside the fixture."""
        env = {key: value for key, value in os.environ.items() if not key.startswith(("BULLSHIFT_GE_", "GE_"))}
        env["BULLSHIFT_GE_APPDATA"] = str(self.box) if appdata is None else appdata
        return env

    def test_listing_and_ping_through_stub(self) -> None:
        """The real launcher lists the allow-list and ping_editor reaches the stub mailbox once."""
        self.thread.start()
        rc, report, err = self.probe("--call", "ping_editor")
        self.assertEqual(rc, 0, err)
        self.assertEqual(report["problems"], [])
        self.assertEqual(report["tools"], sorted(launch.ALLOW))
        self.assertIn("pong from GIANTS Editor", report["result_text"])
        self.assertEqual(self.seen, [PING_LUA])

    def test_unset_appdata_stops_launcher(self) -> None:
        """Empty AppData stops the launcher before any tool is listed."""
        self.thread.start()
        rc, report, _ = self.probe("--call", "ping_editor", appdata="")
        self.assertEqual(rc, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["tools"], [])
        self.assertEqual(self.seen, [])

    def test_off_list_tool_never_reaches_mailbox(self) -> None:
        """Off-list tools exit 2 in the probe and never reach the mailbox."""
        self.thread.start()
        for name in ("run_lua", "batch_ops", "read_script", "list_foliage_layers", "find_nodes"):
            with self.subTest(name=name):
                rc, report, err = self.probe("--call", name, "--args", '{"code": "return 1"}')
                self.assertEqual((rc, report), (2, None))
                self.assertIn("not on the bullshift allow-list", err)
        self.assertEqual(self.seen, [])

    def test_unanswered_mailbox_ends_on_deadline(self) -> None:
        """Time the call only after the real launcher publishes its mailbox request."""
        self._delay_launcher(2)
        asyncio.run(self._check_unanswered_call())

    def _delay_launcher(self, seconds: int) -> None:
        """Insert a startup delay into this test's private copy of the launcher."""
        entry = self.tools / "launch.py"
        source = entry.read_text(encoding="utf-8")
        startup = "    sys.exit(main(install_hooks=True))"
        self.assertEqual(source.count(startup), 1)
        entry.write_text(source.replace(startup, f"    time.sleep({seconds})\n{startup}"), encoding="utf-8")

    async def _check_unanswered_call(self) -> None:
        """Handshake with the launcher, then time an unanswered ping and reap the child."""
        process = await asyncio.wait_for(asyncio.create_subprocess_exec(
            str(self.python), "-I", "-B", str(self.tools / "launch.py"), cwd=self.root, env=self.editor_environment(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        ), timeout=RUN_TIMEOUT)
        try:
            await self._write_rpc(process, "initialize", {
                "protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "stub", "version": "1"},
            }, 1)
            await self._read_rpc(process, 1, RUN_TIMEOUT)
            await self._write_rpc(process, "notifications/initialized", {})
            await self._write_rpc(process, "tools/list", {}, 2)
            listing = await self._read_rpc(process, 2, RUN_TIMEOUT)
            self.assertEqual(sorted(tool["name"] for tool in listing["tools"]), sorted(launch.ALLOW))
            await self._write_rpc(process, "tools/call", {"name": "ping_editor", "arguments": {}}, 3)
            await self._wait_for_request()
            await asyncio.wait_for(self._assert_launcher_timeout_reply(process), timeout=CLIENT_CALL_TIMEOUT)
        except BaseException:
            await stop_launcher(process, preserve_error=True)
            raise
        else:
            await stop_launcher(process)

    async def _assert_launcher_timeout_reply(self, process) -> None:
        """Check the server's own timeout reply before the client call can expire."""
        try:
            reply = await self._read_rpc(process, 3, LAUNCHER_PING_TIMEOUT + LAUNCHER_TIMEOUT_MARGIN)
        except (TimeoutError, asyncio.TimeoutError):
            self.fail("launcher did not reply on request 3 within its ping deadline")
        self.assertEqual(reply["content"], [{
            "type": "text",
            "text": "bullshift launcher tool ping_editor: upstream reported an error (details withheld)",
        }])
        self.assertEqual(reply["isError"], False)

    async def _wait_for_request(self) -> None:
        """Observe the unanswered request before starting the reply and client deadlines."""
        request = self.box / launch.MAILBOX_REQUEST
        deadline = time.monotonic() + 10
        for _ in range(1000):
            if request.is_file():
                return
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.01)
        self.fail("launcher did not publish the ping request")

    @staticmethod
    def _rpc(method: str, params: dict, request_id: int | None = None) -> bytes:
        """Encode one newline-framed MCP message."""
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            message["id"] = request_id
        return json.dumps(message).encode() + b"\n"

    @staticmethod
    def _initialization() -> dict:
        """Use the same protocol version for both pipe fixtures."""
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                "clientInfo": {"name": "stub", "version": "1"}}

    @staticmethod
    async def _write_rpc(process, method: str, params: dict, request_id: int | None = None) -> None:
        """Send one newline-framed MCP message and bound the pipe write."""
        process.stdin.write(StubReplay._rpc(method, params, request_id))
        await asyncio.wait_for(process.stdin.drain(), timeout=10)

    async def _read_rpc(self, process, request_id: int, timeout: float) -> dict:
        """Read one bounded response to the expected request."""
        line = await asyncio.wait_for(process.stdout.readline(), timeout=timeout)
        self.assertTrue(line, "launcher closed stdout before replying")
        response = json.loads(line)
        self.assertEqual(response.get("id"), request_id)
        self.assertIn("result", response)
        return response["result"]

    @unittest.skipUnless(sys.platform == "linux", "the backpressure fixture measures Linux pipe occupancy")
    def test_eof_exits_when_stdout_is_full_and_unread(self) -> None:
        """Exercise the best-effort watchdog with a real blocked SDK writer after stdin EOF."""
        if shutil.which("timeout") is None:
            self.skipTest("GNU timeout is needed to cap the launcher subprocess")
        self.thread = threading.Thread(target=stub_poller, args=(self.box, self.stop, self.seen, "x" * (512 * 1024)),
                                       daemon=True)
        argv = ["timeout", str(RUN_TIMEOUT + 30), str(self.python), "-I", "-B", str(self.tools / "launch.py")]
        with tempfile.TemporaryFile() as err:
            process = subprocess.Popen(argv, cwd=self.root, env=self.editor_environment(),
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, pipesize=8192)
            try:
                process.stdin.write(self._rpc("initialize", self._initialization(), 1))
                process.stdin.flush()
                self._read_pipe_initialization(process.stdout)
                self.thread.start()
                process.stdin.write(
                    self._rpc("notifications/initialized", {})
                    + self._rpc("tools/call", {"name": "ping_editor", "arguments": {}}, 2)
                )
                process.stdin.flush()
                self._wait_for_full_stdout(process)
                process.stdin.close()
                self.assertEqual(process.wait(timeout=15), 2)
                pending = os.read(process.stdout.fileno(), launch.MAX_STDIN_FRAME_BYTES)
                self.assertTrue(pending)
                self.assertNotIn(b"\n", pending, "the initialization reply was left in the pipe")
            except BaseException:
                with contextlib.suppress(OSError):
                    process.stdin.close()
                with contextlib.suppress(OSError):
                    if process.poll() is None:
                        with contextlib.suppress(OSError):
                            process.terminate()
                        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                            process.wait(timeout=10)
                with contextlib.suppress(OSError):
                    process.stdout.close()
                raise
            else:
                process.stdin.close()
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
                process.stdout.close()

    def _read_pipe_initialization(self, stdout) -> None:
        """Consume just the initialization response within RUN_TIMEOUT, with no background reader."""
        deadline = time.monotonic() + RUN_TIMEOUT
        response = bytearray()
        limit = launch.MAX_STDIN_FRAME_BYTES
        for _ in range(limit):
            remaining = deadline - time.monotonic()
            if len(response) >= limit or remaining <= 0 or not select.select([stdout], [], [], remaining)[0]:
                break
            data = os.read(stdout.fileno(), limit - len(response))
            if not data:
                break
            response.extend(data)
            if response.endswith(b"\n"):
                message = json.loads(response)
                self.assertEqual(message.get("id"), 1)
                self.assertIn("result", message)
                return
        self.fail("launcher did not send a complete initialization response")

    def _wait_for_full_stdout(self, process) -> None:
        """Wait for a full pipe without having the client read any stdout bytes."""
        import fcntl
        import termios

        size = fcntl.fcntl(process.stdout, fcntl.F_GETPIPE_SZ)
        page = os.sysconf("SC_PAGE_SIZE")
        count = array.array("i", [0])
        deadline = time.monotonic() + 10
        for _ in range(1000):
            fcntl.ioctl(process.stdout, termios.FIONREAD, count, True)
            # A large write can occupy every pipe page before reaching its byte capacity.
            if count[0] >= page and count[0] > size - page:
                return
            if process.poll() is not None or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        self.fail(f"launcher stdout never filled: {count[0]}/{size} bytes, requests={self.seen}")

    def test_unknown_tool_masks_protocol_result_and_sdk_log(self) -> None:
        """The SDK warning and the protocol error omit both supplied identifiers."""
        asyncio.run(self._check_unknown_tool())

    async def _check_unknown_tool(self) -> None:
        """Exercise the real SDK's pre-dispatch warning with synthetic identifiers."""
        home, steam = self.box.parent / "home-demo", "76561198001234567"
        home.mkdir()
        env = self.editor_environment()
        env["USERPROFILE" if os.name == "nt" else "HOME"] = str(home)
        process = await asyncio.wait_for(asyncio.create_subprocess_exec(
            str(self.python), "-I", "-B", str(self.tools / "launch.py"), cwd=self.root, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        ), timeout=RUN_TIMEOUT)
        try:
            await self._write_rpc(process, "initialize", self._initialization(), 1)
            await self._read_rpc(process, 1, RUN_TIMEOUT)
            await self._write_rpc(process, "notifications/initialized", {})
            await self._write_rpc(process, "tools/call", {"name": f"{home}/x/{steam}", "arguments": {}}, 2)
            result = await self._read_rpc(process, 2, RUN_TIMEOUT)
            self.assertTrue(result["isError"])
            _, stderr = await asyncio.wait_for(process.communicate(), timeout=10)
        except BaseException:
            await stop_launcher(process, preserve_error=True)
            raise
        self.assertIn("WARNING mcp.server.lowlevel.server: message withheld\n", stderr.decode())
        self.assertEqual(result["content"][0]["text"], "bullshift launcher: unknown tool")
        for output in (result["content"][0]["text"], stderr.decode()):
            self.assertNotIn(str(home), output)
            self.assertNotIn(steam, output)

    def test_whole_session_timeout_includes_startup(self) -> None:
        """The probe's whole-session timeout can expire before initialization or a call."""
        self._delay_launcher(3)
        rc, report, _ = self.probe("--call", "ping_editor", "--timeout", "1")
        self.assertEqual(rc, 1)
        self.assertEqual(report["tools"], [])
        self.assertIn("timeout after 1 s", report["problems"])
        self.assertFalse(report["ok"])
        self.assertFalse((self.box / launch.MAILBOX_REQUEST).exists())


class StubLauncherCleanupTests(unittest.TestCase):
    def test_unknown_tool_success_communicates_once(self) -> None:
        """Await communicate once and never kill the process when the unknown-tool check succeeds."""
        with tempfile.TemporaryDirectory() as directory:
            replay = StubReplay()
            replay.root = replay.tools = pathlib.Path(directory)
            replay.box = replay.root / "mailbox"
            replay.python = sys.executable
            replay.editor_environment = mock.Mock(return_value={})
            replay._write_rpc = mock.AsyncMock()
            replay._read_rpc = mock.AsyncMock(side_effect=[{}, {
                "isError": True, "content": [{"text": "bullshift launcher: unknown tool"}],
            }])
            process = mock.Mock(returncode=0)
            process.communicate = mock.AsyncMock(side_effect=[
                (b"", b"WARNING mcp.server.lowlevel.server: message withheld\n"),
                OSError("communicate called twice"),
            ])
            with mock.patch.object(asyncio, "create_subprocess_exec", return_value=process):
                asyncio.run(replay._check_unknown_tool())
        process.communicate.assert_awaited_once_with()
        process.kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()

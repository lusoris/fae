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
FAE_GE_APPDATA stops the launcher; an off-list tool never reaches the
mailbox. Boundary: the call deadline starts after listing, and the probe
also has a separate whole-session deadline.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET

from tool_loader import ROOT, load_tool

fetch = load_tool("tools/ge_mcp/fetch.py")
launch = fetch.load_sibling("launch")

PING_LUA = 'return "pong from GIANTS Editor"'
STUB_SECONDS = 60.0
RUN_TIMEOUT = 120
CALL_TIMEOUT = 5
PROTOCOL_VERSION = "2025-11-25"


def stub_poller(box: pathlib.Path, stop: threading.Event, seen: list[str]) -> None:
    """Answer mailbox requests like the editor poller: the ping gets its pong, any other Lua is refused."""
    request, response = box / "mcp_request.xml", box / "mcp_response.xml"
    deadline = time.monotonic() + STUB_SECONDS
    while not stop.is_set() and time.monotonic() < deadline:
        if not request.exists():
            time.sleep(0.02)
            continue
        root = ET.fromstring(request.read_bytes())
        request.unlink()
        code = base64.b64decode(root.findtext("code") or "").decode("utf-8")
        seen.append(code)
        ok = code == PING_LUA
        result = "pong from GIANTS Editor" if ok else "stub refuses non-ping Lua"
        body = (f"<mcp><id>{root.findtext('id')}</id><ok>{'true' if ok else 'false'}</ok>"
                f"<result>{base64.b64encode(result.encode()).decode()}</result></mcp>")
        partial = box / "mcp_response.tmp"
        partial.write_text(body, encoding="utf-8")
        os.replace(partial, response)


class StubReplay(unittest.TestCase):
    def setUp(self) -> None:
        """Skip without the pinned checkout and venv; set up the mailbox folder and the stub poller."""
        self.python = fetch.venv_python(ROOT)
        if not (fetch.checkout_dir(ROOT) / ".git").exists() or not self.python.exists():
            self.skipTest("no upstream checkout or venv under .cache/ge-mcp (run tools/ge_mcp/fetch.py)")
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
        # The installed fixture dependencies are shared read-only. Only the fixture gets a receipt.
        (cache / launch.SYNC_RECEIPT).write_bytes(launch.requirements_receipt(launch.requirements_bytes(self.root)))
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
        env = {key: value for key, value in os.environ.items() if not key.startswith(("FAE_GE_", "GE_"))}
        env["FAE_GE_APPDATA"] = str(self.box) if appdata is None else appdata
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
        for name in ("run_lua", "batch_ops", "read_script", "list_foliage_layers"):
            with self.subTest(name=name):
                rc, report, err = self.probe("--call", name, "--args", '{"code": "return 1"}')
                self.assertEqual((rc, report), (2, None))
                self.assertIn("not on the fae allow-list", err)
        self.assertEqual(self.seen, [])

    def test_unanswered_mailbox_ends_on_deadline(self) -> None:
        """Time the call only after a real launcher has completed initialization and listing."""
        self._delay_launcher(CALL_TIMEOUT + 1)
        asyncio.run(self._check_unanswered_call())

    def _delay_launcher(self, seconds: int) -> None:
        """Insert a startup delay into this test's private copy of the launcher."""
        entry = self.tools / "launch.py"
        source = entry.read_text(encoding="utf-8")
        startup = "    sys.exit(main())"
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
            with self.assertRaises((TimeoutError, asyncio.TimeoutError)):
                await self._read_rpc(process, 3, CALL_TIMEOUT)
            self.assertTrue((self.box / launch.MAILBOX_REQUEST).is_file())
        finally:
            if process.returncode is None:
                process.kill()
            await asyncio.wait_for(process.communicate(), timeout=10)

    @staticmethod
    async def _write_rpc(process, method: str, params: dict, request_id: int | None = None) -> None:
        """Send one newline-framed MCP message and bound the pipe write."""
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            message["id"] = request_id
        process.stdin.write(json.dumps(message).encode() + b"\n")
        await asyncio.wait_for(process.stdin.drain(), timeout=10)

    async def _read_rpc(self, process, request_id: int, timeout: int) -> dict:
        """Read one bounded response to the expected request."""
        line = await asyncio.wait_for(process.stdout.readline(), timeout=timeout)
        self.assertTrue(line, "launcher closed stdout before replying")
        response = json.loads(line)
        self.assertEqual(response.get("id"), request_id)
        self.assertIn("result", response)
        return response["result"]

    def test_whole_session_timeout_includes_startup(self) -> None:
        """The probe's whole-session timeout can expire before initialization or a call."""
        self._delay_launcher(3)
        rc, report, _ = self.probe("--call", "ping_editor", "--timeout", "1")
        self.assertEqual(rc, 1)
        self.assertEqual(report["tools"], [])
        self.assertIn("timeout after 1 s", report["problems"])
        self.assertFalse(report["ok"])
        self.assertFalse((self.box / launch.MAILBOX_REQUEST).exists())


if __name__ == "__main__":
    unittest.main()

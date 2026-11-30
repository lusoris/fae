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
mailbox. Boundary: an unanswered mailbox ends on the probe deadline.
"""

from __future__ import annotations

import base64
import json
import os
import pathlib
import subprocess
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET

from tool_loader import ROOT, load_tool

fetch = load_tool("tools/ge_mcp/fetch.py")

PING_LUA = 'return "pong from GIANTS Editor"'
STUB_SECONDS = 60.0
RUN_TIMEOUT = 120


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
        self.box = pathlib.Path(self.tmp.name)
        self.stop, self.seen = threading.Event(), []
        self.thread = threading.Thread(target=stub_poller, args=(self.box, self.stop, self.seen), daemon=True)

    def tearDown(self) -> None:
        """Stop the stub poller and remove the mailbox folder."""
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join(5)
        self.tmp.cleanup()

    def probe(self, *argv: str, appdata: str | None = None) -> tuple[int, dict | None, str]:
        """Run probe.py under the venv python with AppData on the mailbox; return code, report, stderr."""
        env = {key: value for key, value in os.environ.items() if not key.startswith(("FAE_GE_", "GE_"))}
        env["FAE_GE_APPDATA"] = str(self.box) if appdata is None else appdata
        done = subprocess.run([str(self.python), "-I", str(ROOT / "tools" / "ge_mcp" / "probe.py"), *argv],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT, check=False)
        report = json.loads(done.stdout) if done.stdout.strip() else None
        return done.returncode, report, done.stderr

    def test_listing_and_ping_through_stub(self) -> None:
        """The real launcher lists the allow-list and ping_editor reaches the stub mailbox once."""
        self.thread.start()
        rc, report, err = self.probe("--call", "ping_editor")
        self.assertEqual(rc, 0, err)
        self.assertEqual(report["problems"], [])
        self.assertEqual(report["tools"], sorted(fetch.load_sibling("launch").ALLOW))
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
        """With no poller the call ends on the deadline after a clean listing."""
        rc, report, _ = self.probe("--call", "ping_editor", "--timeout", "5")
        self.assertEqual(rc, 1)
        self.assertEqual(report["problems"], ["timeout after 5 s"])
        self.assertEqual(report["tools"], sorted(fetch.load_sibling("launch").ALLOW))
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()

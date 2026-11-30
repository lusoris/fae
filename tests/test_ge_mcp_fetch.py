# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/ge_mcp/fetch.py, tools/ge_mcp/probe.py and .mcp.json without network or mcp.

Every git and uv call goes through a scripted fake runner that records
argv, cwd and timeout; a fake checkout and pin live in a temporary repo
root. The probe session runs against fake mcp client objects. The only
real subprocess calls are a python one-liner and, skip-guarded, read-only
git queries on the real upstream checkout for the pin byte-identity test.

Classes: positive (clean checkouts pass, commands run in order with the
hash flags, a clean listing passes), negative (drift, git failures,
timeouts, off-list tools and bad arguments are refused), boundary (NUL
edges, name caps, timeouts, the committed .mcp.json shape).
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from tool_loader import ROOT, load_tool

fetch = load_tool("tools/ge_mcp/fetch.py")
probe = load_tool("tools/ge_mcp/probe.py")
pinlib = fetch.pinlib

COMMIT = "ab" * 20
OTHER = "cd" * 20
FILES = {"LICENSE": "MIT fixture\n", "ge_mcp/__init__.py": "", "ge_mcp/tools/core.py": "def ping_editor():\n    return 1\n"}
ALLOW = sorted(probe.launch.ALLOW)


class FakeRunner:
    """Answer commands by longest matching argv prefix; record (argv, cwd, timeout)."""

    def __init__(self, answers: dict) -> None:
        """Keep the scripted answers, keyed by argv prefix."""
        self.answers = answers
        self.calls: list[tuple[list[str], pathlib.Path, int]] = []

    def __call__(self, argv, cwd, timeout):
        """Record the call and return the answer of the longest matching prefix, else rc 0."""
        self.calls.append((list(argv), cwd, timeout))
        for size in range(len(argv), 0, -1):
            answer = self.answers.get(tuple(argv[:size]))
            if answer is not None:
                return answer(argv) if callable(answer) else answer
        return (0, "", "")

    def heads(self, words: int = 3) -> list[str]:
        """Return the first ``words`` words of every recorded command."""
        return [" ".join(argv[:words]) for argv, _, _ in self.calls]


def write_files(base: pathlib.Path) -> None:
    """Write the fixture files under ``base``."""
    for rel, body in FILES.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def make_pin(checkout: pathlib.Path) -> dict:
    """Build the pin the fixture checkout matches."""
    files = {}
    for rel in sorted(FILES):
        files[rel] = {"sha256": pinlib.sha256_file(checkout / rel), "size": (checkout / rel).stat().st_size}
    return {
        "schema": 1, "name": "ge-mcp", "repo": "https://example.invalid/ge-mcp.git", "tag": "v0.0.1",
        "commit": COMMIT, "license": {"spdx": "MIT", "file": "LICENSE", "sha256": files["LICENSE"]["sha256"]},
        "reviewed": "2026-11-30", "files": files,
    }


def listing(names) -> str:
    """Render names as git ls-files -z output."""
    return "".join(f"{name}\0" for name in names)


class Fixture(unittest.TestCase):
    """A temporary repo root holding a pin, a lock and a fake upstream checkout."""

    def setUp(self) -> None:
        """Build the repo root with the fake checkout, its pin and a lock file."""
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name).resolve()
        self.checkout = fetch.checkout_dir(self.root)
        write_files(self.checkout)
        self.pin = make_pin(self.checkout)
        (self.root / "tools" / "ge_mcp").mkdir(parents=True)
        self.pin_file = self.root / "tools" / "ge_mcp" / "pin.json"
        self.pin_file.write_text(json.dumps(self.pin, indent=2) + "\n", encoding="utf-8")
        (self.root / "tools" / "ge_mcp" / "requirements.txt").write_text("# lock\n", encoding="utf-8")

    def tearDown(self) -> None:
        """Remove the temporary folder."""
        self.tmp.cleanup()

    def runner(self, head: str = COMMIT, names=None, extra: dict | None = None) -> FakeRunner:
        """Return a fake runner whose git answers report ``head`` and ``names``."""
        answers = {
            ("git", "rev-parse", "HEAD"): (0, head + "\n", ""),
            ("git", "ls-files", "-z"): (0, listing(sorted(FILES) if names is None else names), ""),
        }
        answers.update(extra or {})
        return FakeRunner(answers)


class Positive(Fixture):
    def test_verify_passes(self) -> None:
        """A checkout that matches the pin passes."""
        fetch.verify(self.checkout, self.pin, self.runner())

    def test_build_pin_order_and_bytes(self) -> None:
        """build_pin writes the keys in order and reproduces the committed bytes."""
        built = fetch.build_pin(self.checkout, self.pin, "v0.0.1", COMMIT, "2026-11-30", self.runner())
        self.assertEqual(list(built), ["schema", "name", "repo", "tag", "commit", "license", "reviewed", "files"])
        self.assertEqual(json.dumps(built, indent=2) + "\n", self.pin_file.read_text(encoding="utf-8"))

    def test_cmd_fetch_fresh_order_and_flags(self) -> None:
        """A fresh fetch clones, checks out the pin, verifies, builds the venv and installs with hashes only."""
        clone_into = self.root / "seed"
        self.checkout.rename(clone_into)

        def clone(argv):
            """Stand in for git clone: move the seed checkout to the clone target."""
            pathlib.Path(argv[-1]).parent.mkdir(parents=True, exist_ok=True)
            clone_into.rename(argv[-1])
            return (0, "", "")

        run = self.runner(extra={("git", "clone"): clone})
        fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.heads(), ["git clone --no-checkout", "git config core.autocrlf", "git checkout --detach",
                                       "git rev-parse HEAD", "git ls-files -z", "uv venv " + str(fetch.venv_dir(self.root)),
                                       "uv pip install"])
        install = run.calls[-1][0]
        self.assertIn("--require-hashes", install)
        self.assertEqual(install[install.index("--only-binary") + 1], ":all:")
        self.assertEqual(install[install.index("--python") + 1], str(fetch.venv_python(self.root)))
        self.assertEqual(run.calls[1][0], ["git", "config", "core.autocrlf", "false"])
        self.assertEqual(run.calls[2][0][-1], COMMIT)
        self.assertEqual((self.checkout / ".git" / "info" / "attributes").read_text(encoding="utf-8"), fetch.BYTE_POLICY)

    def test_cmd_fetch_existing_checkout_and_venv(self) -> None:
        """An existing checkout is fetched, not cloned, and an existing venv is reused."""
        fetch.venv_dir(self.root).mkdir(parents=True)
        run = self.runner()
        fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.heads(), ["git fetch --no-tags", "git config core.autocrlf", "git checkout --detach",
                                       "git rev-parse HEAD", "git ls-files -z", "uv pip install"])
        self.assertEqual(run.calls[0][0][-1], COMMIT)

    def test_main_check_and_pin(self) -> None:
        """main runs check and pin; pin rewrites the committed bytes."""
        self.assertEqual(fetch.main(["check"], root=self.root, run=self.runner()), 0)
        out = self.root / "new-pin.json"
        argv = ["pin", "--tag", "v0.0.1", "--commit", COMMIT, "--reviewed", "2026-11-30", "--out", str(out)]
        self.assertEqual(fetch.main(argv, root=self.root, run=self.runner()), 0)
        self.assertEqual(out.read_bytes(), self.pin_file.read_bytes())

    def test_check_listing_clean(self) -> None:
        """A listing of exactly the allow-list, all read-only, has no problems."""
        self.assertEqual(probe.check_listing([(name, True) for name in ALLOW], probe.launch.ALLOW), [])

    def test_parse_call_accepts_allowed(self) -> None:
        """An allowed tool with a JSON object argument is accepted."""
        self.assertEqual(probe.parse_call("audit_ops", '{"action": "scene"}', probe.launch.ALLOW), {"action": "scene"})


def fake_client(tools, result=None, hang=False):
    """Build (session class, params class, stdio_client) stand-ins for the mcp client."""
    calls = []

    class Session:
        def __init__(self, read, write):
            """Accept the stream pair like the mcp ClientSession."""
            pass

        async def __aenter__(self):
            """Enter the session."""
            return self

        async def __aexit__(self, *exc):
            """Leave the session without suppressing errors."""
            return False

        async def initialize(self):
            """Finish the handshake."""
            return None

        async def list_tools(self):
            """Return the scripted tool listing."""
            return types.SimpleNamespace(tools=tools)

        async def call_tool(self, name, arguments):
            """Record the call and return the scripted result."""
            calls.append((name, arguments))
            return result

    class Stdio:
        def __init__(self, params):
            """Keep the server parameters."""
            self.params = params

        async def __aenter__(self):
            """Return the stream pair, after a 30 s hang when ``hang`` is set."""
            if hang:
                await asyncio.sleep(30)
            return ("read", "write")

        async def __aexit__(self, *exc):
            """Close the streams without suppressing errors."""
            return False

    return (Session, lambda **kw: kw, Stdio), calls


def tool(name, hint=True):
    """Return a listed tool with the given readOnlyHint, or no annotations for None."""
    annotations = None if hint is None else types.SimpleNamespace(readOnlyHint=hint)
    return types.SimpleNamespace(name=name, annotations=annotations)


class ProbeSession(unittest.TestCase):
    def test_clean_listing_calls_tool(self) -> None:
        """A clean listing leads to one call; the report joins its text parts and has a fixed key set."""
        text = types.SimpleNamespace(type="text", text="scene ok")
        result = types.SimpleNamespace(content=[text, types.SimpleNamespace(type="image")], isError=False)
        client, calls = fake_client([tool(name) for name in ALLOW], result)
        report = probe.run_probe(client, "audit_ops", {"action": "scene"}, 5)
        self.assertEqual(calls, [("audit_ops", {"action": "scene"})])
        self.assertEqual((report["ok"], report["result_text"], report["tools"]), (True, "scene ok", ALLOW))
        self.assertEqual(sorted(report), ["arguments", "call", "is_error", "ok", "problems", "result_failed", "result_text", "tools"])

    def test_planted_listing_blocks_call(self) -> None:
        """A listing with run_lua blocks the call and names the extra tool."""
        client, calls = fake_client([tool(name) for name in ALLOW] + [tool("run_lua")])
        report = probe.run_probe(client, "ping_editor", {}, 5)
        self.assertEqual(calls, [])
        self.assertFalse(report["ok"])
        self.assertIn("extra tool run_lua", report["problems"])

    def test_tool_error_is_not_ok(self) -> None:
        """A tool result flagged isError is not ok."""
        result = types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="[ERR] x")], isError=True)
        client, _ = fake_client([tool(name) for name in ALLOW], result)
        report = probe.run_probe(client, "ping_editor", {}, 5)
        self.assertEqual((report["ok"], report["is_error"]), (False, True))

    def call_text(self, text: str) -> dict:
        """Probe one audit_ops call whose result is ``text`` and return the report."""
        result = types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=text)], isError=False)
        client, _ = fake_client([tool(name) for name in ALLOW], result)
        return probe.run_probe(client, "audit_ops", {"action": "scene"}, 5)

    def test_error_tag_in_text_is_not_ok(self) -> None:
        """Text that starts with an upstream error tag fails the call."""
        for text in ("[ERR] fae launcher allows audit_ops actions: scene", "[ERROR]\nlua failed", "  [BLOCKED] off"):
            report = self.call_text(text)
            self.assertEqual((report["ok"], report["is_error"], report["result_failed"]), (False, False, True), text)

    def test_bridge_timeout_text_is_not_ok(self) -> None:
        # The first live audit (2026-11-30 22:24, poller not armed) returned these shapes with ok true.
        """Upstream no-answer sentences fail the call."""
        for text in ("No response within 120s. Is ge_mcp_poller.lua loaded?",
                     "[OK]\nNo response within 30s. Is the loop playing?",
                     "Bridge not responding (checked for 5s). Open GIANTS Editor, then ping again.",
                     "Bridge not answering; cannot verify a save. No response within 6s.",
                     "Could not get the scene filename from the editor.\n[lua error]"):
            self.assertFalse(self.call_text(text)["ok"], text)

    def test_ok_text_mentioning_tags_stays_ok(self) -> None:
        """Tags or sentences that are not at a line start leave the call ok."""
        for text in ("[OK]\nscene audit: 2 nodes", "lists [ERR] lines later", "No response within reach",
                     "pong from GIANTS Editor", "a Bridge not responding note mid-line", ""):
            report = self.call_text(text)
            self.assertEqual((report["ok"], report["result_failed"]), (True, False), text)

    def test_timeout_reported(self) -> None:
        """A session that hangs before the listing ends on the deadline."""
        client, _ = fake_client([], hang=True)
        report = probe.run_probe(client, None, {}, 1)
        self.assertEqual(report["problems"], ["timeout after 1 s"])
        self.assertFalse(report["ok"])

    def test_timeout_after_listing_keeps_listing(self) -> None:
        """A call that hangs ends on the deadline and keeps the listing in the report."""
        class Slow:
            content, isError = [], False

        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class SlowSession(session_cls):
            async def call_tool(self, name, arguments):
                """Hang past the deadline."""
                await asyncio.sleep(30)
                return Slow()

        report = probe.run_probe((SlowSession, params, stdio), "ping_editor", {}, 1)
        self.assertEqual((report["problems"], report["tools"]), (["timeout after 1 s"], ALLOW))

    def test_group_failure_names_leaves(self) -> None:
        """A nested exception group is reported by its leaf errors."""
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class Broken(session_cls):
            async def initialize(self):
                """Fail with a nested exception group."""
                raise ExceptionGroup("task group", [ExceptionGroup("inner", [OSError("pipe closed")])])

        report = probe.run_probe((Broken, params, stdio), None, {}, 5)
        self.assertEqual(report["problems"], ["session failed: OSError: pipe closed"])
        self.assertFalse(report["ok"])

    def test_group_with_interrupt_is_raised(self) -> None:
        """A group holding a KeyboardInterrupt is raised, not reported."""
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class Interrupted(session_cls):
            async def initialize(self):
                """Fail with a group that holds a KeyboardInterrupt."""
                raise BaseExceptionGroup("task group", [KeyboardInterrupt()])

        with self.assertRaises(BaseExceptionGroup):
            probe.run_probe((Interrupted, params, stdio), None, {}, 5)

    def test_session_params(self) -> None:
        """The probe starts the launcher with the venv python under -I."""
        seen = {}
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, _, stdio = client

        def params(**kw):
            """Record the server parameters and return them."""
            seen.update(kw)
            return kw

        report = probe.run_probe((session_cls, params, stdio), None, {}, 5)
        self.assertTrue(report["ok"])
        self.assertEqual(seen["command"], str(fetch.venv_python(ROOT)))
        self.assertEqual(seen["args"], ["-I", str(ROOT / "tools" / "ge_mcp" / "launch.py")])


class Negative(Fixture):
    def test_verify_refuses_drift(self) -> None:
        """Another HEAD, an extra tracked file or a missing one is refused and named."""
        extra = sorted(FILES) + ["ge_mcp/evil.py"]
        missing = sorted(FILES)[1:]
        for label, run, needle in (
            ("head", self.runner(head=OTHER), OTHER),
            ("extra", self.runner(names=extra), "ge_mcp/evil.py"),
            ("missing", self.runner(names=missing), "missing ['LICENSE']"),
        ):
            with self.subTest(case=label), self.assertRaises(fetch.FetchError) as caught:
                fetch.verify(self.checkout, self.pin, run)
            self.assertIn(needle, str(caught.exception))

    def test_verify_refuses_changed_bytes(self) -> None:
        """A tracked file whose bytes differ from the pin is refused."""
        (self.checkout / "ge_mcp" / "tools" / "core.py").write_text("def ping_editor():\n    return 2\n", encoding="utf-8")
        with self.assertRaises(fetch.FetchError):
            fetch.verify(self.checkout, self.pin, self.runner())

    def test_fetch_rematerializes_once_then_refuses(self) -> None:
        """A checkout still off the pin after one rematerialization is refused; the retry is named on stderr."""
        (self.checkout / "ge_mcp" / "tools" / "core.py").write_bytes(b"def ping_editor():\r\n    return 1\r\n")
        fetch.venv_dir(self.root).mkdir(parents=True)
        run = self.runner()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaisesRegex(fetch.FetchError, "checkout differs from the pin"):
            fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.heads(), ["git fetch --no-tags", "git config core.autocrlf", "git checkout --detach",
                                       "git rev-parse HEAD", "git ls-files -z", "git rm -r", "git reset -q",
                                       "git rev-parse HEAD", "git ls-files -z"])
        self.assertIn("rematerializing", err.getvalue())

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a non-root POSIX user: root lists any folder")
    def test_unlistable_folder_refused(self) -> None:
        """A folder that can be entered but not listed is refused; os.walk would skip its children silently."""
        folder = self.checkout / "ge_mcp"
        (folder / "evil.py").write_text("planted\n", encoding="utf-8")
        mode = folder.stat().st_mode
        folder.chmod(0o111)
        try:
            with self.assertRaisesRegex(pinlib.PinError, "cannot list ge_mcp"):
                pinlib.verify_tree(self.checkout, self.pin)
        finally:
            folder.chmod(mode)

    def test_git_failure_carries_stderr(self) -> None:
        """A failed git call is refused with its stderr."""
        run = self.runner(extra={("git", "rev-parse", "HEAD"): (128, "", "fatal: not a git repository")})
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_check(self.root, run)
        self.assertIn("fatal: not a git repository", str(caught.exception))

    def test_runner_exceptions_wrapped(self) -> None:
        """A timeout or a missing git becomes a FetchError."""
        def boom(exc):
            """Return an answer that raises ``exc``."""
            def answer(argv):
                """Raise the planted exception."""
                raise exc
            return answer

        for exc in (subprocess.TimeoutExpired(["git"], 300), FileNotFoundError("git")):
            run = self.runner(extra={("git", "rev-parse", "HEAD"): boom(exc)})
            with self.subTest(exc=type(exc).__name__), self.assertRaises(fetch.FetchError):
                fetch.cmd_check(self.root, run)

    def test_pin_and_check_refusals(self) -> None:
        """pin refuses another or malformed commit and writes nothing; check needs a checkout."""
        with self.assertRaises(fetch.FetchError):
            fetch.cmd_pin(self.root, "v0.0.1", OTHER, "2026-11-30", self.root / "x.json", self.runner())
        with self.assertRaises(fetch.FetchError):
            fetch.cmd_pin(self.root, "v0.0.1", "-c core.x", "2026-11-30", self.root / "x.json", self.runner())
        self.assertFalse((self.root / "x.json").exists())
        self.checkout.rename(self.root / "moved")
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_check(self.root, self.runner())
        self.assertIn("run fetch first", str(caught.exception))

    def test_read_pin_refuses_bad_fields(self) -> None:
        """A pin with an option-like or upper-case commit or a non-https repo is refused."""
        for field, value in (("commit", "-c evil"), ("commit", COMMIT.upper()), ("repo", "http://example.invalid/x")):
            pin = dict(self.pin, **{field: value})
            self.pin_file.write_text(json.dumps(pin), encoding="utf-8")
            with self.subTest(field=field, value=value), self.assertRaises(fetch.FetchError):
                fetch.read_pin(self.root)

    def test_main_returns_2_on_failure(self) -> None:
        """main exits 2 when check fails."""
        self.assertEqual(fetch.main(["check"], root=self.root, run=self.runner(head=OTHER)), 2)

    def test_check_listing_flags(self) -> None:
        """Extra, missing, duplicate and not-read-only tools are each named."""
        clean = [(name, True) for name in ALLOW]
        cases = {
            "run_lua": (clean + [("run_lua", True)], "extra tool run_lua"),
            "giants": (clean + [("list_foliage_layers", True)], "extra tool list_foliage_layers"),
            "missing": (clean[1:], f"missing tool {ALLOW[0]}"),
            "false": (clean[:-1] + [(ALLOW[-1], False)], f"{ALLOW[-1]}: readOnlyHint is False, not true"),
            "none": (clean[:-1] + [(ALLOW[-1], None)], f"{ALLOW[-1]}: readOnlyHint is None, not true"),
            "duplicate": (clean + [clean[0]], "duplicate tool names in the listing"),
        }
        for label, (tools, problem) in cases.items():
            with self.subTest(case=label):
                self.assertIn(problem, probe.check_listing(tools, probe.launch.ALLOW))

    def test_parse_call_refusals(self) -> None:
        """Off-list tools and arguments that are not a JSON object are refused."""
        for name, args in (("run_lua", "{}"), ("read_script", "{}"), ("ping_editor", "[]"), ("ping_editor", "not json")):
            with self.subTest(name=name, args=args), self.assertRaises(probe.ProbeError):
                probe.parse_call(name, args, probe.launch.ALLOW)

    def test_probe_main_refuses_before_any_process(self) -> None:
        """Usage errors exit 2 before any client or launcher process starts."""
        with mock.patch.object(probe, "run_probe", side_effect=AssertionError("started")), \
                mock.patch.object(probe, "_mcp_client", side_effect=AssertionError("client")):
            for argv in (["--call", "run_lua"], ["--call", "read_script"], ["--call", "ping_editor", "--args", "[]"],
                         ["--timeout", "0"]):
                with self.subTest(argv=argv):
                    self.assertEqual(probe.main(argv), 2)


class Boundary(Fixture):
    def test_ls_files_nul_edges(self) -> None:
        """ls-files output with or without a final NUL, empty or one NUL parses right."""
        for raw, want in (("a\0b\0", {"a", "b"}), ("a\0b", {"a", "b"}), ("", set()), ("\0", set())):
            run = FakeRunner({("git", "ls-files", "-z"): (0, raw, ""), ("git", "rev-parse", "HEAD"): (0, COMMIT, "")})
            with self.subTest(raw=raw):
                self.assertEqual(fetch.tree_state(self.checkout, run), (COMMIT, want))

    def test_mcp_json_shape(self) -> None:
        """The committed .mcp.json registers only the launcher under -I with the two editor variables."""
        config = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(list(config), ["mcpServers"])
        self.assertEqual(list(config["mcpServers"]), ["ge-mcp"])
        server = config["mcpServers"]["ge-mcp"]
        self.assertEqual(server["type"], "stdio")
        self.assertEqual(server["command"], ".cache/ge-mcp/venv/bin/python")
        self.assertEqual(server["args"], ["-I", "tools/ge_mcp/launch.py"])
        self.assertEqual(server["env"], {"FAE_GE_APPDATA": "${FAE_GE_APPDATA:-}", "FAE_GE_GAME_DIR": "${FAE_GE_GAME_DIR:-}"})

    def test_every_call_has_timeout(self) -> None:
        """Every git and uv call carries a deadline; uv calls carry UV_TIMEOUT."""
        fetch.venv_dir(self.root).mkdir(parents=True)
        run = self.runner()
        fetch.cmd_fetch(self.root, run)
        self.assertTrue(run.calls)
        self.assertTrue(all(timeout > 0 for _, _, timeout in run.calls))
        self.assertEqual({timeout for argv, _, timeout in run.calls if argv[0] == "uv"}, {fetch.UV_TIMEOUT})

    def test_verify_caps_names(self) -> None:
        """A refusal lists at most MAX_NAMES names and counts the rest."""
        extra = sorted(FILES) + [f"x{index:02d}.py" for index in range(11)]
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.verify(self.checkout, self.pin, self.runner(names=extra))
        message = str(caught.exception)
        self.assertIn("x09.py", message)
        self.assertNotIn("x10.py", message)
        self.assertIn("(+1 more)", message)

    def test_leaves_bounded_and_flattened(self) -> None:
        """leaves flattens nested groups and stops below MAX_LEAVES."""
        many = ExceptionGroup("many", [ValueError(str(index)) for index in range(probe.MAX_LEAVES + 50)])
        self.assertEqual(len(probe.leaves(many)), probe.MAX_LEAVES - 1)
        nested = ExceptionGroup("a", [ValueError("1"), ExceptionGroup("b", [KeyError("2")])])
        self.assertEqual([type(leaf) for leaf in probe.leaves(nested)], [ValueError, KeyError])
        self.assertEqual(probe.leaves(ValueError("x"))[0].args, ("x",))

    def test_failure_timeout_edges(self) -> None:
        """failure reports a timeout at the deadline or for a TimeoutError leaf, else one session error."""
        self.assertEqual(probe.failure(ValueError("x"), 5, 5.0), ["timeout after 5 s"])
        self.assertEqual(probe.failure(ValueError("x"), 5, 4.99), ["session failed: ValueError: x"])
        self.assertEqual(probe.failure(ExceptionGroup("g", [TimeoutError()]), 5, 0.1), ["timeout after 5 s"])
        deep = ValueError("leaf")
        for _ in range(probe.MAX_LEAVES + 1):
            deep = ExceptionGroup("g", [deep])
        self.assertEqual(len(probe.failure(deep, 5, 0.1)), 1)
        self.assertTrue(probe.failure(deep, 5, 0.1)[0].startswith("session failed: ExceptionGroup"))

    def test_subprocess_run_real(self) -> None:
        """subprocess_run returns exit code, stdout and stderr of a real process."""
        rc, out, err = fetch.subprocess_run([sys.executable, "-I", "-c", "print('ok')"], self.root, 30)
        self.assertEqual((rc, out, err), (0, "ok\n", ""))


class LineEndings(unittest.TestCase):
    """Real git under a global core.autocrlf=true: the fetched checkout keeps the pinned bytes."""

    def setUp(self) -> None:
        """Build a local LF upstream, a pin over it and a git config that converts line endings."""
        if shutil.which("git") is None:
            self.skipTest("no git on PATH: the line-ending check needs a real git")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        (base / "gitconfig").write_bytes(b"[core]\n\tautocrlf = true\n")
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": str(base),
                    "GIT_CONFIG_GLOBAL": str(base / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        self.upstream = base / "upstream"
        for rel, body in FILES.items():
            (self.upstream / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.upstream / rel).write_bytes(body.encode("utf-8"))
        self.git(["init", "-q", "-b", "main"], self.upstream)
        self.git(["add", "-A"], self.upstream)
        self.git(["-c", "user.name=fae-test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-q", "-m", "fixture"], self.upstream)
        self.root = base / "root"
        (self.root / "tools" / "ge_mcp").mkdir(parents=True)
        pin = make_pin(self.upstream)
        pin["commit"] = self.git(["rev-parse", "HEAD"], self.upstream).strip()
        self.repo = pin["repo"]
        (self.root / "tools" / "ge_mcp" / "pin.json").write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")
        (self.root / "tools" / "ge_mcp" / "requirements.txt").write_text("# lock\n", encoding="utf-8")

    def git(self, args: list[str], cwd: pathlib.Path) -> str:
        """Run one fixture git command under the test config; return stdout."""
        done = subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, timeout=60, check=True)
        return done.stdout

    def runner(self, argv, cwd, timeout):
        """Run git for real with the pin URL pointed at the local upstream; stand in for uv."""
        if argv[0] == "uv":
            return (0, "", "")
        argv = [str(self.upstream) if word == self.repo else word for word in argv]
        done = subprocess.run(argv, cwd=cwd, env=self.env, capture_output=True, text=True, timeout=timeout, check=False)
        return done.returncode, done.stdout, done.stderr

    def test_fresh_fetch_keeps_pinned_bytes(self) -> None:
        """A fresh fetch under core.autocrlf=true passes the byte pin and leaves autocrlf off in the checkout."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        self.assertEqual((checkout / "LICENSE").read_bytes(), FILES["LICENSE"].encode("utf-8"))
        self.assertEqual(self.git(["config", "core.autocrlf"], checkout).strip(), "false")

    def test_converted_cache_is_rematerialized(self) -> None:
        """A cache an earlier fetch checked out with CRLF is rematerialized once, named on stderr, and then passes."""
        checkout = fetch.checkout_dir(self.root)
        checkout.parent.mkdir(parents=True)
        self.git(["clone", "-q", str(self.upstream), str(checkout)], self.root)
        self.assertIn(b"\r\n", (checkout / "LICENSE").read_bytes())
        fetch.venv_dir(self.root).mkdir(parents=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            fetch.cmd_fetch(self.root, self.runner)
        self.assertIn("rematerializing", err.getvalue())
        self.assertEqual((checkout / "LICENSE").read_bytes(), FILES["LICENSE"].encode("utf-8"))


class RealPin(unittest.TestCase):
    """The committed pin is reproduced byte for byte from the real checkout (read-only git queries)."""

    def test_pin_byte_identity(self) -> None:
        """The committed pin is rebuilt byte for byte from the real checkout, which then passes check."""
        checkout = fetch.checkout_dir(ROOT)
        if not (checkout / ".git").exists():
            self.skipTest("no upstream checkout at .cache/ge-mcp/src (run tools/ge_mcp/fetch.py fetch)")
        pin_file = ROOT / "tools" / "ge_mcp" / "pin.json"
        pin = fetch.read_pin(ROOT)
        built = fetch.build_pin(checkout, pin, pin["tag"], pin["commit"], "2026-11-30", fetch.subprocess_run)
        self.assertEqual((json.dumps(built, indent=2) + "\n").encode("utf-8"), pin_file.read_bytes())
        fetch.cmd_check(ROOT, fetch.subprocess_run)


if __name__ == "__main__":
    unittest.main()

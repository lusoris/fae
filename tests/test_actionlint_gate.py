# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the pinned workflow syntax gate and the oracle's credit boundary."""

from __future__ import annotations

import ast
import hashlib
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    import actionlint_gate as gate
    import test_required_triggers as oracle
except ModuleNotFoundError:  # pragma: no cover
    from tests import actionlint_gate as gate  # type: ignore[no-redef]
    from tests import test_required_triggers as oracle  # type: ignore[no-redef]

PR_WORKFLOW = f"on:\n  pull_request:\n{oracle.TYPES}\nconcurrency: {{group: '{oracle.K}'}}\njobs:\n"
REUSE_JOB = "  reuse:\n    name: REUSE lint\n    runs-on: ubuntu-latest\n    steps: [{run: echo ok}]\n"
BASE_JOB = "    runs-on: ubuntu-latest\n    steps: [{run: echo ok}]\n"
BASE_WORKFLOW = "on: push\njobs:\n  build:\n" + BASE_JOB
MATRIX_PREFIX = BASE_WORKFLOW + "    strategy:\n      matrix:\n"


WORKFLOW_FIELDS = '"concurrency", "defaults", "env", "jobs", "name", "on", "permissions", "run-name"'
JOB_FIELDS = (
    '"concurrency", "container", "continue-on-error", "defaults", "env", "environment", "if", '
    '"name", "needs", "outputs", "permissions", "runs-on", "secrets", "services", "snapshot", '
    '"steps", "strategy", "timeout-minutes", "uses", "with"'
)
STRATEGY_FIELDS = '"fail-fast", "matrix", "max-parallel"'
PULL_REQUEST_FIELDS = '"branches", "branches-ignore", "paths", "paths-ignore", "tags", "tags-ignore", "types", "workflows"'
RUNNER_LABELS = (
    "windows-latest", "windows-latest-8-cores", "windows-2025", "windows-2025-vs2026", "windows-2022",
    "windows-11-arm", "ubuntu-slim", "ubuntu-latest", "ubuntu-latest-4-cores", "ubuntu-latest-8-cores",
    "ubuntu-latest-16-cores", "ubuntu-24.04", "ubuntu-24.04-arm", "ubuntu-22.04", "ubuntu-22.04-arm",
    "macos-latest", "macos-latest-xlarge", "macos-latest-large", "macos-26-intel", "macos-26-xlarge",
    "macos-26-large", "macos-26", "macos-15-intel", "macos-15-xlarge", "macos-15-large", "macos-15",
    "macos-14-xlarge", "macos-14-large", "macos-14", "self-hosted", "x64", "arm", "arm64", "linux",
    "macos", "windows", "ubuntu-26.04",
)


def _unknown_key(position: str, key: str, section: str, fields: str) -> str:
    """Spell the pinned unknown-key diagnostic including its ordered field list."""
    return f'{position}: unexpected key "{key}" for "{section}" section. expected one of {fields} [syntax-check]'


# One entry per gate worker the current test started: the worker thread's ident and an event set when its body returns.
_WORKERS: list[tuple[int, threading.Event]] = []


def _tracked(work):
    """Wrap the gate worker body so each worker records its ident on entry and sets its event when the body returns."""
    def run(*args) -> None:
        """Record this worker, run the real body, then mark it finished whatever the body raised."""
        done = threading.Event()
        _WORKERS.append((threading.get_ident(), done))
        try:
            work(*args)
        finally:
            done.set()
    return run


def _named_workers() -> list[threading.Thread]:
    """Return the listed threads named like the gate worker that belong to a worker of this test still running.

    CPython 3.11 and 3.12 may keep a finished dummy thread in threading.enumerate, so a name alone can belong to a
    worker of an earlier call; the ident ties a listed thread to a running worker this test started (`_tracked`)."""
    running = {ident for ident, done in list(_WORKERS) if not done.is_set()}  # bound: workers of one test
    return [thread for thread in threading.enumerate() if thread.name == gate.THREAD_NAME and thread.ident in running]


def _unfinished_workers() -> list[int]:
    """Wait at most five seconds in all for every worker this test started to return; give the idents still running.

    Completion comes from the wrapped worker body (`_tracked`), never from threading.enumerate: the worker is a dummy
    thread, which cannot be joined, and CPython before 3.13 may keep a finished one listed."""
    deadline = time.monotonic() + 5.0
    for _ident, done in list(_WORKERS):  # bound: workers started by one test
        done.wait(timeout=max(0.0, deadline - time.monotonic()))
    return [ident for ident, done in list(_WORKERS) if not done.is_set()]


_POPEN = subprocess.Popen


def _fake_child(returncode: int = 0, stdout: str = "", stderr: str = "") -> mock.Mock:
    """Return a child stub that reports an exit status and its output."""
    child = mock.Mock(spec=_POPEN)
    child.returncode = returncode
    child.communicate.return_value = (stdout, stderr)
    return child


class _GateFixture(unittest.TestCase):
    """Stage a clean workflow, a PATH fixture folder and the gate entry point."""

    def setUp(self) -> None:
        """Stage a clean workflow and reserve an empty directory for PATH fixtures."""
        root = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (root / ".git").mkdir()
        self.folder = root / ".github" / "workflows"
        self.folder.mkdir(parents=True)
        workflow = self.folder / "example.yml"
        workflow.write_text(BASE_WORKFLOW, encoding="utf-8")
        self.files = [workflow]
        self.bin_dir = root / "bin"
        self.bin_dir.mkdir()
        member, self.platform_name, self.digest = gate._binary_details()
        self.entry = self.bin_dir / member
        _WORKERS.clear()
        self.enterContext(mock.patch.object(gate, "_work", _tracked(gate._work)))

    def _lint(self) -> dict[str, list[str]]:
        """Lint the staged workflow using the live runner-label configuration."""
        return gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)


class ActionlintBinaryTest(_GateFixture):
    """Check PATH lookup, verification, private execution and tool diagnostics."""

    def _write_executable(self, path: pathlib.Path, content: bytes) -> None:
        """Write an executable fixture with the supplied bytes."""
        path.write_bytes(content)
        path.chmod(0o755)

    def _link(self, target: pathlib.Path) -> None:
        """Link the PATH fixture to its target or skip if symlinks are unavailable."""
        try:
            self.entry.symlink_to(target)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"cannot create fixture symlink: {error}")

    def _assert_refusal(self, expected: str) -> None:
        """Check the exact PATH diagnostic and forbid subprocess execution."""
        with (mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}),
              mock.patch.object(gate.subprocess, "Popen") as popen,
              self.assertRaises(gate.ActionlintUnavailable) as raised):
            self._lint()
        self.assertEqual(str(raised.exception), expected)
        popen.assert_not_called()

    def _mismatch(self, resolved: pathlib.Path, content: bytes) -> str:
        """Spell the exact digest mismatch for the named fixture bytes."""
        actual = hashlib.sha256(content).hexdigest()
        return (
            f"actionlint 1.7.12 checksum mismatch for PATH entry {self.entry} resolved to {resolved} "
            f"on {self.platform_name} (expected {self.digest}, got {actual}). {self._install_hint}"
        )

    _install_hint = (
        "Install the actionlint 1.7.12 release binary, for example with mise as aqua:rhysd/actionlint@1.7.12 "
        "with its install folder (not the mise shim, which resolves to mise itself) on PATH, "
        "or the binary from the v1.7.12 release archive (a Go-built actionlint does not carry the release digest)."
    )

    def test_pinned_path_binary_lints_a_clean_workflow(self) -> None:
        """Run the pinned PATH release binary against a clean workflow."""
        with mock.patch.object(gate.subprocess, "Popen", wraps=subprocess.Popen) as popen:
            self.assertEqual(self._lint(), {})
            popen.assert_called_once()
        self.assertEqual(_unfinished_workers(), [])

    def test_pinned_symlink_runs_a_private_copy_and_removes_it(self) -> None:
        """Follow a symlink to the release binary and discard the private copy after lint."""
        entry = shutil.which("actionlint")
        self.assertIsNotNone(entry)
        target = pathlib.Path(os.path.realpath(entry))
        self._link(target)
        created = []
        make = tempfile.mkdtemp

        def record(**kwargs) -> str:
            """Create the private directory and remember where it landed."""
            created.append(make(**kwargs))
            return created[-1]

        with (mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}),
              mock.patch.object(gate.subprocess, "Popen", wraps=subprocess.Popen) as popen,
              mock.patch.object(gate.tempfile, "mkdtemp", side_effect=record) as temporary):
            self.assertEqual(self._lint(), {})
        popen.assert_called_once()
        temporary.assert_called_once_with(dir=os.path.realpath(tempfile.gettempdir()))
        copy = pathlib.Path(popen.call_args.args[0][0])
        self.assertEqual(copy.parent, pathlib.Path(created[0]))
        self.assertEqual(copy.name, self.entry.name)
        self.assertNotIn(copy, (self.entry, target))
        self.assertFalse(copy.parent.exists())

    def test_wrong_digest_names_entry_and_digests_without_running(self) -> None:
        """Reject a different executable found on PATH before execution."""
        content = b"other binary"
        self._write_executable(self.entry, content)
        self._assert_refusal(self._mismatch(self.entry, content))

    def test_shim_mismatch_names_the_resolved_target(self) -> None:
        """Report both the shim entry and the executable it resolves to."""
        content = b"mise fixture"
        target = self.bin_dir / ("mise" + self.entry.suffix)
        self._write_executable(target, content)
        self._link(target)
        self._assert_refusal(self._mismatch(target, content))

    def test_missing_path_binary_names_the_install_prerequisite(self) -> None:
        """Reject a missing binary with the install hint and without execution."""
        self._assert_refusal(f"actionlint 1.7.12 is not on PATH. {self._install_hint}")

    def test_binary_size_limit_refuses_one_byte_over_and_checks_digest_at_limit(self) -> None:
        """Refuse five bytes at a four-byte cap while hashing exactly four bytes."""
        with mock.patch.object(gate, "MAX_BINARY_BYTES", 4):
            self._write_executable(self.entry, b"12345")
            self._assert_refusal(f"actionlint 1.7.12 binary {self.entry} exceeds 4 bytes")
            content = b"1234"
            self._write_executable(self.entry, content)
            self._assert_refusal(self._mismatch(self.entry, content))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is unavailable")
    def test_fifo_is_opened_nonblocking_and_refused(self) -> None:
        """Reject a FIFO after a nonblocking open, with no writer or read."""
        os.mkfifo(self.entry, 0o755)
        open_file = os.open

        def open_fifo(path, flags):
            """Check the flags before opening the FIFO so a regression cannot block."""
            if hasattr(os, "O_NONBLOCK"):
                self.assertEqual(flags & os.O_NONBLOCK, os.O_NONBLOCK)
            return open_file(path, flags)

        with (mock.patch.object(gate.os, "open", side_effect=open_fifo) as open_mock,
              mock.patch.object(gate.os, "read", wraps=os.read) as read):
            self._assert_refusal(f"actionlint 1.7.12 binary {self.entry} is not a regular file")
        open_mock.assert_called_once()
        read.assert_not_called()

    def test_read_error_names_path_and_closes_descriptor(self) -> None:
        """Report a descriptor read failure and close the opened file."""
        self._write_executable(self.entry, b"fixture")
        error = OSError("fixture read error")
        with (mock.patch.object(gate.os, "read", side_effect=error) as read,
              mock.patch.object(gate.os, "close", wraps=os.close) as close):
            self._assert_refusal(f"actionlint 1.7.12 could not read binary {self.entry}: fixture read error")
        read.assert_called_once()
        close.assert_called_once_with(read.call_args.args[0])

    def test_write_error_survives_stream_close_error_and_closes_descriptor_once(self) -> None:
        """Keep the stream write error when closing the stream raises OSError, and close the descriptor once."""
        write_error = OSError("fixture write error")
        close_error = OSError("fixture stream close error")
        real_fdopen = os.fdopen
        stream_closes = []

        def open_failing_stream(*args, **kwargs):
            """Wrap the real stream so write fails and close fails after releasing the wrapper."""
            stream = real_fdopen(*args, **kwargs)
            real_close = stream.close

            def fail_close() -> None:
                """Release the buffered stream and raise the planted close OSError."""
                stream_closes.append(True)
                real_close()
                raise close_error

            self.enterContext(mock.patch.object(stream, "write", side_effect=write_error))
            self.enterContext(mock.patch.object(stream, "close", side_effect=fail_close))
            return stream

        with (mock.patch.object(gate.os, "fdopen", side_effect=open_failing_stream) as fdopen_call,
              mock.patch.object(gate.os, "close", wraps=os.close) as close_fd,
              self.assertRaises(OSError) as raised):
            gate._write_binary(self.entry, b"verified")
        self.assertIs(raised.exception, write_error)
        self.assertIsNone(write_error.__context__)
        self.assertEqual(len(stream_closes), 1)
        fd = fdopen_call.call_args.args[0]
        fdopen_call.assert_called_once_with(fd, "wb", closefd=False)
        close_fd.assert_called_once_with(fd)

    def test_swapping_the_path_file_does_not_change_the_verified_copy(self) -> None:
        """Replace the PATH executable at subprocess startup and inspect the copy."""
        content = b"verified fixture"
        self._write_executable(self.entry, content)
        replacement = self.bin_dir / "replacement"
        self._write_executable(replacement, b"changed fixture")
        system, machine = self.platform_name.split("/")
        digests = {(system, machine): (self.entry.name, hashlib.sha256(content).hexdigest())}

        def start_copy(command, **_kwargs):
            """Replace the original and read only enough bytes to verify the copy."""
            replacement.replace(self.entry)
            with pathlib.Path(command[0]).open("rb") as stream:
                self.assertEqual(stream.read(len(content) + 1), content)
            return _fake_child()

        with (mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}),
              mock.patch.dict(gate.BINARY_DIGESTS, digests),
              mock.patch.object(gate.subprocess, "Popen", side_effect=start_copy) as popen):
            self.assertEqual(self._lint(), {})
        popen.assert_called_once()

    def test_gate_imports_no_network_archive_or_worker_modules(self) -> None:
        """Refuse imports of transport, archive and queue modules; _thread and threading serve the deadline worker."""
        limit = 64 * 1024
        with pathlib.Path(gate.__file__).open("rb") as stream:
            source = stream.read(limit + 1)
        self.assertLessEqual(len(source), limit)
        nodes = ast.walk(ast.parse(source))
        prohibited = {"urllib", "http", "tarfile", "zipfile", "queue"}
        for _ in range(limit):
            node = next(nodes, None)
            if node is None:
                break
            if isinstance(node, ast.Import):
                for alias in node.names[:limit]:
                    self.assertNotIn(alias.name.partition(".")[0], prohibited)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn(node.module.partition(".")[0], prohibited)
        else:
            self.fail("actionlint_gate.py exceeds the AST walk limit")

    def test_unsupported_platform_names_its_system_and_cpu(self) -> None:
        """Fail before any PATH lookup on an unsupported platform."""
        with (mock.patch.object(gate.platform, "system", return_value="FreeBSD"),
              mock.patch.object(gate.platform, "machine", return_value="riscv64"),
              mock.patch.object(gate.shutil, "which") as which,
              self.assertRaises(gate.ActionlintUnavailable) as raised):
            self._lint()
        self.assertEqual(str(raised.exception), "actionlint 1.7.12 is unavailable for FreeBSD/riscv64")
        which.assert_not_called()

    def test_process_failures_report_rc_and_first_stderr_line(self) -> None:
        """Distinguish a tool failure from malformed or unassignable findings at rc 1."""
        cases = (
            (2, "", "actionlint 1.7.12 rc 2: first"),
            (1, "not json", "actionlint 1.7.12 rc 1, invalid JSON findings: first"),
            (1, "[]", "actionlint 1.7.12 rc 1, invalid JSON findings: first"),
            (1, '[{"filepath":"other.yml","line":1,"column":1,"message":"m","kind":"k"}]',
             "actionlint 1.7.12 rc 1, invalid JSON findings: first"),
        )
        with (mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}),
              mock.patch.object(gate.shutil, "which", return_value=str(self.entry)),
              mock.patch.object(gate, "_verified_binary", return_value=b"")):
            for rc, stdout, expected in cases:
                with self.subTest(rc=rc, stdout=stdout):
                    child = _fake_child(rc, stdout, "first\nsecond\n")
                    with (mock.patch.object(gate.subprocess, "Popen", return_value=child),
                          self.assertRaises(gate.ActionlintUnavailable) as raised):
                        gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
                    self.assertEqual(str(raised.exception), expected)
                    timeout = child.communicate.call_args.kwargs.get("timeout")
                    self.assertTrue(0.0 < timeout <= gate.ACTIONLINT_TIMEOUT_S, timeout)

    def test_process_timeout_reports_execution_failure(self) -> None:
        """Keep the expired command and the 30-second execution deadline in the fault."""
        expired = subprocess.TimeoutExpired("actionlint", gate.ACTIONLINT_TIMEOUT_S)
        child = _fake_child()
        child.communicate.side_effect = [expired, ("", "")]
        with (mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}),
              mock.patch.object(gate.shutil, "which", return_value=str(self.entry)),
              mock.patch.object(gate, "_verified_binary", return_value=b""),
              mock.patch.object(gate.subprocess, "Popen", return_value=child),
              self.assertRaises(gate.ActionlintUnavailable) as raised):
            gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
        self.assertEqual(child.method_calls, [
            mock.call.communicate(timeout=child.communicate.call_args_list[0].kwargs["timeout"]),
            mock.call.kill(), mock.call.communicate(timeout=gate.CLEANUP_TIMEOUT_S),
        ])
        self.assertLessEqual(child.communicate.call_args_list[0].kwargs["timeout"], 30.0)
        self.assertEqual(str(raised.exception),
                         "actionlint 1.7.12 execution failed: Command 'actionlint' timed out after 30.0 seconds")


class _StubbedGate(_GateFixture):
    """Replace every blocking gate step with a stub, keeping the real worker thread."""

    CONTENT = b"fixture bytes"

    def setUp(self) -> None:
        """Stub lookup, read, copy and process start, and pin the digest of the fixture bytes."""
        super().setUp()
        system, machine = self.platform_name.split("/")
        digests = {(system, machine): (self.entry.name, hashlib.sha256(self.CONTENT).hexdigest())}
        self.enterContext(mock.patch.dict(gate.BINARY_DIGESTS, digests))
        self.which = self.enterContext(mock.patch.object(gate.shutil, "which", return_value=str(self.entry)))
        self.read = self.enterContext(mock.patch.object(gate, "_read_binary", return_value=self.CONTENT))
        self.write = self.enterContext(mock.patch.object(gate, "_write_binary", wraps=gate._write_binary))
        self.child = _fake_child()
        self.popen = self.enterContext(mock.patch.object(gate.subprocess, "Popen", return_value=self.child))

    def _assert_unavailable(self, expected: str) -> None:
        """Lint the staged workflow and require the exact refusal text."""
        with self.assertRaises(gate.ActionlintUnavailable) as raised:
            self._lint()
        self.assertEqual(str(raised.exception), expected)


class ActionlintDeadlineTest(_StubbedGate):
    """One absolute deadline covers every step, and an abandoned worker cleans up."""

    def setUp(self) -> None:
        """Shorten the deadline and release any blocked stub before the worker is joined."""
        super().setUp()
        self.enterContext(mock.patch.object(gate, "ACTIONLINT_TIMEOUT_S", 0.2))
        self.release = threading.Event()
        self.entered = threading.Event()
        self.entered_at = 0.0
        self.addCleanup(self._join_worker)
        self.addCleanup(self.release.set)

    def _join_worker(self) -> None:
        """Require the worker thread to be gone within five seconds."""
        self.assertEqual(_unfinished_workers(), [])

    def _blocker(self, value):
        """Return a stub that records its entry, waits for the release event (at most ten seconds), then returns value."""
        def block(*_args, **_kwargs):
            """Signal entry, then block until the test releases the worker."""
            self.entered_at = time.monotonic()
            self.entered.set()
            self.release.wait(timeout=10.0)
            return value
        return block

    def _window_opens_at_entry(self) -> None:
        """Start the 0.2 s window only after the stalled stub has been entered, waiting at most five seconds for it.

        The real steps before the stub (root walk, mkdtemp, copy) then cannot
        spend the window, so the stage text and the bound do not depend on load.
        """
        entered = self.entered

        class _EntryGatedDone(threading.Event):
            """Done event whose deadline wait first waits, bounded, for the stub to be entered."""

            def wait(self, timeout=None) -> bool:
                """Wait for entry, then for the fresh window; ignore the absolute timeout."""
                entered.wait(timeout=5.0)
                return super().wait(timeout=gate.ACTIONLINT_TIMEOUT_S)

        class _EntryGatedCall(gate._Call):
            """Call state with the entry-gated done event."""

            def __init__(self, deadline: float) -> None:
                """Build the plain call state and swap in the gated done event."""
                super().__init__(deadline)
                self.done = _EntryGatedDone()

        self.enterContext(mock.patch.object(gate, "_Call", _EntryGatedCall))

    def _assert_deadline(self, stage: str, *, absolute: bool = False) -> None:
        """Require the exact deadline text for the stage within the window plus two seconds.

        The window opens at stub entry; absolute=True keeps the unpatched absolute deadline
        measured from the call, which only holds for a stub reached with no real step before it.
        """
        if not absolute:
            self._window_opens_at_entry()
        start = time.monotonic()
        self._assert_unavailable(f"actionlint 1.7.12 did not finish {stage} within 0.2 s")
        self.assertTrue(self.entered.is_set())
        self.assertLess(time.monotonic() - (start if absolute else self.entered_at), 2.2)
        self.assertEqual(len(_named_workers()), 1)

    def _finish_worker(self) -> None:
        """Release the blocked stub and wait for the worker to exit."""
        self.release.set()
        self.assertEqual(_unfinished_workers(), [])

    def test_stalled_lookup_names_its_stage(self) -> None:
        """Return at the deadline while PATH lookup blocks, then stop the worker before the read."""
        self.which.side_effect = self._blocker(str(self.entry))
        self._assert_deadline("PATH lookup", absolute=True)
        self._finish_worker()
        self.read.assert_not_called()
        self.write.assert_not_called()
        self.popen.assert_not_called()

    def test_stalled_read_names_its_stage_and_never_copies(self) -> None:
        """Return at the deadline while the binary read blocks, then never copy or start."""
        self.read.side_effect = self._blocker(self.CONTENT)
        self._assert_deadline("binary read")
        self._finish_worker()
        self.write.assert_not_called()
        self.popen.assert_not_called()

    def test_stalled_copy_names_its_stage_and_removes_the_directory(self) -> None:
        """Return at the deadline while the copy blocks, then remove the directory it received."""
        received = []
        block = self._blocker(None)

        def stall(path, data) -> None:
            """Remember the copy target and block."""
            received.append(path.parent)
            self.assertTrue(path.parent.is_dir())
            block()

        self.write.side_effect = stall
        self._assert_deadline("binary copy")
        self._finish_worker()
        self.assertEqual(len(received), 1)
        self.assertFalse(received[0].exists())
        self.popen.assert_not_called()

    def test_stalled_start_names_execution_and_kills_the_late_child(self) -> None:
        """Return at the deadline while the process start blocks, then kill the child it returns."""
        self.popen.side_effect = self._blocker(self.child)
        self._assert_deadline("execution")
        self._finish_worker()
        self.child.kill.assert_called_once_with()
        self.popen.assert_called_once()

    def test_stalled_output_kills_the_published_child_from_the_caller(self) -> None:
        """Kill a running child at the deadline and return before the worker collects output."""
        killed = threading.Event()
        self.child.kill.side_effect = killed.set
        self.child.communicate.side_effect = self._blocker(("", ""))
        self._assert_deadline("execution")
        self.assertTrue(killed.is_set())
        self._finish_worker()
        self.child.kill.assert_called_once_with()

    def test_deadline_text_follows_the_current_stage(self) -> None:
        """Name the stage reached in the deadline error."""
        self.which.side_effect = self._blocker(str(self.entry))
        self._assert_deadline("PATH lookup")
        self._finish_worker()

    def test_whole_second_limit_prints_without_a_decimal_point(self) -> None:
        """Report a 30.0 s limit as `30 s` from the gate itself.

        The expired wait is simulated, so no test waits 30 s."""
        entered = self.entered

        class _ExpiredDone(threading.Event):
            """Done event whose deadline wait reports expiry once the stalled stub has been entered."""

            def wait(self, timeout=None) -> bool:
                """Wait (at most five seconds) for stub entry, then report whether the worker already finished."""
                entered.wait(timeout=5.0)
                return self.is_set()

        class _ExpiredCall(gate._Call):
            """Call state with the expiring done event."""

            def __init__(self, deadline: float) -> None:
                """Build the plain call state and swap in the expiring done event."""
                super().__init__(deadline)
                self.done = _ExpiredDone()

        self.which.side_effect = self._blocker(str(self.entry))
        with mock.patch.object(gate, "ACTIONLINT_TIMEOUT_S", 30.0), mock.patch.object(gate, "_Call", _ExpiredCall):
            self._assert_unavailable("actionlint 1.7.12 did not finish PATH lookup within 30 s")
        self.release.set()
        self.assertEqual(_unfinished_workers(), [])

    def test_worker_exception_is_reraised_unchanged(self) -> None:
        """Hand an unexpected worker exception to the caller as the same object."""
        failure = MemoryError("planted worker failure")
        self.read.side_effect = failure
        with self.assertRaises(MemoryError) as raised:
            self._lint()
        self.assertIs(raised.exception, failure)
        self.assertEqual(_unfinished_workers(), [])

    def test_stalled_root_check_names_the_temporary_directory_check(self) -> None:
        """Return at the deadline while the temp-root check blocks, then stop before mkdtemp and the copy."""
        real = gate._trusted_temp_root
        block = self._blocker(None)

        def stall() -> str:
            """Block, then return the real checked root."""
            block()
            return real()

        with mock.patch.object(gate, "_trusted_temp_root", side_effect=stall):
            self._assert_deadline("temporary directory check")
            self._finish_worker()
        self.write.assert_not_called()
        self.popen.assert_not_called()

    def test_stalled_mkdtemp_names_the_temporary_directory_check_and_removes_the_directory(self) -> None:
        """Return at the deadline while mkdtemp blocks, then remove the directory it creates late."""
        real = tempfile.mkdtemp
        made = []
        block = self._blocker(None)

        def stall(*args, **kwargs) -> str:
            """Block, then create and remember the real directory."""
            block()
            made.append(real(*args, **kwargs))
            return made[-1]

        with mock.patch.object(gate.tempfile, "mkdtemp", side_effect=stall):
            self._assert_deadline("temporary directory check")
            self._finish_worker()
        self.assertEqual(len(made), 1)
        self.assertFalse(os.path.exists(made[0]))
        self.write.assert_not_called()
        self.popen.assert_not_called()

    def test_stalled_removal_names_cleanup_and_still_removes_the_directory_after_release(self) -> None:
        """Report the cleanup stage while rmtree blocks after a clean run, then finish the removal."""
        real = shutil.rmtree
        removed = []
        block = self._blocker(None)

        def stall(directory, *args, **kwargs) -> None:
            """Remember the directory, block, then remove it for real."""
            removed.append(directory)
            self.assertTrue(os.path.isdir(directory))
            block()
            real(directory, *args, **kwargs)

        with mock.patch.object(gate.shutil, "rmtree", side_effect=stall):
            self._assert_deadline("cleanup")
            self._finish_worker()
        self.assertEqual(len(removed), 1)
        self.assertFalse(os.path.exists(removed[0]))
        self.popen.assert_called_once()

    def test_stalled_bootstrap_returns_at_the_deadline_without_a_worker(self) -> None:
        """Return at the deadline naming the worker start stage while thread bootstrap has not run."""
        real = gate._thread.start_new_thread
        finished = threading.Event()

        def slow_start(function, args):
            """Start a real thread whose body waits for the release before running the worker."""
            def bootstrap() -> None:
                """Delay the worker, run it, then report that it returned."""
                self.release.wait(timeout=10.0)
                function(*args)
                finished.set()
            return real(bootstrap, ())

        self.addCleanup(lambda: self.assertTrue(finished.wait(timeout=5.0)))
        self.addCleanup(self.release.set)
        start = time.monotonic()
        with mock.patch.object(gate._thread, "start_new_thread", side_effect=slow_start):
            self._assert_unavailable("actionlint 1.7.12 did not finish worker start within 0.2 s")
        self.assertLess(time.monotonic() - start, 2.2)
        self.assertEqual(_named_workers(), [])
        self.release.set()
        self.assertTrue(finished.wait(timeout=5.0))
        self.assertEqual(_unfinished_workers(), [])
        for stub in (self.which, self.read, self.write, self.popen):
            stub.assert_not_called()

    def test_thread_start_failure_is_unavailable_without_a_stage(self) -> None:
        """Turn a RuntimeError from the thread start into a stage-free refusal and run nothing."""
        with mock.patch.object(gate._thread, "start_new_thread", side_effect=RuntimeError("can't start new thread")):
            self._assert_unavailable("actionlint 1.7.12 could not start its worker thread: can't start new thread")
        self.assertEqual(_named_workers(), [])
        for stub in (self.which, self.read, self.write, self.popen):
            stub.assert_not_called()

    def test_other_thread_start_errors_propagate_unchanged(self) -> None:
        """Re-raise a non-RuntimeError start failure as the same object."""
        failure = MemoryError("planted start failure")
        with (mock.patch.object(gate._thread, "start_new_thread", side_effect=failure),
              self.assertRaises(MemoryError) as raised):
            self._lint()
        self.assertIs(raised.exception, failure)

    def test_worker_registers_under_its_name_before_any_stage(self) -> None:
        """Find the worker by name from inside the first stage's stub."""
        seen = []

        def look(*_args, **_kwargs) -> str:
            """Record the registered worker names, then return the fixture entry."""
            seen.append([thread.name for thread in _named_workers()])
            return str(self.entry)

        self.which.side_effect = look
        self.assertEqual(self._lint(), {})
        self.assertEqual(seen, [[gate.THREAD_NAME]])
        self.assertEqual(_unfinished_workers(), [])

    def test_a_finished_worker_still_listed_by_name_counts_as_no_worker(self) -> None:
        """A finished dummy thread that CPython 3.11 and 3.12 keep listed under the worker name is no live worker."""
        class _Listed:
            """A thread-list entry left by an earlier call: the worker name and an ident no worker of this test has."""

            name = gate.THREAD_NAME
            ident = 0

        listed = threading.enumerate
        with mock.patch.object(threading, "enumerate", side_effect=lambda: [*listed(), _Listed()]):
            self.assertEqual(_named_workers(), [])
            self.assertEqual(self._lint(), {})
            self.assertEqual(_unfinished_workers(), [])
            self.assertEqual(_named_workers(), [])
        self.assertEqual(len(_WORKERS), 1)

    def test_removal_failure_is_named_without_hiding_the_result(self) -> None:
        """Report a directory that cannot be removed after an otherwise clean run."""
        with mock.patch.object(gate.shutil, "rmtree", side_effect=OSError("planted")) as remove:
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                self._lint()
        directory = remove.call_args.args[0]
        self.assertEqual(str(raised.exception), f"actionlint 1.7.12 could not remove {directory}: planted")
        shutil.rmtree(directory)

    def test_removal_failure_becomes_a_note_on_an_earlier_error(self) -> None:
        """Keep the execution failure and attach the removal failure to it."""
        self.popen.side_effect = OSError("planted start")
        with mock.patch.object(gate.shutil, "rmtree", side_effect=OSError("planted")) as remove:
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                self._lint()
        directory = remove.call_args.args[0]
        self.assertEqual(str(raised.exception), "actionlint 1.7.12 execution failed: planted start")
        self.assertEqual(raised.exception.__notes__, [f"actionlint 1.7.12 could not remove {directory}: planted"])
        shutil.rmtree(directory)


class ActionlintTempRootTest(_StubbedGate):
    """The temporary root and each ancestor must be safe before the private copy is written."""

    def setUp(self) -> None:
        """Create a scratch folder, owned by this user, under the system temporary folder."""
        super().setUp()
        self.base = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        self.leaf = os.path.join(self.base, "leaf")
        os.mkdir(self.leaf)

    def _root(self, folder: str):
        """Point the temporary root at folder."""
        return mock.patch.object(tempfile, "tempdir", folder)

    def _refusal(self, folder: str, reason: str) -> str:
        """Spell the exact refusal for a folder."""
        return f"actionlint 1.7.12 refuses temporary directory {folder}: {reason}"

    def _assert_refused(self, folder: str, reason: str) -> None:
        """Require the exact refusal text and no copy, no process, through the whole gate."""
        with self._root(self.leaf):
            self._assert_unavailable(self._refusal(folder, reason))
        self.write.assert_not_called()
        self.popen.assert_not_called()

    @unittest.skipIf(os.name == "nt", "mode bits are not checked on Windows")
    def test_world_writable_root_without_sticky_bit_is_refused(self) -> None:
        """Refuse mode 0o777, accept 0o1777 and 0o700 for the root itself."""
        sticky = "writable by group or others without the sticky bit"
        os.chmod(self.leaf, 0o777)
        self._assert_refused(self.leaf, sticky)
        for mode in (0o1777, 0o700):
            with self.subTest(mode=oct(mode)):
                os.chmod(self.leaf, mode)
                with self._root(self.leaf):
                    self.assertEqual(gate._trusted_temp_root(), self.leaf)
                    self.assertEqual(self._lint(), {})
                self.assertEqual(self.popen.call_count, 1)
                self.popen.reset_mock()
                self.assertEqual(os.listdir(self.leaf), [])

    @unittest.skipIf(os.name == "nt", "mode bits are not checked on Windows")
    def test_group_writable_root_without_sticky_bit_is_refused(self) -> None:
        """Refuse mode 0o770 and 0o702 as well: group or others, not only others."""
        for mode in (0o770, 0o702):
            with self.subTest(mode=oct(mode)):
                os.chmod(self.leaf, mode)
                self._assert_refused(self.leaf, "writable by group or others without the sticky bit")

    @unittest.skipIf(os.name == "nt", "mode bits are not checked on Windows")
    def test_unsafe_parent_is_refused_by_name_beside_a_safe_leaf(self) -> None:
        """Walk to the ancestors: a 0o700 leaf under a 0o777 parent names the parent."""
        os.chmod(self.leaf, 0o700)
        os.chmod(self.base, 0o777)
        self._assert_refused(self.base, "writable by group or others without the sticky bit")
        os.chmod(self.base, 0o700)
        with self._root(self.leaf):
            self.assertEqual(gate._trusted_temp_root(), self.leaf)

    @unittest.skipIf(os.name == "nt", "ownership is not checked on Windows")
    def test_directory_owned_by_another_user_is_refused(self) -> None:
        """Refuse a directory that os.stat reports under another uid."""
        stat_result = os.stat
        euid = os.geteuid()
        other = euid + 4242

        def foreign(path, *args, **kwargs):
            """Report the scratch leaf as owned by another uid."""
            real = stat_result(path, *args, **kwargs)
            if os.fspath(path) == self.leaf:
                return mock.Mock(st_mode=real.st_mode, st_uid=other)
            return real

        with mock.patch.object(gate.os, "stat", side_effect=foreign):
            self._assert_refused(self.leaf, f"owned by uid {other}, expected 0 or {euid}")

    @unittest.skipIf(os.name == "nt", "directories are not checked on Windows")
    def test_regular_file_root_is_refused(self) -> None:
        """Refuse a regular file named as the temporary root."""
        file = os.path.join(self.base, "file")
        pathlib.Path(file).write_text("x", encoding="utf-8")
        with self._root(file):
            self._assert_unavailable(self._refusal(file, "not a directory"))
        self.write.assert_not_called()
        self.popen.assert_not_called()

    @unittest.skipIf(os.name == "nt", "ancestors are not walked on Windows")
    def test_missing_root_names_the_path_and_the_error(self) -> None:
        """Turn an OSError from os.stat into the unavailable error for that path."""
        missing = os.path.join(self.base, "missing")
        with self._root(missing):
            self._assert_unavailable(
                f"actionlint 1.7.12 could not check temporary directory {missing}: "
                f"[Errno 2] No such file or directory: '{missing}'")
        self.popen.assert_not_called()

    @unittest.skipIf(os.name == "nt", "ancestors are not walked on Windows")
    def test_depth_bound_refuses_one_level_over_and_accepts_the_limit(self) -> None:
        """Check the boundary: the limit passes and one fewer refuses with the patched number."""
        nested = os.path.join(self.base, "a", "b")
        os.makedirs(nested)
        levels = len(pathlib.Path(nested).parts)
        with self._root(nested):
            with mock.patch.object(gate, "MAX_PATH_DEPTH", levels):
                self.assertEqual(gate._trusted_temp_root(), nested)
            with mock.patch.object(gate, "MAX_PATH_DEPTH", levels - 1):
                with self.assertRaises(gate.ActionlintUnavailable) as raised:
                    gate._trusted_temp_root()
        self.assertEqual(str(raised.exception), self._refusal(nested, f"deeper than {levels - 1} levels"))

    @unittest.skipIf(os.name == "nt", "ancestors are not walked on Windows")
    def test_default_depth_bound_is_256_levels(self) -> None:
        """Refuse a root below 256 ancestors with the exact text and keep the constant at 256."""
        self.assertEqual(gate.MAX_PATH_DEPTH, 256)
        deep = self.base + os.sep + os.sep.join("d" * 257)
        try:
            os.makedirs(deep)
        except OSError as error:
            self.skipTest(f"cannot create a deep folder: {error}")
        with self._root(deep):
            self._assert_unavailable(self._refusal(deep, "deeper than 256 levels"))
        self.write.assert_not_called()
        self.popen.assert_not_called()

    def test_windows_skips_the_check_and_returns_the_temporary_folder(self) -> None:
        """Make no stat call on Windows and return tempfile.gettempdir() unchanged."""
        with (self._root(self.leaf), mock.patch.object(gate, "_is_windows", return_value=True),
              mock.patch.object(gate.os, "stat", side_effect=AssertionError("stat on Windows")) as stat_call):
            self.assertEqual(gate._trusted_temp_root(), self.leaf)
        stat_call.assert_not_called()

    def test_platform_predicate_reads_the_system_name(self) -> None:
        """Report Windows only for the Windows system name."""
        for system, expected in (("Windows", True), ("Linux", False), ("Darwin", False)):
            with self.subTest(system=system), mock.patch.object(gate.platform, "system", return_value=system):
                self.assertIs(gate._is_windows(), expected)


class ActionlintWindowsLookupTest(_GateFixture):
    """The Windows member name reaches PATH lookup exactly."""

    def test_lookup_receives_the_exe_member_exactly(self) -> None:
        """Pass actionlint.exe to shutil.which unchanged, so PATHEXT never builds actionlint.EXE."""
        with (mock.patch.object(gate.platform, "system", return_value="Windows"),
              mock.patch.object(gate.platform, "machine", return_value="AMD64"),
              mock.patch.object(gate.shutil, "which", return_value=None) as which,
              self.assertRaises(gate.ActionlintUnavailable) as raised):
            self._lint()
        which.assert_called_once_with("actionlint.exe")
        self.assertTrue(str(raised.exception).startswith("actionlint 1.7.12 is not on PATH. "))
        self.assertEqual(_unfinished_workers(), [])


class ActionlintGrammarTest(unittest.TestCase):
    """Replay grammar failures with the digest-pinned PATH binary."""

    def test_expression_spelling_is_unlisted_in_matrices_and_include_rows(self) -> None:
        """Check both matrix key positions beside a valid include row."""
        baseline = PR_WORKFLOW + REUSE_JOB + "    strategy:\n      matrix:\n        include: [{language: one}]\n"
        contexts = ["REUSE lint"]
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": baseline}, [], contexts), [])
        key = "${{ 'axis' }}"
        for text, line, path in (
            (baseline + f'        "{key}": [one]\n', 13, "matrix"),
            (baseline.replace("language: one", f'language: one, "{key}": one'), 12, "matrix.include[0]"),
        ):
            with self.subTest(path=path):
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": text}, [], contexts), [
                    f"pr.yml:{line}: jobs.reuse.strategy.{path}[{key!r}]: key is outside the required-workflow allow-list",
                    "required checks no workflow holds: REUSE lint",
                ])

    def test_misspelled_activity_type_is_an_actionlint_finding_without_credit(self) -> None:
        """A complete types list with opneed fails lint, so the workflow holds no required check."""
        baseline = PR_WORKFLOW + REUSE_JOB
        contexts = ["REUSE lint"]
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": baseline}, [], contexts), [])
        source = baseline.replace("edited]", "edited, opneed]")
        self.assertNotEqual(source, baseline)
        available = ", ".join(f'"{name}"' for name in (
            "assigned", "auto_merge_disabled", "auto_merge_enabled", "closed", "converted_to_draft",
            "demilestoned", "dequeued", "edited", "enqueued", "labeled", "locked", "milestoned", "opened",
            "ready_for_review", "reopened", "review_request_removed", "review_requested", "synchronize",
            "unassigned", "unlabeled", "unlocked"))
        finding = (f'pr.yml:3:70: invalid activity type "opneed" for "pull_request" Webhook event. '
                   f"available types are {available} [events]")
        self.assertEqual(oracle._staged_workflow_findings({"pr.yml": source}), {"pr.yml": [finding]})
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, [], contexts), [
            finding, "required checks no workflow holds: REUSE lint",
        ])

    def test_required_runner_label_must_decode_as_a_string(self) -> None:
        """Distinguish null, integer and boolean runners from the literal string baseline."""
        baseline = PR_WORKFLOW + REUSE_JOB
        contexts = ["REUSE lint"]
        labels = ", ".join(f'"{label}"' for label in RUNNER_LABELS)
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": baseline}, [], contexts), [])
        for spelling, kind in (("null", "null"), ("1", "integer"), ("true", "boolean")):
            with self.subTest(runner=spelling):
                source = baseline.replace("ubuntu-latest", spelling)
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, [], contexts), [
                    f'pr.yml:8:14: label "{spelling}" is unknown. available labels are {labels}. if it is a custom label '
                    'for self-hosted runner, set list of labels in actionlint.yaml config file [runner-label]',
                    f"pr.yml:8: jobs.reuse.runs-on: {kind} is outside the required-workflow allow-list; "
                    "the schema lists string",
                    "required checks no workflow holds: REUSE lint",
                ])

    def test_group_collision_includes_lint_rejected_and_optional_workflows(self) -> None:
        """Keep each custom-runner finding and register both groups even without required contexts."""
        baseline = PR_WORKFLOW + REUSE_JOB
        build = baseline + "name: Build\n"
        peer = baseline + "name: build\n"
        invalid_runner = peer.replace("ubuntu-latest", "fleet-custom")
        labels = ", ".join(f'"{label}"' for label in RUNNER_LABELS)
        finding = (
            f'b.yml:8:14: label "fleet-custom" is unknown. available labels are {labels}. if it is a custom label '
            'for self-hosted runner, set list of labels in actionlint.yaml config file [runner-label]'
        )
        collision = "a.yml and b.yml: concurrency groups collide for github.workflow 'build'"
        for contexts in ([], ["REUSE lint"]):
            with self.subTest(contexts=contexts):
                self.assertEqual(oracle.required_workflow_faults({"a.yml": build, "b.yml": peer}, [], contexts),
                                 [collision])
                self.assertEqual(oracle.required_workflow_faults({"a.yml": build, "b.yml": invalid_runner}, [], contexts),
                                 [finding, collision])
                distinct = invalid_runner.replace("name: build", "name: Other")
                self.assertEqual(oracle.required_workflow_faults({"a.yml": build, "b.yml": distinct}, [], contexts),
                                 [finding])

    def test_oversized_numeric_filter_key_returns_faults_for_both_workflows(self) -> None:
        """Render a large integer key in both entry points and continue inspecting the next workflow."""
        baseline = PR_WORKFLOW + REUSE_JOB
        contexts = ["REUSE lint"]
        peer = baseline.replace("concurrency:", "  workflow_dispatch:\nconcurrency:")
        self.assertEqual(oracle.required_workflow_faults({"a.yml": baseline}, [], contexts), [])
        for spelling in ("0x10", "0x" + "f" * 4_000):
            with self.subTest(digits=len(spelling) - 2):
                source = baseline.replace(oracle.TYPES, f"{oracle.TYPES}\n    ? {spelling}\n    : [main]")
                decoded_display = "16" if spelling == "0x10" else spelling
                self.assertEqual(oracle.trigger_faults(source, [], "a.yml"), [
                    f"a.yml: pull_request filter {decoded_display} may skip pull requests to ruleset branches",
                ])
                faults = oracle.required_workflow_faults({"a.yml": source, "z.yml": peer}, [], contexts)
                self.assertEqual(faults, [
                    f"a.yml:{_unknown_key('4:7', spelling, 'pull_request', PULL_REQUEST_FIELDS)}",
                    f"a.yml:4: on.pull_request[{spelling!r}]: key is outside the required-workflow allow-list",
                    "z.yml:4: on.workflow_dispatch: key is outside the required-workflow allow-list",
                    "required checks no workflow holds: REUSE lint",
                ])

    def test_dotted_trigger_key_is_reported_as_one_path_component(self) -> None:
        """Use brackets for a dotted key while rendering identifier trigger keys with dots."""
        baseline = PR_WORKFLOW + REUSE_JOB
        contexts = ["REUSE lint"]
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": baseline}, [], contexts), [])
        lint = ('pr.yml:4:3: unknown Webhook event "a.b". see https://docs.github.com/en/actions/reference/'
                'workflows-and-actions/events-that-trigger-workflows#webhook-events '
                'for list of all Webhook event names [events]')
        for key, path, lint_faults in (
            ('"a.b": {}', "on['a.b']", [lint]),
            ("workflow_dispatch:", "on.workflow_dispatch", []),
        ):
            with self.subTest(key=key):
                source = baseline.replace("concurrency:", f"  {key}\nconcurrency:")
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, [], contexts), [
                    *lint_faults,
                    f"pr.yml:4: {path}: key is outside the required-workflow allow-list",
                    "required checks no workflow holds: REUSE lint",
                ])

    def test_local_reusable_workflow_must_exist_at_the_staged_path(self) -> None:
        """Refuse the required caller even when actionlint can resolve the staged callee."""
        caller = PR_WORKFLOW + REUSE_JOB + "  call:\n    uses: ./.github/workflows/missing.yml\n    permissions: {}\n"
        callee = f"on: workflow_call\nconcurrency: {{group: '{oracle.K}'}}\njobs:\n  inner:\n" + BASE_JOB
        refused = [
            "pr.yml:11: jobs.call: required key runs-on is missing",
            "pr.yml:11: jobs.call: required key steps is missing",
            "pr.yml:11: jobs.call.uses: key is outside the required-workflow allow-list",
        ]
        missing = "required checks no workflow holds: REUSE lint"
        self.assertEqual(oracle.required_workflow_faults(
            {"pr.yml": caller, "missing.yml": callee}, ["main"], ["REUSE lint"],
        ), [*refused, missing])
        self.assertEqual(oracle.required_workflow_faults(
            {"pr.yml": caller, "missing.yml": callee}, ["main"], ["inner"],
        ), ["missing.yml:1: on: string is outside the required-workflow allow-list; the schema lists mapping",
             "missing.yml: write the triggers as a mapping under on:", "required checks no workflow holds: inner"])
        self.assertEqual(oracle.required_workflow_faults(
            {"pr.yml": caller, "missing.yml": callee}, ["main"], [],
        ), [])

    def test_missing_reusable_targets_refuse_the_required_caller(self) -> None:
        """Refuse wrong-case and wrong-extension calls independently of staged lookup."""
        caller = PR_WORKFLOW + REUSE_JOB + "  call:\n    uses: ./.github/workflows/missing.yml\n    permissions: {}\n"
        callee = f"on: workflow_call\nconcurrency: '{oracle.K}'\njobs:\n  inner:\n" + BASE_JOB
        reason = "The system cannot find the file specified." if os.name == "nt" else "no such file or directory"
        finding = ('pr.yml:11:11: could not read reusable workflow file for "./.github/workflows/missing.yml": '
                   f"open <staged workflow>: {reason} [workflow-call]")
        refused = [
            "pr.yml:11: jobs.call: required key runs-on is missing",
            "pr.yml:11: jobs.call: required key steps is missing",
            "pr.yml:11: jobs.call.uses: key is outside the required-workflow allow-list",
        ]
        missing = "required checks no workflow holds: REUSE lint"
        staged_findings = oracle.lint_workflows
        staged_target_exists = False

        def lint(folder, files, config):
            """Record how the staging volume resolves this spelling before removal."""
            nonlocal staged_target_exists
            staged_target_exists = (folder / "missing.yml").is_file()
            return staged_findings(folder, files, config)

        for target in ("missing.yaml", "Missing.yml"):
            with self.subTest(target=target):
                with mock.patch.object(oracle, "lint_workflows", side_effect=lint) as lint_call:
                    faults = oracle.required_workflow_faults(
                        {"pr.yml": caller, target: callee}, ["main"], ["REUSE lint"],
                    )
                folder = lint_call.call_args.args[0].resolve()
                normalized = [fault.replace(str(folder / "missing.yml"), "<staged workflow>") for fault in faults]
                prefix = [] if staged_target_exists else [finding]
                self.assertEqual(normalized, [*prefix, *refused, missing])

    def test_each_required_caller_is_refused_when_actionlint_reports_one_lookup(self) -> None:
        """Report both calls when actionlint retains only the first failed lookup."""
        caller = PR_WORKFLOW + REUSE_JOB + "  call:\n    uses: ./.github/workflows/missing.yml\n    permissions: {}\n"
        finding = "pr.yml:11:11: could not read staged reusable workflow [workflow-call]"
        with mock.patch.object(oracle, "_staged_workflow_findings", return_value={"pr.yml": [finding]}):
            self.assertEqual(oracle.required_workflow_faults(
                {"pr.yml": caller, "z.yml": caller}, ["main"], ["REUSE lint"],
            ), [
                finding,
                "pr.yml:11: jobs.call: required key runs-on is missing",
                "pr.yml:11: jobs.call: required key steps is missing",
                "pr.yml:11: jobs.call.uses: key is outside the required-workflow allow-list",
                "z.yml:11: jobs.call: required key runs-on is missing",
                "z.yml:11: jobs.call: required key steps is missing",
                "z.yml:11: jobs.call.uses: key is outside the required-workflow allow-list",
                "required checks no workflow holds: REUSE lint",
            ])

    def test_reusable_trigger_refuses_an_otherwise_required_workflow(self) -> None:
        """Reject workflow_call beside pull_request while retaining the PR filter diagnostic."""
        source = (PR_WORKFLOW + REUSE_JOB).replace(oracle.TYPES, "  workflow_call:")
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [
            "pr.yml:2: on.pull_request: null is outside the required-workflow allow-list; the schema lists mapping",
            "pr.yml:3: on.workflow_call: key is outside the required-workflow allow-list",
            f"pr.yml: {oracle.UNTYPED}",
            "required checks no workflow holds: REUSE lint",
        ])

    def test_schedule_is_allowed_in_any_required_workflow(self) -> None:
        """Allow a schedule under any file name and refuse a manual dispatch trigger."""
        contexts = ["REUSE lint"]
        scheduled = (PR_WORKFLOW + REUSE_JOB).replace("concurrency:", "  schedule: [{cron: '41 4 * * 3'}]\nconcurrency:")
        for filename in ("codeql.yml", "pr.yml"):
            with self.subTest(filename=filename):
                self.assertEqual(oracle.required_workflow_faults({filename: scheduled}, ["main"], contexts), [])
        dispatched = (PR_WORKFLOW + REUSE_JOB).replace("concurrency:", "  workflow_dispatch:\nconcurrency:")
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": dispatched}, ["main"], contexts), [
            "pr.yml:4: on.workflow_dispatch: key is outside the required-workflow allow-list",
            "required checks no workflow holds: REUSE lint",
        ])

    def test_required_trigger_fault_reports_the_nonmapping_type(self) -> None:
        """Report the decoded type at on for sequence and scalar trigger declarations."""
        jobs = f"concurrency: {{group: '{oracle.K}'}}\njobs:\n" + REUSE_JOB
        for trigger, kind in (("[pull_request, workflow_dispatch]", "sequence"), ("workflow_dispatch", "string")):
            with self.subTest(trigger=trigger):
                source = f"on: {trigger}\n" + jobs
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [
                    f"pr.yml:1: on: {kind} is outside the required-workflow allow-list; the schema lists mapping",
                    "pr.yml: write the triggers as a mapping under on:",
                    "required checks no workflow holds: REUSE lint",
                ])

    def test_numeric_trigger_fault_uses_its_source_spelling(self) -> None:
        """Keep the hexadecimal spelling even when the decoded integer cannot be printed."""
        peer = PR_WORKFLOW.replace("  pull_request:", "  workflow_dispatch:\n  pull_request:") + REUSE_JOB
        with mock.patch.object(oracle, "_staged_workflow_findings", return_value={}):
            self.assertEqual(oracle.required_workflow_faults(
                {"pr.yml": PR_WORKFLOW + REUSE_JOB}, ["main"], ["REUSE lint"],
            ), [])
            for spelling in ("0x10", "0x" + "f" * 4000):
                with self.subTest(digits=len(spelling) - 2):
                    # Long plain scalars need the explicit mapping-key form in YAML.
                    key = f"? {spelling}\n  : null" if len(spelling) > 1024 else f"{spelling}:"
                    source = PR_WORKFLOW.replace("  pull_request:", f"  {key}\n  pull_request:") + REUSE_JOB
                    self.assertEqual(oracle.required_workflow_faults(
                        {"pr.yml": source, "zz.yml": peer}, ["main"], ["REUSE lint"],
                    ), [
                        f"pr.yml:2: on[{spelling!r}]: key is outside the required-workflow allow-list",
                        "zz.yml:2: on.workflow_dispatch: key is outside the required-workflow allow-list",
                        "required checks no workflow holds: REUSE lint",
                    ])

    def test_required_workflow_refuses_explicit_yaml_tags(self) -> None:
        """Locate scalar tags even when actionlint validates the underlying scalar text."""
        for old, new, position in (
            ("runs-on: ubuntu-latest", "runs-on: !!null ubuntu-latest", "8: jobs.reuse.runs-on"),
            ("run: echo ok", "run: !!str echo ok", "9: jobs.reuse.steps[0].run"),
            ("run: echo ok", "run: !!int echo", "9: jobs.reuse.steps[0].run"),
            ("run: echo ok", "run: !!float x", "9: jobs.reuse.steps[0].run"),
            ("name: REUSE lint", "name: ! REUSE lint", "7: jobs.reuse.name"),
            ("[{run: echo ok}]", "!!seq [{run: echo ok}]", "9: jobs.reuse.steps"),
            ("run: echo ok", "!!str run: echo ok", "9: jobs.reuse.steps[0].run"),
            ("run: echo ok", "run: !local echo ok", "9: jobs.reuse.steps[0].run"),
        ):
            with self.subTest(tag=new):
                source = PR_WORKFLOW + REUSE_JOB.replace(old, new)
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [
                    f"pr.yml:{position}: explicit YAML tags are outside the required-workflow allow-list",
                    *(["pr.yml:8: jobs.reuse.runs-on: null is outside the required-workflow allow-list; "
                       "the schema lists string"] if "!!null" in new else []),
                    "required checks no workflow holds: REUSE lint",
                ])
        quoted = PR_WORKFLOW + REUSE_JOB.replace("echo ok", '"echo !!str !"')
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": quoted}, ["main"], ["REUSE lint"]), [])
        optional = PR_WORKFLOW + REUSE_JOB.replace("name: REUSE lint", "name: ! REUSE lint")
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": optional}, ["main"], []), [
            "pr.yml: invalid YAML: explicit non-specific tag ! is unsupported at line 7",
        ])

    def test_optional_workflow_reports_strict_tag_fault_with_one_load_per_file(self) -> None:
        """Reuse the first tag diagnostic and load a valid optional peer only once as well."""
        optional_unknown = PR_WORKFLOW + REUSE_JOB.replace("run: echo ok", "run: !local echo ok")
        optional_valid = PR_WORKFLOW + REUSE_JOB.replace("run: echo ok", "run: !!str echo ok")
        with mock.patch.object(oracle, "load_unique_yaml", wraps=oracle.load_unique_yaml) as load:
            self.assertEqual(oracle.required_workflow_faults(
                {"pr.yml": optional_unknown, "valid.yml": optional_valid}, ["main"], [],
            ), ["pr.yml: invalid YAML: unsupported YAML tag '!local'"])
        self.assertEqual([call.args for call in load.call_args_list], [(optional_unknown,), (optional_valid,)])

    def test_matrix_tag_candidacy_uses_decoded_values(self) -> None:
        """A tagged integer and a tagged string render different required check names."""
        optional = f"on: push\nconcurrency: {{group: '{oracle.K}'}}\njobs:\n" + REUSE_JOB.replace(
            "  reuse:\n    name: REUSE lint", "  lint:\n    name: Build ${{ matrix.language }}",
        )
        tag_faults = [
            "audit.yml:8: jobs.lint.strategy.matrix.include[0].language: explicit YAML tags are "
            "outside the required-workflow allow-list",
        ]
        on_fault = "audit.yml:1: on: string is outside the required-workflow allow-list; the schema lists mapping"
        trigger_fault = "audit.yml: write the triggers as a mapping under on:"
        int_fault = ("audit.yml:8: jobs.lint.strategy.matrix.include[0].language: integer is outside the "
                     "required-workflow allow-list; the schema lists string")
        for context, value, faults in (
            ("Build 0x10", "16", []),
            ("Build 0x10", "!!int 0x10", []),
            ("Build 0x10", "!!str 0x10", [on_fault, *tag_faults, trigger_fault]),
            ("Build 16", "!!int 0x10", [on_fault, *tag_faults, int_fault, trigger_fault]),
            ("Build 0x10", "!!bool yes", ["audit.yml: invalid YAML: invalid YAML 1.2 boolean 'yes'"]),
        ):
            with self.subTest(context=context, value=value):
                required = PR_WORKFLOW + REUSE_JOB.replace("REUSE lint", context)
                source = optional.rstrip() + f"\n    strategy: {{matrix: {{include: [{{language: {value}}}]}}}}\n"
                self.assertEqual(oracle.required_workflow_faults(
                    {"audit.yml": source, "reuse.yml": required}, ["main"], [context],
                ), faults)

    def test_required_workflow_accepts_only_remote_step_actions(self) -> None:
        """Accept only SHA-pinned remote steps, including remote .github subpaths."""
        sha = "0123456789abcdef" * 2 + "01234567"
        invalid = {
            "uses: ./.github/actions/check, with: {typo: x}": [],
            "uses: docker://alpine:3": [],
            'uses: "actions/checkout@${{\'v4\'}}"': [],
            'uses: "actions/checkout@${{ github.ref }}"': [
                'pr.yml:9:42: context "github" is not allowed here. no context is available here. see '
                'https://docs.github.com/en/actions/learn-github-actions/contexts#context-availability '
                'for more details [expression]',
            ],
            "uses: actions/checkout@v4": [],
            f"uses: actions/checkout@{sha[:-1]}": [],
            f"uses: ./lint@{sha}": [],
            f"uses: ../x@{sha}": [],
            f"uses: acme/../x@{sha}": [],
            f"uses: acme/tools/./lint@{sha}": [],
            f"uses: -acme/tools@{sha}": [],
            f"uses: .acme/tools@{sha}": [],
        }
        for step, lint_faults in invalid.items():
            with self.subTest(step=step):
                source = PR_WORKFLOW + REUSE_JOB.replace("run: echo ok", step)
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [
                    *lint_faults,
                    "pr.yml:9: jobs.reuse.steps[0].uses: only remote actions are in the required-workflow allow-list",
                    *(["pr.yml:9: jobs.reuse.steps[0].with.typo: key is outside the required-workflow allow-list"]
                      if "typo" in step else []),
                    "required checks no workflow holds: REUSE lint",
                ])
        for action in ("actions/checkout", "github/codeql-action/init", "acme/tools/.github/actions/lint", "acme/.github"):
            with self.subTest(action=action):
                source = PR_WORKFLOW + REUSE_JOB.replace("run: echo ok", f"uses: {action}@{sha}")
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [])

    def test_required_workflow_refuses_backslash_local_actions(self) -> None:
        """Refuse the backslash local spelling while retaining any lint finding."""
        source = PR_WORKFLOW + REUSE_JOB.replace("run: echo ok", r"uses: .\.github\actions\check")
        workflows = {"pr.yml": source}
        lint = oracle._staged_workflow_findings(workflows).get("pr.yml", [])
        self.assertEqual(oracle.required_workflow_faults(workflows, ["main"], ["REUSE lint"]), [
            *lint,
            "pr.yml:9: jobs.reuse.steps[0].uses: only remote actions are in the required-workflow allow-list",
            "required checks no workflow holds: REUSE lint",
        ])

    def test_required_workflow_jobs_must_declare_a_runner_and_steps(self) -> None:
        """Preserve actionlint's missing runner fault and also refuse the required shape."""
        source = PR_WORKFLOW + REUSE_JOB.replace("    runs-on: ubuntu-latest\n", "")
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [
            'pr.yml:6:3: "runs-on" section is missing in job "reuse" [syntax-check]',
            "pr.yml:7: jobs.reuse: required key runs-on is missing",
            "required checks no workflow holds: REUSE lint",
        ])

    def test_required_workflow_runner_must_be_a_literal_scalar_label(self) -> None:
        """Refuse dynamic, structured and malformed runners while crediting literal labels."""
        literal = "only a literal runner label is in the required-workflow allow-list"
        suffix = "is outside the required-workflow allow-list; the schema lists string"
        for runner, fault in (
            ("${{ fromJSON(toJSON(null)) }}", literal),
            ("[ubuntu-latest]", f"sequence {suffix}"),
            ("{group: g}", f"mapping {suffix}"),
            ('"${{ \'ubuntu-latest\' }}"', literal),
            ('".ubuntu-latest"', literal),
            ('"ubuntu-latest\\n"', literal),
            ("ubuntu-26.04", None),
            ('"ubuntu-latest"', None),
        ):
            with self.subTest(runner=runner), mock.patch.object(oracle, "_staged_workflow_findings", return_value={}):
                source = PR_WORKFLOW + REUSE_JOB.replace("ubuntu-latest", runner)
                self.assertEqual(oracle.required_workflow_faults({"pr.yml": source}, ["main"], ["REUSE lint"]), [
                    f"pr.yml:8: jobs.reuse.runs-on: {fault}",
                    "required checks no workflow holds: REUSE lint",
                ] if fault is not None else [])

    def test_required_workflow_refuses_an_unsupported_sibling_matrix(self) -> None:
        """Withhold credit even when the required job has no matrix of its own."""
        source = PR_WORKFLOW + REUSE_JOB + "  sibling:\n" + BASE_JOB
        literal = "    strategy:\n      matrix: {include: [{language: actions}]}\n    permissions: {}\n"
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source + literal}, ["main"], ["REUSE lint"]), [
            "pr.yml: jobs.sibling: a matrix job needs an explicit name",
        ])
        excluded = literal.replace("[{language: actions}]", "[{language: actions}], exclude: [{language: actions}]")
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source + excluded}, ["main"], ["REUSE lint"]), [
            "pr.yml: jobs.sibling: a matrix job needs an explicit name",
            "pr.yml:14: jobs.sibling.strategy.matrix: matrix is outside the required-workflow allow-list "
            "(matrix must use literal lists and no exclusions)",
            "pr.yml:14: jobs.sibling.strategy.matrix.exclude: key is outside the required-workflow allow-list",
            "required checks no workflow holds: REUSE lint",
        ])

    def test_expression_job_id_withholds_sibling_credit(self) -> None:
        """Refuse the expression ID that actionlint accepts and withhold the sibling's credit."""
        job = REUSE_JOB.replace("  reuse:", '  "bad ${{ \'id\' }}":', 1)
        sibling = "  _other-job:\n" + BASE_JOB
        self.assertEqual(oracle.required_workflow_faults(
            {"pr.yml": PR_WORKFLOW + job + sibling}, ["main"], ["REUSE lint", "_other-job"],
        ), [
            "pr.yml: jobs.bad ${{ 'id' }}: job ID must match [A-Za-z_][A-Za-z0-9_-]*",
            """pr.yml:6: jobs["bad ${{ 'id' }}"]: key is outside the required-workflow allow-list""",
            "required checks no workflow holds: REUSE lint, _other-job",
        ])

    def test_boolean_job_id_requires_quotes_for_sibling_credit(self) -> None:
        """Refuse the decoded boolean ID and credit both jobs once the ID is quoted."""
        source = PR_WORKFLOW + REUSE_JOB
        job = "  true: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}\n"
        contexts = ["REUSE lint", "true"]
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source + job}, ["main"], contexts), [
            "pr.yml: jobs.True: job ID is not a string; quote it",
            "pr.yml:10: jobs.true: key is outside the required-workflow allow-list",
            "required checks no workflow holds: REUSE lint, true",
        ])
        quoted = job.replace("true:", '"true":', 1)
        self.assertEqual(oracle.required_workflow_faults({"pr.yml": source + quoted}, ["main"], contexts), [])

    def test_empty_matrix_never_contributes_required_credit(self) -> None:
        """Reject a literal name on a zero-row matrix and credit the one-row boundary."""
        matrix = "    strategy:\n      matrix:\n        include: "
        source = PR_WORKFLOW + REUSE_JOB + matrix
        bad = source + "[]\n"
        finding = 'broken.yml:12:18: "include" section should not be empty [syntax-check]'
        self.assertEqual(oracle._staged_workflow_findings({"broken.yml": bad}), {"broken.yml": [finding]})
        self.assertEqual(oracle.required_workflow_faults({"broken.yml": bad}, [], ["REUSE lint"]), [
            finding, "required checks no workflow holds: REUSE lint",
        ])
        self.assertEqual(oracle.required_workflow_faults({"good.yml": source + "[{language: actions}]\n"},
                                                        [], ["REUSE lint"]), [])

    def test_case_duplicate_job_id_never_contributes_required_credit(self) -> None:
        """Reject the entire duplicate-ID workflow while an independent sibling holds its check."""
        source = PR_WORKFLOW + REUSE_JOB
        other_job = "    name: Other\n" + BASE_JOB
        bad = source + "  REUSE:\n" + other_job
        other = PR_WORKFLOW + "  other:\n" + other_job
        finding = ('broken.yml:10:3: key "REUSE" is duplicated in "jobs" section. '
                   'previously defined at line:6,col:3. note that this key is case insensitive [syntax-check]')
        workflows = {"broken.yml": bad, "other.yml": other}
        self.assertEqual(oracle._staged_workflow_findings(workflows), {"broken.yml": [finding]})
        self.assertEqual(oracle.required_workflow_faults(workflows, [], ["REUSE lint", "Other"]), [
            finding, "required checks no workflow holds: REUSE lint",
        ])
        self.assertEqual(oracle.required_workflow_faults(
            {"good.yml": source + "  lint:\n" + other_job}, [], ["REUSE lint", "Other"],
        ), [])

    def _assert_grammar_findings(self, cases: dict[str, tuple[str, list[str]]]) -> None:
        """Lint fixture workflows together and compare exact findings and positions."""
        workflows = {filename + ".yml": source for filename, (source, _) in cases.items()}
        expected = {
            filename + ".yml": [f"{filename}.yml:{fault}" for fault in faults]
            for filename, (_, faults) in cases.items() if faults
        }
        self.assertEqual(oracle._staged_workflow_findings(workflows), expected)

    def test_actionlint_owns_workflow_and_concurrency_grammar(self) -> None:
        """Refuse invalid roots, unknown fields and malformed concurrency or jobs sections."""
        base = BASE_WORKFLOW
        self._assert_grammar_findings({
            "valid": (base, []),
            "root": ("[]\n", [
                '1:1: "jobs" section is missing in workflow [syntax-check]',
                '1:1: "on" section is missing in workflow [syntax-check]',
                '1:1: "workflow" section is sequence node but mapping node is expected [syntax-check]',
            ]),
            "expression-key": (base + "${{ 'name' }}: Optional\n",
                               [_unknown_key("6:1", "${{ 'name' }}", "workflow", WORKFLOW_FIELDS)]),
            "boolean-key": (base + "true: Optional\n", [_unknown_key("6:1", "true", "workflow", WORKFLOW_FIELDS)]),
            "workflow-name-context": (base + "name: prefix ${{ github.workflow }}\n", [
                '6:18: context "github" is not allowed here. no context is available here. see '
                'https://docs.github.com/en/actions/learn-github-actions/contexts#context-availability '
                'for more details [expression]',
            ]),
            "no-jobs": ("on: push\n", ['1:1: "jobs" section is missing in workflow [syntax-check]']),
            "jobs-list": ("on: push\njobs: [build]\n",
                          ['2:7: "jobs" section is sequence node but mapping node is expected [syntax-check]']),
            "concurrency-key": (base + "concurrency: {group: example, other: false}\n",
                                [_unknown_key("6:31", "other", "concurrency", '"cancel-in-progress", "group"')]),
            "concurrency-no-group": (base + "concurrency: {cancel-in-progress: true}\n",
                                     ['6:1: group name is missing in "concurrency" section [syntax-check]']),
            "empty-defaults": (base + "defaults: {}\n", [
                '6:11: "defaults" section should have "run" section [syntax-check]',
                "6:11: \"defaults\" section should not be empty. please remove this section if it's unnecessary "
                '[syntax-check]',
            ]),
        })

    def test_actionlint_owns_job_and_runner_grammar(self) -> None:
        """Refuse malformed job fields, IDs, runner declarations and reusable call syntax."""
        base = BASE_WORKFLOW
        large_key = "0x" + "f" * 4_000
        id_error = "job ID must start with a letter or _ and contain only alphanumeric characters, -, or _ [id]"
        labels = ", ".join(f'"{label}"' for label in RUNNER_LABELS)
        self._assert_grammar_findings({
            "expression-key": (base + "    ${{ 'name' }}: Published\n",
                               [_unknown_key("6:5", "${{ 'name' }}", "job", JOB_FIELDS)]),
            "unknown-key": (base + "    unknown: Published\n", [_unknown_key("6:5", "unknown", "job", JOB_FIELDS)]),
            "numeric-key": (base + "    42: Published\n", [_unknown_key("6:5", "42", "job", JOB_FIELDS)]),
            "large-key": (base + f"    ? {large_key}\n    : Published\n",
                          [_unknown_key("6:7", large_key, "job", JOB_FIELDS)]),
            "spaced-id": (base.replace("  build:", '  "x y":'), [f'3:3: invalid job ID "x y". {id_error}']),
            "numeric-id": (base.replace("  build:", "  42:"), [f'3:3: invalid job ID "42". {id_error}']),
            "job-list": ("on: push\njobs:\n  build: [x]\n", [
                '3:3: "runs-on" section is missing in job "build" [syntax-check]',
                '3:3: "steps" section is missing in job "build" [syntax-check]',
                '3:10: "build" job is sequence node but mapping node is expected [syntax-check]',
            ]),
            "no-runner": (base.replace("    runs-on: ubuntu-latest\n", ""),
                          ['3:3: "runs-on" section is missing in job "build" [syntax-check]']),
            "null-runner": (base.replace("ubuntu-latest", "null"), [
                f'4:14: label "null" is unknown. available labels are {labels}. if it is a custom label for '
                'self-hosted runner, set list of labels in actionlint.yaml config file [runner-label]',
            ]),
            "runner-list": (base.replace("ubuntu-latest", "[self-hosted, x64]"), []),
            "collection-name": (base + "    name: [a]\n",
                                ['6:11: expected scalar node for string value but found sequence node with '
                                 '"!!seq" tag [syntax-check]']),
            "unclosed-name": (base + "    name: REUSE lint ${{\n",
                              ["6:25: unexpected EOF while lexing expression [expression]"]),
            "null-reusable": ("on: push\njobs:\n  build:\n    uses: null\n", [
                '4:11: reusable workflow call "null" at "uses" is not following the format '
                '"owner/repo/path/to/workflow.yml@ref" nor "./path/to/workflow.yml". see '
                'https://docs.github.com/en/actions/learn-github-actions/reusing-workflows for more details '
                '[workflow-call]',
            ]),
        })

    def test_actionlint_owns_strategy_and_matrix_grammar(self) -> None:
        """Refuse malformed strategies, axes and include rows before Python renders names."""
        base = BASE_WORKFLOW
        empty = "section should not be empty. please remove this section if it's unnecessary [syntax-check]"
        case_tail = "note that this key is case insensitive [syntax-check]"
        self._assert_grammar_findings({
            "expression-strategy": (base + "    strategy: ${{ fromJSON('{}') }}\n",
                                    ['6:15: "strategy" section is scalar node but mapping node is expected '
                                     '[syntax-check]']),
            "null-strategy": (base + "    strategy: null\n", [f'6:15: "strategy" {empty}']),
            "list-strategy": (base + "    strategy: []\n",
                              ['6:15: "strategy" section is sequence node but mapping node is expected [syntax-check]']),
            "unknown-strategy-key": (base + "    strategy: {fail_fast: false}\n",
                                     [_unknown_key("6:16", "fail_fast", "strategy", STRATEGY_FIELDS)]),
            "expression-strategy-key": (base + "    strategy: {\"${{ 'matrix' }}\": null}\n",
                                        [_unknown_key("6:16", "${{ 'matrix' }}", "strategy", STRATEGY_FIELDS)]),
            "empty-matrix": (base + "    strategy: {matrix: {}}\n", [f'6:24: "matrix" {empty}']),
            "null-matrix": (base + "    strategy: {matrix: null}\n",
                            ["6:24: expecting a single ${{...}} expression or matrix, but found plain text node "
                             "[syntax-check]"]),
            "list-matrix": (base + "    strategy: {matrix: []}\n",
                            ['6:24: "matrix" section is sequence node but mapping node is expected [syntax-check]']),
            "empty-axis": (MATRIX_PREFIX + "        os: []\n",
                           ['8:13: "matrix values" section should not be empty [syntax-check]']),
            "nonlist-axis": (MATRIX_PREFIX + "        os: foo\n",
                             ["8:13: expecting a single ${{...}} expression or array value for matrix variations, "
                              "but found plain text node [syntax-check]"]),
            "nonmapping-include": (MATRIX_PREFIX + "        include: [foo]\n",
                                  ["8:19: expecting a single ${{...}} expression or mapping of matrix combination, "
                                   "but found plain text node [syntax-check]"]),
            "case-include-key": (MATRIX_PREFIX + "        include: [{Key: 22, key: 23}]\n",
                                 ['8:29: key "key" is duplicated in element in "include" section. '
                                  f'previously defined at line:8,col:20. {case_tail}']),
            "case-axis-key": (MATRIX_PREFIX + "        Key: [22]\n        key: [23]\n",
                             ['9:9: key "key" is duplicated in "matrix" section. '
                              f'previously defined at line:8,col:9. {case_tail}']),
        })


class LiveActionlintTest(unittest.TestCase):
    """Check checkout workflow texts with the digest-pinned PATH binary."""

    def test_live_workflows_pass_with_the_repository_runner_labels(self) -> None:
        """Lint the unmodified repository texts in one run using the ubuntu-26.04 configuration."""
        workflows = {path.name: oracle._read_workflow_text(path) for path in oracle.workflow_files()}
        self.assertTrue(workflows)
        self.assertEqual(oracle._staged_workflow_findings(workflows), {})


if __name__ == "__main__":
    unittest.main()

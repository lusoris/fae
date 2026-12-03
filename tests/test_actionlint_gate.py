# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the pinned workflow syntax gate and the oracle's credit boundary."""

from __future__ import annotations

import hashlib
import io
import os
import pathlib
import stat
import subprocess
import tarfile
import tempfile
import unittest
import urllib.error
import zipfile
from functools import partial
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


def _asset(binary: str, payload: bytes, *, symlink: bool = False) -> bytes:
    """Build a fixture archive with a named executable and an unrelated member."""
    data = io.BytesIO()
    if binary.endswith(".exe"):
        with zipfile.ZipFile(data, "w") as archive:
            entry = zipfile.ZipInfo(binary)
            entry.create_system = 3
            entry.external_attr = (stat.S_IFLNK if symlink else stat.S_IFREG) << 16
            archive.writestr(entry, payload)
            archive.writestr("unrelated", b"do not extract")
    else:
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            entry = tarfile.TarInfo(binary)
            if symlink:
                entry.type = tarfile.SYMTYPE
                entry.linkname = "unrelated"
            else:
                entry.size = len(payload)
            archive.addfile(entry, io.BytesIO(payload))
            other = tarfile.TarInfo("unrelated")
            archive.addfile(other, io.BytesIO())
    return data.getvalue()


def _seed_archive_cache(source: pathlib.Path, target: pathlib.Path) -> None:
    """Seed a nonempty host archive only after a bounded read and size check."""
    archive = gate._read_cache(source)
    if len(archive) > gate.MAX_ARCHIVE_BYTES:
        raise gate.ActionlintUnavailable(
            f"actionlint cache archive {source.name} exceeds {gate.MAX_ARCHIVE_BYTES} bytes",
        )
    if archive:
        target.write_bytes(archive)


class _VirtualCacheWorkers:
    """Run cache workers inline or hold one callback until the test replays it."""

    def __init__(self, case: unittest.TestCase, *, defer: int = 0, finish_at_deadline: bool = False) -> None:
        """Install a virtual clock and intercept thread starts and blocking waits."""
        self.deadline = 0.25
        self.now = 0.0
        self.started = 0
        self.defer = defer
        self.finish_at_deadline = finish_at_deadline
        self.pending = None
        slot = gate.threading.BoundedSemaphore(1)
        self.try_acquire = slot.acquire
        self.acquire = case.enterContext(mock.patch.object(slot, "acquire", side_effect=self._acquire))
        case.enterContext(mock.patch.object(gate, "_CACHE_SLOT", slot))
        case.enterContext(mock.patch.object(gate, "CACHE_DEADLINE_S", self.deadline))
        case.enterContext(mock.patch.object(gate, "monotonic", side_effect=lambda: self.now))
        case.enterContext(mock.patch.object(gate.threading, "Thread", side_effect=self._thread))
        self.wait = case.enterContext(mock.patch.object(gate.threading.Condition, "wait", side_effect=self._wait))

    def _acquire(self, *, timeout: float) -> bool:
        """Advance the clock by the requested timeout if a worker owns the slot."""
        acquired = self.try_acquire(blocking=False)
        if not acquired:
            self.now += timeout
        return acquired

    def _thread(self, *, target, args, daemon):
        """Capture the requested daemon callback behind a simulated start method."""
        assert daemon
        return mock.Mock(start=partial(self._start, partial(target, *args)))

    def _start(self, worker) -> None:
        """Hold the selected worker and advance the clock for deadline cases."""
        self.started += 1
        deferred = self.started == self.defer
        if deferred:
            self.pending = worker
        else:
            worker()
        if deferred or self.finish_at_deadline:
            self.now += self.deadline

    @staticmethod
    def _wait(timeout: float) -> bool:
        """Return immediately only when the caller has no time left to wait."""
        assert timeout == 0.0, f"unexpected wait of {timeout} seconds"
        return False


class ActionlintArchiveTest(unittest.TestCase):
    """Exercise archive trust and tool failures with a private temporary cache."""

    def setUp(self) -> None:
        """Fix the platform and redirect all cache operations into system temp."""
        self.folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(gate.platform, "system", return_value="Linux"))
        self.enterContext(mock.patch.object(gate.platform, "machine", return_value="x86_64"))
        path = self.folder / "fae" / "actionlint" / gate.VERSION / "actionlint_1.7.12_linux_amd64.tar.gz"
        self.enterContext(mock.patch.object(gate, "_cache_path", return_value=path))
        self.path, self.digest = gate._archive_details()
        self.files = [self.folder / "test.yml"]

    def test_bad_cached_and_downloaded_archives_are_neither_stored_nor_executed(self) -> None:
        """Redownload a corrupt cache hit and reject a corrupt response with both digests."""
        cached = b"corrupt cache"
        downloaded = b"corrupt response"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(cached)
        with (mock.patch.object(gate.urllib.request, "urlopen", return_value=io.BytesIO(downloaded)) as urlopen,
              mock.patch.object(gate.subprocess, "run") as run,
              mock.patch.object(gate, "_extract_binary") as extract):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
        actual = hashlib.sha256(downloaded).hexdigest()
        self.assertEqual(str(raised.exception),
                         f"actionlint 1.7.12 archive {self.path.name}: checksum mismatch "
                         f"(expected {self.digest}, got {actual}); "
                         f"connect once to fetch actionlint 1.7.12 into {self.path}")
        urlopen.assert_called_once_with(f"{gate.RELEASE_URL}/{self.path.name}", timeout=gate.NETWORK_TIMEOUT_S)
        run.assert_not_called()
        extract.assert_not_called()
        self.assertEqual(self.path.read_bytes(), cached)

    def test_valid_download_replaces_a_bad_cache_and_is_reused_at_byte_limit(self) -> None:
        """Publish verified bytes at the cap and use that cache hit on the next call."""
        data = b"test"
        expected = hashlib.sha256(data).hexdigest()
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"bad")
        with (mock.patch.object(gate, "MAX_ARCHIVE_BYTES", len(data)),
              mock.patch.object(gate.urllib.request, "urlopen", return_value=io.BytesIO(data)) as urlopen):
            self.assertEqual(gate._verified_archive(self.path, expected), data)
            self.assertEqual(self.path.read_bytes(), data)
            self.assertEqual(gate._verified_archive(self.path, expected), data)
        urlopen.assert_called_once_with(f"{gate.RELEASE_URL}/{self.path.name}", timeout=gate.NETWORK_TIMEOUT_S)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_download_one_byte_over_limit_cannot_populate_the_cache(self) -> None:
        """Stop an oversized download before storing it, even with its matching hash."""
        data = b"12345"
        with (mock.patch.object(gate, "MAX_ARCHIVE_BYTES", 4),
              mock.patch.object(gate.urllib.request, "urlopen", return_value=io.BytesIO(data))):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate._verified_archive(self.path, hashlib.sha256(data).hexdigest())
        self.assertEqual(str(raised.exception),
                         f"actionlint 1.7.12 archive {self.path.name}: archive exceeds 4 bytes; "
                         f"connect once to fetch actionlint 1.7.12 into {self.path}")
        self.assertFalse(self.path.exists())

    def test_overall_download_deadline_covers_a_stalled_open(self) -> None:
        """Expire a pending worker and replay its successful response without writing the cache."""
        deadline = 0.25
        clock = mock.Mock(return_value=0.0)
        pending = []
        data = b"late response with a valid digest"
        expected = hashlib.sha256(data).hexdigest()
        result = mock.Mock(wraps=gate.Future())
        slot = mock.Mock(wraps=gate.threading.BoundedSemaphore(1))

        class DeferredThread:
            """Hold one worker for the test to replay after the caller returns."""

            def __init__(self, *, target, args, daemon):
                """Capture the requested daemon worker's callback and arguments."""
                assert daemon
                self.target = target
                self.args = args

            def start(self):
                """Record the pending worker and advance the caller's clock to the deadline."""
                pending.append((self.target, self.args))
                clock.return_value = deadline

        with (mock.patch.object(gate, "DOWNLOAD_DEADLINE_S", deadline),
              mock.patch.object(gate, "_read_cache", return_value=b""),
              mock.patch.object(gate, "monotonic", clock),
              mock.patch.object(gate, "_DOWNLOAD_SLOT", slot),
              mock.patch.object(gate.threading, "Thread", DeferredThread),
              mock.patch.object(gate.threading.Event, "wait", side_effect=AssertionError("unexpected wait")) as wait,
              mock.patch.object(gate, "Future", return_value=result),
              mock.patch.object(gate.urllib.request, "urlopen", return_value=io.BytesIO(data)) as urlopen,
              mock.patch.object(gate, "_store_archive", wraps=gate._store_archive) as store):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate._verified_archive(self.path, expected)
            self.assertEqual(str(raised.exception),
                             f"actionlint 1.7.12 archive {self.path.name}: download deadline exceeded; "
                             f"connect once to fetch actionlint 1.7.12 into {self.path}")
            result.result.assert_called_once_with(timeout=0.0)
            self.assertFalse(result.done())
            self.assertFalse(self.path.exists())
            urlopen.assert_not_called()
            slot.release.assert_not_called()

            # Replay a successful worker result arriving after the caller has failed.
            clock.return_value = 0.0
            ((target, args),) = pending
            target(*args)
            urlopen.assert_called_once_with(f"{gate.RELEASE_URL}/{self.path.name}", timeout=deadline)
            self.assertEqual(result.result(timeout=0.0), data)
            slot.release.assert_called_once_with()
            store.assert_not_called()
            wait.assert_not_called()
            self.assertFalse(self.path.exists())

    def _assert_stalled_cache_read(self, *, file_exists: bool) -> None:
        """Time out before the selected cache operation and replay it without publishing anything."""
        workers = _VirtualCacheWorkers(self, defer=1)
        data = b"valid cached bytes"
        expected = hashlib.sha256(data).hexdigest()
        opened = mock.mock_open(read_data=data)
        with (mock.patch.object(pathlib.Path, "is_file", return_value=file_exists) as lookup,
              mock.patch.object(pathlib.Path, "open", opened),
              mock.patch.object(gate, "_download", side_effect=AssertionError("unexpected download")) as download,
              mock.patch.object(gate.urllib.request, "urlopen") as urlopen,
              mock.patch.object(gate, "_store_archive") as store):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate._verified_archive(self.path, expected)
            self.assertEqual(str(raised.exception),
                             f"actionlint 1.7.12 archive {self.path.name}: cache read deadline exceeded; "
                             f"connect once to fetch actionlint 1.7.12 into {self.path}")
            workers.wait.assert_called_once_with(0.0)
            lookup.assert_not_called()
            opened.assert_not_called()
            workers.pending()
            lookup.assert_called_once_with()
            if file_exists:
                opened.assert_called_once_with("rb")
                opened.return_value.read.assert_called_once_with(gate.MAX_ARCHIVE_BYTES + 1)
            else:
                opened.assert_not_called()
            download.assert_not_called()
            urlopen.assert_not_called()
            store.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_cache_deadline_covers_a_stalled_file_read(self) -> None:
        """Fail closed when the cache worker holds a pending read of an existing file."""
        self._assert_stalled_cache_read(file_exists=True)

    def test_cache_deadline_covers_a_stalled_file_lookup(self) -> None:
        """Fail closed when a pending lookup would eventually return a cache miss."""
        self._assert_stalled_cache_read(file_exists=False)

    def test_cache_deadline_covers_a_stalled_store(self) -> None:
        """Report a write timeout even after verifying the download, then replay the atomic write."""
        workers = _VirtualCacheWorkers(self, defer=2)
        data = b"valid download"
        expected = hashlib.sha256(data).hexdigest()
        with (mock.patch.object(gate, "_download", return_value=data) as download,
              mock.patch.object(gate, "_store_archive", wraps=gate._store_archive) as store):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate._verified_archive(self.path, expected)
            self.assertEqual(str(raised.exception),
                             f"actionlint 1.7.12 archive {self.path.name}: cache write deadline exceeded; "
                             f"connect once to fetch actionlint 1.7.12 into {self.path}")
            workers.wait.assert_called_once_with(0.0)
            download.assert_called_once_with(f"{gate.RELEASE_URL}/{self.path.name}")
            store.assert_not_called()
            self.assertFalse(self.path.exists())
            workers.pending()
            store.assert_called_once_with(self.path, data)
        self.assertEqual(self.path.read_bytes(), data)

    def test_cache_miss_and_hit_return_verified_bytes_at_the_deadline(self) -> None:
        """Return completed read and write results with zero remaining wait budget."""
        workers = _VirtualCacheWorkers(self, finish_at_deadline=True)
        data = b"valid download"
        expected = hashlib.sha256(data).hexdigest()
        results = [mock.Mock(wraps=gate.Future()) for _ in range(3)]
        with (mock.patch.object(gate, "_download", return_value=data) as download,
              mock.patch.object(gate, "Future", side_effect=results)):
            self.assertEqual(gate._verified_archive(self.path, expected), data)
            self.assertEqual(gate._verified_archive(self.path, expected), data)
        download.assert_called_once_with(f"{gate.RELEASE_URL}/{self.path.name}")
        self.assertEqual(workers.started, 3)
        for result in results:
            result.result.assert_called_once_with(timeout=0.0)
        workers.wait.assert_not_called()

    def test_cache_slot_deadline_refuses_a_second_worker(self) -> None:
        """Keep the cache slot with the pending worker until it completes."""
        workers = _VirtualCacheWorkers(self, defer=1)
        with self.assertRaises(TimeoutError) as first:
            gate._read_cache(self.path)
        self.assertEqual(str(first.exception), "cache read deadline exceeded")
        with self.assertRaises(TimeoutError) as second:
            gate._read_cache(self.path)
        self.assertEqual(str(second.exception), "cache read deadline exceeded waiting for the cache slot")
        self.assertEqual(workers.started, 1)
        self.assertEqual(workers.acquire.call_args_list, [mock.call(timeout=0.25), mock.call(timeout=0.25)])
        workers.wait.assert_called_once_with(0.0)
        workers.pending()
        self.assertEqual(gate._read_cache(self.path), b"")

    def test_offline_download_reports_the_archive_reason_and_fix(self) -> None:
        """Treat an unreachable release server as a named failure."""
        error = urllib.error.URLError("fixture network unavailable")
        with mock.patch.object(gate.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
        self.assertEqual(str(raised.exception),
                         f"actionlint 1.7.12 archive {self.path.name}: <urlopen error fixture network unavailable>; "
                         f"connect once to fetch actionlint 1.7.12 into {self.path}")
        self.assertFalse(self.path.exists())

    def test_unsupported_platform_names_its_system_and_cpu(self) -> None:
        """Fail before any attempt to fetch an archive for an unknown port."""
        with (mock.patch.object(gate.platform, "system", return_value="FreeBSD"),
              mock.patch.object(gate.platform, "machine", return_value="riscv64"),
              mock.patch.object(gate.urllib.request, "urlopen") as urlopen):
            with self.assertRaises(gate.ActionlintUnavailable) as raised:
                gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
        self.assertEqual(str(raised.exception), "actionlint 1.7.12 is unavailable for FreeBSD/riscv64")
        urlopen.assert_not_called()

    def test_archive_members_must_be_regular_and_within_the_binary_limit(self) -> None:
        """Refuse links and oversized members in both formats; extract only a bounded binary."""
        for member in ("actionlint", "actionlint.exe"):
            with self.subTest(member=member), mock.patch.object(gate, "MAX_BINARY_BYTES", 4):
                binary = self.folder / member
                with self.assertRaises(gate.ActionlintUnavailable) as raised:
                    gate._extract_binary(_asset(member, b"link", symlink=True), binary)
                self.assertEqual(str(raised.exception), f"actionlint archive member {member} is not a regular file")
                self.assertFalse(binary.exists())
                with self.assertRaises(gate.ActionlintUnavailable) as raised:
                    gate._extract_binary(_asset(member, b"12345"), binary)
                self.assertEqual(str(raised.exception), f"actionlint archive member {member} exceeds 4 bytes")
                self.assertFalse(binary.exists())
                gate._extract_binary(_asset(member, b"1234"), binary)
                self.assertEqual(binary.read_bytes(), b"1234")
                self.assertFalse((binary.parent / "unrelated").exists())

    def test_process_failures_report_rc_and_first_stderr_line(self) -> None:
        """Distinguish a tool failure from malformed or unassignable findings at rc 1."""
        cases = (
            (2, "", "actionlint 1.7.12 rc 2: first"),
            (1, "not json", "actionlint 1.7.12 rc 1, invalid JSON findings: first"),
            (1, "[]", "actionlint 1.7.12 rc 1, invalid JSON findings: first"),
            (1, '[{"filepath":"other.yml","line":1,"column":1,"message":"m","kind":"k"}]',
             "actionlint 1.7.12 rc 1, invalid JSON findings: first"),
        )
        with (mock.patch.object(gate, "_verified_archive", return_value=b""),
              mock.patch.object(gate, "_extract_binary")):
            for rc, stdout, expected in cases:
                with self.subTest(rc=rc, stdout=stdout):
                    result = subprocess.CompletedProcess([], rc, stdout=stdout, stderr="first\nsecond\n")
                    with (mock.patch.object(gate.subprocess, "run", return_value=result) as run,
                          self.assertRaises(gate.ActionlintUnavailable) as raised):
                        gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
                    self.assertEqual(str(raised.exception), expected)
                    self.assertEqual(run.call_args.kwargs.get("timeout"), gate.ACTIONLINT_TIMEOUT_S)

    def test_process_timeout_reports_execution_failure(self) -> None:
        """Keep the expired command and the 30-second execution deadline in the fault."""
        expired = subprocess.TimeoutExpired("actionlint", gate.ACTIONLINT_TIMEOUT_S)
        with (mock.patch.object(gate, "_verified_archive", return_value=b""),
              mock.patch.object(gate, "_extract_binary"),
              mock.patch.object(gate.subprocess, "run", side_effect=expired) as run,
              self.assertRaises(gate.ActionlintUnavailable) as raised):
            gate.lint_workflows(self.folder, self.files, oracle.ACTIONLINT_CONFIG)
        self.assertEqual(run.call_args.kwargs.get("timeout"), 30.0)
        self.assertEqual(str(raised.exception),
                         "actionlint 1.7.12 execution failed: Command 'actionlint' timed out after 30.0 seconds")

    def test_seed_cache_respects_the_archive_byte_limit(self) -> None:
        """Copy a boundary-sized archive and refuse an oversized sparse file before writing."""
        source = self.folder / "host.tar.gz"
        target = self.folder / "seed.tar.gz"
        with mock.patch.object(gate, "MAX_ARCHIVE_BYTES", 4):
            _seed_archive_cache(source, target)
            self.assertFalse(target.exists())
            source.write_bytes(b"data")
            _seed_archive_cache(source, target)
        self.assertEqual(target.read_bytes(), b"data")
        target.unlink()
        with source.open("wb") as stream:
            stream.truncate(gate.MAX_ARCHIVE_BYTES + 1)
        with self.assertRaises(gate.ActionlintUnavailable) as raised:
            _seed_archive_cache(source, target)
        self.assertEqual(str(raised.exception), "actionlint cache archive host.tar.gz exceeds 16777216 bytes")
        self.assertEqual(list(self.folder.iterdir()), [source])


class ActionlintGrammarTest(unittest.TestCase):
    """Replay pinned grammar failures from one isolated archive cache."""

    @classmethod
    def setUpClass(cls) -> None:
        """Seed a private cache from the host archive if one is present."""
        source, _ = gate._archive_details()
        folder = pathlib.Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        target = folder / source.name
        _seed_archive_cache(source, target)
        cls.enterClassContext(mock.patch.object(gate, "_cache_path", return_value=target))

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
        caller = PR_WORKFLOW + REUSE_JOB + "  call:\n    uses: ./.github/workflows/missing.yml\n"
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
        caller = PR_WORKFLOW + REUSE_JOB + "  call:\n    uses: ./.github/workflows/missing.yml\n"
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
        caller = PR_WORKFLOW + REUSE_JOB + "  call:\n    uses: ./.github/workflows/missing.yml\n"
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
        literal = "    strategy:\n      matrix: {include: [{language: actions}]}\n"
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
    """Check checkout workflow texts with the real release cache."""

    def test_live_workflows_pass_with_the_repository_runner_labels(self) -> None:
        """Lint the unmodified repository texts in one run using the ubuntu-26.04 configuration."""
        workflows = {path.name: oracle._read_workflow_text(path) for path in oracle.workflow_files()}
        self.assertTrue(workflows)
        self.assertEqual(oracle._staged_workflow_findings(workflows), {})


if __name__ == "__main__":
    unittest.main()

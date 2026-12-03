# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run checksum-pinned actionlint from a fresh temporary executable.

Each nonempty lint ensures one daemon each for downloads and cache I/O
has started outside every operation deadline. CPython Thread.start waits
for thread bootstrap without a timeout.
Each worker queues at most one waiting job. Downloads have a 16 MiB limit.
Cache path resolution, lookup and reading share one 30-second deadline.
Downloads and cache writes each have their own 30-second caller deadline.
A stalled worker can outlast its caller. A late download or cache read
only completes its future. Cache writes that finish late use the same
verified bytes and atomic replacement. The lint subprocess has its own
30-second timeout.
"""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import pathlib
import platform
import queue
import stat
import subprocess
import tarfile
import tempfile
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import Future
from functools import partial
from time import monotonic
from typing import TypeVar

VERSION = "1.7.12"
RELEASE_URL = f"https://github.com/rhysd/actionlint/releases/download/v{VERSION}"
# From actionlint_1.7.12_checksums.txt in the pinned release.
ARCHIVES = {
    ("Linux", "amd64"): ("linux_amd64.tar.gz", "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8"),
    ("Linux", "arm64"): ("linux_arm64.tar.gz", "325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6"),
    ("Darwin", "amd64"): ("darwin_amd64.tar.gz", "5b44c3bc2255115c9b69e30efc0fecdf498fdb63c5d58e17084fd5f16324c644"),
    ("Darwin", "arm64"): ("darwin_arm64.tar.gz", "aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f"),
    ("Windows", "amd64"): ("windows_amd64.zip", "6e7241b51e6817ea6a047693d8e6fed13b31819c9a0dd6c5a726e1592d22f6e9"),
    ("Windows", "arm64"): ("windows_arm64.zip", "cadcf7ea4efe3a68728893813643cebe1185e5b1d4be5b96245f65c9a4d5ea41"),
}
MACHINE_ALIASES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_BINARY_BYTES = 64 * 1024 * 1024
DOWNLOAD_DEADLINE_S = 30.0
CACHE_DEADLINE_S = 30.0
NETWORK_TIMEOUT_S = 10.0
ACTIONLINT_TIMEOUT_S = 30.0
_WORKER_POLL_S = 60.0
# Bound lifetime by one million turns, including idle polls.
_MAX_WORKER_TURNS = 1_000_000
_WORKER_EXHAUSTED = "actionlint worker loop exhausted"
_WORKER_START_LOCK = threading.Lock()
_T = TypeVar("_T")


class ActionlintUnavailable(RuntimeError):
    """The pinned tool or a usable lint result could not be obtained."""


class _Worker:
    """Run one operation at a time with room for one waiting job."""

    def __init__(self) -> None:
        """Create an empty queue and startup and exhaustion state."""
        self._queue: queue.Queue[tuple[Future, Callable[[], object]]] = queue.Queue(maxsize=1)
        self._started = False
        self._exhausted = threading.Event()

    def start(self) -> None:
        """Start the worker once while holding the module startup lock."""
        if self._started:
            return
        try:
            threading.Thread(target=self._serve, daemon=True).start()
        except Exception as error:
            raise ActionlintUnavailable("actionlint worker failed to start") from error
        self._started = True

    def _serve_one(self, timeout: float) -> None:
        """Dequeue one job and publish its result or exception."""
        result, operation = self._queue.get(timeout=timeout)
        try:
            value = operation()
        except BaseException as error:
            result.set_exception(error)
        else:
            result.set_result(value)
        finally:
            self._queue.task_done()

    def _serve(self) -> None:
        """Serve bounded turns, then refuse submissions and fail queued jobs."""
        for _ in range(_MAX_WORKER_TURNS):
            try:
                self._serve_one(_WORKER_POLL_S)
            except queue.Empty:
                continue
        self._exhausted.set()
        for _ in range(self._queue.maxsize):
            try:
                result, _operation = self._queue.get_nowait()
            except queue.Empty:
                break
            result.set_exception(RuntimeError(_WORKER_EXHAUSTED))
            self._queue.task_done()

    def run(self, operation: Callable[[], _T], deadline: float, message: str, name: str) -> _T:
        """Share a deadline between queue admission and waiting for the result."""
        result: Future[_T] = Future()
        if self._exhausted.is_set():
            raise RuntimeError(_WORKER_EXHAUSTED)
        try:
            self._queue.put((result, operation), timeout=max(0.0, deadline - monotonic()))
        except queue.Full as error:
            if self._exhausted.is_set():
                raise RuntimeError(_WORKER_EXHAUSTED) from error
            raise TimeoutError(f"{message} waiting for the {name} queue") from error
        # A submission can race with the final drain after checking for exhaustion.
        if self._exhausted.is_set() and not result.done():
            raise RuntimeError(_WORKER_EXHAUSTED)
        try:
            return result.result(timeout=max(0.0, deadline - monotonic()))
        except TimeoutError as error:
            if result.done() and result.exception(timeout=0) is error:
                raise
            raise TimeoutError(message) from error


_DOWNLOAD_WORKER = _Worker()
_CACHE_WORKER = _Worker()


def _start_workers() -> None:
    """Serialize startup separately from timed cache and download jobs."""
    with _WORKER_START_LOCK:
        _DOWNLOAD_WORKER.start()
        _CACHE_WORKER.start()


def _cache_path(system: str, archive: str) -> pathlib.Path:
    """Resolve the platform's user cache directory for this pinned archive."""
    if system == "Windows":
        root = os.environ.get("LOCALAPPDATA")
        if not root:
            raise ActionlintUnavailable(f"actionlint {VERSION}: LOCALAPPDATA is unset")
        cache = pathlib.Path(root)
    elif system == "Darwin":
        cache = pathlib.Path.home() / "Library" / "Caches"
    else:
        root = os.environ.get("XDG_CACHE_HOME")
        cache = pathlib.Path(root) if root else pathlib.Path.home() / ".cache"
    return cache / "fae" / "actionlint" / VERSION / archive


def _archive_details() -> tuple[str, str, str]:
    """Select the system, pinned filename and digest for the current platform."""
    system, machine = platform.system(), platform.machine()
    key = system, MACHINE_ALIASES.get(machine.lower())
    if key not in ARCHIVES:
        raise ActionlintUnavailable(f"actionlint {VERSION} is unavailable for {system}/{machine}")
    suffix, digest = ARCHIVES[key]
    return system, f"actionlint_{VERSION}_{suffix}", digest


def _read_response(url: str, deadline: float) -> bytes:
    """Read up to one byte beyond the cap to detect overflow, with time limits."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("download deadline exceeded")
    data = bytearray()
    with urllib.request.urlopen(url, timeout=min(remaining, NETWORK_TIMEOUT_S)) as response:
        for _ in range(MAX_ARCHIVE_BYTES + 1):
            if monotonic() >= deadline:
                raise TimeoutError("download deadline exceeded")
            chunk = response.read1(min(65536, MAX_ARCHIVE_BYTES + 1 - len(data)))
            if monotonic() >= deadline:
                raise TimeoutError("download deadline exceeded")
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > MAX_ARCHIVE_BYTES:
                break
    raise ValueError(f"archive exceeds {MAX_ARCHIVE_BYTES} bytes")


def _download(url: str) -> bytes:
    """Bound caller latency even if DNS or response headers stall inside urlopen."""
    deadline = monotonic() + DOWNLOAD_DEADLINE_S
    return _DOWNLOAD_WORKER.run(
        partial(_read_response, url, deadline), deadline, "download deadline exceeded", "download",
    )


def _read_cached_file(path: pathlib.Path) -> bytes:
    """Read at most one byte past the cap after a regular-file stat."""
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return b""
    if not stat.S_ISREG(mode):
        return b""
    with path.open("rb") as stream:
        return stream.read(MAX_ARCHIVE_BYTES + 1)


def _locate_and_read_cache(system: str, filename: str) -> tuple[pathlib.Path, bytes]:
    """Resolve the cache path and return it with the bytes found there."""
    path = _cache_path(system, filename)
    return path, _read_cached_file(path)


def _read_cache(system: str, filename: str) -> tuple[pathlib.Path, bytes]:
    """Bound the caller's combined wait for cache resolution, lookup and reading."""
    return _CACHE_WORKER.run(
        partial(_locate_and_read_cache, system, filename), monotonic() + CACHE_DEADLINE_S,
        "cache read deadline exceeded", "cache",
    )


def _store_archive(path: pathlib.Path, archive: bytes) -> None:
    """Publish verified bytes atomically from a temporary file on the same filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = pathlib.Path(stream.name)
        try:
            stream.write(archive)
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _verified_archive(system: str, filename: str, expected: str) -> bytes:
    """Return a verified cache hit or download, verify and publish its replacement."""
    try:
        path, cached = _read_cache(system, filename)
    except ActionlintUnavailable:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} archive {filename}: {error}") from error
    try:
        if len(cached) <= MAX_ARCHIVE_BYTES and hashlib.sha256(cached).hexdigest() == expected:
            return cached
        archive = _download(f"{RELEASE_URL}/{path.name}")
        actual = hashlib.sha256(archive).hexdigest()
        if actual != expected:
            raise ValueError(f"checksum mismatch (expected {expected}, got {actual})")
        _CACHE_WORKER.run(
            partial(_store_archive, path, archive), monotonic() + CACHE_DEADLINE_S,
            "cache write deadline exceeded", "cache",
        )
        return archive
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
        raise ActionlintUnavailable(
            f"actionlint {VERSION} archive {path.name}: {error}; "
            f"connect once to fetch actionlint {VERSION} into {path}"
        ) from error


def _check_member(name: str, regular: bool, size: int) -> None:
    """Allow only a regular executable within the decompressed byte ceiling."""
    if not regular:
        raise ActionlintUnavailable(f"actionlint archive member {name} is not a regular file")
    if not 0 <= size <= MAX_BINARY_BYTES:
        raise ActionlintUnavailable(f"actionlint archive member {name} exceeds {MAX_BINARY_BYTES} bytes")


def _extract_binary(archive: bytes, binary: pathlib.Path) -> None:
    """Copy only the named executable from verified archive bytes to a temporary path."""
    try:
        if binary.name == "actionlint.exe":
            with zipfile.ZipFile(io.BytesIO(archive)) as files:
                info = files.getinfo(binary.name)
                mode = stat.S_IFMT(info.external_attr >> 16)
                regular = not info.is_dir() and not info.external_attr & 0x10 and mode in (0, stat.S_IFREG)
                _check_member(binary.name, regular, info.file_size)
                content = files.read(info)
        else:
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as files:
                member = files.getmember(binary.name)
                _check_member(binary.name, member.isfile(), member.size)
                with files.extractfile(member) as stream:
                    content = stream.read(MAX_BINARY_BYTES + 1)
        _check_member(binary.name, True, len(content))
        binary.write_bytes(content)
        binary.chmod(0o700)
    except (KeyError, OSError, EOFError, tarfile.TarError, zipfile.BadZipFile) as error:
        raise ActionlintUnavailable(f"cannot extract actionlint archive member {binary.name}: {error}") from error


def _format_findings(stdout: str, files: set[str]) -> dict[str, list[str]]:
    """Group validated JSON findings by their workflow paths relative to the run folder."""
    findings = json.loads(stdout)
    if not isinstance(findings, list) or not findings:
        raise ValueError("expected a nonempty array of findings")
    by_file: dict[str, list[str]] = {}
    for entry in findings:
        path = pathlib.Path(entry["filepath"]).as_posix()
        line, column = entry["line"], entry["column"]
        message, kind = entry["message"], entry["kind"]
        if path not in files or type(line) is not int or type(column) is not int:
            raise ValueError("unexpected path or position")
        if not isinstance(message, str) or not isinstance(kind, str):
            raise ValueError("expected string message and kind")
        by_file.setdefault(path, []).append(f"{path}:{line}:{column}: {message} [{kind}]")
    return by_file


def lint_workflows(folder: pathlib.Path, files: list[pathlib.Path], config: pathlib.Path) -> dict[str, list[str]]:
    """Lint the paths relative to folder and return formatted findings grouped by path."""
    if not files:
        return {}
    _start_workers()
    system, filename, digest = _archive_details()
    archive = _verified_archive(system, filename, digest)
    relative = [path.relative_to(folder).as_posix() for path in files]
    with tempfile.TemporaryDirectory() as directory:
        binary = pathlib.Path(directory) / ("actionlint.exe" if filename.endswith(".zip") else "actionlint")
        _extract_binary(archive, binary)
        command = [
            str(binary), "-no-color", "-shellcheck=", "-pyflakes=",
            "-config-file", str(config.resolve()), "-format", "{{json .}}",
            *[str(path.resolve()) for path in files],
        ]
        try:
            result = subprocess.run(
                command, cwd=folder, capture_output=True, encoding="utf-8", errors="replace",
                timeout=ACTIONLINT_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ActionlintUnavailable(f"actionlint {VERSION} execution failed: {error}") from error
    if result.returncode == 0:
        return {}
    stderr = result.stderr.partition("\n")[0].rstrip("\r") or "<empty stderr>"
    if result.returncode != 1:
        raise ActionlintUnavailable(f"actionlint {VERSION} rc {result.returncode}: {stderr}")
    try:
        return _format_findings(result.stdout, set(relative))
    except (KeyError, TypeError, ValueError) as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} rc 1, invalid JSON findings: {stderr}") from error

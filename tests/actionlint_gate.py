# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run checksum-pinned actionlint from a fresh temporary executable.

The archive cache stores verified bytes. A download has a 16 MiB archive
limit and a 30-second caller deadline. Cache reads and writes each have a
30-second caller deadline and share one worker slot. A stalled worker can
outlast its caller. A late download or cache read only returns bytes to its
future, and a late cache write can only publish verified bytes atomically.
The lint subprocess has its own 30-second timeout.
"""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import pathlib
import platform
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
_DOWNLOAD_SLOT = threading.BoundedSemaphore(1)
_CACHE_SLOT = threading.BoundedSemaphore(1)
_T = TypeVar("_T")


class ActionlintUnavailable(RuntimeError):
    """The pinned tool or a usable lint result could not be obtained."""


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


def _archive_details() -> tuple[pathlib.Path, str]:
    """Select the pinned file and digest for the current system and CPU."""
    system, machine = platform.system(), platform.machine()
    key = system, MACHINE_ALIASES.get(machine.lower())
    if key not in ARCHIVES:
        raise ActionlintUnavailable(f"actionlint {VERSION} is unavailable for {system}/{machine}")
    suffix, digest = ARCHIVES[key]
    return _cache_path(system, f"actionlint_{VERSION}_{suffix}"), digest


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


def _complete_operation(result: Future[_T], operation: Callable[[], _T], slot: threading.BoundedSemaphore) -> None:
    """Publish the operation's outcome and release its slot even on failure."""
    try:
        value = operation()
    except BaseException as error:
        result.set_exception(error)
    else:
        result.set_result(value)
    finally:
        slot.release()


def _run_with_deadline(
    operation: Callable[[], _T], slot: threading.BoundedSemaphore, deadline: float, message: str, slot_name: str,
) -> _T:
    """Share one caller deadline between slot admission and the daemon worker's result."""
    if not slot.acquire(timeout=max(0.0, deadline - monotonic())):
        raise TimeoutError(f"{message} waiting for the {slot_name} slot")
    result: Future[_T] = Future()
    try:
        worker = threading.Thread(target=_complete_operation, args=(result, operation, slot), daemon=True)
        worker.start()
    except RuntimeError:
        slot.release()
        raise
    try:
        return result.result(timeout=max(0.0, deadline - monotonic()))
    except TimeoutError as error:
        if result.done() and result.exception(timeout=0) is error:
            raise
        raise TimeoutError(message) from error


def _download(url: str) -> bytes:
    """Bound caller latency even if DNS or response headers stall inside urlopen."""
    deadline = monotonic() + DOWNLOAD_DEADLINE_S
    return _run_with_deadline(
        partial(_read_response, url, deadline), _DOWNLOAD_SLOT, deadline, "download deadline exceeded", "download",
    )


def _read_cached_file(path: pathlib.Path) -> bytes:
    """Read at most one byte past the cap from an existing regular cache file."""
    if not path.is_file():
        return b""
    with path.open("rb") as stream:
        return stream.read(MAX_ARCHIVE_BYTES + 1)


def _read_cache(path: pathlib.Path) -> bytes:
    """Bound the caller's wait for both cache lookup and reading."""
    return _run_with_deadline(
        partial(_read_cached_file, path), _CACHE_SLOT, monotonic() + CACHE_DEADLINE_S,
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


def _verified_archive(path: pathlib.Path, expected: str) -> bytes:
    """Return a verified cache hit or download, verify and publish its replacement."""
    try:
        cached = _read_cache(path)
        if len(cached) <= MAX_ARCHIVE_BYTES and hashlib.sha256(cached).hexdigest() == expected:
            return cached
        archive = _download(f"{RELEASE_URL}/{path.name}")
        actual = hashlib.sha256(archive).hexdigest()
        if actual != expected:
            raise ValueError(f"checksum mismatch (expected {expected}, got {actual})")
        _run_with_deadline(
            partial(_store_archive, path, archive), _CACHE_SLOT, monotonic() + CACHE_DEADLINE_S,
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
    archive_path, digest = _archive_details()
    archive = _verified_archive(archive_path, digest)
    relative = [path.relative_to(folder).as_posix() for path in files]
    with tempfile.TemporaryDirectory() as directory:
        binary = pathlib.Path(directory) / ("actionlint.exe" if archive_path.suffix == ".zip" else "actionlint")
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

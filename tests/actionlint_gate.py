# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the digest-pinned actionlint release binary from PATH.

For nonempty input, select the platform and take one absolute deadline of 30
seconds. One worker thread per call then locates actionlint with
shutil.which, resolves the entry with os.path.realpath and reads at most 64 MiB
plus one byte through a single descriptor after checking that it refers to a
regular file. The table contains SHA-256 digests of the executable members of
the six v1.7.12 release archives verified against the release checksum list on
2026-12-03.

On POSIX the worker checks the temporary root and every ancestor before use:
each must be a directory owned by uid 0 or the effective uid, and one writable
by group or others must carry the sticky bit. It writes the verified bytes to a
new file in a private directory created under that root, so a change to the
PATH entry or its target after verification cannot affect the binary that
runs, and no other user can rename entries in the parent of that directory.
Windows skips the root check because its per-user temporary folder is
protected by access control lists that os.stat does not report.

The caller starts the worker with _thread.start_new_thread, which returns
without waiting for Python thread bootstrap, so a stalled bootstrap cannot
block the caller past the deadline. The worker names itself actionlint-gate
(which registers it with the threading module as a dummy thread) and only then
enters its first step, so a call that reports any step has a registered,
findable worker. A call that reports the worker start stage has a worker that
has not yet entered its first step: it may not have run yet, or it may already
be registered under its name. Either way it stops at its first step once it
reaches it. A dummy thread cannot be joined, and CPython before 3.13 may keep a
finished one listed in threading.enumerate, so a caller that needs to know the
worker finished tracks the return of its body (_work, which sets call.done in
its finally block) rather than the thread list.

The caller waits for the worker until the deadline. Each worker step (PATH
lookup, binary read, temporary directory check, binary copy, execution,
cleanup) is named, and the caller reports the current step if the deadline
passes. The caller then marks the call abandoned, kills a published child and
raises ActionlintUnavailable. The worker stops before its next step, kills a
child it starts after abandonment, and removes its private directory on every
path. A worker blocked inside a system call stays blocked until that call
returns, so the deadline bounds the caller and not that thread or the
directory it created. A _thread worker does not delay interpreter exit. The
gate uses no network.
"""

from __future__ import annotations

import _thread
import contextlib
import hashlib
import json
import os
import pathlib
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

VERSION = "1.7.12"
BINARY_DIGESTS = {
    # actionlint_1.7.12_linux_amd64.tar.gz sha256: 8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
    ("Linux", "amd64"): ("actionlint", "c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4"),
    # actionlint_1.7.12_linux_arm64.tar.gz sha256: 325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6
    ("Linux", "arm64"): ("actionlint", "ac0323433c2853ec3fb978c611430c5b3dc5d43c58d1a1ec031b00ab572beb60"),
    # actionlint_1.7.12_darwin_amd64.tar.gz sha256: 5b44c3bc2255115c9b69e30efc0fecdf498fdb63c5d58e17084fd5f16324c644
    ("Darwin", "amd64"): ("actionlint", "d1f7cee75ae2873609bd9567b4600bebc5315a5e733e73202987a44fafdd53b2"),
    # actionlint_1.7.12_darwin_arm64.tar.gz sha256: aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f
    ("Darwin", "arm64"): ("actionlint", "8db11704dc296f096216db4db65d86cd7f0ebfdf4c38453a1da276b137b88388"),
    # actionlint_1.7.12_windows_amd64.zip sha256: 6e7241b51e6817ea6a047693d8e6fed13b31819c9a0dd6c5a726e1592d22f6e9
    ("Windows", "amd64"): ("actionlint.exe", "54ca21be3de4c7cfa26914aa8b61bd76bf573ef3caac5f80d110558cdf241718"),
    # actionlint_1.7.12_windows_arm64.zip sha256: cadcf7ea4efe3a68728893813643cebe1185e5b1d4be5b96245f65c9a4d5ea41
    ("Windows", "arm64"): ("actionlint.exe", "dc172c9dd32275b4a563143a318a48c91dff44fabafb23b7d1a05ed9c106a488"),
}
MACHINE_ALIASES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
MAX_BINARY_BYTES = 64 * 1024 * 1024
ACTIONLINT_TIMEOUT_S = 30.0
CLEANUP_TIMEOUT_S = 5.0
MAX_PATH_DEPTH = 256
THREAD_NAME = "actionlint-gate"
STAGE_START = "worker start"
STAGE_LOOKUP = "PATH lookup"
STAGE_READ = "binary read"
STAGE_CHECK = "temporary directory check"
STAGE_COPY = "binary copy"
STAGE_EXECUTE = "execution"
STAGE_CLEANUP = "cleanup"
INSTALL_HINT = (
    f"Install the actionlint {VERSION} release binary, for example with mise as aqua:rhysd/actionlint@{VERSION} "
    "with its install folder (not the mise shim, which resolves to mise itself) on PATH, "
    f"or the binary from the v{VERSION} release archive (a Go-built actionlint does not carry the release digest)."
)


class ActionlintUnavailable(RuntimeError):
    """The pinned tool or a usable lint result could not be obtained."""


def _binary_details() -> tuple[str, str, str]:
    """Return the release member name, platform name and digest for this host."""
    system, machine = platform.system(), platform.machine()
    key = system, MACHINE_ALIASES.get(machine.lower())
    if key not in BINARY_DIGESTS:
        raise ActionlintUnavailable(f"actionlint {VERSION} is unavailable for {system}/{machine}")
    member, digest = BINARY_DIGESTS[key]
    return member, f"{system}/{key[1]}", digest


def _read_binary(path: str) -> bytes:
    """Read a regular file to EOF or one byte over the cap, preserving read errors if close also fails."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ActionlintUnavailable(f"actionlint {VERSION} binary {path} is not a regular file")
        data = bytearray()
        limit = MAX_BINARY_BYTES + 1
        # A nonempty read advances by at least one byte.
        for _ in range(limit):
            chunk = os.read(fd, min(65536, limit - len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if len(data) == limit:
                raise ActionlintUnavailable(f"actionlint {VERSION} binary {path} exceeds {MAX_BINARY_BYTES} bytes")
        result = bytes(data)
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.close(fd)
    return result


def _verified_binary(entry: str, platform_name: str, expected: str) -> bytes:
    """Resolve the PATH entry and return its bytes only if they match the release digest."""
    path = entry
    try:
        path = os.path.realpath(entry)
        data = _read_binary(path)
    except OSError as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} could not read binary {path}: {error}") from error
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ActionlintUnavailable(
            f"actionlint {VERSION} checksum mismatch for PATH entry {entry} resolved to {path} "
            f"on {platform_name} (expected {expected}, got {actual}). {INSTALL_HINT}"
        )
    return data


def _write_binary(path: pathlib.Path, data: bytes) -> None:
    """Create path exclusively with mode 0o700 and write data through a binary stream.

    Suppress OSError when closing the stream after a write error and when closing
    the descriptor on any error after os.open, so a failing stream or descriptor
    close never replaces the write, fdopen or stream-close error. Close both
    normally on success.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o700)
    try:
        copy = os.fdopen(fd, "wb", closefd=False)
        try:
            copy.write(data)
        except BaseException:
            with contextlib.suppress(OSError):
                copy.close()
            raise
        copy.close()
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.close(fd)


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


def _is_windows() -> bool:
    """Report whether this host is Windows; tests patch this one predicate."""
    return platform.system() == "Windows"


def _check_directory(path: str, euid: int) -> None:
    """Refuse a path that is not a directory owned by root or the user, unsafely writable."""
    try:
        info = os.stat(path)
    except OSError as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} could not check temporary directory {path}: {error}") from error
    refusal = f"actionlint {VERSION} refuses temporary directory {path}:"
    if not stat.S_ISDIR(info.st_mode):
        raise ActionlintUnavailable(f"{refusal} not a directory")
    if info.st_uid not in (0, euid):
        raise ActionlintUnavailable(f"{refusal} owned by uid {info.st_uid}, expected 0 or {euid}")
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH) and not info.st_mode & stat.S_ISVTX:
        raise ActionlintUnavailable(f"{refusal} writable by group or others without the sticky bit")


def _trusted_temp_root() -> str:
    """Return the resolved temporary root after checking it and every ancestor.

    The walk checks at most MAX_PATH_DEPTH paths from the root up to the
    filesystem root and refuses a deeper path. Windows is skipped and returns
    tempfile.gettempdir(): its per-user temporary folder is protected by access
    control lists that os.stat does not report, so the mode check has nothing
    to read there.
    """
    if _is_windows():
        return tempfile.gettempdir()
    root = os.path.realpath(tempfile.gettempdir())
    euid = os.geteuid()
    path = root
    for _ in range(MAX_PATH_DEPTH):
        _check_directory(path, euid)
        parent = os.path.dirname(path)
        if parent == path:
            return root
        path = parent
    raise ActionlintUnavailable(
        f"actionlint {VERSION} refuses temporary directory {root}: deeper than {MAX_PATH_DEPTH} levels"
    )


class _Abandoned(Exception):
    """Internal signal that the caller stopped waiting for this worker."""


class _Call:
    """State shared by the caller and its worker, guarded by one lock.

    The lock covers stage, abandoned and child. The result and error fields
    are written once by the worker before it sets done and read by the caller
    afterwards.
    """

    def __init__(self, deadline: float) -> None:
        """Start at the first stage with no child, result or error."""
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.deadline = deadline
        self.stage = STAGE_START
        self.abandoned = False
        self.child: subprocess.Popen[str] | None = None
        self.result: subprocess.CompletedProcess[str] | None = None
        self.error: BaseException | None = None


def _enter(call: _Call, stage: str, *, check: bool = True) -> None:
    """Record the current stage, first stopping the worker if the caller abandoned it."""
    with call.lock:
        if check and call.abandoned:
            raise _Abandoned
        call.stage = stage


def _kill_and_reap(child: subprocess.Popen[str]) -> None:
    """Kill the child and collect its output for at most CLEANUP_TIMEOUT_S.

    A child that outlasts that wait is left unreaped with its pipes open.
    """
    child.kill()
    try:
        child.communicate(timeout=CLEANUP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        pass


def _execute(
    call: _Call, binary: pathlib.Path, folder: pathlib.Path, files: list[pathlib.Path], config: pathlib.Path
) -> subprocess.CompletedProcess[str]:
    """Start the private copy, publish the child and collect output until the deadline."""
    failure = f"actionlint {VERSION} execution failed: "
    command = [
        str(binary), "-no-color", "-shellcheck=", "-pyflakes=",
        "-config-file", str(config.resolve()), "-format", "{{json .}}",
        *[str(path.resolve()) for path in files],
    ]
    try:
        child = subprocess.Popen(
            command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace",
        )
    except OSError as error:
        raise ActionlintUnavailable(f"{failure}{error}") from error
    with call.lock:
        call.child = child
        abandoned = call.abandoned
    if abandoned:
        _kill_and_reap(child)
        raise _Abandoned
    try:
        stdout, stderr = child.communicate(timeout=max(0.0, call.deadline - time.monotonic()))
    except subprocess.TimeoutExpired as error:
        _kill_and_reap(child)
        raise ActionlintUnavailable(f"{failure}{error}") from error
    return subprocess.CompletedProcess(command, child.returncode, stdout, stderr)


def _remove_directory(call: _Call, directory: str) -> None:
    """Remove the private directory and raise a removal failure unless another error is in flight.

    With an error in flight, the removal failure becomes a note on that error.
    """
    _enter(call, STAGE_CLEANUP, check=False)
    pending = sys.exception()
    try:
        shutil.rmtree(directory)
    except OSError as error:
        message = f"actionlint {VERSION} could not remove {directory}: {error}"
        if pending is None:
            raise ActionlintUnavailable(message) from error
        pending.add_note(message)


def _run_stages(
    call: _Call, steps: tuple[str, str, str], folder: pathlib.Path, files: list[pathlib.Path], config: pathlib.Path
) -> subprocess.CompletedProcess[str]:
    """Run every filesystem and child step in order, stopping at the next stage once abandoned."""
    member, platform_name, digest = steps
    _enter(call, STAGE_LOOKUP)
    entry = shutil.which(member)
    if entry is None:
        raise ActionlintUnavailable(f"actionlint {VERSION} is not on PATH. {INSTALL_HINT}")
    _enter(call, STAGE_READ)
    data = _verified_binary(entry, platform_name, digest)
    _enter(call, STAGE_CHECK)
    root = _trusted_temp_root()
    try:
        directory = tempfile.mkdtemp(dir=root)
    except OSError as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} could not create a directory in {root}: {error}") from error
    try:
        _enter(call, STAGE_COPY)
        binary = pathlib.Path(directory) / member
        _write_binary(binary, data)
        _enter(call, STAGE_EXECUTE)
        return _execute(call, binary, folder, files, config)
    finally:
        _remove_directory(call, directory)


def _work(
    call: _Call, steps: tuple[str, str, str], folder: pathlib.Path, files: list[pathlib.Path], config: pathlib.Path
) -> None:
    """Worker body: name the thread, store the result or exception, ignore abandonment, then signal completion."""
    try:
        threading.current_thread().name = THREAD_NAME
        call.result = _run_stages(call, steps, folder, files, config)
    except _Abandoned:
        pass
    except BaseException as error:
        call.error = error
    finally:
        call.done.set()


def _abandon(call: _Call) -> str | None:
    """Abandon an unfinished call, kill a published child and return the stage it reached.

    Return None if the worker finished first.
    """
    with call.lock:
        if call.done.is_set():
            return None
        call.abandoned = True
        if call.child is not None:
            call.child.kill()
        return call.stage


def _await(call: _Call) -> subprocess.CompletedProcess[str]:
    """Wait for the worker until the deadline and return its result or re-raise its exception."""
    try:
        finished = call.done.wait(timeout=max(0.0, call.deadline - time.monotonic()))
    except BaseException:
        _abandon(call)
        raise
    if not finished:
        stage = _abandon(call)
        if stage is not None:
            raise ActionlintUnavailable(
                f"actionlint {VERSION} did not finish {stage} within {ACTIONLINT_TIMEOUT_S:g} s"
            )
    if call.error is not None:
        raise call.error
    assert call.result is not None
    return call.result


def _start_worker(call: _Call, steps: tuple[str, str, str], folder: pathlib.Path, files: list[pathlib.Path],
                  config: pathlib.Path) -> None:
    """Start the worker without waiting for its bootstrap.

    A RuntimeError from the thread start becomes ActionlintUnavailable with no
    stage; no worker exists and no state outlives the call. Other errors
    propagate unchanged.
    """
    try:
        _thread.start_new_thread(_work, (call, steps, folder, files, config))
    except RuntimeError as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} could not start its worker thread: {error}") from error


def lint_workflows(folder: pathlib.Path, files: list[pathlib.Path], config: pathlib.Path) -> dict[str, list[str]]:
    """Lint the paths relative to folder and return formatted findings grouped by path.

    One worker thread per call, started with _thread.start_new_thread and
    named actionlint-gate once it runs, is the concurrency bound. The caller
    waits for it until one absolute deadline of ACTIONLINT_TIMEOUT_S taken
    after the platform check, then raises
    ActionlintUnavailable naming the stage reached. A tool failure, a
    nonzero status other than 1 and malformed findings also raise
    ActionlintUnavailable; an unexpected worker exception is re-raised
    unchanged.
    """
    if not files:
        return {}
    steps = _binary_details()
    call = _Call(time.monotonic() + ACTIONLINT_TIMEOUT_S)
    relative = [path.relative_to(folder).as_posix() for path in files]
    _start_worker(call, steps, folder, files, config)
    result = _await(call)
    if result.returncode == 0:
        return {}
    stderr = result.stderr.partition("\n")[0].rstrip("\r") or "<empty stderr>"
    if result.returncode != 1:
        raise ActionlintUnavailable(f"actionlint {VERSION} rc {result.returncode}: {stderr}")
    try:
        return _format_findings(result.stdout, set(relative))
    except (KeyError, TypeError, ValueError) as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} rc 1, invalid JSON findings: {stderr}") from error

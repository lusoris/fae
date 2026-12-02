# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read UTF-8 within an explicit deadline and byte ceiling.

At most eight readers can be outstanding. Slot admission and collecting child
output each use the supplied finite deadline. After bounded cleanup, a child without
an exit status keeps its slot in the locked pending set. Admission polls the
pending readers before trying for a slot and between timed acquire steps.
A single daemon also waits on pending readers for up to five seconds per
run, with at most 100 rounds. It stops early if the set empties. At the limit
the daemon starts a fresh window if a child added during the run is still
pending. Adding a child when the daemon is idle starts it again. If starting
the daemon raises RuntimeError, the calling thread waits for one window in
the same bounded steps without holding the pending lock. Admission and both
reaping paths together return each slot once. A cleanup timeout keeps its PID
diagnostic and receives a note about the start failure. A cleanup timeout or
interrupt propagates after the slot is accounted for.

Accepted risk: A child still pending when the daemon or fallback window ends
keeps its slot. That child alone does not start a fresh window. If no other
child starts another window, the child stays unreaped after it exits (a zombie
on POSIX) until a later admission poll reaps it or the parent process exits.
"""

from __future__ import annotations

import errno
import math
import pathlib
import subprocess
import sys
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic

DEFAULT_DEADLINE_S = 10.0
DEFAULT_MAX_BYTES = 1024 * 1024
REAP_DEADLINE_S = 5.0
ADMISSION_POLLS_PER_SECOND = 20
ADMISSION_POLL_S = 1 / ADMISSION_POLLS_PER_SECOND
MAX_OUTSTANDING_READERS = 8
PENDING_REAP_WINDOW_S = 5.0
PENDING_REAP_ROUNDS = 100
PENDING_REAP_STEP_S = PENDING_REAP_WINDOW_S / PENDING_REAP_ROUNDS
_READER_SLOTS = BoundedSemaphore(MAX_OUTSTANDING_READERS)
_PENDING_LOCK = Lock()
_PENDING_READERS: set[subprocess.Popen[bytes]] = set()
_PENDING_REAPER: Thread | None = None

# Child status 2 is a non-regular file, 3 is another OS error, and 4 is a value error.
_READER = """\
import errno
import os
import stat
import sys

def fail(status, message):
    sys.stderr.buffer.write(message.encode("utf-8", errors="backslashreplace"))
    sys.exit(status)

def refuse():
    fail(2, f"{errno.EINVAL}\\nexpected a regular file")

def open_file(path):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_BINARY", 0)
    try:
        return os.open(path, flags)
    except OSError as error:
        # Windows can refuse a directory at open, and Unix can refuse a socket or device.
        if error.errno in (errno.EACCES, errno.ENXIO, errno.ENODEV, getattr(errno, "EOPNOTSUPP", None)):
            try:
                mode = os.stat(path).st_mode
            except OSError:
                raise error from None
            if not stat.S_ISREG(mode):
                refuse()
        raise

def read_regular_file(path, limit):
    fd = open_file(path)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            refuse()
        data = bytearray()
        while len(data) < limit:
            chunk = os.read(fd, min(limit - len(data), 65536))
            if not chunk:
                break
            data.extend(chunk)
        return data
    finally:
        os.close(fd)

try:
    sys.stdout.buffer.write(read_regular_file(sys.argv[1], int(sys.argv[2])))
except OSError as error:
    fail(3, f"{error.errno}\\n{error.strerror or error}")
except ValueError as error:
    fail(4, str(error))
"""


def _reap_reader(reader: subprocess.Popen[bytes], path: pathlib.Path) -> None:
    """Wait for a killed reader, then drain its pipes, with one retry for a failed wait.

    A cleanup timeout raises TimeoutError with the PID. If the first wait was
    interrupted, KeyboardInterrupt takes precedence over a retry timeout.
    """
    try:
        try:
            reader.wait(timeout=REAP_DEADLINE_S)
        except subprocess.TimeoutExpired:
            reader.wait(timeout=REAP_DEADLINE_S)
        except KeyboardInterrupt:
            try:
                reader.wait(timeout=REAP_DEADLINE_S)
            except subprocess.TimeoutExpired:
                pass  # Preserve the interrupt and hand off the pending reader.
            raise
        # On Windows this also joins the pipe reader threads after the child exits.
        reader.communicate(timeout=REAP_DEADLINE_S)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{path.name}: reader PID {reader.pid} cleanup exceeded {REAP_DEADLINE_S} s") from error


def _poll_pending_readers() -> None:
    """Release one slot for each exited child among the at most eight pending readers."""
    with _PENDING_LOCK:
        for reader in tuple(_PENDING_READERS):
            if reader.poll() is not None:
                _PENDING_READERS.remove(reader)
                _READER_SLOTS.release()


def _wait_pending_reader(reader: subprocess.Popen[bytes], timeout: float) -> None:
    """Wait outside the lock and return the slot only if admission has not claimed it."""
    try:
        reader.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return
    with _PENDING_LOCK:
        if reader in _PENDING_READERS:
            _PENDING_READERS.remove(reader)
            _READER_SLOTS.release()


def _start_pending_reaper() -> RuntimeError | None:
    """Start the daemon under the pending lock, or return its thread-start failure."""
    global _PENDING_REAPER
    worker = Thread(target=_reap_pending_readers, args=(_PENDING_READERS.copy(),),
                    name="bounded-read-reaper", daemon=True)
    try:
        worker.start()
    except RuntimeError as error:
        return error
    _PENDING_REAPER = worker
    return None


def _wait_for_pending_readers() -> None:
    """Wait on pending children outside the lock for at most one reaping window."""
    deadline = monotonic() + PENDING_REAP_WINDOW_S
    for _ in range(PENDING_REAP_ROUNDS):
        with _PENDING_LOCK:
            if not _PENDING_READERS:
                return
            pending = tuple(_PENDING_READERS)
        for reader in pending:
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            _wait_pending_reader(reader, min(remaining, PENDING_REAP_STEP_S))
        if monotonic() >= deadline:
            break


def _reap_pending_readers(initial: set[subprocess.Popen[bytes]]) -> None:
    """Reap pending children and arrange one more window if new children remain."""
    global _PENDING_REAPER
    _wait_for_pending_readers()
    with _PENDING_LOCK:
        _PENDING_REAPER = None
        start_error = _start_pending_reaper() if _PENDING_READERS.difference(initial) else None
    if start_error is not None:
        _wait_for_pending_readers()


def _acquire_reader_slot(deadline_s: float) -> bool:
    """Poll immediately and between bounded acquire steps until admission or timeout."""
    if deadline_s <= 0:
        _poll_pending_readers()
        return _READER_SLOTS.acquire(timeout=0)
    deadline = monotonic() + deadline_s
    attempts = math.ceil(deadline_s) * ADMISSION_POLLS_PER_SECOND
    for _ in range(attempts):
        _poll_pending_readers()
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        if _READER_SLOTS.acquire(timeout=min(remaining, ADMISSION_POLL_S)):
            if monotonic() <= deadline:
                return True
            _READER_SLOTS.release()
            break
    return False


def _finish_reader(reader: subprocess.Popen[bytes] | None, cleanup_error: BaseException | None = None) -> None:
    """Return the slot or hand off a pending child, falling back if the daemon cannot start."""
    if reader is None or reader.returncode is not None:
        _READER_SLOTS.release()
        return
    with _PENDING_LOCK:
        # Each pending child already owns a slot, so the set cannot exceed the semaphore bound.
        _PENDING_READERS.add(reader)
        start_error = _start_pending_reaper() if _PENDING_REAPER is None else None
    if start_error is not None:
        if cleanup_error is not None:
            cleanup_error.add_note(f"could not start reader reaper: {start_error}")
        _wait_for_pending_readers()


def _communicate_reader(
    reader: subprocess.Popen[bytes], path: pathlib.Path, deadline_s: float
) -> tuple[bytes, bytes]:
    """Collect output within the read deadline and clean up a failed reader."""
    failed = True
    try:
        result = reader.communicate(timeout=deadline_s)
        failed = False
        return result
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{path.name}: read did not finish within {deadline_s} s") from error
    finally:
        try:
            if failed:
                try:
                    reader.kill()
                except KeyboardInterrupt:
                    reader.kill()
                    raise
                finally:
                    _reap_reader(reader, path)
        finally:
            try:
                reader.stdout.close()
            finally:
                reader.stderr.close()


def _raise_reader_error(status: int, stderr: bytes, path: pathlib.Path) -> None:
    """Translate the child's status and diagnostic to the caller's exception."""
    message = stderr.decode("utf-8", errors="replace").rstrip("\r\n")
    number, separator, reason = message.partition("\n")
    if status == 2 and separator and number == str(errno.EINVAL):
        raise OSError(errno.EINVAL, reason, path)
    if status == 3 and separator and number.isdecimal():
        raise OSError(int(number), reason, path)
    if status == 4:
        raise ValueError(f"{path.name}: {message}")
    detail = f": {message}" if message else ""
    raise OSError(f"{path.name}: reader exited with status {status}{detail}")


def read_text_within(
    path: pathlib.Path,
    deadline_s: float = DEFAULT_DEADLINE_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> str:
    """Read at most `max_bytes` of UTF-8 within separate admission, read and cleanup deadlines."""
    if max_bytes < 0:
        raise ValueError(f"max_bytes must be non-negative, got {max_bytes}")
    if "\x00" in str(path):
        raise ValueError(f"{path.name!r}: embedded null byte")
    if not math.isfinite(deadline_s):
        raise ValueError(f"deadline_s must be finite, got {deadline_s}")
    if not _acquire_reader_slot(deadline_s):
        raise TimeoutError(f"{path.name}: timed out waiting for a reader slot (limit {MAX_OUTSTANDING_READERS})")
    reader = None
    try:
        reader = subprocess.Popen(
            [sys.executable, "-I", "-c", _READER, str(path), str(max_bytes + 1)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        data, stderr = _communicate_reader(reader, path, deadline_s)
    finally:
        _finish_reader(reader, sys.exception())
    if reader.returncode != 0:
        _raise_reader_error(reader.returncode, stderr, path)
    if len(data) > max_bytes:
        raise ValueError(f"{path.name}: more than {max_bytes} bytes")
    return data.decode("utf-8")

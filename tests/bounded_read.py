# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read UTF-8 within an explicit deadline and byte ceiling.

At most eight readers can be outstanding. Waiting for a reader slot and
collecting child output each use the supplied deadline. Start a daemon
before spawning the child and return the slot immediately if startup fails.
After synchronous cleanup, the daemon receives the reader if it still lacks
an exit status, or a signal to release the slot. The handoff wait allows the
nonnegative read deadline plus four cleanup intervals, capped at
`threading.TIMEOUT_MAX`. If it expires, the caller handles the final reap.
The final reap waits up to 60 seconds and retains the slot if waiting fails.
A cleanup timeout or interrupt propagates after the handoff.
"""

from __future__ import annotations

import errno
import pathlib
import subprocess
import sys
from queue import Empty, Full, Queue
from threading import TIMEOUT_MAX, BoundedSemaphore, Thread

DEFAULT_DEADLINE_S = 10.0
DEFAULT_MAX_BYTES = 1024 * 1024
REAP_DEADLINE_S = 5.0
FINAL_REAP_DEADLINE_S = 60.0
MAX_OUTSTANDING_READERS = 8
_READER_SLOTS = BoundedSemaphore(MAX_OUTSTANDING_READERS)
_HANDOFF_EXPIRED = object()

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
                pass  # Preserve the interrupt and let the daemon reap the reader.
            raise
        # On Windows this also joins the pipe reader threads after the child exits.
        reader.communicate(timeout=REAP_DEADLINE_S)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{path.name}: reader PID {reader.pid} cleanup exceeded {REAP_DEADLINE_S} s") from error


def _wait_and_release_reader_slot(reader: subprocess.Popen[bytes] | None) -> None:
    """Return the slot once the child is reaped, or retain it if the final wait fails."""
    if reader is not None:
        try:
            reader.wait(timeout=FINAL_REAP_DEADLINE_S)
        except (subprocess.TimeoutExpired, OSError):
            return
    _READER_SLOTS.release()


def _reap_handoff(handoff: Queue, deadline_s: float) -> None:
    """Receive the child or mark the handoff expired so the caller can clean up."""
    try:
        reader = handoff.get(timeout=deadline_s)
    except Empty:
        try:
            handoff.put_nowait(_HANDOFF_EXPIRED)
        except Full:
            # The caller delivered the result between the timed get and the put.
            reader = handoff.get_nowait()
        else:
            return
    _wait_and_release_reader_slot(reader)


def _finish_reader(handoff: Queue, reader: subprocess.Popen[bytes] | None) -> None:
    """Send pending cleanup to the daemon or handle it if the daemon timed out."""
    pending = reader if reader is not None and reader.returncode is None else None
    try:
        handoff.put_nowait(pending)
    except Full:
        _wait_and_release_reader_slot(pending)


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
    handoff = Queue(maxsize=1)
    handoff_deadline_s = min(max(0, deadline_s) + 4 * REAP_DEADLINE_S, TIMEOUT_MAX)
    if not _READER_SLOTS.acquire(timeout=deadline_s):
        raise TimeoutError(f"{path.name}: timed out waiting for a reader slot (limit {MAX_OUTSTANDING_READERS})")
    try:
        Thread(target=_reap_handoff, args=(handoff, handoff_deadline_s), daemon=True).start()
    except BaseException:
        _READER_SLOTS.release()
        raise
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
        _finish_reader(handoff, reader)
    if reader.returncode != 0:
        _raise_reader_error(reader.returncode, stderr, path)
    if len(data) > max_bytes:
        raise ValueError(f"{path.name}: more than {max_bytes} bytes")
    return data.decode("utf-8")

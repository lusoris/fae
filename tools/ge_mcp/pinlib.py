# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read tools/ge_mcp/pin.json and check a checkout against it.

The pin lists every tracked file of the reviewed upstream commit with its
size and sha256. ``verify_tree`` refuses a checkout whose bytes differ from
the reviewed ones, or that holds any entry the pin does not explain (stale
``__pycache__``, a planted module, a symlink), so the launcher never imports
code nobody reviewed.
Stdlib only: the launcher loads this module before its venv packages.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import BinaryIO

CHUNK = 1024 * 1024
MAX_ENTRIES = 100_000
MAX_PIN_BYTES = 4 * CHUNK
MAX_CAUSES = 32
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_ALWAYS = 4
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
OPEN_EXISTING = 3
FILE_SHARE_DELETE = 0x00000004
PIN_RELATIVE = re.compile(r"[A-Za-z0-9._/-]+")
SHA256 = re.compile(r"[0-9A-Fa-f]{64}")


class DiagnosticError(Exception):
    """An error whose message is assembled from value-free diagnostics."""

    def __init__(self, diagnostic: str) -> None:
        """Keep the diagnostic available to callers without formatting the exception."""
        super().__init__(diagnostic)
        self.diagnostic = diagnostic


class PinError(DiagnosticError):
    """The pin file is unreadable or a checkout differs from it."""


def sha256_file(path: Path) -> str:
    """Return the hex sha256 of the file at ``path``, read in 1 MiB chunks."""
    digest = hashlib.sha256()
    with open_regular(path) as handle:
        expected = os.fstat(handle.fileno()).st_size
        remaining = expected
        for _ in range((expected + CHUNK - 1) // CHUNK):
            size = min(CHUNK, remaining)
            block = handle.read(size)
            if len(block) != size:
                raise OSError(errno.EINVAL, "regular file shrank while hashing")
            digest.update(block)
            remaining -= len(block)
        if os.fstat(handle.fileno()).st_size != expected:
            raise OSError(errno.EINVAL, "regular file changed size while hashing")
    return digest.hexdigest()


def os_error_cause(exc: BaseException) -> OSError | None:
    """Find an OSError through causes and unsuppressed contexts within the chain limit."""
    current = exc
    for _ in range(MAX_CAUSES):
        if isinstance(current, OSError):
            return current
        next_error = current.__cause__
        if next_error is None and not current.__suppress_context__:
            next_error = current.__context__
        if next_error is None:
            break
        current = next_error
    return None


def error_kind(exc: BaseException) -> str:
    """Name an exception class and, for OS failures, its symbolic errno."""
    failure = os_error_cause(exc)
    if failure is None:
        return type(exc).__name__
    return f"{type(failure).__name__} ({errno.errorcode.get(failure.errno, 'UNKNOWN_ERRNO')})"


def checked_diagnostic(exc: DiagnosticError) -> str:
    """Keep the checked message and include the underlying OS classification once."""
    if os_error_cause(exc) is None:
        return exc.diagnostic
    kind = error_kind(exc)
    if kind in exc.diagnostic:
        return exc.diagnostic
    return f"{exc.diagnostic}: {kind}"


class _FileTime(ctypes.Structure):
    """Win32 FILETIME (minwinbase.h): low and high 32-bit words of a timestamp."""

    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _ByHandleFileInformation(ctypes.Structure):
    """Win32 BY_HANDLE_FILE_INFORMATION (fileapi.h) filled by GetFileInformationByHandle."""

    _fields_ = [
        ("dwFileAttributes", ctypes.c_uint32),
        ("ftCreationTime", _FileTime),
        ("ftLastAccessTime", _FileTime),
        ("ftLastWriteTime", _FileTime),
        ("dwVolumeSerialNumber", ctypes.c_uint32),
        ("nFileSizeHigh", ctypes.c_uint32),
        ("nFileSizeLow", ctypes.c_uint32),
        ("nNumberOfLinks", ctypes.c_uint32),
        ("nFileIndexHigh", ctypes.c_uint32),
        ("nFileIndexLow", ctypes.c_uint32),
    ]


def _win_kernel32():
    """Load kernel32 with use_last_error=True and set argtypes and restype for regular-file opens."""
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.CreateFileW.argtypes = (
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    )
    dll.CreateFileW.restype = ctypes.c_void_p
    dll.GetFileInformationByHandle.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(_ByHandleFileInformation),
    )
    dll.GetFileInformationByHandle.restype = ctypes.c_int32
    dll.CloseHandle.argtypes = (ctypes.c_void_p,)
    dll.CloseHandle.restype = ctypes.c_int32
    return dll


def _win_oserror(fallback: str) -> OSError:
    """Build an OSError via ctypes.WinError(ctypes.get_last_error()) on Windows, else fallback."""
    win_error = getattr(ctypes, "WinError", None)
    get_last = getattr(ctypes, "get_last_error", None)
    if win_error is not None and get_last is not None:
        return win_error(get_last())
    return OSError(fallback)


def open_windows_fd(path: Path, *, lock: bool = False, kernel32=None) -> int:
    """Open and inspect the final component of a Windows file on the same handle."""
    dll = _win_kernel32() if kernel32 is None else kernel32
    access = GENERIC_READ | GENERIC_WRITE if lock else GENERIC_READ
    share = FILE_SHARE_READ | FILE_SHARE_WRITE
    if not lock:
        share |= FILE_SHARE_DELETE
    label = "lock" if lock else "regular file"
    handle = dll.CreateFileW(
        str(path), access, share, None, OPEN_ALWAYS if lock else OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, None,
    )
    if handle in (None, -1, INVALID_HANDLE_VALUE):
        raise _win_oserror(f"cannot open {label} path")
    try:
        info = _ByHandleFileInformation()
        if not dll.GetFileInformationByHandle(handle, ctypes.pointer(info)):
            raise _win_oserror(f"cannot inspect {label} handle")
        if info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY):
            if lock:
                raise OSError("lock path is a reparse point or directory")
            raise OSError(errno.EINVAL, "expected a regular file")
        import msvcrt

        fd = msvcrt.open_osfhandle(handle, os.O_RDWR if lock else os.O_RDONLY | os.O_BINARY)
        if fd < 0:
            raise OSError(f"open_osfhandle failed for {label} path")
        return fd
    except BaseException:
        dll.CloseHandle(handle)
        raise


def open_regular(path: Path) -> BinaryIO:
    """Open a regular binary file without waiting on a FIFO or following a final symlink."""
    if nofollow := getattr(os, "O_NOFOLLOW", 0):
        flags = os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
        fd = os.open(path, flags)
    else:
        if os.name != "nt":
            raise OSError(errno.ENOTSUP, "no atomic no-follow open on this platform")
        fd = open_windows_fd(path)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "expected a regular file")
        return os.fdopen(fd, "rb")
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise


def _pin_files(pin: dict) -> dict:
    """Validate metadata and the relative names before they can appear in diagnostics."""
    files = pin.get("files")
    if not isinstance(files, dict) or not files:
        raise PinError("pin.json lists no files")
    if len(files) > MAX_ENTRIES:
        raise PinError(f"pin.json lists more than {MAX_ENTRIES} files")
    for rel, entry in files.items():
        if (not isinstance(rel, str) or not PIN_RELATIVE.fullmatch(rel)
                or any(part in {"", ".", ".."} for part in rel.split("/"))):
            raise PinError("pin.json file names must be relative POSIX names with safe ASCII components")
        sha = entry.get("sha256") if isinstance(entry, dict) else None
        size = entry.get("size") if isinstance(entry, dict) else None
        if not isinstance(sha, str) or not SHA256.fullmatch(sha) or type(size) is not int or size < 0:
            raise PinError(f"pin.json entry {rel} must be an object with a 64-hex sha256 and a non-negative integer size")
    return files


def load_pin(path: Path) -> dict:
    """Read a bounded regular pin file and validate its JSON file list."""
    try:
        with open_regular(path) as handle:
            if os.fstat(handle.fileno()).st_size > MAX_PIN_BYTES:
                raise PinError(f"pin.json exceeds {MAX_PIN_BYTES} bytes")
            data = handle.read(MAX_PIN_BYTES + 1)
    except OSError as exc:
        raise PinError(f"cannot read pin.json as a regular file: {error_kind(exc)}") from exc
    if len(data) > MAX_PIN_BYTES:
        raise PinError(f"pin.json exceeds {MAX_PIN_BYTES} bytes")
    try:
        pin = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise PinError("pin.json is not valid UTF-8 JSON") from exc
    if not isinstance(pin, dict):
        raise PinError("pin.json is not a JSON object")
    _pin_files(pin)
    return pin


def _check_file(checkout: Path, rel: str, want: dict) -> str:
    """Return the sha256 of one pinned file after checking type and size; wrap read OSErrors."""
    path = checkout / rel
    try:
        if not path.is_file() or path.is_symlink():
            raise PinError(f"{rel}: missing or not a regular file")
        size = path.stat().st_size
        if size != want.get("size"):
            raise PinError(f"{rel}: size {size} != pinned {want.get('size')}")
        got = sha256_file(path)
    except OSError as exc:
        raise PinError(f"{rel}: cannot read: {error_kind(exc)}") from exc
    if got != want["sha256"].lower():
        raise PinError(f"{rel}: sha256 differs from the pin")
    return got


def _explained(pin: dict) -> set[str]:
    """Return every pinned file plus every folder that holds one, as posix paths."""
    names = set(pin["files"])
    for rel in pin["files"]:
        parts = rel.split("/")
        names.update("/".join(parts[:depth]) for depth in range(1, len(parts)))
    return names


def extra_entries(checkout: Path, pin: dict) -> list[str]:
    """Return sorted paths under ``checkout`` the pin does not explain; symlinks always count.

    The top-level ``.git`` is skipped. An unpinned file can shadow a pinned
    one at import (a ``core/`` package beats ``core.py``; a top-level
    ``asyncio.py`` beats the stdlib while the checkout leads ``sys.path``),
    so hashing the pinned files alone is not enough.
    """
    explained = _explained(pin)
    found: list[str] = []
    seen = 0

    def refuse(exc: OSError) -> None:
        """Refuse a folder os.walk cannot list; by default it skips it and hides its children."""
        raise PinError(f"cannot list checkout entries: {error_kind(exc)}") from exc

    for top, dirs, files in os.walk(checkout, onerror=refuse):
        base = Path(top).relative_to(checkout)
        if base == Path("."):
            dirs[:] = [name for name in dirs if name != ".git"]
            files = [name for name in files if name != ".git"]
        for name in [*dirs, *files]:
            seen += 1
            if seen > MAX_ENTRIES:
                raise PinError(f"checkout holds more than {MAX_ENTRIES} entries")
            rel = (base / name).as_posix()
            if rel not in explained or (Path(top) / name).is_symlink():
                found.append(rel)
    return sorted(found)


def verify_tree(checkout: Path, pin: dict) -> None:
    """Refuse ``checkout`` unless every pinned file and the licence hash match and nothing else is there."""
    hashes = {}
    for rel, want in sorted(_pin_files(pin).items()):
        hashes[rel] = _check_file(checkout, rel, want)
    licence = pin.get("license")
    if not isinstance(licence, dict):
        raise PinError("pin has no license object")
    rel = licence.get("file")
    if not isinstance(rel, str) or rel not in hashes:
        raise PinError("license.file must name a pinned file")
    licence_hash = licence.get("sha256")
    if not isinstance(licence_hash, str) or licence_hash.lower() != hashes[rel]:
        raise PinError(f"{rel}: license.sha256 differs from the file hash")
    extra = extra_entries(checkout, pin)
    if extra:
        raise PinError(f"checkout holds {len(extra)} unpinned entries")

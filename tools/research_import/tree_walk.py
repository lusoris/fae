# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Bounded tree listing, identity-checked reads, deadlines and output helpers shared by the research import tools.

``entries`` walks with an explicit folder stack (no recursion, no
``os.walk``), counts each entry as ``os.scandir`` yields it and raises as
soon as the count passes the bound, so a single wide folder is never listed
in full first. It returns ``(path, status)`` pairs, the status taken
without following links at listing time. It refuses a root that is a
symlink, a Windows reparse point (junction) or not a folder, never descends
into a link, and raises the ``OSError`` of a folder it cannot read instead
of skipping it. Each queued folder is opened without following links
(``O_DIRECTORY | O_NOFOLLOW``) and must be the same folder (device and
inode) that its parent listed, so a folder swapped for a symlink or another
folder mid-walk is refused, never walked. Platforms without ``scandir`` on
a folder handle (Windows) compare a fresh ``lstat`` instead.

``open_regular`` opens a path without following a final symlink and checks
on the open handle that it is the very file (device and inode) recorded at
listing time, so a file swapped for a symlink, pipe or other file, or a
parent folder swapped for a link to an outside copy, is refused, never read.
``snapshot`` and ``recheck`` compare a second listing with the first so a
tree that changed during a run fails it instead of passing. ``same_target``
tells whether two command-line paths name one file (by normalised,
case-folded path or by file identity), so a tool can refuse to write an
output over one of its own inputs.

``deadline`` bounds a block in wall-clock or CPU time with ``setitimer``
and restores the caller's own timer and handler afterwards. ``tsv_field``
escapes every control, line separator, bidi control and lone surrogate so
a printed name cannot forge or hide output or break a UTF-8 write.
``write_atomic`` and ``stage_text`` write through a temporary file in the
destination folder, so a failed write leaves the previous file whole.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import pathlib
import signal
import stat
import tempfile
import threading
import time

CHUNK = 1024 * 1024
OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
              | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0))
DIR_FLAGS = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_CLOEXEC", 0))
FD_LISTING = os.scandir in os.supports_fd and hasattr(os, "O_DIRECTORY")
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
CONTROLS = [*range(0x20), 0x7F, *range(0x80, 0xA0), 0x061C, 0x200E, 0x200F, 0x2028, 0x2029,
            *range(0x202A, 0x202F), *range(0x2066, 0x206A), *range(0xD800, 0xE000)]
ESCAPES = str.maketrans({**{chr(code): f"\\u{code:04x}" for code in CONTROLS},
                         "\\": "\\\\", "\t": "\\t", "\r": "\\r", "\n": "\\n"})
CLOCKS = {"real": ("ITIMER_REAL", "SIGALRM", time.monotonic),
          "cpu": ("ITIMER_VIRTUAL", "SIGVTALRM", time.process_time)}


def is_link(info) -> bool:
    """Return True for a symlink or a Windows reparse point such as a directory junction."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & REPARSE)


def same_file(a, b) -> bool:
    """Return True when two status results name the same file (device and inode)."""
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def same_target(first: pathlib.Path, second: pathlib.Path) -> bool:
    """Return True when two paths name one file: equal once made absolute, normalised and case-folded, or one existing file.

    Case folding refuses ``a.tsv`` against ``A.tsv`` even on a case-sensitive
    disk; the identity check catches hard links and symlinks.
    """
    names = [os.path.normcase(os.path.abspath(path)).casefold() for path in (first, second)]
    if names[0] == names[1]:
        return True
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def check_root(tree: pathlib.Path):
    """Return the root's status; ValueError unless ``tree`` is a real folder (links and junctions refused)."""
    refused = f"{tree}: not a directory (a symlinked root is refused)"
    try:
        info = tree.lstat()
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(refused) from exc
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(refused)
    return info


@contextlib.contextmanager
def open_listing(folder: pathlib.Path, listed):
    """Yield a scandir iterator over ``folder`` after checking it is still the folder that was listed.

    The folder handle stays open until the block ends, because each listed
    entry's ``stat`` is taken relative to it.
    """
    if not FD_LISTING:
        now = os.lstat(folder)
        if is_link(now) or not stat.S_ISDIR(now.st_mode) or not same_file(now, listed):
            raise ValueError(f"{folder}: changed between listing and reading")
        with os.scandir(folder) as listing:
            yield listing
        return
    fd = os.open(folder, DIR_FLAGS)
    try:
        if not same_file(os.fstat(fd), listed):
            raise ValueError(f"{folder}: changed between listing and reading")
        with os.scandir(fd) as listing:
            yield listing
    finally:
        os.close(fd)


def entry_status(folder: pathlib.Path, item):
    """Return the no-follow status of one listed entry (fresh ``lstat`` where the listing has no inode)."""
    info = item.stat(follow_symlinks=False)
    if not info.st_ino:
        info = os.lstat(folder / item.name)
    return info


def entries(tree: pathlib.Path, limit: int) -> list:
    """Return sorted ``(path, status)`` for everything below ``tree``; ValueError past ``limit``."""
    found, stack = [], [(tree, check_root(tree))]
    for _ in range(limit + 2):
        if not stack:
            return sorted(found, key=lambda pair: pair[0])
        folder, listed = stack.pop()
        with open_listing(folder, listed) as listing:
            for item in listing:
                pair = (folder / item.name, entry_status(folder, item))
                found.append(pair)
                if len(found) > limit:
                    raise ValueError(f"{tree}: more than {limit} entries")
                if stat.S_ISDIR(pair[1].st_mode) and not is_link(pair[1]):
                    stack.append(pair)
    raise ValueError(f"{tree}: more than {limit} entries")


def snapshot(pairs: list) -> frozenset:
    """Return a comparable record of a listing: path, type, identity, size and change time per entry."""
    return frozenset((str(path), info.st_mode, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                     for path, info in pairs)


def recheck(tree: pathlib.Path, limit: int, before: frozenset) -> None:
    """List ``tree`` again; ValueError if anything was added, removed, swapped or changed since ``before``."""
    if snapshot(entries(tree, limit)) != before:
        raise ValueError(f"{tree}: changed during the run")


def open_regular(path: pathlib.Path, listed=None) -> tuple:
    """Return (binary handle, stat) of the regular file at ``path``; ValueError or OSError otherwise.

    ``listed`` is the status recorded when the file was listed; without it a
    fresh ``lstat`` stands in. The opened handle must be that same regular
    file (device and inode), so a swap of the file or of a parent folder
    between listing and reading is caught even without ``O_NOFOLLOW``.
    """
    before = listed if listed is not None else os.lstat(path)
    if is_link(before) or not stat.S_ISREG(before.st_mode):
        raise ValueError(f"{path}: not a regular file")
    handle = os.fdopen(os.open(path, OPEN_FLAGS), "rb")
    info = os.fstat(handle.fileno())
    if not stat.S_ISREG(info.st_mode) or not same_file(info, before):
        handle.close()
        raise ValueError(f"{path}: changed between listing and reading")
    return handle, info


def read_regular(path: pathlib.Path, limit: int) -> bytes:
    """Return the bytes of the regular file at ``path``; ValueError past ``limit`` bytes, never reading more."""
    handle, _ = open_regular(path)
    with handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path}: over {limit} bytes")
    return data


def handle_digest(handle, limit: int) -> tuple:
    """Return (bytes read, sha256 hex) of an open binary handle, reading at most ``limit`` + 1 bytes."""
    digest, size = hashlib.sha256(), 0
    for _ in range(limit // CHUNK + 2):
        block = handle.read(min(CHUNK, limit + 1 - size))
        if not block:
            break
        size += len(block)
        digest.update(block)
    return size, digest.hexdigest()


def tsv_field(text: str) -> str:
    """Escape backslash, tab, CR, LF, every other control and lone surrogates so ``text`` prints as one inert TSV field.

    A lone surrogate is how Python holds a name byte that is not UTF-8; left
    raw it cannot be written as UTF-8, so it prints as ``\\udcXX``.
    """
    return text.translate(ESCAPES)


def can_alarm() -> bool:
    """Return True where ``deadline`` can run: POSIX interval timers, called from the main thread."""
    return (hasattr(signal, "setitimer") and hasattr(signal, "SIGVTALRM")
            and threading.current_thread() is threading.main_thread())


@contextlib.contextmanager
def deadline(seconds: float, what: str, clock: str = "real"):
    """Raise TimeoutError if the block runs past ``seconds`` of wall-clock (``real``) or CPU (``cpu``) time.

    The caller's own handler and any timer it had running on the same clock
    are restored afterwards, the timer shortened by the time spent here.
    Where ``can_alarm`` is False the block runs without a deadline; callers
    that need one check ``can_alarm`` first.
    """
    if not can_alarm():
        yield
        return
    timer_name, signal_name, now = CLOCKS[clock]
    which, signum = getattr(signal, timer_name), getattr(signal, signal_name)

    def expire(_signum, _frame) -> None:
        raise TimeoutError(f"{what} passed the {seconds} s deadline")

    previous = signal.signal(signum, expire)
    started = now()
    old_delay, old_interval = signal.setitimer(which, seconds)
    try:
        yield
    finally:
        signal.setitimer(which, 0)
        signal.signal(signum, previous)
        if old_delay:
            signal.setitimer(which, max(old_delay - (now() - started), 1e-6), old_interval)


def discard(path: str) -> None:
    """Remove a temporary file, ignoring one that is already gone."""
    with contextlib.suppress(OSError):
        os.unlink(path)


def stage_text(path: pathlib.Path, text: str) -> str:
    """Write ``text`` to a new temporary file beside ``path`` and return its name; nothing is left on failure."""
    path = pathlib.Path(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    except BaseException:
        discard(tmp)
        raise
    return tmp


def write_atomic(path: pathlib.Path, text: str) -> None:
    """Replace ``path`` with ``text`` in one rename; on failure the previous file stays whole."""
    tmp = stage_text(path, text)
    try:
        os.replace(tmp, path)
    except BaseException:
        discard(tmp)
        raise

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
of skipping it.

Nothing below the root is reached by path name. The root is opened once
without following links (``O_DIRECTORY | O_NOFOLLOW``); every folder and
file below it is opened relative to its parent's descriptor, one name at a
time, again without following links, and each folder must be the very
folder (device and inode) its parent listed. A folder swapped for a
symlink, a junction or another folder at any depth is therefore refused,
never walked or read through, even when the swap is undone before the
run ends. Where these descriptor calls are missing (``NO_FOLLOW_WALK`` is
False, as on Windows) the walk refuses to run instead of falling back to
path names, which would follow a swapped folder.

``open_regular`` opens a file without following any link (relative to the
root's descriptor when a root is given) and checks on the open handle that
it is the very file recorded at listing time. ``snapshot`` and ``recheck``
compare a second listing with the first (type, identity, size, change
and status-change times) and, given digests, hash each read file again, so
a tree that changed during a run fails it, also after a same-size write
whose modification time was put back. ``same_target`` tells whether two
command-line paths name one file (by normalised, case-folded path, by the
same path with its folders' links resolved, or by file identity), so a
tool can refuse to write an output over one of its own inputs.

``entries`` and ``recheck`` can start below the root (``below``): each
folder on the way is opened relative to the last without following links,
so a symlinked ancestor of the listed folder is refused, not followed;
``check_below`` returns the status of such a folder the same way.

``deadline`` bounds a block in wall-clock or CPU time with ``setitimer``
and restores the caller's own timer and handler afterwards, also when the
timer fires while it is being stopped; ``stop_alarm`` ends a wall-clock
deadline early, before a step that must not be cut in half. ``tsv_field``
escapes every control, format, private-use, unassigned and separator
character other than space (zero-width and tag characters included), so a
printed name cannot forge or hide output or break a UTF-8 write.
``write_atomic`` and ``stage_text`` write through a temporary file in the
destination folder that takes the old file's permission bits (or the
umask default) and is synced to disk before it is renamed, so a failed
write or a power loss leaves the previous file whole. ``write_at`` does the
same relative to a folder descriptor the caller pinned and checked, so a
folder swapped in its path after the check is never written into.
``write_new`` creates a file that must not exist yet and syncs it.
``MAX_RECEIPT_BYTES`` is the largest member receipt ``reconcile.py`` writes
and ``check_tree.py`` reads, one bound for both. ``MAX_FOLDERS`` bounds the
distinct folders a receipt's names imply, counted by ``folder_count``, one
bound and one count for both as well.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import pathlib
import secrets
import signal
import stat
import tempfile
import threading
import time
import unicodedata

CHUNK = 1024 * 1024
MAX_RECEIPT_BYTES = 8 * 1024 * 1024
MAX_FOLDERS = 80_000
OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
              | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0))
DIR_FLAGS = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_CLOEXEC", 0))
NEW_FLAGS = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_CLOEXEC", 0))
NO_FOLLOW_WALK = (os.scandir in os.supports_fd and os.open in os.supports_dir_fd
                  and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"))
NO_WALK_REASON = ("a safe walk needs os.scandir on a folder descriptor and no-follow opens relative to it; "
                  "walking by path name would follow a swapped folder")
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
CONTROLS = [*range(0x20), 0x7F, *range(0x80, 0xA0), 0x061C, 0x200E, 0x200F, 0x2028, 0x2029,
            *range(0x202A, 0x202F), *range(0x2066, 0x206A), *range(0xD800, 0xE000)]
ESCAPES = str.maketrans({**{chr(code): f"\\u{code:04x}" for code in CONTROLS},
                         "\\": "\\\\", "\t": "\\t", "\r": "\\r", "\n": "\\n"})
HIDDEN = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs"})
CLOCKS = {"real": ("ITIMER_REAL", "SIGALRM", time.monotonic),
          "cpu": ("ITIMER_VIRTUAL", "SIGVTALRM", time.process_time)}


def is_link(info) -> bool:
    """Return True for a symlink or a Windows reparse point such as a directory junction."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & REPARSE)


def same_file(a, b) -> bool:
    """Return True when two status results name the same file (device and inode)."""
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def path_names(path: pathlib.Path) -> set:
    """Return the NFC, case-folded absolute name of ``path`` and the same name with every link in it resolved."""
    absolute = os.path.abspath(path)
    return {unicodedata.normalize("NFC", os.path.normcase(name)).casefold()
            for name in (absolute, os.path.realpath(absolute))}


def same_target(first: pathlib.Path, second: pathlib.Path) -> bool:
    """Return True when two paths name one file: equal names (as given or with links resolved) or one existing file.

    Case folding refuses ``a.tsv`` against ``A.tsv`` even on a case-sensitive
    disk, and NFC refuses a composed accented letter against its base letter
    plus a combining accent, which a normalization-blind disk keeps as one
    name. Resolving links catches two not-yet-existing outputs reached
    through a symlinked folder; the identity check catches hard links.
    """
    if path_names(first) & path_names(second):
        return True
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def folder_count(names: list) -> int:
    """Return the number of distinct folders above the sorted ``names``, counted without building them.

    A name adds each folder it does not share with the name before it; two
    names share exactly the folders whose ``/`` lies in their common prefix.
    """
    count, previous = 0, ""
    for name in names:
        count += name.count("/") - os.path.commonprefix([previous, name]).count("/")
        previous = name
    return count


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
def open_root(tree: pathlib.Path):
    """Yield a no-follow descriptor of the real folder ``tree``; ValueError where no safe walk exists or for a link."""
    if not NO_FOLLOW_WALK:
        raise ValueError(f"{tree}: refused on this platform ({NO_WALK_REASON})")
    listed = check_root(tree)
    fd = os.open(tree, DIR_FLAGS)
    try:
        if not same_file(os.fstat(fd), listed):
            raise ValueError(f"{tree}: changed between listing and reading")
        yield fd
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def open_below(root_fd: int, parts: tuple, flags: int) -> int:
    """Return a new descriptor for ``parts`` below ``root_fd``: each folder opened relative to the last, no link followed.

    The last part is opened with ``flags``; every part before it must be a
    real folder. An empty, ``.`` or ``..`` part raises ValueError.
    """
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"not a plain path below the root: {'/'.join(parts)!r}")
    fd = root_fd
    try:
        for index, part in enumerate(parts):
            child = os.open(part, flags if index == len(parts) - 1 else DIR_FLAGS, dir_fd=fd)
            previous, fd = fd, child
            if previous != root_fd:
                os.close(previous)
    except BaseException:
        if fd != root_fd:
            with contextlib.suppress(OSError):
                os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def open_folder(root_fd: int, tree: pathlib.Path, parts: tuple, listed):
    """Yield a scandir iterator over the folder ``parts`` below the root, checked to be the folder that was listed.

    The folder descriptor stays open until the block ends, because each
    listed entry's ``stat`` is taken relative to it. ``listed`` None (the
    starting folder of a walk below the root) skips the identity check; the
    no-follow opens still refuse a link on the way.
    """
    if not parts:
        with os.scandir(root_fd) as listing:
            yield listing
        return
    fd = open_below(root_fd, parts, DIR_FLAGS)
    try:
        if listed is not None and not same_file(os.fstat(fd), listed):
            raise ValueError(f"{tree.joinpath(*parts)}: changed between listing and reading")
        with os.scandir(fd) as listing:
            yield listing
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def entries(tree: pathlib.Path, limit: int, below: tuple = (), below_info=None) -> list:
    """Return sorted ``(path, status)`` for everything below ``tree`` (or below its folder ``below``); ValueError past ``limit``.

    ``below`` names a folder under the root by its parts; each is opened
    relative to the last without following links. ``below_info``, when
    given, is that folder's status from ``check_below`` and must still match.
    """
    found = []
    with open_root(tree) as root_fd:
        stack = [(tuple(below), below_info)]
        for _ in range(limit + 2):
            if not stack:
                return sorted(found, key=lambda pair: pair[0])
            parts, listed = stack.pop()
            with open_folder(root_fd, tree, parts, listed) as listing:
                for item in listing:
                    info = item.stat(follow_symlinks=False)
                    found.append((tree.joinpath(*parts, item.name), info))
                    if len(found) > limit:
                        raise ValueError(f"{tree}: more than {limit} entries")
                    if stat.S_ISDIR(info.st_mode) and not is_link(info):
                        stack.append(((*parts, item.name), info))
    raise ValueError(f"{tree}: more than {limit} entries")


def check_below(tree: pathlib.Path, parts: tuple):
    """Return the status of the real folder ``parts`` below ``tree``, opened one name at a time without following links.

    FileNotFoundError when a part is absent; OSError (``ELOOP`` or
    ``ENOTDIR``) when a part is a link or not a folder.
    """
    with open_root(tree) as root_fd:
        fd = open_below(root_fd, tuple(parts), DIR_FLAGS)
        try:
            return os.fstat(fd)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)


def snapshot(pairs: list) -> frozenset:
    """Return a comparable record of a listing: path, type, identity, size, change and status-change time per entry."""
    return frozenset((str(path), info.st_mode, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                      info.st_ctime_ns) for path, info in pairs)


def recheck(tree: pathlib.Path, limit: int, before: frozenset, digests: dict | None = None,
            below: tuple = (), below_info=None) -> None:
    """List ``tree`` (or its folder ``below``) again and hash each file in ``digests`` again; ValueError if anything changed.

    ``digests`` maps a read file's path to ``(listed status, sha256 hex)``;
    each file is reopened below the root without following links. With
    digests the listing is taken once more after the hashing, so a file
    added while the files were hashed fails the run too.
    """
    changed = f"{tree.joinpath(*below)}: changed during the run"
    if snapshot(entries(tree, limit, below, below_info)) != before:
        raise ValueError(changed)
    for path, (listed, digest) in (digests or {}).items():
        handle, _ = open_regular(path, listed, tree)
        with handle:
            if handle_digest(handle, listed.st_size) != (listed.st_size, digest):
                raise ValueError(changed)
    if digests and snapshot(entries(tree, limit, below, below_info)) != before:
        raise ValueError(changed)


def open_regular(path: pathlib.Path, listed=None, root: pathlib.Path | None = None) -> tuple:
    """Return (binary handle, stat) of the regular file at ``path``; ValueError or OSError otherwise.

    ``listed`` is the status recorded when the file was listed; without it a
    fresh ``lstat`` stands in. With ``root`` the file is opened relative to
    the root's descriptor, one name at a time, following no link at any
    depth; without it (a single file named on the command line) only the
    last name is opened without following. The opened handle must be that
    same regular file (device and inode).
    """
    before = listed if listed is not None else os.lstat(path)
    if is_link(before) or not stat.S_ISREG(before.st_mode):
        raise ValueError(f"{path}: not a regular file")
    if root is None:
        fd = os.open(path, OPEN_FLAGS)
    else:
        with open_root(root) as root_fd:
            fd = open_below(root_fd, pathlib.Path(path).relative_to(root).parts, OPEN_FLAGS)
    handle = os.fdopen(fd, "rb")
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


def escape_hidden(char: str) -> str:
    """Return ``char``, or its ``\\u``/``\\U`` escape when it is a control, format, private, unassigned or separator character other than space."""
    if char == " " or unicodedata.category(char) not in HIDDEN:
        return char
    code = ord(char)
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"


def tsv_field(text: str) -> str:
    """Escape backslash, tab, CR, LF and every hidden character so ``text`` prints as one inert, visible TSV field.

    Hidden: Unicode controls, format characters (zero-width, bidi, tag),
    lone surrogates, private-use and unassigned code points, and line,
    paragraph and space separators other than the plain space. A lone
    surrogate is how Python holds a name byte that is not UTF-8; left raw it
    cannot be written as UTF-8, so it prints as ``\\udcXX``.
    """
    return "".join(escape_hidden(char) for char in text.translate(ESCAPES))


def can_alarm() -> bool:
    """Return True where ``deadline`` can run: POSIX interval timers, called from the main thread."""
    return (hasattr(signal, "setitimer") and hasattr(signal, "SIGVTALRM")
            and threading.current_thread() is threading.main_thread())


@contextlib.contextmanager
def deadline(seconds: float, what: str, clock: str = "real"):
    """Raise TimeoutError if the block runs past ``seconds`` of wall-clock (``real``) or CPU (``cpu``) time.

    The caller's own handler and any timer it had running on the same clock
    are restored afterwards, the timer shortened by the time spent here;
    the handler is restored even when the timer fires while it is being
    stopped. Where ``can_alarm`` is False the block runs without a
    deadline; callers that need one check ``can_alarm`` first.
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
        try:
            try:
                signal.setitimer(which, 0)
            finally:
                signal.signal(signum, previous)
        finally:
            if old_delay:
                signal.setitimer(which, max(old_delay - (now() - started), 1e-6), old_interval)


def stop_alarm() -> None:
    """Stop the wall-clock timer of an active ``deadline`` so the rest of its block runs to the end; a no-op where ``can_alarm`` is False.

    A step that must not be cut in half (a pair of renames, a rollback)
    calls this first. A timer that fires while it is being stopped raises
    its TimeoutError here, before that step begins.
    """
    if can_alarm():
        signal.setitimer(signal.ITIMER_REAL, 0)


def discard(path: str) -> None:
    """Remove a temporary file, ignoring one that is already gone."""
    with contextlib.suppress(OSError):
        os.unlink(path)


def target_mode(path, dir_fd: int | None = None) -> int:
    """Return the permission bits a replacement of ``path`` keeps: the old regular file's, else 0o666 less the umask."""
    try:
        info = os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        info = None
    if info is not None and stat.S_ISREG(info.st_mode):
        return stat.S_IMODE(info.st_mode)
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def set_mode(fd: int, name, mode: int) -> None:
    """Set the permission bits of an open file, by descriptor where the platform allows it."""
    os.chmod(fd if os.chmod in os.supports_fd else name, mode)


def fill(fd: int, data: bytes) -> None:
    """Write all of ``data`` to ``fd``, then sync it to disk; OSError on a write that makes no progress."""
    view = memoryview(data)
    for _ in range(len(data) + 1):
        if not view:
            break
        written = os.write(fd, view)
        if written <= 0:
            raise OSError(errno.EIO, "write made no progress")
        view = view[written:]
    os.fsync(fd)


def write_new(name, data: bytes, mode: int, dir_fd: int | None = None) -> None:
    """Create ``name`` (relative to ``dir_fd`` when given), which must not exist yet, with ``data`` and ``mode``, synced.

    No link is followed and an existing file is never opened; on failure the
    file this call created is removed.
    """
    fd = os.open(name, NEW_FLAGS, 0o600, dir_fd=dir_fd)
    try:
        try:
            set_mode(fd, name, mode)
            fill(fd, data)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name, dir_fd=dir_fd)
        raise


def stage_text(path: pathlib.Path, text: str) -> str:
    """Write ``text`` to a new temporary file beside ``path``, with the mode ``path`` keeps, synced, and return its name.

    Nothing is left on failure.
    """
    path = pathlib.Path(path)
    mode = target_mode(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        try:
            set_mode(fd, tmp, mode)
            fill(fd, text.encode("utf-8"))
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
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


def write_at(folder_fd: int, name: str, text: str) -> None:
    """Replace ``name`` in the folder open as ``folder_fd`` with ``text`` in one rename made relative to that descriptor.

    The temporary file is created and renamed relative to the descriptor,
    so a folder swapped into the output path after the caller checked the
    descriptor is never written into. On failure the previous file stays
    whole and the temporary file is removed.
    """
    tmp = f".{name}.{secrets.token_hex(8)}.tmp"
    write_new(tmp, text.encode("utf-8"), target_mode(name, folder_fd), folder_fd)
    try:
        os.replace(tmp, name, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp, dir_fd=folder_fd)
        raise

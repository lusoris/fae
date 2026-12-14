# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Fetch the pinned ge-mcp upstream, check a checkout, or regenerate the pin.

``fetch`` (the default) clones the commit in tools/ge_mcp/pin.json into the
git-ignored .cache/ge-mcp/src under a byte-preserving git policy (no
line-ending or filter conversion), checks every file against the pin, and syncs
.cache/ge-mcp/venv to the hashed lock tools/ge_mcp/requirements.txt. It
never installs or runs upstream code. ``check`` repeats the checks only.
``pin`` writes the pin from a reviewed checkout to a temporary file in the same
folder and replaces the target in one step (a failed write leaves the old pin
unchanged and exits 2 with the reason), and refuses a checkout whose tracked
files differ from the commit. Stdlib only; every subprocess call goes
through one injectable runner with a timeout, and the default runner starts
only the programs on ``PROGRAMS``.

A fresh clone lands in a ``src.partial-*`` sibling folder and moves to
``src`` after the pinned worktree verifies, so an interrupted clone never leaves a
``src`` the next fetch would reuse. Fetch creates a venv in an absent or
empty folder using ``uv venv --no-clear`` and preserves nonempty folders
when the venv is incomplete or missing. A complete venv is reused only when
its sync receipt is a regular file naming the current lock; any other complete
venv is deleted and rebuilt from the hashed lock.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import functools
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection, Iterator
from pathlib import Path
from subprocess import TimeoutExpired
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
GIT_TIMEOUT = 300
UV_TIMEOUT = 600
COMMIT = re.compile(r"[0-9a-f]{40}")
BYTE_ATTRIBUTES = ("text", "eol", "ident", "filter", "working-tree-encoding", "crlf")
BYTE_POLICY = "* " + " ".join(f"-{name}" for name in BYTE_ATTRIBUTES) + "\n"
BYTE_POLICY_BEGIN = b"# BEGIN ge-mcp fetch byte policy"
BYTE_POLICY_END = b"# END ge-mcp fetch byte policy"
BYTE_POLICY_BLOCK = b"\n".join((BYTE_POLICY_BEGIN, BYTE_POLICY.encode("ascii") + BYTE_POLICY_END, b""))
POLICY_MARKER = re.compile(rb"^(?:" + BYTE_POLICY_BEGIN + rb"|" + BYTE_POLICY_END + rb")\r?(?:\n|\Z)", re.M)
REPAIR_JOURNAL = "checkout-repair.json"
MAX_METADATA_BYTES = 4 * 1024 * 1024
PROGRAMS = frozenset({"git", "uv", "systemctl", "systemd-run"})
COMMAND_LABELS = {
    ("git", "rev-parse"): "git rev-parse", ("git", "ls-files"): "git ls-files",
    ("git", "ls-tree"): "git ls-tree", ("git", "cat-file"): "git cat-file",
    ("git", "clone"): "git clone", ("git", "fetch"): "git fetch",
    ("git", "clone", "--no-checkout"): "git clone --no-checkout",
    ("git", "config"): "git config", ("git", "check-attr"): "git check-attr",
    ("git", "checkout"): "git checkout", ("git", "checkout-index"): "git checkout-index",
    ("git", "diff"): "git diff", ("uv", "venv"): "uv venv", ("uv", "pip"): "uv pip sync",
    ("systemctl", "--user", "is-active"): "systemctl --user is-active",
    ("systemctl", "--user", "stop"): "systemctl stop",
    ("systemd-run",): "systemd-run",
}
REGULAR_MODES = frozenset({"100644", "100755"})
PARTIAL_PREFIX = "src.partial-"

Runner = Callable[[list[str], Path, float], tuple[int, str | bytes, str]]


def load_sibling(name: str) -> ModuleType:
    """Load tools/ge_mcp/<name>.py by path; tools/ge_mcp is not a package on sys.path."""
    spec = importlib.util.spec_from_file_location(f"ge_mcp_{name}", HERE / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load a ge-mcp sibling module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launch = load_sibling("launch")
emit = launch.emit
pinlib = launch.pinlib
emit_error = emit.error


class FetchError(pinlib.DiagnosticError):
    """A fetch, check or pin step failed; the message says which and why."""


class CheckoutConversions(FetchError):
    """Verification found only pinned files written with CRLF conversion."""

    def __init__(self, message: str, paths: dict[str, str]) -> None:
        """Keep the original verification message and the converted path/blob pairs."""
        super().__init__(message)
        self.paths = paths


def checkout_dir(root: Path) -> Path:
    """Return the git-ignored upstream checkout folder under ``root``."""
    return root / ".cache" / "ge-mcp" / "src"


def venv_dir(root: Path) -> Path:
    """Return the git-ignored venv folder under ``root``."""
    return root / ".cache" / "ge-mcp" / "venv"


def venv_python(root: Path) -> Path:
    """Return the venv interpreter: Scripts/python.exe on Windows, bin/python elsewhere."""
    if os.name == "nt":
        return venv_dir(root) / "Scripts" / "python.exe"
    return venv_dir(root) / "bin" / "python"


@functools.lru_cache(maxsize=1)
def git_local_env_vars() -> frozenset[str]:
    """Cache Git's list of repository-local environment names, without inherited Git settings."""
    env = git_environment()
    try:
        done = subprocess.run(["git", "rev-parse", "--local-env-vars"], env=env, capture_output=True, text=True,
                              timeout=GIT_TIMEOUT, check=False)
    except (OSError, TimeoutExpired, UnicodeError) as exc:
        raise FetchError(f"git rev-parse --local-env-vars: cannot discover repository environment: {pinlib.error_kind(exc)}") from exc
    names = done.stdout.split()
    if done.returncode:
        raise FetchError(f"git rev-parse --local-env-vars: exit {done.returncode}")
    if not names or any(not re.fullmatch(r"GIT_[A-Z0-9_]+", name) for name in names):
        raise FetchError("git rev-parse --local-env-vars: invalid repository environment names")
    return frozenset(names)


def git_environment(repository_local: Collection[str] | None = None) -> dict[str, str]:
    """Isolate discovery from Git config and ordinary Git calls from repository selectors."""
    if repository_local is None:
        env = {name: os.environ[name] for name in ("PATH", "SystemRoot") if name in os.environ}
        return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return {name: value for name, value in os.environ.items() if name not in repository_local}


def subprocess_run(argv: list[str], cwd: Path, timeout: float) -> tuple[int, str | bytes, str]:
    """Run ``argv`` in ``cwd`` with a deadline; return (rc, stdout, stderr).

    ``argv[0]`` must be a bare program name on ``PROGRAMS``; anything else
    raises FetchError before a process starts. Every caller builds its argv
    from literals plus pinned or checked values, the list goes to the
    program as is (no shell), and the allow-list keeps any other program out
    even if a caller changes.

    Output is captured as bytes. stderr is always decoded with ``os.fsdecode``
    (undecodable bytes survive as surrogate escapes, never an error). Git
    ``-z`` stdout is decoded the same way and ``git cat-file blob`` stdout is
    returned as bytes. Any other stdout is decoded as strict UTF-8; invalid
    bytes raise FetchError("<command label>: output is not valid UTF-8").
    """
    if not argv or argv[0] not in PROGRAMS:
        raise FetchError("refusing to run a program outside the ge-mcp runner allow-list")
    env = git_environment(git_local_env_vars()) if argv[0] == "git" else None
    raw = subprocess.run(  # nosemgrep: dangerous-subprocess-use-audit
        argv, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False)
    err = os.fsdecode(raw.stderr)
    if argv[0] == "git" and ("-z" in argv or argv[1:3] == ["cat-file", "blob"]):
        # Git path bytes use the filesystem encoding. fsdecode preserves CR
        # and round-trips undecodable POSIX filename bytes via surrogateescape.
        return raw.returncode, os.fsdecode(raw.stdout) if "-z" in argv else raw.stdout, err
    try:
        return raw.returncode, raw.stdout.decode("utf-8"), err
    except UnicodeDecodeError as exc:
        raise FetchError(f"{command_label(argv)}: output is not valid UTF-8") from exc


def command_label(argv: list[str]) -> str:
    """Select a fixed program and subcommand label without rendering command arguments."""
    for width in (3, 2, 1):
        label = COMMAND_LABELS.get(tuple(argv[:width]))
        if label is not None:
            return label
    return "ge-mcp command"


def _failure_detail(exc: FetchError | OSError) -> str:
    """Render a checked fetch refusal or a filesystem failure class and errno."""
    if isinstance(exc, FetchError):
        return pinlib.checked_diagnostic(exc)
    return f"filesystem operation failed: {pinlib.error_kind(exc)}"


def guarded(run: Runner, argv: list[str], cwd: Path, timeout: float) -> tuple[int, str | bytes, str]:
    """Run one command through ``run``; a timeout or a start failure raises FetchError with context."""
    what = command_label(argv)
    try:
        return run(argv, cwd, timeout)
    except TimeoutExpired as exc:
        raise FetchError(f"{what}: timed out after {timeout:g} s") from exc
    except OSError as exc:
        raise FetchError(f"{what}: cannot start the command: {pinlib.error_kind(exc)}") from exc


def _output(run: Runner, argv: list[str], cwd: Path, timeout: float) -> str | bytes:
    """Run one command through ``run``; return stdout or raise FetchError with context."""
    rc, out, _ = guarded(run, argv, cwd, timeout)
    if rc != 0:
        raise FetchError(f"{command_label(argv)}: exit {rc}")
    return out


def _call(run: Runner, argv: list[str], cwd: Path, timeout: float) -> str:
    """Run a command expected to produce text, including decoded Git paths."""
    out = _output(run, argv, cwd, timeout)
    if not isinstance(out, str):
        raise FetchError(f"{command_label(argv)}: expected text output")
    return out


def _read_metadata(path: Path) -> bytes | None:
    """Read bounded bytes from an optional regular cache metadata file."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    if path.is_symlink():
        raise FetchError("refusing symlinked cache metadata")
    try:
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise FetchError("expected regular cache metadata")
        data = handle.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise FetchError(f"cache metadata exceeds {MAX_METADATA_BYTES} bytes")
    return data


def _policy_attributes(previous: bytes) -> bytes:
    """Keep local lines in order and place the managed attributes last."""
    markers = tuple(POLICY_MARKER.finditer(previous))
    if markers:
        if (len(markers) != 2 or markers[0][0].rstrip(b"\r\n") != BYTE_POLICY_BEGIN
                or markers[1][0].rstrip(b"\r\n") != BYTE_POLICY_END):
            raise FetchError("invalid ge-mcp fetch byte policy markers in .git/info/attributes")
        previous = previous[:markers[0].start()] + previous[markers[1].end():]
    separator = b"\n" if previous and not previous.endswith(b"\n") else b""
    return previous + separator + BYTE_POLICY_BLOCK


def byte_policy(checkout: Path, run: Runner) -> None:
    """Make git write the pinned bytes: no line-ending, ident, filter or encoding conversion.

    ``.git/info/attributes`` outranks every ``.gitattributes`` an upstream
    commit could add, and the local ``core.autocrlf=false`` overrides a
    global ``core.autocrlf=true``. Runs before every checkout.
    """
    attributes = checkout / ".git" / "info" / "attributes"
    try:
        attributes.parent.mkdir(parents=True, exist_ok=True)
        previous = _read_metadata(attributes)
        updated = _policy_attributes(previous or b"")
        if len(updated) > MAX_METADATA_BYTES:
            raise FetchError(f".git/info/attributes exceeds {MAX_METADATA_BYTES} bytes")
        if updated != previous:
            mode = 0o644 if previous is None else stat.S_IMODE(attributes.stat().st_mode)
            _publish(attributes, updated, mode=mode)
    except OSError as exc:
        raise FetchError(f"writing .git/info/attributes failed: {pinlib.error_kind(exc)}") from exc
    _call(run, ["git", "config", "core.autocrlf", "false"], checkout, GIT_TIMEOUT)


def verify_byte_policy(checkout: Path, paths: Collection[str], run: Runner) -> None:
    """Ask Git whether each path has the effective byte-preserving attributes."""
    for path in sorted(paths):
        argv = ["git", "check-attr", "-z", "--all", "--", path]
        fields = _call(run, argv, checkout, GIT_TIMEOUT).split("\0")
        if fields[-1] or (len(fields) - 1) % 3 or any(rel != path for rel in fields[:-1:3]):
            raise FetchError("unexpected git check-attr output")
        values = dict(zip(fields[1::3], fields[2::3], strict=True))
        for attr in BYTE_ATTRIBUTES:
            actual = values.get(attr, "unspecified")
            if actual != "unset":
                raise FetchError("git check-attr found a ge-mcp byte policy mismatch; expected conversion attributes to be unset")


def rematerialize(
    checkout: Path, commit: str, run: Runner, converted: dict[str, str], *, report_restored: bool = False
) -> None:
    """Rewrite only pending conversions; a concurrent save to a converted path can still be lost."""
    paths = refuse_local_edits(checkout, commit, run, converted, use_checkout_policy=False)
    verify_byte_policy(checkout, paths, run)
    for path in sorted(paths):
        argv = ["git", "checkout-index", "--force", "--ignore-skip-worktree-bits", "--", path]
        _call(run, argv, checkout, GIT_TIMEOUT)
    if report_restored:
        emit.report(f"ge-mcp fetch: restored pinned line endings (files: {len(paths)})",
                    launch._lexical_mask, stderr=True)


def read_pin(root: Path) -> dict:
    """Load and sanity-check the committed pin; wrap PinError."""
    try:
        pin = pinlib.load_pin(root / "tools" / "ge_mcp" / "pin.json")
    except pinlib.PinError as exc:
        raise FetchError(f"{exc.diagnostic}") from exc
    commit = pin.get("commit")
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        raise FetchError("pin commit is not a 40-digit lowercase hex sha")
    if not isinstance(pin.get("repo"), str) or not pin["repo"].startswith("https://"):
        raise FetchError("pin repo is not an https URL")
    return pin


def tree_state(checkout: Path, run: Runner) -> tuple[str, set[str]]:
    """Return the checkout HEAD sha and its set of tracked paths."""
    head = _call(run, ["git", "rev-parse", "HEAD"], checkout, GIT_TIMEOUT).strip()
    listing = _call(run, ["git", "ls-files", "-z"], checkout, GIT_TIMEOUT)
    return head, {name for name in listing.split("\0") if name}


def verify(checkout: Path, pin: dict, run: Runner, *, find_conversions: bool = False) -> None:
    """Check the pin and optionally identify a failure caused solely by byte-policy conversions."""
    head, tracked = tree_state(checkout, run)
    if head != pin.get("commit"):
        raise FetchError("checkout HEAD differs from the pinned commit")
    pinned = set(pin["files"])
    missing, extra = pinned - tracked, tracked - pinned
    if missing or extra:
        raise FetchError(f"tracked files differ from the pin: {len(missing)} missing, {len(extra)} extra")
    try:
        pinlib.verify_tree(checkout, pin)
    except pinlib.PinError as exc:
        if find_conversions:
            paths = _verification_conversions(checkout, pin, run)
            if paths:
                raise CheckoutConversions(f"checkout differs from the pin: {exc.diagnostic}", paths) from exc
        raise FetchError(f"checkout differs from the pin: {exc.diagnostic}") from exc


def clone_fresh(root: Path, checkout: Path, pin: dict, run: Runner) -> None:
    """Clone, check out and verify the pin in a partial directory before publishing it.

    An interruption before the rename leaves the final path available for a retry.
    A repair journal left for an earlier commit is retired just before the
    rename: the verified replacement checkout owns no pending repair, and a
    stale journal would make the next fetch refuse it. Retiring and renaming
    happen together under the cache lock, so no other fetch or launcher reads
    the journal between the two steps; the clone and its checks run unlocked.
    Under the lock the final path is rechecked first: another fetch may have
    published it meanwhile, and then this fetch refuses, keeping the journal
    that fetch's later repair may have left, and removes its own partial.
    """
    try:
        checkout.parent.mkdir(parents=True, exist_ok=True)
        partial = Path(tempfile.mkdtemp(prefix=PARTIAL_PREFIX, dir=checkout.parent))
    except OSError as exc:
        raise FetchError(f"cannot prepare clone cache: {pinlib.error_kind(exc)}") from exc
    try:
        _call(run, ["git", "clone", "--no-checkout", pin["repo"], str(partial)], root, GIT_TIMEOUT)
        checkout_pin(partial, pin, run)
        verify(partial, pin, run)
        with _venv_sync_lock(root):
            if os.path.lexists(checkout):
                raise FetchError("another fetch published the checkout first; run fetch again")
            try:
                (checkout.parent / REPAIR_JOURNAL).unlink(missing_ok=True)
                os.rename(partial, checkout)
            except OSError as exc:
                raise FetchError(f"cannot publish the finished clone: {pinlib.error_kind(exc)}") from exc
    except BaseException as exc:
        cleanup_error = None
        try:
            shutil.rmtree(partial)
        except OSError as cleanup:
            cleanup_error = cleanup
        if (isinstance(cleanup_error, FileNotFoundError) and cleanup_error.filename is not None
                and Path(cleanup_error.filename) == partial):
            cleanup_error = None
        if cleanup_error is not None:
            if isinstance(exc, FetchError):
                detail = f"cannot remove incomplete clone: {pinlib.error_kind(cleanup_error)}"
                raise FetchError(f"{exc.diagnostic}; {detail}") from exc
            emit_error(emit.Message.REMOVE_CLONE, launch._lexical_mask,
                       prefix=emit.Message.FETCH_FAILURE, cause=cleanup_error, stderr=True)
        raise


def check_existing(checkout: Path, run: Runner) -> None:
    """Refuse a ``checkout`` folder that is not the top of its own git repository.

    Fetches before this check could leave a folder an interrupted clone
    wrote; git would then work on the enclosing repository instead.
    """
    if checkout.is_symlink() or not checkout.is_dir():
        raise FetchError("ge-mcp checkout exists but is not a folder; remove it and run fetch again")
    if not (checkout / ".git").is_dir():
        raise FetchError("ge-mcp checkout has no .git folder; remove it and run fetch again")
    top = _call(run, ["git", "rev-parse", "--show-toplevel"], checkout, GIT_TIMEOUT).strip()
    if Path(top).resolve() != checkout.resolve():
        raise FetchError("ge-mcp checkout is not the top of its own git repository; remove it and run fetch again")


def venv_ready(root: Path) -> bool:
    """Return whether the venv folder holds both its interpreter and its ``pyvenv.cfg``."""
    return venv_python(root).is_file() and (venv_dir(root) / "pyvenv.cfg").is_file()


def _realpath_allow_missing(path: Path) -> str:
    """Resolve existing components strictly and permit a missing suffix."""
    for entry in (path, *path.parents):
        try:
            entry.lstat()
        except FileNotFoundError:
            continue
        return os.path.join(os.path.realpath(entry, strict=True), *path.relative_to(entry).parts)
    raise FileNotFoundError("no existing ancestor of the cache venv")


def refuse_linked_venv(root: Path) -> None:
    """Refuse a linked cache venv before choosing a lock or changing cache state."""
    venv = venv_dir(root)
    try:
        actual = _realpath_allow_missing(venv)
        expected = os.path.join(_realpath_allow_missing(venv.parent), venv.name)
    except (OSError, RuntimeError) as exc:
        raise FetchError(f"cannot resolve the cache venv location: {pinlib.error_kind(exc)}; remove the link and run fetch again") from exc
    if actual != expected:
        raise FetchError("venv resolves outside its expected location; remove the link and run fetch again")


def ensure_venv(root: Path, run: Runner) -> None:
    """Create an absent or empty venv and preserve the contents of incomplete environments."""
    refuse_linked_venv(root)
    venv = venv_dir(root)
    if venv_ready(root):
        return
    has_config = (venv / "pyvenv.cfg").is_file()
    if venv.is_dir() and not has_config:
        with os.scandir(venv) as entries:
            if next(entries, None) is not None:
                raise FetchError("the cache venv is not a virtual environment")
    if has_config:
        raise FetchError("the cache venv is incomplete; move the folder aside and run fetch again")
    # uv must refuse files that arrive after our check, including when a TTY is available.
    _call(run, ["uv", "venv", "--no-clear", str(venv)], root, UV_TIMEOUT)


def checkout_pin(checkout: Path, pin: dict, run: Runner) -> None:
    """Apply the byte policy and detach without replacing ignored files."""
    byte_policy(checkout, run)
    _detach(checkout, pin, run)


def _detach(checkout: Path, pin: dict, run: Runner) -> None:
    """Check out the requested pin without overwriting ignored files."""
    verify_byte_policy(checkout, pin["files"], run)
    _call(run, ["git", "checkout", "--detach", "--no-overwrite-ignore", pin["commit"]], checkout, GIT_TIMEOUT)


def _unique_entries(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Decode an object in the repair journal and refuse duplicate keys."""
    entries = dict(pairs)
    if len(entries) != len(pairs):
        raise ValueError("duplicate repair journal path")
    return entries


def _read_repair_journal(path: Path) -> dict[str, str]:
    """Read the recorded path and blob pairs, leaving malformed journals in place."""
    try:
        data = _read_metadata(path)
        if data is None:
            return {}
        entries = json.loads(data, object_pairs_hook=_unique_entries)
    except (OSError, ValueError, RecursionError) as exc:
        raise FetchError(f"cannot read checkout repair journal: {pinlib.error_kind(exc)}") from exc
    if not isinstance(entries, dict) or not entries or any(not isinstance(blob, str) for blob in entries.values()):
        raise FetchError("invalid checkout repair journal")
    return entries


def update_existing(checkout: Path, pin: dict, run: Runner) -> None:
    """Preserve edits before updating an existing cache and repair converted text once."""
    check_existing(checkout, run)
    journal = checkout.parent / REPAIR_JOURNAL
    recorded = _read_repair_journal(journal)
    converted = refuse_local_edits(checkout, "HEAD", run, recorded)
    _call(run, ["git", "fetch", "--no-tags", "origin", pin["commit"]], checkout, GIT_TIMEOUT)
    if converted and converted != recorded:
        _write_repair_journal(journal, converted)
    byte_policy(checkout, run)
    if converted or recorded:
        # Finish repairing the old index before checking out a possibly different pin.
        if converted:
            emit.report("ge-mcp fetch: rematerializing the checkout once under the byte policy",
                        launch._lexical_mask, stderr=True)
            rematerialize(checkout, "HEAD", run, converted)
        try:
            refuse_local_edits(checkout, "HEAD", run, {}, use_checkout_policy=False)
            journal.unlink()
        except (FetchError, OSError) as exc:
            raise FetchError(f"cannot complete checkout repair: {_failure_detail(exc)}") from exc
    _detach(checkout, pin, run)
    try:
        verify(checkout, pin, run, find_conversions=not (converted or recorded))
    except CheckoutConversions as exc:
        emit.report("ge-mcp fetch: rematerializing the checkout once under the byte policy",
                        launch._lexical_mask, stderr=True)
        _write_repair_journal(journal, exc.paths)
        rematerialize(checkout, pin["commit"], run, exc.paths, report_restored=True)
        verify(checkout, pin, run)
    else:
        return
    try:
        journal.unlink()
    except OSError as cleanup:
        raise FetchError(f"cannot complete checkout repair: {pinlib.error_kind(cleanup)}") from cleanup


def _write_repair_journal(path: Path, converted: dict[str, str]) -> None:
    """Persist verified conversions before attempting to repair their files."""
    data = json.dumps(converted, sort_keys=True).encode("ascii") + b"\n"
    if len(data) > MAX_METADATA_BYTES:
        raise FetchError(f"cache metadata exceeds {MAX_METADATA_BYTES} bytes")
    _publish(path, data, mode=0o600)


def cmd_fetch(root: Path, run: Runner) -> None:
    """Fetch and verify the pinned worktree, then sync the venv to the hashed lock.

    An existing checkout updates under the cache lock and keeps its repair
    journal until the repair completes. A fresh clone is built outside the
    lock and takes it only to retire a stale journal and publish.
    """
    refuse_linked_venv(root)
    pin = read_pin(root)
    checkout = checkout_dir(root)
    if checkout.exists() or checkout.is_symlink():
        with _venv_sync_lock(root) as launch:
            update_existing(checkout, pin, run)
            _sync_venv(root, run, launch)
    else:
        clone_fresh(root, checkout, pin, run)
        sync_venv(root, run)


def sync_venv(root: Path, run: Runner) -> None:
    """Sync and publish the receipt under the cache's exclusive lock."""
    with _venv_sync_lock(root) as launch:
        _sync_venv(root, run, launch)


@contextlib.contextmanager
def _venv_sync_lock(root: Path) -> Iterator[ModuleType]:
    """Exclude launchers and other fetches while changing the cache checkout or venv."""
    refuse_linked_venv(root)
    try:
        with launch.exclusive_lock(venv_dir(root).parent / launch.SYNC_LOCK, launch.SYNC_WAIT_S):
            yield launch
    except launch.LockBusy as exc:
        raise FetchError(
            f"cannot sync the ge-mcp venv: stop any running launcher or concurrent fetch ({exc.diagnostic})"
        ) from exc
    except (OSError, launch.LaunchError) as exc:
        raise FetchError(f"cannot sync the ge-mcp venv: {pinlib.error_kind(exc)}") from exc


def _receipt_matches(receipt: Path, expected: bytes) -> bool:
    """Return whether the receipt names exactly the lock the venv was last synced from.

    The receipt is opened like launch.verify_requirements opens it: as a regular file, without
    following a final symlink or waiting on a FIFO; any other file is no match.
    """
    try:
        with pinlib.open_regular(receipt) as handle:
            return handle.read(len(expected) + 1) == expected
    except OSError:
        return False


def _discard_venv(root: Path) -> None:
    """Remove a complete venv whose lock is unknown or changed so uv rebuilds it from hash-checked wheels.

    A venv is reused only when its receipt is a regular file naming the current
    lock. Any other venv may hold a distribution of a locked version that was
    installed under other hashes, which a sync of the same version could leave
    in place, so it is rebuilt and every wheel in it is checked against the
    current lock. A venv without both its interpreter and ``pyvenv.cfg`` is
    left in place for ``ensure_venv`` to judge.
    """
    venv = venv_dir(root)
    if not venv_ready(root):
        return
    try:
        shutil.rmtree(venv)
    except OSError as exc:
        raise FetchError(f"cannot remove the stale cache venv: {pinlib.error_kind(exc)}; move it aside and run fetch again") from exc


def _sync_venv(root: Path, run: Runner, launch: ModuleType) -> None:
    """Invalidate the old receipt before mutation and publish only after the hashed lock is synced."""
    refuse_linked_venv(root)
    cache = venv_dir(root).parent
    receipt = cache / launch.SYNC_RECEIPT
    requirements = launch.requirements_bytes(root)
    built_from_lock = _receipt_matches(receipt, launch.requirements_receipt(requirements))
    receipt.unlink(missing_ok=True)
    if not built_from_lock:
        _discard_venv(root)
    ensure_venv(root, run)
    with tempfile.TemporaryDirectory(prefix="sync-", dir=cache) as staged:
        lock = Path(staged) / "requirements.txt"
        lock.write_bytes(requirements)
        sync = ["uv", "pip", "sync", "--python", str(venv_python(root)), "--require-hashes",
                "--only-binary", ":all:", str(lock)]
        _call(run, sync, root, UV_TIMEOUT)
    if launch.requirements_bytes(root) != requirements:
        raise FetchError("requirements.txt changed during venv sync; run fetch again")
    _publish(receipt, launch.requirements_receipt(requirements))


def cmd_check(root: Path, run: Runner) -> None:
    """Verify an existing checkout against the pin."""
    checkout = checkout_dir(root)
    if not checkout.is_dir():
        raise FetchError("no checkout at .cache/ge-mcp/src; run fetch first")
    verify(checkout, read_pin(root), run)


def committed_blobs(checkout: Path, commit: str, run: Runner) -> dict[str, tuple[str, str]]:
    """Return the blob id and Git mode of every entry; refuse anything other than regular files."""
    listing = _call(run, ["git", "ls-tree", "-r", "-z", "--full-tree", commit], checkout, GIT_TIMEOUT)
    blobs = {}
    for entry in (item for item in listing.split("\0") if item):
        meta, _, rel = entry.partition("\t")
        parts = meta.split(" ")
        if len(parts) != 3 or not rel:
            raise FetchError("git ls-tree gave an invalid entry")
        mode, kind, blob = parts
        if mode not in REGULAR_MODES or kind != "blob":
            raise FetchError("git ls-tree returned a non-regular file entry")
        blobs[rel] = (blob, mode)
    return blobs


def _checkout_uses_crlf(eol: str, eolattr: str, autocrlf: str, default_eol: str) -> bool:
    """Apply checkout EOL precedence using Git's interpreted attribute and explicit eol value."""
    if eol == "crlf":
        return eolattr in {"text eol=crlf", "text=auto eol=crlf"}
    if eolattr not in {"", "text", "text=auto"} or eol == "lf":
        return False
    return autocrlf == "true" or (eolattr != "" and autocrlf != "input" and default_eol == "crlf")


def _crlf_paths(checkout: Path, run: Runner, candidates: dict[str, str] | None = None) -> frozenset[str]:
    """Find LF index files with CRLF on disk that the current checkout policy could produce.

    ``candidates`` are the LF index paths seen with CRLF (from ``_crlf_candidates``);
    pass them to avoid listing the checkout a second time.
    """
    if candidates is None:
        candidates = _crlf_candidates(checkout, run)
    if not candidates:
        return frozenset()
    autocrlf = _call(run, ["git", "config", "--type=bool-or-str", "--default=false", "--get", "core.autocrlf"],
                     checkout, GIT_TIMEOUT).strip().lower()
    eol = _call(run, ["git", "config", "--default=native", "--get", "core.eol"],
                checkout, GIT_TIMEOUT).strip().lower()
    default_eol = ("crlf" if os.linesep == "\r\n" else "lf") if eol == "native" else eol
    converted = set()
    for path in sorted(candidates):
        argv = ["git", "check-attr", "-z", "text", "eol", "--", path]
        fields = _call(run, argv, checkout, GIT_TIMEOUT).split("\0")
        if len(fields) != 7 or fields[:2] != [path, "text"] or fields[3:5] != [path, "eol"] or fields[-1]:
            raise FetchError("unexpected git check-attr output")
        # Git's interpreted eolattr distinguishes text from the literal text=set
        # (both render as "set" in check-attr) and accounts for the legacy crlf attribute.
        if _checkout_uses_crlf(fields[5], candidates[path], autocrlf, default_eol):
            converted.add(path)
    return frozenset(converted)


def _crlf_candidates(checkout: Path, run: Runner) -> dict[str, str]:
    """Return LF index paths seen with CRLF on disk and Git's interpreted EOL attributes."""
    listing = _call(run, ["git", "ls-files", "--eol", "-z"], checkout, GIT_TIMEOUT)
    candidates = {}
    for entry in listing.split("\0"):
        info, sep, path = entry.partition("\t")
        eolinfo = info.split(maxsplit=2)
        if sep and len(eolinfo) == 3 and eolinfo[:2] == ["i/lf", "w/crlf"]:
            candidates[path] = eolinfo[2].removeprefix("attr/").rstrip()
    return candidates


def _conversion_fingerprints(checkout: Path, pin: dict, run: Runner) -> tuple[dict, dict[str, str]]:
    """Find candidate CRLF fingerprints whose original Git blobs match the committed pin.

    One rule covers EOL-only saves before and after the detach: a path is a
    candidate only when ``_crlf_paths`` finds that the checkout policy in force
    can write those bytes. Under the byte policy fetch installs, no policy can,
    so a CRLF-only save after the detach is a local edit, never rewritten.
    """
    candidates = _crlf_candidates(checkout, run)
    if not candidates:
        return {}, {}
    producible = _crlf_paths(checkout, run, candidates)
    if not producible:
        return {}, {}
    blobs = committed_blobs(checkout, pin["commit"], run)
    files, paths = {}, {}
    for rel in sorted(producible & blobs.keys() & pin["files"].keys()):
        want = pin["files"][rel]
        if not isinstance(want, dict):
            continue
        blob, _ = blobs[rel]
        expected = _output(run, ["git", "cat-file", "blob", blob], checkout, GIT_TIMEOUT)
        if not isinstance(expected, bytes):
            raise FetchError("git cat-file did not return raw Git blob bytes")
        want_hash = want.get("sha256")
        if not isinstance(want_hash, str) or len(expected) != want.get("size"):
            continue
        if hashlib.sha256(expected).hexdigest() != want_hash.lower():
            continue
        crlf = expected.replace(b"\n", b"\r\n")
        files[rel] = {"size": len(crlf), "sha256": hashlib.sha256(crlf).hexdigest()}
        paths[rel] = blob
    return files, paths


def _verification_conversions(checkout: Path, pin: dict, run: Runner) -> dict[str, str]:
    """Name conversion differences only when the rest of the pin still verifies."""
    try:
        files, paths = _conversion_fingerprints(checkout, pin, run)
        if not paths:
            return {}
        licence = pin.get("license")
        if isinstance(licence, dict):
            rel = licence.get("file")
            licence_hash = licence.get("sha256")
            if (isinstance(rel, str) and rel in files and isinstance(licence_hash, str)
                    and licence_hash.lower() == pin["files"][rel]["sha256"].lower()):
                licence = {**licence, "sha256": files[rel]["sha256"]}
        adjusted = {**pin, "files": {**pin["files"], **files}, "license": licence}
        pinlib.verify_tree(checkout, adjusted)
        if _staged_changes(checkout, pin["commit"], run):
            return {}
    except (FetchError, pinlib.PinError):
        return {}
    return paths


def _blob_conversion(
    checkout: Path, rel: str, entry: tuple[str, str], run: Runner, allow_crlf: bool, filemode: bool
) -> bool | None:
    """Return whether a verified blob is converted, or None for changed bytes or mode.

    True means the working file equals the blob with every LF turned into CRLF,
    False means it equals the blob, None means changed bytes, a changed
    executable bit (when ``filemode``), or a path that is not a regular file
    at its own name. The CRLF comparison reads at most twice the blob's length
    plus one byte through ``pinlib.open_regular`` (no final symlink, no wait on
    a FIFO). Any ``OSError`` becomes FetchError("cannot read a tracked file: ...").
    """
    path = checkout / rel
    blob, mode = entry
    try:
        if path.resolve() != checkout / rel or not path.is_file():
            return None
        if filemode and bool(path.stat().st_mode & stat.S_IXUSR) != (mode == "100755"):
            return None
        if file_digests(path, len(blob))[1] == blob:
            return False
        if not allow_crlf:
            return None
        expected = _output(run, ["git", "cat-file", "blob", blob], checkout, GIT_TIMEOUT)
        if not isinstance(expected, bytes):
            raise FetchError("git cat-file did not return raw Git blob bytes")
        # A CRLF conversion can at most double the byte count; read one byte
        # past that limit to detect larger files without reading them in full.
        with pinlib.open_regular(path) as handle:
            actual = handle.read(2 * len(expected) + 1)
        return True if actual == expected.replace(b"\n", b"\r\n") else None
    except OSError as exc:
        raise FetchError(f"cannot read a tracked file: {pinlib.error_kind(exc)}") from exc


def _staged_changes(checkout: Path, commit: str, run: Runner) -> set[str]:
    """Return paths whose index blobs or modes differ from the committed tree."""
    argv = ["git", "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", commit]
    return set(_call(run, argv, checkout, GIT_TIMEOUT).split("\0")) - {""}


def refuse_local_edits(
    checkout: Path, commit: str, run: Runner, recorded: dict[str, str] | None = None,
    *, use_checkout_policy: bool = True,
) -> dict[str, str]:
    """Refuse edits and return verified blob IDs for pending and discovered conversions."""
    checkout = checkout.resolve()
    changed = _staged_changes(checkout, commit, run)
    blobs = committed_blobs(checkout, commit, run)
    recorded = recorded or {}
    if any(blobs.get(rel, (None,))[0] != blob for rel, blob in recorded.items()):
        raise FetchError("checkout repair journal does not match the current committed blobs")
    crlf_paths = _crlf_paths(checkout, run) if use_checkout_policy else frozenset()
    filemode = _call(run, ["git", "config", "--bool", "--default=true", "--get", "core.fileMode"],
                     checkout, GIT_TIMEOUT).strip() != "false"
    if not filemode:
        emit.report("ge-mcp fetch: skipping executable-bit comparison because core.fileMode is false",
                    launch._lexical_mask, stderr=True)
    repairs = {}
    for rel, entry in blobs.items():
        converted = _blob_conversion(checkout, rel, entry, run, rel in recorded or rel in crlf_paths, filemode)
        if converted is None:
            changed.add(rel)
        elif converted:
            repairs[rel] = entry[0]
    if changed:
        raise FetchError(
            f"checkout has local edits (files: {len(changed)}); "
            "restore them by hand or delete .cache/ge-mcp/src to discard them, then run fetch again"
        )
    return repairs


def file_digests(path: Path, width: int) -> tuple[str, str, int]:
    """Return (sha256, git blob id, size) of the file at ``path`` from one chunked read.

    The file opens through ``pinlib.open_regular``: a final symlink, a FIFO or
    any other non-regular file raises OSError and never blocks. The size comes
    from ``fstat`` on the open descriptor, and the read is bounded by that size
    in ``pinlib.CHUNK`` blocks. The blob id is git's ``sha1("blob <size>\\0" + bytes)``
    for 40-digit ids and the sha256 form for 64-digit ones. A file that holds
    another number of bytes than its size at open is a refusal.
    """
    plain, blob = hashlib.sha256(), hashlib.new("sha1" if width == 40 else "sha256")
    seen = 0
    with pinlib.open_regular(path) as handle:
        size = os.fstat(handle.fileno()).st_size
        blob.update(b"blob %d\0" % size)
        for _ in range(size // pinlib.CHUNK + 2):
            block = handle.read(pinlib.CHUNK)
            if not block:
                break
            plain.update(block)
            blob.update(block)
            seen += len(block)
    if seen != size:
        raise FetchError("a tracked file changed size while it was hashed")
    return plain.hexdigest(), blob.hexdigest(), size


def _old_pin_license(pin: dict) -> dict:
    """Check all reused metadata before accessing the reviewed checkout."""
    licence = pin.get("license")
    if not isinstance(licence, dict):
        raise FetchError("pin has no license object")
    if not isinstance(licence.get("file"), str) or not licence["file"]:
        raise FetchError("pin license.file must be a non-empty string")
    if not isinstance(licence.get("spdx"), str) or not licence["spdx"]:
        raise FetchError("pin license.spdx must be a non-empty string")
    if not isinstance(pin.get("name"), str) or not pin["name"]:
        raise FetchError("pin name must be a non-empty string")
    if not isinstance(pin.get("repo"), str) or not pin["repo"].startswith("https://"):
        raise FetchError("pin repo is not an https URL")
    return licence


def build_pin(checkout: Path, pin_old: dict, tag: str, commit: str, reviewed: str, run: Runner) -> dict:
    """Return a new pin over every file of ``commit``, keys in the committed order.

    The working tree must hold exactly the committed bytes: the tracked set
    equals the commit's entries, every index blob and mode matches, and
    each working file's blob id equals the committed one.
    """
    licence = _old_pin_license(pin_old)
    _, tracked = tree_state(checkout, run)
    blobs = committed_blobs(checkout, commit, run)
    if set(blobs) != tracked:
        staged, dropped = sorted(tracked - set(blobs)), sorted(set(blobs) - tracked)
        raise FetchError(f"index differs from the reviewed commit: {len(staged)} added, {len(dropped)} removed")
    staged = sorted(_staged_changes(checkout, commit, run))
    if staged:
        raise FetchError(f"index differs from the reviewed commit: {len(staged)} staged changes")
    files = {}
    for rel, (expected, _) in sorted(blobs.items()):
        path = checkout / rel
        try:
            if path.is_symlink() or not path.is_file():
                raise FetchError("a tracked entry is not a regular file")
            sha256, blob, size = file_digests(path, len(expected))
        except OSError as exc:
            raise FetchError(f"cannot read a tracked file: {pinlib.error_kind(exc)}") from exc
        if blob != expected:
            raise FetchError("a working file differs from the reviewed commit; pin only a clean checkout")
        files[rel] = {"sha256": sha256, "size": size}
    if licence["file"] not in files:
        raise FetchError("the pin license file is not tracked at the reviewed commit")
    return {
        "schema": 1,
        "name": pin_old["name"],
        "repo": pin_old["repo"],
        "tag": tag,
        "commit": commit,
        "license": {"spdx": licence["spdx"], "file": licence["file"], "sha256": files[licence["file"]]["sha256"]},
        "reviewed": reviewed,
        "files": files,
    }


def _publish(out: Path, data: bytes, *, mode: int = 0o644) -> None:
    """Write, fsync, close and chmod a sibling temporary file before replacing out.

    Keep ownership of the descriptor while writing through the stream.
    Suppress OSError from closing either resource during error handling, and
    propagate a normal-path close error without retrying that close.
    On a publishing OSError, attempt to unlink the temporary path if set
    and raise FetchError from the publishing error, reporting any unlink OSError.
    A non-OSError interruption between temporary file creation and replacement
    leaves the temporary file in place.
    Interrupts between mkstemp returning and the flag update, or between the close and the flag clear,
    are outside the model.
    """
    tmp: Path | None = None
    descriptor_open = False
    try:
        try:
            fd, raw = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=out.parent)
            descriptor_open = True
            tmp = Path(raw)
            handle = os.fdopen(fd, "wb", closefd=False)
            try:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            except BaseException:
                with contextlib.suppress(OSError):
                    handle.close()
                raise
            handle.close()
            try:
                os.close(fd)
                descriptor_open = False
            except OSError:
                descriptor_open = False
                raise
        finally:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
        os.chmod(tmp, mode)
        os.replace(tmp, out)
    except OSError as exc:
        cleanup_exc = None
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError as cleanup:
                cleanup_exc = cleanup
        if cleanup_exc is not None:
            raise FetchError(
                f"writing ge-mcp metadata failed: {pinlib.error_kind(exc)}; "
                f"removing temporary metadata failed: {pinlib.error_kind(cleanup_exc)}"
            ) from exc
        raise FetchError(f"writing ge-mcp metadata failed: {pinlib.error_kind(exc)}") from exc


def cmd_pin(root: Path, tag: str, commit: str, reviewed: str, out: Path, run: Runner) -> None:
    """Rewrite the pin from the checkout, refusing unless HEAD is the reviewed commit."""
    if not COMMIT.fullmatch(commit):
        raise FetchError("--commit must be a 40-digit lowercase hex sha")
    checkout = checkout_dir(root)
    if not checkout.is_dir():
        raise FetchError("no checkout at .cache/ge-mcp/src; run fetch first")
    head, _ = tree_state(checkout, run)
    if head != commit:
        raise FetchError("checkout HEAD differs from --commit; check out the reviewed commit first")
    pin = build_pin(checkout, read_pin(root), tag, commit, reviewed, run)
    try:
        pinlib._pin_files(pin)
    except pinlib.PinError as exc:
        raise FetchError(f"{exc.diagnostic}") from exc
    text = json.dumps(pin, indent=2) + "\n"
    data = text.encode("utf-8")
    if len(data) > pinlib.MAX_PIN_BYTES:
        raise FetchError(f"pin.json exceeds {pinlib.MAX_PIN_BYTES} bytes")
    _publish(out, data)


class _ValueFreeArgumentParser(emit.ArgumentParser):
    """Emit one fixed usage diagnostic for fetch and its subcommands."""

    output_mask = staticmethod(launch._lexical_mask)
    usage_error = emit.Message.FETCH_USAGE

    def error(self, message: str) -> None:
        """Refuse invalid arguments without rendering their values."""
        self.exit(2, "fetch.py: invalid arguments; see --help\n")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the fetch, check and pin subcommands; no subcommand means fetch."""
    parser = _ValueFreeArgumentParser(prog="fetch.py", description="Fetch, check or re-pin the ge-mcp upstream.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("fetch", help="clone the pinned commit, check it, build the venv (default)")
    sub.add_parser("check", help="check the existing checkout against the pin")
    pin = sub.add_parser("pin", help="rewrite the pin from a reviewed checkout")
    pin.add_argument("--tag", required=True, help="upstream release tag of the reviewed commit")
    pin.add_argument("--commit", required=True, help="reviewed commit sha (40 hex digits)")
    pin.add_argument("--reviewed", default=datetime.date.today().isoformat(), help="review date, ISO 8601")
    pin.add_argument("--out", type=Path, default=None, help="output file (default tools/ge_mcp/pin.json)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, root: Path = ROOT, run: Runner = subprocess_run) -> int:
    """Run one subcommand; print FetchError on stderr and return 2 on failure."""
    args = parse_args(argv)
    command = args.command or "fetch"
    try:
        if command == "fetch":
            cmd_fetch(root, run)
        elif command == "check":
            cmd_check(root, run)
        else:
            out = args.out or root / "tools" / "ge_mcp" / "pin.json"
            cmd_pin(root, args.tag, args.commit, args.reviewed, out, run)
    except (FetchError, OSError) as exc:
        diagnostic = exc if isinstance(exc, FetchError) else emit.Message.FETCH_FILESYSTEM
        emit_error(diagnostic, launch._lexical_mask, prefix=emit.Message.FETCH_FAILURE, cause=exc, stderr=True)
        return 2
    emit.report(f"ge-mcp fetch: {command} ok", launch._lexical_mask, stderr=True)
    return 0


if __name__ == "__main__":
    emit.install_hooks(launch._lexical_mask, emit.Message.FETCH_FAILURE)
    sys.exit(main())

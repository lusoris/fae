# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that renovate.json extends the fleet Renovate preset github>plurano/horistes.

The fleet preset carries the shared Renovate defaults of every repository of the
family. A configuration that names only config:recommended drops them, so the check
below refuses it. The accepted reference form is an allow-list: github>, the
repository plurano/horistes, an optional :default preset name and an optional #ref
that follows the git ref-name rules. The local> form is refused: Renovate looks a
local preset up on the platform it runs against, which is GitHub only when the
repository is renovated on GitHub. Also provides call_within (forwarding callback
keywords via fn_kwargs), read_config (refusing symlinks and files above
MAX_CONFIG_BYTES) and make_temp_dir for bounded filesystem calls under
READ_DEADLINE_S and at most MAX_LIVE_WORKERS concurrent daemon workers.
"""
from __future__ import annotations

import contextlib
import errno
import json
import os
import pathlib
import re
import tempfile
import threading
import time
import unittest
from collections.abc import Callable, Mapping
from stat import S_ISLNK
from typing import TypeVar
from unittest import mock

T = TypeVar("T")

if not pathlib.Path(__file__).is_absolute():
    raise ImportError(f"expected absolute __file__, got {__file__!r}")
ROOT = pathlib.Path(__file__).absolute().parent.parent
CONFIG = ROOT / "renovate.json"
REFERENCE = re.compile(r"github>plurano/horistes(?::default)?(?:#(?P<ref>[A-Za-z0-9_+./-]+))?")
REF_COMPONENT = re.compile(r"[A-Za-z0-9_+-][A-Za-z0-9_+.-]*")
MAX_CONFIG_BYTES = 1024 * 1024  # upper bound on renovate.json, which bounds the extends list read from it
READ_DEADLINE_S = 10.0  # default deadline in seconds for call_within and read_config
MAX_LIVE_WORKERS = 8  # upper bound on concurrent call_within daemon workers
_LIVE_WORKERS = threading.BoundedSemaphore(MAX_LIVE_WORKERS)


def is_ref_name(ref: str) -> bool:
    """Return True when ref follows the git ref-name rules for the characters accepted here."""
    if ref.endswith(".") or ".." in ref:
        return False
    return all(REF_COMPONENT.fullmatch(part) is not None and not part.endswith(".lock")
               for part in ref.split("/"))


def is_fleet_reference(ref: object) -> bool:
    """Return True when one extends entry names the fleet preset."""
    if not isinstance(ref, str):
        return False
    match = REFERENCE.fullmatch(ref)
    if match is None:
        return False
    return match.group("ref") is None or is_ref_name(match.group("ref"))


def extends_fleet_preset(config: dict) -> bool:
    """Return True when the extends list of a Renovate configuration names the fleet preset."""
    extends = config.get("extends", [])
    if not isinstance(extends, list):
        raise ValueError(f"renovate extends must be a list, got {type(extends).__name__}")
    return any(is_fleet_reference(ref) for ref in extends)


def call_within(
    label: str,
    fn: Callable[..., T],
    *args: object,
    deadline_s: float = READ_DEADLINE_S,
    fn_kwargs: Mapping[str, object] | None = None,
) -> T:
    """Run fn(*args, **(fn_kwargs or {})) in a daemon thread within deadline_s seconds.

    Passes callback keywords via fn_kwargs so a callback keyword named deadline_s is
    never consumed by call_within. A timed-out worker keeps running until fn returns;
    at most MAX_LIVE_WORKERS run at once, and a call at the cap fails at once with
    TimeoutError without starting a thread. Releases the worker slot in finally when
    fn returns or raises (or if creating or starting the thread fails), raises
    TimeoutError naming label and deadline_s when the worker is still alive after
    join(deadline_s), re-raises any BaseException raised by fn, and otherwise returns
    fn's result.
    """
    call_kwargs = {} if fn_kwargs is None else dict(fn_kwargs)
    sem = _LIVE_WORKERS
    if not sem.acquire(blocking=False):
        raise TimeoutError(f"{label}: {MAX_LIVE_WORKERS} workers still running past their deadline")
    error: BaseException | None = None
    value: list[T] = []

    def run() -> None:
        """Invoke fn(*args, **call_kwargs), store its outcome, and release the worker slot."""
        nonlocal error
        try:
            value.append(fn(*args, **call_kwargs))
        except BaseException as exc:
            error = exc
        finally:
            sem.release()

    try:
        worker = threading.Thread(target=run, name=label, daemon=True)
        worker.start()
    except BaseException:
        sem.release()
        raise
    worker.join(deadline_s)
    if worker.is_alive():
        raise TimeoutError(f"{label}: did not finish within {deadline_s} s")
    if error is not None:
        raise error
    return value[0]


def make_temp_dir(case: unittest.TestCase) -> pathlib.Path:
    """Create a TemporaryDirectory under call_within and register bounded cleanup on case."""
    temp_dir = call_within("mkdtemp", tempfile.TemporaryDirectory)
    case.addCleanup(call_within, "rmtree temp_dir", temp_dir.cleanup)
    return pathlib.Path(temp_dir.name)


def _read_bounded_bytes(path: pathlib.Path) -> bytes:
    """Read at most MAX_CONFIG_BYTES + 1 raw bytes from path without following a final symlink.

    Opens path with O_NOFOLLOW where the platform defines it (mapping ELOOP to ValueError)
    and runs an os.lstat symlink check first where O_NOFOLLOW is absent (with O_BINARY
    where defined). Raises ValueError naming path.name when path is a symlink.
    """
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow == 0 and S_ISLNK(os.lstat(path).st_mode):
        raise ValueError(f"{path.name}: symlinked config is refused")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | nofollow
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError(f"{path.name}: symlinked config is refused") from exc
        raise
    try:
        handle = os.fdopen(fd, "rb")
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    with handle:
        return handle.read(MAX_CONFIG_BYTES + 1)


def read_config(path: pathlib.Path, deadline_s: float = READ_DEADLINE_S) -> str:
    """Return UTF-8 text of non-symlink path via call_within within deadline_s and MAX_CONFIG_BYTES.

    Raises TimeoutError past deadline_s or at MAX_LIVE_WORKERS, ValueError when path is a
    symlink or exceeds MAX_CONFIG_BYTES bytes, OSError on open/read failure, and
    UnicodeDecodeError on invalid UTF-8.
    """
    data = call_within(f"read {path.name}", _read_bounded_bytes, path, deadline_s=deadline_s)
    if len(data) > MAX_CONFIG_BYTES:
        raise ValueError(f"{path.name}: more than {MAX_CONFIG_BYTES} bytes")
    return data.decode("utf-8")


class Positive(unittest.TestCase):
    def test_repository_config_extends_the_fleet_preset(self) -> None:
        """renovate.json of this repository names github>plurano/horistes."""
        config = json.loads(read_config(CONFIG))
        self.assertTrue(extends_fleet_preset(config), f"{CONFIG.name} does not extend github>plurano/horistes")

    def test_call_within_forwards_arguments(self) -> None:
        """call_within forwards positional args and fn_kwargs (including deadline_s) without overriding its deadline."""
        self.assertEqual(
            call_within("sum", lambda a, b, scale=1: (a + b) * scale, 2, 3, fn_kwargs={"scale": 4}),
            20,
        )
        self.assertEqual(
            call_within("kw", lambda **kw: kw, deadline_s=0.5, fn_kwargs={"deadline_s": 3}),
            {"deadline_s": 3},
        )


class Negative(unittest.TestCase):
    def test_recommended_alone_is_refused(self) -> None:
        """config:recommended without the fleet preset is refused."""
        self.assertFalse(extends_fleet_preset({"extends": ["config:recommended"]}))

    def test_lookalike_presets_are_refused(self) -> None:
        """A fork, a nested path or another preset of the same repository is not the fleet preset."""
        lookalikes = ["github>plurano/horistes-fork", "github>evil/plurano/horistes",
                      "github>plurano/horistes:settings-sync"]
        self.assertFalse(extends_fleet_preset({"extends": lookalikes}))

    def test_local_and_bare_forms_are_refused(self) -> None:
        """local> and the bare owner/name form resolve on the platform that runs Renovate, so both are refused."""
        for ref in ("local>plurano/horistes", "plurano/horistes", "local>plurano/horistes#v1"):
            with self.subTest(ref=ref):
                self.assertFalse(extends_fleet_preset({"extends": [ref]}))

    def test_pins_that_break_git_ref_rules_are_refused(self) -> None:
        """A #ref with .., a .lock or dot-led component, an empty component or a trailing dot is refused."""
        for pin in ("v1..2", "v1.lock", "release/v1.lock", ".hidden", "release/.v1", "v1/", "/v1", "a//b", "v1.",
                    "v1 2", "v1~1", "v1^", "v1:2", "v1@{0}", ""):
            with self.subTest(pin=pin):
                self.assertFalse(extends_fleet_preset({"extends": [f"github>plurano/horistes#{pin}"]}))

    def test_extends_that_is_not_a_list_is_an_error(self) -> None:
        """A string in place of the extends list is an error, not a pass."""
        with self.assertRaises(ValueError):
            extends_fleet_preset({"extends": "github>plurano/horistes"})

    def test_reference_with_trailing_newline_is_refused(self) -> None:
        """A reference with a trailing newline is outside the allow-list, with or without a #ref pin."""
        for ref in ("github>plurano/horistes\n", "github>plurano/horistes#v1\n"):
            with self.subTest(ref=ref):
                self.assertFalse(extends_fleet_preset({"extends": [ref]}))

    def test_missing_config_raises_file_not_found(self) -> None:
        """Reading a missing path re-raises the worker thread's FileNotFoundError."""
        folder = make_temp_dir(self)
        with self.assertRaises(FileNotFoundError):
            read_config(folder / "missing.json")

    def test_symlinked_config_is_refused_without_leaking_target(self) -> None:
        """read_config refuses a symlink with ValueError naming path.name and omits the target's text."""
        folder = make_temp_dir(self)
        target = folder / "secret-target.txt"
        call_within("write target", target.write_bytes, b"sentinel-target-line\n")
        link = folder / "renovate.json"
        try:
            call_within("symlink config", link.symlink_to, target)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlinks unavailable in test environment: {exc}")
        with self.assertRaises(ValueError) as ctx:
            read_config(link)
        message = str(ctx.exception)
        self.assertEqual(message, "renovate.json: symlinked config is refused")
        self.assertNotIn("sentinel-target-line", message)
        with mock.patch.object(os, "O_NOFOLLOW", 0, create=True), self.assertRaises(ValueError) as lstat_ctx:
            read_config(link)
        self.assertEqual(str(lstat_ctx.exception), message)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "a read that never finishes needs a POSIX named pipe")
    def test_read_past_the_deadline_is_an_error(self) -> None:
        """A configuration read past its 0.2 s deadline raises TimeoutError in under 2 s instead of waiting READ_DEADLINE_S."""
        folder = make_temp_dir(self)
        pipe = folder / "renovate.json"
        call_within("mkfifo", os.mkfifo, pipe)
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            read_config(pipe, deadline_s=0.2)
        self.assertLess(time.monotonic() - started, 2.0)
        try:
            fd = call_within("unblock fifo", os.open, pipe, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:
            return  # the reader has not opened the pipe yet; it is a daemon thread and ends with the process
        call_within("close fifo", os.close, fd)
        for thread in threading.enumerate():  # bound: active threads <= MAX_LIVE_WORKERS + main
            if thread.name == "read renovate.json":
                thread.join(timeout=READ_DEADLINE_S)


class Boundary(unittest.TestCase):
    def test_pinned_and_named_forms_are_accepted(self) -> None:
        """A #ref pin that follows the git ref-name rules, the :default name, or both, name the fleet preset."""
        for ref in ("github>plurano/horistes#v1", "github>plurano/horistes#v1.2.3",
                    "github>plurano/horistes#v1+build.5", "github>plurano/horistes#release/2026-12",
                    "github>plurano/horistes:default", "github>plurano/horistes:default#v1"):
            with self.subTest(ref=ref):
                self.assertTrue(extends_fleet_preset({"extends": [ref]}))

    def test_missing_extends_is_refused(self) -> None:
        """A configuration without extends does not extend the fleet preset."""
        self.assertFalse(extends_fleet_preset({}))

    def test_long_extends_list_is_read_in_full(self) -> None:
        """A list of 500 entries with the preset last passes; the same list without it is refused."""
        others = ["config:recommended"] * 499
        self.assertTrue(extends_fleet_preset({"extends": others + ["github>plurano/horistes"]}))
        self.assertFalse(extends_fleet_preset({"extends": others + ["config:best-practices"]}))

    def test_config_at_the_byte_bound_is_read_and_above_it_is_an_error(self) -> None:
        """A file of MAX_CONFIG_BYTES bytes is read; one byte more raises."""
        folder = make_temp_dir(self)
        path = folder / "renovate.json"
        call_within("write at cap", path.write_bytes, b" " * MAX_CONFIG_BYTES)
        self.assertEqual(len(read_config(path)), MAX_CONFIG_BYTES)
        call_within("write above cap", path.write_bytes, b" " * (MAX_CONFIG_BYTES + 1))
        with self.assertRaises(ValueError):
            read_config(path)

    def test_call_within_enforces_live_worker_cap_and_releases_on_finish(self) -> None:
        """At MAX_LIVE_WORKERS=1 a blocked worker blocks new threads until fn returns and releases."""
        gate = threading.Event()
        self.addCleanup(gate.set)
        real_thread = threading.Thread
        spawned: list[threading.Thread] = []

        def record_thread(*args: object, **kwargs: object) -> threading.Thread:
            """Create a Thread and record it in spawned."""
            worker = real_thread(*args, **kwargs)  # type: ignore[arg-type]
            spawned.append(worker)
            return worker

        with (
            mock.patch.multiple(__name__, MAX_LIVE_WORKERS=1, _LIVE_WORKERS=threading.BoundedSemaphore(1)),
            mock.patch.object(threading, "Thread", side_effect=record_thread),
        ):
            with self.assertRaises(TimeoutError):
                call_within("held worker", gate.wait, 5.0, deadline_s=0.05)
            self.assertEqual(len(spawned), 1)
            with self.assertRaises(TimeoutError) as cap_ctx:
                call_within("at cap", lambda: 1)
            self.assertEqual(str(cap_ctx.exception), "at cap: 1 workers still running past their deadline")
            self.assertEqual(len(spawned), 1)
            gate.set()
            spawned[0].join(timeout=READ_DEADLINE_S)
            self.assertFalse(spawned[0].is_alive())
            self.assertEqual(call_within("after release", lambda: 7), 7)


if __name__ == "__main__":
    unittest.main()

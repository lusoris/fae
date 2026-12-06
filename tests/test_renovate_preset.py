# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that renovate.json extends the fleet Renovate preset github>plurano/horistes.

The fleet preset carries the shared Renovate defaults of every repository of the
family. A configuration that names only config:recommended drops them, so the check
below refuses it. The accepted reference form is an allow-list: github>, the
repository plurano/horistes, an optional :default preset name and an optional #ref
that follows the git ref-name rules. The local> form is refused: Renovate looks a
local preset up on the platform it runs against, which is GitHub only when the
repository is renovated on GitHub.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import tempfile
import threading
import unittest
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIG = ROOT / "renovate.json"
REFERENCE = re.compile(r"github>plurano/horistes(?::default)?(?:#(?P<ref>[A-Za-z0-9_+./-]+))?")
REF_COMPONENT = re.compile(r"[A-Za-z0-9_+-][A-Za-z0-9_+.-]*")
MAX_CONFIG_BYTES = 1024 * 1024  # upper bound on renovate.json, which bounds the extends list read from it
READ_DEADLINE_S = 10.0  # default deadline in seconds for call_within and read_config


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
    **kwargs: object,
) -> T:
    """Run fn(*args, **kwargs) in a daemon thread within deadline_s seconds.

    Raises TimeoutError naming label and deadline_s when the thread is still alive
    after join(deadline_s), re-raises any BaseException raised by fn, and otherwise
    returns fn's result.
    """
    error: BaseException | None = None
    value: list[T] = []

    def run() -> None:
        """Invoke fn(*args, **kwargs) and store its return value or raised BaseException."""
        nonlocal error
        try:
            value.append(fn(*args, **kwargs))
        except BaseException as exc:
            error = exc

    worker = threading.Thread(target=run, name=label, daemon=True)
    worker.start()
    worker.join(deadline_s)
    if worker.is_alive():
        raise TimeoutError(f"{label}: did not finish within {deadline_s} s")
    if error is not None:
        raise error
    return value[0]


def _read_bounded_bytes(path: pathlib.Path) -> bytes:
    """Read at most MAX_CONFIG_BYTES + 1 raw bytes from path."""
    with path.open("rb") as handle:
        return handle.read(MAX_CONFIG_BYTES + 1)


def read_config(path: pathlib.Path, deadline_s: float = READ_DEADLINE_S) -> str:
    """Return the UTF-8 text of path via call_within within deadline_s seconds and at most MAX_CONFIG_BYTES."""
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
        """call_within passes positional and keyword arguments to fn and returns its value."""
        self.assertEqual(call_within("sum", lambda a, b, scale=1: (a + b) * scale, 2, 3, scale=4), 20)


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
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                read_config(pathlib.Path(folder) / "missing.json")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "a read that never finishes needs a POSIX named pipe")
    def test_read_past_the_deadline_is_an_error(self) -> None:
        """A configuration read that does not finish within its deadline raises instead of hanging."""
        with tempfile.TemporaryDirectory() as folder:
            pipe = pathlib.Path(folder) / "renovate.json"
            os.mkfifo(pipe)
            with self.assertRaises(TimeoutError):
                read_config(pipe, deadline_s=0.2)
            try:
                os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass  # the reader has not opened the pipe yet; it is a daemon thread and ends with the process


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
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "renovate.json"
            path.write_bytes(b" " * MAX_CONFIG_BYTES)
            self.assertEqual(len(read_config(path)), MAX_CONFIG_BYTES)
            path.write_bytes(b" " * (MAX_CONFIG_BYTES + 1))
            with self.assertRaises(ValueError):
                read_config(path)


if __name__ == "__main__":
    unittest.main()

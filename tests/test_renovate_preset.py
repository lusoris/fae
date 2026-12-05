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

The read deadline test starts a child that waits indefinitely on an unset
event. The parent enforces the read deadline and the test kills and reaps any
remaining child. The non-regular file replay uses a FIFO where the platform
supports `os.mkfifo`.
"""
import ast
import json
import os
import pathlib
import re
import runpy
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from unittest import mock

try:
    import bounded_read
    from bounded_read_assertions import assert_regular_file_refusal
except ModuleNotFoundError:  # pragma: no cover
    from tests import bounded_read  # type: ignore[no-redef]
    from tests.bounded_read_assertions import assert_regular_file_refusal  # type: ignore[no-redef]

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIG = ROOT / "renovate.json"
REFERENCE = re.compile(r"github>plurano/horistes(?::default)?(?:#(?P<ref>[A-Za-z0-9_+./-]+))?")
REF_COMPONENT = re.compile(r"[A-Za-z0-9_+-][A-Za-z0-9_+.-]*")
MAX_CONFIG_BYTES = 1024 * 1024  # upper bound on renovate.json, which bounds the extends list read from it
READ_DEADLINE_S = 10.0  # deadline on the renovate.json read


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


def read_config(path: pathlib.Path, deadline_s: float = READ_DEADLINE_S) -> str:
    """Read up to MAX_CONFIG_BYTES of UTF-8, with deadline_s for admission and reading."""
    return bounded_read.read_text_within(path, deadline_s=deadline_s, max_bytes=MAX_CONFIG_BYTES)


class Positive(unittest.TestCase):
    def test_repository_config_extends_the_fleet_preset(self) -> None:
        """Read the regular renovate.json within the deadline and accept its fleet preset."""
        config = json.loads(read_config(CONFIG))
        self.assertTrue(extends_fleet_preset(config), f"{CONFIG.name} does not extend github>plurano/horistes")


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

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO replay requires os.mkfifo")
    def test_fifo_config_is_refused_and_reader_is_reaped(self) -> None:
        """Refuse a FIFO in place of renovate.json with EINVAL and reap the refusing child."""
        with tempfile.TemporaryDirectory() as folder:
            pipe = pathlib.Path(folder) / "renovate.json"
            os.mkfifo(pipe)
            with (
                mock.patch.object(subprocess.Popen, "communicate", autospec=True,
                                  side_effect=subprocess.Popen.communicate) as communicate,
                self.assertRaises(OSError) as raised,
            ):
                read_config(pipe, deadline_s=30.0)
        assert_regular_file_refusal(self, raised.exception, pipe, communicate)

    def test_read_past_the_deadline_is_an_error(self) -> None:
        """Bound the untimed child wait with the parent's read deadline and kill-and-reap cleanup."""
        with (
            mock.patch.object(bounded_read, "_READER", "import threading; threading.Event().wait()"),
            mock.patch.object(subprocess.Popen, "communicate", autospec=True,
                              side_effect=subprocess.Popen.communicate) as communicate,
            mock.patch.object(subprocess.Popen, "kill", autospec=True, side_effect=subprocess.Popen.kill) as kill,
        ):
            try:
                with self.assertRaises(TimeoutError) as raised:
                    read_config(pathlib.Path("renovate.json"), deadline_s=1.0)
                self.assertEqual(str(raised.exception), "renovate.json: read did not finish within 1.0 s")
                reader = communicate.call_args_list[0].args[0]
                kill.assert_called_once_with(reader)
                self.assertIsNotNone(reader.returncode)
                self.assertNotEqual(reader.returncode, 0)
                wait = ast.parse(reader.args[3]).body[-1].value
                self.assertEqual(ast.unparse(wait.func), "threading.Event().wait")
                self.assertEqual((wait.args, wait.keywords), ([], []), "only the parent bounds the child wait")
            finally:
                if communicate.called:
                    reader = communicate.call_args_list[0].args[0]
                    if reader.returncode is None:
                        reader.kill()
                        reader.wait(timeout=5.0)

    def test_timeout_replay_runs_without_mkfifo(self) -> None:
        """Run the timeout case and verify the FIFO case is skipped when mkfifo is absent."""
        with ExitStack() as stack:
            if hasattr(os, "mkfifo"):
                stack.enter_context(mock.patch.object(os, "mkfifo"))
                del os.mkfifo
            module = runpy.run_path(__file__, run_name="_renovate_without_mkfifo")
            cases = module["Negative"]
            self.assertFalse(getattr(cases.test_read_past_the_deadline_is_an_error, "__unittest_skip__", False))
            self.assertTrue(cases.test_fifo_config_is_refused_and_reader_is_reaped.__unittest_skip__)
            cases("test_read_past_the_deadline_is_an_error").debug()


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

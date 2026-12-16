# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Only FAE_LUA_REQUIRED=1 turns missing-runtime skips into failures. Unset and other values keep skips."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import lua_spec

PRESENT = ("lua5.1", "luajit", "lua5.4")
NO_LUA54 = "lua5.4 is not installed for integer-subtype checks"


def run_checks(present: tuple[str, ...], value: str | None) -> tuple[unittest.TestResult, list[str]]:
    """Exercise runtime selection, including the first runtime used for mutants, without launching Lua."""
    class Dummy(lua_spec.Lua54SpecCase):
        """Supply an empty mutant table for the runtime selection checks."""

        MUTANTS = ()

    checks = (
        Dummy("test_spec_passes_on_each_installed_runtime"),
        Dummy("test_spec_fails_on_each_planted_defect"),
        Dummy("test_lua54_spec_and_mutants"),
    )
    found = {name: f"/bin/{name}" for name in present}
    environment = {} if value is None else {"FAE_LUA_REQUIRED": value}
    result = unittest.TestResult()
    with (
        mock.patch.object(lua_spec, "os", environ=environment),
        mock.patch.object(shutil, "which", side_effect=found.get),
        mock.patch.object(Dummy, "check_spec") as check,
        mock.patch.object(Dummy, "check_mutants"),
    ):
        unittest.TestSuite(checks).run(result)
    return result, [call.args[0] for call in check.call_args_list]


class LuaRuntimeTests(unittest.TestCase):
    """Check strict and optional runtime selection in the harness and in isolated discovery."""

    def test_required_runs_all_three(self) -> None:
        """Every available interpreter must run the spec once."""
        result, runs = run_checks(PRESENT, "1")
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(result.skipped, [])
        self.assertEqual(runs, list(PRESENT))

    def test_required_names_each_missing_runtime(self) -> None:
        """A missing interpreter fails by name while the other two still run."""
        for missing in PRESENT:
            with self.subTest(missing=missing):
                present = tuple(name for name in PRESENT if name != missing)
                result, runs = run_checks(present, "1")
                self.assertEqual(result.errors, [])
                self.assertEqual(result.skipped, [])
                self.assertEqual(len(result.failures), 1)
                message = result.failures[0][1].splitlines()[-1]
                self.assertIn(missing, message)
                self.assertIn("FAE_LUA_REQUIRED=1", message)
                self.assertEqual(runs, list(present))

    def test_required_without_lua_fails_every_runtime_check(self) -> None:
        """All three former skips must fail when no runtime is installed and all are required."""
        result, runs = run_checks((), "1")
        self.assertEqual(runs, [])
        self.assertEqual(result.errors, [])
        self.assertEqual(result.skipped, [])
        self.assertEqual(len(result.failures), 3)
        for case, trace in result.failures:
            names = ("lua5.4",) if case.id().endswith("test_lua54_spec_and_mutants") else ("lua5.1", "luajit")
            message = trace.splitlines()[-1]
            for name in (*names, "FAE_LUA_REQUIRED=1"):
                self.assertIn(name, message)

    def test_optional_keeps_skip_reasons(self) -> None:
        """Unset, 0, empty and yes keep the original reasons and allow either Lua 5.1 runtime alone."""
        for value in (None, "0", "", "yes"):
            for present in ((), ("lua5.1",), ("luajit",)):
                with self.subTest(value=value, present=present):
                    result, runs = run_checks(present, value)
                    self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
                    expected = [] if present else [lua_spec.NO_RUNTIME, lua_spec.NO_RUNTIME]
                    self.assertEqual([reason for _, reason in result.skipped], [*expected, NO_LUA54])
                    self.assertEqual(runs, list(present))

    def test_units_with_lua54_hidden(self) -> None:
        """Only FAE_LUA_REQUIRED=1 makes a missing fixture runtime or hidden lua5.4 fail instead of skip."""
        with tempfile.TemporaryDirectory() as folder:
            missing = []
            for name in ("lua5.1", "luajit"):
                runtime = shutil.which(name)
                if runtime is None:
                    missing.append(name)
                else:
                    (Path(folder) / name).symlink_to(Path(runtime).absolute())
            if missing:
                lua_spec.missing_runtime(self, f"missing runtimes for the lua5.4 check: {', '.join(missing)}")
            command = [sys.executable, "-I", "-m", "unittest", "discover", "-s", "tests", "-p", "test_lua_units.py"]
            for required in (False, True):
                with self.subTest(required=required):
                    env = dict(os.environ, PATH=folder)
                    if required:
                        env["FAE_LUA_REQUIRED"] = "1"
                    else:
                        env.pop("FAE_LUA_REQUIRED", None)
                    result = subprocess.run(
                        command, cwd=lua_spec.ROOT, env=env, capture_output=True, text=True,
                        timeout=lua_spec.RUN_SECONDS, check=False,
                    )
                    output = result.stdout + result.stderr
                    if required:
                        self.assertNotEqual(result.returncode, 0, output)
                        self.assertIn("lua5.4", output)
                        self.assertIn("FAE_LUA_REQUIRED=1", output)
                    else:
                        self.assertEqual(result.returncode, 0, output)
                        self.assertIn("OK (skipped=1)", output)


if __name__ == "__main__":
    unittest.main()

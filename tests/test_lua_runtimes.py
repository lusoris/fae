# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Only FAE_LUA_REQUIRED=1 turns missing-runtime skips into failures. Unset and other values keep skips.

CiRuleTests check that CI and the local gate set the variable, that the ruleset requires the Lua job, and that
the Lua downloads stay pinned.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import lua_spec

try:
    from unique_yaml import load_unique_yaml, yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests.unique_yaml import load_unique_yaml, yaml  # type: ignore[no-redef]

PRESENT = ("lua5.1", "luajit", "lua5.4")
NO_LUA54 = "lua5.4 is not installed for integer-subtype checks"
ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "lua.yml"
RULESET = ROOT / ".github" / "rulesets" / "main.json"
BUILD_STEP = "Build Lua 5.1.5, Lua 5.4.9 and LuaJIT"
LUAJIT_STEP = "Check out LuaJIT beside the source"
# sha256 of each Lua tarball, from the lua.org download page https://www.lua.org/ftp/ (read 2026-12-18).
LUA_SHA256 = {
    "lua-5.1.5.tar.gz": "2640fc56a795f29d28ef15e13c34a47e223960b0240e8cb0a82d9b0738695333",
    "lua-5.4.9.tar.gz": "2335b6c582a52654f94612bf10d2f4672805d05329aa6568b1d8cd9e5c6fb8e6",
}


def run_checks(present: tuple[str, ...], value: str | None) -> tuple[unittest.TestResult, list[str], list[str]]:
    """Exercise runtime selection without launching Lua.

    Returns the result, the runtime of each spec run, and the runtime of each mutant run.
    """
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
        mock.patch.object(Dummy, "check_mutants") as mutants,
    ):
        unittest.TestSuite(checks).run(result)
    return result, [call.args[0] for call in check.call_args_list], [call.args[0] for call in mutants.call_args_list]


class LuaRuntimeTests(unittest.TestCase):
    """Check strict and optional runtime selection in the harness and in isolated discovery."""

    def test_required_runs_all_three(self) -> None:
        """Every available interpreter runs the spec once; mutants run on lua5.1 and on lua5.4."""
        result, runs, mutant_runs = run_checks(PRESENT, "1")
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(result.skipped, [])
        self.assertEqual(runs, list(PRESENT))
        self.assertEqual(mutant_runs, ["lua5.1", "lua5.4"])

    def test_required_names_each_missing_runtime(self) -> None:
        """A missing interpreter fails by name while the other two still run."""
        for missing in PRESENT:
            with self.subTest(missing=missing):
                present = tuple(name for name in PRESENT if name != missing)
                result, runs, _ = run_checks(present, "1")
                self.assertEqual(result.errors, [])
                self.assertEqual(result.skipped, [])
                self.assertEqual(len(result.failures), 1)
                message = result.failures[0][1].splitlines()[-1]
                self.assertIn(missing, message)
                self.assertIn("FAE_LUA_REQUIRED=1", message)
                self.assertEqual(runs, list(present))

    def test_required_without_lua_fails_every_runtime_check(self) -> None:
        """All three former skips must fail when no runtime is installed and all are required."""
        result, runs, _ = run_checks((), "1")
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
        """Unset, 0, empty, yes, true, 01 and 1 with a blank keep the original skip reasons.

        Either Lua 5.1 runtime alone runs the spec, and the mutants run on that same runtime.
        """
        for value in (None, "0", "", "yes", "true", "01", " 1", "1 "):  # bound: eight values
            for present in ((), ("lua5.1",), ("luajit",)):  # bound: three runtime sets
                with self.subTest(value=value, present=present):
                    result, runs, mutant_runs = run_checks(present, value)
                    self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
                    expected = [] if present else [lua_spec.NO_RUNTIME, lua_spec.NO_RUNTIME]
                    self.assertEqual([reason for _, reason in result.skipped], [*expected, NO_LUA54])
                    self.assertEqual(runs, list(present))
                    self.assertEqual(mutant_runs, list(present))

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


def lua_job() -> dict:
    """Return the lua job of .github/workflows/lua.yml, read with the shared duplicate-key-refusing loader."""
    return load_unique_yaml(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["lua"]


def named_step(job: dict, name: str) -> dict:
    """Return the one step of ``job`` named ``name``."""
    steps = [step for step in job["steps"] if step.get("name") == name]
    if len(steps) != 1:
        raise AssertionError(f"{len(steps)} steps named {name!r} in {WORKFLOW.name}")
    return steps[0]


def checksum_lines(script: str) -> dict[str, str]:
    """Return tarball name -> sha256 from the heredoc fed to sha256sum -c in ``script``."""
    lines = script.splitlines()
    start = lines.index("sha256sum -c - <<'SUMS'") + 1
    end = lines.index("SUMS", start)
    pairs = [line.split() for line in lines[start:end]]
    return {name: digest for digest, name in pairs}


class CiRuleTests(unittest.TestCase):
    """CI and the local gate require all three runtimes, the ruleset requires the job, and downloads are pinned."""

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_ci_test_step_sets_required(self) -> None:
        """The lua job has no job env; its Run tests step runs make test with FAE_LUA_REQUIRED set to 1."""
        job = lua_job()
        self.assertNotIn("env", job)
        step = named_step(job, "Run tests")
        self.assertEqual(step.get("env"), {"FAE_LUA_REQUIRED": "1"})
        self.assertEqual(step.get("run"), "make test")

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_ruleset_requires_lua_job(self) -> None:
        """The main ruleset lists the lua job name as a required status check context."""
        rules = json.loads(RULESET.read_text(encoding="utf-8"))["rules"]
        contexts = {
            check["context"]
            for rule in rules  # bound: rules in the ruleset file
            if rule["type"] == "required_status_checks"
            for check in rule["parameters"]["required_status_checks"]  # bound: checks in one rule
        }
        self.assertIn(lua_job()["name"], contexts)

    @unittest.skipIf(shutil.which("make") is None, "make is not installed")
    def test_make_test_passes_required(self) -> None:
        """make test sets FAE_LUA_REQUIRED to 1 by default, and passes 0 on when the caller sets 0."""
        base = {key: value for key, value in os.environ.items()
                if key not in ("FAE_LUA_REQUIRED", "MAKEFLAGS", "MAKELEVEL")}
        for value, env in (("1", base), ("0", dict(base, FAE_LUA_REQUIRED="0"))):  # bound: two cases
            with self.subTest(value=value):
                result = subprocess.run(["make", "-n", "test"], cwd=ROOT, env=env, capture_output=True,
                                        text=True, timeout=60, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'FAE_LUA_REQUIRED="{value}" python3 -I -m', result.stdout)

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_lua_downloads_are_pinned(self) -> None:
        """Lua tarballs come over https from lua.org with known sha256 values; LuaJIT is checked out by commit."""
        job = lua_job()
        script = named_step(job, BUILD_STEP)["run"]
        for url in re.findall(r"\bhttps?://\S+", script):  # bound: URLs in one step
            self.assertTrue(url.startswith("https://www.lua.org/ftp/"), url)
        for line in script.splitlines():  # bound: lines in one step
            if "curl" in line:
                self.assertIn("--proto '=https'", line)
        self.assertEqual(checksum_lines(script), LUA_SHA256)
        self.assertEqual(set(re.findall(r"-o (\S+)", script)), set(LUA_SHA256))
        luajit = named_step(job, LUAJIT_STEP)["with"]
        self.assertEqual(luajit["repository"], "LuaJIT/LuaJIT")
        self.assertIsNotNone(re.fullmatch(r"[0-9a-f]{40}", luajit["ref"]), luajit["ref"])


if __name__ == "__main__":
    unittest.main()

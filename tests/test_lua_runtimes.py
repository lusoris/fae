# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Only FAE_LUA_REQUIRED=1 turns missing-runtime skips into failures. Unset and other values keep skips.

CiRuleTests check that CI and the local gate set the variable, that the ruleset requires the Lua job, that the
workflow runs on pull requests, pushes to main and the merge queue with the full history of the head, that the Lua
downloads stay pinned, that all three runtimes reach PATH before the tests run, and that renovate.json
tracks the engine commit.
WrapperLuaRequiredTests check that the wrapper behaviour tests of tests/test_ge_mcp_editor.py follow the variable.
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
    from unique_yaml import load_unique_yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests.unique_yaml import load_unique_yaml  # type: ignore[no-redef]

PRESENT = ("lua5.1", "luajit", "lua5.4")
NO_LUA54 = "lua5.4 is not installed for integer-subtype checks"
ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "lua.yml"
RULESET = ROOT / ".github" / "rulesets" / "main.json"
BUILD_STEP = "Build Lua 5.1.5, Lua 5.4.9 and LuaJIT"
# integration_id of the GitHub Actions app, which reports every Actions job context in the ruleset.
GITHUB_ACTIONS_APP = 15368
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


def workflow() -> dict:
    """Return .github/workflows/lua.yml, read with the shared duplicate-key-refusing loader."""
    return load_unique_yaml(WORKFLOW.read_text(encoding="utf-8"))


def lua_job() -> dict:
    """Return the lua job of .github/workflows/lua.yml."""
    return workflow()["jobs"]["lua"]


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


def curl_commands(script: str) -> list[list[str]]:
    """Return the arguments of each curl command in ``script``, with backslash continuations joined."""
    joined = script.replace("\\\n", " ")
    return [line.split() for line in joined.splitlines() if line.strip().startswith("curl ")]


def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Build a JSON object and refuse a repeated key, so a duplicate entry cannot hide another."""
    keys = [key for key, _ in pairs]  # bound: keys of one object
    if len(set(keys)) != len(keys):
        raise ValueError(f"repeated JSON key in {keys}")
    return dict(pairs)


def ruleset_checks() -> list[dict]:
    """Return every required status check entry of .github/rulesets/main.json."""
    rules = json.loads(RULESET.read_text(encoding="utf-8"))["rules"]
    return [
        check
        for rule in rules  # bound: rules in the ruleset file
        if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]  # bound: checks in one rule
    ]


class CiRuleTests(unittest.TestCase):
    """CI and the local gate require all three runtimes, the ruleset requires the job, and downloads are pinned.

    Without PyYAML the shared loader fails these tests instead of skipping them.
    """

    def test_ci_triggers(self) -> None:
        """The workflow runs on pull requests, on pushes to main and in the merge queue."""
        triggers = workflow()["on"]
        self.assertIn("pull_request", triggers)
        self.assertEqual(triggers.get("push"), {"branches": ["main"]})
        self.assertIn("merge_group", triggers)

    def test_ci_test_step_sets_required(self) -> None:
        """The lua job has no job env; its Run tests step runs make test in fae with FAE_LUA_REQUIRED set to 1."""
        job = lua_job()
        self.assertNotIn("env", job)
        step = named_step(job, "Run tests")
        self.assertEqual(step.get("env"), {"FAE_LUA_REQUIRED": "1"})
        self.assertEqual(step.get("run"), "make test")
        self.assertEqual(step.get("working-directory"), "fae")

    def test_ci_checkout_fetches_main(self) -> None:
        """The fae checkout fetches the full history of the pull request head.

        The scope-owner tests need refs/remotes/origin/main and read the first-parent log, which holds no branch
        commit on the merge commit that a pull request run checks out by default.
        """
        checkout = named_step(lua_job(), "Check out the source")["with"]
        self.assertEqual(checkout.get("path"), "fae")
        self.assertEqual(checkout.get("fetch-depth"), 0)
        self.assertEqual(checkout.get("ref"), "${{ github.event.pull_request.head.sha || github.sha }}")

    def test_ci_steps_stop_on_draft(self) -> None:
        """The first step runs only on a draft and every later step only when the pull request is no draft."""
        first, *later = lua_job()["steps"]
        self.assertEqual(first.get("if"), "github.event.pull_request.draft == true")
        self.assertGreater(len(later), 0)
        for step in later:  # bound: steps of one job
            self.assertEqual(step.get("if"), "github.event.pull_request.draft != true", step.get("name"))

    def test_ruleset_requires_lua_job(self) -> None:
        """The main ruleset requires the lua job name once, reported by the GitHub Actions app."""
        entries = [check for check in ruleset_checks() if check["context"] == lua_job()["name"]]
        self.assertEqual(len(entries), 1, entries)
        self.assertEqual(entries[0].get("integration_id"), GITHUB_ACTIONS_APP)

    @unittest.skipIf(shutil.which("make") is None, "make is not installed")
    def test_make_targets_pass_required(self) -> None:
        """make test and make verify-all set FAE_LUA_REQUIRED to 1 by default; make test passes 0 on when set."""
        base = {key: value for key, value in os.environ.items()
                if key not in ("FAE_LUA_REQUIRED", "MAKEFLAGS", "MAKELEVEL")}
        cases = (("test", "1", base), ("verify-all", "1", base), ("test", "0", dict(base, FAE_LUA_REQUIRED="0")))
        for target, value, env in cases:  # bound: three cases
            with self.subTest(target=target, value=value):
                result = subprocess.run(["make", "-n", target], cwd=ROOT, env=env, capture_output=True,
                                        text=True, timeout=60, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'FAE_LUA_REQUIRED="{value}" python3 -I -m', result.stdout)

    def test_runtimes_reach_path_before_tests(self) -> None:
        """The build step installs lua5.1, lua5.4 and luajit into $RUNNER_TEMP/lua/bin and adds it to GITHUB_PATH.

        The Run tests step comes after the build step, so the tests find all three runtimes.
        """
        job = lua_job()
        lines = [line.strip() for line in named_step(job, BUILD_STEP)["run"].splitlines()]  # bound: one step
        self.assertIn('bin="$RUNNER_TEMP/lua/bin"', lines)
        for runtime in ("lua5.1", "lua5.4", "luajit"):  # bound: three runtimes
            with self.subTest(runtime=runtime):
                installs = [line for line in lines if line.startswith("install ")
                            and line.endswith(f'"$bin/{runtime}"')]
                self.assertEqual(len(installs), 1, lines)
        self.assertIn('echo "$bin" >> "$GITHUB_PATH"', lines)
        names = [step.get("name") for step in job["steps"]]  # bound: steps of one job
        self.assertLess(names.index(BUILD_STEP), names.index("Run tests"))

    def test_engine_commit_is_tracked_by_renovate(self) -> None:
        """A renovate.json custom manager for lua.yml reads the go install commit, so the pin gets updates."""
        text = WORKFLOW.read_text(encoding="utf-8")
        commits = re.findall(r'"github\.com/cordanaLLM/praetor/cmd/standardsctl@([^"]*)"', text)
        self.assertEqual(len(commits), 1, commits)
        config = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
        found = []
        for manager in config.get("customManagers", []):  # bound: managers of one config
            files = [re.compile(pattern[1:-1]) for pattern in manager.get("managerFilePatterns", [])]
            if not any(pattern.search(".github/workflows/lua.yml") for pattern in files):
                continue
            for match_string in manager.get("matchStrings", []):  # bound: strings of one manager
                pattern = re.compile(re.sub(r"\(\?<(?=[A-Za-z])", "(?P<", match_string))
                found += [match["currentDigest"] for match in pattern.finditer(text)]  # bound: matches in one file
        self.assertIn(commits[0], found)

    def test_lua_downloads_are_pinned(self) -> None:
        """The build step stops on any error and checks known sha256 values before it unpacks.

        Each Lua tarball comes with curl -fsSL over https from lua.org within a time limit, saved under its own
        name; LuaJIT is checked out by commit.
        """
        job = lua_job()
        script = named_step(job, BUILD_STEP)["run"]
        lines = script.splitlines()
        self.assertEqual(lines[0], "set -euo pipefail")
        first_tar = min(index for index, line in enumerate(lines) if line.startswith("tar "))
        self.assertIn("sha256sum -c - <<'SUMS'", lines[:first_tar])
        self.assertEqual(checksum_lines(script), LUA_SHA256)
        commands = curl_commands(script)
        self.assertEqual(len(commands), len(LUA_SHA256))
        saved = set()
        for args in commands:  # bound: one curl command per tarball
            self.assertIn("-fsSL", args)
            self.assertIn("--max-time", args)
            self.assertIn("--proto", args)
            self.assertEqual(args[args.index("--proto") + 1], "'=https'")
            urls = [arg for arg in args if arg.startswith(("http://", "https://"))]
            self.assertEqual(len(urls), 1, args)
            self.assertTrue(urls[0].startswith("https://www.lua.org/ftp/"), urls[0])
            name = args[args.index("-o") + 1]
            self.assertEqual(urls[0].rsplit("/", 1)[1], name)
            saved.add(name)
        self.assertEqual(saved, set(LUA_SHA256))
        luajit = named_step(job, LUAJIT_STEP)["with"]
        self.assertEqual(luajit["repository"], "LuaJIT/LuaJIT")
        self.assertIsNotNone(re.fullmatch(r"[0-9a-f]{40}", luajit["ref"]), luajit["ref"])


class WrapperLuaRequiredTests(unittest.TestCase):
    """The wrapper behaviour tests of tests/test_ge_mcp_editor.py fail without Lua 5.1 only for FAE_LUA_REQUIRED=1."""

    def test_wrapper_without_lua_follows_required(self) -> None:
        """With no lua5.1 or luajit, a wrapper test fails naming the variable when it is 1 and skips otherwise."""
        try:
            import test_ge_mcp_editor as editor_tests
        except ModuleNotFoundError:  # pragma: no cover
            from tests import test_ge_mcp_editor as editor_tests  # type: ignore[no-redef]
        for value in ("1", None, "0"):  # bound: three values
            with self.subTest(value=value):
                environment = {} if value is None else {"FAE_LUA_REQUIRED": value}
                result = unittest.TestResult()
                case = editor_tests.WrapperLua("test_waits_for_hooks_then_arms_on_each_open")
                with (
                    mock.patch.object(lua_spec, "os", environ=environment),
                    mock.patch.object(editor_tests, "lua_interpreters", return_value=[]),
                ):
                    case.run(result)
                self.assertEqual(result.errors, [])
                if value == "1":
                    self.assertEqual(len(result.failures), 1)
                    self.assertIn("FAE_LUA_REQUIRED=1", result.failures[0][1])
                    self.assertEqual(result.skipped, [])
                else:
                    self.assertEqual(result.failures, [])
                    self.assertEqual(len(result.skipped), 1)


if __name__ == "__main__":
    unittest.main()

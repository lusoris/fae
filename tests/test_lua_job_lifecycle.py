# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua job lifecycle spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODULE = ROOT / "lua" / "fae" / "JobLifecycle.lua"
SPEC = ROOT / "tests" / "lua" / "job_lifecycle_spec.lua"
RUN_SECONDS = 60
# Lua 5.1 and LuaJIT are the dialects the module targets; LuaJIT is optional on a developer host.
RUNTIMES = ("lua5.1", "luajit")

# Each mutant plants one defect the spec must catch: (name, original text, replacement).
MUTANTS = (
    ("stale epoch accepted", "    if epoch ~= job.claimEpoch then", "    if false then"),
    ("second claim allowed", "claim = { from = { open = true }",
     "claim = { from = { open = true, claimed = true }"),
    ("claim keeps the epoch", "    job.claimEpoch = job.claimEpoch + 1\n", ""),
    ("cancel keeps the claimant", "        job.claimant = nil\n", ""),
    ("finish from claimed", "finish = { from = { active = true }",
     "finish = { from = { active = true, claimed = true }"),
    ("zero quantity accepted", "spec.quantity <= 0", "spec.quantity < 0"),
    ("open record with claimant loads", " or (not held and record.claimant ~= nil) then", " then"),
    ("held record without claimant loads", "if (held and not isText(record.claimant)) or ", "if "),
    ("open record released without a claim loads",
     "if record.state == JobLifecycle.OPEN and released ~= (record.claimEpoch > 0) then", "if false then"),
    ("shallow job check", "local problem = fieldProblem(job) or stateProblem(job)\n",
     "local problem = not isText(job.id) and \"job id must be text\" or nil\n"),
    ("non-job argument indexed", "    local problem = jobProblem(job) or transitionProblem(job, \"claim\")\n",
     "    local problem = transitionProblem(job, \"claim\")\n"),
    ("non-job argument indexed by a holder transition", "jobProblem(job) or transitionProblem(job, name)",
     "transitionProblem(job, name)"),
    ("non-job argument copied by toRecord", "toRecord(job)\n    local problem = jobProblem(job)\n",
     "toRecord(job)\n    local problem = nil\n"),
    ("exhausted epoch reissued", "    if job.claimEpoch >= JobLifecycle.MAX_EPOCH then\n", "    if false then\n"),
    ("loaded epoch above the bound accepted", "    if record.claimEpoch > JobLifecycle.MAX_EPOCH then\n",
     "    if false then\n"),
    ("unknown release reason loads", "not RELEASE_REASONS[record.releaseReason]", "false"),
    ("table with a metatable read", "    if getmetatable(spec) ~= nil then\n", "    if false then\n"),
    ("state shown through its metamethod", "describe(record.state)", "tostring(record.state)"),
    ("claimant shown through its metamethod", '", not " .. describe(claimant)', '", not " .. tostring(claimant)'),
    ("epoch shown through its metamethod", '"claim epoch " .. describe(epoch)', '"claim epoch " .. tostring(epoch)'),
)


def run_spec(runtime: str, module: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Run the spec against one copy of the module and return the finished process."""
    return subprocess.run(
        [runtime, str(SPEC), str(module)], capture_output=True, text=True, timeout=RUN_SECONDS, check=False
    )


def first_runtime() -> str | None:
    """Return the first installed Lua 5.1 runtime, or None."""
    return next((name for name in RUNTIMES if shutil.which(name)), None)


class JobLifecycleSpecTest(unittest.TestCase):
    """The spec passes on the module and fails on every planted defect."""

    def test_spec_passes_on_each_installed_runtime(self) -> None:
        """Every installed runtime reports ok with the full case count."""
        installed = [name for name in RUNTIMES if shutil.which(name)]
        if not installed:
            self.skipTest("no Lua 5.1 runtime (lua5.1 or luajit) is installed")
        for runtime in installed:
            with self.subTest(runtime=runtime):
                result = run_spec(runtime, MODULE)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertRegex(result.stdout, r"(?m)^ok [1-9][0-9]*\n\Z")

    def test_spec_fails_on_each_planted_defect(self) -> None:
        """Each mutant makes the spec exit 1 with a FAIL line."""
        runtime = first_runtime()
        if runtime is None:
            self.skipTest("no Lua 5.1 runtime (lua5.1 or luajit) is installed")
        source = MODULE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            for name, original, replacement in MUTANTS:
                with self.subTest(mutant=name):
                    self.assertEqual(source.count(original), 1, f"mutant anchor drifted: {name}")
                    mutant = pathlib.Path(folder) / "JobLifecycle.lua"
                    mutant.write_text(source.replace(original, replacement), encoding="utf-8")
                    result = run_spec(runtime, mutant)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn("FAIL ", result.stdout)

    def test_missing_module_is_an_error_not_a_pass(self) -> None:
        """A wrong module path fails the run instead of reporting ok."""
        runtime = first_runtime()
        if runtime is None:
            self.skipTest("no Lua 5.1 runtime (lua5.1 or luajit) is installed")
        result = run_spec(runtime, ROOT / "lua" / "fae" / "Missing.lua")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("ok ", result.stdout)


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Positive, negative, and boundary tests for the two jobs in .github/workflows/release-build.yml.

An id-token: write permission is job-wide, and SLSA Build Level 3 needs build and attestation in one job. So the
signing job packs and attests itself, installs no package for the modDesc.xml check, and needs the job
``check-mod``, which holds contents: read only, installs by hash from wheels only and runs mod_desc.py. What the
signing job runs (pack.py and its imports) must work with the standard library alone. The workflow is read through
tests/unique_yaml.py; without PyYAML that loader fails the tests with its install hint.
"""

from __future__ import annotations

import copy
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Any

try:
    import unique_yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests import unique_yaml  # type: ignore[no-redef]

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release-build.yml"
PIP_FLAGS = ("--require-hashes", "--only-binary=:all:")
RELEASE_LOCK = ".config/release/requirements.txt"
NOT_IN_SIGNING_JOB = (RELEASE_LOCK, "defusedxml", "mod_desc.py", "download-artifact")
PACK_PACKAGES = ("checkout_scope", "ge_mcp", "release_pack")
RUN_TIMEOUT_S = 30


def run_lines(job: dict[str, Any]) -> list[str]:
    """Return the logical lines of a job's run steps, backslash continuations joined."""
    lines: list[str] = []
    for step in job.get("steps", []):  # bound: steps of one bounded document
        lines.extend(step.get("run", "").replace("\\\n", " ").splitlines())
    return lines


def signing_faults(name: str, job: dict[str, Any]) -> list[str]:
    """Return the faults of one job that holds id-token: write."""
    text = json.dumps(job)
    faults = [f"{name}: names {word}" for word in NOT_IN_SIGNING_JOB if word in text]
    if not any("tools/release_pack/pack.py" in line for line in run_lines(job)):
        faults.append(f"{name}: does not run pack.py itself")
    if not any(step.get("uses", "").startswith("actions/attest-build-provenance@") for step in job.get("steps", [])):
        faults.append(f"{name}: does not attest in the same job")
    return faults


def job_faults(jobs: dict[str, dict[str, Any]]) -> list[str]:
    """Return every breach of the rules for the check job and the signing job."""
    faults: list[str] = []
    for name, job in jobs.items():  # bound: jobs of one bounded document
        if job.get("permissions", {}).get("id-token") == "write":
            faults.extend(signing_faults(name, job))
    check = jobs.get("check-mod", {})
    if check.get("permissions") != {"contents": "read"}:
        faults.append("check-mod: permissions must be exactly contents: read")
    if jobs.get("build", {}).get("needs") != "check-mod":
        faults.append("build: must need check-mod")
    if not any("tools/release_pack/mod_desc.py" in line for line in run_lines(check)):
        faults.append("check-mod: does not run mod_desc.py")
    installs = [line.split() for line in run_lines(check) if RELEASE_LOCK in line.split()]
    if len(installs) != 1 or not all(word in installs[0] for word in ("pip", "install", *PIP_FLAGS)):
        faults.append(f"check-mod: needs one pip install of {RELEASE_LOCK} with " + " and ".join(PIP_FLAGS))
    return faults


def pack_help_without_site(tools: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Run release_pack/pack.py --help under tools with no site-packages on the module path."""
    return subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(tools / "release_pack" / "pack.py"), "--help"],
        capture_output=True, text=True, encoding="utf-8", timeout=RUN_TIMEOUT_S, check=False,
    )


class ReleaseBuildJobsTests(unittest.TestCase):
    """Check the committed workflow, planted breaches, and the imports of the signing job's packer."""

    def setUp(self) -> None:
        """Read the committed workflow's jobs."""
        self.jobs = unique_yaml.load_unique_yaml(WORKFLOW.read_text(encoding="utf-8"))["jobs"]

    def planted(self, job: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return a copy of the jobs and the named job inside it."""
        jobs = copy.deepcopy(self.jobs)
        return jobs, jobs[job]

    def test_committed_workflow_keeps_the_rules(self) -> None:
        """Positive: the committed jobs have no fault and build holds id-token: write."""
        self.assertEqual(self.jobs["build"]["permissions"]["id-token"], "write")
        self.assertEqual(job_faults(self.jobs), [])

    def test_check_dependency_or_artifact_download_in_the_signing_job_is_a_fault(self) -> None:
        """Negative: the lock, defusedxml, mod_desc.py or a download in build is reported."""
        steps = (
            {"run": f"python3 -m pip install -r {RELEASE_LOCK}"},
            {"run": "python3 -m pip install defusedxml"},
            {"run": "python3 -I tools/release_pack/mod_desc.py dist/FS25_BullShift.zip"},
            {"uses": "actions/download-artifact@0000000000000000000000000000000000000000"},
        )
        for step in steps:  # bound: four steps
            with self.subTest(step=step):
                jobs, build = self.planted("build")
                build["steps"].append(step)
                self.assertEqual(len(job_faults(jobs)), 1, job_faults(jobs))

    def test_signing_job_without_its_own_pack_or_attest_is_a_fault(self) -> None:
        """Negative: build must run pack.py and attest itself."""
        cases = (
            ("pack.py", "run", "does not run pack.py itself"),
            ("attest-build-provenance", "uses", "does not attest in the same job"),
        )
        for word, key, expected in cases:  # bound: two cases
            with self.subTest(word=word):
                jobs, build = self.planted("build")
                build["steps"] = [step for step in build["steps"] if word not in step.get(key, "")]
                self.assertEqual(job_faults(jobs), [f"build: {expected}"])

    def test_check_job_permissions_need_and_tool_are_required(self) -> None:
        """Negative: more permissions, no need or no mod_desc.py run are each reported."""
        jobs, check = self.planted("check-mod")
        check["permissions"]["packages"] = "write"
        self.assertEqual(job_faults(jobs), ["check-mod: permissions must be exactly contents: read"])
        jobs, build = self.planted("build")
        del build["needs"]
        self.assertEqual(job_faults(jobs), ["build: must need check-mod"])
        jobs, check = self.planted("check-mod")
        for step in check["steps"]:  # bound: steps of check-mod
            if "run" in step:
                step["run"] = step["run"].replace("mod_desc.py", "other.py")
        self.assertEqual(job_faults(jobs), ["check-mod: does not run mod_desc.py"])

    def test_dropped_install_flag_is_a_fault(self) -> None:
        """Boundary: one missing pip flag is reported."""
        for flag in PIP_FLAGS:  # bound: two flags
            with self.subTest(flag=flag):
                jobs, check = self.planted("check-mod")
                for step in check["steps"]:  # bound: steps of check-mod
                    if "run" in step:
                        step["run"] = step["run"].replace(flag, "")
                self.assertEqual(len(job_faults(jobs)), 1, job_faults(jobs))

    def test_packer_runs_with_the_standard_library_only(self) -> None:
        """Positive: pack.py imports with no site-packages. Negative: a planted third-party import fails."""
        result = pack_help_without_site(ROOT / "tools")
        self.assertEqual(result.returncode, 0, result.stderr)
        with tempfile.TemporaryDirectory() as temp:
            tools = pathlib.Path(temp)
            for package in PACK_PACKAGES:  # bound: three packages
                ignore = shutil.ignore_patterns("__pycache__")
                shutil.copytree(ROOT / "tools" / package, tools / package, ignore=ignore)
            self.assertEqual(pack_help_without_site(tools).returncode, 0)
            packer = tools / "release_pack" / "mod_zip.py"
            text = packer.read_text(encoding="utf-8")
            packer.write_text(text.replace("import stat\n", "import stat\nimport defusedxml\n"), encoding="utf-8")
            result = pack_help_without_site(tools)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("No module named 'defusedxml'", result.stderr)


if __name__ == "__main__":
    unittest.main()

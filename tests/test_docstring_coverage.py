# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the pre-push docstring coverage check from make verify-all.

lefthook.yml runs ``docstrings check --pre-push`` through .config/lefthook/engine.sh before every push, but the
generated make verify-all has no docstrings step, so a branch could pass verify-all and still be refused at push.
This module runs the same engine command on the working tree against its merge base with origin/<default branch>,
the range the first push of a new branch covers, and pins the command's verdict on planted repositories.
The command counts tracked files only: commit or stage a new file before verify-all to have it counted.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / ".config" / "lefthook" / "engine.sh"
# engine.sh may first install the pinned engine, bounded by PRAETOR_ENGINE_INSTALL_TIMEOUT (default 300 s).
DEADLINE_S = 420
# The comprehensions visit at most len(os.environ) inherited variables.
REPOSITORY_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
DOCUMENTED = '\n\ndef {name}():\n    """Return a planted value."""\n    return 1\n'
UNDOCUMENTED = "\n\ndef {name}():\n    return 1\n"


def coverage_check(root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run the pre-push hook's docstrings check on root's working tree against its default-branch merge base."""
    return subprocess.run(
        ["sh", str(LAUNCHER), "docstrings", "check", "-path", str(root)],
        cwd=ROOT, env=env, timeout=DEADLINE_S, check=False, capture_output=True, text=True,
    )


def git(root: Path, *arguments: str) -> None:
    """Run Git in a fixture repository with isolated configuration."""
    subprocess.run(["git", *arguments], cwd=root, env=FIXTURE_ENV, timeout=30, check=True, capture_output=True)


def commit(root: Path, message: str) -> None:
    """Commit the staged fixture files."""
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def plant_branch(root: Path, documented: int, undocumented: int) -> None:
    """Make origin/main a documented base commit and stage a branch file with the given function counts."""
    git(root, "init", "-q", "--template=", "-b", "main")
    (root / "base.py").write_text('"""Planted base."""' + DOCUMENTED.format(name="kept"), encoding="utf-8")
    git(root, "add", "base.py")
    commit(root, "Plant the base")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(root, "checkout", "-q", "-b", "topic")
    functions = [DOCUMENTED.format(name=f"documented_{index}") for index in range(documented)]
    functions += [UNDOCUMENTED.format(name=f"undocumented_{index}") for index in range(undocumented)]
    (root / "branch.py").write_text('"""Planted branch."""' + "".join(functions), encoding="utf-8")
    git(root, "add", "branch.py")


class DocstringCoverageTests(unittest.TestCase):
    """Hold this branch to the pre-push docstring threshold and pin the check's verdict on planted branches."""

    def planted_check(self, documented: int, undocumented: int) -> subprocess.CompletedProcess[str]:
        """Run the check on a fresh planted branch with the given function counts."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plant_branch(root, documented, undocumented)
            return coverage_check(root, FIXTURE_ENV)

    def test_branch_meets_pre_push_threshold(self) -> None:
        """Functions this branch adds or changes meet the threshold the pre-push hook enforces."""
        result = coverage_check(ROOT, REPOSITORY_ENV)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_documented_branch_passes(self) -> None:
        """A branch whose new functions all carry docstrings passes."""
        result = self.planted_check(documented=2, undocumented=0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_branch_below_threshold_fails_and_names_the_gap(self) -> None:
        """Three of four documented (75%) fails and names the undocumented function."""
        result = self.planted_check(documented=3, undocumented=1)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("branch.py:18 undocumented_0", result.stdout + result.stderr)

    def test_branch_at_threshold_passes(self) -> None:
        """Four of five documented is exactly 80%, which the threshold accepts."""
        result = self.planted_check(documented=4, undocumented=1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("80.00% (4/5 covered", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

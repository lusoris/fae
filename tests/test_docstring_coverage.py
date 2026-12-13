# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the pre-push docstring coverage check from make verify-all.

lefthook.yml runs ``docstrings check --pre-push`` through .config/lefthook/engine.sh before every push, but the
generated make verify-all has no docstrings step, so a branch could pass verify-all and still be refused at push.
This module snapshots the working tree, including untracked non-ignored files, into an unreferenced parented commit
through a temporary Git index without touching the real index, any ref or the worktree, then feeds ``docstrings check
-path <root> -pre-push`` one ``<local ref> <local sha> <remote ref> <remote sha>`` line for the branch's next push
(``refs/remotes/origin/<branch>`` when present, else forty zeros), and pins the verdict on planted repositories.
"""

from __future__ import annotations

from collections.abc import Mapping
import importlib.util
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / ".config" / "lefthook" / "engine.sh"
DEFAULT_INSTALL_TIMEOUT_S = 300
# PRAETOR_ENGINE_INSTALL_TIMEOUT bounds only engine.sh's `go install` step; the 120 s margin covers workflow
# pin discovery, cache placement, process startup under load, and praetorctl's 30 s `docstrings check` budget.
ENGINE_RUN_MARGIN_S = 120
GIT_TIMEOUT_S = 30
ZERO_OID = "0" * 40
MAX_INDEX_BYTES = 64 * 1024 * 1024
MAX_PLANTED_FUNCTIONS = 64
MISSING_SH_REASON = "the pre-push hook launcher (.config/lefthook/engine.sh) requires a POSIX shell (sh) on PATH"


def engine_deadline(environment: Mapping[str, str]) -> int:
    """Return PRAETOR_ENGINE_INSTALL_TIMEOUT when it is a positive ASCII integer, else 300, plus 120 s."""
    raw = environment.get("PRAETOR_ENGINE_INSTALL_TIMEOUT", "")
    try:
        install_s = int(raw, 10) if raw.isascii() and raw.isdigit() else 0
    except ValueError:
        install_s = 0
    return (install_s if install_s > 0 else DEFAULT_INSTALL_TIMEOUT_S) + ENGINE_RUN_MARGIN_S


DEADLINE_S = engine_deadline(os.environ)
# The comprehensions visit at most len(os.environ) inherited variables.
REPOSITORY_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
DOCUMENTED = '\n\ndef {name}():\n    """Return a planted value."""\n    return 1\n'
UNDOCUMENTED = "\n\ndef {name}():\n    return 1\n"


def run_git(
    root: Path, env: dict[str, str], *arguments: str, check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run one Git command in root under env with a 30 s deadline and captured text streams."""
    return subprocess.run(
        ["git", *arguments],
        cwd=root, env=env, timeout=GIT_TIMEOUT_S, check=check, capture_output=True, text=True,
    )


def index_file(root: Path, env: dict[str, str]) -> Path:
    """Resolve root's real Git index path via rev-parse --git-path, supporting linked worktrees."""
    return root / run_git(root, env, "rev-parse", "--git-path", "index").stdout.strip()


def read_index_bytes(path: Path) -> tuple[bytes, tuple[int, int]] | None:
    """Read a regular, non-symlink Git index file within MAX_INDEX_BYTES and its timestamps, or None if absent."""
    if path.is_symlink():
        raise ValueError(f"Git index path is a symlink: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError(f"Git index path is not a regular file: {path}")
        content = stream.read(MAX_INDEX_BYTES + 1)
    if len(content) > MAX_INDEX_BYTES:
        raise ValueError(f"Git index exceeds {MAX_INDEX_BYTES} bytes: {path}")
    return content, (metadata.st_atime_ns, metadata.st_mtime_ns)


def index_bytes(root: Path, env: dict[str, str]) -> bytes | None:
    """Return the raw bytes of root's real Git index file, or None when no index file exists."""
    loaded = read_index_bytes(index_file(root, env))
    return None if loaded is None else loaded[0]


def worktree_commit(root: Path, env: dict[str, str]) -> str:
    """Commit root's working tree (including untracked, non-ignored files) onto HEAD through a temporary index."""
    real_index = read_index_bytes(index_file(root, env))
    head_sha = run_git(root, env, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()
    with tempfile.TemporaryDirectory() as directory:
        temp_index = Path(directory) / "index"
        if real_index is not None:
            content, timestamps = real_index
            temp_index.write_bytes(content)
            os.utime(temp_index, ns=timestamps)
        temp_env = {**env, "GIT_INDEX_FILE": str(temp_index)}
        run_git(root, temp_env, "add", "-A")
        tree_sha = run_git(root, temp_env, "write-tree").stdout.strip()
        created = run_git(
            root, temp_env,
            "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
            "commit-tree", "--no-gpg-sign", tree_sha, "-p", head_sha, "-m", "Snapshot working tree",
        )
    return created.stdout.strip()


def push_stdin_line(root: Path, env: dict[str, str]) -> str:
    """Format `<local ref> <local sha> <remote ref> <remote sha>` (HEAD when detached; origin/<branch> or 40 zeros)."""
    local_sha = worktree_commit(root, env)
    symbolic = run_git(root, env, "symbolic-ref", "--quiet", "HEAD", check=False)
    if symbolic.returncode not in (0, 1):
        symbolic.check_returncode()
    local_ref = symbolic.stdout.strip() if symbolic.returncode == 0 else "HEAD"
    remote_ref = local_ref
    remote_sha = ZERO_OID
    if local_ref.startswith("refs/heads/"):
        branch = local_ref.removeprefix("refs/heads/")
        remote = run_git(
            root, env, "rev-parse", "--verify", "--quiet", "--end-of-options",
            f"refs/remotes/origin/{branch}^{{commit}}", check=False,
        )
        if remote.returncode not in (0, 1):
            remote.check_returncode()
        if remote.returncode == 0:
            remote_sha = remote.stdout.strip()
    return f"{local_ref} {local_sha} {remote_ref} {remote_sha}\n"


def coverage_check(root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run engine.sh `docstrings check -path <root> -pre-push` on a temp-index snapshot of root's next push."""
    stdin_line = push_stdin_line(root, env)
    return subprocess.run(
        ["sh", str(LAUNCHER), "docstrings", "check", "-path", str(root), "-pre-push"],
        input=stdin_line, cwd=ROOT, env=env, timeout=DEADLINE_S, check=False, capture_output=True, text=True,
    )


def observed_status(root: Path, env: dict[str, str]) -> str:
    """Return root's porcelain status without letting Git refresh stale index stat data (GIT_OPTIONAL_LOCKS=0).

    A plain ``git status`` rewrites the index when a tracked file's contents are unchanged but its stat
    data is stale, which would read as a write by coverage_check (Git 2.56.1, CodeRabbit 4903492682).
    """
    return run_git(root, {**env, "GIT_OPTIONAL_LOCKS": "0"}, "status", "--porcelain=v1", "-uall").stdout


def git(root: Path, *arguments: str) -> None:
    """Run Git in a fixture repository with isolated configuration."""
    run_git(root, FIXTURE_ENV, *arguments)


def commit(root: Path, message: str) -> None:
    """Commit the staged fixture files without GPG signing under the fixture identity."""
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def plant_branch(root: Path, documented: int, undocumented: int) -> None:
    """Make origin/main a documented base commit and stage a branch file with the given function counts."""
    if not (0 <= documented <= MAX_PLANTED_FUNCTIONS and 0 <= undocumented <= MAX_PLANTED_FUNCTIONS):
        raise ValueError(f"planted function counts must lie within 0..{MAX_PLANTED_FUNCTIONS}")
    git(root, "init", "-q", "--template=", "-b", "main")
    (root / "base.py").write_text('"""Planted base."""' + DOCUMENTED.format(name="kept"), encoding="utf-8")
    git(root, "add", "base.py")
    commit(root, "Plant the base")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(root, "checkout", "-q", "-b", "topic")
    # Each comprehension visits at most MAX_PLANTED_FUNCTIONS (64) indices.
    functions = [DOCUMENTED.format(name=f"documented_{index}") for index in range(documented)]
    functions += [UNDOCUMENTED.format(name=f"undocumented_{index}") for index in range(undocumented)]
    (root / "branch.py").write_text('"""Planted branch."""' + "".join(functions), encoding="utf-8")
    git(root, "add", "branch.py")


def load_module_with_env(name: str, environment: Mapping[str, str]) -> types.ModuleType:
    """Execute a fresh module copy of this file with os.environ temporarily replaced by environment."""
    source_path = Path(__file__).resolve()
    spec = importlib.util.spec_from_file_location(name, source_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot create module spec for {source_path}")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, dict(environment), clear=True):
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(name, None)
    return module


@unittest.skipIf(shutil.which("sh") is None, MISSING_SH_REASON)
class DocstringCoverageTests(unittest.TestCase):
    """Hold this branch's next push to the pre-push docstring threshold and pin verdicts on planted branches."""

    def checked_run(self, root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        """Run coverage_check while verifying that real index bytes, refs, HEAD and worktree status stay unchanged."""
        before_index = index_bytes(root, env)
        before_refs = run_git(root, env, "show-ref", check=False).stdout
        before_head = run_git(root, env, "rev-parse", "HEAD").stdout
        before_status = observed_status(root, env)
        result = coverage_check(root, env)
        self.assertEqual(index_bytes(root, env), before_index)
        self.assertEqual(run_git(root, env, "show-ref", check=False).stdout, before_refs)
        self.assertEqual(run_git(root, env, "rev-parse", "HEAD").stdout, before_head)
        self.assertEqual(observed_status(root, env), before_status)
        return result

    def assert_verdict(
        self, result: subprocess.CompletedProcess[str], *, passed: bool, expected: tuple[str, ...] = (),
    ) -> None:
        """Assert the exit-code polarity and each expected substring in combined stdout and stderr."""
        output = result.stdout + result.stderr
        if passed:
            self.assertEqual(result.returncode, 0, output)
        else:
            self.assertNotEqual(result.returncode, 0, output)
        self.assertLessEqual(len(expected), 4)
        # Check each of the at most four expected substrings verified above.
        for snippet in expected:
            self.assertIn(snippet, output)

    def planted_check(self, documented: int, undocumented: int) -> subprocess.CompletedProcess[str]:
        """Run the check on a fresh first-push planted branch with the given function counts."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plant_branch(root, documented, undocumented)
            return self.checked_run(root, FIXTURE_ENV)

    def test_branch_meets_pre_push_threshold(self) -> None:
        """Functions this branch's next push adds or changes meet the threshold the pre-push hook enforces."""
        self.assert_verdict(self.checked_run(ROOT, REPOSITORY_ENV), passed=True)

    def test_status_observation_keeps_stale_index_bytes(self) -> None:
        """Observing status around the check leaves the index bytes equal when a tracked file's stat data is stale."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            git(root, "init", "-q", "--template=", "-b", "main")
            (root / "tracked.txt").write_text("same\n", encoding="utf-8")
            git(root, "add", "tracked.txt")
            commit(root, "Track one file")
            stat = (root / "tracked.txt").stat()
            os.utime(root / "tracked.txt", ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
            before = index_bytes(root, FIXTURE_ENV)
            self.assertEqual(observed_status(root, FIXTURE_ENV), "")
            self.assertEqual(index_bytes(root, FIXTURE_ENV), before)

    def test_repository_run_leaves_real_index_unchanged(self) -> None:
        """Running coverage_check on the repository root leaves the real Git index bytes equal before and after."""
        before = index_bytes(ROOT, REPOSITORY_ENV)
        self.assertIsNotNone(before)
        self.assert_verdict(coverage_check(ROOT, REPOSITORY_ENV), passed=True)
        self.assertEqual(index_bytes(ROOT, REPOSITORY_ENV), before)

    def test_second_push_below_threshold_fails_and_names_the_gap(self) -> None:
        """A second push adding one undocumented function on top of 4/4 pushed documented functions fails at 0%."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plant_branch(root, documented=4, undocumented=0)
            commit(root, "Push documented first commit")
            git(root, "update-ref", "refs/remotes/origin/topic", "HEAD")
            (root / "second.py").write_text(
                '"""Second push."""' + UNDOCUMENTED.format(name="undocumented_second"), encoding="utf-8",
            )
            git(root, "add", "second.py")
            commit(root, "Add undocumented function for second push")
            result = self.checked_run(root, FIXTURE_ENV)
        self.assert_verdict(result, passed=False, expected=("0.00% (0/1 covered", "second.py:3 undocumented_second"))

    def test_untracked_file_with_undocumented_function_fails(self) -> None:
        """An untracked, non-ignored file carrying an undocumented function fails and leaves the real index clean."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plant_branch(root, documented=0, undocumented=0)
            (root / "untracked.py").write_text(
                '"""Untracked module."""' + UNDOCUMENTED.format(name="untracked_gap"), encoding="utf-8",
            )
            result = self.checked_run(root, FIXTURE_ENV)
        self.assert_verdict(result, passed=False, expected=("0.00% (0/1 covered", "untracked.py:3 untracked_gap"))

    def test_ignored_untracked_file_is_excluded(self) -> None:
        """An untracked file matched by .gitignore is excluded from the temporary-index snapshot."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plant_branch(root, documented=0, undocumented=0)
            (root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
            git(root, "add", ".gitignore")
            commit(root, "Ignore scratch file")
            (root / "ignored.py").write_text(
                '"""Ignored scratch."""' + UNDOCUMENTED.format(name="ignored_gap"), encoding="utf-8",
            )
            result = self.checked_run(root, FIXTURE_ENV)
        self.assert_verdict(result, passed=True, expected=("100.00% (0/0 covered",))

    def test_staged_uncommitted_documented_change_passes(self) -> None:
        """A staged but uncommitted documented function on top of an already-pushed branch is counted and passes."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plant_branch(root, documented=1, undocumented=0)
            commit(root, "Push initial documented commit")
            git(root, "update-ref", "refs/remotes/origin/topic", "HEAD")
            (root / "staged.py").write_text(
                '"""Staged change."""' + DOCUMENTED.format(name="staged_documented"), encoding="utf-8",
            )
            git(root, "add", "staged.py")
            result = self.checked_run(root, FIXTURE_ENV)
        self.assert_verdict(result, passed=True, expected=("100.00% (1/1 covered",))

    def test_documented_branch_passes(self) -> None:
        """A first-push branch whose new functions all carry docstrings passes."""
        self.assert_verdict(self.planted_check(documented=2, undocumented=0), passed=True, expected=("100.00% (2/2",))

    def test_branch_below_threshold_fails_and_names_the_gap(self) -> None:
        """Three of four documented (75%) on a first push fails and names the undocumented function."""
        self.assert_verdict(
            self.planted_check(documented=3, undocumented=1), passed=False, expected=("branch.py:18 undocumented_0",),
        )

    def test_branch_at_threshold_passes(self) -> None:
        """Four of five documented is exactly 80%, which the threshold accepts on a first push."""
        self.assert_verdict(
            self.planted_check(documented=4, undocumented=1), passed=True, expected=("80.00% (4/5 covered",),
        )

    def test_deadline_follows_install_timeout(self) -> None:
        """DEADLINE_S uses PRAETOR_ENGINE_INSTALL_TIMEOUT when positive integer, else 300, plus 120 s margin."""
        self.assertEqual(DEADLINE_S, engine_deadline(os.environ))
        timeout_key = "PRAETOR_ENGINE_INSTALL_TIMEOUT"
        # The comprehension visits at most len(os.environ) inherited variables.
        base_env = {key: value for key, value in os.environ.items() if key != timeout_key}
        loaded_600 = load_module_with_env("_docstring_deadline_600", {**base_env, timeout_key: "600"})
        self.assertEqual(loaded_600.DEADLINE_S, 720)
        completed = subprocess.CompletedProcess(["sh"], 0, "", "")
        stdin_stub = f"refs/heads/topic {'a' * 40} refs/heads/topic {ZERO_OID}\n"
        with (
            mock.patch.object(loaded_600, "push_stdin_line", return_value=stdin_stub),
            mock.patch.object(loaded_600.subprocess, "run", return_value=completed) as run_mock,
        ):
            loaded_600.coverage_check(ROOT, REPOSITORY_ENV)
        self.assertEqual(run_mock.call_args.kwargs["timeout"], 720)
        self.assertEqual(load_module_with_env("_docstring_deadline_unset", base_env).DEADLINE_S, 420)
        loaded_zero = load_module_with_env("_docstring_deadline_zero", {**base_env, timeout_key: "0"})
        self.assertEqual(loaded_zero.DEADLINE_S, 420)
        self.assertEqual(engine_deadline({timeout_key: "1"}), 121)
        # Check each of the four fixed non-positive or non-integer timeout strings.
        for invalid in ("", "0", "-5", "abc"):
            self.assertEqual(engine_deadline({timeout_key: invalid}), 420)

    def test_class_skips_when_sh_is_not_on_path(self) -> None:
        """Skip the whole test class naming the hook's POSIX shell requirement when sh is absent from PATH."""
        with tempfile.TemporaryDirectory() as empty_path:
            loaded = load_module_with_env("_docstring_missing_sh", {**os.environ, "PATH": empty_path})
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(loaded.DocstringCoverageTests)
        outcome = unittest.TestResult()
        suite.run(outcome)
        expected_count = suite.countTestCases()
        self.assertGreater(expected_count, 0)
        self.assertLessEqual(expected_count, MAX_PLANTED_FUNCTIONS)
        self.assertEqual(len(outcome.skipped), expected_count)
        self.assertEqual(outcome.errors, [])
        self.assertEqual(outcome.failures, [])
        # Inspect each skipped entry in DocstringCoverageTests (at most MAX_PLANTED_FUNCTIONS = 64).
        for _case, reason in outcome.skipped:
            self.assertEqual(reason, MISSING_SH_REASON)
            self.assertIn("POSIX shell", reason)


if __name__ == "__main__":
    unittest.main()

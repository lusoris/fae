# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that checkpoint.py judges one worktree on one ``HEAD`` commit and one branch.

Each test uses a small real repository. A commit made right after the first
count stands in for a commit made while the check runs.

Classes: positive (a pushed branch ahead of its base needs a pull request),
negative (a commit made during the check is reported, never dropped), boundary
(the early ends of the check: no tracking ref, checks off, no commit yet).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tool_loader import load_tool

SCRIPTS = ".config/lefthook/scripts"
CONFIG = {"enabled": True, "repository": "owner/repo", "remote": "origin", "base": "main"}
MOVED = "HEAD moved during the worktree check"
SWITCHED = "the branch changed during the worktree check"


class WorktreeHeadTest(unittest.TestCase):
    """``_worktree_pr_needed`` on a branch that is pushed and one commit ahead of its base."""

    def setUp(self) -> None:
        """Build the repository and load the hook modules without leaving ``common`` loaded."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        modules = mock.patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        self.common = load_tool(f"{SCRIPTS}/common.py")
        self.checkpoint = load_tool(f"{SCRIPTS}/checkpoint.py")
        self._git("init", "-q", "-b", "topic")

    def _git(self, *args: str) -> None:
        """Run Git in the test repository, without the caller's Git settings."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=self.root, env=env, check=True, capture_output=True, timeout=30)

    def _commit(self) -> None:
        """Add one empty commit without hooks or a signature."""
        self._git("commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "c")

    def _push_topic(self) -> None:
        """Write the tracking refs of a base and of a branch one commit ahead of it."""
        self._commit()
        self._git("update-ref", "refs/remotes/origin/main", "HEAD")
        self._commit()
        self._git("update-ref", "refs/remotes/origin/topic", "HEAD")

    def _judge(self, *, listed: str = "topic", commit_after_count: bool = False,
               git_after_count: tuple[str, ...] = (), **changes: object) -> tuple[str, list[str]]:
        """Return the pull request check and the reasons, with an optional change after the first count."""
        reasons: list[str] = []
        count = self.checkpoint._rev_list_count
        calls: list[int] = []

        def counted(*args: object, **kwargs: object) -> int:
            """Count as usual, then commit once if the test asks for it."""
            result = count(*args, **kwargs)
            calls.append(result)
            if commit_after_count and len(calls) == 1:
                self._commit()
            if git_after_count and len(calls) == 1:
                self._git(*git_after_count)
            return result

        with mock.patch.object(self.checkpoint, "_rev_list_count", counted):
            path, cfg, budget = str(self.root), CONFIG | changes, self.common.HookBudget(60)
            refs = self.checkpoint._worktree_refs(path, cfg, listed, budget)
            self.head = refs["HEAD"]
            kind = self.checkpoint._worktree_pr_needed(path, cfg, listed, refs, reasons, budget)
        return kind, reasons

    def test_pushed_branch_needs_a_pull_request(self) -> None:
        """A HEAD that stays put is judged as before."""
        self._push_topic()
        self.assertEqual(self._judge(), ("pushed", []))

    def test_commit_during_the_check_is_reported(self) -> None:
        """A commit between the counts leaves a reason instead of dropping the worktree."""
        self._push_topic()
        kind, reasons = self._judge(commit_after_count=True)
        self.assertEqual((kind, len(reasons)), ("", 1))
        self.assertIn(MOVED, reasons[0])

    def test_commit_is_reported_when_the_check_ends_early(self) -> None:
        """The same holds without a tracking ref for the branch and with pull request checks off."""
        self._push_topic()
        self._git("branch", "-m", "other")
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                self._git("update-ref", "refs/remotes/origin/topic", "HEAD")
                kind, reasons = self._judge(listed="other", commit_after_count=True, enabled=enabled)
                self.assertEqual((kind, len(reasons)), ("", 1))
                self.assertIn(MOVED, reasons[0])

    def test_commit_is_reported_beside_unpublished_commits(self) -> None:
        """The move is a second reason next to the count, and no pull request may clear them."""
        self._commit()
        kind, reasons = self._judge(commit_after_count=True)
        self.assertEqual((kind, len(reasons)), ("", 2))
        self.assertIn("1 commit(s) not on any remote", reasons[0])
        self.assertIn(MOVED, reasons[1])

    def test_switch_to_a_branch_of_the_same_commit_is_reported(self) -> None:
        """The pushed state and the pull request lookup never use two branch names."""
        self._push_topic()
        self._git("branch", "other")
        for other in ("other", "--detach"):
            with self.subTest(switch=other):
                self._git("switch", "-q", "topic")
                kind, reasons = self._judge(git_after_count=("switch", "-q", other))
                self.assertEqual((kind, len(reasons)), ("", 1))
                self.assertIn(SWITCHED, reasons[0])

    def test_switch_before_the_check_is_reported(self) -> None:
        """A branch left after the worktrees were listed is not judged under the old name."""
        self._push_topic()
        self._git("switch", "-q", "-c", "other")
        kind, reasons = self._judge()
        self.assertEqual((kind, len(reasons)), ("", 1))
        self.assertIn(SWITCHED, reasons[0])

    def test_detached_worktree_is_judged_without_a_branch(self) -> None:
        """A worktree listed without a branch stays quiet once its commit is on a remote."""
        self._push_topic()
        self._git("switch", "-q", "--detach")
        self.assertEqual(self._judge(listed=""), ("", []))

    def _landed_reasons(self, *, leave: bool = False, commit: bool = False) -> list[str]:
        """Judge one unpublished commit, then apply a merged pull request of it, or of the commit HEAD left to."""
        self._commit()
        self._git("update-ref", "refs/remotes/origin/main", "HEAD")
        landed = self.checkpoint._resolve_ref(str(self.root), "HEAD")
        (self.root / "change").write_text("change")
        self._git("add", "change")
        self._commit()
        kind, reasons = self._judge()
        self.assertEqual((kind, len(reasons)), ("landed", 1))
        if leave:
            self._git("reset", "-q", "--hard", landed)
        if commit:
            self._commit()
        merged = landed if leave else self.head
        entry = {"path": str(self.root), "branch": "topic", "judged_head": self.head}
        states = {"topic": {"MERGED", ("MERGED", merged, "main")}}
        self.checkpoint._apply_pull_request_states(
            CONFIG, [(entry, reasons, kind)], states, self.common.HookBudget(60))
        return reasons

    def test_merged_pull_request_of_the_counted_commit_clears_the_reason(self) -> None:
        """A HEAD that stays put is still shown as landed."""
        self.assertEqual(self._landed_reasons(), [])

    def test_merged_pull_request_of_another_commit_keeps_the_reason(self) -> None:
        """A HEAD that moved to a merged commit does not clear commits counted elsewhere."""
        self.assertEqual(self._landed_reasons(leave=True), ["1 commit(s) not on any remote"])

    def test_commit_after_the_judgement_keeps_the_reason(self) -> None:
        """A merged pull request of the counted commit does not cover a commit made on top of it."""
        self.assertEqual(self._landed_reasons(commit=True), ["1 commit(s) not on any remote"])

    def _judge_whole(self, function: str, *change: str) -> tuple[str, list[str]]:
        """Judge the worktree as the hook does, and run one Git command right after function returns."""
        real = getattr(self.checkpoint, function)
        done: list[bool] = []

        def changed(*args: object, **kwargs: object) -> object:
            """Run the real function, then the change, once."""
            result = real(*args, **kwargs)
            if not done:
                done.append(True)
                self._git(*change)
            return result

        entry = {"path": str(self.root), "branch": "topic"}
        with mock.patch.object(self.checkpoint, function, changed):
            _entry, reasons, kind = self.checkpoint._judge_worktree(
                str(self.root), CONFIG, entry, self.root, self.common.HookBudget(60))
        return kind, reasons

    def _change_file(self) -> None:
        """Commit a real change on top of the pushed branch, so nothing of it is in the base."""
        self._push_topic()
        (self.root / "change").write_text("change")
        self._git("add", "change")
        self._commit()
        self._git("update-ref", "refs/remotes/origin/topic", "HEAD")

    def test_tracking_ref_lost_after_the_count_is_reported(self) -> None:
        """A branch pruned during the check is not quiet on the strength of the count before it."""
        self._change_file()
        kind, reasons = self._judge_whole(
            "_rev_list_count", "update-ref", "-d", "refs/remotes/origin/topic")
        self.assertEqual((kind, len(reasons)), ("", 1))
        self.assertIn("a tracking ref moved during the worktree check", reasons[0])

    def test_commit_undone_after_the_clean_read_is_reported(self) -> None:
        """A clean working tree is not combined with a HEAD that was reset after it was read."""
        self._change_file()
        kind, reasons = self._judge_whole("_public_change_reason", "reset", "-q", "--soft", "HEAD~1")
        self.assertEqual((kind, len(reasons)), ("", 1))
        self.assertIn(MOVED, reasons[0])

    def test_judged_worktree_carries_the_counted_commit(self) -> None:
        """The judgement hands the counted commit to the pull request check."""
        self._commit()
        entry = {"path": str(self.root), "branch": "topic"}
        judged = self.checkpoint._judge_worktree(
            str(self.root), CONFIG, entry, self.root, self.common.HookBudget(60))
        self.assertEqual(judged[2], "landed")
        self.assertEqual(entry["judged_head"], self.checkpoint._resolve_ref(str(self.root), "HEAD"))

    def test_branch_without_a_commit_is_not_verified(self) -> None:
        """A branch without a commit is reported, not counted."""
        kind, reasons = self._judge()
        self.assertEqual((kind, len(reasons)), ("", 1))
        self.assertIn("HEAD names no commit", reasons[0])


if __name__ == "__main__":
    unittest.main()

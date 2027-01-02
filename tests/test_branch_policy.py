# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the scope-owner check and the ADR index check against a pull request head, read as data.

.github/workflows/branch-policy.yml starts on pull_request_target only, so GitHub takes that file from the default
branch, and the checkout without a ref gives this module and its imports from the default branch too. The pull request
head sits in scan-target/, and BULLSHIFT_BRANCH_POLICY_ROOT names it. Nothing under that directory is imported or executed:
Git reads its history and blobs, and the ADR files are read as text. The data checkout sets no repository, so it stays
on the base repository and refs/remotes/origin/main is the base repository's main; a checkout of the fork would supply
the fork's own main. A missing ref raises MissingRefError instead of skipping, so a checkout without that ref cannot
pass unchecked. A draft pull request fails at the first step of the job. The check is advisory: the ruleset does not
require it.

The two checks are those of tests/test_scope_owners.py (branch_scope_faults) and tests/test_adr_index.py
(read_adr_dir, check_index); the variable is read by scan_root of tests/scope_helpers.py. This module does not import
tests/test_secret_scope.py, which reads scan data at import and skips itself on a platform without os.O_NOFOLLOW or
os.O_NONBLOCK. Without BULLSHIFT_BRANCH_POLICY_ROOT the live test skips and names the variable (the
sibling modules check the local checkout); a set but bad value raises ValueError. The other tests replay the checks
against temporary Git repositories and compare the workflow with its expected document.
"""

from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import sys
import unittest
from unittest import mock

from draft_stop_step import DRAFT_STOP_STEP_LINES
from scope_helpers import scan_root
from test_adr_index import (GOOD_ROW, check_index, make_index, make_record, make_symlink, parse_index,
                            read_adr_dir)
from test_renovate_preset import make_temp_dir, read_config
from test_required_triggers import (HEAD_CONTROLLED_PR, RULESET, STANDARDS, advisory_check_faults,
                                    declared_status_contexts, ruleset_targets, target_checkout_faults,
                                    trigger_faults, workflow_steps)
from test_scope_owners import (GIT_IDENTITY_ARGS, OWNED_SEED_FILES, OWNERS_REL_PATH, MissingRefError,
                               branch_scope_faults, make_dirs, run_git, seed_owner_map_text, write_lf_text)
from unique_yaml import load_unique_yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
POLICY_ROOT_ENV = "BULLSHIFT_BRANCH_POLICY_ROOT"
WORKFLOW_NAME = "branch-policy.yml"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / WORKFLOW_NAME
SECRETS_PATH = ROOT / ".github" / "workflows" / "secrets.yml"
NO_ROWS_FAULT = "docs/adr/README.md: the index lists no row"
IMPORT_CHILD_TIMEOUT_S = 60
DRAFT_GUARD = "github.event.pull_request.draft != true"
HEAD_GROUP = ("${{ github.workflow }}-${{ github.event.pull_request.number }}-${{ "
              "github.event.pull_request.draft }}-${{ github.event.pull_request.head.sha || github.run_id }}")


def adr_faults(root: pathlib.Path) -> list[str]:
    """Return the ADR index faults of root/docs/adr, reading nothing below a docs or docs/adr that is no directory.

    A symbolic link, another non-directory or a missing entry is one fault. read_adr_dir raises ValueError for a
    linked or oversized file and OSError for an unreadable one."""
    folder = root
    for part in ("docs", "adr"):  # bound: two path parts
        folder = folder / part
        try:
            mode = os.lstat(folder).st_mode
        except FileNotFoundError:
            mode = 0
        if not stat.S_ISDIR(mode):
            return [f"{folder.relative_to(root).as_posix()}: must be a directory, not a symbolic link"]
    index, records = read_adr_dir(folder)
    faults = check_index(index, records)
    if not parse_index(index)[0]:
        faults.append(NO_ROWS_FAULT)
    return faults


def branch_policy_faults(root: pathlib.Path) -> list[str]:
    """Return the scope faults of root's HEAD against refs/remotes/origin/main, then the ADR index faults.

    Raises MissingRefError when either ref is absent."""
    return [*branch_scope_faults(root), *adr_faults(root)]


def expected_document() -> dict:
    """Return the decoded branch-policy.yml: the draft stop and trusted checkout are those of secrets.yml."""
    secrets_steps = load_unique_yaml(read_config(SECRETS_PATH))["jobs"]["secrets"]["steps"]
    draft_stop, trusted = secrets_steps[0], secrets_steps[1]
    data = {
        "name": "Check out the pull request head as data",
        "if": DRAFT_GUARD,
        "uses": trusted["uses"],
        "with": {
            "ref": "${{ github.event.pull_request.head.sha }}",
            "path": "scan-target",
            "fetch-depth": 0,
            "persist-credentials": False,
            "allow-unsafe-pr-checkout": True,
        },
    }
    check = {
        "name": "Check scope owners and the ADR index of the head",
        "if": DRAFT_GUARD,
        "shell": "bash",
        "env": {POLICY_ROOT_ENV: "${{ github.workspace }}/scan-target"},
        "run": "python3 -I -B -m unittest discover -s tests -p 'test_branch_policy.py'\n",
    }
    job = {
        "name": "Branch policy",
        "runs-on": "ubuntu-26.04",
        "timeout-minutes": 10,
        "permissions": {"contents": "read"},
        "steps": [draft_stop, trusted, data, check],
    }
    return {
        "name": "Branch policy",
        "on": {"pull_request_target": {"types": ["opened", "synchronize", "reopened", "ready_for_review", "edited"]}},
        "permissions": {},
        "concurrency": {"group": HEAD_GROUP, "cancel-in-progress": True},
        "jobs": {"branch-policy": job},
    }


def _same(left: object, right: object) -> bool:
    """Return whether two decoded values are equal with equal types (False is not 0)."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def shape_faults(text: str) -> list[str]:
    """Return how the decoded workflow text differs from expected_document, and a draft stop that is not shared."""
    document, expected = load_unique_yaml(text), expected_document()
    jobs, expected_jobs = document.pop("jobs"), expected.pop("jobs")
    faults = [] if _same(document, expected) else ["the top level differs"]
    job = dict(jobs.get("branch-policy", {}))
    expected_job = expected_jobs["branch-policy"]
    steps, expected_steps = job.pop("steps", []), expected_job.pop("steps")
    if list(jobs) != list(expected_jobs) or not _same(job, expected_job):
        faults.append("the job differs outside its steps")
    if len(steps) != len(expected_steps):
        faults.append(f"the job must hold exactly {len(expected_steps)} steps")
    else:
        faults.extend(f"steps[{index}] differs" for index, step in enumerate(steps)  # bound: four steps
                      if not _same(step, expected_steps[index]))
    blocks = workflow_steps(text.splitlines())
    if not blocks or tuple(blocks[0].rstrip().splitlines()) != DRAFT_STOP_STEP_LINES:
        faults.append("steps[0] is not the shared draft stop")
    return faults


def workflow_faults(text: str, contexts: list[str]) -> list[str]:
    """Return the shape, trigger, checkout and advisory faults of a branch-policy.yml text against contexts."""
    branches = ruleset_targets(json.loads(read_config(RULESET)))[0]
    declared = declared_status_contexts(read_config(STANDARDS).splitlines())
    return [
        *shape_faults(text),
        *trigger_faults(text, branches, WORKFLOW_NAME),
        *target_checkout_faults(text, WORKFLOW_NAME),
        *advisory_check_faults(WORKFLOW_NAME, text, contexts, declared),
    ]


class LiveBranchPolicyTest(unittest.TestCase):
    """Check the directory that BULLSHIFT_BRANCH_POLICY_ROOT names."""

    def test_named_head_has_no_branch_policy_faults(self) -> None:
        """The head named by the variable passes both checks; unset skips, a bad value raises."""
        if POLICY_ROOT_ENV not in os.environ:
            self.skipTest(f"{POLICY_ROOT_ENV} is not set; the sibling modules check the local checkout")
        self.assertEqual(branch_policy_faults(scan_root(os.environ, POLICY_ROOT_ENV)), [])


class PlantedRepositoryTest(unittest.TestCase):
    """Replay branch_policy_faults against temporary Git repositories."""

    def setUp(self) -> None:
        """Seed owned files and one indexed ADR record, and point origin/main at that commit."""
        self.repo = make_temp_dir(self)
        self.git("init", "-q", "--template=")
        files = dict(OWNED_SEED_FILES)
        files[OWNERS_REL_PATH.as_posix()] = seed_owner_map_text()
        files["docs/adr/README.md"] = make_index(GOOD_ROW)
        files["docs/adr/0001-a.md"] = make_record("0001", "Alpha", "Proposed")
        for rel_path, content in files.items():  # bound: the seeded files above
            self.write(rel_path, content)
        self.commit("chore(scopes): seed")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args: str) -> None:
        """Run Git in the temporary repository with the fixture identity."""
        run_git(self.repo, *GIT_IDENTITY_ARGS, *args)

    def write(self, rel_path: str, content: str) -> None:
        """Write content to rel_path below the repository."""
        target = self.repo / rel_path
        make_dirs(target.parent)
        write_lf_text(target, content)

    def commit(self, subject: str) -> None:
        """Stage every change and commit it with subject."""
        self.git("add", "-A")
        self.git("commit", "-qm", subject)

    def test_head_equal_to_origin_main_passes(self) -> None:
        """A head at origin/main has no fault."""
        self.assertEqual(branch_policy_faults(self.repo), [])

    def test_clean_branch_passes(self) -> None:
        """A commit on an unowned file has no fault."""
        self.write("notes.txt", "x\n")
        self.commit("docs(notes): x")
        self.assertEqual(branch_policy_faults(self.repo), [])

    def test_owned_file_needs_its_scope(self) -> None:
        """An owned file passes under its scope and faults under another."""
        for subject, expected in (  # bound: two subjects
            ("chore(lanes): x", []),
            ("test(lint): x", [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"]),
        ):
            with self.subTest(subject=subject):
                self.git("checkout", "-q", "--detach", "refs/remotes/origin/main")
                self.write(".config/lane-brief.yaml", f"# {subject}\n")
                self.commit(subject)
                self.assertEqual(branch_policy_faults(self.repo), expected)

    def test_record_without_index_row_faults(self) -> None:
        """A new ADR record with no row is a fault."""
        self.write("docs/adr/0002-b.md", make_record("0002", "Beta", "Proposed"))
        self.commit("docs(adr): b")
        self.assertEqual(branch_policy_faults(self.repo), ["0002-b.md: no index row"])

    def test_record_status_differing_from_row_faults(self) -> None:
        """A record status that differs from its row is a fault."""
        self.write("docs/adr/0001-a.md", make_record("0001", "Alpha", "Accepted"))
        self.commit("docs(adr): a")
        self.assertEqual(branch_policy_faults(self.repo),
                         ["0001-a.md: index status 'Proposed' differs from record status 'Accepted'"])

    def test_index_without_rows_faults(self) -> None:
        """An index that lists no row is a fault."""
        self.git("rm", "-q", "docs/adr/0001-a.md")
        self.write("docs/adr/README.md", make_index())
        self.commit("docs(adr): empty")
        self.assertEqual(branch_policy_faults(self.repo), [NO_ROWS_FAULT])

    def test_missing_origin_main_raises(self) -> None:
        """Without origin/main the check raises instead of skipping."""
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(MissingRefError):
            branch_policy_faults(self.repo)

    def _assert_linked_folder(self, rel_path: str) -> None:
        """Move rel_path aside, commit a link to it, and require one fault with no ADR read."""
        moved = self.repo / "moved"
        (self.repo / rel_path).rename(moved)
        make_symlink(self, self.repo / rel_path, moved, is_dir=True)
        self.commit("docs(adr): link")
        with mock.patch(f"{__name__}.read_adr_dir", side_effect=AssertionError("read below a link")):
            self.assertEqual(branch_policy_faults(self.repo),
                             [f"{rel_path}: must be a directory, not a symbolic link"])

    def test_linked_adr_folder_is_not_read(self) -> None:
        """A docs/adr symbolic link is a fault."""
        self._assert_linked_folder("docs/adr")

    def test_linked_docs_folder_is_not_read(self) -> None:
        """A docs symbolic link is a fault."""
        self._assert_linked_folder("docs")

    def test_bad_root_value_raises(self) -> None:
        """An empty, relative or linked variable value makes the live test raise, naming the variable."""
        link = make_temp_dir(self) / "link"
        make_symlink(self, link, self.repo, is_dir=True)
        live = LiveBranchPolicyTest("test_named_head_has_no_branch_policy_faults")
        for value in ("", "relative/dir", str(link), f"{link}/"):  # bound: four values
            with self.subTest(value=value), mock.patch.dict(os.environ, {POLICY_ROOT_ENV: value}):
                with self.assertRaisesRegex(ValueError, POLICY_ROOT_ENV):
                    live.test_named_head_has_no_branch_policy_faults()

    def test_live_test_reads_the_named_root_or_skips(self) -> None:
        """A good value is checked; without the variable the skip reason names it."""
        live = LiveBranchPolicyTest("test_named_head_has_no_branch_policy_faults")
        with mock.patch.dict(os.environ, {POLICY_ROOT_ENV: str(self.repo)}):
            live.test_named_head_has_no_branch_policy_faults()
            self.git("update-ref", "-d", "refs/remotes/origin/main")
            with self.assertRaises(MissingRefError):
                live.test_named_head_has_no_branch_policy_faults()
        with mock.patch.dict(os.environ):
            os.environ.pop(POLICY_ROOT_ENV, None)
            with self.assertRaisesRegex(unittest.SkipTest, POLICY_ROOT_ENV):
                live.test_named_head_has_no_branch_policy_faults()


class ImportIsolationTest(unittest.TestCase):
    """Guard what importing this module pulls in."""

    def test_import_needs_no_scan_flags_and_leaves_test_secret_scope_unloaded(self) -> None:
        """A child Python process drops os.O_NOFOLLOW and os.O_NONBLOCK where present, puts this file's directory
        first on sys.path and imports test_branch_policy. It must exit 0 within IMPORT_CHILD_TIMEOUT_S seconds and
        report test_secret_scope absent from sys.modules.
        """
        code = (
            "import os, sys\n"
            "for flag in ('O_NOFOLLOW', 'O_NONBLOCK'):\n"
            "    vars(os).pop(flag, None)\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import test_branch_policy\n"
            "print('test_secret_scope' in sys.modules)\n"
        )
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, str(pathlib.Path(__file__).resolve().parent)],
            capture_output=True, text=True, timeout=IMPORT_CHILD_TIMEOUT_S, check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "False\n")


class WorkflowShapeTest(unittest.TestCase):
    """Pin branch-policy.yml and show that each planted change to it is a fault."""

    def setUp(self) -> None:
        """Read the workflow and the ruleset's required check names."""
        self.text = read_config(WORKFLOW_PATH)
        self.contexts = ruleset_targets(json.loads(read_config(RULESET)))[1]

    def _planted(self, old: str, new: str) -> list[str]:
        """Return the faults after replacing the one occurrence of old with new."""
        self.assertEqual(self.text.count(old), 1, old)
        return workflow_faults(self.text.replace(old, new), self.contexts)

    def test_workflow_has_no_faults(self) -> None:
        """The repository workflow matches the expected document."""
        self.assertEqual(workflow_faults(self.text, self.contexts), [])

    def test_removed_draft_stop_faults(self) -> None:
        """Removing the draft stop step is a fault."""
        self.assertEqual(self._planted("\n".join(DRAFT_STOP_STEP_LINES) + "\n\n", ""),
                         ["the job must hold exactly 4 steps", "steps[0] is not the shared draft stop"])

    def test_step_changes_fault(self) -> None:
        """Each change to the data checkout or to the check step is one fault on that step."""
        ref = "          ref: ${{ github.event.pull_request.head.sha }}\n"
        variable = "          BULLSHIFT_BRANCH_POLICY_ROOT: ${{ github.workspace }}/scan-target\n"
        run = "          python3 -I -B -m unittest discover -s tests -p"
        shell = "        shell: bash\n        env:\n          BULLSHIFT_BRANCH"
        cases = (
            ("repository key", 2, ref, "          repository: owner/fork\n" + ref),
            ("ref removed", 2, ref, ""),
            ("fetch-depth 1", 2, "fetch-depth: 0\n          persist", "fetch-depth: 1\n          persist"),
            ("persist-credentials true", 2, "persist-credentials: false\n          allow",
             "persist-credentials: true\n          allow"),
            ("variable line removed", 3, variable, ""),
            ("discover in the head", 3, run, run.replace("-s tests", "-s scan-target/tests")),
            ("working-directory", 3, shell, "        working-directory: scan-target\n" + shell),
            ("step continue-on-error", 3, shell, "        continue-on-error: true\n" + shell),
        )
        for label, index, old, new in cases:  # bound: eight cases
            with self.subTest(label):
                self.assertEqual(self._planted(old, new), [f"steps[{index}] differs"])

    def test_job_and_permission_changes_fault(self) -> None:
        """continue-on-error on the job and wider permissions are faults."""
        job = ["the job differs outside its steps"]
        timeout = "    timeout-minutes: 10\n"
        self.assertEqual(self._planted(timeout, timeout + "    continue-on-error: true\n"), job)
        self.assertEqual(self._planted("      contents: read\n", "      contents: write\n"), job)
        self.assertEqual(self._planted("permissions: {}\n", "permissions: write-all\n"), ["the top level differs"])

    def test_added_pull_request_trigger_faults(self) -> None:
        """A pull_request trigger would run the head's copy of the workflow."""
        trigger = "  pull_request_target:\n"
        added = "  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review, edited]\n"
        self.assertEqual(self._planted(trigger, added + trigger),
                         ["the top level differs", f"{WORKFLOW_NAME}: {HEAD_CONTROLLED_PR}"])

    def test_required_context_faults(self) -> None:
        """Naming the job in the ruleset contexts is a fault."""
        self.assertEqual(
            workflow_faults(self.text, [*self.contexts, "Branch policy"]),
            [f'{WORKFLOW_NAME}: advisory job "Branch policy" is in .github/rulesets/main.json; '
             f"move {WORKFLOW_NAME} to TARGET_WORKFLOWS when the check becomes required"],
        )


if __name__ == "__main__":
    unittest.main()

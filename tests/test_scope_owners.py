# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check that owned policy files change only under commits carrying an owner scope.

Reads `.config/scope-owners.txt` against `git ls-files`, parses Conventional Commit
subjects `type(scope[,scope...])[!]: text` with `fullmatch`, checks net branch changes
from `git merge-base origin/main HEAD` to `HEAD` (`git log --no-merges --format=%s`
and `git diff --no-renames --name-only -z`), and replays PR 41 fixtures and isolated
temporary Git repositories.
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Mapping, Sequence, Set as AbstractSet

from test_renovate_preset import read_config

ROOT = pathlib.Path(__file__).resolve().parent.parent
OWNERS_REL_PATH = pathlib.PurePosixPath(".config/scope-owners.txt")
OWNERS_PATH = ROOT / OWNERS_REL_PATH
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "scope_owners"
DEFAULT_BASE_REF = "origin/main"

GIT_TIMEOUT_S = 30.0
MAX_GIT_BYTES = 1_048_576
MAX_STDERR_BYTES = 65_536
MAX_OWNER_LINES = 4_096
MAX_FIXTURE_LINES = 4_096
MAX_TRACKED_PATHS = 65_536
MAX_SUBJECTS = 16_384
MAX_DIFF_PATHS = 65_536

SCOPE_TOKEN = r"[a-z0-9][a-z0-9-]*"
SCOPE_LIST = rf"{SCOPE_TOKEN}(?:,{SCOPE_TOKEN})*"
PATH_SEGMENT = r"[A-Za-z0-9._-]+"
OWNER_ENTRY_RE = re.compile(
    rf"(?P<path>{PATH_SEGMENT}(?:/{PATH_SEGMENT})*) (?P<scopes>{SCOPE_LIST})",
)
SUBJECT_RE = re.compile(
    rf"(?P<type>{SCOPE_TOKEN})(?:\((?P<scopes>{SCOPE_LIST})\))?!?: (?P<text>[^\r\n]*\S[^\r\n]*)",
)
FIXTURE_LINE_RE = re.compile(r"(?P<kind>subject|path): (?P<value>[^\r\n]*\S[^\r\n]*)")
HEX_OID_RE = re.compile(r"[0-9a-f]{40,64}")

# bound: at most len(os.environ) inherited environment variables.
GIT_ENV = {
    name: value for name, value in os.environ.items() if not name.startswith("GIT_")
} | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}

GIT_IDENTITY_ARGS = (
    "-c", "user.name=Scope Fixture",
    "-c", "user.email=scope@example.invalid",
    "-c", "commit.gpgsign=false",
)

OWNED_SEED_FILES: tuple[tuple[str, str], ...] = (
    (".config/lane-brief.yaml", "required_by_stage:\n  impl:\n    - doc-omits-behaviour\n"),
    ("renovate.json", '{\n  "extends": ["github>plurano/horistes"]\n}\n'),
    (".coderabbit.yaml", "reviews:\n  profile: assertive\n"),
    (".github/pull_request_template.md", "## Description\n\nSummary.\n"),
)


class MissingRefError(Exception):
    """Raised when the comparison base ref does not exist in the Git repository."""


def run_git(
    cwd: pathlib.Path,
    *args: str,
    max_bytes: int = MAX_GIT_BYTES,
    timeout_s: float = GIT_TIMEOUT_S,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Run Git in `cwd` with isolated config, `timeout_s` deadline and `max_bytes` stdout cap."""
    cmd = ["git", *args]
    with tempfile.TemporaryFile() as out_file, tempfile.TemporaryFile() as err_file:
        proc = subprocess.run(
            cmd, cwd=cwd, env=GIT_ENV, stdin=subprocess.DEVNULL,
            stdout=out_file, stderr=err_file, timeout=timeout_s, check=False,
        )
        out_file.seek(0)
        stdout = out_file.read(max_bytes + 1)
        err_file.seek(0)
        stderr = err_file.read(MAX_STDERR_BYTES + 1)
    if len(stdout) > max_bytes:
        subcommand = args[0] if args else "git"
        raise ValueError(f"git {subcommand} output exceeds {max_bytes} bytes")
    if check and proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, stdout, stderr)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def split_lf_lines(text: str, limit: int, label: str) -> list[str]:
    """Split LF-delimited `text` into at most `limit` lines without splitting on CR or other controls."""
    if not text:
        return []
    body = text[:-1] if text.endswith("\n") else text
    lines = body.split("\n")
    if len(lines) > limit:
        raise ValueError(f"{label} exceeds {limit} lines")
    return lines


def split_nul_records(raw: str, limit: int, label: str) -> list[str]:
    """Split NUL-terminated `raw` output into at most `limit` non-empty path strings."""
    if not raw:
        return []
    if not raw.endswith("\0"):
        raise ValueError(f"{label} output missing trailing NUL")
    records = raw[:-1].split("\0")
    if len(records) > limit:
        raise ValueError(f"{label} exceeds {limit} records")
    # bound: at most limit NUL-terminated records.
    if any(not item for item in records):
        raise ValueError(f"{label} contains an empty path")
    return records


def tracked_paths(cwd: pathlib.Path) -> frozenset[str]:
    """Return the set of paths listed by `git ls-files -z` in `cwd`."""
    raw = run_git(cwd, "ls-files", "-z").stdout.decode("utf-8")
    return frozenset(split_nul_records(raw, MAX_TRACKED_PATHS, "git ls-files"))


def parse_owners(
    text: str, tracked: AbstractSet[str],
) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Parse `.config/scope-owners.txt` text against `tracked`, returning `(owners, faults)`.

    Empty lines and `#` comment lines (without CR) are skipped. Every other line must
    fullmatch `<path> <scope>[,<scope>...]`, name a path not seen earlier in `text`,
    and appear in `tracked`; violations append one fault naming the 1-based line number.
    Raises `ValueError` above `MAX_OWNER_LINES` lines.
    """
    lines = split_lf_lines(text, MAX_OWNER_LINES, "scope-owners")
    owners: dict[str, frozenset[str]] = {}
    seen_paths: set[str] = set()
    faults: list[str] = []
    # bound: at most MAX_OWNER_LINES lines in text.
    for line_no, line in enumerate(lines, start=1):
        if not line or (line.startswith("#") and "\r" not in line):
            continue
        match = OWNER_ENTRY_RE.fullmatch(line)
        if match is None:
            faults.append(f"line {line_no}: invalid owner entry {line!r}")
            continue
        path = match.group("path")
        if path in seen_paths:
            faults.append(f"line {line_no}: duplicate path {path}")
            continue
        seen_paths.add(path)
        if path not in tracked:
            faults.append(f"line {line_no}: untracked path {path}")
            continue
        owners[path] = frozenset(match.group("scopes").split(","))
    return owners, faults


def read_owners(root: pathlib.Path) -> tuple[dict[str, frozenset[str]], list[str]]:
    """Read `.config/scope-owners.txt` under `root` and validate its entries against `git ls-files`."""
    return parse_owners(read_config(root / OWNERS_REL_PATH), tracked_paths(root))


def subject_scopes(subject: str) -> frozenset[str]:
    """Return scopes from a `type(scope[,scope...])[!]: text` subject, or empty set otherwise."""
    match = SUBJECT_RE.fullmatch(subject)
    if match is None or match.group("scopes") is None:
        return frozenset()
    return frozenset(match.group("scopes").split(","))


def scope_faults(
    owners: Mapping[str, AbstractSet[str]],
    subjects: Sequence[str],
    paths: Sequence[str],
) -> list[str]:
    """Return one sorted fault per unique owned path in `paths` whose scopes do not meet `subjects`.

    Raises `ValueError` above `MAX_SUBJECTS` subjects or `MAX_DIFF_PATHS` paths.
    """
    if len(subjects) > MAX_SUBJECTS:
        raise ValueError(f"subjects exceed {MAX_SUBJECTS} entries")
    if len(paths) > MAX_DIFF_PATHS:
        raise ValueError(f"paths exceed {MAX_DIFF_PATHS} entries")
    seen: set[str] = set()
    # bound: at most MAX_SUBJECTS commit subjects.
    for subject in subjects:
        seen.update(subject_scopes(subject))
    unique_paths = sorted(set(paths))
    faults: list[str] = []
    # bound: at most MAX_DIFF_PATHS unique changed paths.
    for path in unique_paths:
        required = owners.get(path)
        if required is not None and not (seen & required):
            owner_text = ",".join(sorted(required))
            seen_text = ",".join(sorted(seen)) if seen else "none"
            faults.append(f"{path}: owner scopes {owner_text}; scopes seen {seen_text}")
    return faults


def collect_branch(
    cwd: pathlib.Path, base_ref: str = DEFAULT_BASE_REF,
) -> tuple[list[str], list[str]]:
    """Collect non-merge commit subjects and `--no-renames` diff paths from `merge-base` to `HEAD`.

    Raises `MissingRefError` when `base_ref` is absent, `CalledProcessError` on Git failures,
    and `ValueError` on malformed or oversized Git output.
    """
    probe = run_git(
        cwd, "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}", "--", check=False,
    )
    if probe.returncode == 1 and not probe.stderr:
        raise MissingRefError(f"missing Git ref {base_ref}")
    if probe.returncode != 0:
        raise subprocess.CalledProcessError(probe.returncode, probe.args, probe.stdout, probe.stderr)
    base = run_git(cwd, "merge-base", base_ref, "HEAD").stdout.decode("utf-8").strip()
    if HEX_OID_RE.fullmatch(base) is None:
        raise ValueError(f"unexpected merge-base output {base!r}")
    log_text = run_git(
        cwd, "log", "--no-merges", "--format=%s", f"{base}..HEAD",
    ).stdout.decode("utf-8")
    subjects = split_lf_lines(log_text, MAX_SUBJECTS, "git log")
    diff_text = run_git(
        cwd, "diff", "--no-renames", "--name-only", "-z", base, "HEAD",
    ).stdout.decode("utf-8")
    paths = split_nul_records(diff_text, MAX_DIFF_PATHS, "git diff")
    return subjects, paths


def live_scope_faults(
    case: unittest.TestCase,
    cwd: pathlib.Path,
    owners: Mapping[str, AbstractSet[str]],
    base_ref: str = DEFAULT_BASE_REF,
) -> list[str]:
    """Run `collect_branch` and `scope_faults`, skipping `case` when `base_ref` is missing."""
    try:
        subjects, paths = collect_branch(cwd, base_ref=base_ref)
    except MissingRefError as error:
        case.skipTest(str(error))
    return scope_faults(owners, subjects, paths)


def read_fixture(path: pathlib.Path) -> tuple[list[str], list[str]]:
    """Read a `subject:` / `path:` plain-text replay fixture into `(subjects, paths)`.

    Raises `ValueError` on malformed lines, missing `subject:` or `path:` entries, or
    above `MAX_FIXTURE_LINES` lines.
    """
    lines = split_lf_lines(read_config(path), MAX_FIXTURE_LINES, path.name)
    subjects: list[str] = []
    paths: list[str] = []
    # bound: at most MAX_FIXTURE_LINES lines in fixture file.
    for line_no, line in enumerate(lines, start=1):
        if not line or (line.startswith("#") and "\r" not in line):
            continue
        match = FIXTURE_LINE_RE.fullmatch(line)
        if match is None:
            raise ValueError(f"{path.name}:{line_no}: invalid fixture line {line!r}")
        if match.group("kind") == "subject":
            subjects.append(match.group("value"))
        else:
            paths.append(match.group("value"))
    if not subjects or not paths:
        raise ValueError(f"{path.name}: fixture must define at least one subject and one path")
    return subjects, paths


class LiveRepositoryTests(unittest.TestCase):
    """Verify `.config/scope-owners.txt` and the current branch against `origin/main`."""

    def test_repository_owner_map_has_no_faults(self) -> None:
        """All entries in `.config/scope-owners.txt` parse cleanly and name tracked files."""
        owners, faults = read_owners(ROOT)
        self.assertEqual(faults, [])
        self.assertGreaterEqual(len(owners), 1)

    def test_live_worktree_branch_has_no_scope_faults(self) -> None:
        """The live collector reports no out-of-scope owned file changes on this worktree."""
        owners, faults = read_owners(ROOT)
        self.assertEqual(faults, [])
        self.assertEqual(live_scope_faults(self, ROOT, owners), [])


class FixtureReplayTests(unittest.TestCase):
    """Replay PR 41 red and final heads from plain-text fixtures against `.config/scope-owners.txt`."""

    def test_pr41_red_head_reports_lane_brief_fault(self) -> None:
        """PR 41 red head faults on `.config/lane-brief.yaml` with owner `lanes` and seen `lint`."""
        owners, owner_faults = read_owners(ROOT)
        self.assertEqual(owner_faults, [])
        subjects, paths = read_fixture(FIXTURES_DIR / "pr41-red-head.txt")
        self.assertEqual(
            scope_faults(owners, subjects, paths),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_pr41_final_head_reports_no_faults(self) -> None:
        """PR 41 final head touches no owned file and reports zero faults."""
        owners, owner_faults = read_owners(ROOT)
        self.assertEqual(owner_faults, [])
        subjects, paths = read_fixture(FIXTURES_DIR / "pr41-final-head.txt")
        self.assertEqual(scope_faults(owners, subjects, paths), [])

    def test_malformed_or_incomplete_fixture_raises_value_error(self) -> None:
        """A fixture with an unknown prefix or without both `subject:` and `path:` raises `ValueError`."""
        with tempfile.TemporaryDirectory() as folder:
            sample = pathlib.Path(folder) / "bad.txt"
            # bound: three invalid fixture bodies.
            for body in ("other: x\n", "subject: feat(lanes): x\n", "path: renovate.json\n"):
                with self.subTest(body=body):
                    sample.write_text(body, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        read_fixture(sample)


class OwnerMapReaderTests(unittest.TestCase):
    """Positive, negative and boundary tests for `parse_owners`."""

    TRACKED = frozenset({
        ".config/lane-brief.yaml",
        ".config/scope-owners.txt",
        "renovate.json",
    })

    def test_comments_blank_lines_and_multi_scope_entries_pass(self) -> None:
        """Leading and interior `#` comments, empty lines and comma-joined scopes parse cleanly."""
        text = (
            "# leading comment one\n"
            "# leading comment two\n"
            "\n"
            ".config/lane-brief.yaml lanes\n"
            "# middle comment\n"
            "\n"
            "renovate.json renovate,deps\n"
        )
        owners, faults = parse_owners(text, self.TRACKED)
        self.assertEqual(faults, [])
        self.assertEqual(
            owners,
            {
                ".config/lane-brief.yaml": frozenset({"lanes"}),
                "renovate.json": frozenset({"renovate", "deps"}),
            },
        )

    def test_malformed_untracked_and_duplicate_lines_fault_with_line_number(self) -> None:
        """Two spaces, tab, uppercase scope, trailing comma, untracked path and duplicate path each fault."""
        cases: tuple[tuple[str, str, list[str]], ...] = (
            (
                "two_spaces",
                "# header\n\n.config/lane-brief.yaml  lanes\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml  lanes'"],
            ),
            (
                "tab",
                "# header\n\n.config/lane-brief.yaml\tlanes\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml\\tlanes'"],
            ),
            (
                "uppercase_scope",
                "# header\n\n.config/lane-brief.yaml laneS\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml laneS'"],
            ),
            (
                "trailing_comma",
                "# header\n\n.config/lane-brief.yaml lanes,\n",
                ["line 3: invalid owner entry '.config/lane-brief.yaml lanes,'"],
            ),
            (
                "untracked_path",
                "# header\n\nuntracked.txt lanes\n",
                ["line 3: untracked path untracked.txt"],
            ),
            (
                "duplicate_path",
                "# header\n\n.config/lane-brief.yaml lanes\n.config/lane-brief.yaml scopes\n",
                ["line 4: duplicate path .config/lane-brief.yaml"],
            ),
        )
        # bound: six negative owner-map cases.
        for label, text, expected in cases:
            with self.subTest(case=label):
                _, faults = parse_owners(text, self.TRACKED)
                self.assertEqual(faults, expected)

    def test_owner_line_bound_accepts_cap_and_rejects_above_cap(self) -> None:
        """An owner file of `MAX_OWNER_LINES` comment lines passes; one line more raises `ValueError`."""
        at_cap = "# c\n" * MAX_OWNER_LINES
        owners, faults = parse_owners(at_cap, self.TRACKED)
        self.assertEqual((owners, faults), ({}, []))
        with self.assertRaises(ValueError):
            parse_owners("# c\n" * (MAX_OWNER_LINES + 1), self.TRACKED)


class SubjectAndPureCheckTests(unittest.TestCase):
    """Boundary and negative tests for `subject_scopes`, `scope_faults` and bounded helpers."""

    def test_breaking_subjects_parse_and_malformed_subjects_return_empty_set(self) -> None:
        """`feat!: x` and `feat(a)!: x` match `SUBJECT_RE`; invalid or merge subjects return empty."""
        self.assertIsNotNone(SUBJECT_RE.fullmatch("feat!: x"))
        self.assertEqual(subject_scopes("feat!: x"), frozenset())
        self.assertIsNotNone(SUBJECT_RE.fullmatch("feat(a)!: x"))
        self.assertEqual(subject_scopes("feat(a)!: x"), frozenset({"a"}))
        self.assertEqual(subject_scopes("chore(lint,lanes): x"), frozenset({"lint", "lanes"}))
        rejected = (
            "feat(a b): x",
            "feat(): x",
            "Merge branch 'main'",
            "feat(a,): x",
            "feat(A): x",
            "feat(a): ",
        )
        # bound: six rejected subject forms.
        for subject in rejected:
            with self.subTest(subject=subject):
                self.assertIsNone(SUBJECT_RE.fullmatch(subject))
                self.assertEqual(subject_scopes(subject), frozenset())

    def test_scope_faults_sorts_and_deduplicates_paths_and_scopes(self) -> None:
        """Repeated changed paths emit one fault per path with sorted owner and seen scopes."""
        owners = {
            "renovate.json": frozenset({"renovate", "deps"}),
            ".coderabbit.yaml": frozenset({"review"}),
        }
        faults = scope_faults(
            owners,
            ["test(z-scope): a", "fix(a-scope): b", "feat!: c"],
            ["renovate.json", ".coderabbit.yaml", "renovate.json", "README.md"],
        )
        self.assertEqual(
            faults,
            [
                ".coderabbit.yaml: owner scopes review; scopes seen a-scope,z-scope",
                "renovate.json: owner scopes deps,renovate; scopes seen a-scope,z-scope",
            ],
        )

    def test_run_git_enforces_output_byte_cap(self) -> None:
        """`run_git` accepts output at `max_bytes` and raises `ValueError` one byte tighter."""
        full = run_git(ROOT, "rev-parse", "HEAD").stdout
        exact = run_git(ROOT, "rev-parse", "HEAD", max_bytes=len(full)).stdout
        self.assertEqual(exact, full)
        with self.assertRaises(ValueError):
            run_git(ROOT, "rev-parse", "HEAD", max_bytes=len(full) - 1)


class TempRepositoryTests(unittest.TestCase):
    """Hermetic temporary Git repository tests for `collect_branch` and `live_scope_faults`."""

    def setUp(self) -> None:
        """Seed an isolated Git repository with `.config/scope-owners.txt` and all owned files."""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.repo = pathlib.Path(temp_dir.name)
        self.git("init", "-q", "--template=")
        owners_dest = self.repo / OWNERS_REL_PATH
        owners_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OWNERS_PATH, owners_dest)
        seeded_paths = [str(OWNERS_REL_PATH)]
        # bound: four additional seeded owned files in OWNED_SEED_FILES.
        for rel_path, content in OWNED_SEED_FILES:
            target = self.repo / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            seeded_paths.append(rel_path)
        self.git("add", "--", *seeded_paths)
        self.git("commit", "-qm", "chore(scopes): seed owned files")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.owners, owner_faults = read_owners(self.repo)
        self.assertEqual(owner_faults, [])

    def git(self, *args: str) -> bytes:
        """Run Git in `self.repo` with test identity flags and isolated configuration."""
        return run_git(self.repo, *GIT_IDENTITY_ARGS, *args).stdout

    def write_repo_file(self, rel_path: str, content: str) -> None:
        """Write UTF-8 `content` to `rel_path` inside `self.repo`."""
        target = self.repo / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def test_head_equal_to_base_and_missing_origin_main_boundary(self) -> None:
        """`HEAD` at `origin/main` yields zero faults; removing `origin/main` skips naming the ref."""
        self.assertEqual(live_scope_faults(self, self.repo, self.owners), [])
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(unittest.SkipTest) as ctx:
            live_scope_faults(self, self.repo, self.owners)
        self.assertIn("origin/main", str(ctx.exception))

    def test_wrong_scope_commit_on_lane_brief_faults(self) -> None:
        """Changing `.config/lane-brief.yaml` under `test(lint): x` reports one scope fault."""
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): x")
        self.assertEqual(
            live_scope_faults(self, self.repo, self.owners),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_matching_single_and_multi_scope_commits_pass(self) -> None:
        """`chore(lanes): x` and `chore(lint,lanes): x` each authorize `.config/lane-brief.yaml`."""
        # bound: two valid scoped commit subjects.
        for subject in ("chore(lanes): x", "chore(lint,lanes): x"):
            with self.subTest(subject=subject):
                self.git("checkout", "-q", "--detach", "origin/main")
                self.write_repo_file(".config/lane-brief.yaml", f"# {subject}\n")
                self.git("add", "--", ".config/lane-brief.yaml")
                self.git("commit", "-qm", subject)
                self.assertEqual(live_scope_faults(self, self.repo, self.owners), [])

    def test_unscoped_commit_on_owned_file_faults(self) -> None:
        """An unscoped `chore: x` commit grants nothing and faults with `scopes seen none`."""
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "chore: x")
        self.assertEqual(
            live_scope_faults(self, self.repo, self.owners),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen none"],
        )

    def test_renamed_owned_file_faults_naming_old_path(self) -> None:
        """Renaming `.config/lane-brief.yaml` away under `test(lint)` faults on the old path."""
        self.git("mv", ".config/lane-brief.yaml", ".config/moved-lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): move lane brief")
        self.assertEqual(
            live_scope_faults(self, self.repo, self.owners),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_merge_commit_subject_grants_no_scope(self) -> None:
        """A `chore(lanes): sync` merge commit does not authorize a `test(lint)` owned-file edit."""
        self.git("checkout", "-qb", "side", "origin/main")
        self.write_repo_file("notes.txt", "side change\n")
        self.git("add", "--", "notes.txt")
        self.git("commit", "-qm", "docs: side note")
        self.git("checkout", "-qb", "work", "origin/main")
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "test(lint): edit brief")
        self.git("merge", "--no-ff", "-qm", "chore(lanes): sync", "side")
        self.assertEqual(
            live_scope_faults(self, self.repo, self.owners),
            [".config/lane-brief.yaml: owner scopes lanes; scopes seen lint"],
        )

    def test_reverted_owned_change_produces_no_fault_in_net_diff(self) -> None:
        """A later commit restoring the owned file leaves zero net diff on it and zero faults."""
        original = (self.repo / ".config" / "lane-brief.yaml").read_text(encoding="utf-8")
        self.write_repo_file(".config/lane-brief.yaml", "required_by_stage: {}\n")
        self.write_repo_file("notes.txt", "kept change\n")
        self.git("add", "--", ".config/lane-brief.yaml", "notes.txt")
        self.git("commit", "-qm", "test(lint): touch brief and notes")
        self.write_repo_file(".config/lane-brief.yaml", original)
        self.git("add", "--", ".config/lane-brief.yaml")
        self.git("commit", "-qm", "chore(lint): leave the lane brief guard to its own PR")
        self.assertEqual(live_scope_faults(self, self.repo, self.owners), [])


if __name__ == "__main__":
    unittest.main()

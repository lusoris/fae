# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay tests for `.config/lane-brief.yaml` and its isolated-mode `unittest` claim.

Replays the launcher's brief-stage contract in both pass and refuse directions across
checked-in Markdown fixtures under `tests/fixtures/lane_brief/`, verifies the schema of
`.config/lane-brief.yaml`, replays the `python3 -I` module-vs-discover behavior via
`subprocess.run`, and optionally runs the external launcher checker when
`FAE_LANE_BRIEF_CHECKER` points to an existing script.
"""

from __future__ import annotations

import itertools
import os
import pathlib
import re
import subprocess
import sys
import unittest
from collections.abc import Callable, Mapping, Sequence
from unittest import mock

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

ROOT = pathlib.Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / ".config" / "lane-brief.yaml"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "lane_brief"

CHECKER_ENV = "FAE_LANE_BRIEF_CHECKER"
CHECKER_SKIP_REASON = "launcher checker not configured: set FAE_LANE_BRIEF_CHECKER"
DISCOVER_SNIPPET = "-m unittest discover -s tests"
NEAR_MISS_SNIPPET = "-m unittest discover -s test"
DOUBLE_SPACE_SNIPPET = "-m unittest  discover -s tests"

STAGE_SCAN_LINES = 20
SUBPROCESS_TIMEOUT_S = 60
MAX_POLICY_BYTES = 65_536
MAX_BRIEF_BYTES = 1_048_576
MAX_BRIEF_LINES = 10_000
MAX_STAGE_ENTRIES = 64
MAX_FIXTURES = 64
STAGE_LINE_RE = re.compile(r"^task:\s*([A-Za-z0-9_-]+)")

MISSING_YAML = (
    "PyYAML is required to run the lane brief policy tests; install it in an active virtual environment with "
    "`python3 -m pip install --require-hashes -r requirements-test.txt` or from a distribution package"
)

FIXTURE_CASES: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("fix-discover.md", 0, ()),
    ("fix-module-only.md", 1, (DISCOVER_SNIPPET,)),
    ("impl-discover.md", 0, ()),
    ("impl-module-only.md", 1, (DISCOVER_SNIPPET,)),
    ("review-no-command.md", 0, ()),
    ("fix-discover-late.md", 0, ()),
    ("fix-near-miss.md", 1, (DISCOVER_SNIPPET,)),
    ("fix-task-line-21.md", 2, ()),
)


def _read_bounded_text(path: pathlib.Path, max_bytes: int) -> str:
    """Read UTF-8 text from `path`, refusing inputs larger than `max_bytes`."""
    with path.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"{path}: size exceeds {max_bytes} bytes")
    return raw.decode("utf-8")


def load_policy(path: pathlib.Path = POLICY_PATH) -> dict[str, object]:
    """Load `path` via `yaml.safe_load`, failing with `AssertionError` if PyYAML is absent or root is not a dict."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    loaded = yaml.safe_load(_read_bounded_text(path, MAX_POLICY_BYTES))
    if not isinstance(loaded, dict):
        raise AssertionError(f"{path}: expected YAML mapping at root, got {type(loaded).__name__}")
    return loaded


def _stage_requirements(stages: Mapping[str, object], stage: str) -> Sequence[str]:
    """Return validated required substrings for `stage`, or `()` when `stage` has no entry."""
    required = stages.get(stage, ())
    if not isinstance(required, (list, tuple)):
        raise ValueError(f"required_by_stage[{stage!r}] must be a list or tuple")
    if len(required) > MAX_STAGE_ENTRIES:
        raise ValueError(f"required_by_stage[{stage!r}] exceeds {MAX_STAGE_ENTRIES} entries")
    for item in required:
        if not isinstance(item, str):
            raise ValueError(f"required_by_stage[{stage!r}] entry must be str, got {type(item).__name__}")
    return required


def policy_verdict(policy: Mapping[str, object], brief_text: str) -> tuple[int, list[str]]:
    """Mirror the launcher brief-stage checker contract stated in `.config/lane-brief.yaml`
    (`agy-run.sh --check-brief` via `praetor tools/lanes/brief_stage.py`).

    Resolves the brief's stage from the first `task:` line among the first 20 lines of
    `brief_text` (`^task:\\s*([A-Za-z0-9_-]+)` on the stripped line), returning `(0, [])`
    when satisfied or when `required_by_stage` is undeclared, `(1, missing)` with missing
    substrings in config order when the whole `brief_text` lacks any required string, and
    `(2, [])` when no `task:` line resolves in the first 20 lines while `required_by_stage`
    is declared.
    """
    if len(brief_text) > MAX_BRIEF_BYTES:
        raise ValueError(f"brief exceeds {MAX_BRIEF_BYTES} bytes")
    stages = policy.get("required_by_stage")
    if stages is None:
        return 0, []
    if not isinstance(stages, Mapping):
        raise ValueError(f"required_by_stage must be a mapping, got {type(stages).__name__}")
    if not stages:
        return 0, []
    lines = brief_text.splitlines()
    if len(lines) > MAX_BRIEF_LINES:
        raise ValueError(f"brief line count {len(lines)} exceeds {MAX_BRIEF_LINES}")
    stage: str | None = None
    for line in lines[:STAGE_SCAN_LINES]:
        match = STAGE_LINE_RE.match(line.strip())
        if match is not None:
            stage = match.group(1)
            break
    if stage is None:
        return 2, []
    missing = [item for item in _stage_requirements(stages, stage) if item not in brief_text]
    return (1, missing) if missing else (0, [])


def _stage_list_fault(stage: str, entries: object) -> str | None:
    """Return one schema fault for `required_by_stage[stage]`, or `None` when valid."""
    if not isinstance(entries, list) or not entries or len(entries) > MAX_STAGE_ENTRIES:
        return f"required_by_stage.{stage} must be a non-empty bounded list"
    if not all(isinstance(item, str) and bool(item) for item in entries):
        return f"required_by_stage.{stage} entries must be non-empty strings"
    if DISCOVER_SNIPPET not in entries:
        return f"required_by_stage.{stage} must hold {DISCOVER_SNIPPET!r}, got {entries!r}"
    return None


def policy_shape_faults(policy: object) -> list[str]:
    """Return schema faults when `policy` deviates from `.config/lane-brief.yaml` expectations."""
    if not isinstance(policy, dict):
        return [f"policy root must be a dict, got {type(policy).__name__}"]
    if set(policy.keys()) != {"required_by_stage"}:
        found_top = sorted(str(key) for key in itertools.islice(policy, MAX_STAGE_ENTRIES))
        return [f"top-level keys must be {{'required_by_stage'}}, got {found_top!r}"]
    stages = policy["required_by_stage"]
    if not isinstance(stages, dict):
        return [f"required_by_stage must be a dict, got {type(stages).__name__}"]
    if set(stages.keys()) != {"impl", "fix"}:
        found_stages = sorted(str(key) for key in itertools.islice(stages, MAX_STAGE_ENTRIES))
        return [f"required_by_stage keys must be {{'fix', 'impl'}}, got {found_stages!r}"]
    faults: list[str] = []
    for stage in ("impl", "fix"):
        fault = _stage_list_fault(stage, stages[stage])
        if fault is not None:
            faults.append(fault)
    return faults


def _missing_yaml_outcome(call: Callable[[], object]) -> str:
    """Return the `AssertionError` text raised by `call`; distinguish skips or normal returns."""
    try:
        call()
    except unittest.SkipTest as exc:
        return f"skipped: {exc}"
    except AssertionError as exc:
        return str(exc)
    return "returned without an error"


class LaneBriefPolicyTest(unittest.TestCase):
    """Replay checks for `.config/lane-brief.yaml`, checked-in brief fixtures, and `-I` discovery."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail with `AssertionError(MISSING_YAML)` rather than skipping when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_policy_shape(self) -> None:
        """Positive replay of `.config/lane-brief.yaml` schema: exact root key, stages, and discover string."""
        policy = load_policy()
        self.assertEqual(policy_shape_faults(policy), [])
        self.assertEqual(
            policy.get("required_by_stage"),
            {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]},
        )

    def test_policy_shape_and_loader_refuse_planted_defects(self) -> None:
        """Negative replay of schema and PyYAML checks: refuses mutated policy shapes and missing PyYAML."""
        planted_bad_policies: tuple[object, ...] = (
            None,
            {"required_by_stages": {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}},
            {"required_by_stage": {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}, "extra": 1},
            {"required_by_stage": {"impl": [DISCOVER_SNIPPET]}},
            {"required_by_stage": {"impl": ["-m unittest tests."], "fix": ["-m unittest tests."]}},
            {"required_by_stage": {"impl": DISCOVER_SNIPPET, "fix": [DISCOVER_SNIPPET]}},
        )
        for index, candidate in enumerate(planted_bad_policies):
            with self.subTest(index=index):
                self.assertTrue(policy_shape_faults(candidate))
        self.assertIn("requirements-test.txt", MISSING_YAML)
        with mock.patch.object(sys.modules[__name__], "yaml", None):
            self.assertEqual(_missing_yaml_outcome(LaneBriefPolicyTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(load_policy), MISSING_YAML)

    def test_fixture_briefs_match_policy_verdict(self) -> None:
        """Positive, negative, and boundary replay of `tests/fixtures/lane_brief/` briefs via `policy_verdict`."""
        policy = load_policy()
        bounded_paths = list(itertools.islice(FIXTURES_DIR.glob("*.md"), MAX_FIXTURES + 1))
        self.assertLessEqual(len(bounded_paths), MAX_FIXTURES)
        on_disk = sorted(path.name for path in bounded_paths)
        self.assertEqual(on_disk, sorted(name for name, _, _ in FIXTURE_CASES))
        for name, expected_rc, expected_missing in FIXTURE_CASES:
            with self.subTest(fixture=name):
                brief_text = _read_bounded_text(FIXTURES_DIR / name, MAX_BRIEF_BYTES)
                rc, missing = policy_verdict(policy, brief_text)
                self.assertEqual((rc, missing), (expected_rc, list(expected_missing)))

    def test_boundary_fixtures_and_verdict_edge_cases(self) -> None:
        """Boundary replay of the 20-line stage window, whole-brief search, near misses, and missing-item order."""
        late_lines = _read_bounded_text(FIXTURES_DIR / "fix-discover-late.md", MAX_BRIEF_BYTES).splitlines()
        self.assertNotIn(DISCOVER_SNIPPET, "\n".join(late_lines[:STAGE_SCAN_LINES]))
        self.assertIn(DISCOVER_SNIPPET, "\n".join(late_lines[STAGE_SCAN_LINES:]))

        near_miss = _read_bounded_text(FIXTURES_DIR / "fix-near-miss.md", MAX_BRIEF_BYTES)
        self.assertIn(NEAR_MISS_SNIPPET, near_miss)
        self.assertIn(DOUBLE_SPACE_SNIPPET, near_miss)
        self.assertNotIn(DISCOVER_SNIPPET, near_miss)

        line_21 = _read_bounded_text(FIXTURES_DIR / "fix-task-line-21.md", MAX_BRIEF_BYTES).splitlines()
        self.assertGreaterEqual(len(line_21), STAGE_SCAN_LINES + 1)
        self.assertTrue(all(STAGE_LINE_RE.match(line.strip()) is None for line in line_21[:STAGE_SCAN_LINES]))
        self.assertEqual(line_21[STAGE_SCAN_LINES].strip(), "task: fix")
        tail_lines = line_21[STAGE_SCAN_LINES + 1 : MAX_BRIEF_LINES]
        self.assertTrue(all(STAGE_LINE_RE.match(line.strip()) is None for line in tail_lines))
        policy = load_policy()
        self.assertEqual(policy_verdict(policy, "\n".join(line_21[1:]) + "\n"), (0, []))
        ordered_policy = {"required_by_stage": {"fix": ["first-token", "second-token", "third-token"]}}
        self.assertEqual(
            policy_verdict(ordered_policy, "  task: fix  \nsecond-token\n"),
            (1, ["first-token", "third-token"]),
        )
        self.assertEqual(policy_verdict({}, "no task header anywhere\n"), (0, []))

    def test_isolated_mode_module_vs_discover_claim(self) -> None:
        """Negative and positive subprocess replay of `python3 -I` module failure vs `discover -s tests`."""
        module_run = subprocess.run(
            [sys.executable, "-I", "-m", "unittest", "tests.tool_loader"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        self.assertNotEqual(module_run.returncode, 0, module_run.stderr)
        self.assertIn("No module named 'tests'", module_run.stderr)

        discover_run = subprocess.run(
            [sys.executable, "-I", "-m", "unittest", "discover", "-s", "tests", "-p", "tool_loader.py"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        self.assertIn(discover_run.returncode, (0, 5), discover_run.stderr)
        self.assertNotIn("No module named 'tests'", discover_run.stderr)

    def test_optional_launcher_checker_matches_fixture_table(self) -> None:
        """Positive, negative, and boundary replay of fixtures via `FAE_LANE_BRIEF_CHECKER` when configured."""
        checker_raw = os.environ.get(CHECKER_ENV, "")
        checker_path = pathlib.Path(os.path.abspath(checker_raw)) if checker_raw else None
        if checker_path is None or not checker_path.is_file():
            self.skipTest(CHECKER_SKIP_REASON)
        for name, expected_rc, _ in FIXTURE_CASES:
            with self.subTest(fixture=name):
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        str(checker_path),
                        "required",
                        str(FIXTURES_DIR / name),
                        str(ROOT),
                    ],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=SUBPROCESS_TIMEOUT_S,
                    check=False,
                )
                self.assertEqual(
                    completed.returncode,
                    expected_rc,
                    f"{name}: rc={completed.returncode} stdout={completed.stdout!r} stderr={completed.stderr!r}",
                )


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay tests for `.config/lane-brief.yaml` and its isolated-mode `unittest` claim.

Replays the launcher's brief-stage contract in both pass and refuse directions across
checked-in Markdown fixtures under `tests/fixtures/lane_brief/`, verifies the schema of
`.config/lane-brief.yaml`, replays the `python3 -I` module-vs-discover behavior via
`subprocess.run`, and optionally runs the external launcher checker when
`FAE_LANE_BRIEF_CHECKER` is set.
"""

from __future__ import annotations

import importlib.util
import itertools
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator, Mapping, Sequence
from types import MappingProxyType
from unittest import mock

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

ROOT = pathlib.Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / ".config" / "lane-brief.yaml"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "lane_brief"
MODULE_FORM_PATH = pathlib.PurePosixPath("tests/tool_loader.py")


def _dotted_module_name(path: pathlib.PurePosixPath) -> str:
    """Convert a repository-relative Python file path to its dotted module name."""
    return ".".join(path.with_suffix("").parts)


MODULE_FORM_NAME = _dotted_module_name(MODULE_FORM_PATH)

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
# Top-level keys of `.config/lane-brief.yaml`: `required_by_stage` is required, and the
# launcher (praetor tools/lanes/brief_stage.py, `LANE_BRIEF_KEYS` and
# `credential_stub_modules`) also reads the optional `credential_stub_tests`. The
# launcher's other keys are refused here until fae uses one. This test checks the list
# shape only; the launcher validates each entry's module or path syntax.
REQUIRED_TOP_KEYS = frozenset({"required_by_stage"})
OPTIONAL_TOP_KEYS = frozenset({"credential_stub_tests"})
MAX_STUB_ENTRIES = 32
MAX_STUB_CHARS = 200
STAGE_LINE_RE = re.compile(r"^task:\s*([A-Za-z0-9_-]+)")
# Python 3.15 appends a hint to this message when `-S` disables site initialization.
SITE_DISABLED_HINT = (
    ". Site initialization is disabled, did you forget to add the site-packages directory to sys.path "
    "or to enable your virtual environment?"
)
MODULE_IMPORT_ERROR_RE = re.compile(
    rf"^ModuleNotFoundError: No module named '(?:{re.escape(MODULE_FORM_NAME.partition('.')[0])}"
    rf"|{re.escape(MODULE_FORM_NAME)})'(?:{re.escape(SITE_DISABLED_HINT)})?(?:\n(?s:.*))?\Z",
    re.MULTILINE,
)

MISSING_YAML = (
    "PyYAML is required to run the lane brief policy tests; install it in an active virtual environment with "
    "`python3 -m pip install --require-hashes -r requirements-test.txt` or from a distribution package"
)

HYPHENATED_STAGE_FIXTURE = "fix-fast-no-command.md"
FIXTURE_CASES: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("fix-discover.md", 0, ()),
    ("fix-module-only.md", 1, (DISCOVER_SNIPPET,)),
    ("impl-discover.md", 0, ()),
    ("impl-module-only.md", 1, (DISCOVER_SNIPPET,)),
    ("review-no-command.md", 0, ()),
    ("fix-discover-late.md", 0, ()),
    ("fix-near-miss.md", 1, (DISCOVER_SNIPPET,)),
    ("fix-task-line-20.md", 0, ()),
    ("fix-task-line-21.md", 2, ()),
    ("fix-competing-task.md", 1, (DISCOVER_SNIPPET,)),
    ("review-competing-task.md", 0, ()),
)


def bounded_fixture_paths(directory: pathlib.Path, cap: int) -> list[pathlib.Path]:
    """List Markdown fixture paths, raising AssertionError if the cap is exceeded."""
    paths = list(itertools.islice(directory.glob("*.md"), cap + 1))
    if len(paths) > cap:
        raise AssertionError(f"{directory}: expected at most {cap} Markdown fixtures")
    return paths


def _read_bounded_text(path: pathlib.Path, max_bytes: int) -> str:
    """Read UTF-8 text from `path`, refusing inputs larger than `max_bytes`."""
    with path.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"{path}: size exceeds {max_bytes} bytes")
    return raw.decode("utf-8")


def _checked_module_name(path: pathlib.PurePosixPath) -> str:
    """Derive the dotted module name after checking that the repository path names a file."""
    if not (ROOT / path).is_file():
        raise AssertionError(f"{path}: expected a repository module file")
    return _dotted_module_name(path)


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
    when satisfied or when `required_by_stage` is undeclared or an empty mapping.
    Returns `(1, missing)` with missing substrings in config order when the whole
    `brief_text` lacks any required string, and `(2, [])` when no `task:` line resolves
    in the first 20 lines and `required_by_stage` is a nonempty mapping.

    A `task:` label without a `required_by_stage` entry is unconfigured locally, while
    the launcher refuses labels outside its stage table with rc 2 and its router labels
    live outside this repository.
    """
    if len(brief_text.encode("utf-8")) > MAX_BRIEF_BYTES:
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


def _stub_list_fault(entries: object) -> str | None:
    """Return one schema fault for the optional `credential_stub_tests` list, or `None` when valid."""
    if not isinstance(entries, list) or len(entries) > MAX_STUB_ENTRIES:
        return f"credential_stub_tests must be a list of at most {MAX_STUB_ENTRIES} entries"
    if not all(isinstance(item, str) and 0 < len(item) <= MAX_STUB_CHARS for item in entries):
        return f"credential_stub_tests entries must be non-empty strings up to {MAX_STUB_CHARS} characters"
    return None


def policy_shape_faults(policy: object) -> list[str]:
    """Return policy schema faults with bounded key inspection and capped diagnostics."""
    if not isinstance(policy, dict):
        return [f"policy root must be a dict, got {type(policy).__name__}"]
    allowed_top = REQUIRED_TOP_KEYS | OPTIONAL_TOP_KEYS
    if len(policy) > len(allowed_top) + MAX_STAGE_ENTRIES or not (
        REQUIRED_TOP_KEYS <= set(policy.keys()) <= allowed_top
    ):
        found_top = sorted(str(key) for key in itertools.islice(policy, MAX_STAGE_ENTRIES))
        return [f"top-level keys must be {{'required_by_stage'}} and optionally "
                f"{{'credential_stub_tests'}}, got {found_top!r}"]
    if "credential_stub_tests" in policy:
        stub_fault = _stub_list_fault(policy["credential_stub_tests"])
        if stub_fault is not None:
            return [stub_fault]
    stages = policy["required_by_stage"]
    if not isinstance(stages, dict):
        return [f"required_by_stage must be a dict, got {type(stages).__name__}"]
    stage_keys = {"impl", "fix"}
    if len(stages) > len(stage_keys) + MAX_STAGE_ENTRIES or set(stages.keys()) != stage_keys:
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


def resolve_checker(raw: str | None) -> pathlib.Path | None:
    """Return the configured script path, or None when the variable is unset."""
    if raw is None:
        return None
    path = pathlib.Path(raw).absolute()
    if not raw or not path.is_file():
        raise AssertionError(f"{CHECKER_ENV}={raw!r} must name a regular file")
    return path


def configured_checker(environ: Mapping[str, str]) -> pathlib.Path | None:
    """Resolve the checker from the environment, treating an empty value as invalid."""
    return resolve_checker(environ.get(CHECKER_ENV))


def _run_checker(checker: pathlib.Path, brief: pathlib.Path) -> subprocess.CompletedProcess[bytes]:
    """Run the checker with binary output so its diagnostics can contain arbitrary bytes."""
    return subprocess.run(
        [sys.executable, "-I", "-B", str(checker), "required", str(brief), str(ROOT)],
        cwd=ROOT,
        capture_output=True,
        timeout=SUBPROCESS_TIMEOUT_S,
        check=False,
    )


def launcher_replay_faults(checker: pathlib.Path) -> list[str]:
    """Return one diagnostic per fixture with a mismatched status or output."""
    faults: list[str] = []
    for name, expected_rc, missing in FIXTURE_CASES:
        completed = _run_checker(checker, FIXTURES_DIR / name)
        stdout_matches = not completed.stdout
        if expected_rc == 1:
            expected_stdout = "".join(item + "\n" for item in missing).encode()
            stdout_matches = completed.stdout == expected_stdout
        elif expected_rc == 2:
            stdout_matches = completed.stdout.startswith(b"refusing: ") and len(completed.stdout.splitlines()) == 1
        if completed.returncode != expected_rc or not stdout_matches or completed.stderr:
            faults.append(
                f"{name}: rc={completed.returncode!r} stdout={completed.stdout!r} stderr={completed.stderr!r}"
            )
    return faults


class LaneBriefPolicyTest(unittest.TestCase):
    """Replay checks for `.config/lane-brief.yaml`, checked-in brief fixtures, and `-I` discovery."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail with `AssertionError(MISSING_YAML)` rather than skipping when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_root_resolves_symlinked_test_module(self) -> None:
        """Find the repository when discovery imports a symlink outside it."""
        with tempfile.TemporaryDirectory() as directory:
            link = pathlib.Path(directory) / "tests" / pathlib.Path(__file__).name
            link.parent.mkdir()
            link.symlink_to(pathlib.Path(__file__).resolve())
            name = f"_lane_brief_symlink_{link.parent.parent.name}"
            spec = importlib.util.spec_from_file_location(name, link)
            if spec is None or spec.loader is None:
                raise RuntimeError(f"module loader unavailable for {link}")
            linked_module = importlib.util.module_from_spec(spec)
            sys.modules[name] = linked_module
            try:
                spec.loader.exec_module(linked_module)
                self.assertEqual(linked_module.ROOT, ROOT)
            finally:
                del sys.modules[name]

    def test_policy_shape(self) -> None:
        """Positive replay of `.config/lane-brief.yaml` schema: exact root key, stages, and discover string."""
        policy = load_policy()
        self.assertEqual(policy_shape_faults(policy), [])
        self.assertEqual(
            policy.get("required_by_stage"),
            {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]},
        )

    def test_policy_size_cap_is_65536_bytes(self) -> None:
        """Load a 65,536-byte policy and read one extra byte to detect overflow."""
        policy = (
            "required_by_stage:\n"
            f"  impl: ['{DISCOVER_SNIPPET}']\n"
            f"  fix: ['{DISCOVER_SNIPPET}']\n"
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            path.write_bytes(policy)
            expected = load_policy(path)
            self.assertEqual(policy_shape_faults(expected), [])

            path.write_bytes(policy + b"#" * (65_536 - len(policy)))
            self.assertEqual(path.stat().st_size, 65_536)
            self.assertEqual(load_policy(path), expected)

            with path.open("ab") as handle:
                handle.write(b"#")
            self.assertEqual(path.stat().st_size, 65_537)
            with self.assertRaises(ValueError) as raised:
                load_policy(path)
            self.assertEqual(str(raised.exception), f"{path}: size exceeds 65536 bytes")
            with mock.patch.object(pathlib.Path, "open", mock.mock_open(read_data=policy)) as opened:
                self.assertEqual(load_policy(path), expected)
            opened.return_value.read.assert_called_once_with(65_537)

    def test_policy_size_cap_counts_utf8_bytes(self) -> None:
        """Count the cap in UTF-8 bytes: a two-byte comment at 65,536 bytes loads, one more byte is refused."""
        policy = (
            "required_by_stage:\n"
            f"  impl: ['{DISCOVER_SNIPPET}']\n"
            f"  fix: ['{DISCOVER_SNIPPET}']\n"
        ).encode("utf-8")
        pad = 65_536 - len(policy) - 1
        comment = ("#" + "\u00e9" * (pad // 2) + "#" * (pad % 2)).encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            path.write_bytes(policy)
            expected = load_policy(path)

            path.write_bytes(policy + comment)
            self.assertEqual(path.stat().st_size, 65_536)
            self.assertLess(len(path.read_bytes().decode("utf-8")), 40_000)
            self.assertEqual(load_policy(path), expected)

            with path.open("ab") as handle:
                handle.write(b"#")
            self.assertEqual(path.stat().st_size, 65_537)
            self.assertLess(len(path.read_bytes().decode("utf-8")), 40_000)
            with self.assertRaises(ValueError) as raised:
                load_policy(path)
            self.assertEqual(str(raised.exception), f"{path}: size exceeds 65536 bytes")

    def test_policy_shape_and_loader_refuse_planted_defects(self) -> None:
        """Refuse malformed schema values and YAML roots, and distinguish missing-PyYAML outcomes."""
        stages = {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}
        planted_bad_policies: tuple[object, ...] = (
            None,
            {"required_by_stages": {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}},
            {"required_by_stage": stages, "extra": 1},
            {"required_by_stage": {"impl": [DISCOVER_SNIPPET]}},
            {"required_by_stage": {"impl": ["-m unittest tests."], "fix": ["-m unittest tests."]}},
            {"required_by_stage": {"impl": DISCOVER_SNIPPET, "fix": [DISCOVER_SNIPPET]}},
            {"credential_stub_tests": []},
            {"required_by_stage": stages, "hot_paths": []},
            {"required_by_stage": stages, "credential_stub_tests": None},
            {"required_by_stage": stages, "credential_stub_tests": "tests/test_x.py"},
            {"required_by_stage": stages, "credential_stub_tests": ["tests.test_x"] * 33},
            {"required_by_stage": stages, "credential_stub_tests": [""]},
            {"required_by_stage": stages, "credential_stub_tests": ["x" * 201]},
            {"required_by_stage": stages, "credential_stub_tests": [1]},
        )
        for index, candidate in enumerate(planted_bad_policies):
            with self.subTest(index=index):
                self.assertTrue(policy_shape_faults(candidate))
        for invalid_entry in (1, ""):
            with self.subTest(invalid_entry=invalid_entry):
                candidate = {"required_by_stage": {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET, invalid_entry]}}
                self.assertEqual(
                    policy_shape_faults(candidate),
                    ["required_by_stage.fix entries must be non-empty strings"],
                )
        self.assertIn("requirements-test.txt", MISSING_YAML)
        with mock.patch.object(sys.modules[__name__], "yaml", None):
            self.assertEqual(_missing_yaml_outcome(LaneBriefPolicyTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(load_policy), MISSING_YAML)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            for document in ("[]\n", "[1]\n"):
                with self.subTest(document=document):
                    path.write_text(document, encoding="utf-8")
                    with self.assertRaises(AssertionError) as raised:
                        load_policy(path)
                    self.assertEqual(str(raised.exception), f"{path}: expected YAML mapping at root, got list")
        skipped = mock.Mock(side_effect=unittest.SkipTest("planted missing-YAML skip"))
        try:
            skip_outcome = _missing_yaml_outcome(skipped)
        except unittest.SkipTest as exc:
            self.fail(f"missing-YAML helper propagated SkipTest: {exc}")
        self.assertEqual(skip_outcome, "skipped: planted missing-YAML skip")
        self.assertEqual(_missing_yaml_outcome(dict), "returned without an error")

    def test_policy_shape_faults_preserve_types_and_order(self) -> None:
        """Check types, exact schema keys and snippets, and fault order."""
        stages = {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}
        trailing_snippet = [DISCOVER_SNIPPET + "x"]
        for case, policy, expected in (
            (
                "root mapping proxy",
                MappingProxyType({"required_by_stage": stages}),
                ["policy root must be a dict, got mappingproxy"],
            ),
            (
                "stages mapping proxy",
                {"required_by_stage": MappingProxyType(stages)},
                ["required_by_stage must be a dict, got mappingproxy"],
            ),
            (
                "tuple and empty stage lists",
                {"required_by_stage": {"fix": [], "impl": (DISCOVER_SNIPPET,)}},
                [
                    "required_by_stage.impl must be a non-empty bounded list",
                    "required_by_stage.fix must be a non-empty bounded list",
                ],
            ),
            (
                "discover prefix only",
                {"required_by_stage": dict(stages, fix=trailing_snippet)},
                [f"required_by_stage.fix must hold {DISCOVER_SNIPPET!r}, got {trailing_snippet!r}"],
            ),
            (
                "uppercase discover snippet",
                {"required_by_stage": dict(stages, fix=[DISCOVER_SNIPPET.upper()])},
                [f"required_by_stage.fix must hold {DISCOVER_SNIPPET!r}, got {[DISCOVER_SNIPPET.upper()]!r}"],
            ),
            (
                "uppercase stage",
                {"required_by_stage": {"impl": [DISCOVER_SNIPPET], "FIX": [DISCOVER_SNIPPET]}},
                ["required_by_stage keys must be {'fix', 'impl'}, got ['FIX', 'impl']"],
            ),
            (
                "extra case variant of the root key",
                {"required_by_stage": stages, "REQUIRED_BY_STAGE": stages},
                ["top-level keys must be {'required_by_stage'} and optionally {'credential_stub_tests'}, "
                 "got ['REQUIRED_BY_STAGE', 'required_by_stage']"],
            ),
            (
                "tuple stub list",
                {"required_by_stage": stages, "credential_stub_tests": ("tests.test_x",)},
                ["credential_stub_tests must be a list of at most 32 entries"],
            ),
        ):
            with self.subTest(case=case):
                self.assertEqual(policy_shape_faults(policy), expected)

    def test_policy_shape_accepts_optional_credential_stub_tests(self) -> None:
        """Positive and boundary replay: the launcher's optional `credential_stub_tests` list passes the shape check."""
        stages = {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}
        accepted: tuple[list[str], ...] = (
            [],
            ["é"],
            ["tests/test_x.py"],
            ["tests.test_x"],
            ["tests.test_x"] * 32,
            ["x" * 200],
            ["é" * 200],
        )
        for index, stubs in enumerate(accepted):
            with self.subTest(index=index):
                self.assertEqual(policy_shape_faults({"required_by_stage": stages, "credential_stub_tests": stubs}), [])
        self.assertEqual(
            policy_shape_faults({"required_by_stage": stages, "credential_stub_tests": ["é" * 201]}),
            ["credential_stub_tests entries must be non-empty strings up to 200 characters"],
        )

    def test_shape_caps_key_inspection_for_oversized_mappings(self) -> None:
        """Bound schema key inspection and use only the first 64 diagnostic keys."""
        key_reads: list[int] = []

        class ObservedKeyDict(dict):
            """Record schema key reads and bound the separate diagnostic iterator."""

            def __iter__(self) -> Iterator[int | str]:
                """Yield diagnostic keys in insertion order up to the cap."""
                yield from itertools.islice(super().__iter__(), 64)
                if len(self) > 64:
                    raise AssertionError("diagnostic iterator exceeded the cap")

            def keys(self) -> Iterator[int | str]:
                """Expose all schema keys as an iterable within the inspection limit."""
                key_reads.append(len(self))
                if len(self) > 66:
                    raise AssertionError("oversized mapping key read")
                return iter(super().keys())

        stages = ObservedKeyDict(impl=[DISCOVER_SNIPPET], fix=[DISCOVER_SNIPPET])
        self.assertEqual(policy_shape_faults(ObservedKeyDict(required_by_stage=stages)), [])

        sample = sorted(str(key) for key in range(64))
        for size, expected_reads in ((66, [66]), (67, []), (10_000, [])):
            oversized = ObservedKeyDict.fromkeys(range(size))
            for position, candidate, expected in (
                (
                    "top",
                    oversized,
                    f"top-level keys must be {{'required_by_stage'}} and optionally "
                    f"{{'credential_stub_tests'}}, got {sample!r}",
                ),
                (
                    "stage",
                    {"required_by_stage": oversized},
                    f"required_by_stage keys must be {{'fix', 'impl'}}, got {sample!r}",
                ),
            ):
                with self.subTest(position=position, size=size):
                    key_reads.clear()
                    self.assertEqual(policy_shape_faults(candidate), [expected])
                    self.assertEqual(key_reads, expected_reads)

    def test_fixture_briefs_match_policy_verdict(self) -> None:
        """Positive, negative, and boundary replay of `tests/fixtures/lane_brief/` briefs via `policy_verdict`."""
        policy = load_policy()
        bounded_paths = bounded_fixture_paths(FIXTURES_DIR, MAX_FIXTURES)
        self.assertLessEqual(len(bounded_paths), MAX_FIXTURES)
        on_disk = sorted(path.name for path in bounded_paths)
        shared_names = [name for name, _, _ in FIXTURE_CASES]
        self.assertEqual(on_disk, sorted([*shared_names, HYPHENATED_STAGE_FIXTURE]))
        for name, expected_rc, expected_missing in FIXTURE_CASES:
            with self.subTest(fixture=name):
                brief_text = _read_bounded_text(FIXTURES_DIR / name, MAX_BRIEF_BYTES)
                rc, missing = policy_verdict(policy, brief_text)
                self.assertEqual((rc, missing), (expected_rc, list(expected_missing)))

    def test_local_reader_preserves_hyphenated_stage(self) -> None:
        """Replay the hyphenated label locally because the launcher refuses it as unknown."""
        brief_text = _read_bounded_text(FIXTURES_DIR / HYPHENATED_STAGE_FIXTURE, MAX_BRIEF_BYTES)
        lines = brief_text.splitlines()[:STAGE_SCAN_LINES]
        task_line = next((line for line in lines if line.lstrip().startswith("task:")), "")
        match = STAGE_LINE_RE.match(task_line.strip())
        with self.subTest(check="stage reader"):
            self.assertEqual(match.group(1) if match is not None else None, "fix-fast")
        with self.subTest(check="repository policy"):
            self.assertEqual(policy_verdict(load_policy(), brief_text), (0, []))
        with self.subTest(check="fix-only policy"):
            policy = {"required_by_stage": {"fix": [DISCOVER_SNIPPET]}}
            self.assertEqual(policy_verdict(policy, brief_text), (0, []))
        with self.subTest(check="fix-fast policy"):
            policy = {"required_by_stage": {"fix-fast": [DISCOVER_SNIPPET]}}
            self.assertEqual(policy_verdict(policy, brief_text), (1, [DISCOVER_SNIPPET]))

    def test_fixture_cap_is_64_paths(self) -> None:
        """Ignore non-Markdown files and stop enumeration when the 65th Markdown fixture is found."""
        with tempfile.TemporaryDirectory() as directory:
            folder = pathlib.Path(directory)
            for number in range(1, 65):
                (folder / f"fixture-{number}.md").touch()
            (folder / "notes.txt").touch()
            self.assertEqual(len(bounded_fixture_paths(folder, MAX_FIXTURES)), 64)

            (folder / "fixture-65.md").touch()
            expected_error = f"{folder}: expected at most 64 Markdown fixtures"
            with self.assertRaises(AssertionError) as raised:
                bounded_fixture_paths(folder, MAX_FIXTURES)
            self.assertEqual(str(raised.exception), expected_error)

            def fixture_paths() -> Iterator[pathlib.Path]:
                """Yield 65 fixture paths and fail on the next request."""
                for number in range(1, 66):
                    yield folder / f"fixture-{number}.md"
                raise AssertionError("enumerated past the cap")

            with self.assertRaises(AssertionError) as raised:
                with mock.patch.object(pathlib.Path, "glob", return_value=fixture_paths()):
                    bounded_fixture_paths(folder, MAX_FIXTURES)
            self.assertEqual(str(raised.exception), expected_error)

    def test_boundary_fixtures_and_verdict_edge_cases(self) -> None:
        """Replay the stage window, whole-brief search, near misses, missing-item order, and case sensitivity."""
        late_lines = _read_bounded_text(FIXTURES_DIR / "fix-discover-late.md", MAX_BRIEF_BYTES).splitlines()
        self.assertNotIn(DISCOVER_SNIPPET, "\n".join(late_lines[:STAGE_SCAN_LINES]))
        self.assertIn(DISCOVER_SNIPPET, "\n".join(late_lines[STAGE_SCAN_LINES:]))

        near_miss = _read_bounded_text(FIXTURES_DIR / "fix-near-miss.md", MAX_BRIEF_BYTES)
        self.assertIn(NEAR_MISS_SNIPPET, near_miss)
        self.assertIn(DOUBLE_SPACE_SNIPPET, near_miss)
        self.assertIn("-m unittest DISCOVER -s tests", near_miss)
        self.assertNotIn(DISCOVER_SNIPPET, near_miss)

        for line_number in (STAGE_SCAN_LINES, STAGE_SCAN_LINES + 1):
            with self.subTest(line_number=line_number):
                brief = _read_bounded_text(FIXTURES_DIR / f"fix-task-line-{line_number}.md", MAX_BRIEF_BYTES)
                self.assertIn(DISCOVER_SNIPPET, brief)
                task_lines = [
                    (number, line.strip())
                    for number, line in enumerate(brief.splitlines()[:MAX_BRIEF_LINES], start=1)
                    if STAGE_LINE_RE.match(line.strip())
                ]
                self.assertEqual(task_lines, [(line_number, "task: fix")])
        ordered_policy = {"required_by_stage": {"fix": ["third-token", "second-token", "first-token"]}}
        self.assertEqual(
            policy_verdict(ordered_policy, "  task: fix  \nsecond-token\n"),
            (1, ["third-token", "first-token"]),
        )
        self.assertEqual(policy_verdict({}, "no task header anywhere\n"), (0, []))
        self.assertEqual(policy_verdict({"required_by_stage": {}}, "no task header anywhere\n"), (0, []))
        self.assertEqual(policy_verdict(ordered_policy, "task: FIX\n"), (0, []))
        self.assertEqual(policy_verdict({"REQUIRED_BY_STAGE": {"fix": [DISCOVER_SNIPPET]}}, "task: fix\n"), (0, []))
        self.assertEqual(policy_verdict(ordered_policy, "task: !fix\n"), (2, []))

    def test_numbered_stage_keeps_digit_and_underscore(self) -> None:
        """Apply the configured requirement for a task label containing a digit and underscore."""
        policy = {"required_by_stage": {"fix_2": [DISCOVER_SNIPPET]}}
        self.assertEqual(policy_verdict(policy, "task: fix_2\n"), (1, [DISCOVER_SNIPPET]))

    def test_policy_verdict_rejects_malformed_requirements(self) -> None:
        """Report exact diagnostics for a non-mapping stage table, a non-sequence, or a non-string entry."""
        for stages, expected in (
            ([], "required_by_stage must be a mapping, got list"),
            ({"fix": DISCOVER_SNIPPET}, "required_by_stage['fix'] must be a list or tuple"),
            ({"fix": [1]}, "required_by_stage['fix'] entry must be str, got int"),
        ):
            with self.subTest(stages=stages):
                with self.assertRaises(ValueError) as raised:
                    policy_verdict({"required_by_stage": stages}, "task: fix\n")
                self.assertEqual(str(raised.exception), expected)

    def test_stage_entry_cap_is_64_entries(self) -> None:
        """Boundary replay of the stage list cap with literal counts: 64 entries pass, 65 are refused."""
        brief = f"task: fix\npython3 -I {DISCOVER_SNIPPET}\n"
        at_cap = [DISCOVER_SNIPPET] * 64
        over_cap = [DISCOVER_SNIPPET] * 65
        self.assertEqual(policy_shape_faults({"required_by_stage": {"impl": [DISCOVER_SNIPPET], "fix": at_cap}}), [])
        self.assertEqual(
            policy_shape_faults({"required_by_stage": {"impl": [DISCOVER_SNIPPET], "fix": over_cap}}),
            ["required_by_stage.fix must be a non-empty bounded list"],
        )
        self.assertEqual(policy_verdict({"required_by_stage": {"fix": at_cap}}, brief), (0, []))
        with self.assertRaises(ValueError) as raised:
            policy_verdict({"required_by_stage": {"fix": over_cap}}, brief)
        self.assertEqual(str(raised.exception), "required_by_stage['fix'] exceeds 64 entries")

    def test_brief_size_cap_counts_utf8_bytes(self) -> None:
        """Boundary replay of the 1 MiB brief cap in UTF-8 bytes: two-byte text at the cap passes, one byte over raises."""
        policy = {"required_by_stage": {"fix": [DISCOVER_SNIPPET]}}
        header = "task: review\n"
        at_cap = header + "\u00e9" * 524_281 + "a"
        self.assertEqual(len(at_cap.encode("utf-8")), 1_048_576)
        self.assertEqual(policy_verdict(policy, at_cap), (0, []))
        for over_cap in (at_cap + "a", header + "\u00e9" * 524_288):
            with self.subTest(utf8_bytes=len(over_cap.encode("utf-8"))):
                with self.assertRaisesRegex(ValueError, r"\Abrief exceeds 1048576 bytes\Z"):
                    policy_verdict(policy, over_cap)

    def test_brief_line_cap_is_10000_lines(self) -> None:
        """Boundary replay of the line cap with literal counts: 10,000 lines pass, 10,001 raise."""
        policy = {"required_by_stage": {"fix": [DISCOVER_SNIPPET]}}
        at_cap = "task: review\n" + "\n" * 9_999
        self.assertEqual(len(at_cap.splitlines()), 10_000)
        self.assertEqual(policy_verdict(policy, at_cap), (0, []))
        over_cap = at_cap + "\n"
        self.assertEqual(len(over_cap.splitlines()), 10_001)
        with self.assertRaises(ValueError) as raised:
            policy_verdict(policy, over_cap)
        self.assertEqual(str(raised.exception), "brief line count 10001 exceeds 10000")

    def test_isolated_mode_module_vs_discover_claim(self) -> None:
        """Negative and positive subprocess replay of `python3 -I` module failure vs `discover -s tests`."""
        module_name = _checked_module_name(MODULE_FORM_PATH)
        module_run = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-m", "unittest", module_name],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        self.assertEqual(module_run.args[-1], MODULE_FORM_NAME)
        self.assertNotEqual(module_run.returncode, 0, module_run.stderr)
        self.assertRegex(module_run.stderr, MODULE_IMPORT_ERROR_RE)

        discover_run = subprocess.run(
            [
                sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s", "tests",
                "-p", "test_lane_brief_policy.py", "-k", "test_module_import_error_accepts_either_missing_module",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        self.assertIn("-I", discover_run.args)
        self.assertLess(discover_run.args.index("-I"), discover_run.args.index("-m"))
        self.assertEqual(discover_run.returncode, 0, discover_run.stderr)
        self.assertRegex(discover_run.stderr, r"(?m)^Ran 1 test in [^\n]*(?:\n(?s:.*))?\Z")

    def test_module_form_name_checks_repository_file(self) -> None:
        """Preserve dotted stems and reject missing paths and directories with exact diagnostics."""
        self.assertEqual(_checked_module_name(MODULE_FORM_PATH), "tests.tool_loader")
        nested_path = pathlib.PurePosixPath("tests/helpers/module.part.py")
        self.assertEqual(_dotted_module_name(nested_path), "tests.helpers.module.part")
        with self.assertRaises(AssertionError) as raised:
            _checked_module_name(pathlib.PurePosixPath("tests/tool_lodaer.py"))
        self.assertEqual(str(raised.exception), "tests/tool_lodaer.py: expected a repository module file")
        with self.assertRaises(AssertionError) as raised:
            _checked_module_name(pathlib.PurePosixPath("tests"))
        self.assertEqual(str(raised.exception), "tests: expected a repository module file")

    def test_module_import_error_accepts_either_missing_module(self) -> None:
        """Match both missing modules with exact spelling at the start of their diagnostic line."""
        self.assertRegex("ModuleNotFoundError: No module named 'tests'\n", MODULE_IMPORT_ERROR_RE)
        self.assertRegex("ModuleNotFoundError: No module named 'tests.tool_loader'\n", MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex("ModuleNotFoundError: No module named 'tests.other'\n", MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex("ModuleNotFoundError: No module named 'testsXtool_loader'\n", MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex("Prefix ModuleNotFoundError: No module named 'tests'\n", MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex("ModuleNotFoundError: No module named 'Tests'\n", MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex("ModuleNotFoundError: No module named'tests'\n", MODULE_IMPORT_ERROR_RE)

    def test_module_import_error_accepts_site_disabled_hint(self) -> None:
        """Accept the Python 3.15 `-S` hint after either module name, and nothing else after the name."""
        for name in ("tests", "tests.tool_loader"):
            with self.subTest(name=name):
                line = f"ModuleNotFoundError: No module named '{name}'{SITE_DISABLED_HINT}\n"
                self.assertRegex(line, MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex(
            f"ModuleNotFoundError: No module named 'tests.other'{SITE_DISABLED_HINT}\n", MODULE_IMPORT_ERROR_RE
        )
        self.assertNotRegex("ModuleNotFoundError: No module named 'tests'. Other hint\n", MODULE_IMPORT_ERROR_RE)
        self.assertNotRegex(
            f"ModuleNotFoundError: No module named 'tests'{SITE_DISABLED_HINT} extra\n", MODULE_IMPORT_ERROR_RE
        )

    def test_resolve_checker_rejects_bad_values(self) -> None:
        """Only an unset value disables replay. An ordinary file needs no executable bit."""
        self.assertIsNone(resolve_checker(None))
        with tempfile.TemporaryDirectory() as directory:
            folder = pathlib.Path(directory)
            missing = folder / "missing.py"
            checker = folder / "checker.py"
            checker.write_text("# readable script\n", encoding="utf-8")
            self.assertEqual(resolve_checker(str(checker)), checker)
            for raw in ("", str(missing), str(folder)):
                with self.subTest(raw=raw):
                    message = f"{CHECKER_ENV}={raw!r} must name a regular file"
                    with self.assertRaisesRegex(AssertionError, rf"\A{re.escape(message)}\Z"):
                        resolve_checker(raw)
            with mock.patch.object(pathlib.Path, "absolute", return_value=checker):
                message = f"{CHECKER_ENV}='' must name a regular file"
                with self.assertRaisesRegex(AssertionError, rf"\A{re.escape(message)}\Z"):
                    resolve_checker("")

    def test_resolve_checker_makes_relative_path_absolute(self) -> None:
        """Resolve a relative checker path before replay changes the child's working directory."""
        raw = os.path.relpath(POLICY_PATH)
        self.assertEqual(resolve_checker(raw), pathlib.Path(raw).absolute())

    def test_configured_checker_distinguishes_unset_and_empty(self) -> None:
        """Use the exact setting name and distinguish missing, empty, and valid paths."""
        self.assertIsNone(configured_checker({}))
        with self.assertRaises(AssertionError) as raised:
            configured_checker({CHECKER_ENV: ""})
        self.assertEqual(str(raised.exception), "FAE_LANE_BRIEF_CHECKER='' must name a regular file")
        with tempfile.TemporaryDirectory() as directory:
            checker = pathlib.Path(directory) / "checker.py"
            checker.touch()
            raw = str(checker)
            self.assertEqual(configured_checker({CHECKER_ENV: raw}), resolve_checker(raw))
            self.assertIsNone(configured_checker({CHECKER_ENV.lower(): raw}))

    def test_checker_captures_invalid_utf8_as_bytes(self) -> None:
        """Run the checker with the required arguments and preserve its status and non-UTF-8 output."""
        with tempfile.TemporaryDirectory() as directory:
            checker = pathlib.Path(directory) / "checker.py"
            checker.write_text("import sys\nsys.stderr.buffer.write(b'\\xff')\nraise SystemExit(2)\n", encoding="utf-8")
            brief = FIXTURES_DIR / "fix-task-line-21.md"
            with mock.patch.object(subprocess, "run", wraps=subprocess.run) as run:
                result = _run_checker(checker, brief)
            run.assert_called_once_with(
                [sys.executable, "-I", "-B", str(checker), "required", str(brief), str(ROOT)],
                cwd=ROOT,
                capture_output=True,
                timeout=60,
                check=False,
            )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, b"\xff")

    def _stub_checker_faults(self, body: str) -> list[str]:
        """Replay a temporary stub with the supplied body and a fixture-specific default exit status."""
        cases = {name: (rc, missing) for name, rc, missing in FIXTURE_CASES}
        with tempfile.TemporaryDirectory() as directory:
            checker = pathlib.Path(directory) / "checker.py"
            checker.write_text(
                "import pathlib\n"
                "import sys\n"
                "sys.stdout.reconfigure(newline='\\n')\n"
                "name = pathlib.Path(sys.argv[2]).name\n"
                f"rc, missing = {cases!r}[name]\n"
                f"{body}\n"
                "raise SystemExit(rc)\n",
                encoding="utf-8",
            )
            return launcher_replay_faults(checker)

    def test_launcher_replay_rejects_missing_diagnostics(self) -> None:
        """Require diagnostics for every silent rc-1 and rc-2 fixture despite matching statuses."""
        faults = self._stub_checker_faults("")
        self.assertEqual(
            [fault.partition(":")[0] for fault in faults],
            [name for name, rc, _ in FIXTURE_CASES if rc in (1, 2)],
        )

    def test_launcher_replay_rejects_crashes(self) -> None:
        """Report a fault for every fixture when the checker raises RuntimeError."""
        faults = self._stub_checker_faults("raise RuntimeError('planted checker crash')")
        self.assertEqual(
            [fault.partition(":")[0] for fault in faults],
            [name for name, _, _ in FIXTURE_CASES],
        )

    def test_launcher_replay_accepts_expected_diagnostics(self) -> None:
        """Accept silent success, exact missing lines, and a single refusal line."""
        faults = self._stub_checker_faults(
            "if rc == 1:\n    print(*missing, sep='\\n')\n"
            "elif rc == 2:\n    print('refusing: x')"
        )
        self.assertEqual(faults, [])

    def test_launcher_replay_requires_exact_missing_lines(self) -> None:
        """Reject rc-1 output with a missing newline, duplicate lines, or wrong text of either length."""
        expected_line = (DISCOVER_SNIPPET + "\n").encode()
        wrong_text = "?" * len(DISCOVER_SNIPPET)
        uppercase_text = DISCOVER_SNIPPET.upper()
        for case, output, stdout in (
            ("missing newline", "print(*missing, sep='\\n', end='')", expected_line[:-1]),
            ("duplicated lines", "print(*missing, *missing, sep='\\n')", expected_line * 2),
            ("wrong text", "print('wrong requirement')", b"wrong requirement\n"),
            ("same-length wrong text", f"print({wrong_text!r})", (wrong_text + "\n").encode()),
            ("uppercase text", f"print({uppercase_text!r})", (uppercase_text + "\n").encode()),
        ):
            with self.subTest(case=case):
                faults = self._stub_checker_faults(
                    f"if rc == 1:\n    {output}\n"
                    "elif rc == 2:\n    print('refusing: x')"
                )
                self.assertEqual(
                    [fault.partition(":")[0] for fault in faults],
                    [name for name, rc, _ in FIXTURE_CASES if rc == 1],
                )
                self.assertEqual(
                    faults,
                    [f"{name}: rc=1 stdout={stdout!r} stderr=b''" for name, rc, _ in FIXTURE_CASES if rc == 1],
                )

    def test_launcher_replay_isolates_each_output_check(self) -> None:
        """Fault each check alone: stderr, exit status, rc-0 stdout, rc-2 line count and rc-2 prefix."""
        contract = "if rc == 1:\n    print(*missing, sep='\\n')\nelif rc == 2:\n    print('refusing: x')"
        every = [name for name, _, _ in FIXTURE_CASES]
        for case, body, expected in (
            ("stderr only", contract + "\nsys.stderr.write('warning\\n')", every),
            ("exit status only", contract + "\nrc = (rc + 1) % 3", every),
            (
                "rc-0 stdout",
                contract + "\nif rc == 0:\n    print('ok')",
                [name for name, rc, _ in FIXTURE_CASES if rc == 0],
            ),
            (
                "second rc-2 line",
                contract + "\n    print('refusing: y')",
                [name for name, rc, _ in FIXTURE_CASES if rc == 2],
            ),
            (
                "rc-2 prefix",
                contract.replace("'refusing: x'", "'refused: x'"),
                [name for name, rc, _ in FIXTURE_CASES if rc == 2],
            ),
            (
                "rc-2 prefix missing space",
                contract.replace("'refusing: x'", "'refusing:x'"),
                [name for name, rc, _ in FIXTURE_CASES if rc == 2],
            ),
            (
                "uppercase rc-2 prefix",
                contract.replace("'refusing: x'", "'REFUSING: x'"),
                [name for name, rc, _ in FIXTURE_CASES if rc == 2],
            ),
        ):
            with self.subTest(case=case):
                faults = self._stub_checker_faults(body)
                self.assertEqual([fault.partition(":")[0] for fault in faults], expected)

    def test_optional_launcher_checker_matches_fixture_table(self) -> None:
        """Replay shared fixtures and the unknown-label refusal when the launcher is configured."""
        checker_path = configured_checker(os.environ)
        if checker_path is None:
            self.skipTest(CHECKER_SKIP_REASON)
        self.assertEqual(launcher_replay_faults(checker_path), [])
        completed = _run_checker(checker_path, FIXTURES_DIR / HYPHENATED_STAGE_FIXTURE)
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, b"refusing: unknown task label: fix-fast\n")
        self.assertEqual(completed.stderr, b"")


if __name__ == "__main__":
    unittest.main()

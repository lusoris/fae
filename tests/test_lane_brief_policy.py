# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay tests for `.config/lane-brief.yaml` and its isolated-mode `unittest` claim.

Replays the launcher's brief-stage contract in both pass and refuse directions across
checked-in Markdown fixtures under `tests/fixtures/lane_brief/`, verifies the schema of
`.config/lane-brief.yaml`, replays the `python3 -I` module-vs-discover behavior via
`subprocess.run`, and optionally runs the external launcher checker when
`BULLSHIFT_LANE_BRIEF_CHECKER` is set.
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

CHECKER_ENV = "BULLSHIFT_LANE_BRIEF_CHECKER"
CHECKER_SKIP_REASON = "launcher checker not configured: set BULLSHIFT_LANE_BRIEF_CHECKER"
DISCOVER_SNIPPET = "-m unittest discover -s tests"
DOC_OMITS_BEHAVIOUR = "doc-omits-behaviour"
EXPECTED_REQUIRED_BY_STAGE = {
    "impl": [DISCOVER_SNIPPET, DOC_OMITS_BEHAVIOUR],
    "fix": [DISCOVER_SNIPPET, DOC_OMITS_BEHAVIOUR],
    "review": [DOC_OMITS_BEHAVIOUR],
    "audit": [DOC_OMITS_BEHAVIOUR],
    "research": [DOC_OMITS_BEHAVIOUR],
}
NEAR_MISS_SNIPPET = "-m unittest discover -s test"
DOUBLE_SPACE_SNIPPET = "-m unittest  discover -s tests"
UNITTEST_ALLOWLIST_PATTERN = r"(?m)^(?![ \t]*python3 -I(?: -B)? -m unittest discover -s tests(?: -p [\w.-]+)?(?: -v)?[ \t]*$).*unittest"

STAGE_SCAN_LINES = 20
SUBPROCESS_TIMEOUT_S = 60
MAX_POLICY_BYTES = 65_536
MAX_POLICY_NODES = 4_096
# Count the root collection and cap depth at 32 to leave room for PyYAML's recursive composition.
MAX_POLICY_DEPTH = 32
MAX_BRIEF_BYTES = 1_048_576
MAX_BRIEF_LINES = 10_000
MAX_STAGE_ENTRIES = 64
MAX_REQUIRED_STAGE_KEYS_READ = 66
MAX_FIXTURES = 64
# The launcher (praetor tools/lanes/brief_stage.py) recognizes these
# `LANE_BRIEF_KEYS`. BullShift requires `required_by_stage` and accepts the other two keys
# when present. For `credential_stub_tests` this check validates list shape and entry
# lengths. The launcher's `credential_stub_modules` also validates module and path syntax.
REQUIRED_TOP_KEYS = frozenset({"required_by_stage"})
OPTIONAL_TOP_KEYS = frozenset({"credential_stub_tests", "forbidden_by_stage"})
MAX_STUB_ENTRIES = 32
MAX_STUB_CHARS = 200
# Mirror the launcher's forbidden-stage, patterns-per-stage, pattern-character,
# brief-character and outcome-stage constants in praetor tools/lanes/brief_stage.py.
MAX_FORBIDDEN_STAGES = 8
MAX_FORBIDDEN_PATTERNS = 16
MAX_FORBIDDEN_PATTERN_CHARS = 200
MAX_FORBIDDEN_BRIEF_CHARS = 65_536
OUTCOME_STAGES = frozenset({"impl", "fix", "review", "audit", "research"})
STAGE_LINE_RE = re.compile(r"task:\s*([A-Za-z0-9_-]+).*")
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
    ("fix-discover-options.md", 0, ()),
    ("fix-glob-p.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I -B -m unittest")),
    ("fix-quoted-m.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I '-m' unittest")),
    ("fix-continuation.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "  unittest")),
    ("fix-newline-borrow.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I -m unittest")),
    ("fix-semicolon.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I -m unittest")),
    ("fix-module-only.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "Run `python3 -I -m unittest")),
    ("fix-prose-and-module.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "The usual discovery form is `-m unittest")),
    ("fix-joined-module.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "Run `python3 -I -munittest")),
    ("fix-testsuite-prefix.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "Run `python3 -I -m unittest")),
    ("impl-discover.md", 0, ()),
    ("impl-module-only.md", 2, ("impl", UNITTEST_ALLOWLIST_PATTERN, "Run `python3 -I -m unittest")),
    ("impl-verbose-module.md", 2, ("impl", UNITTEST_ALLOWLIST_PATTERN, "Run `python3 -I -B -m unittest")),
    ("impl-no-command.md", 1, (DISCOVER_SNIPPET,)),
    ("review-no-command.md", 0, ()),
    ("review-module.md", 0, ()),
    ("fix-discover-late.md", 0, ()),
    ("fix-near-miss.md", 2, ("fix", UNITTEST_ALLOWLIST_PATTERN, "Missing final s: `python3 -I -B -m unittest")),
    ("fix-task-line-20.md", 0, ()),
    ("fix-task-line-21.md", 2, ()),
    ("fix-competing-task.md", 1, (DISCOVER_SNIPPET,)),
    ("review-competing-task.md", 0, ()),
    ("review-missing-doc-claim.md", 1, (DOC_OMITS_BEHAVIOUR,)),
    ("audit-missing-doc-claim.md", 1, (DOC_OMITS_BEHAVIOUR,)),
    ("research-missing-doc-claim.md", 1, (DOC_OMITS_BEHAVIOUR,)),
    ("fix-discover-missing-doc-claim.md", 1, (DOC_OMITS_BEHAVIOUR,)),
    ("audit-doc-claim-in-sentence.md", 0, ()),
)
UNITTEST_FORM_CASES: tuple[tuple[str, str, str | None], ...] = (
    ("a1-plain", "python3 -I -m unittest discover -s tests", None),
    ("a2-B-p", "python3 -I -B -m unittest discover -s tests -p test_x.py", None),
    ("a3-glob-v", "python3 -I -B -m unittest discover -s tests -p test_*.py -v", "python3 -I -B -m unittest"),
    ("a3-plain-p-v", "python3 -I -B -m unittest discover -s tests -p test_lane-brief.py -v", None),
    ("p-question", "python3 -I -B -m unittest discover -s tests -p test_?.py -v", "python3 -I -B -m unittest"),
    ("p-bracket", "python3 -I -B -m unittest discover -s tests -p test_[x.py -v", "python3 -I -B -m unittest"),
    ("p-brace", "python3 -I -B -m unittest discover -s tests -p test_{x.py -v", "python3 -I -B -m unittest"),
    ("p-tilde", "python3 -I -B -m unittest discover -s tests -p ~test_x.py -v", "python3 -I -B -m unittest"),
    ("p-dollar", "python3 -I -B -m unittest discover -s tests -p test_$x.py -v", "python3 -I -B -m unittest"),
    ("p-quote", 'python3 -I -B -m unittest discover -s tests -p test_"x.py -v', "python3 -I -B -m unittest"),
    ("a4-indent-trailing", "  python3 -I -m unittest discover -s tests\t ", None),
    ("a5-no-mention", "python3 -I tools/x.py", None),
    ("limit-hidden-word", 'python3 -I -m "unit""test" tests.test_x', None),
    ("c18-1a-quoted-m", "python3 -I '-m' unittest tests.test_workflow_pins", "python3 -I '-m' unittest"),
    ("c18-1b-continuation", "python3 -I -m \\\n  unittest tests.test_workflow_pins", "  unittest"),
    ("c18-2-newline-borrow", "python3 -I -m unittest\ndiscover -s tests", "python3 -I -m unittest"),
    ("c18-3-semicolon", "python3 -I -m unittest discover;", "python3 -I -m unittest"),
    ("c17-quoted-dotted", "python3 -I -m unittest 'tests.test_workflow_pins'", "python3 -I -m unittest"),
    ("c17-path-operand", "python3 -I -m unittest ./tests/test_workflow_pins.py", "python3 -I -m unittest"),
    ("c17-k-value", "python3 -I -m unittest -k pins tests.test_workflow_pins", "python3 -I -m unittest"),
    ("c17-k-tests-testsuite", "python3 -I -m unittest -k tests testsuite", "python3 -I -m unittest"),
    ("c17-k-tests", "python3 -I -m unittest -k tests", "python3 -I -m unittest"),
    ("c17-second-operand", "python3 -I -m unittest testsuite tests.test_workflow_pins", "python3 -I -m unittest"),
    ("c17-hyphen-dir", "python3 -I -m unittest tests-extra/test_x.py", "python3 -I -m unittest"),
    ("joined-discover", "python3 -I -munittest discover -s tests", "python3 -I -munittest"),
    ("quoted-discover", "python3 -I -m 'unittest' 'discover' -s tests", "python3 -I -m 'unittest"),
    ("tab-before-discover", "python3 -I -m unittest\tdiscover -s tests", "python3 -I -m unittest"),
    ("discover-no-start", "python3 -I -m unittest discover", "python3 -I -m unittest"),
    ("verbose-first", "python3 -I -m unittest -v discover -s tests", "python3 -I -m unittest"),
    ("prose", "Run the unittest suite.", "Run the unittest"),
    ("backticked-in-prose", "Run `python3 -I -m unittest discover -s tests` first.", "Run `python3 -I -m unittest"),
    ("trailing-command", "python3 -I -m unittest discover -s tests && echo ok", "python3 -I -m unittest"),
    ("quoted-pattern-value", "python3 -I -m unittest discover -s tests -p 'test_x.py'", "python3 -I -m unittest"),
    ("crlf", "python3 -I -m unittest discover -s tests\r\n", "python3 -I -m unittest"),
    ("joined-module", "python3 -I -munittest tests.test_x", "python3 -I -munittest"),
    ("combined-flags-joined", "python3 -Imunittest tests.test_x", "python3 -Imunittest"),
    ("identifier-mention", "See test_unittest_forms in the test file.", "See test_unittest"),
    ("import-form", "python3 -I -c 'import unittest'", "python3 -I -c 'import unittest"),
    (
        "second-line-module",
        "python3 -I -m unittest discover -s tests\npython3 -I -m unittest tests.test_x",
        "python3 -I -m unittest",
    ),
    ("dotted-module", "python3 -I -m unittest tests.test_x", "python3 -I -m unittest"),
    ("quoted-module", "python3 -I -m 'unittest' tests.test_x", "python3 -I -m 'unittest"),
    ("discovery-word", "python3 -I -m unittest discovery", "python3 -I -m unittest"),
    ("module-entry-point", "python3 -I -m unittest.__main__ tests.test_x", "python3 -I -m unittest"),
    ("testsuite-prefix", "python3 -I -m unittest testsuite_probe", "python3 -I -m unittest"),
    ("implicit-discovery", "python3 -I -m unittest\n", "python3 -I -m unittest"),
    ("mismatched-discover-quotes", "python3 -I -m unittest 'discover\" -s tests", "python3 -I -m unittest"),
    ("double-quoted-discover", "python3 -I -m \"unittest\" \"discover\" -s tests", "python3 -I -m \"unittest"),
)
STUB_DIAGNOSTICS = (
    "if rc == 1:\n"
    "    print(*expected, sep='\\n')\n"
    "elif rc == 2:\n"
    "    diagnostic = 'refusing: x'\n"
    "    if len(expected) == 3:\n"
    "        stage, pattern, matched_text = expected\n"
    "        policy_path = pathlib.Path(sys.argv[3]) / '.config' / 'lane-brief.yaml'\n"
    "        diagnostic = (f'refusing: {sys.argv[2]}: stage {stage} forbids {pattern} '\n"
    "                      f'(forbidden_by_stage in {policy_path}): {matched_text}')\n"
    "    print(diagnostic)"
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


if yaml is not None:
    class UniqueKeySafeLoader(yaml.SafeLoader):
        """Refuse anchors and aliases at token consumption and excess nesting at collection starts.

        Before construction, enforce the node budget, allow only the string, sequence and
        mapping tags on their respective node kinds, and require scalar mapping keys.
        Refuse duplicate mapping keys during construction.
        """

        _NODE_TAGS = {
            yaml.ScalarNode: "tag:yaml.org,2002:str",
            yaml.SequenceNode: "tag:yaml.org,2002:seq",
            yaml.MappingNode: "tag:yaml.org,2002:map",
        }

        def __init__(self, stream: str) -> None:
            """Initialize the loader with no open YAML collections."""
            super().__init__(stream)
            self._collection_depth = 0

        def get_token(self) -> yaml.tokens.Token | None:
            """Refuse anchor and alias tokens at their one-based source lines."""
            token = super().get_token()
            if isinstance(token, yaml.tokens.AnchorToken):
                raise ValueError(f"YAML anchor at line {token.start_mark.line + 1} is not allowed")
            if isinstance(token, yaml.tokens.AliasToken):
                raise ValueError(f"YAML alias at line {token.start_mark.line + 1} is not allowed")
            return token

        def get_event(self) -> yaml.events.Event | None:
            """Bound open collections before the composer visits their children."""
            event = super().get_event()
            if isinstance(event, (yaml.events.SequenceStartEvent, yaml.events.MappingStartEvent)):
                if self._collection_depth >= MAX_POLICY_DEPTH:
                    line = event.start_mark.line + 1
                    raise ValueError(f"YAML nesting deeper than {MAX_POLICY_DEPTH} at line {line} is not allowed")
                self._collection_depth += 1
            elif isinstance(event, (yaml.events.SequenceEndEvent, yaml.events.MappingEndEvent)):
                self._collection_depth -= 1
            return event

        def construct_document(self, node: yaml.Node) -> object:
            """Check the node budget, tags and scalar mapping keys before constructing values."""
            pending = [(node, False)]
            for visited in range(1, MAX_POLICY_NODES + 1):
                current, is_mapping_key = pending.pop()
                expected_tag = self._NODE_TAGS.get(type(current))
                if expected_tag is None or current.tag != expected_tag:
                    raise ValueError(f"YAML tag {current.tag} at line {current.start_mark.line + 1} is not allowed")
                if is_mapping_key and not isinstance(current, yaml.ScalarNode):
                    raise ValueError(f"YAML non-scalar mapping key at line {current.start_mark.line + 1} is not allowed")
                remaining = MAX_POLICY_NODES - visited - len(pending)
                # Push children in reverse so the stack visits them in document order.
                if isinstance(current, yaml.MappingNode):
                    if 2 * len(current.value) > remaining:
                        break
                    for key_node, value_node in reversed(current.value):
                        pending.extend(((value_node, False), (key_node, True)))
                elif isinstance(current, yaml.SequenceNode):
                    if len(current.value) > remaining:
                        break
                    pending.extend((item, False) for item in reversed(current.value))
                if not pending:
                    return super().construct_document(node)
            raise ValueError(f"YAML document exceeds {MAX_POLICY_NODES} nodes")

        def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[object, object]:
            """Name duplicate mapping keys after constructing the mapping."""
            mapping = super().construct_mapping(node, deep=deep)
            seen = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=deep)
                if key in seen:
                    raise ValueError(f"duplicate YAML key {key!r} at line {key_node.start_mark.line + 1}")
                seen.add(key)
            return mapping


def load_policy(path: pathlib.Path = POLICY_PATH) -> dict[str, object]:
    """Require PyYAML, then read bounded UTF-8 YAML.

    Refuse anchors, aliases and excess nesting during parsing. Enforce the node budget,
    matching string, sequence and mapping tags, and scalar mapping keys before
    construction. Refuse duplicate mapping keys during construction, then require a
    mapping at the root.
    """
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    loaded = yaml.load(_read_bounded_text(path, MAX_POLICY_BYTES), Loader=UniqueKeySafeLoader)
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


def _brief_stage(brief_text: str) -> str | None:
    """Return the first task label from the first 20 lines, enforcing the local line cap."""
    lines = brief_text.splitlines()
    if len(lines) > MAX_BRIEF_LINES:
        raise ValueError(f"brief line count {len(lines)} exceeds {MAX_BRIEF_LINES}")
    for line in lines[:STAGE_SCAN_LINES]:
        match = STAGE_LINE_RE.fullmatch(line.strip())
        if match is not None:
            return match.group(1)
    return None


def _stage_pattern_list(stage: str, entries: object) -> tuple[re.Pattern[str], ...]:
    """Compile the stage's bounded list of non-blank patterns, or raise its first validation fault."""
    field = f"forbidden_by_stage.{stage}"
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FORBIDDEN_PATTERNS:
        raise ValueError(f"{field} must be a list of 1 to {MAX_FORBIDDEN_PATTERNS} patterns")
    patterns = []
    for pattern in entries:
        if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > MAX_FORBIDDEN_PATTERN_CHARS:
            raise ValueError(f"{field} entries must be non-blank strings up to {MAX_FORBIDDEN_PATTERN_CHARS} characters")
        try:
            patterns.append(re.compile(pattern))
        except (re.error, OverflowError) as exc:
            raise ValueError(f"{field} entry is not a valid regex: {pattern!r}") from exc
    return tuple(patterns)


def _compile_forbidden_by_stage(
    stages: object, allowed_stages: frozenset[str]
) -> dict[str, tuple[re.Pattern[str], ...]]:
    """Validate the bounded forbidden table and compile each allowed stage's patterns in order."""
    if not isinstance(stages, Mapping):
        raise ValueError("forbidden_by_stage must be a mapping")
    if len(stages) > MAX_FORBIDDEN_STAGES:
        raise ValueError(f"forbidden_by_stage must have at most {MAX_FORBIDDEN_STAGES} stages")
    compiled = {}
    for stage, entries in stages.items():
        if stage not in allowed_stages:
            raise ValueError(f"forbidden_by_stage stage {stage!r} must be one of {sorted(allowed_stages)!r}")
        compiled[stage] = _stage_pattern_list(stage, entries)
    return compiled


def _forbidden_verdict(
    stage: str, patterns: Sequence[re.Pattern[str]], brief_text: str
) -> tuple[int, list[str]] | None:
    """Refuse an oversized brief with patterns or return the first match in config order."""
    if patterns and len(brief_text) > MAX_FORBIDDEN_BRIEF_CHARS:
        return 2, [f"brief exceeds {MAX_FORBIDDEN_BRIEF_CHARS} characters"]
    for pattern in patterns:
        match = pattern.search(brief_text)
        if match is not None:
            return 2, [stage, pattern.pattern, match.group()[:120]]
    return None


def policy_verdict(policy: Mapping[str, object], brief_text: str) -> tuple[int, list[str]]:
    """Replay the launcher's stage checks with local input bounds and structured diagnostics.

    With either stage table declared, resolve the first task label within the first
    20 lines and return `(2, [])` if no label resolves. Router labels are resolved
    separately by the launcher.
    For a stage with forbidden patterns, refuse text over 65,536 characters or
    return `(2, [stage, pattern, matched_text])` for the first pattern that matches
    anywhere in the brief, capping the matched text at 120 characters.
    Then return `(1, missing)` for absent required substrings in config order.
    Return `(0, [])` when both checks pass or neither table is declared.
    """
    if len(brief_text.encode("utf-8")) > MAX_BRIEF_BYTES:
        raise ValueError(f"brief exceeds {MAX_BRIEF_BYTES} bytes")
    if "required_by_stage" not in policy and "forbidden_by_stage" not in policy:
        return 0, []
    stages = policy.get("required_by_stage", {})
    if not isinstance(stages, Mapping):
        raise ValueError(f"required_by_stage must be a mapping, got {type(stages).__name__}")
    forbidden = _compile_forbidden_by_stage(policy.get("forbidden_by_stage", {}), OUTCOME_STAGES)
    stage = _brief_stage(brief_text)
    if stage is None:
        return 2, []
    refusal = _forbidden_verdict(stage, forbidden.get(stage, ()), brief_text)
    if refusal is not None:
        return refusal
    missing = [item for item in _stage_requirements(stages, stage) if item not in brief_text]
    return (1, missing) if missing else (0, [])


def _stage_list_fault(stage: str, entries: object) -> str | None:
    """Return one schema fault for `required_by_stage[stage]`, or `None` when valid."""
    if not isinstance(entries, list) or not entries or len(entries) > MAX_STAGE_ENTRIES:
        return f"required_by_stage.{stage} must be a non-empty bounded list"
    # The stage list has at most MAX_STAGE_ENTRIES entries.
    if not all(isinstance(item, str) and bool(item) for item in entries):
        return f"required_by_stage.{stage} entries must be non-empty strings"
    # The expected table lists at most two requirements per stage.
    for required in EXPECTED_REQUIRED_BY_STAGE[stage]:
        if required not in entries:
            return f"required_by_stage.{stage} must hold {required!r}, got {entries!r}"
    return None


def _stub_list_fault(entries: object) -> str | None:
    """Return one schema fault for the optional `credential_stub_tests` list, or `None` when valid."""
    if not isinstance(entries, list) or len(entries) > MAX_STUB_ENTRIES:
        return f"credential_stub_tests must be a list of at most {MAX_STUB_ENTRIES} entries"
    if not all(isinstance(item, str) and 0 < len(item) <= MAX_STUB_CHARS for item in entries):
        return f"credential_stub_tests entries must be non-empty strings up to {MAX_STUB_CHARS} characters"
    return None


def _forbidden_policy_fault(stages: object) -> str | None:
    """Return the first forbidden table fault for bullshift, or `None` when valid."""
    try:
        compiled = _compile_forbidden_by_stage(stages, frozenset({"impl", "fix"}))
    except ValueError as exc:
        return str(exc)
    for stage, patterns in compiled.items():
        if not any(pattern.pattern == UNITTEST_ALLOWLIST_PATTERN for pattern in patterns):
            return f"forbidden_by_stage.{stage} must hold {UNITTEST_ALLOWLIST_PATTERN!r}"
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
                f"{{'credential_stub_tests', 'forbidden_by_stage'}}, got {found_top!r}"]
    if "credential_stub_tests" in policy:
        stub_fault = _stub_list_fault(policy["credential_stub_tests"])
        if stub_fault is not None:
            return [stub_fault]
    if "forbidden_by_stage" in policy:
        forbidden_fault = _forbidden_policy_fault(policy["forbidden_by_stage"])
        if forbidden_fault is not None:
            return [forbidden_fault]
    stages = policy["required_by_stage"]
    if not isinstance(stages, dict):
        return [f"required_by_stage must be a dict, got {type(stages).__name__}"]
    if len(stages) > MAX_REQUIRED_STAGE_KEYS_READ or set(stages.keys()) != EXPECTED_REQUIRED_BY_STAGE.keys():
        # Inspect at most MAX_STAGE_ENTRIES keys for the diagnostic.
        found_stages = sorted(str(key) for key in itertools.islice(stages, MAX_STAGE_ENTRIES))
        return [f"required_by_stage keys must be {{'audit', 'fix', 'impl', 'research', 'review'}}, got {found_stages!r}"]
    faults: list[str] = []
    # The expected table contains five outcome stages.
    for stage in EXPECTED_REQUIRED_BY_STAGE:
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
    for name, expected_rc, expected in FIXTURE_CASES:
        brief = FIXTURES_DIR / name
        completed = _run_checker(checker, brief)
        stdout_matches = not completed.stdout
        if expected_rc == 1:
            expected_stdout = "".join(item + "\n" for item in expected).encode()
            stdout_matches = completed.stdout == expected_stdout
        elif expected_rc == 2 and len(expected) == 3:
            stage, pattern, matched_text = expected
            expected_stdout = (
                f"refusing: {brief}: stage {stage} forbids {pattern} "
                f"(forbidden_by_stage in {POLICY_PATH}): {matched_text}\n"
            ).encode()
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
        """Check the repository schema and the exact required strings and forbidden patterns."""
        policy = load_policy()
        self.assertEqual(policy_shape_faults(policy), [])
        self.assertEqual(policy.get("required_by_stage"), EXPECTED_REQUIRED_BY_STAGE)
        self.assertEqual(
            policy.get("forbidden_by_stage"),
            {"impl": [UNITTEST_ALLOWLIST_PATTERN], "fix": [UNITTEST_ALLOWLIST_PATTERN]},
        )

    def test_policy_loader_rejects_duplicate_keys_with_line_numbers(self) -> None:
        """Preserve distinct keys and reject a repeated key even when its later value is valid."""
        required = (
            "required_by_stage:\n"
            f"  impl: ['{DISCOVER_SNIPPET}']\n"
            f"  fix: ['{DISCOVER_SNIPPET}']\n"
        )
        forbidden = f"forbidden_by_stage:\n  fix: ['{UNITTEST_ALLOWLIST_PATTERN}']\n"
        expected = {"required_by_stage": {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}}
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            path.write_text(required, encoding="utf-8")
            self.assertEqual(load_policy(path), expected)
            path.write_text(required + forbidden, encoding="utf-8")
            self.assertEqual(load_policy(path), dict(expected, forbidden_by_stage={"fix": [UNITTEST_ALLOWLIST_PATTERN]}))
            for document, line in (
                (required.replace("  fix:", "  fix: []\n  fix:"), 4),
                (required + forbidden.replace("  fix:", "  fix: []\n  fix:"), 6),
                ("required_by_stage: {fix: [], impl: [], fix: []}\n", 1),
            ):
                with self.subTest(line=line):
                    path.write_text(document, encoding="utf-8")
                    with self.assertRaises(ValueError) as raised:
                        load_policy(path)
                    self.assertEqual(str(raised.exception), f"duplicate YAML key 'fix' at line {line}")

    def assert_policy_cases(self, path: pathlib.Path, cases: tuple[tuple[str, str, object], ...]) -> None:
        """Load each case document: a string expectation is the exact ValueError text, else the loaded mapping."""
        for name, document, expected in cases:  # Bounded by the literal case table.
            with self.subTest(case=name):
                path.write_text(document, encoding="utf-8")
                if isinstance(expected, str):
                    with self.assertRaises(ValueError) as raised:
                        load_policy(path)
                    self.assertEqual(str(raised.exception), expected)
                else:
                    self.assertEqual(load_policy(path), expected)

    def test_policy_loader_refuses_yaml_merges_anchors_and_aliases(self) -> None:
        """Check exact syntax faults and preserve quoted spellings as ordinary strings."""
        cases = (
            (
                "l1-merge-duplicate",
                "required_by_stage: {<<: {impl: ['-m unittest discover -s tests']}, "
                "<<: {fix: ['-m unittest discover -s tests']}}\n",
                "YAML tag tag:yaml.org,2002:merge at line 1 is not allowed",
            ),
            (
                "l2-merge-override",
                "required_by_stage: {<<: {fix: [old]}, fix: [new]}\n",
                "YAML tag tag:yaml.org,2002:merge at line 1 is not allowed",
            ),
            (
                "l3-anchored-key-and-alias-key",
                "required_by_stage:\n  &stage fix: []\n  *stage: []\n",
                "YAML anchor at line 2 is not allowed",
            ),
            (
                "l4-anchor-on-value",
                "required_by_stage:\n  fix: &cmds ['-m unittest discover -s tests']\n",
                "YAML anchor at line 2 is not allowed",
            ),
            (
                "l5-alias-on-line-3",
                "required_by_stage:\n  impl: &cmds ['-m unittest discover -s tests']\n  fix: *cmds\n",
                "YAML anchor at line 2 is not allowed",
            ),
            ("undefined-alias", "required_by_stage:\n  fix: *cmds\n", "YAML alias at line 2 is not allowed"),
            (
                "explicit-merge-tag",
                "required_by_stage:\n  !!merge 'merge-key': {fix: []}\n",
                "YAML tag tag:yaml.org,2002:merge at line 2 is not allowed",
            ),
            (
                "l7-same-key-in-two-mappings",
                "required_by_stage: {fix: ['-m unittest discover -s tests']}\nforbidden_by_stage: {fix: ['x']}\n",
                {"required_by_stage": {"fix": [DISCOVER_SNIPPET]}, "forbidden_by_stage": {"fix": ["x"]}},
            ),
            (
                "l8-quoted-merge-spelling",
                "required_by_stage: {'<<': [], fix: ['-m unittest discover -s tests']}\n",
                {"required_by_stage": {"<<": [], "fix": [DISCOVER_SNIPPET]}},
            ),
            ("quoted-anchor-and-alias", "required_by_stage: {'&fix': ['*cmds']}\n", {"required_by_stage": {"&fix": ["*cmds"]}}),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            self.assert_policy_cases(path, cases)

    def test_policy_loader_checks_composed_mapping_keys(self) -> None:
        """Check exact tag and node-kind faults on mapping keys and accept a quoted equals sign."""
        cases = (
            (
                "merge-after-ordinary-key",
                "required_by_stage: {fix: [], <<: {impl: []}}\n",
                "YAML tag tag:yaml.org,2002:merge at line 1 is not allowed",
            ),
            (
                "value-before-merge",
                f"required_by_stage: {{=: '{DISCOVER_SNIPPET}', <<: {{}}}}\n",
                "YAML tag tag:yaml.org,2002:value at line 1 is not allowed",
            ),
            (
                "first-of-two-value-keys",
                f"required_by_stage:\n  =: '{DISCOVER_SNIPPET}'\n  =: second\n",
                "YAML tag tag:yaml.org,2002:value at line 2 is not allowed",
            ),
            (
                "nested-value-key",
                "required_by_stage:\n  fix:\n    =: ignored\n",
                "YAML tag tag:yaml.org,2002:value at line 3 is not allowed",
            ),
            (
                "value-key-inside-sequence",
                "required_by_stage:\n  fix:\n    - {=: ignored}\n",
                "YAML tag tag:yaml.org,2002:value at line 3 is not allowed",
            ),
            (
                "explicit-value-tag",
                "x: {!!value 'label': ok}\n",
                "YAML tag tag:yaml.org,2002:value at line 1 is not allowed",
            ),
            (
                "sequence-key",
                "required_by_stage:\n  ? [fix]\n  : []\n",
                "YAML non-scalar mapping key at line 2 is not allowed",
            ),
            (
                "flow-mapping-key",
                "required_by_stage:\n  ? {fix: []}\n  : []\n",
                "YAML non-scalar mapping key at line 2 is not allowed",
            ),
            ("quoted-value-key", f"'=': '{DISCOVER_SNIPPET}'\n", {"=": DISCOVER_SNIPPET}),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            self.assert_policy_cases(path, cases)

    def test_policy_loader_allows_only_string_scalar_tags(self) -> None:
        """Refuse other scalar tags at their own lines and keep explicit and quoted strings."""
        cases = (
            (
                "nan-keys",
                "x: {!!float nan: first, !!float nan: second}\n",
                "YAML tag tag:yaml.org,2002:float at line 1 is not allowed",
            ),
            (
                "first-nan-key-line",
                "x:\n  !!float nan: first\n  !!float nan: second\n",
                "YAML tag tag:yaml.org,2002:float at line 2 is not allowed",
            ),
            ("binary", "x: !!binary aGVsbG8=\n", "YAML tag tag:yaml.org,2002:binary at line 1 is not allowed"),
            ("date", "x: 2026-12-03\n", "YAML tag tag:yaml.org,2002:timestamp at line 1 is not allowed"),
            ("integer", "[1]\n", "YAML tag tag:yaml.org,2002:int at line 1 is not allowed"),
            ("boolean", "x: true\n", "YAML tag tag:yaml.org,2002:bool at line 1 is not allowed"),
            ("null", "x: ~\n", "YAML tag tag:yaml.org,2002:null at line 1 is not allowed"),
            ("empty-value", "x:\n", "YAML tag tag:yaml.org,2002:null at line 1 is not allowed"),
            ("local-tag", "x: !x a\n", "YAML tag !x at line 1 is not allowed"),
            ("nested-integer", "x:\n  fix:\n    - 1\n", "YAML tag tag:yaml.org,2002:int at line 3 is not allowed"),
            ("explicit-string", "x: !!str a\n", {"x": "a"}),
            (
                "quoted-scalars",
                "x: ['1', 'true', '~', '2026-12-03', '<<', '=']\n",
                {"x": ["1", "true", "~", "2026-12-03", "<<", "="]},
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            self.assert_policy_cases(pathlib.Path(directory) / "policy.yaml", cases)

    def test_policy_loader_allows_only_matching_collection_tags(self) -> None:
        """Require the sequence or mapping tag for each collection kind."""
        cases = (
            (
                "ordered-map",
                "x: !!omap [{fix: first}, {fix: second}]\n",
                "YAML tag tag:yaml.org,2002:omap at line 1 is not allowed",
            ),
            (
                "pairs",
                "x: !!pairs [{fix: first}, {fix: second}]\n",
                "YAML tag tag:yaml.org,2002:pairs at line 1 is not allowed",
            ),
            ("set", "x: !!set {a, b}\n", "YAML tag tag:yaml.org,2002:set at line 1 is not allowed"),
            ("mapping-as-string", "x: !!str {a: b}\n", "YAML tag tag:yaml.org,2002:str at line 1 is not allowed"),
            (
                "sequence-as-mapping",
                "required_by_stage: !!map [fix]\n",
                "YAML tag tag:yaml.org,2002:map at line 1 is not allowed",
            ),
            ("explicit-sequence", "x: !!seq [a]\n", {"x": ["a"]}),
            ("explicit-mapping", "x: !!map {a: b}\n", {"x": {"a": "b"}}),
        )
        with tempfile.TemporaryDirectory() as directory:
            self.assert_policy_cases(pathlib.Path(directory) / "policy.yaml", cases)

    def test_policy_loader_nesting_cap_counts_open_collections(self) -> None:
        """Count the root and open collections, accept width, and diagnose excess depth by line."""
        nested: object = "v"
        for _ in range(31):
            nested = [nested]
        cases = (
            ("at-cap", "x: " + "[" * 31 + "v" + "]" * 31, {"x": nested}),
            (
                "one-past-cap",
                "x: [\n" + "[" * 31 + "v" + "]" * 32,
                "YAML nesting deeper than 32 at line 2 is not allowed",
            ),
            (
                "deep-input",
                "x: " + "[" * 1000 + "v" + "]" * 1000,
                "YAML nesting deeper than 32 at line 1 is not allowed",
            ),
            ("wide-input", "x: [" + ", ".join(["{}"] * 100) + "]", {"x": [{} for _ in range(100)]}),
        )
        with tempfile.TemporaryDirectory() as directory:
            self.assert_policy_cases(pathlib.Path(directory) / "policy.yaml", cases)

    def test_policy_loader_node_cap_counts_mapping_keys_and_sequence_items(self) -> None:
        """Accept 4,096 composed nodes and refuse 4,097, counting the root and mapping keys."""
        items = ["x"] * 4_091
        fault = "YAML document exceeds 4096 nodes"
        cases = (
            (
                "scalar-items-at-cap",
                "required_by_stage: {fix: [" + ", ".join(items) + "]}\n",
                {"required_by_stage": {"fix": items}},
            ),
            ("scalar-items-over-cap", "required_by_stage: {fix: [" + ", ".join([*items, "x"]) + "]}\n", fault),
            ("mapping-items-at-cap", "x: [" + ", ".join(["{}"] * 4_093) + "]", {"x": [{} for _ in range(4_093)]}),
            ("mapping-items-over-cap", "x: [" + ", ".join(["{}"] * 4_094) + "]", fault),
        )
        with tempfile.TemporaryDirectory() as directory:
            self.assert_policy_cases(pathlib.Path(directory) / "policy.yaml", cases)

    def test_policy_size_cap_is_65536_bytes(self) -> None:
        """Load a 65,536-byte policy and read one extra byte to detect overflow."""
        # Serialize the five outcome stages for the schema check below.
        entries = "".join(f"  {stage}: {required!r}\n" for stage, required in EXPECTED_REQUIRED_BY_STAGE.items())
        policy = ("required_by_stage:\n" + entries).encode("utf-8")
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
        """Refuse malformed schema values and YAML roots, and check missing-PyYAML outcomes."""
        stages = EXPECTED_REQUIRED_BY_STAGE
        planted_bad_policies: tuple[object, ...] = (
            None,
            {"required_by_stages": {"impl": [DISCOVER_SNIPPET], "fix": [DISCOVER_SNIPPET]}},
            {"required_by_stage": stages, "extra": 1},
            {"required_by_stage": {"impl": [DISCOVER_SNIPPET]}},
            {"required_by_stage": dict(stages, impl=["-m unittest tests."], fix=["-m unittest tests."])},
            {"required_by_stage": dict(stages, impl=DISCOVER_SNIPPET)},
            {"credential_stub_tests": []},
            {"required_by_stage": stages, "hot_paths": []},
            {"required_by_stage": stages, "credential_stub_tests": None},
            {"required_by_stage": stages, "credential_stub_tests": "tests/test_x.py"},
            {"required_by_stage": stages, "credential_stub_tests": ["tests.test_x"] * 33},
            {"required_by_stage": stages, "credential_stub_tests": [""]},
            {"required_by_stage": stages, "credential_stub_tests": ["x" * 201]},
            {"required_by_stage": stages, "credential_stub_tests": [1]},
        )
        # The tuple contains 14 malformed policies.
        for index, candidate in enumerate(planted_bad_policies):
            with self.subTest(index=index):
                self.assertTrue(policy_shape_faults(candidate))
        # Check two invalid entries.
        for invalid_entry in (1, ""):
            with self.subTest(invalid_entry=invalid_entry):
                candidate = {"required_by_stage": dict(stages, fix=[*stages["fix"], invalid_entry])}
                self.assertEqual(
                    policy_shape_faults(candidate),
                    ["required_by_stage.fix entries must be non-empty strings"],
                )
        self.assertEqual(policy_shape_faults([1]), ["policy root must be a dict, got list"])
        self.assertIn("requirements-test.txt", MISSING_YAML)
        with mock.patch.object(sys.modules[__name__], "yaml", None):
            self.assertEqual(_missing_yaml_outcome(LaneBriefPolicyTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(load_policy), MISSING_YAML)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "policy.yaml"
            # Check two sequence roots.
            for document in ("[]\n", "['1']\n"):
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
        stages = EXPECTED_REQUIRED_BY_STAGE
        trailing_snippet = [DISCOVER_SNIPPET + "x", DOC_OMITS_BEHAVIOUR]
        uppercase_snippet = [DISCOVER_SNIPPET.upper(), DOC_OMITS_BEHAVIOUR]
        uppercase_stage = {**stages, "FIX": stages["fix"]}
        del uppercase_stage["fix"]
        # Check eight cases for exact faults.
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
                {"required_by_stage": dict(stages, fix=[], impl=tuple(stages["impl"]))},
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
                {"required_by_stage": dict(stages, fix=uppercase_snippet)},
                [f"required_by_stage.fix must hold {DISCOVER_SNIPPET!r}, got {uppercase_snippet!r}"],
            ),
            (
                "uppercase stage",
                {"required_by_stage": uppercase_stage},
                ["required_by_stage keys must be {'audit', 'fix', 'impl', 'research', 'review'}, "
                 "got ['FIX', 'audit', 'impl', 'research', 'review']"],
            ),
            (
                "extra case variant of the root key",
                {"required_by_stage": stages, "REQUIRED_BY_STAGE": stages},
                ["top-level keys must be {'required_by_stage'} and optionally "
                 "{'credential_stub_tests', 'forbidden_by_stage'}, got ['REQUIRED_BY_STAGE', 'required_by_stage']"],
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
        stages = EXPECTED_REQUIRED_BY_STAGE
        accepted: tuple[list[str], ...] = (
            [],
            ["é"],
            ["tests/test_x.py"],
            ["tests.test_x"],
            ["tests.test_x"] * 32,
            ["x" * 200],
            ["é" * 200],
        )
        # Check seven accepted lists.
        for index, stubs in enumerate(accepted):
            with self.subTest(index=index):
                self.assertEqual(policy_shape_faults({"required_by_stage": stages, "credential_stub_tests": stubs}), [])
        self.assertEqual(
            policy_shape_faults({"required_by_stage": stages, "credential_stub_tests": ["é" * 201]}),
            ["credential_stub_tests entries must be non-empty strings up to 200 characters"],
        )

    def test_forbidden_shape_rejects_bad_tables(self) -> None:
        """Report exact faults for a non-mapping, excess stages, or a stage bullshift does not forbid."""
        required = EXPECTED_REQUIRED_BY_STAGE
        # Check four invalid tables.
        for forbidden, expected in (
            (None, "forbidden_by_stage must be a mapping"),
            (
                dict.fromkeys(range(9), [UNITTEST_ALLOWLIST_PATTERN]),
                "forbidden_by_stage must have at most 8 stages",
            ),
            (
                dict.fromkeys(range(8), [UNITTEST_ALLOWLIST_PATTERN]),
                "forbidden_by_stage stage 0 must be one of ['fix', 'impl']",
            ),
            (
                {"review": [UNITTEST_ALLOWLIST_PATTERN]},
                "forbidden_by_stage stage 'review' must be one of ['fix', 'impl']",
            ),
        ):
            with self.subTest(forbidden=forbidden):
                candidate = {"required_by_stage": required, "forbidden_by_stage": forbidden}
                self.assertEqual(policy_shape_faults(candidate), [expected])

    def test_forbidden_shape_rejects_bad_patterns(self) -> None:
        """Report exact faults for invalid list sizes, entries, regexes, or a missing allow-list pattern."""
        required = EXPECTED_REQUIRED_BY_STAGE
        invalid_list = "forbidden_by_stage.fix must be a list of 1 to 16 patterns"
        invalid_entry = "forbidden_by_stage.fix entries must be non-blank strings up to 200 characters"
        # Check ten invalid pattern lists.
        for entries, expected in (
            ((UNITTEST_ALLOWLIST_PATTERN,), invalid_list),
            ([], invalid_list),
            ([UNITTEST_ALLOWLIST_PATTERN] * 17, invalid_list),
            ([UNITTEST_ALLOWLIST_PATTERN, 1], invalid_entry),
            ([UNITTEST_ALLOWLIST_PATTERN, ""], invalid_entry),
            ([UNITTEST_ALLOWLIST_PATTERN, " \t"], invalid_entry),
            ([UNITTEST_ALLOWLIST_PATTERN, "é" * 201], invalid_entry),
            ([UNITTEST_ALLOWLIST_PATTERN, "("], "forbidden_by_stage.fix entry is not a valid regex: '('"),
            (
                [UNITTEST_ALLOWLIST_PATTERN, "x{99999999999999}"],
                "forbidden_by_stage.fix entry is not a valid regex: 'x{99999999999999}'",
            ),
            (["x"], f"forbidden_by_stage.fix must hold {UNITTEST_ALLOWLIST_PATTERN!r}"),
        ):
            with self.subTest(entries=entries):
                candidate = {"required_by_stage": required, "forbidden_by_stage": {"fix": entries}}
                self.assertEqual(policy_shape_faults(candidate), [expected])

    def test_forbidden_shape_accepts_boundary_patterns(self) -> None:
        """Accept both optional fields and a required pattern after other valid patterns."""
        policy = {
            "required_by_stage": EXPECTED_REQUIRED_BY_STAGE,
            "credential_stub_tests": [],
            "forbidden_by_stage": {
                "impl": [UNITTEST_ALLOWLIST_PATTERN],
                "fix": [UNITTEST_ALLOWLIST_PATTERN, *("é" * 200 for _ in range(15))],
            },
        }
        self.assertEqual(policy_shape_faults(policy), [])
        policy["forbidden_by_stage"]["fix"] = ["extra", UNITTEST_ALLOWLIST_PATTERN]
        self.assertEqual(policy_shape_faults(policy), [])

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
                if len(self) > 67:
                    raise AssertionError("oversized mapping key read")
                return iter(super().keys())

        stages = ObservedKeyDict(EXPECTED_REQUIRED_BY_STAGE)
        self.assertEqual(policy_shape_faults(ObservedKeyDict(required_by_stage=stages)), [])

        sample = sorted(str(key) for key in range(64))
        # Check four mapping sizes.
        for size, top_reads, stage_reads in ((66, [66], [66]), (67, [67], []), (68, [], []), (10_000, [], [])):
            oversized = ObservedKeyDict.fromkeys(range(size))
            # Check each size at the two schema levels.
            for position, candidate, expected, expected_reads in (
                (
                    "top",
                    oversized,
                    f"top-level keys must be {{'required_by_stage'}} and optionally "
                    f"{{'credential_stub_tests', 'forbidden_by_stage'}}, got {sample!r}",
                    top_reads,
                ),
                (
                    "stage",
                    {"required_by_stage": oversized},
                    f"required_by_stage keys must be {{'audit', 'fix', 'impl', 'research', 'review'}}, got {sample!r}",
                    stage_reads,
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
        # The fixture directory and the fixed case table each hold at most MAX_FIXTURES briefs.
        on_disk = sorted(path.name for path in bounded_paths)
        shared_names = [name for name, _, _ in FIXTURE_CASES]
        self.assertEqual(on_disk, sorted([*shared_names, HYPHENATED_STAGE_FIXTURE]))
        # Replay the fixture table, which contains fewer than MAX_FIXTURES entries.
        for name, expected_rc, expected in FIXTURE_CASES:
            with self.subTest(fixture=name):
                brief_text = _read_bounded_text(FIXTURES_DIR / name, MAX_BRIEF_BYTES)
                self.assertEqual(policy_verdict(policy, brief_text), (expected_rc, list(expected)))

    def test_unittest_one_line_allowlist_applies_to_impl_and_fix(self) -> None:
        """Replay each text case in fix and impl, and verify that review accepts every case."""
        policy = load_policy()
        # Replay three configured stages.
        for stage in ("fix", "impl", "review"):
            # Each stage replays all 47 entries in UNITTEST_FORM_CASES.
            for name, text, matched_text in UNITTEST_FORM_CASES:
                with self.subTest(stage=stage, case=name):
                    brief = f"task: {stage}\n{DOC_OMITS_BEHAVIOUR}\npython3 -I -B {DISCOVER_SNIPPET}\n{text}"
                    expected = (0, [])
                    if stage != "review" and matched_text is not None:
                        expected = (2, [stage, UNITTEST_ALLOWLIST_PATTERN, matched_text])
                    self.assertEqual(policy_verdict(policy, brief), expected)

    def test_discover_at_end_of_brief_requires_full_line(self) -> None:
        """Accept discovery at EOF without LF and refuse the incomplete command there."""
        policy = load_policy()
        brief = f"task: fix\n{DOC_OMITS_BEHAVIOUR}\npython3 -I {DISCOVER_SNIPPET}"
        self.assertEqual(policy_verdict(policy, brief), (0, []))
        self.assertEqual(
            policy_verdict(policy, brief.removesuffix(" -s tests")),
            (2, ["fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I -m unittest"]),
        )

    def test_forbidden_command_after_stage_scan_window_is_refused(self) -> None:
        """Refuse a command on line 21 even when discovery appears on line 2."""
        lines = ["task: fix", f"python3 -I -B {DISCOVER_SNIPPET}"]
        lines.append(DOC_OMITS_BEHAVIOUR)
        lines.extend(["context"] * 17)
        lines.append("python3 -I -m unittest tests.test_workflow_pins")
        self.assertEqual(
            policy_verdict(load_policy(), "\n".join(lines)),
            (2, ["fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I -m unittest"]),
        )

    def test_local_reader_preserves_hyphenated_stage(self) -> None:
        """Replay the hyphenated label locally because the launcher refuses it as unknown."""
        brief_text = _read_bounded_text(FIXTURES_DIR / HYPHENATED_STAGE_FIXTURE, MAX_BRIEF_BYTES)
        lines = brief_text.splitlines()[:STAGE_SCAN_LINES]
        task_line = next((line for line in lines if line.lstrip().startswith("task:")), "")
        match = STAGE_LINE_RE.fullmatch(task_line.strip())
        with self.subTest(check="stage reader"):
            self.assertEqual(match.group(1) if match is not None else None, "fix-fast")
        # The local replay applies no repository-policy requirements to `fix-fast`,
        # and the launcher refuses the unknown label with exit status 2.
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
        policy = load_policy()
        # Replay two malformed discovery strings.
        for snippet in (NEAR_MISS_SNIPPET, DOUBLE_SPACE_SNIPPET):
            with self.subTest(snippet=snippet):
                self.assertEqual(
                    policy_verdict(policy, f"task: fix\n{DOC_OMITS_BEHAVIOUR}\n{snippet}"),
                    (2, ["fix", UNITTEST_ALLOWLIST_PATTERN, "-m unittest"]),
                )

        for line_number in (STAGE_SCAN_LINES, STAGE_SCAN_LINES + 1):
            with self.subTest(line_number=line_number):
                brief = _read_bounded_text(FIXTURES_DIR / f"fix-task-line-{line_number}.md", MAX_BRIEF_BYTES)
                self.assertIn(DISCOVER_SNIPPET, brief)
                task_lines = [
                    (number, line.strip())
                    for number, line in enumerate(brief.splitlines()[:MAX_BRIEF_LINES], start=1)
                    if STAGE_LINE_RE.fullmatch(line.strip())
                ]
                self.assertEqual(task_lines, [(line_number, "task: fix")])
        ordered_policy = {"required_by_stage": {"fix": ["third-token", "second-token", "first-token"]}}
        self.assertEqual(
            policy_verdict(ordered_policy, "  task: fix  \nsecond-token\n"),
            (1, ["third-token", "first-token"]),
        )
        self.assertEqual(policy_verdict({}, "no task header anywhere\n"), (0, []))
        self.assertEqual(policy_verdict({"required_by_stage": {}}, "no task header anywhere\n"), (2, []))
        self.assertEqual(policy_verdict(ordered_policy, "task: FIX\n"), (0, []))
        self.assertEqual(policy_verdict({"REQUIRED_BY_STAGE": {"fix": [DISCOVER_SNIPPET]}}, "task: fix\n"), (0, []))
        self.assertEqual(policy_verdict(ordered_policy, "task: !fix\n"), (2, []))

    def test_numbered_stage_keeps_digit_and_underscore(self) -> None:
        """Apply the configured requirement for a task label containing a digit and underscore."""
        policy = {"required_by_stage": {"fix_2": [DISCOVER_SNIPPET]}}
        self.assertEqual(policy_verdict(policy, "task: fix_2\n"), (1, [DISCOVER_SNIPPET]))

    def test_forbidden_brief_size_applies_only_to_stages_with_patterns(self) -> None:
        """Accept 65,536 characters in fix and 65,537 in review, but refuse 65,537 in fix."""
        policy = load_policy()
        header = f"task: fix\n{DOC_OMITS_BEHAVIOUR}\npython3 -I {DISCOVER_SNIPPET}\n"
        at_cap = header + "é" * (65_536 - len(header))
        self.assertEqual(len(at_cap), 65_536)
        self.assertEqual(policy_verdict(policy, at_cap), (0, []))
        self.assertEqual(policy_verdict(policy, at_cap + "é"), (2, ["brief exceeds 65536 characters"]))
        review_header = f"task: review\n{DOC_OMITS_BEHAVIOUR}\n"
        review = review_header + "é" * (65_537 - len(review_header))
        self.assertEqual(len(review), 65_537)
        self.assertEqual(policy_verdict(policy, review), (0, []))

    def test_forbidden_matches_stop_at_first_pattern_in_config_order(self) -> None:
        """Report the first configured match, continuing past a pattern with no match."""
        brief = "task: fix\nmatch-earlier\nmatch-later"
        for first, second in (("match-later", "match-earlier"), ("match-earlier", "match-later")):
            with self.subTest(first=first):
                policy = {"forbidden_by_stage": {"fix": [first, second]}}
                self.assertEqual(policy_verdict(policy, brief), (2, ["fix", first, first]))
        policy = {"forbidden_by_stage": {"fix": ["absent", "blocked"]}}
        self.assertEqual(policy_verdict(policy, "task: fix\nblocked"), (2, ["fix", "blocked", "blocked"]))

    def test_forbidden_match_is_capped_at_120_characters(self) -> None:
        """Preserve a 120-character match and keep the first 120 characters of a longer match."""
        pattern = "é+"
        policy = {"forbidden_by_stage": {"fix": [pattern]}}
        for length in (120, 121):
            with self.subTest(length=length):
                brief = "task: fix\nprose " + "é" * length
                self.assertEqual(policy_verdict(policy, brief), (2, ["fix", pattern, "é" * 120]))
        pattern = "Aé+B"
        policy = {"forbidden_by_stage": {"fix": [pattern]}}
        brief = "task: fix\n" + "A" + "é" * 119 + "B"
        self.assertEqual(policy_verdict(policy, brief), (2, ["fix", pattern, "A" + "é" * 119]))

    def test_forbidden_only_policy_requires_a_resolved_task_header(self) -> None:
        """Refuse a missing task label even with only the forbidden table declared."""
        for stages in ({}, {"fix": [UNITTEST_ALLOWLIST_PATTERN]}):
            with self.subTest(stages=stages):
                policy = {"forbidden_by_stage": stages}
                self.assertEqual(policy_verdict(policy, "no task header\n"), (2, []))
                self.assertEqual(policy_verdict(policy, "task: fix\n"), (0, []))

    def test_forbidden_replay_accepts_launcher_outcome_stages(self) -> None:
        """Replay synthetic patterns for all five launcher outcome stages."""
        for stage in ("impl", "fix", "review", "audit", "research"):
            with self.subTest(stage=stage):
                policy = {"forbidden_by_stage": {stage: ["blocked-text"]}}
                brief = f"task: {stage}\nThe brief mentions blocked-text in prose.\n"
                self.assertEqual(policy_verdict(policy, brief), (2, [stage, "blocked-text", "blocked-text"]))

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
        brief = f"task: fix\n{DOC_OMITS_BEHAVIOUR}\npython3 -I {DISCOVER_SNIPPET}\n"
        at_cap = [DISCOVER_SNIPPET] * 63 + [DOC_OMITS_BEHAVIOUR]
        over_cap = [*at_cap, DISCOVER_SNIPPET]
        self.assertEqual(policy_shape_faults({"required_by_stage": dict(EXPECTED_REQUIRED_BY_STAGE, fix=at_cap)}), [])
        self.assertEqual(
            policy_shape_faults({"required_by_stage": dict(EXPECTED_REQUIRED_BY_STAGE, fix=over_cap)}),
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
        self.assertEqual(str(raised.exception), "BULLSHIFT_LANE_BRIEF_CHECKER='' must name a regular file")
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
        cases = {name: (rc, expected) for name, rc, expected in FIXTURE_CASES}
        with tempfile.TemporaryDirectory() as directory:
            checker = pathlib.Path(directory) / "checker.py"
            checker.write_text(
                "import pathlib\n"
                "import sys\n"
                "sys.stdout.reconfigure(newline='\\n')\n"
                "name = pathlib.Path(sys.argv[2]).name\n"
                f"rc, expected = {cases!r}[name]\n"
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
        """Accept silent success, exact missing and forbidden lines, and one generic refusal line."""
        faults = self._stub_checker_faults(STUB_DIAGNOSTICS)
        self.assertEqual(faults, [])

    def test_stub_diagnostic_uses_windows_path_separators(self) -> None:
        """Run the stub diagnostic with PureWindowsPath and compare the entire refusal line."""
        details = ("fix", UNITTEST_ALLOWLIST_PATTERN, "python3 -I -m unittest")
        script = (
            "import pathlib\n"
            "import sys\n"
            "pathlib.Path = pathlib.PureWindowsPath\n"
            "sys.stdout.reconfigure(newline='\\n')\n"
            f"rc, expected = 2, {details!r}\n"
            f"{STUB_DIAGNOSTICS}\n"
            "raise SystemExit(rc)\n"
        )
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-c", script, "required", r"C:\repo\brief.md", r"C:\repo"],
            capture_output=True,
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        expected = (
            rf"refusing: C:\repo\brief.md: stage fix forbids {UNITTEST_ALLOWLIST_PATTERN} "
            r"(forbidden_by_stage in C:\repo\.config\lane-brief.yaml): python3 -I -m unittest" "\n"
        )
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (2, expected.encode(), b""))

    def test_launcher_replay_requires_exact_missing_lines(self) -> None:
        """Reject rc-1 output with a missing newline, duplicate lines, or wrong text of either length."""
        # The fixed case table contains fewer than MAX_FIXTURES briefs.
        missing_cases = [(name, "\n".join(expected)) for name, rc, expected in FIXTURE_CASES if rc == 1]
        # Check five distinct ways to alter a missing-requirement diagnostic.
        for case, output, stdout_format in (
            ("missing newline", "print(*expected, sep='\\n', end='')", "{message}"),
            ("duplicated lines", "print(*expected, *expected, sep='\\n')", "{message}\n{message}\n"),
            ("wrong text", "print('wrong requirement')", "wrong requirement\n"),
            ("same-length wrong text", "print('?' * len('\\n'.join(expected)))", "{wrong_text}\n"),
            ("uppercase text", "print('\\n'.join(expected).upper())", "{uppercase_text}\n"),
        ):
            with self.subTest(case=case):
                faults = self._stub_checker_faults(STUB_DIAGNOSTICS.replace("print(*expected, sep='\\n')", output))
                expected_faults = []
                # The missing-requirement rows are a subset of FIXTURE_CASES.
                for name, message in missing_cases:
                    stdout = stdout_format.format(
                        message=message, wrong_text="?" * len(message), uppercase_text=message.upper()
                    ).encode()
                    expected_faults.append(f"{name}: rc=1 stdout={stdout!r} stderr=b''")
                self.assertEqual(faults, expected_faults)

    def test_launcher_replay_requires_exact_forbidden_line(self) -> None:
        """Reject an altered forbidden field or missing newline only on forbidden rows."""
        forbidden_rows = [name for name, rc, details in FIXTURE_CASES if rc == 2 and len(details) == 3]
        for original, replacement in (
            ("{sys.argv[2]}", "{name}"),
            ("{stage}", "wrong-stage"),
            ("{pattern}", "wrong-pattern"),
            ("{policy_path}", "."),
            ("{matched_text}", "wrong-match"),
            ("print(diagnostic)", "print(diagnostic, end='' if len(expected) == 3 else '\\n')"),
        ):
            with self.subTest(original=original):
                faults = self._stub_checker_faults(STUB_DIAGNOSTICS.replace(original, replacement))
                self.assertEqual([fault.partition(":")[0] for fault in faults], forbidden_rows)

    def test_launcher_replay_isolates_each_output_check(self) -> None:
        """Fault each check alone: stderr, exit status, rc-0 stdout, rc-2 line count and rc-2 prefix."""
        contract = STUB_DIAGNOSTICS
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
                contract.replace("refusing: ", "refused: "),
                [name for name, rc, _ in FIXTURE_CASES if rc == 2],
            ),
            (
                "rc-2 prefix missing space",
                contract.replace("refusing: ", "refusing:"),
                [name for name, rc, _ in FIXTURE_CASES if rc == 2],
            ),
            (
                "uppercase rc-2 prefix",
                contract.replace("refusing: ", "REFUSING: "),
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

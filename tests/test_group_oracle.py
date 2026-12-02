# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Differential PyYAML oracle tests for the workflow concurrency-group reader.

Soundness property: on every workflow text in `corpus()`, whenever
`test_required_triggers.group_faults` returns `[]`, `oracle_group_faults`
(backed by a duplicate-key-refusing `yaml.SafeLoader` subclass) returns `[]`
too, so no parsed top-level YAML `concurrency.group` value slips past the
expression check. Completeness property: on every text in `must_accept()`,
both `group_faults` and `oracle_group_faults` return `[]`.

This differential check guards the PR 25 review finding
(`wrong-assumption-or-unverified-claim`): YAML comments misread in the
concurrency-group reader (trailing `# ...` comments kept on plain scalars,
valid `>- # comment` folded headers refused, and `#` content lines inside
folded block scalars skipped as comments).
"""

from __future__ import annotations

import ast
import itertools
import pathlib
import sys
import unittest
from collections.abc import Callable, Hashable, Iterable
from typing import NamedTuple
from unittest import mock

try:
    from bounded_read import read_text_within
except ModuleNotFoundError:  # pragma: no cover
    from tests.bounded_read import read_text_within  # type: ignore[no-redef]

try:
    import test_required_triggers
except ModuleNotFoundError:  # pragma: no cover
    from tests import test_required_triggers  # type: ignore[no-redef]

try:
    from test_pin_oracle import MISSING_YAML, _missing_yaml_outcome
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_pin_oracle import MISSING_YAML, _missing_yaml_outcome  # type: ignore[no-redef]

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

GroupReader = Callable[[str, str], list[str]]

GOOD = test_required_triggers.GOOD
CONCURRENCY_LAYOUT = test_required_triggers.CONCURRENCY_LAYOUT
WORKFLOWS = test_required_triggers.ROOT / ".github" / "workflows"
TESTS_DIR = test_required_triggers.ROOT / "tests"
BOUNDED_READ_FILES = (
    TESTS_DIR / "bounded_read.py",
    TESTS_DIR / "test_renovate_preset.py",
    TESTS_DIR / "test_required_triggers.py",
    TESTS_DIR / "test_group_oracle.py",
)
FORBIDDEN_READ_ATTRS = frozenset({"read_text", "read_bytes", "open"})
READ_DEADLINE_S = 10.0
MAX_WORKFLOW_BYTES = 1024 * 1024
MAX_AST_NODES = 20_000
MAX_NODES = 10_000
MAX_TEXTS = 10_000

ORACLE_YAML_ERROR = "oracle.yml: invalid YAML"
ORACLE_DUPLICATE_KEY = "oracle.yml: duplicate YAML mapping key"
ORACLE_MERGE_KEY = "oracle.yml: YAML 1.1 << merge key is not supported"
ORACLE_MISSING_CONCURRENCY = "oracle.yml: missing top-level concurrency mapping"
ORACLE_MISSING_GROUP = "oracle.yml: missing concurrency group"
ORACLE_NON_STRING_GROUP = "oracle.yml: concurrency group is not a string"

K = "${{ github.event.pull_request.number }}-${{ github.event.pull_request.head.sha }}"
LITERAL_NUMBER = "${{ 'github.event.pull_request.number' }}-${{ github.event.pull_request.head.sha }}"
FORMAT_K = "${{ format('{0}-{1}', github.event.pull_request.number, github.event.pull_request.head.sha) }}"
VALUES = (K, "x", LITERAL_NUMBER, FORMAT_K)

CODEQL_CONCURRENCY = (
    "concurrency:\n"
    "  # One group per pull request number and head commit: a newer run for the\n"
    "  # same pull request head replaces the older one, an event for an older head\n"
    "  # cannot cancel the run of a newer one, and two pull requests from one head\n"
    "  # commit (to main and to an lts-* branch) keep their own runs. A push or\n"
    "  # scheduled run gets its own group, so every main commit gets its analysis\n"
    "  # (tests/test_required_triggers.py).\n"
    "  group: >-\n"
    "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
    "    github.event.pull_request.head.sha || github.run_id }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n"
)
REUSE_CONCURRENCY = (
    "concurrency:\n"
    "  # One group per pull request number and head commit: an event for an older\n"
    "  # head cannot cancel the run of a newer one, and two pull requests from one\n"
    "  # head commit keep their own runs (tests/test_required_triggers.py).\n"
    "  group: >-\n"
    "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
    "    github.event.pull_request.head.sha || github.run_id }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n"
)
SECRETS_CONCURRENCY = REUSE_CONCURRENCY

PLACEMENTS = (
    "concurrency:\n{entry}",
    "concurrency:\n# note\n{entry}",
    "concurrency:\n  # note\n{entry}",
    "concurrency:\n    # note\n{entry}",
    "concurrency:\n  cancel-in-progress: true\n{entry}",
    "concurrency:\n{entry}  cancel-in-progress: true\n",
    "concurrency: # note\n{entry}",
    "concurrency:\n  group: x\n{entry}",
    "concurrency:\n{entry}  group: x\n",
    "concurrency:\n{entry}concurrency:\n  group: x\n",
    "concurrency:\n{entry}'concurrency':\n  group: x\n",
    'concurrency:\n{entry}"\\x63oncurrency":\n  group: x\n',
    "concurrency:\n{entry}!!str &c concurrency:\n  group: x\n",
    "---\nconcurrency:\n{entry}",
    "? concurrency\n:\n{entry}",
    'run-name: "\nconcurrency:\n{entry}name: "\n',
    "name: a\nname: b\nconcurrency:\n{entry}",
    "name: a\n'name': b\nconcurrency:\n{entry}",
    "env:\n  A: 1\n  A: 2\nconcurrency:\n{entry}",
    "name: a: b\nconcurrency:\n{entry}",
    "env:\n  A: [x\nconcurrency:\n{entry}",
    'env:\n  A: "\nconcurrency:\n{entry}  B: "\n',
    "env:\n  A: [1, # ]\nconcurrency:\n{entry}",
    "env:\n  A: x\n    y: 1\nconcurrency:\n{entry}",
    "env:\n  SCRIPT: |-\n    concurrency:\n      group: x\nconcurrency:\n{entry}",
    "concurrency:\n  <<: {{group: x}}\n{entry}",
    "base: &b\n  group: x\nconcurrency:\n  <<: *b\n",
)


class PlantedCase(NamedTuple):
    """One planted concurrency-group test case with its reason and exact expected faults."""

    case_id: str
    text: str
    reason: str
    reader_faults: tuple[str, ...]
    oracle_faults: tuple[str, ...]


class PlantedCases(NamedTuple):
    """Named collection of planted concurrency-group cases P1 through P6."""

    P1: PlantedCase
    P2: PlantedCase
    P3: PlantedCase
    P4: PlantedCase
    P5: PlantedCase
    P6: PlantedCase


PLANTED = PlantedCases(
    P1=PlantedCase(
        case_id="p1",
        text=f"{GOOD}concurrency:\n  group: x # {K}\n",
        reason="plain group keeps trailing comment on main while YAML parses 'x'",
        reader_faults=(
            "p1.yml: concurrency group misses github.event.pull_request.number",
            "p1.yml: concurrency group misses github.event.pull_request.head.sha",
        ),
        oracle_faults=(
            "oracle.yml: concurrency group misses github.event.pull_request.number",
            "oracle.yml: concurrency group misses github.event.pull_request.head.sha",
        ),
    ),
    P2=PlantedCase(
        case_id="p2",
        text=f"{GOOD}concurrency:\n  group: >- # one per pull request\n    {K}\n",
        reason="folded header with trailing comment is valid YAML and holds both keys",
        reader_faults=(),
        oracle_faults=(),
    ),
    P3=PlantedCase(
        case_id="p3",
        text=f"{GOOD}concurrency:\n  group: '{LITERAL_NUMBER.replace(chr(39), chr(39) * 2)}'\n",
        reason="doubled single quotes in a single-quoted scalar decode to a literal, not an expression key",
        reader_faults=("p3.yml: concurrency group misses github.event.pull_request.number",),
        oracle_faults=("oracle.yml: concurrency group misses github.event.pull_request.number",),
    ),
    P4=PlantedCase(
        case_id="p4",
        text=f"{GOOD}concurrency:\n  group: >-\n    x\n  # c\n    {K}\n",
        reason="indent-2 comment ends the indent-4 folded scalar so the next indent-4 line fails YAML parsing",
        reader_faults=(
            f"p4.yml:15: {CONCURRENCY_LAYOUT}",
            "p4.yml: concurrency group misses github.event.pull_request.number",
            "p4.yml: concurrency group misses github.event.pull_request.head.sha",
        ),
        oracle_faults=(ORACLE_YAML_ERROR,),
    ),
    P5=PlantedCase(
        case_id="p5",
        text=f"{GOOD}concurrency:\n  group: {K}\nconcurrency:\n  group: x\n",
        reason="second top-level concurrency mapping is a duplicate key in YAML",
        reader_faults=(f"p5.yml:13: {CONCURRENCY_LAYOUT}",),
        oracle_faults=(ORACLE_DUPLICATE_KEY,),
    ),
    P6=PlantedCase(
        case_id="p6",
        text=f"{GOOD}concurrency:\n  group: x\n  group: {K}\n",
        reason="duplicate group key inside concurrency mapping is refused by YAML unique-key loading",
        reader_faults=(
            f"p6.yml:13: {CONCURRENCY_LAYOUT}",
            "p6.yml: concurrency group misses github.event.pull_request.number",
            "p6.yml: concurrency group misses github.event.pull_request.head.sha",
        ),
        oracle_faults=(ORACLE_DUPLICATE_KEY,),
    ),
)

_BaseConstructorError = yaml.constructor.ConstructorError if yaml is not None else ValueError
_BaseSafeLoader = yaml.SafeLoader if yaml is not None else object


class _DuplicateKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping repeats a key."""


class _MergeKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping uses the YAML 1.1 `<<` merge key."""


class _UniqueKeyLoader(_BaseSafeLoader):  # type: ignore[misc,valid-type]
    """PyYAML `SafeLoader` subclass that refuses merge keys, duplicate mapping keys, and oversized mappings."""

    def construct_mapping(self, node: object, deep: bool = False) -> dict[object, object]:
        """Construct a YAML mapping while rejecting merge, unhashable, oversized, or duplicate keys."""
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                None, None, f"expected a mapping node, but found {getattr(node, 'id', type(node))}",
                getattr(node, "start_mark", None),
            )
        if len(node.value) > MAX_NODES:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"mapping exceeds {MAX_NODES} entries", node.start_mark,
            )
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise _MergeKeyError(
                    "while constructing a mapping", node.start_mark,
                    "found unsupported YAML 1.1 '<<' merge key", key_node.start_mark,
                )
        self.flatten_mapping(node)
        if len(node.value) > MAX_NODES:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"mapping exceeds {MAX_NODES} entries", node.start_mark,
            )
        mapping: dict[object, object] = {}
        seen: set[tuple[type, object]] = set()
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, Hashable):
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark, "found unhashable key", key_node.start_mark
                )
            typed_key = (type(key), key)
            if typed_key in seen:
                raise _DuplicateKeyError(
                    "while constructing a mapping", node.start_mark, f"found duplicate key {key!r}", key_node.start_mark
                )
            seen.add(typed_key)
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def load_unique_yaml(text: str) -> object:
    """Load `text` with `_UniqueKeyLoader`, raising `AssertionError(MISSING_YAML)` when PyYAML is absent."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    return yaml.load(text, Loader=_UniqueKeyLoader)


def oracle_decoded_group(text: str) -> str | None:
    """Return the decoded string at `document['concurrency']['group']` via `_UniqueKeyLoader`, or `None`."""
    document = load_unique_yaml(text)
    if not isinstance(document, dict) or not isinstance(document.get("concurrency"), dict):
        return None
    group = document["concurrency"].get("group")
    return group if isinstance(group, str) else None


def oracle_group_faults(text: str) -> list[str]:
    """Load `text` with `_UniqueKeyLoader` and return YAML, merge-key, schema, or expression faults."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    try:
        document = load_unique_yaml(text)
    except _MergeKeyError:
        return [ORACLE_MERGE_KEY]
    except _DuplicateKeyError:
        return [ORACLE_DUPLICATE_KEY]
    except yaml.YAMLError:
        return [ORACLE_YAML_ERROR]
    if not isinstance(document, dict) or not isinstance(document.get("concurrency"), dict):
        return [ORACLE_MISSING_CONCURRENCY]
    concurrency = document["concurrency"]
    if "group" not in concurrency:
        return [ORACLE_MISSING_GROUP]
    group = concurrency["group"]
    if not isinstance(group, str):
        return [ORACLE_NON_STRING_GROUP]
    return test_required_triggers.group_expression_faults(group, "oracle.yml")


def _read_text(path: pathlib.Path) -> str:
    """Read `path` within `READ_DEADLINE_S` seconds and at most `MAX_WORKFLOW_BYTES` bytes."""
    return read_text_within(path, deadline_s=READ_DEADLINE_S, max_bytes=MAX_WORKFLOW_BYTES)


def _raw_read_calls_in_source(source: str, filename: str) -> list[tuple[int, str]]:
    """Return `(lineno, call_label)` pairs for raw `read_text`, `read_bytes`, `open(`, or `.open(` calls."""
    tree = ast.parse(source, filename=filename)
    nodes = list(itertools.islice(ast.walk(tree), MAX_AST_NODES + 1))
    if len(nodes) > MAX_AST_NODES:
        raise ValueError(f"{filename}: AST exceeds {MAX_AST_NODES} nodes")
    hits: list[tuple[int, str]] = []
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_READ_ATTRS:
            hits.append((node.lineno, f"{node.func.id}("))
        elif isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_READ_ATTRS:
            hits.append((node.lineno, f".{node.func.attr}("))
    return sorted(hits)


def unbounded_read_faults(paths: Iterable[pathlib.Path] = BOUNDED_READ_FILES) -> list[str]:
    """Return `file:line` faults for raw file-read calls outside `bounded_read.py`."""
    faults: list[str] = []
    for path in paths:
        calls = _raw_read_calls_in_source(_read_text(path), path.name)
        if path.name == "bounded_read.py":
            continue
        for lineno, label in calls:
            faults.append(f"{path.name}:{lineno}: raw {label} call outside bounded_read.py")
    return faults


def _group_entries(value: str) -> tuple[str, ...]:
    """Render all corpus `group:` line shapes for one candidate `value`."""
    sq = value.replace("'", "''")
    escaped = value.replace("$", r"\x24", 1) if "$" in value else r"\x78"
    return (
        f"  group: {value}\n",
        f"  group: {value} # note\n",
        f"  group: {value} # {K}\n",
        f"  group: '{sq}'\n",
        f"  group: '{sq}' # note\n",
        f'  group: "{value}"\n',
        f'  group: "{escaped}"\n',
        f"  group: >-\n    {value}\n",
        f"  group: >\n    {value}\n",
        f"  group: >- # note\n    {value}\n",
        f"  group: > # {K}\n    {value}\n",
        f"  group: >+\n    {value}\n",
        f"  group: >2-\n    {value}\n",
        f"  group: |-\n    {value}\n",
        f"  group: >-\n    # {value}\n",
        f"  group: >-\n    x\n    # {value}\n",
        f"  group: >-\n    x\n\n    {value}\n",
        f"  group: >-\n    x\n\n\n    {value}\n",
        f"  group: >-\n\n    {value}\n",
        f'  group: >-\n    {value}\n\n    # ${{{{ "x" }}}}\n',
        f"  group: >-\n    x\n\n    # {value}\n",
        f"  group: >-\n    x\n      {value}\n",
        f"  group: >-\n      {value}\n",
        f"  group: >-\n    {value}\n    \tz\n",
        f"  group: >-\n    \t{value}\n",
        f"  group: >-\n    x\n  \n    {value}\n",
        f"  group: >-\n    x\n    \n    {value}\n",
        f"  group: >-\n    x\n      \n    {value}\n",
        f"  group: >-\n    x\n  # note\n    {value}\n",
        f"  group: x\n    {value}\n",
        f"  group: &g {value}\n",
        f"  group: !!str {value}\n",
        f"  'group': {value}\n",
        f'  !!str &k "\\x67roup": {value}\n',
        f"  group:\n    nested: {value}\n",
    )


def _extra_corpus_texts() -> tuple[str, ...]:
    """Return fixed G1-G4 workflow shapes including end-of-text chomping, split expressions, and control chars."""
    split_blank = (
        f"{GOOD}concurrency:\n  group: >-\n"
        "    ${{ github.event.pull_request.number }}-${{\n\n"
        "    github.event.pull_request.head.sha }}\n"
    )
    split_more_indented = (
        f"{GOOD}concurrency:\n  group: >-\n"
        "    ${{ github.event.pull_request.number }}-${{\n"
        "      github.event.pull_request.head.sha }}\n"
    )
    eof_shapes = tuple(
        f"{GOOD}concurrency:\n  group: {header}\n    {value}{ending}"
        for header in (">", ">-")
        for value in VALUES
        for ending in ("\n", "")
    )
    bad_chars = tuple(
        f"{GOOD}concurrency:\n  group: {K}{bad}z\n"
        for bad in ("\x01", "\x07", "\v", "\r", "\x85", "\u2028", "\u2029", "\ufeff")
    ) + (f"{GOOD}concurrency:\n  group: >-\n    {K}\x07\n",)
    merges = (
        f"{GOOD}concurrency:\n  <<: {{group: x}}\n  group: {K}\n",
        f"{GOOD}base: &b\n  group: {K}\nconcurrency:\n  <<: *b\n",
    )
    return (split_blank, split_more_indented, *eof_shapes, *bad_chars, *merges)


def corpus() -> list[str]:
    """Generate a bounded corpus of `GOOD + block` concurrency-group and whole-workflow shapes."""
    forms = tuple(entry for value in VALUES for entry in _group_entries(value))
    texts: list[str] = []
    for entry, placement in itertools.product(forms, PLACEMENTS):
        if len(texts) >= MAX_TEXTS:
            raise ValueError(f"corpus exceeds {MAX_TEXTS} texts")
        texts.append(GOOD + placement.format(entry=entry))
    for extra in _extra_corpus_texts():
        if len(texts) >= MAX_TEXTS:
            raise ValueError(f"corpus exceeds {MAX_TEXTS} texts")
        texts.append(extra)
    return texts


def disagreements(texts: Iterable[str], read: GroupReader | None = None) -> list[str]:
    """Return every text in `texts` where `read` returns `[]` while `oracle_group_faults` is non-empty."""
    active = test_required_triggers.group_faults if read is None else read
    found: list[str] = []
    for index, text in enumerate(texts):
        if index >= MAX_TEXTS:
            raise ValueError(f"corpus exceeds {MAX_TEXTS} texts")
        if not active(text, f"corpus-{index}.yml") and oracle_group_faults(text):
            found.append(text)
    return found


def must_accept() -> list[str]:
    """Return explicit valid workflow texts that both `group_faults` and `oracle_group_faults` must accept."""
    sq_format = FORMAT_K.replace("'", "''")
    blocks = (
        CODEQL_CONCURRENCY,
        REUSE_CONCURRENCY,
        SECRETS_CONCURRENCY,
        f"concurrency:\n  group: >- # note\n    {K}\n",
        f"concurrency:\n  group: > # note\n    {K}\n",
        f"concurrency:\n  group: {K} # note\n",
        f"concurrency:\n  group: '{K}' # note\n",
        f"concurrency:\n  group: '{sq_format}' # note\n",
        f'concurrency:\n  group: "{K}"\n',
        f"concurrency:\n  group: >-\n    # {K}\n",
        f"concurrency: # note\n  group: {K}\n",
        f"concurrency:\n# indent 0 note\n  group: {K}\n",
        f"concurrency:\n    # indent 4 note\n  group: {K}\n",
        f"concurrency:\n# indent 0 note\n    # indent 4 note\n  group: {K}\n",
        f"concurrency:\n  cancel-in-progress: true\n  group: {K}\n",
        f"concurrency:\n  group: >-\n    x\n\n    {K}\n",
        f"concurrency:\n  group: >-\n    x\n\n\n    {K}\n",
        f"concurrency:\n  group: >-\n\n    {K}\n",
        f"concurrency:\n  group: >-\n    x\n      {K}\n",
        f"concurrency:\n  group: >-\n    {K}\n    \tz\n",
        f"concurrency:\n  group: >-\n    x\n  \n    {K}\n",
        f"concurrency:\n  group: >-\n    x\n    \n    {K}\n",
        f"concurrency:\n  group: >\n    {K}",
        f"concurrency:\n  group: >-\n    {K}",
        f"env:\n  SCRIPT: |-\n    concurrency:\n      group: x\nconcurrency:\n  group: {K}\n",
    )
    return [GOOD + block for block in blocks]


class GroupOracleTest(unittest.TestCase):
    """Differential checks comparing `test_required_triggers.group_faults` against PyYAML."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail with `AssertionError(MISSING_YAML)` rather than skipping when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_corpus_has_no_disagreements(self) -> None:
        """On every corpus text, `group_faults == []` implies `oracle_group_faults == []` and equal decoded groups."""
        texts = corpus()
        accepted = refused = oracle_refused = 0
        group_mismatches: list[tuple[int, str | None, str | None]] = []
        for index, text in enumerate(texts):
            reader_faults = test_required_triggers.group_faults(text, f"corpus-{index}.yml")
            oracle_faults = oracle_group_faults(text)
            if reader_faults:
                refused += 1
            else:
                accepted += 1
            if oracle_faults:
                oracle_refused += 1
            if not reader_faults and not oracle_faults:
                reader_group, layout_faults = test_required_triggers.concurrency_group(
                    text.splitlines(), f"corpus-{index}.yml", final_newline=text.endswith("\n")
                )
                yaml_group = oracle_decoded_group(text)
                if layout_faults or reader_group != yaml_group:
                    group_mismatches.append((index, reader_group, yaml_group))
        self.assertEqual(disagreements(texts), [])
        self.assertEqual(group_mismatches, [])
        self.assertGreater(accepted, 0)
        self.assertGreater(refused, 0)
        self.assertGreater(oracle_refused, 0)

    def test_must_accept_passes_both_readers(self) -> None:
        """Every text in `must_accept()` and the three repository workflows give `[]` from both readers."""
        verbatim_pairs = (
            ("codeql.yml", CODEQL_CONCURRENCY),
            ("reuse.yml", REUSE_CONCURRENCY),
            ("secrets.yml", SECRETS_CONCURRENCY),
        )
        for filename, block in verbatim_pairs:
            workflow_text = _read_text(WORKFLOWS / filename)
            with self.subTest(workflow=filename):
                self.assertIn(block, workflow_text)
                self.assertEqual(test_required_triggers.group_faults(workflow_text, filename), [])
                self.assertEqual(oracle_group_faults(workflow_text), [])
        for index, text in enumerate(must_accept()):
            with self.subTest(index=index):
                self.assertEqual(test_required_triggers.group_faults(text, f"accept-{index}.yml"), [])
                self.assertEqual(oracle_group_faults(text), [])
                reader_group, _ = test_required_triggers.concurrency_group(
                    text.splitlines(), f"accept-{index}.yml", final_newline=text.endswith("\n")
                )
                self.assertEqual(reader_group, oracle_decoded_group(text))

    def test_repository_workflows_are_valid_unique_key_yaml_and_match_decoded_group(self) -> None:
        """Every `workflow_files()` workflow loads with `_UniqueKeyLoader` and decodes the same group in both readers."""
        files = test_required_triggers.workflow_files()
        self.assertGreater(len(files), 0)
        for path in files:
            text = _read_text(path)
            with self.subTest(workflow=path.name):
                document = load_unique_yaml(text)
                self.assertIsInstance(document, dict)
                reader_group, faults = test_required_triggers.concurrency_group(
                    text.splitlines(), path.name, final_newline=text.endswith("\n")
                )
                self.assertEqual(faults, [])
                self.assertEqual(reader_group, oracle_decoded_group(text))

    def test_test_modules_use_bounded_reads_only(self) -> None:
        """`bounded_read.py` holds `.open(`, and the three test modules hold no raw file-read calls."""
        self.assertTrue(_raw_read_calls_in_source(_read_text(TESTS_DIR / "bounded_read.py"), "bounded_read.py"))
        self.assertEqual(unbounded_read_faults(), [])
        sample = "p.read_text()\np.read_bytes()\nopen('x')\np.open()\n"
        self.assertEqual(
            _raw_read_calls_in_source(sample, "planted.py"),
            [(1, ".read_text("), (2, ".read_bytes("), (3, "open("), (4, ".open(")],
        )

    def test_planted_cases(self) -> None:
        """Planted cases P1 and P3-P6 are refused with exact fault lists by both readers; P2 is accepted by both."""
        for case in PLANTED:
            with self.subTest(case=case.case_id, reason=case.reason):
                self.assertEqual(
                    test_required_triggers.group_faults(case.text, f"{case.case_id}.yml"),
                    list(case.reader_faults),
                )
                self.assertEqual(oracle_group_faults(case.text), list(case.oracle_faults))

    def test_oracle_self_checks(self) -> None:
        """`oracle_group_faults` reports exact fault lists for YAML errors, duplicate keys, schema, and good text."""
        self.assertEqual(oracle_group_faults(": :\n"), [ORACLE_YAML_ERROR])
        self.assertEqual(oracle_group_faults("on: push\n---\nconcurrency:\n  group: x\n"), [ORACLE_YAML_ERROR])
        self.assertEqual(
            oracle_group_faults(f"{GOOD}concurrency:\n  group: x\n  group: {K}\n"),
            [ORACLE_DUPLICATE_KEY],
        )
        self.assertEqual(
            oracle_group_faults(f"{GOOD}concurrency:\n  group: {K}\n'concurrency':\n  group: x\n"),
            [ORACLE_DUPLICATE_KEY],
        )
        self.assertEqual(
            oracle_group_faults(f"{GOOD}concurrency:\n  <<: {{group: x}}\n  group: {K}\n"),
            [ORACLE_MERGE_KEY],
        )
        self.assertEqual(
            oracle_group_faults(f"{GOOD}base: &b\n  group: {K}\nconcurrency:\n  <<: *b\n"),
            [ORACLE_MERGE_KEY],
        )
        self.assertEqual(oracle_group_faults(GOOD), [ORACLE_MISSING_CONCURRENCY])
        self.assertEqual(oracle_group_faults(f"concurrency: {K}\n"), [ORACLE_MISSING_CONCURRENCY])
        self.assertEqual(
            oracle_group_faults(f"{GOOD}concurrency:\n  cancel-in-progress: true\n"),
            [ORACLE_MISSING_GROUP],
        )
        self.assertEqual(oracle_group_faults(f"{GOOD}concurrency:\n  group: 1\n"), [ORACLE_NON_STRING_GROUP])
        self.assertEqual(oracle_group_faults(f"{GOOD}concurrency:\n  group: [x]\n"), [ORACLE_NON_STRING_GROUP])
        self.assertEqual(oracle_group_faults(f"{GOOD}concurrency:\n  group:\n"), [ORACLE_NON_STRING_GROUP])
        self.assertEqual(
            oracle_group_faults(f"{GOOD}concurrency:\n  group: x\n"),
            [
                "oracle.yml: concurrency group misses github.event.pull_request.number",
                "oracle.yml: concurrency group misses github.event.pull_request.head.sha",
            ],
        )
        self.assertEqual(oracle_group_faults(f"{GOOD}concurrency:\n  group: {K}\n"), [])
        with mock.patch.object(sys.modules[__name__], "MAX_NODES", 2):
            self.assertEqual(oracle_group_faults("a: 1\nb: 2\nc: 3\n"), [ORACLE_YAML_ERROR])
        with mock.patch.object(sys.modules[__name__], "MAX_TEXTS", 2):
            with self.assertRaisesRegex(ValueError, r"^corpus exceeds 2 texts$"):
                corpus()
            with self.assertRaisesRegex(ValueError, r"^corpus exceeds 2 texts$"):
                disagreements(["a", "b", "c"])

    def test_missing_yaml_fails_without_skipping(self) -> None:
        """When PyYAML is absent, `setUpClass` and `oracle_group_faults` fail with `MISSING_YAML` rather than skip."""
        with mock.patch.object(sys.modules[__name__], "yaml", None):
            self.assertEqual(_missing_yaml_outcome(GroupOracleTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(lambda: oracle_group_faults(GOOD)), MISSING_YAML)


if __name__ == "__main__":
    unittest.main()

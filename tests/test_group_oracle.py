# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the closed group grammar, shared YAML loader and bounded reads."""

from __future__ import annotations

import _thread
import ast
import copy
import datetime
import errno
import itertools
import math
import os
import pathlib
import runpy
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from threading import BoundedSemaphore
from typing import NamedTuple
from unittest import mock

try:
    import bounded_read
    import unique_yaml
    from bounded_read_assertions import assert_regular_file_refusal
    from test_pin_oracle import MISSING_YAML, _missing_yaml_outcome
    from test_required_triggers import (
        GOOD, GROUP_TEMPLATE_FAULT, K, ROOT, _read_workflow_text, group_faults, workflow_files,
    )
    from unique_yaml import YAMLError, load_unique_yaml, yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests import bounded_read  # type: ignore[no-redef]
    from tests import unique_yaml  # type: ignore[no-redef]
    from tests.bounded_read_assertions import assert_regular_file_refusal  # type: ignore[no-redef]
    from tests.test_pin_oracle import MISSING_YAML, _missing_yaml_outcome  # type: ignore[no-redef]
    from tests.test_required_triggers import (  # type: ignore[no-redef]
        GOOD, GROUP_TEMPLATE_FAULT, K, ROOT, _read_workflow_text, group_faults, workflow_files,
    )
    from tests.unique_yaml import YAMLError, load_unique_yaml, yaml  # type: ignore[no-redef]

WORKFLOWS = ROOT / ".github" / "workflows"
TESTS_DIR = ROOT / "tests"
BOUNDED_READ_FILES = (
    TESTS_DIR / "bounded_read.py",
    TESTS_DIR / "test_renovate_preset.py",
    TESTS_DIR / "test_required_triggers.py",
    TESTS_DIR / "test_group_oracle.py",
    TESTS_DIR / "unique_yaml.py",
)
FORBIDDEN_READ_ATTRS = frozenset({"read_text", "read_bytes", "open"})
MAX_AST_NODES = 20_000

LITERAL_NUMBER = "${{ 'github.event.pull_request.number' }}-${{ github.event.pull_request.head.sha }}"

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


class PlantedCase(NamedTuple):
    """One planted group workflow and its required diagnostic fragments."""

    case_id: str
    text: str
    expected: tuple[str, ...]


PLANTED = (
    PlantedCase(
        "p1",
        f"{GOOD}concurrency:\n  group: x # {K}\n",
        (GROUP_TEMPLATE_FAULT,),
    ),
    PlantedCase("p2", f"{GOOD}concurrency:\n  group: >- # one per pull request\n    {K}\n", ()),
    PlantedCase(
        "p3",
        f"{GOOD}concurrency:\n  group: '{LITERAL_NUMBER.replace(chr(39), chr(39) * 2)}'\n",
        (GROUP_TEMPLATE_FAULT,),
    ),
    PlantedCase("p4", f"{GOOD}concurrency:\n  group: >-\n    x\n  # c\n    {K}\n", ("invalid YAML",)),
    PlantedCase(
        "p5", f"{GOOD}concurrency:\n  group: {K}\nconcurrency:\n  group: x\n", ("duplicate YAML mapping key",)
    ),
    PlantedCase("p6", f"{GOOD}concurrency:\n  group: x\n  group: {K}\n", ("duplicate YAML mapping key",)),
)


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


def unbounded_read_faults() -> list[str]:
    """Return `file:line` faults for raw file-read calls outside `bounded_read.py`."""
    faults: list[str] = []
    for path in BOUNDED_READ_FILES:
        calls = _raw_read_calls_in_source(_read_workflow_text(path), path.name)
        if path.name == "bounded_read.py":
            continue
        for lineno, label in calls:
            faults.append(f"{path.name}:{lineno}: raw {label} call outside bounded_read.py")
    return faults


def must_accept() -> list[str]:
    """Return explicit valid workflow texts that the group check must accept."""
    blocks = (
        f"concurrency:\n  group: >- # note\n    {K}\n",
        f"concurrency:\n  group: {K} # note\n",
        f"concurrency:\n  group: '{K}' # note\n",
        f'concurrency:\n  group: "{K}"\n',
        f"concurrency: # note\n  group: {K}\n",
        f"concurrency:\n# indent 0 note\n  group: {K}\n",
        f"concurrency:\n    # indent 4 note\n  group: {K}\n",
        f"concurrency:\n# indent 0 note\n    # indent 4 note\n  group: {K}\n",
        f"concurrency:\n  cancel-in-progress: true\n  group: {K}\n",
        f"concurrency:\n  group: >\n    {K}",
        f"concurrency:\n  group: >-\n    {K}",
        f"env:\n  SCRIPT: |-\n    concurrency:\n      group: x\nconcurrency:\n  group: {K}\n",
    )
    return [GOOD + block for block in blocks]


class GroupOracleTest(unittest.TestCase):
    """Regression cases for the shared YAML loader and group checks."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail with the install hint when PyYAML is absent."""
        if unique_yaml.yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_explicit_workflow_groups_are_accepted(self) -> None:
        """Accept each supported group in the acceptance corpus."""
        for index, text in enumerate(must_accept()):
            with self.subTest(index=index):
                self.assertEqual(group_faults(text, f"accept-{index}.yml"), [])

    def test_folded_groups_refuse_literal_prefixes(self) -> None:
        """A folded group with decoded characters before the template receives the template fault."""
        for prefix in ("    # ", "    x\n\n    ", "    x\n\n\n    ", "\n    ", "    x\n      ",
                       "    \tz\n    ", "    x\n  \n    ", "    x\n    \n    "):
            with self.subTest(prefix=prefix):
                text = f"{GOOD}concurrency:\n  group: >-\n{prefix}{K}\n"
                self.assertEqual(group_faults(text, "bad.yml"), [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_repository_workflow_fallbacks_are_accepted(self) -> None:
        """Match decoded live and comment-edited groups, and detect a changed decoded value."""
        verbatim_pairs = (
            ("codeql.yml", CODEQL_CONCURRENCY),
            ("reuse.yml", REUSE_CONCURRENCY),
            ("secrets.yml", SECRETS_CONCURRENCY),
            ("pr-body.yml", REUSE_CONCURRENCY),
        )
        for filename, block in verbatim_pairs:
            with self.subTest(workflow=filename):
                workflow_text = _read_workflow_text(WORKFLOWS / filename)
                comment_edit = workflow_text.replace("concurrency:\n", "concurrency:\n  # Edited comment.\n", 1)
                expected_group = load_unique_yaml(block)["concurrency"]["group"]
                different = block.replace("github.run_id", "GITHUB.RUN_ID", 1)
                for text, matches_fixture in ((workflow_text, True), (comment_edit, True), (different, False)):
                    actual_group = load_unique_yaml(text)["concurrency"]["group"]
                    self.assertEqual(actual_group == expected_group, matches_fixture, actual_group)
                    self.assertEqual(group_faults(text, filename), [])

    def test_repository_workflows_are_valid_unique_key_yaml(self) -> None:
        """Load every repository workflow with the shared loader and require a mapping."""
        files = workflow_files()
        self.assertGreater(len(files), 0)
        for path in files:
            with self.subTest(workflow=path.name):
                self.assertIsInstance(load_unique_yaml(_read_workflow_text(path)), dict)

    def test_test_modules_use_bounded_reads_only(self) -> None:
        """Require bounded reads in the audited modules and verify the raw-read detector on planted calls."""
        self.assertTrue(_raw_read_calls_in_source(bounded_read._READER, "bounded_read.py child"))
        self.assertEqual(unbounded_read_faults(), [])
        sample = "p.read_text()\np.read_bytes()\nopen('x')\np.open()\n"
        self.assertEqual(
            _raw_read_calls_in_source(sample, "planted.py"),
            [(1, ".read_text("), (2, ".read_bytes("), (3, "open("), (4, ".open(")],
        )

    def test_planted_cases(self) -> None:
        """Require named faults from p1 and p3-p6 and accept the folded p2."""
        for case in PLANTED:
            name = f"{case.case_id}.yml"
            with self.subTest(case=case.case_id):
                faults = group_faults(case.text, name)
                self.assertEqual(len(faults), len(case.expected), faults)
                for fault, expected in zip(faults, case.expected):
                    self.assertTrue(fault.startswith(f"{name}: "), fault)
                    self.assertIn(expected, fault)

    def test_group_yaml_and_schema_faults(self) -> None:
        """Replay malformed documents, duplicate and merge keys, and missing or wrongly typed group fields."""
        cases = (
            (": :\n", "invalid YAML"),
            ("on: push\n---\nconcurrency:\n  group: x\n", "invalid YAML"),
            (f"{GOOD}concurrency:\n  group: x\n  group: {K}\n", "duplicate YAML mapping key"),
            (f"{GOOD}concurrency:\n  group: {K}\n'concurrency':\n  group: x\n", "duplicate YAML mapping key"),
            (f"{GOOD}concurrency:\n  <<: {{group: x}}\n  group: {K}\n", "merge key"),
            (f"{GOOD}base: &b\n  group: {K}\nconcurrency:\n  <<: *b\n", "YAML anchors are unsupported"),
            (GOOD, "missing top-level concurrency"),
            (f"{GOOD}concurrency:\n  cancel-in-progress: true\n", "missing concurrency group"),
            (f"{GOOD}concurrency:\n  group: 1\n", "concurrency group is not a string"),
            (f"{GOOD}concurrency:\n  group: [x]\n", "concurrency group is not a string"),
            (f"{GOOD}concurrency:\n  group:\n", "concurrency group is not a string"),
        )
        for text, reason in cases:
            with self.subTest(text=text):
                faults = group_faults(text, "oracle.yml")
                self.assertEqual(len(faults), 1, faults)
                self.assertTrue(faults[0].startswith("oracle.yml: "), faults)
                self.assertIn(reason, faults[0])
        self.assertEqual(
            group_faults(f"{GOOD}concurrency:\n  group: x\n", "oracle.yml"),
            [f"oracle.yml: {GROUP_TEMPLATE_FAULT}"],
        )
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}\n", "oracle.yml"), [])

    def test_loader_refuses_unhashable_keys_and_oversized_mappings(self) -> None:
        """Refuse a list key and a mapping above the bound; accept a mapping exactly at the bound."""
        with self.assertRaises(YAMLError) as raised:
            load_unique_yaml("? [main]\n: value\n")
        self.assertEqual(
            [line for line in str(raised.exception).splitlines() if not line.startswith(" ")],
            ["while constructing a mapping", "found unhashable key"],
        )
        with mock.patch.object(unique_yaml, "MAX_NODES", 2):
            self.assertEqual(load_unique_yaml("a: 1\nb: 2\n"), {"a": 1, "b": 2})
            with self.assertRaises(YAMLError) as raised:
                load_unique_yaml("a: 1\nb: 2\nc: 3\n")
            self.assertEqual(str(raised.exception).splitlines()[1], "mapping exceeds 2 entries")

    def test_loader_refuses_tags_outside_allow_list(self) -> None:
        """Refuse each specialized or local tag before any of its children are constructed."""
        cases = (
            ("!!omap [{a: 1}]", "omap"),
            ("!!omap [!!str {a: 1}]", "omap"),
            ("!!omap [{true: a}, {1: b}]", "omap"),
            ("!!pairs [{a: 1}]", "pairs"),
            ("!!set {a: null}", "set"),
            ("!!binary YQ==", "binary"),
            ("!!timestamp 2026-12-02", "timestamp"),
            ("!!merge '<<'", "merge"),
            ("!!value '='", "value"),
            ("!local scalar", "!local"),
        )
        for source, tag in cases:
            with self.subTest(source=source):
                full_tag = tag if tag.startswith("!") else f"tag:yaml.org,2002:{tag}"
                self.assertEqual(group_faults(f"v: {source}", "tag.yml"),
                                 [f"tag.yml: invalid YAML: unsupported YAML tag {full_tag!r}"])

    def test_collection_tags_are_checked_before_child_scalar_construction(self) -> None:
        """Only a collection with a valid tag reaches its integer child."""
        constructors = unique_yaml._UniqueKeyLoader.yaml_constructors
        integer = unique_yaml.TAG_PREFIX + "int"
        cases = (
            ("!!seq [1]", [1], None),
            ("!!map {n: 1}", {"n": 1}, None),
            ("!local [1]", None, "unsupported YAML tag '!local'"),
            ("!local {n: 1}", None, "unsupported YAML tag '!local'"),
            ("!!map [1]", None, "expected a mapping node, but found sequence"),
        )
        for value, expected, problem in cases:
            with self.subTest(value=value), mock.patch.dict(constructors):
                construct_int = mock.Mock(wraps=constructors[integer])
                constructors[integer] = construct_int
                if problem is None:
                    self.assertEqual(load_unique_yaml(f"v: {value}"), {"v": expected})
                    self.assertGreater(construct_int.call_count, 0)
                else:
                    with self.assertRaises(YAMLError) as raised:
                        load_unique_yaml(f"v: {value}")
                    self.assertEqual(raised.exception.problem, problem)
                    self.assertEqual(raised.exception.problem_mark.line + 1, 1)
                    construct_int.assert_not_called()

    def test_collection_size_is_checked_before_plain_scalar_construction(self) -> None:
        """Construct an integer at the entry limit and construct none in oversized collections."""
        constructors = unique_yaml._UniqueKeyLoader.yaml_constructors
        integer = unique_yaml.TAG_PREFIX + "int"
        count = mock.Mock(wraps=constructors[integer])
        with mock.patch.object(unique_yaml, "MAX_NODES", 1), mock.patch.dict(constructors, {integer: count}):
            with self.subTest(source="[1]"):
                self.assertEqual(load_unique_yaml("[1]"), [1])
                self.assertEqual(count.call_count, 1)
            for source, problem in (("[1, 2]", "sequence exceeds 1 entries"),
                                    ("{a: 1, b: 2}", "mapping exceeds 1 entries")):
                with self.subTest(source=source):
                    count.reset_mock()
                    with self.assertRaises(YAMLError) as raised:
                        load_unique_yaml(source)
                    self.assertEqual(raised.exception.problem, problem)
                    count.assert_not_called()

    def test_float_nan_keys_are_compared_for_duplicates(self) -> None:
        """Keep a single float NaN key distinct from the string nan and refuse a second float NaN."""
        mapping = load_unique_yaml("{!!float nan: first, nan: text}")
        first, second = mapping
        self.assertTrue(math.isnan(first))
        self.assertEqual(mapping[first], "first")
        self.assertEqual(second, "nan")
        self.assertEqual(mapping[second], "text")
        for source, line in (("{!!float nan: first, !!float nan: second}", 1),
                             (".nan: first\n!!float NaN: second\n", 2)):
            with self.subTest(source=source):
                with self.assertRaises(unique_yaml.DuplicateKeyError) as raised:
                    load_unique_yaml(source)
                self.assertEqual(raised.exception.problem, "found duplicate key nan")
                self.assertEqual(raised.exception.problem_mark.line + 1, line)

    def test_loader_refuses_explicit_non_specific_tags_on_all_nodes(self) -> None:
        """Refuse explicit ! on scalar keys, scalar values, sequences and mappings."""
        cases = (("{'010': first, ! 010: second}", 1), ("v:\n  ! plain", 2),
                 ("v: ! [item]", 1), ("---\n! {v: item}", 2))
        for source, line in cases:
            with self.subTest(source=source):
                with self.assertRaises(YAMLError) as raised:
                    load_unique_yaml(source)
                self.assertEqual(str(raised.exception), f"explicit non-specific tag ! is unsupported at line {line}")
        self.assertEqual(load_unique_yaml("{'010': first, '011': second}"), {"010": "first", "011": "second"})
        self.assertEqual(load_unique_yaml("v: ['!', !!str 010]"), {"v": ["!", "010"]})

    def test_plain_date_stays_a_string_without_changing_safe_loader_resolvers(self) -> None:
        """A fresh execution of the loader module preserves the base resolver table and leaves dates plain."""
        snapshot = copy.deepcopy(yaml.SafeLoader.yaml_implicit_resolvers)
        module = runpy.run_module(unique_yaml.__name__, run_name="_isolated_unique_yaml")
        self.assertEqual(yaml.SafeLoader.yaml_implicit_resolvers, snapshot)
        self.assertEqual(module["load_unique_yaml"]("date: 2026-12-02"), {"date": "2026-12-02"})
        self.assertEqual(yaml.safe_load("2026-12-02"), datetime.date(2026, 12, 2))

    def test_loader_uses_yaml_1_2_booleans_without_changing_safe_loader(self) -> None:
        """Accept only the six core spellings as booleans and preserve PyYAML SafeLoader's plain-on behavior."""
        self.assertEqual(load_unique_yaml("on: 1"), {"on": 1})
        values = load_unique_yaml("[true, True, TRUE, false, False, FALSE, on, off, yes, no, TrUE, fAlse]")
        self.assertEqual(values, [True, True, True, False, False, False, "on", "off", "yes", "no", "TrUE", "fAlse"])
        self.assertEqual(yaml.safe_load("on: 1"), {True: 1})

    def test_loader_refuses_anchors_and_aliases_before_compose(self) -> None:
        """Refuse unused anchors, recursive aliases and bare aliases at their one-based lines."""
        cases = (
            ("v: &v scalar", "YAML anchors are unsupported at line 1"),
            ("---\nv: &v {}", "YAML anchors are unsupported at line 2"),
            ("v: &v [*v]", "YAML anchors are unsupported at line 1"),
            ("---\nv: *v", "YAML aliases are unsupported at line 2"),
        )
        for source, reason in cases:
            with self.subTest(source=source):
                with self.assertRaises(YAMLError) as raised:
                    load_unique_yaml(source)
                self.assertEqual(str(raised.exception), reason)
        self.assertEqual(load_unique_yaml("v: ['&v', '*v']"), {"v": ["&v", "*v"]})

    def test_loader_constructs_one_parser_per_document(self) -> None:
        """The guarded parse and construction of a minimal mapping share one loader."""
        loader = unique_yaml._UniqueKeyLoader
        with mock.patch.object(loader, "__init__", autospec=True, side_effect=loader.__init__) as init:
            self.assertEqual(load_unique_yaml("v: 1"), {"v": 1})
        self.assertEqual(init.call_count, 1)

    def test_loader_resolves_signed_leading_dot_floats_only_in_subclass(self) -> None:
        """Read signed decimal floats, retain quoted strings, and leave SafeLoader unchanged."""
        safe_resolvers = yaml.SafeLoader.yaml_implicit_resolvers
        self.assertIsNot(unique_yaml._UniqueKeyLoader.yaml_implicit_resolvers, safe_resolvers)
        signed_float = (unique_yaml.FLOAT_TAG, unique_yaml.SIGNED_LEADING_DOT)
        for first in "-+":
            self.assertNotIn(signed_float, safe_resolvers[first])
        before = copy.deepcopy(safe_resolvers)
        for scalar, value in (("-.5", -0.5), ("+.5", 0.5), ("-.5e+1", -5.0)):
            with self.subTest(scalar=scalar):
                self.assertEqual(yaml.safe_load(scalar), scalar)
                result = load_unique_yaml(f"env: {{OFFSET: {scalar}}}")["env"]["OFFSET"]
                self.assertIs(type(result), float)
                self.assertEqual(result, value)
                self.assertEqual(yaml.safe_load(scalar), scalar)
        self.assertEqual(load_unique_yaml("env: {OFFSET: '-.5'}"), {"env": {"OFFSET": "-.5"}})
        with self.assertRaises(YAMLError) as raised:
            load_unique_yaml("env: {OFFSET: -.5e1}")
        self.assertEqual(str(raised.exception), "plain YAML scalar '-.5e1' disagrees with YAML 1.2 core at line 1")
        self.assertEqual(yaml.SafeLoader.yaml_implicit_resolvers, before)

    def test_loader_refuses_plain_scalar_core_schema_disagreements(self) -> None:
        """Refuse ambiguous scalars and accept agreeing, quoted or explicitly tagged alternatives."""
        disagreements = ("1:20", "017", "1_000", "0b1", "1e3", "0o17", "1.0e3", "008", "+0x3A")
        for scalar in disagreements:
            with self.subTest(scalar=scalar):
                reason = f"plain YAML scalar {scalar!r} disagrees with YAML 1.2 core at line 1"
                with self.assertRaises(YAMLError) as raised:
                    load_unique_yaml(f"version: [{scalar}]")
                self.assertEqual(str(raised.exception), reason)
                self.assertEqual(load_unique_yaml(f"version: ['{scalar}']"), {"version": [scalar]})
        self.assertEqual(load_unique_yaml("version: [!!str 1:20, !!int 017]"), {"version": ["1:20", 15]})

        self._assert_core_agreements()

    def _assert_core_agreements(self) -> None:
        """Check values and types for agreeing integers, floats, nulls and strings."""
        text = "[0, -19, 0x3A, .5, +12.5, ~, null, main, ubuntu-26.04, 00, 0.0, -.Inf, .NaN]"
        expected = [0, -19, 58, 0.5, 12.5, None, None, "main", "ubuntu-26.04", 0, 0.0, -math.inf]
        result = load_unique_yaml(text)
        self.assertEqual(result[:-1], expected)
        self.assertEqual(list(map(type, result[:-1])), list(map(type, expected)))
        self.assertTrue(math.isnan(result[-1]))

    def test_review_folded_group_tab_matches_yaml(self) -> None:
        """Decode a trailing tab as safe_load does and refuse it after the head SHA span."""
        for content in ("\t", "\tz"):
            with self.subTest(content=content):
                text = f"{GOOD}concurrency:\n  group: >-\n    {K}\n    {content}\n"
                decoded = load_unique_yaml(text)["concurrency"]["group"]
                self.assertEqual(decoded, f"{K}\n{content}")
                self.assertEqual(decoded, yaml.safe_load(text)["concurrency"]["group"])
                self.assertEqual(group_faults(text, "bad.yml"),
                                 [f"bad.yml: {GROUP_TEMPLATE_FAULT}"])

    def test_folded_groups_replay_fixed_corpus_edges(self) -> None:
        """Accept expressions across folded blank and indented lines; refuse a folded control character."""
        opening, _, ref = K.rpartition("${{ ")
        opening += "${{"
        prefix = f"{GOOD}concurrency:\n  group: >-\n    {opening}\n"
        for suffix, whitespace in ((f"\n    {ref}\n", "\n"), (f"      {ref}\n", "\n  ")):
            with self.subTest(suffix=suffix):
                text = prefix + suffix
                decoded = opening + whitespace + ref
                self.assertEqual(load_unique_yaml(text)["concurrency"]["group"], decoded)
                self.assertEqual(group_faults(text, "ok.yml"), [])
        faults = group_faults(f"{GOOD}concurrency:\n  group: >-\n    {K}\x07\n", "bad.yml")
        self.assertEqual(len(faults), 1, faults)
        self.assertTrue(faults[0].startswith("bad.yml: invalid YAML"), faults)

    def test_missing_yaml_fails_without_skipping(self) -> None:
        """Verify that setup and the workflow check report the shared hint when PyYAML is absent."""
        with mock.patch.object(unique_yaml, "yaml", None):
            self.assertEqual(_missing_yaml_outcome(GroupOracleTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(lambda: group_faults(GOOD, "oracle.yml")), MISSING_YAML)


class BoundedReadTest(unittest.TestCase):
    """Regressions for failed bounded reads and child cleanup."""

    def _stalled_reader(self) -> mock.Mock:
        """Return a child stub that times out both reading and waiting for cleanup."""
        reader = mock.Mock(spec=subprocess.Popen)
        reader.pid = 2468
        reader.returncode = None
        reader.stdout = mock.Mock()
        reader.stderr = mock.Mock()
        reader.poll.side_effect = lambda: reader.returncode
        reader.communicate.side_effect = [subprocess.TimeoutExpired("reader", 1), (b"", b"")]
        reader.wait.side_effect = subprocess.TimeoutExpired("reader", 5)
        return reader

    def _completed_reader(self) -> mock.Mock:
        """Return a child stub that reports success and supplies its output."""
        reader = self._stalled_reader()
        reader.returncode = 0
        reader.communicate.side_effect = None
        reader.communicate.return_value = (b"ok", b"")
        return reader

    def _assert_cleanup_timeout(self, read, path: pathlib.Path) -> None:
        """Require the path, child PID and cleanup deadline in the timeout."""
        with self.assertRaises(TimeoutError) as raised:
            read(path, deadline_s=0)
        self.assertEqual(str(raised.exception), "workflow.yml: reader PID 2468 cleanup exceeded 5.0 s")

    def _isolated_reader_state(self) -> dict:
        """Isolate reader slots and stub the low-level reaper start."""
        module = runpy.run_module(bounded_read.__name__, run_name="_isolated_bounded_read")
        state = module["read_text_within"].__globals__
        state["_thread"] = mock.Mock(spec=_thread)
        return state

    def _deferred_reaper(self) -> tuple[dict, mock.Mock, list]:
        """Queue daemon targets for synchronous execution under a virtual clock."""
        module = self._isolated_reader_state()
        clock = mock.Mock(return_value=0.0)
        pending = []

        def deferred_start(target, args):
            """Record a reserved daemon start after the pending lock is released."""
            self.assertFalse(module["_PENDING_LOCK"].locked())
            self.assertIs(module["_PENDING_REAPER"], args[0])

            def invoke() -> None:
                """Run the callback after the caller releases the pending lock."""
                self.assertFalse(module["_PENDING_LOCK"].locked())
                target(*args)

            pending.append(invoke)

        module["_thread"].start_new_thread.side_effect = deferred_start
        module["monotonic"] = clock
        return module, clock, pending

    def test_reserved_reaper_start_does_not_hold_up_another_admission(self) -> None:
        """A child handed off at startup leaves the lock free for another caller."""
        module = self._isolated_reader_state()
        module["monotonic"] = mock.Mock(return_value=0.0)
        reader = self._stalled_reader()
        slots = module["_READER_SLOTS"]
        self.assertTrue(slots.acquire(timeout=0))
        starter = module["_thread"].start_new_thread

        def defer(_target, args) -> None:
            """Observe startup with the reservation held and admit a second caller."""
            self.assertFalse(module["_PENDING_LOCK"].locked())
            self.assertIs(module["_PENDING_REAPER"], args[0])
            self.assertTrue(module["_acquire_reader_slot"](0))
            slots.release()

        starter.side_effect = defer
        module["_finish_reader"](reader)
        starter.assert_called_once_with(module["_reap_pending_readers"], ({reader},))

    def test_admission_pending_lock_uses_only_the_remaining_budget(self) -> None:
        """Refuse zero and positive budgets while another caller owns the pending lock."""
        module = self._isolated_reader_state()
        lock = module["_PENDING_LOCK"]
        pending_lock = mock.Mock(wraps=lock)
        path = pathlib.Path("workflow.yml")
        for budget, elapsed in ((0.0, 0.0), (1.0, 0.25)):
            with self.subTest(budget=budget):
                module["monotonic"] = mock.Mock(side_effect=[0.0, elapsed])
                module["_PENDING_LOCK"] = pending_lock
                pending_lock.reset_mock()

                def blocked(*, timeout=None) -> bool:
                    """Check the timed call without using the positive wall-clock budget."""
                    self.assertEqual(timeout, budget - elapsed)
                    return lock.acquire(timeout=0)

                pending_lock.acquire.side_effect = blocked
                with lock, mock.patch.object(subprocess, "Popen") as popen:
                    with self.assertRaises(TimeoutError) as raised:
                        module["read_text_within"](path, deadline_s=budget)
                self.assertEqual(str(raised.exception), "workflow.yml: timed out waiting for a reader slot (limit 8)")
                pending_lock.acquire.assert_called_once_with(timeout=budget - elapsed)
                pending_lock.release.assert_not_called()
                popen.assert_not_called()

    def test_memory_error_during_reaper_start_allows_second_handoff(self) -> None:
        """Release the failed reservation and start a daemon on the next handoff."""
        module = self._isolated_reader_state()
        first, second = self._stalled_reader(), self._stalled_reader()
        slots = module["_READER_SLOTS"]
        start = module["_thread"].start_new_thread
        failure = MemoryError("reaper allocation failed")
        start.side_effect = [failure, None]

        self.assertTrue(slots.acquire(timeout=0))
        with self.assertRaises(MemoryError) as raised:
            module["_finish_reader"](first)
        self.assertIs(raised.exception, failure)
        self.assertIsNone(module["_PENDING_REAPER"])
        self.assertEqual(module["_PENDING_READERS"], {first})

        self.assertTrue(slots.acquire(timeout=0))
        module["_finish_reader"](second)
        target = module["_reap_pending_readers"]
        self.assertEqual(start.call_args_list, [mock.call(target, ({first},)), mock.call(target, ({first, second},))])
        self.assertIs(module["_PENDING_REAPER"], start.call_args.args[1][0])

    def test_failed_reaper_start_preserves_a_replaced_reservation(self) -> None:
        """Preserve another caller's reservation even when it contains the same readers."""
        module = self._isolated_reader_state()
        reader = self._stalled_reader()
        replacement = {reader}
        failure = MemoryError("reaper allocation failed")

        def replace_and_fail(_target, args) -> None:
            """Publish a distinct reservation under the lock before raising the start error."""
            with module["_PENDING_LOCK"]:
                self.assertIs(module["_PENDING_REAPER"], args[0])
                self.assertIsNot(replacement, args[0])
                module["_PENDING_REAPER"] = replacement
            raise failure

        module["_thread"].start_new_thread.side_effect = replace_and_fail
        self.assertTrue(module["_READER_SLOTS"].acquire(timeout=0))
        with self.assertRaises(MemoryError) as raised:
            module["_finish_reader"](reader)
        self.assertIs(raised.exception, failure)
        self.assertIs(module["_PENDING_REAPER"], replacement)

    def test_failed_reaper_start_preserves_timeout_and_reaps_during_fallback(self) -> None:
        """Retain the PID error and return the slot once if the fallback sees the exit."""
        module = self._isolated_reader_state()
        start = module["_thread"].start_new_thread
        slots = mock.Mock(wraps=module["_READER_SLOTS"])
        module["_READER_SLOTS"] = slots
        module["monotonic"] = mock.Mock(return_value=0.0)
        reader = self._stalled_reader()
        cleanup_timeout = subprocess.TimeoutExpired("reader", module["REAP_DEADLINE_S"])
        original = None

        def fail_to_start(_target, _args) -> None:
            """Record the active cleanup exception before raising the thread-start error."""
            nonlocal original
            self.assertFalse(module["_PENDING_LOCK"].locked())
            original = sys.exception()
            raise RuntimeError("can't start new thread")

        def wait(timeout: float) -> int:
            """Report an exit during the first short wait outside the pending lock."""
            if reader.wait.call_count <= 2:
                raise cleanup_timeout
            self.assertFalse(module["_PENDING_LOCK"].locked())
            self.assertIsNone(module["_PENDING_REAPER"])
            self.assertEqual(timeout, module["PENDING_REAP_STEP_S"])
            reader.returncode = 1
            return 1

        reader.wait.side_effect = wait
        start.side_effect = fail_to_start
        with (mock.patch.object(subprocess, "Popen", return_value=reader), self.assertRaises(TimeoutError) as raised):
            module["read_text_within"](pathlib.Path("workflow.yml"), deadline_s=0)
        self.assertIs(raised.exception, original)
        self.assertEqual(str(raised.exception), "workflow.yml: reader PID 2468 cleanup exceeded 5.0 s")
        self.assertIs(raised.exception.__cause__, cleanup_timeout)
        self.assertEqual(raised.exception.__notes__, ["could not start reader reaper: can't start new thread"])
        start.assert_called_once_with(module["_reap_pending_readers"], ({reader},))
        self.assertEqual(reader.wait.call_count, 3)
        self.assertEqual(module["_PENDING_READERS"], set())
        module["_poll_pending_readers"](module["monotonic"]())
        slots.release.assert_called_once_with()

    def test_failed_reaper_start_stops_fallback_at_deadline_then_admission_reaps(self) -> None:
        """Hold the slot through one bounded window and release it once on a later admission."""
        module = self._isolated_reader_state()
        module["_thread"].start_new_thread.side_effect = RuntimeError("can't start new thread")
        slots = mock.Mock(wraps=module["_READER_SLOTS"])
        module["_READER_SLOTS"] = slots
        for _ in range(module["MAX_OUTSTANDING_READERS"] - 1):
            self.assertTrue(slots.acquire(timeout=0))
        reader = self._stalled_reader()
        window, step = 0.125, 0.05
        module["PENDING_REAP_WINDOW_S"], module["PENDING_REAP_STEP_S"] = window, step
        clock = 0.0
        module["monotonic"] = lambda: clock

        def wait(timeout: float) -> int:
            """Expire the virtual step and reject a wait beyond the fallback deadline."""
            nonlocal clock
            if reader.wait.call_count > 2:
                self.assertFalse(module["_PENDING_LOCK"].locked())
                self.assertGreater(timeout, 0)
                self.assertLessEqual(timeout, min(window - clock, step))
                clock += timeout
            raise subprocess.TimeoutExpired("reader", timeout)

        reader.wait.side_effect = wait
        with mock.patch.object(subprocess, "Popen", return_value=reader):
            self._assert_cleanup_timeout(module["read_text_within"], pathlib.Path("workflow.yml"))
        self.assertEqual(reader.wait.call_count, 5)
        self.assertEqual(clock, window)
        self.assertIsNone(module["_PENDING_REAPER"])
        self.assertEqual(module["_PENDING_READERS"], {reader})
        self.assertFalse(slots.acquire(timeout=0))
        slots.release.assert_not_called()
        reader.returncode = 1
        self.assertTrue(module["_acquire_reader_slot"](0))
        reader.poll.assert_called_once_with()
        self.assertEqual(module["_PENDING_READERS"], set())
        slots.release.assert_called_once_with()
        self.assertFalse(slots.acquire(timeout=0))

    def _report_reader_exit(self, reader: mock.Mock, timeout: float, module: dict) -> int:
        """Return a successful wait outside the pending lock and within the reaper step."""
        self.assertFalse(module["_PENDING_LOCK"].locked())
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, module["PENDING_REAP_STEP_S"])
        reader.returncode = 1
        return 1

    def test_reaper_returns_two_late_slots_without_another_read(self) -> None:
        """Reap each child that exits after handoff while the parent is idle."""
        module, _, pending = self._deferred_reaper()
        slots = module["_READER_SLOTS"]
        first, second = self._stalled_reader(), self._stalled_reader()
        self.assertTrue(slots.acquire(timeout=0))
        self.assertTrue(slots.acquire(timeout=0))

        def first_wait(timeout: float) -> int:
            """Hand off the second reader during the first reader's wait."""
            worker = module["_PENDING_REAPER"]
            self.assertFalse(module["_PENDING_LOCK"].locked())
            module["_finish_reader"](second)
            self.assertIs(module["_PENDING_REAPER"], worker)
            self.assertEqual(module["_PENDING_READERS"], {first, second})
            return self._report_reader_exit(first, timeout, module)

        first.wait.side_effect = first_wait
        second.wait.side_effect = lambda timeout: self._report_reader_exit(second, timeout, module)
        module["_finish_reader"](first)
        first.wait.assert_not_called()
        self.assertEqual(len(pending), 1)
        pending.pop()()
        self.assertEqual(pending, [])
        self.assertIsNone(module["_PENDING_REAPER"])
        for reader in (first, second):
            reader.wait.assert_called_once_with(timeout=module["PENDING_REAP_STEP_S"])
            reader.poll.assert_not_called()
            self.assertEqual(reader.returncode, 1)
        self.assertEqual(module["_PENDING_READERS"], set())
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=0))
        self.assertFalse(slots.acquire(timeout=0))

    def test_reaper_and_admission_return_one_slot_for_the_same_exit(self) -> None:
        """Return one slot whether admission polls during the wait or after a successful wait."""
        for admission_first in (True, False):
            with self.subTest(admission_first=admission_first):
                self._assert_reaper_observation_order(admission_first)

    def _assert_reaper_observation_order(self, admission_first: bool) -> None:
        """Verify which path returned the exited child's slot and keep a second slot occupied."""
        module, _, pending = self._deferred_reaper()
        window = 1.0
        module["PENDING_REAP_ROUNDS"] = 1
        module["PENDING_REAP_WINDOW_S"] = module["PENDING_REAP_STEP_S"] = window
        slots = module["_READER_SLOTS"]
        tracked = mock.Mock(wraps=slots)
        module["_READER_SLOTS"] = tracked
        for _ in range(2):
            self.assertTrue(slots.acquire(timeout=0))
        reader = self._stalled_reader()

        def wait(timeout: float) -> int:
            """Mark the exit and let admission observe it first only when requested."""
            self.assertEqual(timeout, window)
            self.assertEqual(module["_PENDING_READERS"], {reader})
            tracked.release.assert_not_called()
            result = self._report_reader_exit(reader, timeout, module)
            if admission_first:
                module["_poll_pending_readers"](module["monotonic"]())
                tracked.release.assert_called_once_with()
            return result

        reader.wait.side_effect = wait
        module["_finish_reader"](reader)
        reader.wait.assert_not_called()
        self.assertEqual(len(pending), 1)
        pending.pop()()
        reader.wait.assert_called_once_with(timeout=window)
        self.assertIsNone(module["_PENDING_REAPER"])
        self.assertEqual(module["_PENDING_READERS"], set())
        tracked.release.assert_called_once_with()
        if not admission_first:
            reader.poll.assert_not_called()
            module["_poll_pending_readers"](module["monotonic"]())
            reader.poll.assert_not_called()
            tracked.release.assert_called_once_with()
        else:
            reader.poll.assert_called_once_with()
        for _ in range(module["MAX_OUTSTANDING_READERS"] - 1):
            self.assertTrue(slots.acquire(timeout=0))
        self.assertFalse(slots.acquire(timeout=0))

    def _expire_reaper_wait(self, module: dict, clock: mock.Mock, timeout: float) -> int:
        """Advance virtual time by one bounded child wait and report a timeout."""
        self.assertFalse(module["_PENDING_LOCK"].locked())
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, module["PENDING_REAP_STEP_S"])
        clock.return_value += timeout
        raise subprocess.TimeoutExpired("reader", timeout)

    def test_reaper_retains_the_slot_after_its_bounded_wait(self) -> None:
        """A child that never exits keeps its slot during and after the full wait window."""
        module, clock, pending = self._deferred_reaper()
        slots = module["_READER_SLOTS"]
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=0))
        reader = self._stalled_reader()

        def wait(timeout: float) -> int:
            """Check that the slot remains occupied and advance the clock."""
            self.assertFalse(slots.acquire(timeout=0))
            return self._expire_reaper_wait(module, clock, timeout)

        reader.wait.side_effect = wait
        module["_finish_reader"](reader)
        self.assertEqual(len(pending), 1)
        pending.pop()()
        self.assertEqual(pending, [])
        self.assertEqual(reader.wait.call_count, module["PENDING_REAP_ROUNDS"])
        self.assertAlmostEqual(clock(), module["PENDING_REAP_WINDOW_S"])
        self.assertIsNone(module["_PENDING_REAPER"])
        self.assertEqual(module["_PENDING_READERS"], {reader})
        self.assertFalse(slots.acquire(timeout=0))

    def test_exit_after_the_reaper_window_is_reaped_on_next_admission(self) -> None:
        """Keep the sole late child pending after the window and return its slot once on admission."""
        module, clock, pending = self._deferred_reaper()
        slots = module["_READER_SLOTS"]
        tracked_slots = mock.Mock(wraps=slots)
        module["_READER_SLOTS"] = tracked_slots
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=0))
        window = 0.125
        module["PENDING_REAP_WINDOW_S"] = module["PENDING_REAP_STEP_S"] = window
        reader = self._stalled_reader()
        reader.wait.side_effect = lambda timeout: self._expire_reaper_wait(module, clock, timeout)

        module["_finish_reader"](reader)
        self.assertEqual(len(pending), 1)
        pending.pop()()
        self.assertEqual(pending, [])
        reader.wait.assert_called_once_with(timeout=window)
        self.assertEqual(clock(), window)
        self.assertIsNone(module["_PENDING_REAPER"])
        self.assertEqual(module["_PENDING_READERS"], {reader})
        self.assertFalse(slots.acquire(timeout=0))
        tracked_slots.release.assert_not_called()
        reader.poll.assert_not_called()

        reader.returncode = 1
        self.assertTrue(module["_acquire_reader_slot"](0))
        reader.poll.assert_called_once_with()
        self.assertEqual(module["_PENDING_READERS"], set())
        tracked_slots.release.assert_called_once_with()
        self.assertFalse(slots.acquire(timeout=0))

    def test_child_queued_during_the_final_wait_gets_a_new_reaper_window(self) -> None:
        """Give a child handed off at the deadline a second window without another admission."""
        module, clock, pending = self._deferred_reaper()
        module["PENDING_REAP_ROUNDS"] = 1
        window, step = 1.0, 0.25
        module["PENDING_REAP_WINDOW_S"], module["PENDING_REAP_STEP_S"] = window, step
        slots = module["_READER_SLOTS"]
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=0))
        stalled, late = self._stalled_reader(), self._stalled_reader()

        def first_wait(timeout: float) -> int:
            """Queue the late child at the first window's deadline."""
            self.assertEqual(timeout, step)
            clock.return_value = window
            self.assertFalse(module["_PENDING_LOCK"].locked())
            module["_finish_reader"](late)
            self.assertIs(module["_PENDING_REAPER"], first)
            self.assertEqual(pending, [])
            raise subprocess.TimeoutExpired("reader", timeout)

        stalled.wait.side_effect = first_wait
        late.wait.side_effect = lambda timeout: self._report_reader_exit(late, timeout, module)
        module["_finish_reader"](stalled)
        first = module["_PENDING_REAPER"]
        self.assertEqual(len(pending), 1)
        pending.pop()()
        self.assertIsNot(module["_PENDING_REAPER"], first)
        self.assertEqual(len(pending), 1)
        self.assertFalse(slots.acquire(timeout=0))
        late.wait.assert_not_called()
        stalled.wait.side_effect = lambda timeout: self._expire_reaper_wait(module, clock, timeout)
        pending.pop()()
        self.assertEqual(pending, [])
        self.assertIsNone(module["_PENDING_REAPER"])
        late.wait.assert_called_once_with(timeout=step)
        self.assertEqual(module["_PENDING_READERS"], {stalled})
        self.assertEqual(late.returncode, 1)
        self.assertTrue(slots.acquire(timeout=0))
        self.assertFalse(slots.acquire(timeout=0))

    def test_reader_exit_after_cleanup_timeout_frees_slot_at_next_admission(self) -> None:
        """An exit after the final bounded cleanup wait returns the last slot at the next admission."""
        module = self._isolated_reader_state()
        read = module["read_text_within"]
        slots = module["_READER_SLOTS"]
        for _ in range(module["MAX_OUTSTANDING_READERS"] - 1):
            self.assertTrue(slots.acquire(timeout=0))
        stalled = self._stalled_reader()
        path = pathlib.Path("workflow.yml")
        with mock.patch.object(subprocess, "Popen", side_effect=[stalled, self._completed_reader()]):
            self._assert_cleanup_timeout(read, path)
            deadline = module["REAP_DEADLINE_S"]
            self.assertEqual(stalled.wait.call_args_list, [mock.call(timeout=deadline)] * 2)
            self.assertEqual(stalled.kill.call_args_list, [mock.call()] * 2)  # cleanup kill, then hand-off kill
            self.assertEqual(stalled.stdout.close.call_args_list, [mock.call()] * 2)
            self.assertEqual(stalled.stderr.close.call_args_list, [mock.call()] * 2)
            self.assertFalse(slots.acquire(timeout=0))
            self.assertEqual(module["_PENDING_READERS"], {stalled})
            stalled.returncode = 1
            self.assertEqual(read(path, deadline_s=0), "ok")
            stalled.poll.assert_called_once_with()
            self.assertEqual(module["_PENDING_READERS"], set())
        self.assertTrue(slots.acquire(timeout=0))
        self.assertFalse(slots.acquire(timeout=0))

    def test_outstanding_reader_bound_and_reaped_slot_reuse(self) -> None:
        """Eight pending exits hold all slots until polled, then all eight slots are reusable."""
        module = self._isolated_reader_state()
        read = module["read_text_within"]
        bound = module["MAX_OUTSTANDING_READERS"]
        self.assertEqual(bound, 8)
        pending = module["_PENDING_READERS"]
        stalled = [self._stalled_reader() for _ in range(bound)]
        path = pathlib.Path("workflow.yml")
        with mock.patch.object(subprocess, "Popen", side_effect=[*stalled, self._completed_reader()]) as popen:
            for index in range(bound):
                self._assert_cleanup_timeout(read, path)
                self.assertEqual(pending, set(stalled[:index + 1]))
            with self.assertRaises(TimeoutError) as raised:
                read(path, deadline_s=0.01)
            self.assertEqual(str(raised.exception), "workflow.yml: timed out waiting for a reader slot (limit 8)")
            self.assertEqual(popen.call_count, bound)
            self.assertEqual(len(pending), bound)
            for reader in stalled:
                reader.returncode = 1
            self.assertEqual(read(path, deadline_s=0), "ok")
            self.assertEqual(popen.call_count, bound + 1)
            self.assertEqual(pending, set())
        slots = module["_READER_SLOTS"]
        for _ in range(bound):
            self.assertTrue(slots.acquire(timeout=0))
        self.assertFalse(slots.acquire(timeout=0))

    def test_pending_reader_is_polled_again_between_acquire_steps(self) -> None:
        """Admit when a pending child exits while all slots are held and admission is waiting."""
        module = self._isolated_reader_state()
        module["monotonic"] = mock.Mock(return_value=0.0)
        read = module["read_text_within"]
        slots = module["_READER_SLOTS"]
        for _ in range(module["MAX_OUTSTANDING_READERS"] - 1):
            self.assertTrue(slots.acquire(timeout=0))
        stalled = self._stalled_reader()
        stalled.poll.side_effect = [None, 1]
        path = pathlib.Path("workflow.yml")
        with mock.patch.object(subprocess, "Popen", side_effect=[stalled, self._completed_reader()]):
            self._assert_cleanup_timeout(read, path)
            self.assertEqual(read(path, deadline_s=1), "ok")
        self.assertEqual(stalled.poll.call_args_list, [mock.call(), mock.call()])

    def test_spawn_failure_releases_the_last_slot(self) -> None:
        """A child that fails to spawn leaves its slot available at the next admission."""
        module = self._isolated_reader_state()
        read = module["read_text_within"]
        slots = module["_READER_SLOTS"]
        for _ in range(module["MAX_OUTSTANDING_READERS"] - 1):
            self.assertTrue(slots.acquire(timeout=0))
        path = pathlib.Path("workflow.yml")
        with mock.patch.object(subprocess, "Popen", side_effect=[OSError("planted spawn failure"), self._completed_reader()]):
            with self.assertRaises(OSError) as raised:
                read(path, deadline_s=0)
            self.assertEqual(str(raised.exception), "planted spawn failure")
            self.assertEqual(read(path, deadline_s=0), "ok")
        self.assertEqual(module["_PENDING_READERS"], set())

    def _clock_after_grant(self, module: dict, after_grant: mock.Mock) -> list:
        """Proxy the slot semaphore; clock reads give 0.0 until a grant, then call after_grant."""
        real = module["_READER_SLOTS"]
        granted: list = []

        def acquire(*args, **kwargs) -> bool:
            """Acquire on the real semaphore and record whether it granted a slot."""
            result = real.acquire(*args, **kwargs)
            granted.append(result)
            return result

        def clock() -> float:
            """Read 0.0 before any grant, then defer to after_grant."""
            return after_grant() if any(granted) else 0.0

        proxy = mock.Mock(wraps=real)
        proxy.acquire.side_effect = acquire
        module["_READER_SLOTS"] = proxy
        module["monotonic"] = mock.Mock(side_effect=clock)
        return granted

    def _assert_all_slots_free(self, slots) -> None:
        """Take every slot without waiting, then find none left."""
        for _ in range(bounded_read.MAX_OUTSTANDING_READERS):
            self.assertTrue(slots.acquire(timeout=0))
        self.assertFalse(slots.acquire(timeout=0))

    def test_interrupt_right_after_acquire_returns_the_slot(self) -> None:
        """An interrupt in the deadline check after a grant leaves every slot free and starts no child."""
        module = self._isolated_reader_state()
        real = module["_READER_SLOTS"]
        interrupt = KeyboardInterrupt("after acquire")
        granted = self._clock_after_grant(module, mock.Mock(side_effect=interrupt))
        with mock.patch.object(subprocess, "Popen") as popen, self.assertRaises(KeyboardInterrupt) as raised:
            module["read_text_within"](pathlib.Path("workflow.yml"), deadline_s=1)
        self.assertIs(raised.exception, interrupt)
        self.assertEqual(granted, [True])
        popen.assert_not_called()
        self._assert_all_slots_free(real)

    def _interrupt_after_slot_taken(self, module: dict, target: str, call: Callable[[], object]) -> None:
        """Raise KeyboardInterrupt at the first line event of `target` after a slot was taken."""
        interrupt = KeyboardInterrupt("after slot taken")
        taken = []
        fired = []

        class CountingSlots(BoundedSemaphore):
            """Record each successful acquire."""

            def acquire(self, blocking: bool = True, timeout: float | None = None) -> bool:
                """Acquire, then count a success."""
                result = super().acquire(blocking, timeout)
                if result:
                    taken.append(True)
                return result

        slots = CountingSlots(bounded_read.MAX_OUTSTANDING_READERS)
        module["_READER_SLOTS"] = slots
        code = module[target].__code__

        def local(frame, event, arg):
            """Interrupt once, at the first line event after a grant."""
            if event == "line" and taken and not fired:
                fired.append(True)
                sys.settrace(None)
                frame.f_trace = None
                raise interrupt
            return local

        def tracer(frame, event, arg):
            """Trace only the target function's frame."""
            return local if frame.f_code is code else None

        previous = sys.gettrace()
        sys.settrace(tracer)
        try:
            with mock.patch.object(subprocess, "Popen") as popen, self.assertRaises(KeyboardInterrupt) as raised:
                call()
        finally:
            sys.settrace(previous)
        self.assertTrue(fired)
        self.assertIs(raised.exception, interrupt)
        self.assertEqual(taken, [True])
        popen.assert_not_called()
        self._assert_all_slots_free(slots)

    def test_interrupt_after_grant_in_read_text_within_returns_the_slot(self) -> None:
        """An interrupt on the first line after the helper returns a grant leaves every slot free."""
        module = self._isolated_reader_state()
        read = module["read_text_within"]
        path = pathlib.Path("workflow.yml")
        self._interrupt_after_slot_taken(module, "read_text_within", lambda: read(path, deadline_s=0))

    def test_interrupt_after_grant_in_the_polling_helper_returns_the_slot(self) -> None:
        """An interrupt on the first helper line after a polled grant leaves every slot free."""
        module = self._isolated_reader_state()
        acquire = module["_acquire_reader_slot"]
        self._interrupt_after_slot_taken(module, "_acquire_reader_slot", lambda: acquire(1))

    def test_interrupt_after_grant_in_the_zero_deadline_helper_returns_the_slot(self) -> None:
        """An interrupt on the first helper line after a zero-deadline grant leaves every slot free."""
        module = self._isolated_reader_state()
        acquire = module["_acquire_reader_slot"]
        self._interrupt_after_slot_taken(module, "_acquire_reader_slot", lambda: acquire(0))

    def test_grant_after_the_deadline_returns_the_slot_and_times_out(self) -> None:
        """A slot granted after the admission deadline is released before the timeout is raised."""
        module = self._isolated_reader_state()
        real = module["_READER_SLOTS"]
        granted = self._clock_after_grant(module, mock.Mock(return_value=1.5))
        with mock.patch.object(subprocess, "Popen") as popen, self.assertRaises(TimeoutError) as raised:
            module["read_text_within"](pathlib.Path("workflow.yml"), deadline_s=1)
        self.assertEqual(str(raised.exception), "workflow.yml: timed out waiting for a reader slot (limit 8)")
        self.assertEqual(granted, [True])
        popen.assert_not_called()
        self._assert_all_slots_free(real)

    def test_admission_timeout_releases_no_slot(self) -> None:
        """A refused admission keeps the held slots held and releases nothing."""
        module = self._isolated_reader_state()
        slots = module["_READER_SLOTS"]
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=0))
        with mock.patch.object(subprocess, "Popen") as popen, self.assertRaises(TimeoutError):
            module["read_text_within"](pathlib.Path("workflow.yml"), deadline_s=0)
        popen.assert_not_called()
        self.assertFalse(slots.acquire(timeout=0))
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            slots.release()
        with self.assertRaises(ValueError):
            slots.release()

    def test_cleanup_retries_wait_after_a_timeout(self) -> None:
        """Kill before waiting, retry once, drain output, then report the original read timeout."""
        reader = self._stalled_reader()

        def wait(timeout: float) -> int:
            """Time out once, then return the child's status."""
            if reader.wait.call_count == 1:
                raise subprocess.TimeoutExpired("reader", timeout)
            reader.returncode = 1
            return reader.returncode

        reader.wait.side_effect = wait
        with mock.patch.object(subprocess, "Popen", return_value=reader):
            with self.assertRaises(TimeoutError) as raised:
                bounded_read.read_text_within(pathlib.Path("workflow.yml"), deadline_s=1)
        self.assertEqual(str(raised.exception), "workflow.yml: read did not finish within 1 s")
        deadline = bounded_read.REAP_DEADLINE_S
        self.assertEqual(reader.method_calls, [
            mock.call.communicate(timeout=1), mock.call.kill(),
            mock.call.wait(timeout=deadline), mock.call.wait(timeout=deadline),
            mock.call.communicate(timeout=deadline), mock.call.stdout.close(), mock.call.stderr.close(),
        ])

    def test_interrupt_during_cleanup_wait_propagates_after_retry(self) -> None:
        """Preserve the cleanup interrupt and retain the unsettled child in the pending set."""
        module = self._isolated_reader_state()
        reader = self._stalled_reader()
        reader.communicate.side_effect = KeyboardInterrupt("communication")
        interrupt = KeyboardInterrupt("cleanup wait")
        reader.wait.side_effect = [interrupt, subprocess.TimeoutExpired("reader", 5)]
        with mock.patch.object(subprocess, "Popen", return_value=reader):
            with self.assertRaises(KeyboardInterrupt) as raised:
                module["read_text_within"](pathlib.Path("workflow.yml"), deadline_s=1)
        self.assertIs(raised.exception, interrupt)
        self.assertEqual(str(raised.exception), "cleanup wait")
        self.assertEqual(reader.wait.call_args_list, [mock.call(timeout=bounded_read.REAP_DEADLINE_S)] * 2)
        self.assertEqual(module["_PENDING_READERS"], {reader})

    FLOODING_CHILD = (
        "import sys, time\n"
        "sys.stdout.buffer.write(b'x' * (1 << 20))\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(60)\n"
    )

    def _spawn_recording(self, made: list) -> mock.Mock:
        """Patch Popen so each real child it starts is recorded in made."""
        real = subprocess.Popen

        def spawn(*args, **kwargs):
            """Start the real child and remember it."""
            child = real(*args, **kwargs)
            made.append(child)
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            return child

        return mock.patch.object(subprocess, "Popen", side_effect=spawn)

    def test_interrupt_before_communicate_kills_the_child_and_returns_its_slot(self) -> None:
        """A child blocked on a full pipe is killed at hand-off, its pipes closed, its slot reaped."""
        module = self._isolated_reader_state()
        module["_thread"] = _thread
        module["_READER"] = self.FLOODING_CHILD
        interrupt = KeyboardInterrupt("before communicate")
        module["_communicate_reader"] = mock.Mock(side_effect=interrupt)
        made: list = []
        with self._spawn_recording(made), self.assertRaises(KeyboardInterrupt) as raised:
            module["read_text_within"](pathlib.Path("unused"))
        self.assertIs(raised.exception, interrupt)
        (child,) = made
        self.assertTrue(child.stdout.closed)
        self.assertTrue(child.stderr.closed)
        slots = module["_READER_SLOTS"]
        window = module["PENDING_REAP_WINDOW_S"]
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=window))
        self.assertEqual(module["_PENDING_READERS"], set())
        if os.name == "nt":
            self.assertNotEqual(child.returncode, 0)
        else:
            self.assertEqual(child.returncode, -signal.SIGKILL)

    def test_interrupt_during_the_handoff_kill_kills_again_and_keeps_the_child_pending(self) -> None:
        """Kill twice, close both pipes, re-raise the interrupt and still queue the child."""
        module = self._isolated_reader_state()
        reader = self._stalled_reader()
        interrupt = KeyboardInterrupt("during kill")
        reader.kill.side_effect = [interrupt, None]
        self.assertTrue(module["_READER_SLOTS"].acquire(timeout=0))
        with self.assertRaises(KeyboardInterrupt) as raised:
            module["_finish_reader"](reader)
        self.assertIs(raised.exception, interrupt)
        self.assertEqual(reader.kill.call_args_list, [mock.call(), mock.call()])
        reader.stdout.close.assert_called_once_with()
        reader.stderr.close.assert_called_once_with()
        self.assertEqual(module["_PENDING_READERS"], {reader})

    def test_exited_child_releases_its_slot_without_a_kill(self) -> None:
        """A child with an exit status goes straight to slot release: no kill, no pending entry."""
        module = self._isolated_reader_state()
        child = subprocess.Popen([sys.executable, "-I", "-c", "pass"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(child.kill)
        child.communicate(timeout=30)
        self.assertEqual(child.returncode, 0)
        slots = module["_READER_SLOTS"]
        self.assertTrue(slots.acquire(timeout=0))
        with mock.patch.object(child, "kill") as kill:
            module["_finish_reader"](child)
        kill.assert_not_called()
        self.assertEqual(module["_PENDING_READERS"], set())
        for _ in range(module["MAX_OUTSTANDING_READERS"]):
            self.assertTrue(slots.acquire(timeout=0))

    def test_unsettled_child_is_killed_before_it_joins_the_pending_set(self) -> None:
        """Kill once and close both pipes for a child without an exit status."""
        module = self._isolated_reader_state()
        reader = self._stalled_reader()
        self.assertTrue(module["_READER_SLOTS"].acquire(timeout=0))
        module["_finish_reader"](reader)
        self.assertEqual(reader.method_calls[:3], [
            mock.call.kill(), mock.call.stdout.close(), mock.call.stderr.close(),
        ])
        self.assertEqual(module["_PENDING_READERS"], {reader})

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO regression requires os.mkfifo")
    def test_fifo_is_refused_without_leaving_the_reader_alive(self) -> None:
        """Refuse review 4771179616's FIFO with EINVAL and reap the refusing child."""
        with tempfile.TemporaryDirectory() as folder:
            pipe = pathlib.Path(folder) / "workflow.fifo"
            os.mkfifo(pipe)
            with (
                mock.patch.object(subprocess.Popen, "communicate", autospec=True,
                                  side_effect=subprocess.Popen.communicate) as communicate,
                self.assertRaises(OSError) as raised,
            ):
                bounded_read.read_text_within(pipe, deadline_s=30.0)
        assert_regular_file_refusal(self, raised.exception, pipe, communicate)

    def test_embedded_nul_raises_value_error(self) -> None:
        """Replay 4771179631 and raise ValueError for an embedded NUL."""
        with self.assertRaises(ValueError) as raised:
            bounded_read.read_text_within(pathlib.Path("a\x00b"))
        self.assertEqual(str(raised.exception), "'a\\x00b': embedded null byte")

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "socket regression requires AF_UNIX")
    def test_unix_socket_is_refused_as_nonregular(self) -> None:
        """A bound socket produces EINVAL and preserves the path and refusal message."""
        with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as server:
            path = pathlib.Path(folder) / "s"
            server.settimeout(30.0)
            server.bind(os.fspath(path))
            with self.assertRaises(OSError) as raised:
                bounded_read.read_text_within(path, deadline_s=30.0)
        self.assertEqual(raised.exception.errno, errno.EINVAL)
        self.assertEqual(raised.exception.filename, path)
        self.assertEqual(raised.exception.strerror, "expected a regular file")

    def test_unexpected_reader_exit_reports_its_status_and_message(self) -> None:
        """An unexpected exit becomes an OSError with its exit code and diagnostic."""
        cases = ((7, "planted reader failure", "exited with status 7: planted reader failure"),
                 (8, "", "exited with status 8"))
        for status, stderr, message in cases:
            child = f"import sys; sys.stderr.write({stderr!r}); sys.exit({status})"
            with (
                self.subTest(status=status),
                mock.patch.object(bounded_read, "_READER", child),
                self.assertRaises(OSError) as raised,
            ):
                bounded_read.read_text_within(pathlib.Path("unused"))
            self.assertEqual(str(raised.exception), f"unused: reader {message}")

    def test_reader_preserves_missing_and_nonregular_path_errors(self) -> None:
        """Report EINVAL for a directory and preserve FileNotFoundError for a missing file."""
        with tempfile.TemporaryDirectory() as folder:
            directory = pathlib.Path(folder)
            with self.assertRaises(OSError) as raised:
                bounded_read.read_text_within(directory)
            self.assertEqual(raised.exception.errno, errno.EINVAL)
            path = directory / "data & notes.txt"
            with self.assertRaises(FileNotFoundError) as raised:
                bounded_read.read_text_within(path)
            self.assertEqual(raised.exception.filename, path)


if __name__ == "__main__":
    unittest.main()

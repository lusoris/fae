# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the closed group grammar, the shared YAML loader and the raw-read audit."""

from __future__ import annotations

import ast
import copy
import datetime
import math
import runpy
import sys
import traceback
import unittest
from typing import NamedTuple
from unittest import mock

try:
    import unique_yaml
    from test_pin_oracle import MISSING_YAML, _missing_yaml_outcome
    from test_scope_owners import MAX_AST_NODES, _allowed_call_within_fn, _enter_ast_scope, filesystem_call_faults
    from test_required_triggers import (
        GOOD, GROUP_KEYS, GROUP_KEYS_BY_WORKFLOW, GROUP_TEMPLATE_FAULT, K, ROOT, _read_workflow_text,
        group_faults, workflow_files,
    )
    from unique_yaml import YAMLError, load_unique_yaml, yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests import unique_yaml  # type: ignore[no-redef]
    from tests.test_pin_oracle import MISSING_YAML, _missing_yaml_outcome  # type: ignore[no-redef]
    from tests.test_scope_owners import (  # type: ignore[no-redef]
        MAX_AST_NODES, _allowed_call_within_fn, _enter_ast_scope, filesystem_call_faults,
    )
    from tests.test_required_triggers import (  # type: ignore[no-redef]
        GOOD, GROUP_KEYS, GROUP_KEYS_BY_WORKFLOW, GROUP_TEMPLATE_FAULT, K, ROOT, _read_workflow_text,
        group_faults, workflow_files,
    )
    from tests.unique_yaml import YAMLError, load_unique_yaml, yaml  # type: ignore[no-redef]

WORKFLOWS = ROOT / ".github" / "workflows"
TESTS_DIR = ROOT / "tests"
READER_FILE = "test_renovate_preset.py"
BOUNDED_READ_FILES = (
    TESTS_DIR / "test_required_triggers.py",
    TESTS_DIR / "test_group_oracle.py",
    TESTS_DIR / "unique_yaml.py",
)
READ_CALL_NAMES = frozenset({"read_text", "read_bytes", "open"})

LITERAL_NUMBER = "${{ 'github.event.pull_request.number' }}-${{ github.event.pull_request.head.sha }}"

CODEQL_CONCURRENCY = (
    "concurrency:\n"
    "  # Draft and ready runs for the same pull request head use separate groups.\n"
    "  # Different pull requests and different heads also keep their own runs.\n"
    "  # Push and scheduled runs use their own run IDs.\n"
    "  group: >-\n"
    "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
    "    github.event.pull_request.draft }}-${{\n"
    "    github.event.pull_request.head.sha || github.run_id }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n"
)
REUSE_CONCURRENCY = (
    "concurrency:\n"
    "  # Draft and ready runs for the same pull request head use separate groups.\n"
    "  # Different pull requests and different heads also keep their own runs.\n"
    "  group: >-\n"
    "    ${{ github.workflow }}-${{ github.event.pull_request.number }}-${{\n"
    "    github.event.pull_request.draft }}-${{\n"
    "    github.event.pull_request.head.sha || github.run_id }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n"
)
SECRETS_CONCURRENCY = (
    "concurrency:\n"
    "  # One group per event, pull request number, draft state and head commit: draft\n"
    "  # and ready runs of one head use separate groups, so a late draft event cannot\n"
    "  # cancel the ready run; an event for an older head cannot cancel the run of a\n"
    "  # newer one, and the event name separates pull_request_target, push and\n"
    "  # merge_group runs (tests/test_required_triggers.py; the draft and event-name\n"
    "  # pieces: tests/test_secret_scope.py). A late draft run still ends as the\n"
    "  # newest run of this workflow for the head and fails closed at the draft stop.\n"
    "  group: >-\n"
    "    ${{ github.workflow }}-${{ github.event_name }}-${{\n"
    "    github.event.pull_request.number }}-${{\n"
    "    github.event.pull_request.draft }}-${{\n"
    "    github.event.pull_request.head.sha || github.run_id }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request_target' }}\n"
)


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


def _fault_line(fault: str) -> int:
    """Return the line number of a `<scope>:<line>: <name>` fault."""
    return int(fault.split(": ", 1)[0].rsplit(":", 1)[1])


def _wrapped_read_faults(source: str) -> list[str]:
    """Return `<scope>:<line>: <name>` faults for read names passed as `call_within`'s function argument.

    The shared scanner exempts that argument (`_allowed_call_within_fn`); scopes follow its `_enter_ast_scope`.
    Raises ValueError when the tree exceeds `MAX_AST_NODES` nodes."""
    faults: list[str] = []
    stack: list[tuple[str, ast.AST]] = [("<module>", ast.parse(source))]
    for _ in range(MAX_AST_NODES + 1):  # bound: at most MAX_AST_NODES nodes before raising ValueError
        if not stack:
            return faults
        scope, node = stack.pop()
        child_scope, _defs, _def_faults = _enter_ast_scope(node, scope, False, 0)
        fn = _allowed_call_within_fn(node) if isinstance(node, ast.Call) else None
        name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
        if fn is not None and name in READ_CALL_NAMES:
            faults.append(f"{scope}:{fn.lineno}: {name}")
        stack.extend((child_scope, child) for child in reversed(tuple(ast.iter_child_nodes(node))))  # bound: one node
    raise ValueError(f"AST exceeds {MAX_AST_NODES} nodes")


def raw_read_faults(source: str) -> list[str]:
    """Return `<scope>:<line>: <name>` raw-read faults in line order, `call_within` arguments included.

    `filesystem_call_faults` in `test_scope_owners` lists every filesystem name outside `call_within`; this audit
    keeps the read names alone, since the audited modules may list and stat files but read them only through
    `read_config`. A read passed to `call_within` has a deadline but not `read_config`'s byte cap, so
    `_wrapped_read_faults` adds those the shared scanner exempts."""
    shared = [fault for fault in filesystem_call_faults(source) if fault.rsplit(": ", 1)[-1] in READ_CALL_NAMES]
    return sorted(shared + _wrapped_read_faults(source), key=_fault_line)


def unbounded_read_faults() -> list[str]:
    """Return `file:line` faults for raw file-read calls outside the shared reader in `READER_FILE`."""
    faults: list[str] = []
    # bound: len(BOUNDED_READ_FILES) modules; test_scope_owners audits the reader module itself.
    for path in BOUNDED_READ_FILES:
        faults.extend(f"{path.name}: {fault}: raw read outside {READER_FILE}"
                      for fault in raw_read_faults(_read_workflow_text(path)))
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
                    keys = GROUP_KEYS_BY_WORKFLOW.get(filename, GROUP_KEYS)
                    self.assertEqual(group_faults(text, filename, keys), [])

    def test_repository_workflows_are_valid_unique_key_yaml(self) -> None:
        """Load every repository workflow with the shared loader and require a mapping."""
        files = workflow_files()
        self.assertGreater(len(files), 0)
        for path in files:
            with self.subTest(workflow=path.name):
                self.assertIsInstance(load_unique_yaml(_read_workflow_text(path)), dict)

    def test_test_modules_use_bounded_reads_only(self) -> None:
        """Require bounded reads in the audited modules and verify the raw-read detector on planted calls."""
        self.assertTrue(raw_read_faults(_read_workflow_text(TESTS_DIR / READER_FILE)))
        self.assertEqual(unbounded_read_faults(), [])
        sample = "p.read_text()\np.read_bytes()\nopen('x')\np.open()\np.exists()\n"
        self.assertEqual(
            raw_read_faults(sample),
            ["<module>:1: read_text", "<module>:2: read_bytes", "<module>:3: open", "<module>:4: open"],
        )

    def test_raw_read_audit_flags_deadline_only_reads(self) -> None:
        """A read passed to `call_within` has a deadline but no byte cap, so the audit flags it like a bare read."""
        sample = (
            'call_within("read fixture", path.read_text, encoding="utf-8")\n'
            'call_within("read bytes", fn=path.read_bytes)\n'
            "def load():\n"
            '    return call_within("open", open, "x")\n'
            'call_within("stat", path.exists)\n'
        )
        self.assertEqual(
            raw_read_faults(sample),
            ["<module>:1: read_text", "<module>:2: read_bytes", "load:4: open"],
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

    def test_loader_refuses_unreadable_tagged_numbers(self) -> None:
        """An int or float scalar PyYAML cannot read raises a YAML error with its line, the scalar (its length past
        MAX_SHOWN_SCALAR) and the conversion error's first clause, in the plain load and in the strict decode of a
        source load; valid tagged numbers decode as before."""
        int_reason, float_reason = "invalid literal for int() with base 10", "could not convert string to float"
        widest, too_wide = "x" * unique_yaml.MAX_SHOWN_SCALAR, "x" * (unique_yaml.MAX_SHOWN_SCALAR + 1)
        cases = (("!!int ''", "integer '': no digits"), ('!!int ""', "integer '': no digits"),
                 ("!!float ''", "float '': no digits"), ("!!int _", "integer '_': no digits"),
                 ("!!int x", f"integer 'x': {int_reason}"), ("!!float x", f"float 'x': {float_reason}"),
                 (f"!!int {widest}", f"integer '{widest}': {int_reason}"),
                 (f"!!float {too_wide}", f"float of {len(too_wide)} characters: {float_reason}"))
        for scalar, problem in cases:  # bound: eight unreadable numbers
            with self.subTest(scalar=scalar[:20]):
                self._assert_number_refused(f"version: {scalar}\n", f"invalid YAML {problem}")
        valid = load_unique_yaml("[!!int 7, !!int -0x1A, !!float .5, !!float -.inf]")
        self.assertEqual([(type(item), item) for item in valid],
                         [(int, 7), (int, -26), (float, 0.5), (float, -math.inf)])
        long_reason = unique_yaml._number_problem("integer", "x", ValueError("a" * 200))
        self.assertEqual(long_reason, "invalid YAML integer 'x': " + "a" * unique_yaml.MAX_SHOWN_REASON)

    def test_number_fault_traceback_omits_an_oversized_scalar(self) -> None:
        """A refused number's YAML error does not chain the conversion error, so neither the plain load nor the
        strict decode of a source load prints a 10000-character scalar in its traceback; the problem names the
        scalar by its length."""
        scalar = "x" * 10000
        for raised in self._number_errors(f"version: !!float {scalar}\n"):  # bound: two load paths
            printed = "".join(traceback.format_exception(raised))
            self.assertIsNone(raised.__cause__)
            self.assertNotIn(scalar, printed)
            self.assertIn("of 10000 characters", printed)

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_loader_names_the_decimal_digit_limit(self) -> None:
        """A `!!int` decimal past Python's conversion limit is a YAML error naming its length and the limit; an
        untagged one already fails the source load (the job id test in test_required_triggers.py)."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        sys.set_int_max_str_digits(sys.int_info.default_max_str_digits)
        digits = sys.int_info.default_max_str_digits + 1
        self._assert_number_refused(
            f"version: !!int {'9' * digits}\n",
            f"invalid YAML integer of {digits} characters: Exceeds the limit "
            f"({sys.int_info.default_max_str_digits} digits) for integer string conversion",
        )

    def test_depth_fault_names_its_line(self) -> None:
        """64 nested collections load in full and the 65th reports its opening line."""
        nested = load_unique_yaml("[" * 64 + "a" + "]" * 64)
        for _ in range(63):  # bound: 63 nested levels
            self.assertIsInstance(nested, list)
            self.assertEqual(len(nested), 1)
            nested = nested[0]
        self.assertEqual(nested, ["a"])
        with self.assertRaises(YAMLError) as raised:
            load_unique_yaml("[" * 64 + "\n [a]" + "]" * 64)
        self.assertEqual(str(raised.exception), "YAML collection depth exceeds 64 at line 2")

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_yaml_version_digit_limit_names_directive_line(self) -> None:
        """Padded major and minor versions load at the digit limit and fault at the directive above it."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        limit = sys.int_info.default_max_str_digits
        sys.set_int_max_str_digits(limit)
        for version, last_digit in (("{}.2", "1"), ("1.{}", "2")):  # bound: two version components
            with self.subTest(version=version):
                at_limit = "0" * (limit - 1) + last_digit
                prefix = "# heading\n%YAML "
                body = "\n---\nname: demo\n"
                self.assertEqual(load_unique_yaml(prefix + version.format(at_limit) + body), {"name": "demo"})
                with self.assertRaises(yaml.scanner.ScannerError) as raised:
                    load_unique_yaml(prefix + version.format("0" + at_limit) + body)
                self.assertEqual(raised.exception.problem, "YAML version number exceeds Python's integer digit limit")
                self.assertEqual((raised.exception.problem_mark.line, raised.exception.problem_mark.column), (1, 0))

    def test_total_node_limit_is_optional(self) -> None:
        """The default loads 20,001 nodes and an explicit limit of 20,000 refuses the last node."""
        first = ["x"] * 10_000
        second = ["x"] * 9_998
        text = f"[[{', '.join(first)}], [{', '.join(second[:-1])},\n x]]"
        self.assertEqual(load_unique_yaml(text), [first, second])
        with self.assertRaises(yaml.composer.ComposerError) as raised:
            load_unique_yaml(text, node_limit=20_000)
        self.assertEqual(raised.exception.problem, "document exceeds 20000 nodes")
        self.assertEqual((raised.exception.problem_mark.line, raised.exception.problem_mark.column), (1, 1))

    def test_long_sexagesimal_number_is_refused_before_conversion(self) -> None:
        """A 64-character tagged sexagesimal integer loads and 65-character ints and floats fail."""
        self.assertEqual(load_unique_yaml("a: !!int 1:30"), {"a": 90})
        widest = "1" + ":59" * 21
        self.assertEqual(load_unique_yaml(f"a: !!int {widest}"), {"a": 2 * 60**21 - 1})
        too_wide = "10" + ":59" * 21
        self._assert_number_refused(
            f"a: !!int {too_wide}\n", "invalid YAML integer of 65 characters: sexagesimal number exceeds 64 characters",
        )
        self._assert_number_refused(
            f"a: !!float {too_wide}\n", "invalid YAML float of 65 characters: sexagesimal number exceeds 64 characters",
        )

    def test_mapping_keys_sharing_one_hash_are_bounded(self) -> None:
        """Eight keys with one hash load as distinct entries.

        A ninth distinct key with that hash reports its line, whether its type is the same or different.
        A repeat of an earlier key is reported as a duplicate even when its hash bucket is full.
        """
        stride = sys.hash_info.modulus
        eight = "".join(f"{i * stride}: item\n" for i in range(1, 9))  # bound: eight colliding keys
        self.assertEqual(len(load_unique_yaml(eight)), 8)
        with self.assertRaises(unique_yaml.yaml.constructor.ConstructorError) as raised:
            load_unique_yaml(f"{eight}{9 * stride}: item\n")
        self.assertEqual(raised.exception.problem, "more than 8 keys of one mapping share a hash")
        self.assertEqual(raised.exception.problem_mark.line, 8)
        with self.assertRaises(unique_yaml.yaml.constructor.ConstructorError) as raised:
            load_unique_yaml(f"{eight}0.0: item\n")
        self.assertEqual(raised.exception.problem, "more than 8 keys of one mapping share a hash")
        self.assertEqual(raised.exception.problem_mark.line, 8)
        with self.assertRaises(unique_yaml.DuplicateKeyError) as raised:
            load_unique_yaml(f"{eight}{1 * stride}: item\n")
        self.assertTrue(raised.exception.problem.startswith("found duplicate key"))
        self.assertEqual(raised.exception.problem_mark.line, 8)

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_unreadable_core_integer_is_a_marked_fault(self) -> None:
        """A plain leading-zero integer past Python's decimal digit limit reports its length and line."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        limit = sys.int_info.default_max_str_digits
        sys.set_int_max_str_digits(limit)
        with self.assertRaises(YAMLError) as raised:
            load_unique_yaml(f"a: 0{'1' * limit}\n")
        self.assertEqual(
            str(raised.exception),
            f"plain YAML scalar of {limit + 1} characters disagrees with YAML 1.2 core at line 1",
        )

    def _number_errors(self, text: str) -> tuple[YAMLError, YAMLError]:
        """Return the YAML errors that the plain load and the strict decode of a source load of ``text`` raise;
        each load must raise one."""
        with self.assertRaises(YAMLError) as plain:
            load_unique_yaml(text)
        source = unique_yaml.YamlSource()
        load_unique_yaml(text, source=source)
        with self.assertRaises(YAMLError) as strict:
            unique_yaml.construct_strict_yaml(source)
        return plain.exception, strict.exception

    def _assert_number_refused(self, text: str, problem: str) -> None:
        """Check that the plain load and the strict decode of a source load both raise ``problem`` at line 0."""
        for raised in self._number_errors(text):  # bound: two load paths
            self.assertEqual((raised.problem, raised.problem_mark.line), (problem, 0))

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


if __name__ == "__main__":
    unittest.main()

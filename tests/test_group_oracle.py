# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Regression tests for workflow YAML loading, concurrency groups and bounded reads."""

from __future__ import annotations

import ast
import copy
import datetime
import errno
import itertools
import os
import pathlib
import runpy
import socket
import subprocess
import tempfile
import unittest
from typing import NamedTuple
from unittest import mock

try:
    import bounded_read
    import unique_yaml
    from test_pin_oracle import MISSING_YAML, _missing_yaml_outcome
    from test_required_triggers import GOOD, GROUP_KEYS, K, ROOT, _read_workflow_text, group_faults, workflow_files
    from unique_yaml import YAMLError, load_unique_yaml, yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests import bounded_read  # type: ignore[no-redef]
    from tests import unique_yaml  # type: ignore[no-redef]
    from tests.test_pin_oracle import MISSING_YAML, _missing_yaml_outcome  # type: ignore[no-redef]
    from tests.test_required_triggers import (  # type: ignore[no-redef]
        GOOD, GROUP_KEYS, K, ROOT, _read_workflow_text, group_faults, workflow_files,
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

LITERAL_NUMBER = "${{ format('{0}', 'github.event.pull_request.number') }}-${{ github.event.pull_request.head.sha }}"
FORMAT_K = "${{ format('{0}-{1}', github.event.pull_request.number, github.event.pull_request.head.sha) }}"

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
        tuple(f"concurrency group misses {key}" for key in GROUP_KEYS),
    ),
    PlantedCase("p2", f"{GOOD}concurrency:\n  group: >- # one per pull request\n    {K}\n", ()),
    PlantedCase(
        "p3",
        f"{GOOD}concurrency:\n  group: '{LITERAL_NUMBER.replace(chr(39), chr(39) * 2)}'\n",
        ("concurrency group misses github.event.pull_request.number",),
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
    sq_format = FORMAT_K.replace("'", "''")
    blocks = (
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

    def test_repository_workflow_fallbacks_are_refused(self) -> None:
        """Known limit: The three repository groups currently use an unsupported run-ID fallback."""
        verbatim_pairs = (
            ("codeql.yml", CODEQL_CONCURRENCY),
            ("reuse.yml", REUSE_CONCURRENCY),
            ("secrets.yml", SECRETS_CONCURRENCY),
        )
        for filename, block in verbatim_pairs:
            with self.subTest(workflow=filename):
                workflow_text = _read_workflow_text(WORKFLOWS / filename)
                self.assertIn(block, workflow_text)
                self.assertEqual(group_faults(workflow_text, filename),
                                 [f"{filename}: unsupported concurrency group expression"])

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
        """Replay p1 and p3-p6 as faults for their original causes and accept the folded p2."""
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
            (f"{GOOD}base: &b\n  group: {K}\nconcurrency:\n  <<: *b\n", "merge key"),
            (GOOD, "missing top-level concurrency mapping"),
            (f"concurrency: {K}\n", "missing top-level concurrency mapping"),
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
            [f"oracle.yml: concurrency group misses {key}" for key in GROUP_KEYS],
        )
        self.assertEqual(group_faults(f"{GOOD}concurrency:\n  group: {K}\n", "oracle.yml"), [])

    def test_loader_refuses_unhashable_keys_and_oversized_mappings(self) -> None:
        """Refuse a list key and a mapping above the bound; accept a mapping exactly at the bound."""
        with self.assertRaisesRegex(YAMLError, "unhashable key"):
            load_unique_yaml("? [main]\n: value\n")
        with mock.patch.object(unique_yaml, "MAX_NODES", 2):
            self.assertEqual(load_unique_yaml("a: 1\nb: 2\n"), {"a": 1, "b": 2})
            with self.assertRaisesRegex(YAMLError, "mapping exceeds 2 entries"):
                load_unique_yaml("a: 1\nb: 2\nc: 3\n")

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

    def test_review_folded_group_tab_matches_yaml(self) -> None:
        """Accept 4771179697 and decode a tab after four indentation spaces the same way as safe_load."""
        for content in ("\t", "\tz"):
            with self.subTest(content=content):
                text = f"{GOOD}concurrency:\n  group: >-\n    {K}\n    {content}\n"
                decoded = load_unique_yaml(text)["concurrency"]["group"]
                self.assertEqual(decoded, f"{K}\n{content}")
                self.assertEqual(decoded, yaml.safe_load(text)["concurrency"]["group"])
                self.assertEqual(group_faults(text, "ok.yml"), [])

    def test_folded_groups_replay_fixed_corpus_edges(self) -> None:
        """Accept expressions across folded blank and indented lines; refuse a folded control character."""
        prefix = (
            f"{GOOD}concurrency:\n  group: >-\n"
            "    ${{ github.event.pull_request.number }}-${{\n"
        )
        ref = "github.event.pull_request.head.sha }}"
        for suffix, whitespace in ((f"\n    {ref}\n", "\n"), (f"      {ref}\n", "\n  ")):
            with self.subTest(suffix=suffix):
                text = prefix + suffix
                decoded = "${{ github.event.pull_request.number }}-${{" + whitespace + ref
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
    """Regressions for bounded reads that fail inside the child."""

    def _stalled_reader(self) -> mock.Mock:
        """Return a child stub that times out on the read and drains its pipes during cleanup."""
        reader = mock.Mock(spec=subprocess.Popen)
        reader.pid = 2468
        reader.returncode = None
        reader.stdout = mock.Mock()
        reader.stderr = mock.Mock()
        reader.communicate.side_effect = [subprocess.TimeoutExpired("reader", 1), (b"", b"")]
        return reader

    def test_cleanup_retries_wait_after_a_timeout(self) -> None:
        """Kill before waiting, retry once, drain output, then report the original read timeout."""
        reader = self._stalled_reader()
        active = []

        def wait(timeout: float) -> int:
            if reader.wait.call_count == 1:
                raise subprocess.TimeoutExpired("reader", timeout)
            reader.returncode = 1
            return reader.returncode

        reader.wait.side_effect = wait
        with mock.patch.object(bounded_read.subprocess, "_active", active, create=True):
            with self.assertRaisesRegex(TimeoutError, "workflow.yml: read did not finish within 1 s"):
                bounded_read._communicate_reader(reader, pathlib.Path("workflow.yml"), 1)
            self.assertEqual(active, [])
        self.assertEqual(reader.method_calls, [
            mock.call.communicate(timeout=1),
            mock.call.kill(),
            mock.call.wait(timeout=bounded_read.REAP_DEADLINE_S),
            mock.call.wait(timeout=bounded_read.REAP_DEADLINE_S),
            mock.call.communicate(timeout=bounded_read.REAP_DEADLINE_S),
            mock.call.stdout.close(),
            mock.call.stderr.close(),
        ])

    def test_cleanup_wait_timeout_names_pid_and_retains_reader(self) -> None:
        """Two exhausted waits report the PID and register that child for CPython's later cleanup."""
        reader = self._stalled_reader()
        reader.wait.side_effect = subprocess.TimeoutExpired("reader", 5)
        active = []
        with mock.patch.object(bounded_read.subprocess, "_active", active, create=True):
            with self.assertRaisesRegex(TimeoutError, r"workflow\.yml: reader PID 2468 cleanup exceeded"):
                bounded_read._communicate_reader(reader, pathlib.Path("workflow.yml"), 1)
        self.assertEqual(active, [reader])
        reader.kill.assert_called_once_with()
        self.assertEqual(reader.wait.call_args_list, [mock.call(timeout=bounded_read.REAP_DEADLINE_S)] * 2)

    def test_interrupt_during_cleanup_wait_propagates_after_retry(self) -> None:
        """A second interrupt still leaves a killed reader registered and propagates KeyboardInterrupt."""
        reader = self._stalled_reader()
        reader.communicate.side_effect = KeyboardInterrupt("communication")
        interrupt = KeyboardInterrupt("cleanup wait")
        reader.wait.side_effect = [interrupt, subprocess.TimeoutExpired("reader", 5)]
        active = []
        with (
            mock.patch.object(bounded_read.subprocess, "_active", active, create=True),
            self.assertRaises(KeyboardInterrupt) as raised,
        ):
            bounded_read._communicate_reader(reader, pathlib.Path("workflow.yml"), 1)
        self.assertIs(raised.exception, interrupt)
        self.assertEqual(active, [reader])
        self.assertEqual(reader.method_calls, [
            mock.call.communicate(timeout=1),
            mock.call.kill(),
            mock.call.wait(timeout=bounded_read.REAP_DEADLINE_S),
            mock.call.wait(timeout=bounded_read.REAP_DEADLINE_S),
            mock.call.stdout.close(),
            mock.call.stderr.close(),
        ])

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
        self.assertEqual(raised.exception.errno, errno.EINVAL)
        self.assertEqual(raised.exception.filename, pipe)
        self.assertEqual(raised.exception.strerror, "expected a regular file")
        communicate.assert_called_once()
        self.assertEqual(communicate.call_args.args[0].returncode, 2)

    def test_embedded_nul_raises_value_error(self) -> None:
        """Replay 4771179631 and raise ValueError for an embedded NUL."""
        with self.assertRaisesRegex(ValueError, "embedded null byte"):
            bounded_read.read_text_within(pathlib.Path("a\x00b"))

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
                self.assertRaisesRegex(OSError, message),
            ):
                bounded_read.read_text_within(pathlib.Path("unused"))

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

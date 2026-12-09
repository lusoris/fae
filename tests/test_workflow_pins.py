# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check action pins in workflows and local action metadata.

PyYAML decides which nodes are mapping keys. The reader accepts only a block
mapping's bare `uses: <value>` with a plain value on the same line. Remote
references need a full lowercase commit ID and a version comment. Local
references must point inside the workflow or action directories and take no
version comment.

Other forms of the `uses` key, `uses` mappings inside complex keys, duplicate
scalar keys, merge keys, and invalid YAML produce faults. In keys and values,
mappings require the `tag:yaml.org,2002:map` tag and sequences require the
`tag:yaml.org,2002:seq` tag. The scanner refuses anchors, aliases, and `%TAG`
directives at their source lines.

Scalar keys support string, integer, float, boolean, and null tags. A key with
the YAML value tag is read as a string only if its scalar text is exactly `=`.
Keys resolve by PyYAML's YAML 1.1 rules, so `1e3` is a string key and
`1.0e+3` a float key. Duplicate scalar identities pair the resolved tag with
the constructed value's canonical string. The shared scalar guard limits
integer and float text to 64 characters before construction. The reader
bounds input lines and composed nodes. An event pre-pass limits collection
nesting before composing. The word `uses` can occur in comments and scalar content.

GitHub Actions accepts anchors and aliases in workflows (GitHub Changelog,
2025-09-18, "Actions: YAML anchors and non-public workflow templates", and
GitHub Docs, "Reusing workflow configurations"). This check fails closed on
anchors and aliases so each `uses:` entry is read once at its own source
position.
"""

from __future__ import annotations

import itertools
import math
import pathlib
import re
import sys
import tempfile
import time
import unittest
from collections.abc import Callable, Iterator
from contextlib import closing
from functools import partial
from unittest import mock

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
ACTIONS = ROOT / ".github" / "actions"
PINNED = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}")
VERSION_COMMENT = re.compile(r"\s+#\s+v\d\S*")
SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"
LOCAL = re.compile(rf"\./\.github/(?:actions/{SEGMENT}(?:/{SEGMENT})*|workflows/{SEGMENT}\.ya?ml)")
COMMENT = re.compile(r"^\s*#")
MAX_FILES = 64
MAX_LINES = 5000
PIN = "3d3c42e5aac5ba805825da76410c181273ba90b1"
MAX_NODES = 10_000
MAX_DEPTH = 64
MAX_NUMERIC_SCALAR_CHARS = 64
YAML_TAG = "tag:yaml.org,2002:"
SCALAR_KEY_TAGS = frozenset(f"{YAML_TAG}{tag}" for tag in ("str", "int", "float", "bool", "null"))
NUMERIC_SCALAR_TAGS = frozenset((f"{YAML_TAG}int", f"{YAML_TAG}float"))
ANCHOR_ALIAS_FAULT = "anchors and aliases are not allowed"
UNSUPPORTED_USES = "unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`"
YAML_BREAK = re.compile(r"\r\n|[\r\n\x85\u2028\u2029]")
VALUE_SEPARATOR = re.compile(r": +")
MISSING_YAML = (
    "PyYAML is required to run the workflow pin oracle tests; install it in an active virtual environment with "
    "`python3 -m pip install --require-hashes -r requirements-test.txt` or from a distribution package"
)
_CpuSample = tuple[Callable[[], object], object]


def guard_numeric_scalar(node: yaml.ScalarNode, *, role: str) -> None:
    """Reject oversized integer and float text at the scalar's source mark."""
    if node.tag in NUMERIC_SCALAR_TAGS and len(node.value) > MAX_NUMERIC_SCALAR_CHARS:
        raise yaml.constructor.ConstructorError(
            None, None, f"numeric {role} exceeds {MAX_NUMERIC_SCALAR_CHARS} characters", node.start_mark,
        )


if yaml is not None:

    class _PinLoader(yaml.SafeLoader):
        """Compose bounded YAML trees with supported, unique scalar keys and no merge keys."""

        def __init__(self, stream: str) -> None:
            """Start a node budget for the entire stream."""
            super().__init__(stream)
            self.nodes_left = MAX_NODES

        # Node events may start at an earlier tag or never be emitted for malformed input.
        def fetch_anchor(self) -> None:
            """Refuse an anchor at its scanner mark before a parser event can use it."""
            raise yaml.composer.ComposerError(None, None, ANCHOR_ALIAS_FAULT, self.get_mark())

        def fetch_alias(self) -> None:
            """Refuse an alias at its scanner mark before a parser event can use it."""
            raise yaml.composer.ComposerError(None, None, ANCHOR_ALIAS_FAULT, self.get_mark())

        def scan_directive_name(self, start_mark: yaml.Mark) -> str:
            """Refuse TAG at its directive mark before scanning the payload."""
            name = super().scan_directive_name(start_mark)
            if name == "TAG":
                raise yaml.composer.ComposerError(None, None, "TAG directives are not allowed", start_mark)
            return name

        def parse_block_mapping_key(self) -> yaml.events.Event:
            """Preserve the explicit marker on a block mapping key event."""
            token = self.peek_token()
            return self._mark_explicit_key(token, super().parse_block_mapping_key())

        def parse_flow_mapping_key(self, first: bool = False) -> yaml.events.Event:
            """Preserve the explicit marker on a brace-delimited mapping key event."""
            if not first and self.check_token(yaml.tokens.FlowEntryToken):
                # The parent skips this comma before it inspects the key.
                self.get_token()
                first = True
            token = self.peek_token()
            return self._mark_explicit_key(token, super().parse_flow_mapping_key(first=first))

        def parse_flow_sequence_entry_mapping_key(self) -> yaml.events.Event:
            """Preserve the explicit marker on a mapping key event inside a flow sequence."""
            token = self.peek_token()
            return self._mark_explicit_key(token, super().parse_flow_sequence_entry_mapping_key())

        @staticmethod
        def _mark_explicit_key(token: yaml.tokens.Token, event: yaml.events.Event) -> yaml.events.Event:
            """Record the scanner mark of a key token that consumes a source character."""
            if isinstance(token, yaml.tokens.KeyToken) and token.start_mark.index < token.end_mark.index:
                event.explicit_key_mark = token.start_mark
            return event

        def compose_node(self, parent: yaml.Node | None, index: object) -> yaml.Node:
            """Charge each node and retain the source location of each mapping key."""
            event = self.peek_event()
            if self.nodes_left == 0:
                raise yaml.composer.ComposerError(None, None, f"node count exceeds {MAX_NODES}", event.start_mark)
            self.nodes_left -= 1
            try:
                node = super().compose_node(parent, index)
            except RecursionError as exc:
                raise yaml.composer.ComposerError(
                    None, None, "YAML nesting exceeds parser recursion limit", event.start_mark,
                ) from exc
            if isinstance(parent, yaml.MappingNode) and index is None:
                if not hasattr(parent, "pin_key_marks"):
                    parent.pin_key_marks = []
                parent.pin_key_marks.append(getattr(event, "explicit_key_mark", event.start_mark))
            return node

        def compose_mapping_node(self, anchor: str | None) -> yaml.MappingNode:
            """Enforce the mapping tag and refuse duplicate scalar keys and merge keys."""
            self._check_collection_tag(yaml.MappingNode, "map")
            mapping = super().compose_mapping_node(anchor)
            spellings: set[str] = set()
            resolved: set[tuple[str, str]] = set()
            for position, (key, _) in enumerate(mapping.value):
                mark = mapping.pin_key_marks[position]
                if key.tag == f"{YAML_TAG}merge":
                    raise yaml.composer.ComposerError(None, None, "merge key is not allowed", mark)
                if not isinstance(key, yaml.ScalarNode):
                    continue
                identity = self._scalar_identity(key)
                if key.value in spellings or identity in resolved:
                    raise yaml.composer.ComposerError(None, None, f"duplicate scalar key {key.value!r}", mark)
                spellings.add(key.value)
                resolved.add(identity)
            return mapping

        def compose_sequence_node(self, anchor: str | None) -> yaml.SequenceNode:
            """Enforce the sequence tag before composing the sequence."""
            self._check_collection_tag(yaml.SequenceNode, "seq")
            return super().compose_sequence_node(anchor)

        def _check_collection_tag(self, kind: type[yaml.Node], expected: str) -> None:
            """Check the collection tag at the start event using the composer's resolution rule."""
            event = self.peek_event()
            tag = event.tag
            if tag in (None, "!"):
                tag = self.resolve(kind, None, event.implicit)
            if tag != f"{YAML_TAG}{expected}":
                raise yaml.composer.ComposerError(None, None, f"unsupported collection tag {tag!r}", event.start_mark)

        def _scalar_identity(self, key: yaml.ScalarNode) -> tuple[str, str]:
            """Normalize value-tagged equals and pair the resolved tag with canonical scalar text."""
            mark = key.start_mark
            if key.tag == f"{YAML_TAG}value" and key.value == "=":
                key.tag = f"{YAML_TAG}str"
            if key.tag not in SCALAR_KEY_TAGS:
                raise yaml.constructor.ConstructorError(None, None, f"unsupported scalar key tag {key.tag!r}", mark)
            guard_numeric_scalar(key, role="key")
            try:
                value = self.construct_object(key)
            except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
                raise yaml.constructor.ConstructorError(None, None, str(exc), mark) from exc
            if key.tag == f"{YAML_TAG}float":
                if math.isnan(value):
                    return key.tag, "nan"
                if math.isinf(value):
                    return key.tag, "inf" if value > 0 else "-inf"
                return key.tag, repr(0.0 if value == 0.0 else value)
            if key.tag == f"{YAML_TAG}bool":
                return key.tag, "true" if value else "false"
            if key.tag == f"{YAML_TAG}null":
                return key.tag, "null"
            return key.tag, str(value)


def _check_depth(text: str) -> None:
    """Reject anchors, aliases, TAG directives, and deep collections before composition."""
    depth = 0
    # A collection contributes at most two events, plus two for a one-node document.
    with closing(yaml.parse(text, Loader=_PinLoader)) as events:
        for _ in range(4 * MAX_NODES + 2):
            try:
                event = next(events, None)
            except (yaml.reader.ReaderError, yaml.scanner.ScannerError, yaml.parser.ParserError,
                    ValueError, OverflowError):
                # Composing preserves earlier duplicate-key faults and supplies scanner marks.
                return
            if event is None:
                return
            if isinstance(event, yaml.events.CollectionStartEvent):
                depth += 1
                if depth > MAX_DEPTH:
                    raise yaml.composer.ComposerError(None, None, f"YAML nesting exceeds {MAX_DEPTH}",
                                                      event.start_mark)
            elif isinstance(event, yaml.events.CollectionEndEvent):
                depth -= 1


def _compose_documents(text: str) -> Iterator[yaml.Node]:
    """Compose bounded documents and report unmarked scanner errors at the live scanner mark."""
    loader = _PinLoader(text)
    try:
        with closing(yaml.compose_all(text, Loader=lambda _stream: loader)) as documents:
            yield from itertools.islice(documents, MAX_NODES + 1)
    except (ValueError, OverflowError) as exc:
        raise yaml.composer.ComposerError(None, None, str(exc), loader.get_mark()) from exc


def workflow_files() -> list[pathlib.Path]:
    """Return the workflow files of this repository; more than MAX_FILES is an error, not a silent cut."""
    files = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    if len(files) > MAX_FILES:
        raise ValueError(f"{len(files)} workflow files, more than the bound of {MAX_FILES}")
    return files


def action_files(root: pathlib.Path = ACTIONS) -> list[pathlib.Path]:
    """Return the local action metadata files under root; more than MAX_FILES is an error, not a silent cut."""
    found = itertools.islice(itertools.chain(root.rglob("action.yml"), root.rglob("action.yaml")), MAX_FILES + 1)
    files = sorted(found)
    if len(files) > MAX_FILES:
        raise ValueError(f"more than {MAX_FILES} local action files under {root}")
    return files


def ref_fault(ref: str, rest: str) -> str | None:
    """Return why the reference of one `uses:` line is refused, or None when it passes."""
    if ref.startswith("./"):
        if not LOCAL.fullmatch(ref):
            return f"{ref} is a local action outside .github/actions and .github/workflows"
        if VERSION_COMMENT.fullmatch(rest):
            return f"{ref} is a local reference and takes no version comment"
        return None
    if not PINNED.fullmatch(ref):
        return f"{ref} is not pinned to a full commit id"
    if not VERSION_COMMENT.fullmatch(rest):
        return f"{ref} carries no version comment"
    return None


def _source(text: str, node: yaml.Node) -> str:
    """Return the original text between the composed node's source marks."""
    return text[node.start_mark.index:node.end_mark.index]


def _is_uses_key(key: yaml.Node) -> bool:
    """Identify a scalar mapping key by its composed value."""
    return isinstance(key, yaml.ScalarNode) and key.value == "uses"


def _plain_value(text: str, value: yaml.Node) -> bool:
    """Require a nonempty plain scalar whose composed value equals its source."""
    return (isinstance(value, yaml.ScalarNode) and value.style is None
            and bool(value.value) and _source(text, value) == value.value)


def _uses_fault(
    text: str, mapping: yaml.MappingNode, key: yaml.ScalarNode, value: yaml.Node, mark: yaml.Mark,
) -> tuple[str | None, int]:
    """Return a uses form fault or validate and count an accepted source spelling."""
    start = value.start_mark
    end = value.end_mark
    if (mapping.flow_style or mark.index != key.start_mark.index or _source(text, key) != "uses"
            or mark.line != start.line or mark.line != end.line or key.end_mark.column >= start.column
            or not VALUE_SEPARATOR.fullmatch(text, key.end_mark.index, start.index)
            or not _plain_value(text, value)):
        return UNSUPPORTED_USES, 0
    line_break = next(YAML_BREAK.finditer(text, end.index), None)
    line_end = line_break.start() if line_break else len(text)
    return ref_fault(value.value, text[end.index:line_end]), 1


def _mapping_faults(
    text: str, mapping: yaml.MappingNode, complex_key: yaml.Mark | None, complex_faults: set[int],
) -> tuple[list[tuple[yaml.Mark, str]], int]:
    """Check a mapping's uses entries and report an enclosing complex key once."""
    faults: list[tuple[yaml.Mark, str]] = []
    count = 0
    for position, (key, value) in enumerate(mapping.value):
        if not _is_uses_key(key):
            continue
        mark = mapping.pin_key_marks[position]
        fault, read = _uses_fault(text, mapping, key, value, mark)
        count += read
        if fault is not None:
            faults.append((mark, fault))
        if complex_key is not None and complex_key.index not in complex_faults:
            complex_faults.add(complex_key.index)
            if complex_key.line != mark.line or fault != UNSUPPORTED_USES:
                faults.append((complex_key, UNSUPPORTED_USES))
    return faults, count


def _walk_uses(text: str, root: yaml.Node, name: str) -> tuple[list[str], int]:
    """Walk the tree iteratively and check each uses entry at its source position."""
    stack = [(root, None)]
    faults: list[tuple[yaml.Mark, str]] = []
    complex_faults: set[int] = set()
    count = 0
    walk_limit = 2 * MAX_NODES
    for _ in range(walk_limit):
        if not stack:
            break
        node, complex_key = stack.pop()
        if isinstance(node, yaml.SequenceNode):
            stack.extend((child, complex_key) for child in reversed(node.value))
        elif isinstance(node, yaml.MappingNode):
            found, read = _mapping_faults(text, node, complex_key, complex_faults)
            faults.extend(found)
            count += read
            for position in range(len(node.value) - 1, -1, -1):
                key, value = node.value[position]
                mark = node.pin_key_marks[position]
                stack.append((value, complex_key))
                stack.append((key, complex_key or mark))
    if stack:
        raise yaml.composer.ComposerError(None, None, f"walk exceeds {walk_limit} node visits", stack[-1][0].start_mark)
    faults.sort(key=lambda fault: fault[0].index)
    return [f"{name}:{mark.line + 1}: {reason}" for mark, reason in faults], count


def _yaml_fault(text: str, name: str, error: yaml.YAMLError) -> str:
    """Format the parser's problem and source line, including unmarked reader errors."""
    if isinstance(error, yaml.MarkedYAMLError):
        return f"{name}:{error.problem_mark.line + 1}: YAML error: {error.problem}"
    position = error.position if isinstance(error, yaml.reader.ReaderError) else 0
    line = sum(1 for _ in YAML_BREAK.finditer(text, 0, position)) + 1
    reason = error.reason if isinstance(error, yaml.reader.ReaderError) else str(error)
    return f"{name}:{line}: YAML error: {reason}"


def compose_workflow(text: str, name: str) -> tuple[list[str], list[yaml.Node] | None]:
    """Return YAML trees within the line, depth, and node limits, or a fault."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"], None
    try:
        _check_depth(text)
        with closing(_compose_documents(text)) as documents:
            return [], list(documents)
    except yaml.YAMLError as exc:
        return [_yaml_fault(text, name, exc)], None


def inspect_workflow(text: str, name: str) -> tuple[list[str], int, list[yaml.Node] | None]:
    """Return pin faults, the accepted uses count, and the bounded trees, if composed."""
    faults, roots = compose_workflow(text, name)
    if roots is None:
        return faults, 0, None
    count = 0
    try:
        for root in roots:
            found, read = _walk_uses(text, root, name)
            faults.extend(found)
            count += read
    except yaml.YAMLError as exc:
        return [_yaml_fault(text, name, exc)], 0, None
    return faults, count, roots


def pin_faults(text: str, name: str) -> tuple[list[str], int]:
    """Return one-based faults and the number of uses keys in the accepted form."""
    faults, count, _ = inspect_workflow(text, name)
    return faults, count


class WorkflowPinTest(unittest.TestCase):
    """Pin rules for the uses: lines of the workflows."""

    def test_every_workflow_action_is_pinned(self) -> None:
        """Every workflow and local action of this repository passes, and they hold at least one uses: line."""
        files = workflow_files()
        self.assertTrue(files, "no workflow files found")
        faults: list[str] = []
        total = 0
        for path in [*files, *action_files()]:
            found, count = pin_faults(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())
            faults.extend(found)
            total += count
        self.assertGreater(total, 0, "no uses: line found; the check would pass vacuously")
        self.assertEqual(faults, [])

    def test_pinned_and_local_actions_pass(self) -> None:
        """Read four step pins and a job-level local workflow pin."""
        text = (
            "jobs:\n  check:\n    steps:\n"
            f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
            f"      - uses: github/codeql-action/init@{PIN}  # v4.39.5\n"
            "      - uses: ./.github/actions/setup\n"
            "      - uses: ./.github/actions/a/b\n"
            "  reuse:\n"
            "    uses: ./.github/workflows/reuse.yml\n"
        )
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 5))

    def test_original_five_reference_fixture_has_duplicate_key(self) -> None:
        """Refuse the original fixture at its repeated uses key before reaching the indentation error."""
        text = (
            f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
            f"        uses: github/codeql-action/init@{PIN}  # v4.39.5\n"
            "      - uses: ./.github/actions/setup\n"
            "      - uses: ./.github/actions/a/b\n"
            "    uses: ./.github/workflows/reuse.yml\n"
        )
        self._assert_yaml_error(text, 2, "duplicate scalar key 'uses'")

    def test_local_refs_outside_the_folders_are_refused(self) -> None:
        """A local reference outside .github/actions and .github/workflows, through .. or a hidden name is a fault."""
        for ref in ("./tools/act", "./.github/actions/../x", "./.github/actions/.hidden", "./x",
                    "./.github/workflows/sub/x.yml", "./.github/actions/"):
            with self.subTest(ref=ref):
                faults, count = pin_faults(f"      - uses: {ref}\n", "bad.yml")
                self.assertEqual(count, 1)
                self.assertEqual(faults, [f"bad.yml:1: {ref} is a local action outside .github/actions and "
                                          ".github/workflows"])

    def test_local_action_metadata_is_scanned(self) -> None:
        """Action metadata under the actions folder is found as action.yml and action.yaml, nested or not."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            self.assertEqual(action_files(root / "missing"), [])
            (root / "setup").mkdir()
            (root / "setup" / "action.yml").write_text("runs:\n  steps:\n    - uses: actions/checkout@v7\n",
                                                       encoding="utf-8")
            (root / "a" / "b").mkdir(parents=True)
            (root / "a" / "b" / "action.yaml").write_text("runs:\n  using: node24\n", encoding="utf-8")
            files = action_files(root)
            self.assertEqual([path.relative_to(root).as_posix() for path in files],
                             ["a/b/action.yaml", "setup/action.yml"])
            self.assertEqual(pin_faults(files[1].read_text(encoding="utf-8"), "setup/action.yml"),
                             (["setup/action.yml:3: actions/checkout@v7 is not pinned to a full commit id"], 1))

    def test_action_file_bound(self) -> None:
        """MAX_FILES action files are read; one more is an error, not a silent cut."""
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            for index in range(MAX_FILES + 1):
                (root / f"a{index}").mkdir()
            for index in range(MAX_FILES):
                (root / f"a{index}" / "action.yml").write_text("", encoding="utf-8")
            self.assertEqual(len(action_files(root)), MAX_FILES)
            (root / f"a{MAX_FILES}" / "action.yaml").write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                action_files(root)

    def test_tag_and_branch_are_refused(self) -> None:
        """A tag or a branch name in place of a commit id is a fault."""
        for ref in ("actions/checkout@v7", "actions/checkout@main"):
            with self.subTest(ref=ref):
                faults, _ = pin_faults(f"      - uses: {ref}  # v7\n", "bad.yml")
                self.assertEqual(faults, [f"bad.yml:1: {ref} is not pinned to a full commit id"])

    def test_short_or_uppercase_commit_id_is_refused(self) -> None:
        """A commit id one character short, with a non-hex character or upper case is a fault."""
        for pin in (PIN[:39], PIN[:39] + "g", PIN.upper()):
            with self.subTest(pin=pin):
                faults, _ = pin_faults(f"        uses: actions/checkout@{pin}  # v7.0.1\n", "bad.yml")
                self.assertEqual(len(faults), 1)
                self.assertIn("is not pinned", faults[0])

    def test_quoted_or_docker_reference_is_refused(self) -> None:
        """Shapes outside the allow-list, a quoted reference and a docker image, are faults."""
        for ref in (f'"actions/checkout@{PIN}"', "docker://alpine:3"):
            with self.subTest(ref=ref):
                faults, _ = pin_faults(f"        uses: {ref}  # v7.0.1\n", "bad.yml")
                self.assertEqual(len(faults), 1)

    def test_missing_version_comment_is_refused(self) -> None:
        """A pinned reference without a `# v<version>` comment is a fault."""
        for rest in ("", "  # pinned", "  #v7"):
            with self.subTest(rest=rest):
                faults, _ = pin_faults(f"        uses: actions/checkout@{PIN}{rest}\n", "bad.yml")
                self.assertEqual(faults, [f"bad.yml:1: actions/checkout@{PIN} carries no version comment"])

    def test_local_reference_refuses_only_version_comments(self) -> None:
        """A local reference accepts no comment or an ordinary comment, and refuses a version comment."""
        ref = "./.github/actions/setup"
        for rest, faults in (
            ("", []),
            ("  # set up", []),
            ("  # v7 ", []),
            ("  # v7", [f"w.yml:1: {ref} is a local reference and takes no version comment"]),
        ):
            with self.subTest(rest=rest):
                self.assertEqual(pin_faults(f"uses: {ref}{rest}\n", "w.yml"), (faults, 1))

    def test_version_comment_accepts_versions_without_trailing_space(self) -> None:
        """Accept the existing version shapes and refuse trailing whitespace."""
        ref = f"actions/checkout@{PIN}"
        for comment in ("  # v1", "  # v1.2.3", "  # v4-beta"):
            with self.subTest(comment=comment):
                self.assertIsNone(ref_fault(ref, comment))
                self.assertEqual(ref_fault(ref, comment + " "), f"{ref} carries no version comment")

    def test_references_with_final_newline_are_refused(self) -> None:
        """Require both remote and local references to consume the entire input."""
        remote = f"actions/checkout@{PIN}\n"
        self.assertEqual(ref_fault(remote, "  # v7"), f"{remote} is not pinned to a full commit id")
        local = "./.github/actions/setup\n"
        self.assertEqual(ref_fault(local, ""),
                         f"{local} is a local action outside .github/actions and .github/workflows")

    def test_line_bound(self) -> None:
        """A file at the line bound is read; one line more is a fault, not a silent cut."""
        at_bound = "\n" * (MAX_LINES - 1) + f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        self.assertEqual(pin_faults(at_bound, "edge.yml"), ([], 1))
        faults, count = pin_faults(at_bound + "\n", "edge.yml")
        self.assertEqual((len(faults), count), (1, 0))
        self.assertIn("more than the bound", faults[0])

    def test_other_uses_forms_are_refused(self) -> None:
        """Refuse other uses spellings and property placements that PyYAML cannot compose."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - "uses": actions/checkout@v7', "      - {uses: actions/checkout@v7}",
                     f"      - {{uses: actions/checkout@{PIN}}}  # v7.0.1", "      - 'uses': actions/checkout@v7",
                     "      - !!str uses: actions/checkout@v7", "      - uses:\n          actions/checkout@v7",
                     "      - uses : actions/checkout@v7", r'      - "\u0075ses": actions/checkout@v7',
                     r'      - !!str "\u0075ses": actions/checkout@v7', r'      - &k "\u0075ses": actions/checkout@v7',
                     r'      - ["\u0075ses": actions/checkout@v7]', "      - ? uses\n        : actions/checkout@v7",
                     "      - &s ? uses\n        : actions/checkout@v7",
                     "      - !!map ? |-\n          uses\n        : actions/checkout@v7",
                     r'      - {? "\u0075ses": actions/checkout@v7}',
                     r'      - {?"\u0075ses": actions/checkout@v7}',
                     "      - [? uses\n        : actions/checkout@v7]",
                     "      - - ? uses\n          : actions/checkout@v7"):
            with self.subTest(form=form):
                text = form + "\n" + pinned
                if form.startswith(("      - &k ", "      - &s ")):
                    self._assert_yaml_error(text, 1, "anchors and aliases are not allowed")
                elif form.startswith("      - !!map ?"):
                    self._assert_yaml_error(text, 1, "mapping keys are not allowed here")
                else:
                    self._assert_unsupported(text, 1, count=1)

    def _assert_unsupported(self, text: str, line: int, count: int = 0) -> None:
        """Assert the exact unsupported-form fault and the number of accepted uses keys."""
        self.assertEqual(pin_faults(text, "bad.yml"), ([f"bad.yml:{line}: {UNSUPPORTED_USES}"], count))

    def _assert_yaml_error(self, text: str, line: int, reason: str) -> None:
        """Assert one YAML fault on the specified line and an empty reference count."""
        self.assertEqual(pin_faults(text, "bad.yml"), ([f"bad.yml:{line}: YAML error: {reason}"], 0))

    def test_multiline_implicit_keys_raise_yaml_errors(self) -> None:
        """Refuse split implicit keys and report earlier anchors on their own lines."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        block = "mapping values are not allowed here"
        flow = "expected ',' or '}', but got ':'"
        forms = (
            ('- "us\\\n  es": actions/checkout@v4', 2, block),
            ('  "us\\\n  es": x', 2, block),
            ('- {"us\\\n  es": x}', 2, flow),
            ('      - "us\\\n        es": actions/checkout@v7', 2, block),
            ('      - name: x\n        "us\\\n        es": actions/checkout@v7', 3, "could not find expected ':'"),
            ('      - !!str &k "us\\\n        es": actions/checkout@v7', 1, "anchors and aliases are not allowed"),
            ('      - &k !<tag:yaml.org,2002:str> "us\\\n        es": actions/checkout@v7', 1,
             "anchors and aliases are not allowed"),
            ('      - {"us\\\n        es": actions/checkout@v7}', 2, flow),
            ('      - {a: 1, "us\\\n        es": actions/checkout@v7}', 2, flow),
            ('      - ["us\\\n        es": actions/checkout@v7]', 2, "expected ',' or ']', but got ':'"),
            ('      - "a\\"us\\\\\\\n        es": actions/checkout@v7', 2, block),
            ('      - "u\\\n        \\"s": actions/checkout@v4', 2, block),
            ('      - "us\\\n        e\\\n        s": actions/checkout@v4', 3, block),
        )
        for form, line, reason in forms:
            with self.subTest(form=form):
                self._assert_yaml_error(form + "\n" + pinned, line, reason)

    def test_unclosed_quoted_values_fail_at_yaml_eof(self) -> None:
        """PyYAML reports the end of the stream with or without a preceding pinned step."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for unclosed, line in (('      - "ubuntu-\\\n        24.04\n', 3), ('      - "ubuntu-\\\n', 2)):
            with self.subTest(unclosed=unclosed):
                self._assert_yaml_error(unclosed, line, "found unexpected end of stream")
                self._assert_yaml_error(pinned + unclosed, line + 1, "found unexpected end of stream")

    def test_continued_double_quoted_value_passes(self) -> None:
        """A double-quoted value continued across lines with a trailing backslash passes `pin_faults`."""
        matrix_text = (
            "jobs:\n"
            "  a:\n"
            "    strategy:\n"
            "      matrix:\n"
            "        os:\n"
            '          - "ubuntu-\\\n'
            '            24.04"\n'
        )
        run_text = (
            "steps:\n"
            "- run:\n"
            '    "echo \\\n'
            '    hello"\n'
        )
        for text in (matrix_text, run_text):
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        steps = (
            '      - run: "echo \\\n          hello"\n',
            '      - "run": "echo \\\n          hello"\n',
            '      - run:\n          "echo \\\n          hello"\n',
            '      - run:\n          "echo \\\n          more \\\n          hello"\n',
            '      - run:\n          "echo \\\n          \\": 1"\n',
        )
        for step in steps:
            with self.subTest(step=step):
                self.assertEqual(pin_faults(pinned + step, "ok.yml"), ([], 1))

    def test_yaml_reads_continued_values_and_refuses_implicit_keys(self) -> None:
        """PyYAML reads continued values and reports malformed keys at the closing line."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        keys = (
            ('      - "us\\\n        es"   : actions/checkout@v4', "mapping values are not allowed here"),
            ('      - {"us\\\n        es" : x}', "expected ',' or '}', but got ':'"),
            ('      - "us\\\n        es"\t: x', "found character '\\t' that cannot start any token"),
        )
        for form, reason in keys:
            with self.subTest(form=form):
                self._assert_yaml_error(form + "\n" + pinned, 2, reason)
        value_forms = (
            '      - "ubuntu-\\\n        24.04" # lts\n',
            '      - "ubuntu-\\\n        24.04" # note: not a key\n',
            '      - with:\n          os: ["ubuntu-\\\n            24.04", "ubuntu-26.04"]\n',
            '      - ["a", "ubuntu-\\\n          24.04", "b"]\n',
        )
        for value_form in value_forms:
            with self.subTest(value_form=value_form):
                self.assertEqual(pin_faults(pinned + value_form, "ok.yml"), ([], 1))

    def test_yaml_parses_even_backslashes_in_a_quoted_run_value(self) -> None:
        """A continued run value can end a line with even backslashes, with compatible step indentation."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        self._assert_yaml_error('- "a\\\\', 1, "found unexpected end of stream")
        self._assert_yaml_error(
            '- "a\\\\\n  b"\n' + pinned, 3, "expected <block end>, but found '<block sequence start>'",
        )
        self._assert_yaml_error('- "a\\\\\n  b": x\n' + pinned, 2, "mapping values are not allowed here")
        repaired = '      - run: "a\\\\\n          b"\n'
        self.assertEqual(yaml.compose(repaired).value[0].value[0][1].value, "a\\ b")
        self.assertEqual(pin_faults(repaired + pinned, "ok.yml"), ([], 1))

    def test_yaml_reads_escaped_quote_but_refuses_a_colon_after_closing_quote(self) -> None:
        """At column zero, an escaped quote stays scalar text and a closing quote leaves the colon visible."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        escaped_quote = (
            "      - run:\n"
            '          "echo \\\n'
            '\\": 1"\n'
        )
        closing_col0 = (
            "      - run:\n"
            '          "echo \\\n'
            '": 1"\n'
        )
        self.assertEqual(pin_faults(pinned + escaped_quote, "ok.yml"), ([], 1))
        self._assert_yaml_error(pinned + closing_col0, 4, "mapping values are not allowed here")
        first_line = '  "a\\'
        self._assert_yaml_error(first_line + '\n": x"', 2, "mapping values are not allowed here")
        self.assertEqual(pin_faults(first_line + '\n\\": x"', "ok.yml"), ([], 0))

    def test_continued_value_line_bound_applies_to_the_document(self) -> None:
        """A standalone continued scalar at MAX_LINES passes and a longer document hits the line bound."""
        at_bound = ['  "echo \\', *(["  more \\"] * (MAX_LINES - 2)), '  done"']
        over_bound = ['  "echo \\', *(["  more \\"] * (MAX_LINES - 1)), '  done"']
        self.assertEqual(pin_faults("\n".join(at_bound), "ok.yml"), ([], 0))
        for lines in (over_bound, ["jobs:", *at_bound], ["jobs:", *over_bound]):
            with self.subTest(lines=len(lines)):
                self.assertEqual(pin_faults("\n".join(lines), "bad.yml"), (
                    [f"bad.yml: {len(lines)} lines, more than the bound of {MAX_LINES}"], 0,
                ))

    def test_uses_text_inside_a_continued_scalar_is_not_a_key(self) -> None:
        """PyYAML composes only the steps and run keys when the continued run contains uses text."""
        for inner in ('steps:\n- run:\n    "echo \\\n    uses: actions/checkout@v4"\n',
                      'steps:\n- run:\n    "echo \\\n    say uses: actions/checkout@v4"\n'):
            with self.subTest(inner=inner):
                root = yaml.compose(inner, Loader=_PinLoader)
                [(key, steps)] = root.value
                [(run_key, _)] = steps.value[0].value
                self.assertEqual((key.value, run_key.value), ("steps", "run"))
                self.assertEqual(pin_faults(inner, "ok.yml"), ([], 0))

    def test_even_backslashes_do_not_make_multiline_implicit_keys_valid(self) -> None:
        """PyYAML refuses an unclosed quote or an implicit key wrapping onto a second line."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        self._assert_yaml_error('      - "us\\\\', 1, "found unexpected end of stream")
        cases = (
            ('      - "us\\\\\n        es": actions/checkout@v7\n', 2, "mapping values are not allowed here"),
            ('      - name: x\n        "us\\\\\n        es": actions/checkout@v7\n', 3, "could not find expected ':'"),
        )
        for step, line, reason in cases:
            with self.subTest(step=step):
                self._assert_yaml_error(step + pinned, line, reason)

    def test_unbound_aliases_and_anchored_keys_are_refused(self) -> None:
        """Refuse unbound aliases and reject anchors before looking for references to them."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ("      - *k : actions/checkout@v7", "      *k: x", "    {*k : x}", "    - [*k : x]"):
            with self.subTest(form=form):
                self._assert_yaml_error(form + "\n" + pinned, 1, "anchors and aliases are not allowed")
        for text in (
            "      - name: &k uses\n" + pinned,
            "      - name: &k uses\n      - *k : actions/checkout@v7\n",
            "      - name: &k run\n      - *k : x\n",
        ):
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, "anchors and aliases are not allowed")

    def test_yaml_reads_quoted_cron_stars_with_consistent_step_indentation(self) -> None:
        """PyYAML reads stars inside the cron scalar and checks indentation of the next step."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        self._assert_yaml_error("    - cron: '41 4 * * 3'\n" + pinned, 2, "expected <block end>, but found '-'")
        self.assertEqual(pin_faults("      - cron: '41 4 * * 3'\n" + pinned, "ok.yml"), ([], 1))

    def test_prose_and_comments_naming_uses_pass(self) -> None:
        """A step name using the word and a comment line holding `uses:` are no fault."""
        text = ("      - name: Show which runner the job uses\n"
                "        # uses: actions/checkout@v7 was the old line\n"
                f"        uses: actions/checkout@{PIN}  # v7.0.1\n")
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 1))

    def test_uses_text_in_values_and_comments_passes(self) -> None:
        """`uses:` inside a block scalar, a quoted value, a list of strings or a trailing comment is no key."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for extra in ("      - run: |\n          echo 'uses: actions/checkout@v7'\n",
                      "      - run: |\n          uses: actions/checkout@v7\n\n          echo done\n",
                      "      - run: >-  # folded\n          uses: actions/checkout@v7\n",
                      "      - run: |2  # uses: actions/checkout@v7\n            echo a\n"
                      "          uses: actions/checkout@v7\n",
                      "      - name: 'list uses: entries'\n        run: true\n",
                      '      - name: "list \\"uses\\": entries"\n',
                      "      - run: make  # uses: entries\n",
                      "      - with:\n          args: [\"uses: x\", 'uses: y', plain]\n"):
            with self.subTest(extra=extra):
                self.assertEqual(pin_faults(pinned + extra + pinned, "ok.yml"), ([], 2))

    def test_block_scalar_indentation_distinguishes_keys_from_content(self) -> None:
        """PyYAML distinguishes a sibling uses key, invalid indentation, and scalar content."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        sibling = "      - run: |\n          echo a\n        uses: actions/checkout@v7\n"
        self.assertEqual(pin_faults(pinned + sibling, "bad.yml"),
                         (["bad.yml:4: actions/checkout@v7 is not pinned to a full commit id"], 2))
        cases = (
            ("      - run: |\n            echo a\n          uses: actions/checkout@v7\n", 4),
            ("      - run: |4\n          uses: actions/checkout@v7\n", 3),
        )
        for form, line in cases:
            with self.subTest(form=form):
                self._assert_yaml_error(pinned + form, line, "expected <block end>, but found '<block mapping start>'")
        self._assert_unsupported(pinned + "      - uses: |\n          uses: actions/checkout@v7\n", 2, count=1)

    def test_flow_uses_after_multiline_scalar_is_visible(self) -> None:
        """A closed multiline scalar leaves later flow keys visible at their source lines."""
        cases = (
            ('      - {name: "a\n         # b", uses: actions/checkout@v7}\n', 2),
            ('      - {name: "a\n         run: |\n           ", uses: actions/checkout@v7}\n', 3),
            ("      - {a: \"x\n         name: '\", uses: actions/checkout@v7, b: '\n         '}\n", 2),
        )
        for text, line in cases:
            with self.subTest(text=text):
                self._assert_unsupported(text, line)

    def test_workflow_file_bound(self) -> None:
        """The workflow list of this repository stays within MAX_FILES."""
        self.assertLessEqual(len(workflow_files()), MAX_FILES)

    def test_continued_escaped_quote_colon_values_pass(self) -> None:
        """Continued double-quoted values holding `\\": ` pass at next-line, sequence-item and flow-item positions."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        steps = (
            '      - run:\n          "x\\": 1 \\\n          tail"\n',
            '      - run:\n          "x\\": 1 \\\n          mid \\\n          tail"\n',
            '      - run:\n          "x\\": 1 \\\n          tail"  # note\n',
            '      - with:\n          args:\n            - "x\\": 1 \\\n              tail"\n',
            '      - with:\n          args:\n            - "x\\": 1 \\\n              mid \\\n              tail"\n',
            '      - with:\n          args:\n            - "x\\": 1 \\\n              tail"  # note\n',
            '      - with:\n          args: ["x\\": 1 \\\n            tail", plain]\n',
            '      - with:\n          args: ["x\\": 1 \\\n            mid \\\n            tail", plain]\n',
            '      - with:\n          args: ["x\\": 1 \\\n            tail"  # note\n            , plain]\n',
            '      - with:\n          args: [plain, "x\\": 1 \\\n            tail"]\n',
        )
        for step in steps:
            with self.subTest(step=step):
                self.assertEqual(pin_faults(pinned + step, "ok.yml"), ([], 1))

    def test_escaped_non_uses_keys_are_read_as_their_value(self) -> None:
        """PyYAML reads the decoded names of escaped keys and only the uses spellings fault."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - "uses": actions/checkout@v7',
                     r'      - "\u0075\u0073es": actions/checkout@v7'):
            with self.subTest(form=form):
                self._assert_unsupported(form + "\n" + pinned, 1, count=1)
        cases = (
            ('      - "a\\"b": x', 'a"b'),
            ('      - "a\\"b\\"": x', 'a"b"'),
            ('      - "x\\\\": 1', "x\\"),
            ('      - "x\\\\\\\\": 1', "x\\\\"),
            ('      - "a\\"": 1', 'a"'),
            ('      - "a\\\\\\"": 1', 'a\\"'),
        )
        for form, expected_key in cases:
            with self.subTest(form=form):
                text = form + "\n" + pinned
                steps = yaml.compose(text, Loader=_PinLoader)
                self.assertEqual([step.value[0][0].value for step in steps.value], [expected_key, "uses"])
                self.assertEqual(pin_faults(text, "ok.yml"), ([], 1))

    def test_multiline_flow_implicit_keys_raise_yaml_errors(self) -> None:
        """PyYAML treats an implicit flow key across lines as malformed at the colon."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - {"x\\": 1 \\\n        y": z}', '      - {a: 1, "x\\": 1 \\\n        y": z}'):
            with self.subTest(form=form):
                self._assert_yaml_error(form + "\n" + pinned, 2, "expected ',' or '}', but got ':'")

    def test_escaped_scalar_values_are_read_as_values(self) -> None:
        """PyYAML accepts quotes and backslashes as content of sequence values."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        for form in ('      - "x\\\\"\n', '      - "x\\\\\\\\"\n', '      - "a\\""\n', '      - "a\\\\\\""\n'):
            with self.subTest(form=form):
                self.assertEqual(pin_faults(form + pinned, "ok.yml"), ([], 1))

    def test_multiline_step_name_does_not_hide_quoted_uses(self) -> None:
        """A single- or double-quoted step name leaves the separate quoted uses key visible."""
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                text = (f"steps:\n- name: {quote}build\n"
                        f"    uses: ./.github/actions/setup  # label{quote}\n"
                        '  "uses": null\n')
                self._assert_unsupported(text, 4)

    def test_plain_step_name_can_contain_escaped_key_text(self) -> None:
        """PyYAML reads the apparent escaped key inside an ordinary step name as text."""
        text = '- env: {MODE: ci}\n  name: report, "a\\"b":v1\n  run: echo ok'
        step = yaml.compose(text, Loader=_PinLoader).value[0]
        self.assertEqual([(k.value, v.value) for k, v in step.value[1:]], [
            ("name", r'report, "a\"b":v1'), ("run", "echo ok"),
        ])
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))

    def test_flow_hash_after_nbsp_and_ascii_space(self) -> None:
        """U+00A0 keeps the hash inside the name and U+0020 starts a comment before the closing brace."""
        nbsp = '- {name: qa\u00a0#1, "uses": null}'
        step = yaml.compose(nbsp, Loader=_PinLoader).value[0]
        self.assertEqual([(k.value, v.value) for k, v in step.value], [("name", "qa\u00a0#1"), ("uses", "null")])
        self._assert_unsupported(nbsp, 1)
        ascii_space = '- {name: qa #1, "uses": null}'
        self._assert_yaml_error(ascii_space, 1, "expected ',' or '}', but got '<stream end>'")

    def test_flow_uses_key_with_omitted_value_is_refused(self) -> None:
        """PyYAML composes the flow set entry as a uses mapping key with an empty value."""
        text = '- {"uses"}'
        [(key, value)] = yaml.compose(text, Loader=_PinLoader).value[0].value
        self.assertEqual((key.value, value.value), ("uses", ""))
        self._assert_unsupported(text, 1)

    def test_uses_value_must_be_a_bare_same_line_scalar(self) -> None:
        """Refuse uses values with quotes, tags, anchors, aliases, empty or collection values, or continuations."""
        ref = f"actions/checkout@{PIN}"
        for value in (f'"{ref}"', f"'{ref}'", f"!!str {ref}", "", f"[{ref}]",
                      f"|\n  {ref}", f"\n  {ref}", f"{ref}\n  extra"):
            with self.subTest(value=value):
                self._assert_unsupported(f"uses: {value}\n", 1)
        self._assert_yaml_error(f"uses: &value {ref}\n", 1, "anchors and aliases are not allowed")
        self._assert_yaml_error(f"anchor: &value {ref}\nuses: *value  # v7\n", 1, "anchors and aliases are not allowed")
        self.assertEqual(pin_faults(f"uses: {ref}  # v7\n", "ok.yml"), ([], 1))

    def test_composed_nonplain_style_is_refused_even_with_matching_source(self) -> None:
        """Isolate the style check by planting a style change on an otherwise unchanged composed scalar."""
        text = f"uses: actions/checkout@{PIN}  # v7.0.1\n"
        node = yaml.compose(text, Loader=_PinLoader)
        node.value[0][1].style = '"'
        with mock.patch.object(yaml, "compose_all", return_value=(item for item in (node,))):
            self._assert_unsupported(text, 1)

    def test_collection_tags_must_match_collection_kinds(self) -> None:
        """Refuse mismatched key and value tags at the tag line and accept default collection tags."""
        cases = (
            ("? !!str {=: uses}\n: ./.github/actions/setup\n", 1, "str"),
            ("? !!str [uses]\n: x\n", 1, "str"),
            ("step: !!str {=: x}\n", 1, "str"),
            ("- !!omap [a: 1]\n", 1, "omap"),
            ("?\n  !!seq {a: 1}\n: x\n", 2, "seq"),
            ("step: !!map [x]\n", 1, "map"),
        )
        for text, line, tag in cases:
            with self.subTest(text=text):
                self._assert_yaml_error(text, line, f"unsupported collection tag 'tag:yaml.org,2002:{tag}'")
        self.assertEqual(pin_faults("? {a: 1}\n: x\n", "ok.yml"), ([], 0))
        self.assertEqual(pin_faults("step: !!map {a: !!seq [x]}\n", "ok.yml"), ([], 0))

    def test_non_specific_collection_tags_are_allowed(self) -> None:
        """Resolve non-specific tags on a mapping and its nested sequence to their default tags."""
        self.assertEqual(pin_faults("step: ! {items: ! [one]}\n", "ok.yml"), ([], 0))

    def test_duplicate_scalar_key_is_refused_at_second_occurrence(self) -> None:
        """Equivalent scalar spellings in one mapping fault, and names repeated across mappings pass."""
        self._assert_yaml_error('name: first\n"name": last\n', 2, "duplicate scalar key 'name'")
        self._assert_yaml_error("holder: &key name\nname: first\n*key : last\n", 1,
                                "anchors and aliases are not allowed")
        self.assertEqual(pin_faults("- name: first\n- name: last\n", "ok.yml"), ([], 0))

    def test_scalar_keys_compare_resolved_values_and_spellings(self) -> None:
        """Refuse equal integer representations and equal spellings while distinguishing tags."""
        for key in ("0x1", "01"):
            with self.subTest(key=key):
                self._assert_yaml_error(f"1: first\n{key}: second\n", 2, f"duplicate scalar key {key!r}")
        self._assert_yaml_error("1: first\n'1': second\n", 2, "duplicate scalar key '1'")
        for key in ("true", "1.0", "0o1"):
            with self.subTest(key=key):
                self.assertEqual(pin_faults(f"1: first\n{key}: second\n", "ok.yml"), ([], 0))
        for key in ("0x10", "020", "!!int 0o20", "1_6"):
            with self.subTest(key=key):
                spelling = key.removeprefix("!!int ")
                self._assert_yaml_error(f"16: first\n{key}: second\n", 2, f"duplicate scalar key {spelling!r}")
        for first, second in (("0.0", "-0.0"), ("true", "YES"), ("null", "~")):
            with self.subTest(first=first, second=second):
                self._assert_yaml_error(f"{first}: first\n{second}: second\n", 2, f"duplicate scalar key {second!r}")

    def test_integer_key_identities_are_distinct_decimal_strings(self) -> None:
        """Each of 200 distinct integer keys returns its own decimal-string identity."""
        count = 200
        values = [str(index * sys.hash_info.modulus) for index in range(count)]
        loader = _PinLoader("".join(f"{value}: ok\n" for value in values))
        try:
            mapping = loader.get_single_node()
            self.assertEqual(len(mapping.value), count)
            identities = [loader._scalar_identity(key) for key, _ in mapping.value]
        finally:
            loader.dispose()
        self.assertEqual(len(set(identities)), count)
        self.assertEqual(identities, [(f"{YAML_TAG}int", value) for value in values])

    def _key_identity(self, spelling: str) -> tuple[str, str]:
        """Return the identity of a single composed key using the pin loader."""
        loader = _PinLoader(f"{spelling}: ok\n")
        try:
            [(key, _)] = loader.get_single_node().value
            return loader._scalar_identity(key)
        finally:
            loader.dispose()

    def test_key_identities_use_canonical_text_for_every_supported_tag(self) -> None:
        """Return the expected tag and an exact string for every supported scalar key type."""
        cases = (("text", "str", "text"), ("0x10", "int", "16"), ("1.00", "float", "1.0"),
                 ("YES", "bool", "true"), ("OFF", "bool", "false"), ("~", "null", "null"),
                 (".Inf", "float", "inf"), ("-.INF", "float", "-inf"), ("-0.0", "float", "0.0"))
        for spelling, tag, expected in cases:
            with self.subTest(spelling=spelling):
                identity = self._key_identity(spelling)
                self.assertIs(type(identity[1]), str)
                self.assertEqual(identity, (f"{YAML_TAG}{tag}", expected))

    def test_nan_key_identity_uses_a_sentinel_without_float_repr(self) -> None:
        """Use the NaN sentinel for all accepted casings without calling repr on the float."""
        with mock.patch(f"{__name__}.repr", create=True, side_effect=AssertionError("NaN must use its sentinel")):
            for spelling in (".nan", ".NaN", ".NAN"):
                with self.subTest(spelling=spelling):
                    self.assertEqual(self._key_identity(spelling), (f"{YAML_TAG}float", "nan"))

    def test_equivalent_float_keys_are_duplicates(self) -> None:
        """Refuse equivalent float spellings at the second key, including NaN and signed zero."""
        cases = (("1.0", "1.00"), ("1.0e+3", "1000.0"), (".inf", ".Inf"),
                 ("-.inf", "-.INF"), (".nan", ".NaN"), ("0.0", "-0.0"))
        for first, second in cases:
            with self.subTest(first=first, second=second):
                self._assert_yaml_error(f"{first}: a\n{second}: b\n", 2, f"duplicate scalar key {second!r}")

    def test_distinct_float_keys_and_scalar_tags_are_allowed(self) -> None:
        """Keep distinct float values and integer, float, boolean, or string tags distinct.

        PyYAML's YAML 1.1 resolver reads `1e3` and `1.0e3` as strings, so they
        do not collide with the float key `1000.0`.
        """
        for text in ("2147483647.0: a\n4294967294.0: b\n", "1: a\n1.0: b\ntrue: c\n",
                     "'1e3': a\n1000.0: b\n", "!!str 1e3: a\n1000.0: b\n",
                     "1e3: a\n1000.0: b\n", "1.0e3: a\n1000.0: b\n"):
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))

    def test_explicit_scalar_validation_faults_use_the_node_line(self) -> None:
        """Report tag, construction, and length faults on the key line below the explicit marker."""
        cases = (
            ("!!timestamp 2026-01-02", "unsupported scalar key tag 'tag:yaml.org,2002:timestamp'"),
            ("!!int nope", "invalid literal for int() with base 10: 'nope'"),
            ("1" * 65, "numeric key exceeds 64 characters"),
        )
        for key, reason in cases:
            with self.subTest(key=key):
                self._assert_yaml_error(f"?\n  {key}\n: ok\n", 2, reason)

    def test_explicit_duplicate_key_fault_uses_the_marker_line(self) -> None:
        """Report a duplicate key on the explicit marker line even when its node is below it."""
        self._assert_yaml_error("name: first\n?\n  name\n: second\n", 2, "duplicate scalar key 'name'")

    def test_explicit_flow_duplicate_key_fault_uses_the_marker_line(self) -> None:
        """Report explicit flow duplicates at the marker and implicit duplicates at the key."""
        for separator, line in ((", ?", 1), (",", 2)):
            with self.subTest(separator=separator):
                self._assert_yaml_error(f"{{name: first{separator}\n  name: second}}\n", line,
                                        "duplicate scalar key 'name'")

    def test_explicit_flow_uses_fault_uses_the_marker_line(self) -> None:
        """Report an explicit uses key at its marker in either flow mapping syntax."""
        for text in ("{?\n  uses: ./.github/actions/setup}\n", "[?\n  uses: ./.github/actions/setup]\n"):
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "bad.yml"), ([f"bad.yml:1: {UNSUPPORTED_USES}"], 0))

    def test_invalid_scalar_key_construction_is_a_yaml_fault(self) -> None:
        """Report a refused key tag or an invalid integer value on the key line."""
        self._assert_yaml_error("name: ok\n!custom key: value\n", 2, "unsupported scalar key tag '!custom'")
        self._assert_yaml_error("name: ok\n!!int nope: value\n", 2, "invalid literal for int() with base 10: 'nope'")

    def test_only_supported_scalar_key_tags_are_constructed(self) -> None:
        """Refuse collection, binary and timestamp tags on scalar keys, and accept the five supported tags."""
        for tag, value in (("seq", "x"), ("map", "x"), ("binary", "eA=="), ("timestamp", "2026-01-01")):
            with self.subTest(tag=tag):
                self.assertEqual(pin_faults(f"!!{tag} {value}: ok\n", "w.yml"), (
                    [f"w.yml:1: YAML error: unsupported scalar key tag 'tag:yaml.org,2002:{tag}'"], 0,
                ))
        self.assertEqual(pin_faults("{text: ok, 1: ok, 1.0: ok, true: ok, null: ok}", "w.yml"), ([], 0))

    def test_yaml_value_key_is_a_string_and_collides_with_quoted_equals(self) -> None:
        """Accept plain and tagged equals keys singly and refuse duplicate equals keys or other value keys."""
        self.assertEqual(pin_faults("{=: ok}", "w.yml"), ([], 0))
        self.assertEqual(pin_faults("!!value =: ok\n", "w.yml"), ([], 0))
        for text in ('{=: a, "=": b}', '{"=": a, =: b}', '{!!value =: a, "=": b}'):
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, "duplicate scalar key '='")
        for text in ("!!value label: ok\n", "!!value uses: ./.github/actions/setup\n", '!!value "": ok\n'):
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, "unsupported scalar key tag 'tag:yaml.org,2002:value'")

    def test_sexagesimal_key_length_limit(self) -> None:
        """Construct a 64-character sexagesimal key and refuse a 65-character key."""
        fields = ":02" * 21
        decimal = 60**21 + 2 * (60**21 - 1) // 59
        self._assert_yaml_error(f"? 1{fields}\n: first\n{decimal}: second\n", 3, f"duplicate scalar key '{decimal}'")
        self.assertEqual(pin_faults(f"? 10{fields}\n: ok\n", "w.yml"),
                         (["w.yml:1: YAML error: numeric key exceeds 64 characters"], 0))

    def test_float_key_length_limit_leaves_long_string_keys_allowed(self) -> None:
        """Apply the same character boundary to float keys and accept a longer quoted spelling."""
        at_limit = "1." + "0" * 62
        over_limit = at_limit + "0"
        self.assertEqual(pin_faults(f'{at_limit}: ok\n"{over_limit}": ok\n', "w.yml"), ([], 0))
        self._assert_yaml_error(f"{over_limit}: ok\n", 1, "numeric key exceeds 64 characters")

    def test_merge_key_is_refused_but_quoted_text_is_ordinary(self) -> None:
        """Refuse merge keys and anchors, and accept a quoted merge spelling in anchor-free YAML."""
        self._assert_yaml_error("base: &base {name: demo}\nstep:\n  <<: *base\n", 1,
                                "anchors and aliases are not allowed")
        self._assert_yaml_error('base: &base {name: demo}\nstep:\n  "<<": *base\n', 1,
                                "anchors and aliases are not allowed")
        self._assert_yaml_error("step:\n  <<: {name: demo}\n", 2, "merge key is not allowed")
        self.assertEqual(pin_faults('step:\n  "<<": {name: demo}\n', "ok.yml"), ([], 0))

    def test_merge_tag_on_complex_keys_is_refused(self) -> None:
        """Refuse the merge tag on either collection type at the collection's tag."""
        for key in ("[]", "{}"):
            with self.subTest(key=key):
                self._assert_yaml_error(f"? !!merge {key}\n: {{name: demo}}\n", 1,
                                        "unsupported collection tag 'tag:yaml.org,2002:merge'")

    def test_uses_in_complex_key_is_refused_inline_or_through_alias(self) -> None:
        """Refuse an inline uses mapping on the complex-key line and an aliased key on the anchor line."""
        self._assert_unsupported("? {uses: ./.github/actions/setup}\n: value\n", 1)
        self._assert_yaml_error("step: &s\n  uses: ./.github/actions/setup\n? *s\n: value\n", 1,
                                "anchors and aliases are not allowed")

    def test_repeated_complex_key_aliases_are_refused_at_the_anchor(self) -> None:
        """Refuse a mapping anchored as a value and then reused as two distinct complex keys."""
        text = "step: &s\n  uses: ./.github/actions/setup\none:\n  ? *s\n  : a\ntwo:\n  ? *s\n  : b\n"
        self.assertEqual(pin_faults(text, "w.yml"), (
            ["w.yml:1: YAML error: anchors and aliases are not allowed"], 0,
        ))

    def test_anchor_fault_uses_its_own_line_after_a_tag(self) -> None:
        """Report the anchor on its actual line when the node starts earlier with a tag."""
        self._assert_yaml_error("name: !!str\n  &label setup\n", 2, "anchors and aliases are not allowed")

    def test_anchor_and_alias_spelling_in_values_and_comments_is_allowed(self) -> None:
        """Accept the same characters in scalar content and comments and refuse them as node properties."""
        text = "name: '&label *label'  # &label *label\nuses: ./.github/actions/setup\n"
        self.assertEqual(pin_faults(text, "w.yml"), ([], 1))
        with mock.patch(f"{__name__}._compose_documents", side_effect=AssertionError("composition started")):
            for value in ("&label setup", "*label"):
                with self.subTest(value=value):
                    self._assert_yaml_error(text + f"extra: {value}\n", 3, "anchors and aliases are not allowed")

    def test_tag_directives_are_refused_before_composition(self) -> None:
        """Report TAG at the scanner's directive line and preserve YAML and undefined-handle outcomes."""
        tagged_nodes = "---\n- !e!a one\n- !e!a two\n"
        cases = (
            ("%TAG !e! tag:example.org,2026:x/\n" + tagged_nodes, 1),
            ("name: first\n...\n# later document\n%TAG !! tag:yaml.org,2002:\n---\nname: second\n", 4),
            ("%TAG\n---\nname: missing payload\n", 1),
        )
        for text, line in cases:
            with (
                self.subTest(text=text),
                mock.patch(f"{__name__}._compose_documents", wraps=_compose_documents) as compose,
            ):
                self._assert_yaml_error(text, line, "TAG directives are not allowed")
                compose.assert_not_called()
        self._assert_yaml_error(tagged_nodes, 2, "found undefined tag handle '!e!'")
        versioned = "%YAML 1.1\n---\nname: '%TAG !e! example'\n"
        self.assertEqual(pin_faults(versioned, "ok.yml"), ([], 0))

    def test_node_bound_spans_collections_and_documents(self) -> None:
        """Allow four nodes and refuse a fifth, and refuse anchors independently of that budget."""
        with mock.patch(f"{__name__}.MAX_NODES", 4):
            self._assert_yaml_error("a: &a [*a]", 1, "anchors and aliases are not allowed")
            self._assert_yaml_error("a: &a [*a, *a]", 1, "anchors and aliases are not allowed")
            self.assertEqual(pin_faults("a: [b]", "ok.yml"), ([], 0))
            self._assert_yaml_error("a: [b, c]", 1, "node count exceeds 4")
            self.assertEqual(pin_faults("1\n---\n2\n---\n3\n---\n4\n", "ok.yml"), ([], 0))
            self._assert_yaml_error("1\n---\n2\n---\n3\n---\n4\n---\n5\n", 9, "node count exceeds 4")

    def test_recursive_anchor_is_refused(self) -> None:
        """Refuse a self-referencing sequence before counting the pinned action beside it."""
        text = f"loop: &a [*a]\nuses: actions/checkout@{PIN}  # v7.0.1\n"
        self._assert_yaml_error(text, 1, "anchors and aliases are not allowed")

    def test_parser_nesting_limit_is_a_yaml_fault(self) -> None:
        """The composer still returns a marked fault if the depth pre-pass is bypassed."""
        self.assertEqual(pin_faults("[[a]]", "ok.yml"), ([], 0))
        depth = sys.getrecursionlimit()
        with mock.patch(f"{__name__}._check_depth"):
            self._assert_yaml_error("[" * depth + "a" + "]" * depth, 1, "YAML nesting exceeds parser recursion limit")

    def test_collection_depth_limit_precedes_composition(self) -> None:
        """Accept 64 nested collections and report the line that opens the 65th."""
        self.assertEqual(pin_faults("[" * 64 + "a" + "]" * 64, "ok.yml"), ([], 0))
        self._assert_yaml_error("[" * 64 + "\n [a]" + "]" * 64, 2, "YAML nesting exceeds 64")

    def test_out_of_range_unicode_escape_is_a_yaml_fault(self) -> None:
        """Report the scanner's line for an invalid escape and accept the largest Unicode code point."""
        with self.assertRaises(ValueError) as error:
            chr(0x110000)
        self._assert_yaml_error('on: push\nname: "\\U00110000"\n', 2, str(error.exception))
        self.assertEqual(pin_faults('on: push\nname: "\\U0010FFFF"\n', "ok.yml"), ([], 0))

    def test_yaml_error_replaces_partial_document_results(self) -> None:
        """A malformed later document yields one fault at the parser's problem line."""
        first = f"uses: actions/checkout@{PIN}  # v7.0.1\n---\n"
        self.assertEqual(pin_faults(first + "name: ok\n", "ok.yml"), ([], 1))
        self._assert_yaml_error(first + 'name: "\n', 4, "found unexpected end of stream")
        self._assert_yaml_error("name: ok\nvalue: \x00\n", 2, "special characters are not allowed")

    def test_every_document_is_checked(self) -> None:
        """An unpinned reference in a later document faults on its own line."""
        first = f"uses: actions/checkout@{PIN}  # v7.0.1\n---\n"
        text = first + "uses: actions/checkout@v7\n"
        self.assertEqual(pin_faults(text, "bad.yml"), (
            ["bad.yml:3: actions/checkout@v7 is not pinned to a full commit id"], 2,
        ))

    def test_missing_pyyaml_fails_when_the_reader_is_called(self) -> None:
        """Importers can load the module without PyYAML and the reader names the dependency on use."""
        with mock.patch(f"{__name__}.yaml", None):
            with self.assertRaises(AssertionError) as caught:
                pin_faults("", "missing.yml")
        self.assertEqual(str(caught.exception), MISSING_YAML)
        self.assertIn("requirements-test.txt", str(caught.exception))
        self.assertEqual(pin_faults("", "ok.yml"), ([], 0))

    def _parse_cpu_sample(self, texts: tuple[str, ...], count: int) -> _CpuSample:
        """Prepare a parse operation and its expected results."""
        return lambda: [pin_faults(text, "ok.yml") for text in texts], [([], count)] * len(texts)

    def _thread_cpu_min(self, operation: Callable[[], object], expected: object) -> float:
        """Time three runs with the thread CPU clock and verify each outcome outside the timer."""
        best = float("inf")
        for _ in range(3):
            start = time.thread_time()
            result = operation()
            best = min(best, time.thread_time() - start)
            self.assertEqual(result, expected)
        return best

    def _paired_thread_cpu_min(self, small: _CpuSample, large: _CpuSample) -> tuple[float, float]:
        """Alternate small and large runs for three rounds and check each result after timing."""
        samples = (small, large)
        best = [float("inf"), float("inf")]
        for _ in range(3):
            for index, (operation, expected) in enumerate(samples):
                start = time.thread_time()
                result = operation()
                elapsed = time.thread_time() - start
                self.assertEqual(result, expected)
                del result  # Release this result before timing the other input.
                best[index] = min(best[index], elapsed)
        return best[0], best[1]

    def test_paired_thread_cpu_min(self) -> None:
        """Check alternating order, minimum elapsed times, and validation after each stop."""
        trace = mock.Mock()
        trace.clock.side_effect = (0, 3, 10, 16, 20, 21, 30, 35, 40, 42, 50, 54)
        trace.small.return_value = "small result"
        trace.large.return_value = "large result"
        with (
            mock.patch.object(time, "thread_time", trace.clock),
            mock.patch.object(self, "assertEqual", trace.check),
        ):
            minima = self._paired_thread_cpu_min(
                (trace.small, "small result"),
                (trace.large, "large result"),
            )
        self.assertEqual(minima, (1, 4))
        self.assertEqual(trace.mock_calls, [
            mock.call.clock(), mock.call.small(), mock.call.clock(), mock.call.check("small result", "small result"),
            mock.call.clock(), mock.call.large(), mock.call.clock(), mock.call.check("large result", "large result"),
        ] * 3)

    def test_version_comment_digit_run_growth(self) -> None:
        """Quadrupling an invalid version comment's digit run stays below the linear growth threshold."""
        ref = f"actions/checkout@{PIN}"
        samples = []
        for length in (4_000, 16_000):
            comment = "  # v" + "1" * length + " "
            samples.append((partial(ref_fault, ref, comment), f"{ref} carries no version comment"))
        baseline, scaled = self._paired_thread_cpu_min(*samples)
        self.assertLessEqual(scaled, 6 * baseline, f"4x digit-run CPU ratio {scaled / baseline:.2f}")

    def test_distinct_step_walk_growth(self) -> None:
        """Check walk growth on already-composed step mappings."""
        samples = []
        for count in (512, 2048):
            text = "- uses: ./.github/actions/setup\n" * count
            root = yaml.compose(text, Loader=_PinLoader)
            samples.append((partial(_walk_uses, text, root, "ok.yml"), ([], count)))
        baseline, scaled = self._paired_thread_cpu_min(*samples)
        self.assertLessEqual(scaled, 6 * baseline, f"4x step-walk CPU ratio {scaled / baseline:.2f}")

    def test_remote_step_walk_growth(self) -> None:
        """Check uncached walk growth on composed pinned remote steps, whose version comments are read per step.

        A walk that rescans the document for each step's comment grows with the square of the step count."""
        samples = []
        for count in (512, 2048):
            text = f"- uses: actions/checkout@{PIN}  # v7.0.1\n" * count
            root = yaml.compose(text, Loader=_PinLoader)
            samples.append((partial(_walk_uses, text, root, "ok.yml"), ([], count)))
        baseline, scaled = self._paired_thread_cpu_min(*samples)
        self.assertLessEqual(scaled, 6 * baseline, f"4x remote step-walk CPU ratio {scaled / baseline:.2f}")

    def _rejected_step_walk_sample(
        self, count: int, checked: dict[yaml.MappingNode, tuple[list[tuple[yaml.Mark, str]], int]],
    ) -> _CpuSample:
        """Prepare rejected walks and cache the pin faults for the composed steps."""
        text = "- uses: actions/checkout@v7\n" * count
        root = yaml.compose(text, Loader=_PinLoader)
        expected = [f"bad.yml:{line}: actions/checkout@v7 is not pinned to a full commit id"
                    for line in range(1, count + 1)]
        checked.update({step: _mapping_faults(text, step, None, set()) for step in root.value})
        return lambda: [_walk_uses(text, root, "bad.yml") for _ in range(4)], [(expected, count)] * 4

    def test_rejected_step_walk_growth(self) -> None:
        """Bound walk growth when every step contributes a pin fault."""
        checked: dict[yaml.MappingNode, tuple[list[tuple[yaml.Mark, str]], int]] = {}
        small = self._rejected_step_walk_sample(512, checked)
        large = self._rejected_step_walk_sample(2048, checked)

        def cached_faults(_text, step, _complex_key, _complex_faults):
            """Return the pin faults already computed for this mapping."""
            return checked[step]

        with mock.patch(f"{__name__}._mapping_faults", new=cached_faults):
            baseline, scaled = self._paired_thread_cpu_min(small, large)
        self.assertLessEqual(scaled, 6 * baseline, f"4x rejected step-walk CPU ratio {scaled / baseline:.2f}")

    def _escaped_scalar_sample(self, scale: int) -> _CpuSample:
        """Prepare the original and continued escaped values at the requested scale."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        value = '      - "' + (r'\"' * (10_000 * scale)) + '"'
        continued = '      - "' + (r'\": 1 ' * (3_400 * scale)) + "\\"
        self.assertGreaterEqual(len(value), 20_000 * scale)
        self.assertGreaterEqual(len(continued), 20_000 * scale)
        return self._parse_cpu_sample((value + "\n" + pinned, continued + '\n        tail"\n' + pinned), 1)

    def test_escaped_scalar_parse_growth(self) -> None:
        """Eight times the escaped scalar input takes less than 22.5 times the thread CPU time."""
        baseline, scaled = self._paired_thread_cpu_min(self._escaped_scalar_sample(1), self._escaped_scalar_sample(8))
        self.assertGreater(baseline, 10 * time.get_clock_info("thread_time").resolution)
        self.assertLess(scaled, 22.5 * baseline)

    def test_quoted_property_prefix_parse_growth(self) -> None:
        """Calibrate the input size, then bound the paired CPU time ratio when doubling it."""
        n = 1_024
        for _ in range(12):
            text = "    env: {MSG: '" + ",&a" * (2 * n) + " end'}"
            small = self._parse_cpu_sample((text,), 0)
            if self._thread_cpu_min(*small) >= 0.020:
                break
            n *= 2
        else:
            self.fail("could not calibrate the 2n parse to at least 20 ms of thread CPU time")
        larger = "    env: {MSG: '" + ",&a" * (4 * n) + " end'}"
        baseline, scaled = self._paired_thread_cpu_min(small, self._parse_cpu_sample((larger,), 0))
        self.assertLessEqual(scaled, 3 * baseline, f"4n/2n CPU ratio {scaled / baseline:.2f} at n={n:,}")

    def test_plain_property_prefix_parse_growth(self) -> None:
        """Eight times the plain property-like input takes less than 16 times the thread CPU time."""
        n = 16_384
        small = self._parse_cpu_sample(("- name: x" + ",!<" * n,), 0)
        large = self._parse_cpu_sample(("- name: x" + ",!<" * (8 * n),), 0)
        baseline, scaled = self._paired_thread_cpu_min(small, large)
        self.assertGreater(baseline, 10 * time.get_clock_info("thread_time").resolution)
        self.assertLess(scaled, 16 * baseline)


if __name__ == "__main__":
    unittest.main()

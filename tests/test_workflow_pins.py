# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check action pins in workflows and local action metadata.

The reader composes each file through tests/unique_yaml.py, the repository's
YAML loader, and walks the composed nodes. It accepts only a block mapping's
bare `uses: <value>` with a plain value on the same line. Remote references
need a full lowercase commit ID and a version comment. Local references must
point inside the workflow or action directories and take no version comment.

The shared loader reads one document and refuses a second one. It refuses
anchors, aliases, merge keys, the tag `!`, tags outside its allow-list
(string, integer, float, boolean, null, sequence, mapping), collection keys,
collection depth past 64, more than 4 * len(text) + 4 parser events, and plain
scalars that YAML 1.2 core reads differently from PyYAML (`1e3`, `020`,
sexagesimal numbers). It decodes keys by YAML 1.2 core and refuses keys equal
by decoded value, so `1`, `1.0` and `true` collide while `YES` is a string.
The pin reader adds two key rules on the walk: a scalar key spelled like an
earlier key of the same mapping (`1` and `'1'`), and an integer or float key
longer than 64 characters. It bounds input lines and visits up to 20,000
nodes during composition and the walk. Other forms of the `uses` key and
invalid YAML produce faults. The word `uses` can occur in comments and
scalar content.

GitHub Actions accepts anchors and aliases in workflows (GitHub Changelog,
2025-09-18, "Actions: YAML anchors and non-public workflow templates", and
GitHub Docs, "Reusing workflow configurations"). This check fails closed on
anchors and aliases so each `uses:` entry is read once at its own source
position.
"""

from __future__ import annotations

import cProfile
import contextlib
import itertools
import math
import pathlib
import re
import statistics
import sys
import tempfile
import time
import unittest
from collections.abc import Callable, Iterator
from functools import partial
from typing import Any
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
CPU_ROUNDS = 25  # rounds per CPU time ratio
CPU_CALLS = 4  # calls per timed reading
PIN = "3d3c42e5aac5ba805825da76410c181273ba90b1"
MAX_NODES = 10_000
MAX_NODE_VISITS = 2 * MAX_NODES
MAX_NUMERIC_SCALAR_CHARS = 64
YAML_TAG = "tag:yaml.org,2002:"
NUMERIC_SCALAR_TAGS = frozenset((f"{YAML_TAG}int", f"{YAML_TAG}float"))
UNSUPPORTED_USES = "unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`"
YAML_BREAK = re.compile(r"\r\n|[\r\n\x85\u2028\u2029]")
SHARED_LINE = re.compile(r" at line ([1-9][0-9]{0,6})\Z")
VALUE_SEPARATOR = re.compile(r": +")
MISSING_YAML = (
    "PyYAML is required to run the workflow pin oracle tests; install it in an active virtual environment with "
    "`python3 -m pip install --require-hashes -r requirements-test.txt` or from a distribution package"
)
_Sample = tuple[Callable[[], object], object]


def _restore_profiler(previous: Callable[..., object] | cProfile.Profile | None) -> None:
    """Restore a Python hook or None through sys.setprofile and a non-callable C profiler through enable."""
    if previous is None or callable(previous):
        sys.setprofile(previous)
    else:
        previous.enable()


def _subject_length(subject: object) -> int:
    """Return the character count for str and the byte count for a bytes-like buffer."""
    if isinstance(subject, (str, bytes, bytearray)):
        return len(subject)
    with memoryview(subject) as view:  # type: ignore[arg-type]
        return view.nbytes


def _slice_bounds(subject: object, pos: int = 0, endpos: int = sys.maxsize) -> tuple[int, int]:
    """Clamp pos and endpos to the subject bounds the way CPython's regex engine does."""
    total = _subject_length(subject)
    start = min(max(pos, 0), total)
    end = min(max(endpos, start), total)
    return start, end


class _FinditerStandIn:
    """Yield matches from Pattern.finditer and add each scanned subject span as iteration advances."""

    __slots__ = ("_iterator", "_cursor", "_end", "_extra")

    def __init__(self, iterator: Iterator[re.Match[Any]], start: int, end: int, extra: list[int]) -> None:
        """Start tracking scanned subject elements from the clamped pos offset toward endpos."""
        self._iterator = iterator
        self._cursor = start
        self._end = end
        self._extra = extra

    def __iter__(self) -> _FinditerStandIn:
        """Return the iterator itself."""
        return self

    def __next__(self) -> re.Match[Any]:
        """Advance one match and count through match.end(), or through endpos when exhausted."""
        try:
            match = next(self._iterator)
        except StopIteration:
            self._extra[0] += self._end - self._cursor
            self._cursor = self._end
            raise
        stop = min(max(match.end(), self._cursor), self._end)
        self._extra[0] += stop - self._cursor
        self._cursor = stop
        return match


class _PatternStandIn:
    """Delegate re.Pattern operations and record subject lengths during _call_count."""

    __slots__ = ("_pattern", "_extra")

    def __init__(self, pattern: re.Pattern[Any], extra: list[int]) -> None:
        """Wrap one compiled pattern and accumulate subject lengths into extra[0]."""
        self._pattern = pattern
        self._extra = extra

    def __getattr__(self, name: str) -> object:
        """Forward remaining attributes to the underlying re.Pattern."""
        return getattr(self._pattern, name)

    def _call_slice(
        self, method: Callable[[Any, int, int], Any], string: Any, pos: int = 0, endpos: int = sys.maxsize,
    ) -> Any:
        """Run a bounded Pattern method first so invalid arguments raise before adding slice length."""
        result = method(string, pos, endpos)
        start, end = _slice_bounds(string, pos, endpos)
        self._extra[0] += end - start
        return result

    def search(self, string: Any, pos: int = 0, endpos: int = sys.maxsize) -> re.Match[Any] | None:
        """Delegate Pattern.search and add the clamped [pos:endpos] subject length."""
        return self._call_slice(self._pattern.search, string, pos, endpos)

    def match(self, string: Any, pos: int = 0, endpos: int = sys.maxsize) -> re.Match[Any] | None:
        """Delegate Pattern.match and add the clamped [pos:endpos] subject length."""
        return self._call_slice(self._pattern.match, string, pos, endpos)

    if hasattr(re.Pattern, "prefixmatch"):
        def prefixmatch(self, string: Any, pos: int = 0, endpos: int = sys.maxsize) -> re.Match[Any] | None:
            """Delegate Pattern.prefixmatch and add the clamped [pos:endpos] subject length."""
            return self._call_slice(self._pattern.prefixmatch, string, pos, endpos)

    def fullmatch(self, string: Any, pos: int = 0, endpos: int = sys.maxsize) -> re.Match[Any] | None:
        """Delegate Pattern.fullmatch and add the clamped [pos:endpos] subject length."""
        return self._call_slice(self._pattern.fullmatch, string, pos, endpos)

    def findall(self, string: Any, pos: int = 0, endpos: int = sys.maxsize) -> list[Any]:
        """Delegate Pattern.findall and add the clamped [pos:endpos] subject length."""
        return self._call_slice(self._pattern.findall, string, pos, endpos)

    def finditer(self, string: Any, pos: int = 0, endpos: int = sys.maxsize) -> _FinditerStandIn:
        """Delegate Pattern.finditer and count scanned spans lazily as the iterator advances."""
        iterator = self._pattern.finditer(string, pos, endpos)
        start, end = _slice_bounds(string, pos, endpos)
        return _FinditerStandIn(iterator, start, end, self._extra)

    def split(self, string: Any, maxsplit: int = 0) -> list[Any]:
        """Delegate Pattern.split and add the full subject length."""
        result = self._pattern.split(string, maxsplit)
        self._extra[0] += _subject_length(string)
        return result

    def sub(self, repl: Any, string: Any, count: int = 0) -> Any:
        """Delegate Pattern.sub and add the full subject length."""
        result = self._pattern.sub(repl, string, count)
        self._extra[0] += _subject_length(string)
        return result

    def subn(self, repl: Any, string: Any, count: int = 0) -> tuple[Any, int]:
        """Delegate Pattern.subn and add the full subject length."""
        result = self._pattern.subn(repl, string, count)
        self._extra[0] += _subject_length(string)
        return result


_STAND_IN_CODES = frozenset((
    _subject_length.__code__,
    _slice_bounds.__code__,
    *(
        member.__code__
        for cls in (_FinditerStandIn, _PatternStandIn)
        for member in vars(cls).values()
        if hasattr(member, "__code__")
    ),
))


@contextlib.contextmanager
def _measured_patterns(extra: list[int]) -> Iterator[None]:
    """Wrap this module's compiled regex patterns for one measured run and restore them on exit."""
    namespace = globals()
    # Bound: module globals dictionary entries at measurement start.
    saved = [(name, value) for name, value in namespace.items() if isinstance(value, (re.Pattern, _PatternStandIn))]
    for name, value in saved:  # bound: module Pattern globals
        raw = value._pattern if isinstance(value, _PatternStandIn) else value
        namespace[name] = _PatternStandIn(raw, extra)
    try:
        yield
    finally:
        for name, value in saved:  # bound: module Pattern globals
            namespace[name] = value


def guard_numeric_scalar(node: yaml.ScalarNode, *, role: str) -> None:
    """Reject oversized integer and float text at the scalar's source mark."""
    if node.tag in NUMERIC_SCALAR_TAGS and len(node.value) > MAX_NUMERIC_SCALAR_CHARS:
        raise yaml.constructor.ConstructorError(
            None, None, f"numeric {role} exceeds {MAX_NUMERIC_SCALAR_CHARS} characters", node.start_mark,
        )


def _check_key_spellings(mapping: yaml.MappingNode) -> None:
    """Refuse a scalar key spelled like an earlier key of the same mapping, or a numeric key over 64 characters.

    tests/unique_yaml.py compares keys by decoded value, so `1` and `'1'` pass it as two keys; the pin reader
    refuses the second spelling whatever its decoded type. The shared loader has already constructed the key, so
    the length check is a refusal of the planted shape, not a bound on construction work."""
    spellings: set[str] = set()
    for key, _ in mapping.value:
        if not isinstance(key, yaml.ScalarNode):
            continue
        guard_numeric_scalar(key, role="key")
        if key.value in spellings:
            raise yaml.composer.ComposerError(None, None, f"duplicate scalar key {key.value!r}", key.start_mark)
        spellings.add(key.value)


def anchor_fault(line: int) -> str:
    """Return the tests/unique_yaml.py refusal of an anchor on a node that starts at `line`."""
    return f"YAML anchors are unsupported at line {line}"


def core_fault(value: str, line: int) -> str:
    """Return the tests/unique_yaml.py refusal of a plain scalar that YAML 1.2 core reads differently."""
    return f"plain YAML scalar {value!r} disagrees with YAML 1.2 core at line {line}"


def alias_fault(line: int) -> str:
    """Return the tests/unique_yaml.py refusal of an alias at `line`."""
    return f"YAML aliases are unsupported at line {line}"


def shared_loader():
    """Return tests/unique_yaml.py, imported on first use.

    tests/unique_yaml.py imports tests/test_pin_oracle.py, which reads PIN, pin_faults, ROOT and MISSING_YAML from
    this module at import time, so a module-level import here would be circular."""
    try:
        import unique_yaml
    except ModuleNotFoundError:  # pragma: no cover
        from tests import unique_yaml  # type: ignore[no-redef]
    return unique_yaml


def compose_source(text: str) -> object:
    """Compose within the node limit, then run source and strict construction.

    Return the shared loader's YamlSource with the composed tree and decoded keys. An explicit tag outside the YAML
    1.1 repository raises at its event (defer_unknown_tags=False), so a %TAG prefix is expanded for at most one
    rejected node instead of being kept for every tagged node until strict construction. Errors of repository tags
    such as !!merge, !!value or a !!str on a mapping stay deferred, so the first reported fault is unchanged. The import sits inside the function, as in
    shared_loader, because a module-level import would be circular; an import binding, not an assigned name, is what
    tests/test_yaml_reader_rule.py counts as a call through the shared loader."""
    try:
        import unique_yaml
    except ModuleNotFoundError:  # pragma: no cover
        from tests import unique_yaml  # type: ignore[no-redef]
    source = unique_yaml.YamlSource()
    unique_yaml.load_unique_yaml(text, source=source, node_limit=MAX_NODE_VISITS, defer_unknown_tags=False)
    unique_yaml.construct_strict_yaml(source)
    return source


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


def _mapping_faults(text: str, mapping: yaml.MappingNode) -> tuple[list[tuple[yaml.Mark, str]], int]:
    """Check a mapping's key spellings and uses entries.

    Key checks can raise a YAML error, which inspect_workflow reports as a fault."""
    _check_key_spellings(mapping)
    faults: list[tuple[yaml.Mark, str]] = []
    count = 0
    for key, value in mapping.value:  # bound: the loader's per-mapping limit
        if not _is_uses_key(key):
            continue
        mark = key.start_mark
        fault, read = _uses_fault(text, mapping, key, value, mark)
        count += read
        if fault is not None:
            faults.append((mark, fault))
    return faults, count


def _walk_uses(text: str, root: yaml.Node, name: str) -> tuple[list[str], int]:
    """Walk the tree iteratively and check each uses entry at its source position."""
    stack = [root]
    faults: list[tuple[yaml.Mark, str]] = []
    count = 0
    for _ in range(MAX_NODE_VISITS):
        if not stack:
            break
        node = stack.pop()
        if isinstance(node, yaml.SequenceNode):
            stack.extend(reversed(node.value))
        elif isinstance(node, yaml.MappingNode):
            found, read = _mapping_faults(text, node)
            faults.extend(found)
            count += read
            for key, value in reversed(node.value):  # bound: the loader's per-mapping limit
                stack.append(value)
                stack.append(key)
    if stack:
        raise yaml.composer.ComposerError(
            None, None, f"walk exceeds {MAX_NODE_VISITS} node visits", stack[-1].start_mark,
        )
    faults.sort(key=lambda fault: fault[0].index)
    return [f"{name}:{mark.line + 1}: {reason}" for mark, reason in faults], count


def _yaml_fault(text: str, name: str, error: yaml.YAMLError) -> str:
    """Format the parser's problem and source line, including unmarked reader and shared-loader errors.

    tests/unique_yaml.py raises unmarked errors for anchors, aliases, the tag `!`, collection depth and plain
    scalars that YAML 1.2 core reads differently; their text ends with `at line N`, which gives the line. Any
    other unmarked error that is not a reader error reports line 1."""
    if isinstance(error, yaml.MarkedYAMLError):
        return f"{name}:{error.problem_mark.line + 1}: YAML error: {error.problem}"
    reason = error.reason if isinstance(error, yaml.reader.ReaderError) else str(error)
    stated = SHARED_LINE.search(reason)
    if stated is not None:
        return f"{name}:{stated.group(1)}: YAML error: {reason}"
    position = error.position if isinstance(error, yaml.reader.ReaderError) else 0
    line = sum(1 for _ in YAML_BREAK.finditer(text, 0, position)) + 1
    return f"{name}:{line}: YAML error: {reason}"


def compose_workflow(text: str, name: str) -> tuple[list[str], list[yaml.Node] | None]:
    """Return the tree composed within the line and node bounds, or a fault.

    The shared loader composes one document (a second document is a fault) and refuses anchors, aliases, the tag
    `!`, merge keys, duplicate keys by decoded value (1 and 1.0 are duplicates), collection depth past 64, more
    than 4 * len(text) + 4 parser events and plain scalars that YAML 1.2 core reads differently. If source
    construction succeeds, strict construction raises the first retained tag error, if any. An empty document gives
    an empty tree list.
    """
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"{name}: {len(lines)} lines, more than the bound of {MAX_LINES}"], None
    try:
        source = compose_source(text)
    except yaml.YAMLError as exc:
        return [_yaml_fault(text, name, exc)], None
    except ValueError as exc:
        # PyYAML's scanner raises an unmarked ValueError for a \U escape past U+10FFFF.
        return [f"{name}: YAML error: {exc}"], None
    return [], [] if source.root is None else [source.root]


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
        """Refuse the original fixture at its indentation error and its first three lines at the repeated uses key.

        tests/unique_yaml.py parses the whole stream before it checks keys, so the later parser error comes first."""
        text = (
            f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
            f"        uses: github/codeql-action/init@{PIN}  # v4.39.5\n"
            "      - uses: ./.github/actions/setup\n"
            "      - uses: ./.github/actions/a/b\n"
            "    uses: ./.github/workflows/reuse.yml\n"
        )
        self._assert_yaml_error(text, 5, "expected '<document start>', but found '<block mapping start>'")
        head = "".join(text.splitlines(keepends=True)[:3])
        self._assert_yaml_error(head, 2, "found duplicate key 'uses'")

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
        """Refuse other uses spellings and property placements that PyYAML cannot compose.

        A property before an explicit `?` key is a parser error ("mapping keys are not allowed here")."""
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
                if form.startswith("      - &k "):
                    self._assert_yaml_error(text, 1, anchor_fault(1))
                elif form.startswith(("      - !!map ?", "      - &s ?")):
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
        """Refuse split implicit keys and report an anchor at the line where its node starts."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        block = "mapping values are not allowed here"
        flow = "expected ',' or '}', but got ':'"
        forms = (
            ('- "us\\\n  es": actions/checkout@v4', 2, block),
            ('  "us\\\n  es": x', 2, block),
            ('- {"us\\\n  es": x}', 2, flow),
            ('      - "us\\\n        es": actions/checkout@v7', 2, block),
            ('      - name: x\n        "us\\\n        es": actions/checkout@v7', 3, "could not find expected ':'"),
            ('      - !!str &k "us\\\n        es": actions/checkout@v7', 1, anchor_fault(1)),
            ('      - &k !<tag:yaml.org,2002:str> "us\\\n        es": actions/checkout@v7', 1, anchor_fault(1)),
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
                root = compose_source(inner).root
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
                self._assert_yaml_error(form + "\n" + pinned, 1, alias_fault(1))
        for text in (
            "      - name: &k uses\n" + pinned,
            "      - name: &k uses\n      - *k : actions/checkout@v7\n",
            "      - name: &k run\n      - *k : x\n",
        ):
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, anchor_fault(1))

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
                steps = compose_source(text).root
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
        step = compose_source(text).root.value[0]
        self.assertEqual([(k.value, v.value) for k, v in step.value[1:]], [
            ("name", r'report, "a\"b":v1'), ("run", "echo ok"),
        ])
        self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))

    def test_flow_hash_after_nbsp_and_ascii_space(self) -> None:
        """U+00A0 keeps the hash inside the name and U+0020 starts a comment before the closing brace."""
        nbsp = '- {name: qa\u00a0#1, "uses": null}'
        step = compose_source(nbsp).root.value[0]
        self.assertEqual([(k.value, v.value) for k, v in step.value], [("name", "qa\u00a0#1"), ("uses", "null")])
        self._assert_unsupported(nbsp, 1)
        ascii_space = '- {name: qa #1, "uses": null}'
        self._assert_yaml_error(ascii_space, 1, "expected ',' or '}', but got '<stream end>'")

    def test_flow_uses_key_with_omitted_value_is_refused(self) -> None:
        """PyYAML composes the flow set entry as a uses mapping key with an empty value."""
        text = '- {"uses"}'
        [(key, value)] = compose_source(text).root.value[0].value
        self.assertEqual((key.value, value.value), ("uses", ""))
        self._assert_unsupported(text, 1)

    def test_uses_value_must_be_a_bare_same_line_scalar(self) -> None:
        """Refuse uses values with quotes, tags, anchors, aliases, empty or collection values, or continuations."""
        ref = f"actions/checkout@{PIN}"
        for value in (f'"{ref}"', f"'{ref}'", f"!!str {ref}", "", f"[{ref}]",
                      f"|\n  {ref}", f"\n  {ref}", f"{ref}\n  extra"):
            with self.subTest(value=value):
                self._assert_unsupported(f"uses: {value}\n", 1)
        self._assert_yaml_error(f"uses: &value {ref}\n", 1, anchor_fault(1))
        self._assert_yaml_error(f"anchor: &value {ref}\nuses: *value  # v7\n", 1, anchor_fault(1))
        self.assertEqual(pin_faults(f"uses: {ref}  # v7\n", "ok.yml"), ([], 1))

    def test_composed_nonplain_style_is_refused_even_with_matching_source(self) -> None:
        """Isolate the style check by planting a style change on an otherwise unchanged composed scalar."""
        text = f"uses: actions/checkout@{PIN}  # v7.0.1\n"
        source = compose_source(text)
        source.root.value[0][1].style = '"'
        with mock.patch(f"{__name__}.compose_source", return_value=source):
            self._assert_unsupported(text, 1)

    def test_collection_tags_must_match_collection_kinds(self) -> None:
        """Refuse mismatched value tags at the tag line, collection keys at the key line, and accept default tags.

        tests/unique_yaml.py refuses every collection key as unhashable, so a mismatched tag on a key collection
        is reported as that refusal."""
        cases = (
            ("? !!str {=: uses}\n: ./.github/actions/setup\n", 1, "found unhashable key"),
            ("? !!str [uses]\n: x\n", 1, "found unhashable key"),
            ("step: !!str {=: x}\n", 1, "expected a scalar node, but found mapping"),
            ("- !!omap [a: 1]\n", 1, "unsupported YAML tag 'tag:yaml.org,2002:omap'"),
            ("?\n  !!seq {a: 1}\n: x\n", 2, "found unhashable key"),
            ("step: !!map [x]\n", 1, "expected a mapping node, but found sequence"),
            ("? {a: 1}\n: x\n", 1, "found unhashable key"),
        )
        for text, line, reason in cases:
            with self.subTest(text=text):
                self._assert_yaml_error(text, line, reason)
        self.assertEqual(pin_faults("step: !!map {a: !!seq [x]}\n", "ok.yml"), ([], 0))

    def test_non_specific_collection_tags_are_refused(self) -> None:
        """Refuse the non-specific tag `!` on a collection at its line, as tests/unique_yaml.py does."""
        self._assert_yaml_error("step: ! {items: ! [one]}\n", 1, "explicit non-specific tag ! is unsupported at line 1")

    def test_duplicate_scalar_key_is_refused_at_second_occurrence(self) -> None:
        """Equivalent scalar spellings in one mapping fault, and names repeated across mappings pass."""
        self._assert_yaml_error('name: first\n"name": last\n', 2, "found duplicate key 'name'")
        self._assert_yaml_error("holder: &key name\nname: first\n*key : last\n", 1, anchor_fault(1))
        self.assertEqual(pin_faults("- name: first\n- name: last\n", "ok.yml"), ([], 0))

    def test_scalar_keys_compare_resolved_values_and_spellings(self) -> None:
        """Refuse keys equal by decoded value or by spelling, and plain keys that YAML 1.1 and 1.2 read differently.

        tests/unique_yaml.py decodes keys by YAML 1.2 core: 1, 1.0 and true are equal decoded values, and YES is
        the string "YES". The pin reader adds the same-spelling rule, so `1` and `'1'` are duplicates."""
        for key, decoded in (("0x1", "1"), ("1.0", "1.0"), ("true", "True")):
            with self.subTest(key=key):
                self._assert_yaml_error(f"1: first\n{key}: second\n", 2, f"found duplicate key {decoded}")
        self._assert_yaml_error("1: first\n'1': second\n", 2, "duplicate scalar key '1'")
        for key in ("01", "0o1"):
            with self.subTest(key=key):
                reason = "found duplicate key 1" if key == "01" else core_fault(key, 2)
                self._assert_yaml_error(f"1: first\n{key}: second\n", 2, reason)
        for key in ("0x10", "!!int 0o20"):
            with self.subTest(key=key):
                self._assert_yaml_error(f"16: first\n{key}: second\n", 2, "found duplicate key 16")
        for key in ("020", "1_6"):
            with self.subTest(key=key):
                self._assert_yaml_error(f"16: first\n{key}: second\n", 2, core_fault(key, 2))
        for first, second, decoded in (("0.0", "-0.0", "-0.0"), ("null", "~", "None")):
            with self.subTest(first=first, second=second):
                self._assert_yaml_error(f"{first}: first\n{second}: second\n", 2, f"found duplicate key {decoded}")
        self.assertEqual(pin_faults("true: first\nYES: second\n", "ok.yml"), ([], 0))

    def test_colliding_integer_key_hashes_decode_to_distinct_keys(self) -> None:
        """Decode eight hash-sharing integer keys distinctly and report the ninth on line 9."""
        values = [index * sys.hash_info.modulus for index in (0, 1, 2, 3, 4, 5, 6, 7)]
        text = "".join(f"{value}: ok\n" for value in values)
        source = compose_source(text)
        self.assertEqual(len(source.root.value), 8)
        self.assertEqual([source.keys[key] for key, _ in source.root.value], values)
        self._assert_yaml_error(f"{text}{8 * sys.hash_info.modulus}: ok\n", 9,
                                "more than 8 keys of one mapping share a hash")

    def _decoded_key(self, spelling: str) -> object:
        """Return the key of a one-entry mapping as tests/unique_yaml.py decodes it."""
        source = compose_source(f"{spelling}: ok\n")
        [(key, _)] = source.root.value
        return source.keys[key]

    def test_keys_decode_by_yaml_core_for_every_supported_tag(self) -> None:
        """Decode every supported scalar key type by YAML 1.2 core; YES and OFF are strings there."""
        cases = (("text", "text"), ("0x10", 16), ("1.00", 1.0), ("TRUE", True), ("false", False), ("~", None),
                 (".Inf", math.inf), ("-.INF", -math.inf), ("-0.0", -0.0), ("YES", "YES"), ("OFF", "OFF"))
        for spelling, expected in cases:
            with self.subTest(spelling=spelling):
                decoded = self._decoded_key(spelling)
                self.assertIs(type(decoded), type(expected))
                self.assertEqual(decoded, expected)

    def test_nan_keys_decode_to_float_nan(self) -> None:
        """Decode every accepted NaN casing to a float NaN key."""
        for spelling in (".nan", ".NaN", ".NAN"):
            with self.subTest(spelling=spelling):
                decoded = self._decoded_key(spelling)
                self.assertIs(type(decoded), float)
                self.assertTrue(math.isnan(decoded))

    def test_equivalent_float_keys_are_duplicates(self) -> None:
        """Refuse equivalent float spellings at the second key, including NaN and signed zero, by decoded value."""
        cases = (("1.0", "1.00", "1.0"), ("1.0e+3", "1000.0", "1000.0"), (".inf", ".Inf", "inf"),
                 ("-.inf", "-.INF", "-inf"), (".nan", ".NaN", "nan"), ("0.0", "-0.0", "-0.0"))
        for first, second, decoded in cases:
            with self.subTest(first=first, second=second):
                self._assert_yaml_error(f"{first}: a\n{second}: b\n", 2, f"found duplicate key {decoded}")

    def test_distinct_float_keys_and_scalar_tags_are_allowed(self) -> None:
        """Keep distinct float values and quoted or string-tagged spellings distinct from float keys.

        1, 1.0 and true decode to equal values and collide. PyYAML's YAML 1.1 resolver reads plain `1e3` and
        `1.0e3` as strings while YAML 1.2 core reads floats, so tests/unique_yaml.py refuses them as plain keys."""
        for text in ("2147483647.0: a\n4294967294.0: b\n", "'1e3': a\n1000.0: b\n", "!!str 1e3: a\n1000.0: b\n"):
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))
        self._assert_yaml_error("1: a\n1.0: b\ntrue: c\n", 2, "found duplicate key 1.0")
        for key in ("1e3", "1.0e3"):
            with self.subTest(key=key):
                self._assert_yaml_error(f"{key}: a\n1000.0: b\n", 1, core_fault(key, 1))

    def test_explicit_scalar_validation_faults_use_the_node_line(self) -> None:
        """Report tag, length and number faults on the key line below the explicit marker."""
        cases = (
            ("!!timestamp 2026-01-02", "unsupported YAML tag 'tag:yaml.org,2002:timestamp'"),
            ("1" * 65, "numeric key exceeds 64 characters"),
            ("!!int nope", "invalid YAML integer 'nope': invalid literal for int() with base 10"),
        )
        for key, reason in cases:
            with self.subTest(key=key):
                self._assert_yaml_error(f"?\n  {key}\n: ok\n", 2, reason)

    def test_explicit_duplicate_key_fault_uses_the_marker_line(self) -> None:
        """Report a duplicate key on its own line below an explicit marker."""
        self._assert_yaml_error("name: first\n?\n  name\n: second\n", 3, "found duplicate key 'name'")

    def test_explicit_flow_duplicate_key_fault_uses_the_marker_line(self) -> None:
        """Report explicit and implicit flow duplicates at the key line."""
        for separator in (", ?", ","):
            with self.subTest(separator=separator):
                text = f"{{name: first{separator}\n  name: second}}\n"
                self._assert_yaml_error(text, 2, "found duplicate key 'name'")

    def test_explicit_flow_uses_fault_uses_the_marker_line(self) -> None:
        """Report an explicit uses key at its key line in either flow mapping syntax."""
        for text in ("{?\n  uses: ./.github/actions/setup}\n", "[?\n  uses: ./.github/actions/setup]\n"):
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "bad.yml"), ([f"bad.yml:2: {UNSUPPORTED_USES}"], 0))

    def test_invalid_scalar_key_construction_is_a_yaml_fault(self) -> None:
        """Report a refused key tag and an invalid integer key on the key line."""
        self._assert_yaml_error("name: ok\n!custom key: value\n", 2, "unsupported YAML tag '!custom'")
        nope = "invalid YAML integer 'nope': invalid literal for int() with base 10"
        self._assert_yaml_error("name: ok\n!!int nope: value\n", 2, nope)

    def test_unreadable_tagged_numbers_are_line_faults(self) -> None:
        """Report an `!!int` or `!!float` with nothing left after dropping underscores and a sign as a line fault.

        Such a value or key (`''`, `_`) is a YAML fault on its line, never a built-in exception (CodeRabbit review
        thread 4865301083). A valid tagged number passes, including a float without digits such as `.inf`."""
        cases = (
            ("name: !!int ''\n", 1, "invalid YAML integer '': no digits"),
            ('name: !!int ""\n', 1, "invalid YAML integer '': no digits"),
            ("name: !!float ''\n", 1, "invalid YAML float '': no digits"),
            ("name: !!int _\n", 1, "invalid YAML integer '_': no digits"),
            ("!!int '': value\n", 1, "invalid YAML integer '': no digits"),
            ("?\n  !!float ''\n: ok\n", 2, "invalid YAML float '': no digits"),
        )
        for text, line, reason in cases:
            with self.subTest(text=text):
                self._assert_yaml_error(text, line, reason)
        for text in ("name: !!int 7\n", "name: !!float .inf\n"):  # bound: two inputs
            with self.subTest(text=text):
                self.assertEqual(pin_faults(text, "ok.yml"), ([], 0))

    def test_only_supported_scalar_key_tags_are_constructed(self) -> None:
        """Refuse collection, binary and timestamp tags on scalar keys, and accept string, integer, float and null keys.

        1, 1.0 and true decode to equal values, so one mapping holds only one of them."""
        cases = (("seq", "x", "expected a sequence node, but found scalar"),
                 ("map", "x", "expected a mapping node, but found scalar"),
                 ("binary", "eA==", "unsupported YAML tag 'tag:yaml.org,2002:binary'"),
                 ("timestamp", "2026-01-01", "unsupported YAML tag 'tag:yaml.org,2002:timestamp'"))
        for tag, value, reason in cases:
            with self.subTest(tag=tag):
                self.assertEqual(pin_faults(f"!!{tag} {value}: ok\n", "w.yml"), ([f"w.yml:1: YAML error: {reason}"], 0))
        self.assertEqual(pin_faults("{text: ok, 2: ok, 2.5: ok, true: ok, null: ok}", "w.yml"), ([], 0))
        self.assertEqual(pin_faults("{1: ok, 1.0: ok}", "w.yml"), (["w.yml:1: YAML error: found duplicate key 1.0"], 0))

    def test_yaml_value_key_is_a_string_and_collides_with_quoted_equals(self) -> None:
        """Accept a plain equals key as a string, refuse duplicate equals keys, and refuse every `!!value` tag.

        tests/unique_yaml.py resolves a plain `=` to a string and has no value tag in its allow-list."""
        self.assertEqual(pin_faults("{=: ok}", "w.yml"), ([], 0))
        for text in ('{=: a, "=": b}', '{"=": a, =: b}', '{!!value =: a, "=": b}'):
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, "found duplicate key '='")
        for text in ("!!value =: ok\n", "!!value label: ok\n", "!!value uses: ./.github/actions/setup\n",
                     '!!value "": ok\n'):
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, "unsupported YAML tag 'tag:yaml.org,2002:value'")

    def test_sexagesimal_key_length_limit(self) -> None:
        """On lines 1 and 2, assert the exact YAML fault and zero pin references for both key lengths.

        The 64-character key calls the integer constructor once and then disagrees with YAML 1.2 core.
        The 65-character key raises the length fault without calling the integer constructor."""
        fields = ":02" * 21
        decimal = 60**21 + 2 * (60**21 - 1) // 59
        at_limit = f"1{fields}"
        length_fault = "invalid YAML integer of 65 characters: sexagesimal number exceeds 64 characters"
        safe_loader = yaml.SafeLoader
        for line, prefix in ((1, ""), (2, "# leading comment\n")):
            with (
                self.subTest(line=line),
                mock.patch.object(safe_loader, "construct_yaml_int", wraps=safe_loader.construct_yaml_int) as convert,
            ):
                self._assert_yaml_error(
                    f"{prefix}? {at_limit}\n: first\n{decimal}: second\n", line, core_fault(at_limit, line),
                )
                convert.assert_called_once()
                self.assertEqual(convert.call_args.args[1].value, at_limit)
                convert.reset_mock()
                self._assert_yaml_error(f"{prefix}? 10{fields}\n: ok\n", line, length_fault)
                convert.assert_not_called()

    def test_float_key_length_limit_leaves_long_string_keys_allowed(self) -> None:
        """Apply the same character boundary to float keys and accept a longer quoted spelling."""
        at_limit = "1." + "0" * 62
        over_limit = at_limit + "0"
        self.assertEqual(pin_faults(f'{at_limit}: ok\n"{over_limit}": ok\n', "w.yml"), ([], 0))
        self._assert_yaml_error(f"{over_limit}: ok\n", 1, "numeric key exceeds 64 characters")

    def test_merge_key_is_refused_but_quoted_text_is_ordinary(self) -> None:
        """Refuse merge keys and anchors, and accept a quoted merge spelling in anchor-free YAML."""
        self._assert_yaml_error("base: &base {name: demo}\nstep:\n  <<: *base\n", 1, anchor_fault(1))
        self._assert_yaml_error('base: &base {name: demo}\nstep:\n  "<<": *base\n', 1, anchor_fault(1))
        self._assert_yaml_error("step:\n  <<: {name: demo}\n", 2, "found unsupported YAML 1.1 '<<' merge key")
        self.assertEqual(pin_faults('step:\n  "<<": {name: demo}\n', "ok.yml"), ([], 0))

    def test_merge_tag_on_complex_keys_is_refused(self) -> None:
        """Refuse the merge tag on either collection type used as a key; the collection key is unhashable."""
        for key in ("[]", "{}"):
            with self.subTest(key=key):
                self._assert_yaml_error(f"? !!merge {key}\n: {{name: demo}}\n", 1, "found unhashable key")

    def test_uses_in_complex_key_is_refused_inline_or_through_alias(self) -> None:
        """Refuse a uses mapping as a complex key, which tests/unique_yaml.py reads as an unhashable key, and an
        aliased key on the anchor line."""
        self._assert_yaml_error("? {uses: ./.github/actions/setup}\n: value\n", 1, "found unhashable key")
        self._assert_yaml_error("step: &s\n  uses: ./.github/actions/setup\n? *s\n: value\n", 1, anchor_fault(1))

    def test_collection_keys_report_the_loader_line(self) -> None:
        """Report a mapping or sequence key at the opening line of the collection."""
        for key in ("uses: ./.github/actions/setup", "[{uses: ./.github/actions/setup}]"):  # bound: two key kinds
            with self.subTest(key=key):
                self._assert_yaml_error(f"# heading\n?\n  {key}\n: value\n", 3, "found unhashable key")

    def test_repeated_complex_key_aliases_are_refused_at_the_anchor(self) -> None:
        """Refuse a mapping anchored as a value and then reused as two distinct complex keys."""
        text = "step: &s\n  uses: ./.github/actions/setup\none:\n  ? *s\n  : a\ntwo:\n  ? *s\n  : b\n"
        self.assertEqual(pin_faults(text, "w.yml"), (
            [f"w.yml:1: YAML error: {anchor_fault(1)}"], 0,
        ))

    def test_anchor_fault_uses_the_node_start_line_after_a_tag(self) -> None:
        """Report an anchor at the line where its node starts, which is the tag line when a tag comes first."""
        self._assert_yaml_error("name: !!str\n  &label setup\n", 1, "YAML anchors are unsupported at line 1")

    def test_anchor_and_alias_spelling_in_values_and_comments_is_allowed(self) -> None:
        """Accept the same characters in scalar content and comments and refuse them as node properties."""
        text = "name: '&label *label'  # &label *label\nuses: ./.github/actions/setup\n"
        self.assertEqual(pin_faults(text, "w.yml"), ([], 1))
        for value, kind in (("&label setup", "anchors"), ("*label", "aliases")):
            with self.subTest(value=value):
                self._assert_yaml_error(text + f"extra: {value}\n", 3, f"YAML {kind} are unsupported at line 3")

    def test_tag_directives_resolve_only_to_supported_tags(self) -> None:
        """A %TAG directive is read, and every tag it produces must still be a supported tag of the shared loader.

        A handle that resolves to a tag outside the allow-list is refused at the node; a handle that resolves to
        a core tag such as tag:yaml.org,2002:str is accepted like `!!str`."""
        tagged_nodes = "---\n- !e!a one\n- !e!a two\n"
        self._assert_yaml_error("%TAG !e! tag:example.org,2026:x/\n" + tagged_nodes, 3,
                                "unsupported YAML tag 'tag:example.org,2026:x/a'")
        later = "name: first\n...\n# later document\n%TAG !! tag:yaml.org,2002:\n---\nname: second\n"
        self._assert_yaml_error(later, 4, "but found another document")
        self._assert_yaml_error("%TAG\n---\nname: missing payload\n", 1, "expected '!', but found '\\n'")
        self._assert_yaml_error(tagged_nodes, 2, "found undefined tag handle '!e!'")
        core = "%TAG !e! tag:yaml.org,2002:\n---\nname: !e!str x\n"
        self.assertEqual(pin_faults(core, "ok.yml"), ([], 0))
        versioned = "%YAML 1.1\n---\nname: '%TAG !e! example'\n"
        self.assertEqual(pin_faults(versioned, "ok.yml"), ([], 0))

    def test_node_bound_spans_collections_and_documents(self) -> None:
        """Refuse anchors, a second document and a collection past the shared loader's entry bound."""
        self._assert_yaml_error("a: &a [*a]", 1, "YAML anchors are unsupported at line 1")
        self._assert_yaml_error("1\n---\n2\n", 2, "but found another document")
        with mock.patch.object(shared_loader(), "MAX_NODES", 1):
            self.assertEqual(pin_faults("a: [b]", "ok.yml"), ([], 0))
            self._assert_yaml_error("a: [b, c]", 1, "sequence exceeds 1 entries")
            self._assert_yaml_error("a: {b: 1, c: 2}", 1, "mapping exceeds 1 entries")

    def test_total_node_limit_stops_before_construction(self) -> None:
        """Accept 20,000 nodes, then fault at node 20,001 before either construction pass."""
        first = "first: [" + ", ".join(["x"] * 10_000) + "]\n"
        at_limit = first + "second: [" + ", ".join(["x"] * 9_995)
        self.assertEqual(pin_faults(at_limit + "]\n", "ok.yml"), ([], 0))
        with mock.patch.object(shared_loader()._UniqueKeyLoader, "construct_document", autospec=True) as construct:
            self._assert_yaml_error(at_limit + ",\n  x]\n", 3, "document exceeds 20000 nodes")
            construct.assert_not_called()

    TAGGED = "%TAG !p! tag:example.com,2000:\n---\nname: push\nlist: [1, " + ", ".join(["!p!x 1"] * 50) + "]\n"

    def test_pin_reader_stops_composing_at_the_first_unsupported_tag(self) -> None:
        """Fault on the first %TAG-expanded scalar's line after composing only the four scalars before it.

        The pin reader passes defer_unknown_tags=False, so the 49 later tagged scalars are never composed and their
        expanded tag text is never kept (CodeRabbit 4900138998: deferred errors kept one expanded tag per node)."""
        loader = shared_loader()
        created: list[object] = []
        real_source = loader.YamlSource

        def record_source() -> object:
            """Create the reader's YamlSource and keep it for inspection."""
            created.append(real_source())
            return created[-1]

        with mock.patch.object(loader, "YamlSource", side_effect=record_source):
            self._assert_yaml_error(self.TAGGED, 4, "unsupported YAML tag 'tag:example.com,2000:x'")
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].node_count, 4)
        self.assertEqual(created[0].tags, {})

    def test_deferred_tag_errors_stay_the_shared_loader_default(self) -> None:
        """Without the keyword, compose the whole document and raise the same first tag error in strict construction."""
        loader = shared_loader()
        deferred = loader.YamlSource()
        loader.load_unique_yaml(self.TAGGED, source=deferred)
        self.assertEqual(deferred.node_count, 56)
        with self.assertRaises(loader.YAMLError) as late:
            loader.construct_strict_yaml(deferred)
        with self.assertRaises(loader.YAMLError) as early:
            loader.load_unique_yaml(self.TAGGED, source=loader.YamlSource(), defer_unknown_tags=False)
        self.assertEqual(str(early.exception), str(late.exception))

    REPOSITORY_CASES = (
        "name: push\nlist: [!!str 1, !!int 2, !!str x]\n",
        "list: [!!timestamp 2001-12-14, !!str 1, !!str 2]\n",
        "? !!str {=: uses}\n: x\nlist: [!!str 1, !!str 2]\n",
        "{!!value =: a, \"=\": b, c: !!merge d}\n",
    )

    def tag_outcome(self, text: str, **keyword: bool) -> tuple[str, int, int]:
        """Load and strictly construct text; return the result or first error text, node count and kept tag count."""
        loader = shared_loader()
        source = loader.YamlSource()
        try:
            loader.load_unique_yaml(text, source=source, **keyword)
            outcome = repr(loader.construct_strict_yaml(source))
        except loader.YAMLError as exc:
            outcome = str(exc)
        return outcome, source.node_count, len(source.tags)

    def test_fail_fast_mode_treats_repository_tags_as_the_default(self) -> None:
        """Repository tags (supported, refused, or on the wrong node kind) give the default mode's outcome."""
        self.assertIn("tag:yaml.org,2002:merge", shared_loader().REPOSITORY_TAGS)
        self.assertNotIn("tag:example.com,2000:x", shared_loader().REPOSITORY_TAGS)
        for text in self.REPOSITORY_CASES:
            with self.subTest(text=text):
                default = self.tag_outcome(text)
                self.assertEqual(self.tag_outcome(text, defer_unknown_tags=False), default)

    MIXED_TAG_CASES = (
        ("first: !!timestamp 2001-12-14\nsecond: !custom x\n", "unsupported YAML tag 'tag:yaml.org,2002:timestamp'"),
        ("first: !!timestamp nope\nsecond: !custom x\n", "unsupported YAML tag 'tag:yaml.org,2002:timestamp'"),
        ("first: !!map x\nsecond: !custom x\n", "expected a mapping node, but found scalar"),
    )

    def test_early_stop_reports_a_tag_error_saved_before_it(self) -> None:
        """A repository-tag error saved on line 1 stays the reported fault when !custom on line 2 stops composition.

        Fail-fast mode still stops at the !custom node, composing fewer nodes than the default mode, but raises the
        error saved for strict construction, so both modes report the same first fault (CodeRabbit 4902501188)."""
        for text, reason in self.MIXED_TAG_CASES:
            with self.subTest(text=text):
                self._assert_yaml_error(text, 1, reason)
                fail_fast = self.tag_outcome(text, defer_unknown_tags=False)
                default = self.tag_outcome(text)
                self.assertEqual(fail_fast[0], default[0])
                self.assertLess(fail_fast[1], default[1])

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_long_decimal_key_converts_under_the_default_digit_limit(self) -> None:
        """With Python's digit limit off (0) or raised, PyYAML converts an explicit key under the default limit: a key
        of default + 1 decimal digits gets the default limit's fault on its line 3, a key of the default digit count
        converts and reaches the 64-character key guard, and the runtime limit is back after the load (CodeRabbit
        4869339697)."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        default = sys.int_info.default_max_str_digits
        construct = yaml.SafeLoader.construct_yaml_int
        seen: list[int] = []

        def recorded(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int:
            """Note the digit limit in force, then construct as PyYAML does."""
            seen.append(sys.get_int_max_str_digits())
            return construct(loader, node)

        def key_faults(digits: int, limit: int) -> list[str]:
            """Return the pin faults of a workflow whose only job key is digits decimal ones, under limit."""
            sys.set_int_max_str_digits(limit)
            faults = pin_faults(f"on: push\njobs:\n  ? {'1' * digits}\n  : {{}}\n", "w.yml")[0]
            self.assertEqual(sys.get_int_max_str_digits(), limit)
            return faults

        expected = key_faults(default + 1, default)
        self.assertEqual(len(expected), 1)
        prefix = f"w.yml:3: YAML error: invalid YAML integer of {default + 1} characters"
        self.assertTrue(expected[0].startswith(prefix), expected[0])
        self.assertIn(f"Exceeds the limit ({default} digits)", expected[0])
        at_default = ["w.yml:3: YAML error: numeric key exceeds 64 characters"]
        for limit in (0, 2 * default):  # bound: the limit off and the limit raised
            for digits, faults in ((default + 1, expected), (default, at_default)):  # bound: past and at the default
                with self.subTest(limit=limit, digits=digits), mock.patch.object(yaml.SafeLoader, "construct_yaml_int",
                                                                                 recorded):
                    seen.clear()
                    self.assertEqual(key_faults(digits, limit), faults)
                    self.assertTrue(seen)
                    self.assertEqual(set(seen), {default})

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_tagged_integer_spellings_are_bounded_whatever_the_digit_limit(self) -> None:
        """An explicit !!int of default + 1 digits in every spelling int() accepts (plain, spaces around it, a sign
        after a space, Arabic-Indic digits) gets the default limit's fault on its line 3 with Python's limit off (0)
        or raised, as under the default limit, and the runtime limit is back after the load (CodeRabbit 4909463724).
        A runtime limit below the default stays in force."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        default = sys.int_info.default_max_str_digits
        digits = "7" * (default + 1)
        spellings = (digits, f" {digits}", f"{digits} ", f" -{digits}", "\u0663" * (default + 1))

        def value_faults(value: str, limit: int) -> list[str]:
            """Return the pin faults of a workflow whose env value is value tagged !!int, under limit."""
            sys.set_int_max_str_digits(limit)
            faults = pin_faults(f'on: push\nenv:\n  BUILD_ID: !!int "{value}"\n', "w.yml")[0]
            self.assertEqual(sys.get_int_max_str_digits(), limit)
            return faults

        for value in spellings:  # bound: five spellings
            expected = [f"w.yml:3: YAML error: invalid YAML integer of {len(value)} characters: Exceeds the limit "
                        f"({default} digits) for integer string conversion"]
            self.assertEqual(value_faults(value, default), expected)
            for limit in (0, 2 * default):  # bound: the limit off and the limit raised
                with self.subTest(limit=limit, value=value[:2]):
                    self.assertEqual(value_faults(value, limit), expected)
        lowest = sys.int_info.str_digits_check_threshold
        self.assertEqual(value_faults("7" * (lowest + 1), lowest),
                         [f"w.yml:3: YAML error: invalid YAML integer of {lowest + 1} characters: Exceeds the limit "
                          f"({lowest} digits) for integer string conversion"])

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_long_leading_zero_key_core_reading_converts_under_the_default_digit_limit(self) -> None:
        """PyYAML reads a plain leading-zero key in base 8; with Python's digit limit off (0) or raised, its YAML 1.2
        core decimal reading converts under the default limit: a key of default + 1 characters disagrees with core on
        line 3 as under the default limit, default zeros or a sign and default digits agree and reach the 64-character
        key guard, and the runtime limit is back after the load (CodeRabbit 4903005613)."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        default = sys.int_info.default_max_str_digits
        seen: list[int] = []

        def recorded_int(value: str, base: int) -> int:
            """Note the digit limit in force, then convert as int() does."""
            seen.append(sys.get_int_max_str_digits())
            return int(value, base)

        def key_faults(key: str, limit: int) -> list[str]:
            """Return the pin faults of a workflow whose only job key is the plain scalar key, under limit."""
            sys.set_int_max_str_digits(limit)
            faults = pin_faults(f"on: push\njobs:\n  ? {key}\n  : {{}}\n", "w.yml")[0]
            self.assertEqual(sys.get_int_max_str_digits(), limit)
            return faults

        past = [f"w.yml:3: YAML error: plain YAML scalar of {default + 1} characters disagrees with YAML 1.2 core at "
                "line 3"]
        self.assertEqual(key_faults("0" * (default + 1), default), past)
        at_default = ["w.yml:3: YAML error: numeric key exceeds 64 characters"]
        cases = (("0" * (default + 1), past), ("0" + "7" * default, past), ("0" * default, at_default),
                 ("+" + "7" * default, at_default))
        core_int = mock.patch.object(shared_loader(), "int", create=True, side_effect=recorded_int)
        for limit in (0, 2 * default):  # bound: the limit off and the limit raised
            for key, faults in cases:  # bound: four keys
                with self.subTest(limit=limit, key=key[:2], length=len(key)), core_int:
                    seen.clear()
                    self.assertEqual(key_faults(key, limit), faults)
                    self.assertTrue(seen)
                    self.assertEqual(set(seen), {default})

    def test_recursive_anchor_is_refused(self) -> None:
        """Refuse a self-referencing sequence before counting the pinned action beside it."""
        text = f"loop: &a [*a]\nuses: actions/checkout@{PIN}  # v7.0.1\n"
        self._assert_yaml_error(text, 1, "YAML anchors are unsupported at line 1")

    def test_parser_nesting_limit_is_a_yaml_fault(self) -> None:
        """Accept two nested sequences and report the loader's 64-collection limit on line 1 at recursion depth."""
        self.assertEqual(pin_faults("[[a]]", "ok.yml"), ([], 0))
        depth = sys.getrecursionlimit()
        self._assert_yaml_error("[" * depth + "a" + "]" * depth, 1, "YAML collection depth exceeds 64 at line 1")

    def test_collection_depth_limit_precedes_composition(self) -> None:
        """Accept 64 nested collections and report the loader's depth fault where the 65th opens on line 2."""
        self.assertEqual(pin_faults("[" * 64 + "a" + "]" * 64, "ok.yml"), ([], 0))
        self._assert_yaml_error("[" * 64 + "\n [a]" + "]" * 64, 2, "YAML collection depth exceeds 64 at line 2")

    def test_out_of_range_unicode_escape_is_a_yaml_fault(self) -> None:
        """Report an escape past U+10FFFF without a line and accept the largest Unicode code point.

        PyYAML's scanner raises the ValueError of chr(), which tests/unique_yaml.py passes on without a mark."""
        with self.assertRaises(ValueError) as error:
            chr(0x110000)
        self.assertEqual(pin_faults('on: push\nname: "\\U00110000"\n', "bad.yml"),
                         ([f"bad.yml: YAML error: {error.exception}"], 0))
        self.assertEqual(pin_faults('on: push\nname: "\\U0010FFFF"\n', "ok.yml"), ([], 0))

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_yaml_version_digit_limit_reports_a_pin_fault_at_the_directive(self) -> None:
        """Report an oversized minor version on its directive line."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        limit = sys.int_info.default_max_str_digits
        sys.set_int_max_str_digits(limit)
        text = f"# heading\n%YAML 1.{'0' * limit}2\n---\nname: demo\n"
        self._assert_yaml_error(text, 2, "YAML version number exceeds Python's integer digit limit")

    def test_yaml_error_replaces_partial_document_results(self) -> None:
        """A later document, well-formed or not, yields one fault at its marker and no partial results."""
        first = f"uses: actions/checkout@{PIN}  # v7.0.1\n---\n"
        self._assert_yaml_error(first + "name: ok\n", 2, "but found another document")
        self._assert_yaml_error(first + 'name: "\n', 2, "but found another document")
        self._assert_yaml_error("name: ok\nvalue: \x00\n", 2, "special characters are not allowed")

    def test_every_document_is_checked(self) -> None:
        """A second document is refused at its marker, so no reference in it is read."""
        first = f"uses: actions/checkout@{PIN}  # v7.0.1\n---\n"
        self._assert_yaml_error(first + "uses: actions/checkout@v7\n", 2, "but found another document")

    def test_missing_pyyaml_fails_when_the_reader_is_called(self) -> None:
        """Importers can load the module without PyYAML and the reader names the dependency on use."""
        with mock.patch(f"{__name__}.yaml", None):
            with self.assertRaises(AssertionError) as caught:
                pin_faults("", "missing.yml")
        self.assertEqual(str(caught.exception), MISSING_YAML)
        self.assertIn("requirements-test.txt", str(caught.exception))
        self.assertEqual(pin_faults("", "ok.yml"), ([], 0))

    def _parse_sample(self, texts: tuple[str, ...], count: int) -> _Sample:
        """Prepare a parse operation and its expected results."""
        return lambda: [pin_faults(text, "ok.yml") for text in texts], [([], count)] * len(texts)

    def _call_count(self, sample: _Sample) -> int:
        """Count Python and C calls plus str or bytes C-call receivers and module regex subjects.

        Stand-ins around this module's compiled patterns (PINNED, VERSION_COMMENT, LOCAL, COMMENT,
        YAML_BREAK, SHARED_LINE, VALUE_SEPARATOR) keep each pattern call at one C call and add the
        clamped subject length (between pos and endpos when passed) on eager calls. For finditer,
        creating the iterator adds no subject characters; each yielded match adds the advance from
        pos (or the previous match end) to match.end(), and exhausting the iterator adds the
        remaining characters through endpos. This module, tests/unique_yaml.py and PyYAML make no
        direct re.<function> match calls; compiled patterns outside this module's globals that
        measured operations reach (tests/unique_yaml.py's BOOL_SPELLING, CORE_INTS, CORE_FLOAT,
        CORE_FLOAT_SPECIAL, SIGNED_LEADING_DOT and _UniqueKeyLoader.yaml_implicit_resolvers,
        PyYAML's Reader.NON_PRINTABLE and SafeLoader.yaml_implicit_resolvers, or a pattern method
        bound before _call_count runs) keep re.Pattern as their C receiver and are not weighted by
        subject length. Subject length also cannot measure backtracking within one match. Restore
        the profiler and module patterns even on error and check the result on success.
        """
        operation, expected = sample
        calls = 0
        subject_chars = [0]

        def count_call(frame, event, arg):
            """Count call and c_call events outside stand-in frames and add str or bytes receiver lengths."""
            nonlocal calls
            if frame.f_code in _STAND_IN_CODES:
                if event == "c_call" and isinstance(getattr(arg, "__self__", None), re.Pattern):
                    calls += 1
                return
            if event in ("call", "c_call"):
                calls += 1
            if event == "c_call":
                receiver = getattr(arg, "__self__", None)
                if isinstance(receiver, (str, bytes)):
                    calls += len(receiver)

        with _measured_patterns(subject_chars):
            previous = sys.getprofile()
            sys.setprofile(count_call)
            try:
                result = operation()
                measured = calls + subject_chars[0]  # Exclude the call that restores the profiler.
            finally:
                _restore_profiler(previous)
        self.assertEqual(result, expected)
        return measured

    def _assert_call_growth(self, small: _Sample, large: _Sample, limit: float, *, strict: bool = False) -> None:
        """Bound the weighted call ratio, allowing equality unless strict."""
        baseline = self._call_count(small)
        scaled = self._call_count(large)
        self.assertGreater(baseline, 0)
        check = self.assertLess if strict else self.assertLessEqual
        check(scaled, limit * baseline, f"call ratio {scaled / baseline:.2f} ({scaled}/{baseline})")

    def test_call_count_is_repeatable(self) -> None:
        """Count one Python call and one built-in call twice and restore the previous profiler."""
        previous = sys.getprofile()
        sample = (lambda: len("abc"), 3)
        self.assertEqual([self._call_count(sample) for _ in range(2)], [2, 2])
        self.assertIs(sys.getprofile(), previous)

    def test_call_count_weights_string_and_bytes_receivers(self) -> None:
        """Include receiver lengths for str and bytes calls, even when the receiver is empty."""
        self.assertEqual(self._call_count((lambda: "abc".count("x"), 0)), 2 + 3)
        self.assertEqual(self._call_count((lambda: b"abcd".find(b"x"), -1)), 2 + 4)
        self.assertEqual(self._call_count((lambda: "".find("x"), -1)), 2)

    def test_call_count_weights_compiled_pattern_calls(self) -> None:
        """Include subject lengths for eager compiled-pattern methods, and zero for empty subjects."""
        cases: tuple[tuple[str, _Sample, int], ...] = (
            ("search_miss", (lambda: PINNED.search("abcd"), None), 2 + 4),
            ("search_hit", (lambda: VALUE_SEPARATOR.search("a: b").span(), (1, 3)), 3 + 4),  # type: ignore[union-attr]
            ("match_miss", (lambda: VALUE_SEPARATOR.match("a: b"), None), 2 + 4),
            ("match_hit", (lambda: VALUE_SEPARATOR.match(":  b").span(), (0, 3)), 3 + 4),  # type: ignore[union-attr]
            ("fullmatch", (lambda: VALUE_SEPARATOR.fullmatch(": ").span(), (0, 2)), 3 + 2),  # type: ignore[union-attr]
            ("findall", (lambda: VALUE_SEPARATOR.findall("a: b c: d"), [": ", ": "]), 2 + 9),
            ("split", (lambda: VALUE_SEPARATOR.split("a: b"), ["a", "b"]), 2 + 4),
            ("sub", (lambda: VALUE_SEPARATOR.sub("=", "a: b"), "a=b"), 2 + 4),
            ("subn", (lambda: VALUE_SEPARATOR.subn("=", "a: b"), ("a=b", 1)), 2 + 4),
            ("empty_search", (lambda: PINNED.search(""), None), 2),
            ("empty_match", (lambda: VALUE_SEPARATOR.match(""), None), 2),
            ("empty_sub", (lambda: VALUE_SEPARATOR.sub("=", ""), ""), 2),
        )
        for label, sample, expected_count in cases:  # bound: twelve fixed cases
            with self.subTest(case=label):
                self.assertEqual(self._call_count(sample), expected_count)

    def test_call_count_weights_pattern_pos_endpos_and_finditer(self) -> None:
        """Weight bounded [pos:endpos] slices and count finditer spans lazily as matches are consumed."""
        def collect_spans(text: str, pos: int = 0, endpos: int = sys.maxsize) -> list[tuple[int, int]]:
            """Collect VALUE_SEPARATOR match spans with an explicit loop across Python versions."""
            found: list[tuple[int, int]] = []
            for match in VALUE_SEPARATOR.finditer(text, pos, endpos):  # bound: len(text) + 1 matches
                found.append(match.span())
            return found

        cases: tuple[tuple[str, _Sample, int], ...] = (
            ("search_slice", (lambda: VALUE_SEPARATOR.search("xxa: byy", 2, 6).span(), (3, 5)), 3 + 4),  # type: ignore[union-attr]
            ("search_kwargs", (lambda: VALUE_SEPARATOR.search("xxa: byy", pos=2, endpos=6).span(), (3, 5)), 3 + 4),  # type: ignore[union-attr]
            ("match_slice", (lambda: VALUE_SEPARATOR.match("xx:  byy", 2, 5).span(), (2, 5)), 3 + 3),  # type: ignore[union-attr]
            ("clamped_slice", (lambda: VALUE_SEPARATOR.search("a: b", -3, 99).span(), (1, 3)), 3 + 4),  # type: ignore[union-attr]
            ("empty_slice", (lambda: PINNED.search("abcd", 2, 2), None), 2),
            ("reversed_slice", (lambda: VALUE_SEPARATOR.search("a: b", 3, 1), None), 2),
            ("negative_endpos", (lambda: VALUE_SEPARATOR.search("a: b", 0, -1), None), 2),
            ("finditer_unconsumed", (lambda: YAML_BREAK.finditer("ab\ncd\n") and None, None), 2),
            ("finditer_first", (lambda: next(YAML_BREAK.finditer("ab\ncdefgh")).span(), (2, 3)), 4 + 3),
            ("finditer_first_slice", (lambda: next(YAML_BREAK.finditer("xxab\ncdyy", 2, 7)).span(), (4, 5)), 4 + 3),
            ("finditer_miss_slice", (lambda: next(YAML_BREAK.finditer("xxabcdyy", 2, 6), None), None), 3 + 4),
            ("finditer_all", (lambda: collect_spans("a: b c: d"), [(1, 3), (6, 8)]), 7 + 9),
            ("finditer_all_slice", (lambda: collect_spans("xxa: byy", 2, 6), [(3, 5)]), 5 + 4),
            ("finditer_empty", (lambda: collect_spans(""), []), 3),
        )
        for label, sample, expected_count in cases:  # bound: fourteen fixed cases
            with self.subTest(case=label):
                self.assertEqual(self._call_count(sample), expected_count)

    def test_call_count_restores_compiled_patterns_on_error(self) -> None:
        """Install stand-ins during measurement and restore every module pattern on return or exception."""
        expected_names = {"PINNED", "VERSION_COMMENT", "LOCAL", "COMMENT", "YAML_BREAK", "SHARED_LINE",
                          "VALUE_SEPARATOR"}
        originals = {name: getattr(sys.modules[__name__], name) for name in expected_names}
        for pattern in originals.values():  # bound: seven module patterns
            self.assertIsInstance(pattern, re.Pattern)

        def inspect_active() -> tuple[str, int, bool]:
            """Read delegated attributes while stand-ins are active inside _call_count."""
            active = all(isinstance(globals()[name], _PatternStandIn) for name in expected_names)
            return VALUE_SEPARATOR.pattern, VALUE_SEPARATOR.flags, active

        self._call_count((inspect_active, (originals["VALUE_SEPARATOR"].pattern,
                                           originals["VALUE_SEPARATOR"].flags, True)))
        for name, original in originals.items():  # bound: seven module patterns
            self.assertIs(globals()[name], original)

        def fail_after_search() -> None:
            """Run one counted regex search and raise so cleanup must restore module globals."""
            VALUE_SEPARATOR.search("a: b")
            raise RuntimeError("boom")

        with self.assertRaisesRegex(RuntimeError, "boom"):
            self._call_count((fail_after_search, None))
        with self.assertRaises(TypeError):
            self._call_count((lambda: VALUE_SEPARATOR.search(None), None))  # type: ignore[arg-type]
        for name, original in originals.items():  # bound: seven module patterns
            self.assertIs(globals()[name], original)

    def test_call_count_preserves_active_cprofile(self) -> None:
        """Check that cProfile records calls after success and after the original exception propagates."""
        error = ValueError("operation failed")

        def fail():
            """Raise the prepared ValueError."""
            raise error

        def marker():
            """Do nothing so cProfile can record the call."""
            pass

        self.addCleanup(_restore_profiler, sys.getprofile())
        with cProfile.Profile() as profiler:
            self._call_count((lambda: 1, 1))
            marker()
            with self.assertRaises(ValueError) as caught:
                self._call_count((fail, None))
            self.assertIs(caught.exception, error)
            marker()
        self.assertEqual([entry.callcount for entry in profiler.getstats() if entry.code is marker.__code__], [2])

    def test_call_count_reenables_displaced_c_profiler(self) -> None:
        """Exercise the non-callable hook even where cProfile runs independently of sys.setprofile."""
        profiler = mock.NonCallableMock(spec=cProfile.Profile)
        with mock.patch.object(sys, "getprofile", return_value=profiler), mock.patch.object(sys, "setprofile"):
            self._call_count((lambda: 1, 1))
        profiler.enable.assert_called_once_with()

    def test_call_count_restores_profiler_on_error(self) -> None:
        """Restore a pre-existing profiler even when the measured operation raises."""
        def previous(_frame, _event, _arg):
            pass

        self.addCleanup(_restore_profiler, sys.getprofile())
        sys.setprofile(previous)
        with self.assertRaises(ValueError):
            self._call_count((lambda: int("invalid"), None))
        self.assertIs(sys.getprofile(), previous)

    def _with_rescan(self, sample: _Sample, text: str) -> _Sample:
        """Plant a full whitespace scan per character without changing the operation's result."""
        operation, expected = sample

        def rescan():
            for _ in text:
                sum(char.isspace() for char in text)
            return operation()

        return rescan, expected

    def test_quadratic_step_walk_is_rejected(self) -> None:
        """Quadrupling local steps with repeated rescans breaches the walk's call limit."""
        samples = []
        for count in (4, 16):
            text = "- uses: ./.github/actions/setup\n" * count
            walk = partial(_walk_uses, text, compose_source(text).root, "ok.yml")
            samples.append(self._with_rescan((walk, ([], count)), text))
        with self.assertRaisesRegex(AssertionError, "call ratio"):
            self._assert_call_growth(*samples, limit=6)

    def test_quadratic_step_walk_with_string_scans_is_rejected(self) -> None:
        """Reject a full count or unsuccessful find on the workflow text per local step."""
        def sample(count: int, method: str) -> _Sample:
            """Build a planted walk and its expected result for one step count and str method."""
            text = "- uses: ./.github/actions/setup\n" * count
            root = compose_source(text).root
            scan = getattr(text, method)

            def walk():
                """Run the str method once per step before returning the workflow walk's result."""
                for _ in range(count):
                    scan("x")
                return _walk_uses(text, root, "ok.yml")

            return walk, ([], count)

        for method in ("count", "find"):
            with self.subTest(method=method), self.assertRaisesRegex(AssertionError, "call ratio"):
                self._assert_call_growth(sample(512, method), sample(2048, method), limit=6)

    def test_quadratic_step_walk_with_regex_search_is_rejected(self) -> None:
        """Reject a full compiled-pattern search on the workflow text per local step."""
        def sample(count: int) -> _Sample:
            """Build a planted walk that searches the full workflow text once per step."""
            text = "- uses: ./.github/actions/setup\n" * count
            root = compose_source(text).root

            def walk():
                """Run PINNED.search on the full workflow text once per step before walking uses."""
                for _ in range(count):
                    PINNED.search(text)
                return _walk_uses(text, root, "ok.yml")

            return walk, ([], count)

        with self.assertRaisesRegex(AssertionError, "call ratio"):
            self._assert_call_growth(sample(512), sample(2048), limit=6)

    def test_quadratic_parse_is_rejected(self) -> None:
        """Repeated rescans breach the plain scalar parse's call limit at eight times the input."""
        samples = []
        for count in (16, 128):
            text = "- name: x" + ",!<" * count
            samples.append(self._with_rescan(self._parse_sample((text,), 0), text))
        with self.assertRaisesRegex(AssertionError, "call ratio"):
            self._assert_call_growth(*samples, limit=16, strict=True)

    def _paired_thread_cpu_ratio(self, small: _Sample, large: _Sample) -> float:
        """Return the median over CPU_ROUNDS rounds of the large input's thread CPU time over the small one's.

        Each round times both inputs back to back, so a change of processor speed falls on both, and the median drops
        the rounds it splits. A minimum per input does not: it can pair a fast small run with a slow large one.
        Results are checked after the clock stops. Thread CPU time stays for backtracking inside one match, because
        _call_count weights a regex call by subject length and cannot see it.
        A clock too coarse to time the small input (Windows can count in ticks of about 15 ms) skips the test.
        """
        ratios = []
        for _ in range(CPU_ROUNDS):
            readings = []
            for operation, expected in (small, large):
                results = []
                start = time.thread_time()
                for _ in range(CPU_CALLS):
                    results.append(operation())
                readings.append(time.thread_time() - start)
                self.assertEqual(results, [expected] * CPU_CALLS)
            if readings[0] <= 0:
                self.skipTest("the thread CPU clock is too coarse to time the small input")
            ratios.append(readings[1] / readings[0])
        return statistics.median(ratios)

    def _assert_digit_run_growth(self, small: _Sample, large: _Sample) -> None:
        """Fail when quadrupling the digit run costs more than six times the thread CPU time."""
        ratio = self._paired_thread_cpu_ratio(small, large)
        self.assertLessEqual(ratio, 6, f"4x digit-run CPU ratio {ratio:.2f}")

    def test_paired_thread_cpu_ratio(self) -> None:
        """Check the batch per reading, the order of the inputs, the check after each stop and the median."""
        trace = mock.Mock()
        # Readings per round: 1 and 4, 2 and 40 (a slow large run), 3 and 15.
        # Median of the ratios 5, ratio of the medians 7.5.
        trace.clock.side_effect = (0, 1, 10, 14, 20, 22, 30, 70, 80, 83, 90, 105)
        trace.small.return_value = "small result"
        trace.large.return_value = "large result"
        with (
            mock.patch(f"{__name__}.CPU_ROUNDS", 3),
            mock.patch(f"{__name__}.CPU_CALLS", 2),
            mock.patch.object(time, "thread_time", trace.clock),
            mock.patch.object(self, "assertEqual", trace.check),
        ):
            ratio = self._paired_thread_cpu_ratio((trace.small, "small result"), (trace.large, "large result"))
        self.assertEqual(ratio, 5)
        self.assertEqual(trace.mock_calls, [
            mock.call.clock(), mock.call.small(), mock.call.small(), mock.call.clock(),
            mock.call.check(["small result"] * 2, ["small result"] * 2),
            mock.call.clock(), mock.call.large(), mock.call.large(), mock.call.clock(),
            mock.call.check(["large result"] * 2, ["large result"] * 2),
        ] * 3)

    def test_paired_thread_cpu_ratio_checks_results(self) -> None:
        """A wrong result of either input fails, whatever the times are."""
        good, bad = (lambda: "right", "right"), (lambda: "wrong", "right")
        for small, large in ((bad, good), (good, bad)):
            with self.subTest(small=small[0](), large=large[0]()), self.assertRaisesRegex(AssertionError, "wrong"):
                self._paired_thread_cpu_ratio(small, large)

    def test_paired_thread_cpu_ratio_skips_on_a_coarse_clock(self) -> None:
        """A small reading of zero skips with the reason, but a wrong result still fails first."""
        with mock.patch.object(time, "thread_time", return_value=1.0):
            with self.assertRaisesRegex(unittest.SkipTest, "too coarse"):
                self._assert_digit_run_growth((lambda: "right", "right"), (lambda: "right", "right"))
            # Catches both, because a skip raised too early would only mark this test as skipped.
            with self.assertRaises((AssertionError, unittest.SkipTest)) as raised:
                self._assert_digit_run_growth((lambda: "right", "right"), (lambda: "wrong", "right"))
        self.assertIsInstance(raised.exception, AssertionError)

    def test_version_comment_digit_run_growth(self) -> None:
        """Quadrupling an invalid version comment's digit run stays below the linear growth threshold."""
        ref = f"actions/checkout@{PIN}"
        samples = []
        for length in (4_000, 16_000):
            comment = "  # v" + "1" * length + " "
            samples.append((partial(ref_fault, ref, comment), f"{ref} carries no version comment"))
        self._assert_digit_run_growth(*samples)

    def test_quadratic_digit_run_is_rejected(self) -> None:
        """A version pattern that backtracks quadratically inside one match breaches the same limit."""
        planted = re.compile(r"\s+#\s+v\d+\d+x")
        # A quarter of the real lengths: quadratic work shows the same ratio in a sixteenth of the time.
        samples = [(partial(planted.fullmatch, "  # v" + "1" * length + " "), None) for length in (1_000, 4_000)]
        with self.assertRaisesRegex(AssertionError, "digit-run CPU ratio"):
            self._assert_digit_run_growth(*samples)

    def test_distinct_step_walk_growth(self) -> None:
        """Quadrupling composed local steps increases the walk's weighted call count at most sixfold."""
        samples = []
        for count in (512, 2048):
            text = "- uses: ./.github/actions/setup\n" * count
            root = compose_source(text).root
            samples.append((partial(_walk_uses, text, root, "ok.yml"), ([], count)))
        self._assert_call_growth(*samples, limit=6)

    def test_remote_step_walk_growth(self) -> None:
        """Bound weighted calls in the uncached walk, including each remote step's version check."""
        samples = []
        for count in (512, 2048):
            text = f"- uses: actions/checkout@{PIN}  # v7.0.1\n" * count
            root = compose_source(text).root
            samples.append((partial(_walk_uses, text, root, "ok.yml"), ([], count)))
        self._assert_call_growth(*samples, limit=6)

    def _rejected_step_walk_sample(
        self, count: int, checked: dict[yaml.MappingNode, tuple[list[tuple[yaml.Mark, str]], int]],
    ) -> _Sample:
        """Prepare rejected walks and cache the pin faults for the composed steps."""
        text = "- uses: actions/checkout@v7\n" * count
        root = compose_source(text).root
        expected = [f"bad.yml:{line}: actions/checkout@v7 is not pinned to a full commit id"
                    for line in range(1, count + 1)]
        checked.update({step: _mapping_faults(text, step) for step in root.value})
        return lambda: [_walk_uses(text, root, "bad.yml") for _ in range(4)], [(expected, count)] * 4

    def test_rejected_step_walk_growth(self) -> None:
        """Bound weighted calls across four walks with a cached pin fault for every step."""
        checked: dict[yaml.MappingNode, tuple[list[tuple[yaml.Mark, str]], int]] = {}
        small = self._rejected_step_walk_sample(512, checked)
        large = self._rejected_step_walk_sample(2048, checked)

        def cached_faults(_text, step):
            """Return the pin faults already computed for this mapping."""
            return checked[step]

        with mock.patch(f"{__name__}._mapping_faults", new=cached_faults):
            self._assert_call_growth(small, large, limit=6)

    def _escaped_scalar_sample(self, scale: int) -> _Sample:
        """Prepare the original and continued escaped values at the requested scale."""
        pinned = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
        value = '      - "' + (r'\"' * (10_000 * scale)) + '"'
        continued = '      - "' + (r'\": 1 ' * (3_400 * scale)) + "\\"
        self.assertGreaterEqual(len(value), 20_000 * scale)
        self.assertGreaterEqual(len(continued), 20_000 * scale)
        return self._parse_sample((value + "\n" + pinned, continued + '\n        tail"\n' + pinned), 1)

    def test_escaped_scalar_parse_growth(self) -> None:
        """Parsing eight times the escaped scalar input takes fewer than 22.5 times the weighted calls."""
        self._assert_call_growth(self._escaped_scalar_sample(1), self._escaped_scalar_sample(8), 22.5, strict=True)

    def test_quoted_property_prefix_parse_growth(self) -> None:
        """Doubling the quoted property-like input takes at most three times the weighted calls to parse."""
        n = 32_768  # Fix the former calibration's observed size so host load cannot change the inputs.
        text = "    env: {MSG: '" + ",&a" * (2 * n) + " end'}"
        larger = "    env: {MSG: '" + ",&a" * (4 * n) + " end'}"
        self._assert_call_growth(self._parse_sample((text,), 0), self._parse_sample((larger,), 0), 3)

    def test_plain_property_prefix_parse_growth(self) -> None:
        """Parsing eight times the plain property-like input takes fewer than 16 times the weighted calls."""
        n = 16_384
        small = self._parse_sample(("- name: x" + ",!<" * n,), 0)
        large = self._parse_sample(("- name: x" + ",!<" * (8 * n),), 0)
        self._assert_call_growth(small, large, 16, strict=True)


if __name__ == "__main__":
    unittest.main()

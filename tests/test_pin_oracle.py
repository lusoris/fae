# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Differential PyYAML oracle tests for the workflow action pin reader.

Soundness property: on any workflow text in the generated corpus, whenever
`test_workflow_pins.pin_faults` reports no faults, `oracle_faults` (backed by
`yaml.safe_load_all`) is empty too, so no parsed YAML mapping `uses` key holds an
unpinned or out-of-folder reference. Completeness over ordinary workflows: on
`must_accept()`, where `uses:` text appears only inside block scalars, quoted
strings, one-line flow lists of strings, or comments, and values may use
backslash-continued double-quoted scalars, both readers accept.

This differential check guards two recurring review findings:
- `missing-or-weak-test`: escaped `"uses"` keys (such as `"\\u0075ses"`) behind
  YAML node properties (tags, anchors, or tag plus anchor) slipping past
  hand-picked regex tests;
- `wrong-assumption-or-unverified-claim`: `uses:` text inside block scalars
  (including tagged, anchored, or explicit-indent `|2` scalars), quoted values,
  flow lists of strings, and comments being falsely refused because regex
  assumptions were not checked against a real YAML parser.
"""

from __future__ import annotations

import itertools
import re
import sys
import unittest
from collections.abc import Callable, Iterable
from importlib import metadata
from unittest import mock

try:
    import test_workflow_pins
except ModuleNotFoundError:  # pragma: no cover
    from tests import test_workflow_pins  # type: ignore[no-redef]
PIN = test_workflow_pins.PIN
pin_faults = test_workflow_pins.pin_faults

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

Reader = Callable[[str, str], tuple[list[str], int]]

REQUIREMENTS_TEST = test_workflow_pins.ROOT / "requirements-test.txt"
MISSING_YAML = (
    "PyYAML is required to run the workflow pin oracle tests; install it in an active virtual environment with "
    "`python3 -m pip install --require-hashes -r requirements-test.txt` or from a distribution package"
)
MAX_NODES = 10_000
MAX_TEXTS = 50_000
MAX_REQ_LINES = 1_000
MARKDOWN_IT_PACKAGE = "markdown-it-py"
MARKDOWN_IT_DEPENDENCIES = frozenset({"mdurl"})
REQUIRED_TEST_PACKAGES = {"pyyaml", MARKDOWN_IT_PACKAGE} | MARKDOWN_IT_DEPENDENCIES
UNCONDITIONAL_DEPENDENCY = re.compile(r"(?P<name>[a-z0-9-]+)~=[0-9]+(?:\.[0-9]+)+")
MARKDOWN_IT_VERSION_FINDING = (
    "markdown-it-py installed version {installed!r} differs from pinned version {pinned!r}; "
    "install with `python3 -m pip install --require-hashes -r requirements-test.txt`"
)
MDURL_TEST_PIN = f"mdurl==0.1.2 --hash=sha256:{'0' * 64}\n"
EXACT_REQUIREMENT = re.compile(
    r"(?P<name>[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?)==(?P<version>"
    r"v?(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*"
    r"(?:[._-]?(?:alpha|beta|preview|pre|rc|a|b|c)[._-]?[0-9]*)?"
    r"(?:-[0-9]+|[._-]?(?:post|rev|r)[._-]?[0-9]*)?"
    r"(?:[._-]?dev[._-]?[0-9]*)?(?:\+[a-z0-9]+(?:[._-][a-z0-9]+)*)?)",
    re.ASCII | re.IGNORECASE,
)
SHA256_HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")
PINNED_STEP = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
ANCHOR_STEP = f"      - name: &uk uses\n        uses: actions/checkout@{PIN}  # v7.0.1\n"

SIMPLE_KEYS = (
    "uses",
    "'uses'",
    '"uses"',
    r'"\u0075ses"',
    r'"\x75ses"',
    r'"\U00000075ses"',
    r'"use\x73"',
    "'u''ses'",
    "'us''es'",
    "!!str uses",
    "!<tag:yaml.org,2002:str> uses",
    r'!!str "\u0075ses"',
    r'!<tag:yaml.org,2002:str> "\x75ses"',
    "&k uses",
    r'&k "\u0075ses"',
    "!!str &k uses",
    "&k !!str uses",
    r'!!str &k "\u0075ses"',
    r'&k !!str "\u0075ses"',
    r'!<tag:yaml.org,2002:str> &k "\U00000075ses"',
    r'&k !<tag:yaml.org,2002:str> "use\x73"',
    "*uk",
)

COMPLEX_KEYS = (
    "? uses",
    "? 'uses'",
    r'? "\u0075ses"',
    "? !!str uses",
    "? &k uses",
    "? *uk",
    "? |-\n          uses",
    "&s ? uses",
    "!!str ? uses",
    "!<tag:yaml.org,2002:str> ? uses",
    "!!str &s ? uses",
    "&s !!str ? uses",
    "!!map ? |-\n          uses",
)

POSITIONS = (
    "list_item",
    "continuation",
    "flow_map",
    "flow_list_map",
    "flow_list_pair",
    "step_anchor",
    "step_tag",
)

VALUES = (
    "actions/checkout@v7",
    '"actions/checkout@v7"',
    "'actions/checkout@v7'",
    "!!str actions/checkout@v7",
    "&v actions/checkout@v7",
    "|-\n          actions/checkout@v7",
    ">-\n          actions/checkout@v7",
    "\n          actions/checkout@v7",
)


def _visit_node(node: object, found: list[object]) -> list[object] | None:
    """Check collection size against `MAX_NODES`, record direct `"uses"` entries, and return child nodes."""
    if isinstance(node, dict):
        if len(node) > MAX_NODES:
            raise ValueError(f"YAML collection exceeds {MAX_NODES} items")
        for key, value in node.items():
            if isinstance(key, str) and key == "uses":
                found.append(value)
        return list(node.values())
    if isinstance(node, list):
        if len(node) > MAX_NODES:
            raise ValueError(f"YAML collection exceeds {MAX_NODES} items")
        return node
    return None


def yaml_uses(text: str) -> list[object] | None:
    """Parse every document of `text` with `yaml.safe_load_all` and iteratively collect every mapping `"uses"` value.

    Returns `None` on `yaml.YAMLError`. Raises `ValueError` if a collection or total pushed nodes exceed `MAX_NODES`."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    try:
        documents = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return None
    pushed = len(documents)
    if pushed > MAX_NODES:
        raise ValueError(f"YAML node count exceeds {MAX_NODES}")
    found: list[object] = []
    stack: list[object] = list(reversed(documents))
    for _ in range(MAX_NODES):
        if not stack:
            return found
        children = _visit_node(stack.pop(), found)
        if children is None:
            continue
        pushed += len(children)
        if pushed > MAX_NODES:
            raise ValueError(f"YAML node count exceeds {MAX_NODES}")
        stack.extend(reversed(children))
    if stack:  # pragma: no cover
        raise ValueError(f"YAML node count exceeds {MAX_NODES}")
    return found


def oracle_faults(text: str) -> list[str]:
    """Return `[]` when YAML refuses `text`, else one fault per unpinned or invalid `uses` value."""
    values = yaml_uses(text)
    if values is None:
        return []
    faults: list[str] = []
    for value in values:
        if isinstance(value, str) and (
            test_workflow_pins.PINNED.fullmatch(value) or test_workflow_pins.LOCAL.fullmatch(value)
        ):
            continue
        faults.append(f"unpinned YAML uses value: {value!r}")
    return faults


def disagreements(texts: Iterable[str], read: Reader = pin_faults) -> list[str]:
    """Return every text accepted by `read` for which `oracle_faults` is non-empty."""
    active = test_workflow_pins.pin_faults if read is pin_faults else read
    found: list[str] = []
    for index, text in enumerate(texts):
        if index >= MAX_TEXTS:
            raise ValueError(f"corpus exceeds {MAX_TEXTS} texts")
        reader_faults, _ = active(text, f"case-{index}.yml")
        if not reader_faults and oracle_faults(text):
            found.append(text)
    return found


def _requirement_entries(lines: list[str]) -> tuple[list[list[str]], list[str]]:
    """Group `lines` into tokenized requirement entries, refusing comments or blanks inside continuations."""
    entries: list[list[str]] = []
    faults: list[str] = []
    parts: list[str] = []
    for number, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if not parts and not stripped:
            continue
        if not parts and stripped.startswith("#"):
            if raw.rstrip().endswith("\\"):
                faults.append(f"line {number}: comment ends with continuation backslash")
            continue
        continued = raw.endswith("\\")
        body = raw[:-1] if continued else raw
        if not body.strip() or "#" in raw or "\\" in body:
            faults.append(f"line {number}: invalid continuation, comment, or backslash in requirement")
            parts = []
            continue
        parts.append(body)
        if not continued:
            entries.append("".join(parts).split())
            parts = []
    if parts:
        faults.append("dangling continuation backslash at end of text")
    return entries, faults


def read_requirements(text: str) -> tuple[dict[str, str], list[str]]:
    """Read exact versions and check hashes, normalized names and required packages."""
    lines = text.splitlines()
    if len(lines) > MAX_REQ_LINES:
        return {}, [f"requirements text exceeds {MAX_REQ_LINES} lines"]
    entries, faults = _requirement_entries(lines)
    versions = {}
    # The line cap bounds entries. The hash cap bounds each option check.
    for spec, *hashes in entries:
        hit = EXACT_REQUIREMENT.fullmatch(spec)
        if hit is None:
            faults.append(f"expected exact name==<version> pin, got {spec!r}")
        else:
            name = "-".join(re.split(r"[-_.]+", hit["name"].lower()))
            if name in versions:
                faults.append(f"duplicate requirement name: {name}")
            versions[name] = hit["version"]
        if len(hashes) > MAX_REQ_LINES:
            faults.append(f"hash options exceed {MAX_REQ_LINES}")
            continue
        if not hashes:
            faults.append(f"{spec} carries no --hash=sha256:<64 hex>")
        faults.extend(f"invalid hash option: {item!r}" for item in hashes if not SHA256_HASH.fullmatch(item))
    # There are three required test packages.
    faults.extend(f"missing required package: {name}" for name in sorted(REQUIRED_TEST_PACKAGES - versions.keys()))
    return versions, faults


def requirement_faults(text: str) -> list[str]:
    """Return all faults from the exact-hash requirements reader."""
    return read_requirements(text)[1]


def markdown_it_version_faults(text: str) -> list[str]:
    """Compare the installed version with the lockfile's exact markdown-it-py pin."""
    versions, faults = read_requirements(text)
    if faults:
        return faults
    pinned = versions[MARKDOWN_IT_PACKAGE]
    try:
        installed = metadata.version(MARKDOWN_IT_PACKAGE)
    except metadata.PackageNotFoundError:
        installed = "not installed"
    if installed != pinned:
        return [MARKDOWN_IT_VERSION_FINDING.format(installed=installed, pinned=pinned)]
    return []


def _wrap_workflow(step_block: str, first_step: str = ANCHOR_STEP) -> str:
    """Wrap `step_block` inside a minimal valid workflow between two pinned steps."""
    body = step_block if step_block.endswith("\n") else step_block + "\n"
    return (
        "on: push\n"
        "jobs:\n"
        "  check:\n"
        "    runs-on: ubuntu-26.04\n"
        "    steps:\n"
        f"{first_step}"
        f"{body}"
        f"{PINNED_STEP}"
    )


def _format_position(key: str, value: str, is_complex: bool, pos: str) -> str:
    """Render one `(key, value)` pair in the requested workflow step position."""
    pair = f"{key}\n        : {value}" if is_complex else f"{key}: {value}"
    flow = f"{key} : {value}" if is_complex else f"{key}: {value}"
    templates = {
        "list_item": f"      - {pair}",
        "continuation": f"      - name: case\n        {pair}",
        "flow_map": f"      - {{{flow}}}",
        "flow_list_map": f"      - [{{{flow}}}]",
        "flow_list_pair": f"      - [{flow}]",
        "step_anchor": f"      - &step\n        {pair}",
        "step_tag": f"      - !!map\n        {pair}",
    }
    return templates[pos]


def _hand_written_cases() -> list[str]:
    """Return hand-written edge cases for merge keys, step aliases, multi-doc, tabs, CR/CRLF, and multiline flow."""
    unpinned_doc = _wrap_workflow("      - uses: actions/checkout@v7")
    pinned_doc = _wrap_workflow(f"      - uses: actions/checkout@{PIN}  # v7.0.1")
    escaped_doc = _wrap_workflow(r'      - "\u0075ses": actions/checkout@v7')
    raw_steps = (
        "      - &s\n        uses: actions/checkout@v7\n      - <<: *s",
        '      - &s\n        "\\u0075ses": actions/checkout@v7\n      - <<: [*s]',
        f"      - &s\n        uses: actions/checkout@{PIN}  # v7.0.1\n      - <<: *s\n        name: merged",
        "      - &s\n        uses: actions/checkout@v7\n      - *s",
        "      - &s {uses: actions/checkout@v7}\n      - *s",
        f"      - &s\n        uses: actions/checkout@{PIN}  # v7.0.1\n      - *s",
        "      -\tuses: actions/checkout@v7",
        "      - \tuses: actions/checkout@v7",
        "      - uses:\tactions/checkout@v7",
        "      - uses: \tactions/checkout@v7",
        '      -\t"\\u0075ses": actions/checkout@v7',
        '      - "\\u0075ses":\tactions/checkout@v7',
        "      - {\n          uses: actions/checkout@v7\n        }",
        '      - {\n          "\\u0075ses": actions/checkout@v7\n        }',
        "      - {\n          ? uses\n          : actions/checkout@v7\n        }",
        '      - {\n          ?"\\u0075ses": actions/checkout@v7\n        }',
        '      - {?"\\u0075ses": actions/checkout@v7}',
        "      - {?*uk: actions/checkout@v7}",
        "      - - ? uses\n          : actions/checkout@v7",
        '      - "us\\\n        es": actions/checkout@v7',
        '      - name: x\n        "us\\\n        es": actions/checkout@v7',
        '      - {"us\\\n        es": actions/checkout@v7}',
    )
    cases = [_wrap_workflow(step) for step in raw_steps]
    cases.extend([
        f"---\n{pinned_doc}---\n{unpinned_doc}",
        f"---\n{unpinned_doc}---\n{pinned_doc}",
        f"---\n{pinned_doc}...\n",
        unpinned_doc.replace("\n", "\r\n"),
        unpinned_doc.replace("\n", "\r"),
        escaped_doc.replace("\n", "\r\n"),
        escaped_doc.replace("\n", "\r"),
        pinned_doc.replace("\n", "\r\n"),
        pinned_doc.replace("\n", "\r"),
    ])
    return cases


def corpus() -> list[str]:
    """Generate a deterministic workflow corpus of >= 1000 key, position, value, and syntax edge cases."""
    texts: list[str] = []
    for is_complex, keys in ((False, SIMPLE_KEYS), (True, COMPLEX_KEYS)):
        for key, pos, value in itertools.product(keys, POSITIONS, VALUES):
            texts.append(_wrap_workflow(_format_position(key, value, is_complex, pos)))
    texts.extend(_hand_written_cases())
    return texts


def _block_accept_steps() -> list[str]:
    """Generate valid block-scalar steps carrying `uses:` text inside their scalar bodies."""
    steps: list[str] = []
    indicators = ("|", ">-", "|2")
    props = ("", "!!str ", "!<tag:yaml.org,2002:str> ", "&b ", "!!str &b ")
    tails = ("", "  # block scalar", "  # uses: actions/checkout@v7")
    bodies = (
        "          uses: actions/checkout@v7\n",
        "          echo 'uses: actions/checkout@v7'\n\n          uses: actions/checkout@main\n",
        "          echo leading\n            uses: actions/checkout@v7\n",
    )
    for indicator in indicators:
        for prop in props:
            for tail in tails:
                for body in bodies:
                    steps.append(f"      - run: {prop}{indicator}{tail}\n{body}")
                if indicator == "|2":
                    steps.append(f"      - run: {prop}{indicator}{tail}\n"
                                 "            echo leading\n          uses: actions/checkout@v7\n")
    return steps


def _continued_value_workflows() -> list[str]:
    """Generate valid pinned workflows carrying backslash-continued double-quoted values in steps and matrices."""
    matrix_items = (
        '          - "ubuntu-\\\n            24.04"\n',
        '          - "ubuntu-\\\n            24.04" # lts\n',
        '          - "ubuntu-\\\n            24.\\\n            04"\n',
    )
    workflows = [
        (
            "on: push\n"
            "jobs:\n"
            "  a:\n"
            "    strategy:\n"
            "      matrix:\n"
            "        os:\n"
            f"{item}"
            "    runs-on: ubuntu-26.04\n"
            "    steps:\n"
            f"{PINNED_STEP}"
            f"{PINNED_STEP}"
        )
        for item in matrix_items
    ]
    workflows.append(
        "on: push\n"
        "jobs:\n"
        "  a:\n"
        "    strategy:\n"
        "      matrix:\n"
        '        os: ["ubuntu-\\\n          24.04", "ubuntu-26.04"]\n'
        "    runs-on: ubuntu-26.04\n"
        "    steps:\n"
        f"{PINNED_STEP}"
        f"{PINNED_STEP}"
    )
    return workflows


def must_accept() -> list[str]:
    """Generate ordinary pinned workflows where `uses:` text or continued scalars appear only in values or comments."""
    steps = _block_accept_steps()
    quoted_names = (
        "'uses: actions/checkout@v7'",
        "'step ''uses'': actions/checkout@v7'",
        "'runner ''uses:'' cache'",
        '"uses: actions/checkout@v7"',
        '"step \\"uses\\": actions/checkout@v7"',
        '"runner \\"uses:\\" cache"',
    )
    for quoted in quoted_names:
        steps.append(f"      - name: {quoted}\n        run: true\n")
        steps.append(f"      - name: {quoted}  # uses: actions/checkout@v7\n        run: true\n")
    flow_lists = (
        '["uses: actions/checkout@v7", \'uses: main\', plain]',
        '[\'step \'\'uses\'\': x\', "step \\"uses\\": y"]',
        "['uses: x']",
    )
    for flow_list in flow_lists:
        steps.append(f"      - with:\n          args: {flow_list}\n")
        steps.append(f"      - with:\n          args: {flow_list}  # uses: actions/checkout@v7\n")
    steps.extend((
        "      - run: true  # uses: actions/checkout@v7\n",
        '      - name: plain step  # "uses": actions/checkout@v7\n        run: true\n',
        "      # uses: actions/checkout@v7\n",
        '      # "\\u0075ses": actions/checkout@v7\n',
        "      # ? uses\n",
        '      - run:\n          "echo \\\n          hello"\n',
        '      - run:\n          "echo \\\n          \\": 1"\n',
    ))
    return [*(_wrap_workflow(step, first_step=PINNED_STEP) for step in steps), *_continued_value_workflows()]


def _missing_yaml_outcome(call: Callable[[], object]) -> str:
    """Return the AssertionError text `call` raises; a skip or a normal return is reported as its own text.

    A skip must not pass for a refusal: unittest counts a SkipTest raised inside a test as a skip, not a failure."""
    try:
        call()
    except unittest.SkipTest as exc:
        return f"skipped: {exc}"
    except AssertionError as exc:
        return str(exc)
    return "returned without an error"


class _UniteratedMapping(dict):  # type: ignore[type-arg]
    """Mapping stub that fails if `items` or `values` is called before a size check."""

    def items(self):  # type: ignore[override]
        """Fail if mapping entries are iterated before `len(node) > MAX_NODES` is checked."""
        raise AssertionError("mapping iterated before MAX_NODES check")

    def values(self):  # type: ignore[override]
        """Fail if mapping values are copied before `len(node) > MAX_NODES` is checked."""
        raise AssertionError("mapping values read before MAX_NODES check")


class PinOracleTest(unittest.TestCase):
    """Differential checks comparing the line-based workflow pin reader against PyYAML."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail with `AssertionError(MISSING_YAML)` rather than skipping when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def _assert_both_accept(self, text: str, name: str, expected_count: int | None = None) -> None:
        """Assert `pin_faults` and PyYAML both accept `text`, checking `uses` counts if `expected_count` is set."""
        reader_faults, reader_count = pin_faults(text, name)
        self.assertEqual(reader_faults, [])
        self.assertEqual(oracle_faults(text), [])
        parsed_uses = yaml_uses(text)
        self.assertIsNotNone(parsed_uses)
        if expected_count is not None:
            self.assertEqual(reader_count, expected_count)
            self.assertEqual(len(parsed_uses or []), expected_count)

    def _compile_property_mutant(self, current: re.Pattern[str], replacement: str) -> re.Pattern[str]:
        """Replace the `(?:[!&]\\S*\\s+)*` property group in `current` and assert it changed."""
        mutant = re.compile(current.pattern.replace(r"(?:[!&]\S*\s+)*", replacement, 1))
        self.assertNotEqual(mutant.pattern, current.pattern)
        return mutant

    def test_repository_workflows_and_actions_match_oracle(self) -> None:
        """Every repository workflow and local action is accepted by both `pin_faults` and the PyYAML oracle."""
        files = [*test_workflow_pins.workflow_files(), *test_workflow_pins.action_files()]
        self.assertTrue(files, "no workflow files found")
        for path in files:
            rel = path.relative_to(test_workflow_pins.ROOT).as_posix()
            with self.subTest(file=rel):
                self._assert_both_accept(path.read_text(encoding="utf-8"), rel)

    def test_step_alias_reuse_workflow_passes_without_expected_count(self) -> None:
        """A pinned step anchored as `&s` and reused via `*s` or `<<: *s` passes `_assert_both_accept`."""
        steps = (
            f"      - &s\n        uses: actions/checkout@{PIN}  # v7.0.1\n      - *s\n",
            f"      - &s\n        uses: actions/checkout@{PIN}  # v7.0.1\n      - <<: *s\n        name: merged\n",
        )
        for step in steps:
            with self.subTest(step=step):
                self._assert_both_accept(_wrap_workflow(step, first_step=""), "alias-reuse.yml")

    def test_unhashable_complex_mapping_keys_refused_by_yaml_and_reader(self) -> None:
        """Flow and block `?` keys holding mappings return `None` from `yaml_uses` and faults from `pin_faults`."""
        steps = (
            "      - ? {uses: actions/checkout@v7}\n        : true",
            "      - ?\n          uses: actions/checkout@v7\n        : true",
            f"      - ?\n          uses: actions/checkout@{PIN}  # v7.0.1\n        : true",
        )
        for step in steps:
            with self.subTest(step=step):
                text = _wrap_workflow(step)
                self.assertIsNone(yaml_uses(text))
                faults, _ = pin_faults(text, "complex-map-key.yml")
                self.assertTrue(faults)
                self.assertTrue(any("unsupported uses form" in fault for fault in faults))

    def test_continued_double_quoted_key_refused_by_yaml(self) -> None:
        """Simple double-quoted keys split across lines return `None` from `yaml_uses` and faults from `pin_faults`."""
        steps = (
            '      - "us\\\n        es": actions/checkout@v7',
            '      - name: x\n        "us\\\n        es": actions/checkout@v7',
            '      - {"us\\\n        es": actions/checkout@v7}',
        )
        for step in steps:
            with self.subTest(step=step):
                text = _wrap_workflow(step)
                self.assertIsNone(yaml_uses(text))
                faults, _ = pin_faults(text, "continued-key.yml")
                self.assertTrue(faults)
                self.assertTrue(any("unsupported uses form" in fault for fault in faults))

    def test_corpus_has_no_disagreement_and_is_non_vacuous(self) -> None:
        """The generated corpus has zero disagreements and meets accepted, refused, and unpinned floors."""
        texts = corpus()
        self.assertGreaterEqual(len(texts), 1000)
        accepted = refused = yaml_unpinned = 0
        for index, text in enumerate(texts):
            faults, _ = pin_faults(text, f"corpus-{index}.yml")
            if faults:
                refused += 1
            else:
                accepted += 1
            if oracle_faults(text):
                yaml_unpinned += 1
        self.assertEqual(disagreements(texts), [])
        self.assertGreaterEqual(accepted, 100)
        self.assertGreaterEqual(refused, 500)
        self.assertGreaterEqual(yaml_unpinned, 300)

    def test_must_accept_workflows_pass_both_readers(self) -> None:
        """Ordinary pinned workflows holding `uses:` or continued scalars only in values or comments pass both."""
        texts = must_accept()
        self.assertTrue(texts)
        for index, text in enumerate(texts):
            with self.subTest(index=index):
                self._assert_both_accept(text, f"accept-{index}.yml", expected_count=2)

    def test_planted_reader_a_catches_tag_plus_anchor_escaped_key(self) -> None:
        """With `ESCAPED_KEY` capped at one property, the oracle catches tag+anchor escaped-key disagreements."""
        mutant = self._compile_property_mutant(test_workflow_pins.ESCAPED_KEY, r"(?:[!&]\S*\s+)?")
        both_props = re.compile(r'(?:!\S+\s+&\S+|&\S+\s+!\S+)\s+"[^"\n]*\\')
        with mock.patch.object(test_workflow_pins, "ESCAPED_KEY", mutant):
            missed = disagreements(corpus())
        self.assertTrue(missed)
        self.assertTrue(any(both_props.search(text) for text in missed))

    def test_planted_reader_b_catches_tagged_or_anchored_block_scalar_refusal(self) -> None:
        """With `BLOCK` stripped of its property group, `must_accept` catches false block-scalar refusals."""
        mutant = self._compile_property_mutant(test_workflow_pins.BLOCK, "")
        with mock.patch.object(test_workflow_pins, "BLOCK", mutant):
            refused = [
                text for index, text in enumerate(must_accept())
                if test_workflow_pins.pin_faults(text, f"b-{index}.yml")[0]
            ]
        self.assertTrue(refused)
        self.assertTrue(any("run: !" in text or "run: &" in text for text in refused))

    def test_oracle_self_checks(self) -> None:
        """`yaml_uses`, `oracle_faults`, node bounds, and `MISSING_YAML` behave as specified."""
        self.assertEqual(yaml_uses("a: &s\n  uses: actions/checkout@v7\nb:\n  <<: *s\n"),
                         ["actions/checkout@v7", "actions/checkout@v7"])
        self.assertEqual(yaml_uses("k: &uk uses\nb:\n  *uk: actions/checkout@v7\n"), ["actions/checkout@v7"])
        self.assertEqual(yaml_uses('b:\n  "\\u0075ses": actions/checkout@v7\n'), ["actions/checkout@v7"])
        self.assertEqual(yaml_uses("b:\n  ? uses\n  : actions/checkout@v7\n"), ["actions/checkout@v7"])
        self.assertEqual(yaml_uses("uses: a/b@v1\n---\nuses: c/d@v2\n"), ["a/b@v1", "c/d@v2"])
        self.assertIsNone(yaml_uses(": :\n"))
        self.assertEqual(oracle_faults(f"uses: actions/checkout@{PIN}\n"), [])
        self.assertEqual(oracle_faults("uses: ./.github/actions/setup\n"), [])
        self.assertEqual(oracle_faults(": :\n"), [])
        self.assertTrue(oracle_faults("uses: actions/checkout@v7\n"))
        self.assertTrue(oracle_faults(f"uses: |\n  actions/checkout@{PIN}\n"))
        with self.assertRaisesRegex(ValueError, rf"^YAML node count exceeds {MAX_NODES}$"):
            yaml_uses("a: &a [*a, *a]\n")
        oversized = _UniteratedMapping(((1, 1), (2, 2), (3, 3), (4, 4)))
        with mock.patch.object(sys.modules[__name__], "MAX_NODES", 3):
            with self.assertRaisesRegex(ValueError, r"^YAML collection exceeds 3 items$"):
                yaml_uses("items: [1, 2, 3, 4]\n")
            with self.assertRaisesRegex(ValueError, r"^YAML collection exceeds 3 items$"):
                yaml_uses("a: 1\nb: 2\nc: 3\nd: 4\n")
            with self.assertRaisesRegex(ValueError, r"^YAML node count exceeds 3$"):
                yaml_uses("1\n---\n2\n---\n3\n---\n4\n")
            with mock.patch.object(yaml, "safe_load_all", return_value=[oversized]):
                with self.assertRaisesRegex(ValueError, r"^YAML collection exceeds 3 items$"):
                    yaml_uses("ignored: true\n")
        with mock.patch.object(sys.modules[__name__], "MAX_NODES", 4):
            with self.assertRaisesRegex(ValueError, r"^YAML node count exceeds 4$"):
                yaml_uses("- [1]\n- [1, 2, 3, 4, 5]\n- []\n")
        with mock.patch.object(sys.modules[__name__], "yaml", None):
            self.assertEqual(_missing_yaml_outcome(PinOracleTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(lambda: yaml_uses("on: push\n")), MISSING_YAML)

    def test_requirements_test_pins_packages_with_sha256_hashes(self) -> None:
        """The published lockfile and exact pins with an additional package pass."""
        self.assertEqual(requirement_faults(REQUIREMENTS_TEST.read_text(encoding="utf-8")), [])
        digest = "a" * 64
        text = MDURL_TEST_PIN + f"pyyaml==6.0.4 --hash=sha256:{digest}\nmarkdown-it-py==4.3.0 --hash=sha256:{digest}\n"
        self.assertEqual(requirement_faults(text), [])
        self.assertEqual(requirement_faults(text + f"third-party==1!2.0rc1.post2.dev3+build --hash=sha256:{digest}\n"), [])

    def test_requirements_require_hashed_markdown_it_dependency(self) -> None:
        """A missing or unhashed mdurl pin fails even when both direct packages are pinned."""
        option = f"--hash=sha256:{'a' * 64}"
        direct = f"pyyaml==6.0.4 {option}\nmarkdown-it-py==4.3.0 {option}\n"
        self.assertEqual(requirement_faults(direct), ["missing required package: mdurl"])
        self.assertEqual(requirement_faults(direct + "mdurl==0.1.2\n"),
                         ["mdurl==0.1.2 carries no --hash=sha256:<64 hex>"])
        self.assertEqual(requirement_faults(direct + MDURL_TEST_PIN), [])

    def test_markdown_it_dependency_names_match_installed_metadata(self) -> None:
        """The required markdown-it-py dependencies are its unconditional metadata entries."""
        entries = metadata.requires(MARKDOWN_IT_PACKAGE)
        self.assertIsNotNone(entries)
        self.assertLessEqual(len(entries), MAX_REQ_LINES)
        names = set()
        # The assertion caps the metadata walk at MAX_REQ_LINES entries.
        for entry in entries:
            if ";" in entry:
                continue
            hit = UNCONDITIONAL_DEPENDENCY.fullmatch(entry)
            self.assertIsNotNone(hit, f"unexpected unconditional markdown-it-py dependency: {entry!r}")
            names.add(hit["name"])
        self.assertEqual(names, MARKDOWN_IT_DEPENDENCIES)

    def test_installed_markdown_it_matches_the_published_pin(self) -> None:
        """The installed markdown-it-py must have the exact version in the published lockfile."""
        self.assertEqual(markdown_it_version_faults(REQUIREMENTS_TEST.read_text(encoding="utf-8")), [])

    def test_markdown_it_version_mismatch_names_both_versions_and_install_command(self) -> None:
        """Report exact version mismatches, including a version that is a prefix of the pin."""
        option = f"--hash=sha256:{'a' * 64}"
        text = MDURL_TEST_PIN + f"pyyaml==6.0.4 {option}\nmarkdown-it-py==4.20 {option}\n"
        # One unrelated version and one strict prefix of the fixture pin.
        for installed in ("5.0", "4.2"):
            with self.subTest(installed=installed), mock.patch.object(metadata, "version", return_value=installed):
                self.assertEqual(markdown_it_version_faults(text), [
                    f"markdown-it-py installed version {installed!r} differs from pinned version '4.20'; "
                    "install with `python3 -m pip install --require-hashes -r requirements-test.txt`",
                ])

    def test_requirements_require_both_names_and_unique_normalized_names(self) -> None:
        """Both direct dependencies require pins alongside mdurl, with normalized distribution names."""
        digest = "a" * 64
        yaml_pin = f"pyyaml==6.0.4 --hash=sha256:{digest}\n"
        markdown_pin = f"markdown-it-py==4.3.0 --hash=sha256:{digest}\n"
        other_pin = f"requests==2.32.0 --hash=sha256:{digest}\n"
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + yaml_pin), ["missing required package: markdown-it-py"])
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + markdown_pin), ["missing required package: pyyaml"])
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + other_pin),
                         ["missing required package: markdown-it-py", "missing required package: pyyaml"])
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + yaml_pin + other_pin),
                         ["missing required package: markdown-it-py"])
        direct_spelling = markdown_pin.replace("markdown-it-py", "Markdown_It.Py")
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + yaml_pin + markdown_pin + other_pin), [])
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + yaml_pin + direct_spelling), [])
        self.assertEqual(requirement_faults(MDURL_TEST_PIN + yaml_pin + markdown_pin + direct_spelling),
                         ["duplicate requirement name: markdown-it-py"])

    def test_requirement_faults_refuses_unhashed_or_unpinned_inputs(self) -> None:
        """Every entry needs an exact version and at least one lower-case SHA-256 hash."""
        digest = "0" * 64
        option = f"--hash=sha256:{digest}"
        yaml_pin = MDURL_TEST_PIN + f"pyyaml==6.0.4 {option}\n"
        markdown_pin = MDURL_TEST_PIN + f"markdown-it-py==4.3.0 {option}\n"
        missing_yaml = "missing required package: pyyaml"
        missing_all = ["missing required package: markdown-it-py", "missing required package: mdurl", missing_yaml]
        self.assertEqual(requirement_faults(""), missing_all)
        self.assertEqual(requirement_faults("# comment only\n"), missing_all)
        self.assertEqual(requirement_faults(yaml_pin + "markdown-it-py==4.3.0\n"),
                         ["markdown-it-py==4.3.0 carries no --hash=sha256:<64 hex>"])
        self.assertEqual(requirement_faults(markdown_pin + "pyyaml==6.0.4\n"),
                         ["pyyaml==6.0.4 carries no --hash=sha256:<64 hex>"])
        self.assertEqual(requirement_faults(yaml_pin + f"markdown-it-py>=4.3.0 {option}\n"), [
            "expected exact name==<version> pin, got 'markdown-it-py>=4.3.0'",
            "missing required package: markdown-it-py",
        ])
        self.assertEqual(requirement_faults(markdown_pin + "pyyaml>=6\n"), [
            "expected exact name==<version> pin, got 'pyyaml>=6'",
            "pyyaml>=6 carries no --hash=sha256:<64 hex>", missing_yaml,
        ])
        # Four invalid PyYAML specifiers and five invalid hash options.
        for spec in ("pyyaml>=6", "pyyaml~=6.0", "pyyaml==6.*", "pyyaml===6.0.4"):
            with self.subTest(spec=spec):
                self.assertEqual(requirement_faults(markdown_pin + f"{spec} {option}\n"),
                                 [f"expected exact name==<version> pin, got {spec!r}", missing_yaml])
        for bad_hash in (f"sha256:{'0' * 63}", f"sha256:{'0' * 65}", f"sha256:{'A' * 64}",
                         f"sha256:{'0' * 63}g", f"sha512:{digest}"):
            with self.subTest(bad_hash=bad_hash):
                self.assertEqual(requirement_faults(markdown_pin + f"pyyaml==6.0.4 --hash={bad_hash}\n"),
                                 [f"invalid hash option: '--hash={bad_hash}'"])

    def test_requirements_reject_directives_and_invalid_continuations(self) -> None:
        """An index directive and broken continuations each yield their exact faults."""
        option = f"--hash=sha256:{'0' * 64}"
        yaml_pin = f"pyyaml==6.0.4 {option}\n"
        markdown_pin = MDURL_TEST_PIN + f"markdown-it-py==4.3.0 {option}\n"
        bad_continuation = "line 4: invalid continuation, comment, or backslash in requirement"
        missing_yaml = "missing required package: pyyaml"
        no_hash = "carries no --hash=sha256:<64 hex>"
        plants = (
            ("--index-url https://example.invalid/simple\n" + yaml_pin,
             ["expected exact name==<version> pin, got '--index-url'",
              "invalid hash option: 'https://example.invalid/simple'"]),
            ("# comment \\\n" + yaml_pin, ["line 3: comment ends with continuation backslash"]),
            (f"pyyaml==6.0.4 \\\n# comment\n    {option}\n",
             [bad_continuation, f"expected exact name==<version> pin, got {option!r}",
              f"{option} {no_hash}", missing_yaml]),
            (f"pyyaml==6.0.4 \\\n\n    {option}\n",
             [bad_continuation, f"expected exact name==<version> pin, got {option!r}",
              f"{option} {no_hash}", missing_yaml]),
            (f"pyyaml==6.0.4\\\n{option}\n",
             [f"expected exact name==<version> pin, got 'pyyaml==6.0.4{option}'",
              f"pyyaml==6.0.4{option} {no_hash}", missing_yaml]),
            (f"pyyaml==6.0.4 \\ \n    {option}\n",
             ["line 3: invalid continuation, comment, or backslash in requirement",
              f"expected exact name==<version> pin, got {option!r}", f"{option} {no_hash}", missing_yaml]),
            (f"pyyaml==6.0.4 {option} \\\n", ["dangling continuation backslash at end of text", missing_yaml]),
        )
        # Seven fixed malformed requirement fragments.
        for fragment, expected in plants:
            with self.subTest(fragment=fragment):
                self.assertEqual(requirement_faults(markdown_pin + fragment), expected)

    def test_requirement_line_and_hash_bounds(self) -> None:
        """Both scalar bounds accept exactly the limit and reject one more."""
        option = f"--hash=sha256:{'0' * 64}"
        markdown_pin = MDURL_TEST_PIN + f"markdown-it-py==4.3.0 {option}\n"
        at_bound = "# header\n" * (MAX_REQ_LINES - 3) + markdown_pin + f"pyyaml==6.0.4 {option}\n"
        self.assertEqual(requirement_faults(at_bound), [])
        self.assertEqual(requirement_faults("# extra\n" + at_bound),
                         [f"requirements text exceeds {MAX_REQ_LINES} lines"])
        many_hashes = " ".join([option] * MAX_REQ_LINES)
        self.assertEqual(requirement_faults(markdown_pin + f"pyyaml==6.0.4 {many_hashes}\n"), [])
        self.assertEqual(requirement_faults(markdown_pin + f"pyyaml==6.0.4 {many_hashes} {option}\n"),
                         [f"hash options exceed {MAX_REQ_LINES}"])

    def test_missing_yaml_names_requirements_test(self) -> None:
        """`MISSING_YAML` names `requirements-test.txt` and the hash-checked install command."""
        self.assertIn("requirements-test.txt", MISSING_YAML)
        self.assertIn("python3 -m pip install --require-hashes -r requirements-test.txt", MISSING_YAML)


if __name__ == "__main__":
    unittest.main()

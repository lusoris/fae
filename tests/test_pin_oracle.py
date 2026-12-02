# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Differential PyYAML oracle tests for the workflow action pin reader.

Soundness property: on any workflow text in the generated corpus, whenever
`test_workflow_pins.pin_faults` reports no faults, `oracle_faults` (backed by
`yaml.safe_load_all`) is empty too, so no parsed YAML mapping `uses` key holds an
unpinned or out-of-folder reference. Completeness over ordinary workflows: both
readers accept every workflow that `must_accept()` and
`_generated_value_workflows()` generate. The generators sample this domain:
- `uses:` text appears only in one-line quoted values (including one-line flow
  lists of strings), block scalars, or comments;
- generated continued double-quoted scalars carry no `uses:` text.

Separate boundary cases cover two backslash-continued values. The reader refuses
the line containing `say uses:` after an unread line. It accepts the line starting
with `#` that contains no quote, because that line cannot close the scalar.

This differential check guards two recurring review findings:
- `missing-or-weak-test`: escaped `"uses"` keys (such as `"\\u0075ses"` or
  `"\\u0075\\u0073es"`) behind YAML node properties (tags, anchors, or tag plus
  anchor) slipping past hand-picked regex tests;
- `wrong-assumption-or-unverified-claim`: `uses:` text inside block scalars
  (including tagged, anchored, or explicit-indent `|2` scalars), quoted values,
  flow lists of strings, and comments, or backslash-continued double-quoted
  values across positions and scalar styles (including `\\": `), being falsely
  refused because regex assumptions were not checked against a real YAML parser.
"""

from __future__ import annotations

import itertools
import re
import sys
import unittest
from collections.abc import Callable, Iterable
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
PINNED_PYYAML = re.compile(r"^pyyaml==[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?$")
SHA256_HASH = re.compile(r"^--hash=sha256:[0-9a-f]{64}$")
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
    r'"\u0075\u0073es"',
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
    r'!!str &k "\u0075\u0073es"',
    "*uk",
)

GENERATED_VALUE_COUNT = 126
OLD_ESCAPED_KEY = re.compile(r"""(?:^\s*(?:-\s+)*|[{,\[]\s*)(?:[!&]\S*\s+)*"[^"\n]*\\[^"\n]*"\s*:""")
VALUE_POSITIONS = (
    ("same_line", "      - name: {v}\n        run: true\n", "          "),
    ("next_line", "      - run:\n          {v}\n", "          "),
    ("with_value", "      - with:\n          args: {v}\n", "            "),
    ("seq_item", "      - with:\n          args:\n            - {v}\n", "              "),
    ("flow_item", "      - with:\n          args: [{v}, plain]\n", "            "),
    ("env_value", "      - env:\n          A: {v}\n        run: true\n", "            "),
)
VALUE_STYLES = ("plain", "sq", "dq", "dq_cont1", "dq_cont2", "dq_cont_comment", "dq_cont_first")
VALUE_PAYLOADS = (
    ("text", "echo hi"),
    ("colon", "a: b"),
    ("uses", "uses: actions/checkout@v7"),
    ("dq_colon", 'x": 1'),
)
PROBE_ESCAPED_QUOTE_COLON_SHAPES = tuple(
    f"{pos}/{style}/dq_colon"
    for pos in ("next_line", "seq_item", "flow_item")
    for style in ("dq_cont1", "dq_cont2", "dq_cont_comment")
)
CONTINUED_KEY_START_SHAPES = tuple(
    f"{pos}/{style}/{payload}"
    for pos in ("next_line", "seq_item", "flow_item")
    for style in ("dq_cont1", "dq_cont2", "dq_cont_comment", "dq_cont_first")
    for payload in ("text", "colon", "dq_colon")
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


def requirement_faults(text: str) -> list[str]:
    """Return faults if `text` does not pin `pyyaml==<version>` as its sole requirement with `sha256` hashes."""
    lines = text.splitlines()
    if len(lines) > MAX_REQ_LINES:
        return [f"requirements text exceeds {MAX_REQ_LINES} lines"]
    entries, faults = _requirement_entries(lines)
    if len(entries) != 1:
        faults.append(f"expected exactly 1 requirement, found {len(entries)}")
        return faults
    spec, *hashes = entries[0]
    if len(hashes) > MAX_REQ_LINES:
        return [*faults, f"hash options exceed {MAX_REQ_LINES}"]
    if not PINNED_PYYAML.fullmatch(spec):
        faults.append(f"expected exact pyyaml==<version> pin, got {spec!r}")
    if not hashes:
        faults.append(f"{spec} carries no --hash=sha256:<64 hex>")
    for item in hashes:
        if not SHA256_HASH.fullmatch(item):
            faults.append(f"invalid hash option: {item!r}")
    return faults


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


def _render_scalar_style(style: str, payload: str, indent: str) -> str:
    """Render `payload` in one of the 7 scalar styles using `indent` on continuation lines."""
    sq_text = payload.replace("'", "''")
    dq_text = payload.replace('"', '\\"')
    forms = {
        "plain": payload,
        "sq": f"'{sq_text}'",
        "dq": f'"{dq_text}"',
        "dq_cont1": f'"{dq_text} \\\n{indent}tail"',
        "dq_cont2": f'"{dq_text} \\\n{indent}mid \\\n{indent}tail"',
        "dq_cont_comment": f'"{dq_text} \\\n{indent}tail"  # note',
        "dq_cont_first": f'"head \\\n{indent}{dq_text}"',
    }
    return forms[style]


def _generated_value_workflows() -> list[tuple[str, str]]:
    """Generate `(shape, workflow)` pairs over 6 positions x 7 scalar styles x 4 payloads (126 workflows).

    Domain rules:
    - `uses:` text appears only in one-line quoted values (`sq` and `dq`);
    - continued double-quoted scalars carry no `uses:` text;

    When `dq_cont_comment` appears inside `flow_item`, `, plain]` moves to the next line so `# note` does not
    comment out the closing `]` of the flow sequence."""
    workflows: list[tuple[str, str]] = []
    for (pos_name, template, indent), style_name, (payload_name, payload) in itertools.product(
        VALUE_POSITIONS, VALUE_STYLES, VALUE_PAYLOADS
    ):
        if style_name == "plain" and payload_name != "text":
            continue
        if payload_name == "uses" and style_name not in ("sq", "dq"):
            continue
        rendered = _render_scalar_style(style_name, payload, indent)
        if pos_name == "flow_item" and style_name == "dq_cont_comment":
            step = template.replace("{v}, plain]", f"{rendered}\n{indent}, plain]")
        else:
            step = template.replace("{v}", rendered)
        shape = f"{pos_name}/{style_name}/{payload_name}"
        workflows.append((shape, _wrap_workflow(step, first_step=PINNED_STEP)))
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

    def test_generated_value_workflows_pass_both_readers(self) -> None:
        """All 126 generated position x style x payload workflows (including the 9 `\\": ` shapes) pass both readers."""
        cases = _generated_value_workflows()
        self.assertEqual(len(cases), GENERATED_VALUE_COUNT)
        self.assertEqual(len({shape for shape, _ in cases}), GENERATED_VALUE_COUNT)
        self.assertEqual(len({text for _, text in cases}), GENERATED_VALUE_COUNT)
        for shape, text in cases:
            with self.subTest(shape=shape):
                self._assert_both_accept(text, f"{shape}.yml", expected_count=2)

    def test_escaped_key_text_in_flow_values_passes_both_readers(self) -> None:
        """Quoted flow values may contain brackets and escaped-key text as literal data."""
        cases = (
            (r"""      - env: {MSG: '["a\"b": text]'}""", {"MSG": r'["a\"b": text]'}),
            (r'''      - env: {MSG: "[\"a\\\"b\": text]"}''', {"MSG": r'["a\"b": text]'}),
            (r"""      - env: {MSG: ['["a\"b": text]']}""", {"MSG": [r'["a\"b": text]']}),
            (r"""      - env: {MSG: 'it''s ["a\"b": text]'}""", {"MSG": r'''it's ["a\"b": text]'''}),
            (r"""      - env: {"MSG" :'["a\"b": text]'}""", {"MSG": r'["a\"b": text]'}),
        )
        for step, expected in cases:
            with self.subTest(step=step):
                text = _wrap_workflow(step, first_step=PINNED_STEP)
                self.assertEqual(yaml.safe_load(text)["jobs"]["check"]["steps"][1]["env"], expected)
                self._assert_both_accept(text, "quoted-flow-value.yml", expected_count=2)

    def test_escaped_key_after_multiline_quote_is_refused(self) -> None:
        """A closing quote from a previous line leaves the following flow key visible."""
        step = '      - {name: "head\n          ", "\\u0075ses": actions/checkout@v7}'
        text = _wrap_workflow(step, first_step=PINNED_STEP)
        self.assertEqual(oracle_faults(text), ["unpinned YAML uses value: 'actions/checkout@v7'"])
        faults, count = pin_faults(text, "after-quote.yml")
        self.assertEqual((len(faults), count), (1, 2), faults)
        self.assertIn("unsupported uses form", faults[0])

    def test_quote_free_comment_shaped_continuation_passes_both_readers(self) -> None:
        """The hash and `uses:` decode as scalar text, and neither can close the open quote."""
        step = '      - run: "head \\\n          # uses: example\n          tail"\n'
        text = _wrap_workflow(step, first_step=PINNED_STEP)
        self.assertEqual(yaml.safe_load(text)["jobs"]["check"]["steps"][1]["run"], "head # uses: example tail")
        self._assert_both_accept(text, "hash-continuation.yml", expected_count=2)

    def test_invalid_key_escape_is_refused_by_yaml_and_reader(self) -> None:
        """PyYAML validates the escape that the reader treats as a possible escaped key."""
        text = _wrap_workflow(r'      - "\q": x', first_step=PINNED_STEP)
        with self.assertRaisesRegex(yaml.YAMLError, "unknown escape character"):
            yaml.safe_load(text)
        faults, count = pin_faults(text, "invalid-escape.yml")
        self.assertEqual((len(faults), count), (1, 2), faults)
        self.assertIn("unsupported uses form", faults[0])

    def test_uses_text_on_continuation_line_is_fail_closed_boundary(self) -> None:
        """YAML accepts the non-comment-shaped `say uses:` continuation, and the reader refuses it."""
        step = '      - run:\n          "head \\\n          say uses: actions/checkout@v7"\n'
        text = _wrap_workflow(step, first_step=PINNED_STEP)
        self.assertEqual(oracle_faults(text), [])
        self.assertEqual(yaml_uses(text), [f"actions/checkout@{PIN}", f"actions/checkout@{PIN}"])
        faults, count = pin_faults(text, "fail-closed-boundary.yml")
        self.assertEqual(
            (faults, count),
            (["fail-closed-boundary.yml:9: unsupported uses form; write `uses: owner/repo@<commit>  # v<version>`"], 2),
        )

    def test_planted_reader_a_catches_tag_plus_anchor_escaped_key(self) -> None:
        """Capping the key scan at one property exposes tag+anchor escaped-key disagreements."""
        mutant = re.compile(rf"(?:{test_workflow_pins.KEY_PROPERTY})?")
        both_props = re.compile(r'(?:!\S+\s+&\S+|&\S+\s+!\S+)\s+"[^"\n]*\\')
        with mock.patch.object(test_workflow_pins, "KEY_PROPERTIES", mutant):
            missed = disagreements(corpus())
        self.assertTrue(missed)
        self.assertTrue(any(both_props.search(text) for text in missed))

    def test_planted_reader_b_catches_tagged_or_anchored_block_scalar_refusal(self) -> None:
        """With `BLOCK` stripped of its property group, `must_accept` catches false block-scalar refusals."""
        block = test_workflow_pins.BLOCK
        mutant = re.compile(block.pattern.replace(r"(?:[!&]\S*\s+)*", "", 1))
        self.assertNotEqual(mutant.pattern, block.pattern)
        with mock.patch.object(test_workflow_pins, "BLOCK", mutant):
            refused = [
                text for index, text in enumerate(must_accept())
                if test_workflow_pins.pin_faults(text, f"b-{index}.yml")[0]
            ]
        self.assertTrue(refused)
        self.assertTrue(any("run: !" in text or "run: &" in text for text in refused))

    def _refused_generated_values(self) -> list[tuple[str, str]]:
        """Return `(shape, text)` pairs from `_generated_value_workflows()` refused by active `pin_faults`."""
        return [
            (shape, text) for shape, text in _generated_value_workflows()
            if test_workflow_pins.pin_faults(text, f"{shape}.yml")[0]
        ]

    def test_planted_escaped_key_reader_refuses_continued_quote_colon_values(self) -> None:
        """Adding the 89f0491 regex back exposes all 9 escaped quote-colon false refusals."""
        scan = test_workflow_pins.scan_key_line

        def scan_with_old_regex(line: str, quote: str) -> tuple[bool, int | None, str]:
            return (True, None, "") if OLD_ESCAPED_KEY.search(line) else scan(line, quote)

        with mock.patch.object(test_workflow_pins, "scan_key_line", side_effect=scan_with_old_regex):
            refused = self._refused_generated_values()
        self.assertEqual(tuple(shape for shape, _ in refused), PROBE_ESCAPED_QUOTE_COLON_SHAPES)
        self.assertTrue(all(r'\": ' in text and oracle_faults(text) == [] for _, text in refused))

    def test_planted_continued_key_true_refuses_continued_values(self) -> None:
        """With `continued_key` returning `True`, `_generated_value_workflows` catches 36 continued-value refusals."""
        with mock.patch.object(test_workflow_pins, "continued_key", return_value=True):
            refused = self._refused_generated_values()
        self.assertEqual(tuple(shape for shape, _ in refused), CONTINUED_KEY_START_SHAPES)
        self.assertTrue(all(oracle_faults(text) == [] for _, text in refused))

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

    def test_requirements_test_pins_pyyaml_with_sha256_hashes(self) -> None:
        """`requirements-test.txt` holds one exact `pyyaml==<version>` pin with `sha256` hashes."""
        self.assertTrue(REQUIREMENTS_TEST.is_file(), "requirements-test.txt is missing")
        self.assertEqual(requirement_faults(REQUIREMENTS_TEST.read_text(encoding="utf-8")), [])
        self.assertEqual(requirement_faults(f"pyyaml==6.0.4 --hash=sha256:{'a' * 64}\n"), [])

    def test_requirement_faults_refuses_unhashed_or_unpinned_inputs(self) -> None:
        """`requirement_faults` refuses missing hashes, `>=` ranges, extra packages, and bad continuations."""
        digest = "0" * 64
        bad_inputs = (
            "",
            "# comment only\n",
            "pyyaml==6.0.4\n",
            "pyyaml>=6\n",
            f"pyyaml>=6 --hash=sha256:{digest}\n",
            f"pyyaml~=6.0 --hash=sha256:{digest}\n",
            f"pyyaml==6.* --hash=sha256:{digest}\n",
            f"pyyaml===6.0.4 --hash=sha256:{digest}\n",
            f"requests==2.32.0 --hash=sha256:{digest}\n",
            f"pyyaml==6.0.4 --hash=sha256:{digest}\nrequests==2.32.0 --hash=sha256:{digest}\n",
            f"--index-url https://example.invalid/simple\npyyaml==6.0.4 --hash=sha256:{digest}\n",
            f"pyyaml==6.0.4 --hash=sha256:{'0' * 63}\n",
            f"pyyaml==6.0.4 --hash=sha256:{'0' * 65}\n",
            f"pyyaml==6.0.4 --hash=sha256:{'A' * 64}\n",
            f"pyyaml==6.0.4 --hash=sha256:{'0' * 63}g\n",
            f"pyyaml==6.0.4 --hash=sha512:{digest}\n",
            f"# comment \\\npyyaml==6.0.4 --hash=sha256:{digest}\n",
            f"pyyaml==6.0.4 \\\n# comment\n    --hash=sha256:{digest}\n",
            f"pyyaml==6.0.4 \\\n\n    --hash=sha256:{digest}\n",
            f"pyyaml==6.0.4\\\n--hash=sha256:{digest}\n",
            f"pyyaml==6.0.4 \\ \n    --hash=sha256:{digest}\n",
            f"pyyaml==6.0.4 --hash=sha256:{digest} \\\n",
        )
        for bad in bad_inputs:
            with self.subTest(bad=bad):
                self.assertTrue(requirement_faults(bad), f"accepted invalid requirement text: {bad!r}")

    def test_missing_yaml_names_requirements_test(self) -> None:
        """`MISSING_YAML` names `requirements-test.txt` and the hash-checked install command; line bounds hold."""
        self.assertIn("requirements-test.txt", MISSING_YAML)
        self.assertIn("python3 -m pip install --require-hashes -r requirements-test.txt", MISSING_YAML)
        at_bound = "# header\n" * (MAX_REQ_LINES - 1) + f"pyyaml==6.0.4 --hash=sha256:{'0' * 64}\n"
        self.assertEqual(requirement_faults(at_bound), [])
        self.assertTrue(requirement_faults("# extra\n" + at_bound))
        many_hashes = " ".join(f"--hash=sha256:{'0' * 64}" for _ in range(MAX_REQ_LINES))
        self.assertEqual(requirement_faults(f"pyyaml==6.0.4 {many_hashes}\n"), [])
        self.assertTrue(requirement_faults(f"pyyaml==6.0.4 {many_hashes} --hash=sha256:{'0' * 64}\n"))


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Compare the composed pin reader against a PyYAML construction oracle.

When pin_faults reports no faults on the generated corpus, the SafeLoader
oracle finds no unpinned or out-of-folder reference. The oracle bounds numeric
text on its own and refuses scalars PyYAML cannot construct. Both readers accept
ordinary workflows with uses text in scalar values or comments. The separate
tests check source spelling, malformed YAML, and four weakened readers.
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
MISSING_YAML = test_workflow_pins.MISSING_YAML
MAX_NODES = 10_000
MAX_TEXTS = 50_000
MAX_REQ_LINES = 1_000
MAX_SEXAGESIMAL_CHARS = 64
NUMERIC_TAGS = frozenset(("tag:yaml.org,2002:int", "tag:yaml.org,2002:float"))
TEST_PACKAGES = ("defusedxml", "pyyaml")
PINNED_PACKAGE = re.compile(r"^(defusedxml|pyyaml)==[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?\Z")
RELEASE_LOCK = test_workflow_pins.ROOT / ".config" / "release" / "requirements.txt"
SHA256_HASH = re.compile(r"^--hash=sha256:[0-9a-f]{64}\Z")
PINNED_STEP = f"      - uses: actions/checkout@{PIN}  # v7.0.1\n"
ANCHOR_STEP = f"      - name: &uk uses\n        uses: actions/checkout@{PIN}  # v7.0.1\n"
ORDINARY_STEP = ANCHOR_STEP.replace("&uk ", "")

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


if yaml is not None:

    class _OracleLoader(yaml.SafeLoader):
        """SafeLoader that bounds numeric conversion and reports constructor failures at the scalar's mark.

        Written apart from the pin reader's loader, so the oracle stays independent of the code it checks."""

        def construct_object(self, node: yaml.Node, deep: bool = False) -> object:
            """Construct `node` under Python's default integer digit limit; turn ValueError or OverflowError into a
            ConstructorError at the node's mark.

            A sexagesimal number (an int or float with a colon) over MAX_SEXAGESIMAL_CHARS is refused before
            conversion, since PyYAML converts its fields one by one. Every other number converts: when the runtime
            digit limit is off (0) or above sys.int_info.default_max_str_digits, the default holds while this node
            is constructed and the runtime limit is restored after, so int() refuses a decimal past the default in
            every spelling it accepts before converting it (CodeRabbit 4909463716: ordinary long values such as a
            65-digit build id pass, as they pass the pin reader)."""
            if (isinstance(node, yaml.ScalarNode) and node.tag in NUMERIC_TAGS and ":" in node.value
                    and len(node.value) > MAX_SEXAGESIMAL_CHARS):
                raise yaml.constructor.ConstructorError(
                    None, None, f"sexagesimal scalar exceeds {MAX_SEXAGESIMAL_CHARS} characters", node.start_mark,
                )
            limit, default = sys.get_int_max_str_digits(), sys.int_info.default_max_str_digits
            lower = not 0 < limit <= default
            if lower:
                sys.set_int_max_str_digits(default)
            try:
                return super().construct_object(node, deep=deep)
            except (ValueError, OverflowError) as exc:
                raise yaml.constructor.ConstructorError(None, None, str(exc), node.start_mark) from exc
            finally:
                if lower:
                    sys.set_int_max_str_digits(limit)


def _load_documents(text: str) -> list[object]:
    """Construct every document of `text` with `_OracleLoader`, at most `MAX_NODES + 1` of them."""
    loader = _OracleLoader(text)
    try:
        documents: list[object] = []
        for _ in range(MAX_NODES + 1):
            if not loader.check_data():
                break
            documents.append(loader.get_data())
        return documents
    finally:
        loader.dispose()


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
    """Parse every document of `text` with `_load_documents` and iteratively collect every mapping `"uses"` value.

    Returns `None` on `yaml.YAMLError`. Raises `ValueError` if a collection or total pushed nodes exceed `MAX_NODES`."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    try:
        documents = _load_documents(text)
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


def _pin_faults_of(spec: str, hashes: list[str]) -> list[str]:
    """Return the faults of one requirement: not an exact pin of a test package, or no valid `sha256` hash."""
    if len(hashes) > MAX_REQ_LINES:
        return [f"hash options exceed {MAX_REQ_LINES}"]
    faults: list[str] = []
    if not PINNED_PACKAGE.fullmatch(spec):
        faults.append(f"expected exact pin of one of {TEST_PACKAGES}, got {spec!r}")
    if not hashes:
        faults.append(f"{spec} carries no --hash=sha256:<64 hex>")
    for item in hashes:  # bound: MAX_REQ_LINES hashes
        if not SHA256_HASH.fullmatch(item):
            faults.append(f"invalid hash option: {item!r}")
    return faults


def requirement_faults(text: str) -> list[str]:
    """Return faults if `text` does not pin each of TEST_PACKAGES once, with `sha256` hashes, and nothing else."""
    lines = text.splitlines()
    if len(lines) > MAX_REQ_LINES:
        return [f"requirements text exceeds {MAX_REQ_LINES} lines"]
    entries, faults = _requirement_entries(lines)
    if len(entries) != len(TEST_PACKAGES):
        faults.append(f"expected exactly {len(TEST_PACKAGES)} requirements, found {len(entries)}")
        return faults
    names = sorted(entry[0].partition("==")[0] for entry in entries)
    if names != sorted(TEST_PACKAGES):
        faults.append(f"expected each of {TEST_PACKAGES} once, got {names}")
    for spec, *hashes in entries:  # bound: len(TEST_PACKAGES) entries
        faults.extend(_pin_faults_of(spec, hashes))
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


def _hand_written_cases(first_step: str) -> list[str]:
    """Return hand-written edge cases for merge keys, step aliases, multi-doc, tabs, CR/CRLF, and multiline flow."""
    unpinned_doc = _wrap_workflow("      - uses: actions/checkout@v7", first_step)
    pinned_doc = _wrap_workflow(f"      - uses: actions/checkout@{PIN}  # v7.0.1", first_step)
    escaped_doc = _wrap_workflow(r'      - "\u0075ses": actions/checkout@v7', first_step)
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
    cases = [_wrap_workflow(step, first_step) for step in raw_steps]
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


def corpus(first_step: str = ANCHOR_STEP) -> list[str]:
    """Generate at least 1000 key, position, value, and syntax cases with the given first step."""
    texts: list[str] = []
    for is_complex, keys in ((False, SIMPLE_KEYS), (True, COMPLEX_KEYS)):
        for key, pos, value in itertools.product(keys, POSITIONS, VALUES):
            texts.append(_wrap_workflow(_format_position(key, value, is_complex, pos), first_step))
    texts.extend(_hand_written_cases(first_step))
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


def value_workflows() -> list[str]:
    """Generate value and comment fixtures, including the original anchored block scalar variants."""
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
    """Differential checks comparing composed nodes with safely constructed values."""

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

    def _assert_anchor_alias_fault(self, text: str, name: str, line: int) -> None:
        """Check the exact fault of the first anchor, which tests/unique_yaml.py refuses at its node line, and no count."""
        fault = f"{name}:{line}: YAML error: {test_workflow_pins.anchor_fault(line)}"
        self.assertEqual(pin_faults(text, name), ([fault], 0))

    def test_repository_workflows_and_actions_match_oracle(self) -> None:
        """Every repository workflow and local action is accepted by both `pin_faults` and the PyYAML oracle."""
        files = [*test_workflow_pins.workflow_files(), *test_workflow_pins.action_files()]
        self.assertTrue(files, "no workflow files found")
        for path in files:
            rel = path.relative_to(test_workflow_pins.ROOT).as_posix()
            with self.subTest(file=rel):
                self._assert_both_accept(path.read_text(encoding="utf-8"), rel)

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_long_unquoted_numeric_env_value_matches_pin_reader(self) -> None:
        """A pinned workflow whose env holds an unquoted decimal of 64, 65 or the default digit count passes the pin
        reader and the oracle alike; one digit more fails both (CodeRabbit 4909463716)."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        default = sys.int_info.default_max_str_digits
        sys.set_int_max_str_digits(default)

        def workflow(digits: int) -> str:
            """Return a one-job workflow pinning one action, with an env value of digits sevens."""
            return (f"on: push\nenv:\n  BUILD_ID: {'7' * digits}\njobs:\n  build:\n    runs-on: ubuntu-26.04\n"
                    f"    steps:\n{PINNED_STEP}")

        for digits in (64, 65, default):  # bound: the old oracle limit, one past it and the digit limit
            with self.subTest(digits=digits):
                self._assert_both_accept(workflow(digits), "w.yml", 1)
        self.assertEqual(len(pin_faults(workflow(default + 1), "w.yml")[0]), 1)
        self.assertIsNone(yaml_uses(workflow(default + 1)))

    def test_step_alias_reuse_workflow_is_refused_by_pin_loader(self) -> None:
        """The oracle accepts the reused pinned step and the pin loader faults on the anchor."""
        step = f"      - &s\n        uses: actions/checkout@{PIN}  # v7.0.1\n      - *s\n"
        text = _wrap_workflow(step, first_step="")
        self.assertEqual(yaml_uses(text), [f"actions/checkout@{PIN}"] * 3)
        self.assertEqual(oracle_faults(text), [])
        self._assert_anchor_alias_fault(text, "alias-reuse.yml", 6)

    def test_merge_form_of_step_reuse_is_refused_by_pin_loader(self) -> None:
        """The oracle expands the merge and the pin loader faults on the earlier anchor."""
        step = f"      - &s\n        uses: actions/checkout@{PIN}  # v7.0.1\n      - <<: *s\n        name: merged\n"
        text = _wrap_workflow(step, first_step="")
        self.assertEqual(yaml_uses(text), [f"actions/checkout@{PIN}"] * 3)
        self.assertEqual(oracle_faults(text), [])
        self._assert_anchor_alias_fault(text, "merge-reuse.yml", 6)

    def test_complex_mapping_keys_are_refused_whatever_they_hold(self) -> None:
        """Refuse the anchored originals, and refuse each anchor-free mapping key as unhashable at the key's line.

        tests/unique_yaml.py refuses a collection key while it constructs the tree, before the pin walk, so a
        pinned reference inside the key is refused the same way as an unpinned one."""
        cases = (
            ("      - ? {uses: actions/checkout@v7}\n        : true", 8),
            ("      - ?\n          uses: actions/checkout@v7\n        : true", 9),
            (f"      - ?\n          uses: actions/checkout@{PIN}  # v7.0.1\n        : true", 9),
        )
        for step, line in cases:
            with self.subTest(step=step):
                self._assert_anchor_alias_fault(_wrap_workflow(step), "complex-map-key.yml", 6)
                text = _wrap_workflow(step, ORDINARY_STEP)
                self.assertIsNone(yaml_uses(text))
                self.assertEqual(pin_faults(text, "complex-map-key.yml"), (
                    [f"complex-map-key.yml:{line}: YAML error: found unhashable key"], 0,
                ))

    def test_mapping_tag_cannot_hide_a_constructed_uses_key(self) -> None:
        """PyYAML constructs uses from a string-tagged mapping key that the pin reader refuses as unhashable."""
        for ref in ("./.github/actions/setup", "actions/checkout@v7"):
            with self.subTest(ref=ref):
                text = f"? !!str {{=: uses}}\n: {ref}\n"
                self.assertEqual(yaml_uses(text), [ref])
                self.assertEqual(pin_faults(text, "collection-key.yml"), (
                    ["collection-key.yml:1: YAML error: found unhashable key"], 0,
                ))

    def test_multiline_implicit_keys_raise_yaml_errors_for_both_readers(self) -> None:
        """Check malformed keys with and without the first step's anchor."""
        cases = (
            ('      - "us\\\n        es": actions/checkout@v7', 9, "mapping values are not allowed here"),
            ('      - name: x\n        "us\\\n        es": actions/checkout@v7', 10, "could not find expected ':'"),
            ('      - {"us\\\n        es": actions/checkout@v7}', 9, "expected ',' or '}', but got ':'"),
        )
        for step, line, reason in cases:
            with self.subTest(step=step):
                self._assert_anchor_alias_fault(_wrap_workflow(step), "continued-key.yml", 6)
                text = _wrap_workflow(step, ORDINARY_STEP)
                self.assertIsNone(yaml_uses(text))
                self.assertEqual(pin_faults(text, "continued-key.yml"), (
                    [f"continued-key.yml:{line}: YAML error: {reason}"], 0,
                ))

    def test_corpus_has_no_disagreement_and_is_non_vacuous(self) -> None:
        """Require ordinary-corpus acceptance and combined verdict floors with no disagreements."""
        ordinary_texts = corpus(ORDINARY_STEP)
        texts = [*ordinary_texts, *value_workflows()]
        self.assertGreaterEqual(len(texts), 1000)
        accepted = ordinary_accepted = refused = yaml_unpinned = 0
        for index, text in enumerate(texts):
            faults, _ = pin_faults(text, f"corpus-{index}.yml")
            if faults:
                refused += 1
            else:
                accepted += 1
                if index < len(ordinary_texts):
                    ordinary_accepted += 1
            if oracle_faults(text):
                yaml_unpinned += 1
        self.assertEqual(disagreements(texts), [])
        self.assertGreaterEqual(accepted, 100)
        self.assertGreaterEqual(refused, 500)
        self.assertGreaterEqual(yaml_unpinned, 300)
        self.assertGreaterEqual(ordinary_accepted, 70, "ordinary corpus accepted too few cases")

    def test_ordinary_corpus_floor_detects_refused_first_steps(self) -> None:
        """An anchored first step meets the combined floors and fails the ordinary acceptance floor."""
        with mock.patch.object(sys.modules[__name__], "ORDINARY_STEP", ANCHOR_STEP):
            with self.assertRaises(AssertionError) as raised:
                self.test_corpus_has_no_disagreement_and_is_non_vacuous()
        self.assertEqual(str(raised.exception), "0 not greater than or equal to 70 : ordinary corpus accepted too few cases")

    def test_ordinary_corpus_acceptance_floor_boundary(self) -> None:
        """Accept 70 ordinary cases and refuse 69 when both totals satisfy the combined floors."""
        passing = "name: ok\n"
        refused = "uses: actions/checkout@v7\n"
        for accepted in (69, 70):
            ordinary_texts = [passing] * accepted + [refused] * (1000 - accepted)
            with (
                self.subTest(accepted=accepted),
                mock.patch(f"{__name__}.corpus", return_value=ordinary_texts),
                mock.patch(f"{__name__}.value_workflows", return_value=[passing] * 31),
            ):
                if accepted == 70:
                    self.test_corpus_has_no_disagreement_and_is_non_vacuous()
                else:
                    with self.assertRaises(AssertionError) as raised:
                        self.test_corpus_has_no_disagreement_and_is_non_vacuous()
                    self.assertEqual(str(raised.exception),
                                     "69 not greater than or equal to 70 : ordinary corpus accepted too few cases")

    def test_original_anchored_corpus_is_refused_at_the_first_anchor(self) -> None:
        """Refuse every original corpus case on the anchor in its first step."""
        texts = corpus()
        self.assertGreaterEqual(len(texts), 1000)
        for index, text in enumerate(texts):
            line = 7 if text.startswith("---\n") else 6
            with self.subTest(index=index):
                self._assert_anchor_alias_fault(text, f"anchored-corpus-{index}.yml", line)

    def test_value_workflows_pass_both_readers_or_fault_on_an_anchor(self) -> None:
        """Accept ordinary values and comments and refuse the anchored block scalar variants."""
        texts = value_workflows()
        self.assertTrue(texts)
        for index, text in enumerate(texts):
            with self.subTest(index=index):
                name = f"values-{index}.yml"
                if text.splitlines()[6].startswith(("      - run: &b ", "      - run: !!str &b ")):
                    self._assert_anchor_alias_fault(text, name, 7)
                else:
                    self._assert_both_accept(text, name, expected_count=2)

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
        self.assertEqual(pin_faults(text, "after-quote.yml"), (
            [f"after-quote.yml:8: {test_workflow_pins.UNSUPPORTED_USES}"], 2,
        ))

    def test_quote_free_comment_shaped_continuation_passes_both_readers(self) -> None:
        """The hash and `uses:` decode as scalar text, and neither can close the open quote."""
        step = '      - run: "head \\\n          # uses: example\n          tail"\n'
        text = _wrap_workflow(step, first_step=PINNED_STEP)
        self.assertEqual(yaml.safe_load(text)["jobs"]["check"]["steps"][1]["run"], "head # uses: example tail")
        self._assert_both_accept(text, "hash-continuation.yml", expected_count=2)

    def test_invalid_key_escape_is_refused_by_yaml_and_reader(self) -> None:
        """PyYAML reports the invalid key escape and the reader returns its line."""
        text = _wrap_workflow(r'      - "\q": x', first_step=PINNED_STEP)
        with self.assertRaisesRegex(yaml.YAMLError, "unknown escape character"):
            yaml.safe_load(text)
        self.assertEqual(pin_faults(text, "invalid-escape.yml"), (
            ["invalid-escape.yml:7: YAML error: found unknown escape character 'q'"], 0,
        ))

    def test_uses_text_inside_a_continued_run_is_not_a_key(self) -> None:
        """PyYAML reads the say uses text inside the run value and both readers accept."""
        step = '      - run:\n          "head \\\n          say uses: actions/checkout@v7"\n'
        text = _wrap_workflow(step, first_step=PINNED_STEP)
        parsed_step = yaml.safe_load(text)["jobs"]["check"]["steps"][1]
        self.assertEqual(parsed_step, {"run": "head say uses: actions/checkout@v7"})
        self.assertEqual(yaml_uses(text), [f"actions/checkout@{PIN}", f"actions/checkout@{PIN}"])
        self._assert_both_accept(text, "continued-run.yml", expected_count=2)

    def test_planted_source_key_matcher_misses_decoded_uses(self) -> None:
        """Refuse the anchored original and catch a source-spelling matcher missing an escaped uses key."""
        anchored = _wrap_workflow(r'      - !!str &k "\u0075ses": actions/checkout@v7')
        self._assert_anchor_alias_fault(anchored, "source-key.yml", 6)
        text = _wrap_workflow(r'      - !!str "\u0075ses": actions/checkout@v7', ORDINARY_STEP)

        def matches_source(key: yaml.Node) -> bool:
            """Compare original source instead of the composed scalar value."""
            return test_workflow_pins._source(text, key) == "uses"

        with mock.patch.object(test_workflow_pins, "_is_uses_key", side_effect=matches_source):
            self.assertEqual(disagreements([text]), [text])

    def test_planted_reader_that_skips_flow_mapping_disagrees(self) -> None:
        """The oracle catches a walker ignoring an unpinned uses entry in a flow mapping."""
        walk = test_workflow_pins._walk_uses

        def skip_flow(text: str, root: yaml.Node, name: str) -> tuple[list[str], int]:
            """Return no faults when the document root is a flow mapping."""
            if isinstance(root, yaml.MappingNode) and root.flow_style:
                return [], 0
            return walk(text, root, name)

        text = "{uses: actions/checkout@v7}"
        with mock.patch.object(test_workflow_pins, "_walk_uses", side_effect=skip_flow):
            self.assertEqual(disagreements([text]), [text])

    def test_planted_reader_that_stops_after_first_document_disagrees(self) -> None:
        """The oracle catches a reader that reads only the first document and misses the second's unpinned reference.

        The pin reader refuses a second document; the planted reader composes the first one with PyYAML's
        SafeLoader in place of tests/unique_yaml.py."""

        def first_only(text: str) -> mock.Mock:
            """Return a source whose root is the first composed document only."""
            return mock.Mock(root=next(iter(yaml.compose_all(text, Loader=yaml.SafeLoader))))

        text = f"uses: actions/checkout@{PIN}  # v7\n---\nuses: actions/checkout@v7\n"
        self.assertEqual(disagreements([text]), [])
        with mock.patch.object(test_workflow_pins, "compose_source", side_effect=first_only):
            self.assertEqual(disagreements([text]), [text])

    def test_planted_reader_that_ignores_value_spelling_accepts_a_quote(self) -> None:
        """A permissive value predicate accepts a quoted pin that the reader must refuse."""
        text = f'uses: "actions/checkout@{PIN}"  # v7\n'
        self.assertEqual(pin_faults(text, "quoted-pin.yml"), (
            [f"quoted-pin.yml:1: {test_workflow_pins.UNSUPPORTED_USES}"], 0,
        ))
        with mock.patch.object(test_workflow_pins, "_plain_value", return_value=True):
            self.assertEqual(pin_faults(text, "quoted-pin.yml"), ([], 1))

    def test_oracle_self_checks(self) -> None:
        """Check oracle alias expansion, pin reader refusal, node bounds, and missing PyYAML."""
        merged = "a: &s\n  uses: actions/checkout@v7\nb:\n  <<: *s\n"
        alias_key = "k: &uk uses\nb:\n  *uk: actions/checkout@v7\n"
        self.assertEqual(yaml_uses(merged), ["actions/checkout@v7", "actions/checkout@v7"])
        self.assertEqual(yaml_uses(alias_key), ["actions/checkout@v7"])
        self._assert_anchor_alias_fault(merged, "oracle-merge.yml", 1)
        self._assert_anchor_alias_fault(alias_key, "oracle-alias-key.yml", 1)
        self.assertEqual(yaml_uses('b:\n  "\\u0075ses": actions/checkout@v7\n'), ["actions/checkout@v7"])
        self.assertEqual(yaml_uses("b:\n  ? uses\n  : actions/checkout@v7\n"), ["actions/checkout@v7"])
        self.assertEqual(yaml_uses("uses: a/b@v1\n---\nuses: c/d@v2\n"), ["a/b@v1", "c/d@v2"])
        self.assertIsNone(yaml_uses(": :\n"))
        self.assertEqual(oracle_faults(f"uses: actions/checkout@{PIN}\n"), [])
        self.assertEqual(oracle_faults("uses: ./.github/actions/setup\n"), [])
        self.assertEqual(oracle_faults(": :\n"), [])
        self.assertTrue(oracle_faults("uses: actions/checkout@v7\n"))
        self.assertTrue(oracle_faults(f"uses: |\n  actions/checkout@{PIN}\n"))
        cycle = "a: &a [*a, *a]\n"
        with self.assertRaises(ValueError) as raised:
            yaml_uses(cycle)
        self.assertEqual(str(raised.exception), f"YAML node count exceeds {MAX_NODES}")
        self._assert_anchor_alias_fault(cycle, "oracle-cycle.yml", 1)
        oversized = _UniteratedMapping(((1, 1), (2, 2), (3, 3), (4, 4)))
        with mock.patch.object(sys.modules[__name__], "MAX_NODES", 3):
            with self.assertRaisesRegex(ValueError, r"^YAML collection exceeds 3 items\Z"):
                yaml_uses("items: [1, 2, 3, 4]\n")
            with self.assertRaisesRegex(ValueError, r"^YAML collection exceeds 3 items\Z"):
                yaml_uses("a: 1\nb: 2\nc: 3\nd: 4\n")
            with self.assertRaisesRegex(ValueError, r"^YAML node count exceeds 3\Z"):
                yaml_uses("1\n---\n2\n---\n3\n---\n4\n")
            with mock.patch(f"{__name__}._load_documents", return_value=[oversized]):
                with self.assertRaisesRegex(ValueError, r"^YAML collection exceeds 3 items\Z"):
                    yaml_uses("ignored: true\n")
        with mock.patch.object(sys.modules[__name__], "MAX_NODES", 4):
            with self.assertRaisesRegex(ValueError, r"^YAML node count exceeds 4\Z"):
                yaml_uses("- [1]\n- [1, 2, 3, 4, 5]\n- []\n")
        with mock.patch.object(sys.modules[__name__], "yaml", None):
            self.assertEqual(_missing_yaml_outcome(PinOracleTest.setUpClass), MISSING_YAML)
            self.assertEqual(_missing_yaml_outcome(lambda: yaml_uses("on: push\n")), MISSING_YAML)


    def test_oracle_reports_constructor_failures_at_their_mark(self) -> None:
        """A date PyYAML cannot construct and sexagesimal text over 64 characters are refused, not raised, at the
        scalar's own source mark; a valid date constructs."""
        self.assertEqual(yaml_uses("env: {CUTOFF: 2026-02-28}\n"), [])
        self.assertIsNone(yaml_uses("env: {CUTOFF: 2026-02-30}\n"))
        self.assertEqual(oracle_faults("env: {CUTOFF: 2026-02-30}\n"), [])
        with self.assertRaises(yaml.constructor.ConstructorError) as raised:
            _load_documents("env:\n  CUTOFF: 2026-02-30\n")
        self.assertEqual((raised.exception.problem_mark.line, raised.exception.problem_mark.column), (1, 10))
        with self.assertRaises(yaml.constructor.ConstructorError) as raised:
            _load_documents("env:\n  AGE: 10" + ":02" * 21 + "\n")
        self.assertEqual((raised.exception.problem_mark.line, raised.exception.problem_mark.column), (1, 7))
        self.assertIn(f"sexagesimal scalar exceeds {MAX_SEXAGESIMAL_CHARS} characters", str(raised.exception))

    @unittest.skipUnless(hasattr(sys, "set_int_max_str_digits"), "requires an integer decimal conversion limit")
    def test_oracle_bounds_numeric_conversion_whatever_the_digit_limit(self) -> None:
        """Under the default digit limit, with it off (0) and raised: decimals of 64, 65 and the default digit count,
        a float with 64 fraction digits and a 64-character sexagesimal number construct; a decimal one digit past the
        default (also padded or in Arabic-Indic digits) and a 65-character sexagesimal number are refused; the runtime
        limit is back after each load (CodeRabbit 4909463716). A runtime limit below the default stays in force."""
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        default = sys.int_info.default_max_str_digits
        past = "7" * (default + 1)
        fields = ":02" * 21
        accepted = [f"env:\n  BUILD_ID: {'7' * digits}\n" for digits in (64, 65, default)]
        accepted += ["env:\n  RATIO: 1." + "0" * 64 + "\n", f"env:\n  AGE: 1{fields}\n"]
        refused = [f"env:\n  BUILD_ID: {past}\n", f'env:\n  BUILD_ID: !!int " {past} "\n',
                   'env:\n  BUILD_ID: !!int "\u0663' + "\u0663" * default + '"\n', f"env:\n  AGE: 10{fields}\n"]
        for limit in (default, 0, 2 * default):  # bound: the default limit, the limit off and the limit raised
            sys.set_int_max_str_digits(limit)
            for text in accepted:
                with self.subTest(limit=limit, text=text[:24]):
                    self.assertEqual(yaml_uses(text), [])
                    self.assertEqual(sys.get_int_max_str_digits(), limit)
            for text in refused:
                with self.subTest(limit=limit, text=text[:24]):
                    self.assertIsNone(yaml_uses(text))
                    self.assertEqual(sys.get_int_max_str_digits(), limit)
        lowest = sys.int_info.str_digits_check_threshold
        sys.set_int_max_str_digits(lowest)
        self.assertEqual(yaml_uses(f"env:\n  BUILD_ID: {'7' * lowest}\n"), [])
        self.assertIsNone(yaml_uses(f"env:\n  BUILD_ID: {'7' * (lowest + 1)}\n"))
        self.assertEqual(sys.get_int_max_str_digits(), lowest)

    def test_requirements_test_pins_both_packages_with_sha256_hashes(self) -> None:
        """`requirements-test.txt` holds one exact pin each of PyYAML and defusedxml with `sha256` hashes."""
        self.assertTrue(REQUIREMENTS_TEST.is_file(), "requirements-test.txt is missing")
        self.assertEqual(requirement_faults(REQUIREMENTS_TEST.read_text(encoding="utf-8")), [])
        good = f"pyyaml==6.0.4 --hash=sha256:{'a' * 64}\ndefusedxml==0.7.1 --hash=sha256:{'b' * 64}\n"
        self.assertEqual(requirement_faults(good), [])

    def test_requirement_faults_refuses_a_missing_repeated_or_third_package(self) -> None:
        """Each test package is required once and hashed; no other package is allowed beside them."""
        digest = "0" * 64
        yaml_line = f"pyyaml==6.0.4 --hash=sha256:{digest}\n"
        xml_line = f"defusedxml==0.7.1 --hash=sha256:{digest}\n"
        self.assertEqual(requirement_faults(xml_line + yaml_line), [])
        bad_inputs = (
            yaml_line,
            xml_line,
            yaml_line + "defusedxml==0.7.1\n",
            "pyyaml==6.0.4\n" + xml_line,
            yaml_line + f"defusedxml>=0.7.1 --hash=sha256:{digest}\n",
            yaml_line + xml_line + xml_line,
            xml_line + xml_line,
            yaml_line + yaml_line,
            yaml_line + f"requests==2.32.0 --hash=sha256:{digest}\n",
            yaml_line + xml_line + f"requests==2.32.0 --hash=sha256:{digest}\n",
        )
        for bad in bad_inputs:  # bound: inputs above
            with self.subTest(bad=bad):
                self.assertTrue(requirement_faults(bad), f"accepted invalid requirement text: {bad!r}")

    def test_defusedxml_pin_equals_the_release_lock(self) -> None:
        """The tests run the defusedxml version and hashes the release job installs."""
        pins = []
        for path in (REQUIREMENTS_TEST, RELEASE_LOCK):  # bound: two lock files
            entries, faults = _requirement_entries(path.read_text(encoding="utf-8").splitlines())
            self.assertEqual(faults, [], str(path))
            found = [sorted(entry) for entry in entries if entry[0].startswith("defusedxml==")]
            self.assertEqual(len(found), 1, str(path))
            pins.append(found[0])
        self.assertEqual(pins[0], pins[1])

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
        xml_line = f"defusedxml==0.7.1 --hash=sha256:{digest}\n"
        for bad in bad_inputs:  # bound: inputs above
            for text in (bad, xml_line + bad):  # beside the other pin, so the count alone does not refuse it
                with self.subTest(bad=text):
                    self.assertTrue(requirement_faults(text), f"accepted invalid requirement text: {text!r}")

    def test_missing_yaml_names_requirements_test(self) -> None:
        """`MISSING_YAML` names `requirements-test.txt` and the hash-checked install command; line bounds hold."""
        self.assertIn("requirements-test.txt", MISSING_YAML)
        self.assertIn("python3 -m pip install --require-hashes -r requirements-test.txt", MISSING_YAML)
        xml_line = f"defusedxml==0.7.1 --hash=sha256:{'0' * 64}\n"
        at_bound = "# header\n" * (MAX_REQ_LINES - 2) + f"pyyaml==6.0.4 --hash=sha256:{'0' * 64}\n" + xml_line
        self.assertEqual(requirement_faults(at_bound), [])
        self.assertTrue(requirement_faults("# extra\n" + at_bound))
        many_hashes = " ".join(f"--hash=sha256:{'0' * 64}" for _ in range(MAX_REQ_LINES))
        self.assertEqual(requirement_faults(f"pyyaml==6.0.4 {many_hashes}\n{xml_line}"), [])
        self.assertTrue(requirement_faults(f"pyyaml==6.0.4 {many_hashes} --hash=sha256:{'0' * 64}\n{xml_line}"))


if __name__ == "__main__":
    unittest.main()

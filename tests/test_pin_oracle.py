# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Differential PyYAML oracle tests for the workflow action pin reader.

Soundness property: on any workflow text in the generated corpus, whenever
`test_workflow_pins.pin_faults` reports no faults, `oracle_faults` (backed by
`yaml.safe_load_all`) is empty too, so no parsed YAML mapping `uses` key holds an
unpinned or out-of-folder reference. Completeness over ordinary workflows: on
`must_accept()`, where `uses:` text appears only inside block scalars, quoted
strings, one-line flow lists of strings, or comments, both readers accept.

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

import io
import itertools
import re
import sys
import unittest
from collections.abc import Callable, Iterable
from unittest import mock

import test_workflow_pins
from test_workflow_pins import PIN, pin_faults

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


def yaml_uses(text: str) -> list[object] | None:
    """Parse every document of `text` with `yaml.safe_load_all` and iteratively collect every mapping `"uses"` value.

    Returns `None` on `yaml.YAMLError`. Raises `ValueError` if visited nodes exceed `MAX_NODES`."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    try:
        documents = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return None
    found: list[object] = []
    stack: list[object] = list(reversed(documents))
    for _ in range(MAX_NODES):
        if not stack:
            return found
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and key == "uses":
                    found.append(value)
            children: list[object] = list(node.values())
        elif isinstance(node, list):
            children = node
        else:
            continue
        if len(children) > MAX_NODES:
            raise ValueError(f"YAML collection exceeds {MAX_NODES} items")
        stack.extend(reversed(children))
    if stack:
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


def must_accept() -> list[str]:
    """Generate ordinary pinned workflows where `uses:` text appears only in values or comments."""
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
    ))
    return [_wrap_workflow(step, first_step=PINNED_STEP) for step in steps]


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


def _run_workflow_pin_tests() -> unittest.TestResult:
    """Execute `test_workflow_pins.WorkflowPinTest` silently and return the `TestResult`."""
    suite = unittest.TestLoader().loadTestsFromTestCase(test_workflow_pins.WorkflowPinTest)
    return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)


class PinOracleTest(unittest.TestCase):
    """Differential checks comparing the line-based workflow pin reader against PyYAML."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail with `AssertionError(MISSING_YAML)` rather than skipping when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def _assert_both_accept(self, text: str, name: str, expected_count: int | None = None) -> None:
        """Assert that both `pin_faults` and `oracle_faults` accept `text` with matching `uses` counts."""
        reader_faults, reader_count = pin_faults(text, name)
        self.assertEqual(reader_faults, [])
        if expected_count is not None:
            self.assertEqual(reader_count, expected_count)
        self.assertEqual(oracle_faults(text), [])
        parsed_uses = yaml_uses(text)
        self.assertIsNotNone(parsed_uses)
        self.assertEqual(len(parsed_uses or []), reader_count)

    def _compile_property_mutant(self, current: re.Pattern[str], replacement: str) -> re.Pattern[str]:
        """Replace the `(?:[!&]\\S*\\s+)*` property group in `current` and assert it changed."""
        mutant = re.compile(current.pattern.replace(r"(?:[!&]\S*\s+)*", replacement, 1))
        self.assertNotEqual(mutant.pattern, current.pattern)
        return mutant

    def test_repository_workflows_and_actions_match_oracle(self) -> None:
        """Every repository workflow and local action has zero oracle faults and equal `uses` counts."""
        files = [*test_workflow_pins.workflow_files(), *test_workflow_pins.action_files()]
        self.assertTrue(files, "no workflow files found")
        for path in files:
            rel = path.relative_to(test_workflow_pins.ROOT).as_posix()
            with self.subTest(file=rel):
                self._assert_both_accept(path.read_text(encoding="utf-8"), rel)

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
        """Ordinary pinned workflows holding `uses:` only inside values or comments pass both readers."""
        texts = must_accept()
        self.assertTrue(texts)
        for index, text in enumerate(texts):
            with self.subTest(index=index):
                self._assert_both_accept(text, f"accept-{index}.yml", expected_count=2)

    def test_planted_reader_a_catches_tag_plus_anchor_escaped_key(self) -> None:
        """With `ESCAPED_KEY` capped at one property, `WorkflowPinTest` passes while the oracle catches tag+anchor."""
        mutant = self._compile_property_mutant(test_workflow_pins.ESCAPED_KEY, r"(?:[!&]\S*\s+)?")
        both_props = re.compile(r'(?:!\S+\s+&\S+|&\S+\s+!\S+)\s+"[^"\n]*\\')
        with mock.patch.object(test_workflow_pins, "ESCAPED_KEY", mutant):
            self.assertTrue(_run_workflow_pin_tests().wasSuccessful())
            missed = disagreements(corpus())
        self.assertTrue(missed)
        self.assertTrue(any(both_props.search(text) for text in missed))

    def test_planted_reader_b_catches_tagged_or_anchored_block_scalar_refusal(self) -> None:
        """With `BLOCK` stripped of its property group, `WorkflowPinTest` passes while `must_accept` refuses."""
        mutant = self._compile_property_mutant(test_workflow_pins.BLOCK, "")
        with mock.patch.object(test_workflow_pins, "BLOCK", mutant):
            self.assertTrue(_run_workflow_pin_tests().wasSuccessful())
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
        with mock.patch.object(sys.modules[__name__], "MAX_NODES", 3):
            with self.assertRaises(ValueError):
                yaml_uses("items: [1, 2, 3, 4]\n")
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

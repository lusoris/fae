# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Differential PyYAML oracle for the line-based workflow `on:` trigger reader.

Whole-document soundness property: whenever `trigger_faults(text, branches,
name)` returns `[]`, `yaml.safe_load(text)` parses and constructs the entire
workflow. Its `on` mapping (key `"on"`, or
`True` because PyYAML reads a bare `on` as a YAML 1.1 boolean) holds a
`pull_request` mapping whose keys are a subset of `{branches, types}`; `types`
is present, a list of strings holding `opened`, `synchronize`, `reopened`,
`ready_for_review` and `edited`; `branches`, when present, is a list of strings
holding every ruleset branch and no item starting with `!`.

Review rounds on PR 25 and PR 31 exposed unverified assumptions in the
line-based reader where accepted text disagreed with YAML:
1. Review 6128687652: assuming every `pull_request` filter sat at four spaces
   and skipping lines indented deeper than four spaces below `  pull_request:`,
   which let a deeper `paths:` filter escape.
2. Review 6131744587: assuming comma-splitting a flow list and stripping outer
   quotes matched YAML flow sequences, which read `['main, lts-*']` as two
   branch names while YAML reads one string, and misread unmatched quotes and
   YAML escapes.
3. Copilot review 6141882116: the reader assumed each trigger and filter key
   appears once, while YAML keeps the last duplicate, which let a trailing bare
   `  pull_request:` wipe the earlier filters.
4. CodeRabbit reviews on PR 31: unquoted YAML 1.1/1.2 non-string scalars (`true`,
   `null`, numbers), top-level keys outside the GitHub workflow schema (`true:`,
   `yes:`), repeated non-`on` top-level keys, arbitrary inline top-level values,
   and missing whitespace after `:` (`branches:[...]`, `name:x`). Bounded corpus
   families (`F-topvalue`, `F-colon`, `F-implicit`, `F-topkey`) check each class.
5. Dispatcher review on PR 31: the reader's regex whitespace and `splitlines`
   let tabs, controls and Unicode spaces through where PyYAML found faults.
   `F-char` places 15 characters at 15 workflow positions.
6. CodeRabbit review on PR 31: the reader skipped non-`on` block syntax,
   accepting whole workflows with malformed entries such as `env:\n  FOO: [`.
   `F-block` varies entries, indentation and block scalar boundaries.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import itertools
import json
import re
import sys
import unittest
import unittest.mock

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]

import test_required_triggers as reader
from test_required_triggers import GOOD, RULESET, ruleset_targets, holds_check, trigger_faults
from test_workflow_pins import workflow_files

MISSING_YAML = "PyYAML is required for the trigger oracle: install python-yaml / pip install pyyaml"
BRANCHES_LINE = "    branches: ['main', 'lts-*']"
ALLOWED_PR_KEYS = frozenset({"branches", "types"})
MAX_TEXTS = 4096
TOP_VALUES = (
    "[", "{", "'x", '"x', "&a x", "*a", "!t x", "|", ">", "%x",
    "@x", "`x", "a: b", "- a", "? a", "CI", "'CI'", '"CI"', "Code scanning", "{}",
)
SPELLINGS = (
    "true", "True", "TRUE", "false", "yes", "Yes", "no", "on", "On", "off",
    "y", "n", "null", "Null", "~", "0", "1", "0x1", "0o7", "017",
    "1_000", "1.5", ".5", "1e3", ".inf", "-.inf", ".nan", "2001-12-14", "12:30", "<<", "=",
)
Reader = Callable[[str, list[str], str], list[str]]


def _on_mapping(doc: object) -> tuple[dict[object, object] | None, str | None]:
    """Return the parsed top-level `on` mapping of `doc`, or `(None, fault)`."""
    if not isinstance(doc, dict):
        return None, f"workflow document is {type(doc).__name__}, not a mapping"
    on_keys = [key for key in doc if (type(key) is str and key == "on") or key is True]
    if not on_keys:
        return None, "missing top-level on mapping"
    if len(on_keys) > 1:
        return None, "multiple top-level on keys ('on' and bare on)"
    triggers = doc[on_keys[0]]
    if not isinstance(triggers, dict):
        return None, f"on value is {type(triggers).__name__}, not a mapping"
    return triggers, None


def _types_faults(pr: dict[object, object]) -> list[str]:
    """Return faults for the `types` entry of a parsed `pull_request` mapping."""
    if "types" not in pr:
        return ["pull_request mapping misses types"]
    types = pr["types"]
    if not isinstance(types, list) or not all(type(item) is str for item in types):
        return ["pull_request types is not a list of strings"]
    missing = [item for item in reader.REQUIRED_TYPES if item not in types]
    return [f"pull_request types miss {', '.join(missing)}"] if missing else []


def _branches_faults(pr: dict[object, object], branches: list[str]) -> list[str]:
    """Return faults for the optional `branches` entry of a parsed `pull_request` mapping."""
    if "branches" not in pr:
        return []
    items = pr["branches"]
    if not isinstance(items, list) or not all(type(item) is str for item in items):
        return ["pull_request branches is not a list of strings"]
    faults: list[str] = []
    if any(item.startswith("!") for item in items):
        faults.append("pull_request branches hold a negated pattern")
    missing = [branch for branch in branches if branch not in items]
    if missing:
        faults.append(f"pull_request branches miss {', '.join(missing)}")
    return faults


def yaml_faults(text: str, branches: list[str]) -> list[str]:
    """Return why PyYAML disagrees that `text` starts on every pull request to `branches`."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return [f"YAMLError ({type(exc).__name__}): {detail}"]
    except ValueError as exc:
        detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return [f"YAML constructor error (ValueError): {detail}"]
    triggers, fault = _on_mapping(doc)
    if fault is not None or triggers is None:
        return [fault or "missing top-level on mapping"]
    if "pull_request" not in triggers:
        return ["on mapping holds no pull_request key"]
    pr = triggers["pull_request"]
    if not isinstance(pr, dict):
        return [f"pull_request value is {type(pr).__name__}, not a mapping"]
    disallowed = [key for key in pr if not (type(key) is str and key in ALLOWED_PR_KEYS)]
    faults: list[str] = []
    if disallowed:
        joined = ", ".join(repr(key) for key in disallowed)
        faults.append(f"pull_request mapping holds disallowed keys: {joined}")
    faults.extend(_types_faults(pr))
    faults.extend(_branches_faults(pr, branches))
    return faults


def disagreements(texts: Iterable[str], branches: list[str], read: Reader = trigger_faults) -> list[str]:
    """Return one diagnostic line per text accepted by `read` that fails `yaml_faults`; raise past `MAX_TEXTS`."""
    found: list[str] = []
    for count, text in enumerate(itertools.islice(texts, MAX_TEXTS + 1), start=1):
        if count > MAX_TEXTS:
            raise ValueError(f"more than {MAX_TEXTS} texts")
        if read(text, branches, "x.yml") == []:
            faults = yaml_faults(text, branches)
            if faults:
                found.append(f"{repr(text)[:120]}: {faults}")
    return found


def _reindented_on_variants() -> list[str]:
    """Return `GOOD` with each line of the `on:` block re-indented by 1, 2, 3, 4 and 6 spaces."""
    lines = GOOD.splitlines()
    stop = lines.index("jobs:")
    variants: list[str] = []
    for index in range(stop):
        for extra in (1, 2, 3, 4, 6):
            changed = list(lines)
            changed[index] = f"{' ' * extra}{lines[index]}"
            variants.append("\n".join(changed) + "\n")
    return variants


def _inserted_filter_variants() -> list[str]:
    """Return `GOOD` with skipping filters inserted below `  pull_request:` at indents 2..8."""
    filters = (
        "paths: ['tools/**']",
        "paths-ignore: ['docs/**']",
        "branches-ignore: ['main']",
        "tags: ['v*']",
    )
    return [
        GOOD.replace("  pull_request:\n", f"  pull_request:\n{' ' * indent}{item}\n", 1)
        for item in filters
        for indent in range(2, 9)
    ]


def _branch_item_variants() -> list[str]:
    """Return `GOOD` with `branches:` flow-list item variants."""
    items = (
        "'main, lts-*'",
        '"main", "lts-*"',
        "main, 'lts-*'",
        '\'main\', \'lts-*\', "!main"',
        "'main', 'lts-*'",
        "'main' , 'lts-*'",
        "'main',,'lts-*'",
        "'it''s', 'main', 'lts-*'",
        "'main', 'lts-*', !lts-old",
        "'main', 'lts-*'  # note",
        '\'main\', "lts-\\x2a"',
        "'main', 'lts-*",
    )
    variants = [GOOD.replace(BRANCHES_LINE, f"    branches: [{item}]", 1) for item in items]
    variants.append(GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE}  # note", 1))
    return variants


def _type_item_variants() -> list[str]:
    """Return `GOOD` with `types:` flow-list item variants where applicable."""
    items = (
        "'opened, synchronize', reopened, ready_for_review, edited",
        '"opened", "synchronize", "reopened", "ready_for_review", "edited"',
        "opened, 'synchronize', reopened, 'ready_for_review', edited",
        '\'opened\', \'synchronize\', \'reopened\', \'ready_for_review\', \'edited\', "!closed"',
        "'opened', 'synchronize', 'reopened', 'ready_for_review', 'edited'",
        "'opened' , 'synchronize', 'reopened', 'ready_for_review', 'edited'",
        "'opened',,'synchronize', 'reopened', 'ready_for_review', 'edited'",
        "'open''ed', synchronize, reopened, ready_for_review, edited",
        "'it''s', 'opened', 'synchronize', 'reopened', 'ready_for_review', 'edited'",
        "'opened', 'synchronize', 'reopened', 'ready_for_review', 'edited', !closed",
        "'opened', 'synchronize', 'reopened', 'ready_for_review', 'edited'  # note",
        '\'opened\', \'synchronize\', \'reopened\', \'ready_for_review\', "edit\\x65d"',
        "'opened', 'synchronize', 'reopened', 'ready_for_review', 'edited",
    )
    variants = [GOOD.replace(reader.TYPES, f"    types: [{item}]", 1) for item in items]
    variants.append(GOOD.replace(reader.TYPES, f"{reader.TYPES}  # note", 1))
    return variants


def _structural_variants() -> list[str]:
    """Return structural YAML variants of `GOOD`."""
    pr_block = f"  pull_request:\n{BRANCHES_LINE}\n{reader.TYPES}"
    return [
        GOOD.replace("  pull_request:", "  pull_request: &pr", 1),
        GOOD.replace("  pull_request:\n", "  push: &pr\n    paths: ['x']\n  pull_request:\n    <<: *pr\n", 1),
        GOOD.replace("  pull_request:\n", "  pull_request:\n    <<: *pr\n", 1),
        f"---\n{GOOD}",
        GOOD.replace("\n", "\r\n"),
        GOOD.replace("    branches:", "\tbranches:", 1),
        GOOD.replace("    branches:", "    \tbranches:", 1),
        GOOD.replace(pr_block, "  pull_request: {branches: [main]}", 1),
        GOOD.replace("  schedule:", "  pull_request:\n    paths: ['x']\n  schedule:", 1),
        GOOD.replace("  schedule:", "  pull_request:\n  schedule:", 1),
        GOOD.replace("  schedule:", f"{pr_block}\n  schedule:", 1),
        GOOD.replace(reader.TYPES, f"{reader.TYPES}\n{reader.TYPES}", 1),
        GOOD.replace("'on':\n", "'on':\n    workflow_dispatch:\n", 1),
        f"{GOOD}'on':\n  push:\n",
        f"{GOOD}on:\n  push:\n",
        GOOD.replace("'on':", "on:", 1),
    ]


def _top_and_child_variants() -> list[str]:
    """Return top-level key and non-`pull_request` event/child variants of `GOOD`."""
    return [
        GOOD.replace("'on':", '"on":', 1),
        f"name: CI\n{GOOD}",
        f"name:\n{GOOD}",
        f"name:value\n{GOOD}",
        f"{GOOD}? on\n: {{push: null}}\n",
        f"{GOOD}: x\n",
        f"{GOOD}{{on: {{}}}}\n",
        f"{GOOD}&a on:\n  push:\n",
        f"{GOOD}!!str on:\n  push:\n",
        f"{GOOD}---\n",
        f"---\n---\n{GOOD}",
        f"{GOOD}...\n",
        f'{GOOD}"o\\x6e":\n  push:\n',
        f'{GOOD}!!str "o\\x6e":\n  push:\n',
        f'{GOOD}&a "o\\x6e":\n  push:\n',
        f'{GOOD}"on":\n  push:\n',
        GOOD.replace(
            "  merge_group:",
            "  push:\n    branches: ['main', 'lts-*']\n  merge_group:\n  workflow_dispatch:",
            1,
        ),
        GOOD.replace("  merge_group:", '  push:\n    branches: "main"\n  release:\n    - "published"', 1),
        GOOD.replace("    - cron: '41 4 * * 3'", '    - cron: "41 4 * * 3"', 1),
        GOOD.replace("  pull_request:\n", '  push:\n    branches: "a\\"\n  pull_request:\n', 1),
        GOOD.replace("  pull_request:\n", '  push:\n    branches: "a\\"\n  pull_request:\n', 1).replace(
            "    - cron: '41 4 * * 3'", '    - cron: " # "', 1
        ),
        GOOD.replace("  merge_group:", "  push: x\n    branches: [main]", 1),
        GOOD.replace("  merge_group:", "  push: {branches: [main]}", 1),
        GOOD.replace("  merge_group:", "  push:\n    branches: [main", 1),
        GOOD.replace("  merge_group:", "  push:\n    branches: x: y", 1),
        GOOD.replace("  merge_group:", '  push:\n    branches: "ma\\x69n"', 1),
        GOOD.replace("  merge_group:", "  push:\n    branches: *missing", 1),
        GOOD.replace("  merge_group:", "  push:\n    branches: [!lts-old]", 1),
        GOOD.replace("  merge_group:", "  push:\n    branches: -", 1),
        GOOD.replace("    - cron: '41 4 * * 3'", "    - cron: '41 4", 1),
        GOOD.replace("    - cron: '41 4 * * 3'", '    - cron: "a\\"b"', 1),
        GOOD.replace("    - cron: '41 4 * * 3'", '    - cron: "a\\"', 1),
    ]


def _top_value_variants() -> list[str]:
    """Return `F-topvalue`: `GOOD` preceded by `name: <v>` across `TOP_VALUES`."""
    return [f"name: {value}\n{GOOD}" for value in TOP_VALUES]


def _missing_colon_space_variants() -> list[str]:
    """Return `F-colon`: `GOOD` with the first `": "` of each line holding one replaced by `":"`."""
    lines = GOOD.splitlines()
    variants: list[str] = []
    for index, line in enumerate(lines):
        if ": " in line:
            changed = list(lines)
            changed[index] = line.replace(": ", ":", 1)
            variants.append("\n".join(changed) + "\n")
    return variants


def _implicit_scalar_variants() -> list[str]:
    """Return `F-implicit`: `SPELLINGS` plain/quoted in `pull_request` filters and `push` `branches:`."""
    variants: list[str] = []
    for spelling in SPELLINGS:
        variants.append(GOOD.replace(BRANCHES_LINE, f"    branches: ['main', 'lts-*', {spelling}]", 1))
        variants.append(GOOD.replace(BRANCHES_LINE, f"    branches: ['main', 'lts-*', '{spelling}']", 1))
        variants.append(GOOD.replace(reader.TYPES, f"{reader.TYPES[:-1]}, {spelling}]", 1))
        variants.append(GOOD.replace("  merge_group:", f"  push:\n    branches: {spelling}\n  merge_group:", 1))
        variants.append(GOOD.replace("  merge_group:", f"  push:\n    branches: '{spelling}'\n  merge_group:", 1))
    return variants


def _top_key_variants() -> list[str]:
    """Return `F-topkey`: `SPELLINGS` and `on`/`true` spellings appended as `<s>: {}` after `GOOD` and bare `on:`."""
    bare = GOOD.replace("'on':", "on:", 1)
    keys = (*SPELLINGS, "On", "ON", "'on'", '"on"', "'true'")
    variants: list[str] = []
    for key in keys:
        variants.append(f"{GOOD}{key}: {{}}\n")
        variants.append(f"{bare}{key}: {{}}\n")
    return variants


def _character_variants() -> list[str]:
    """Return `F-char`: each character placed at 15 token, line and document boundaries."""
    characters = "\t\r\x0b\x0c\x1c\x1d\x1e\x85\xa0\u2028\u2029\ufeff\x00\x7f\u3000"
    paths = "    paths: ['x/**']"
    push = GOOD.replace("  merge_group:", "  push:", 1)
    variants: list[str] = []
    for char in characters:
        variants.extend((
            f"name: a{char}b\n{GOOD}",
            f"name: a{char}\n{GOOD}",
            f"name:{char}a\n{GOOD}",
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE[:-1]}, a-{char}b]", 1),
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE[:-1]}{char}]", 1),
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE[:-1]}, 'a{char}b']", 1),
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE}{char}", 1),
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE} #{char}", 1),
            GOOD.replace(BRANCHES_LINE, f"{char}{BRANCHES_LINE}", 1),
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE}\n{char}{paths}", 1),
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE}{char}{paths}", 1),
            push.replace("  push:", f"  push:{char}", 1),
            f"{char}{GOOD}",
            f"{GOOD}{char}",
            GOOD.replace("'on':", f"'on':{char}", 1),
        ))
    return variants


def _block_variants() -> list[str]:
    """Return `F-block`: fixed examples and block shapes crossed with indentation and follower positions."""
    shapes = ("", "# comment", "A:", "A: x", "- A:", "- A: x", "- x", "A: |", "- A: >-")
    on = GOOD.partition("jobs:\n")[0]
    examples = [text for text, _ in reader.block_cases()]
    for before, after in (("env:\n", GOOD), (on + "jobs:\n  analyze:\n", "")):
        for indent in range(1, 7):
            followers = (
                "name: next\n",
                f"{' ' * indent}B: y\n",
                f"{' ' * (indent + 1)}B: y\n",
                f"{' ' * (indent - 1)}B: y\n" if indent > 1 else "name: shallower\n",
            )
            for shape in shapes:
                for follower in followers:
                    examples.append(f"{before}{' ' * indent}{shape}\n{follower}{after}")
    return examples


def corpus() -> list[str]:
    """Return deterministic variants of `GOOD` for branches `['main', 'lts-*']`."""
    combined = [
        *_reindented_on_variants(),
        *_inserted_filter_variants(),
        *_branch_item_variants(),
        *_type_item_variants(),
        *_structural_variants(),
        *_top_and_child_variants(),
        *_top_value_variants(),
        *_missing_colon_space_variants(),
        *_implicit_scalar_variants(),
        *_top_key_variants(),
        *_character_variants(),
        *_block_variants(),
    ]
    return list(dict.fromkeys(combined))


def _planted_reader_a(text: str, branches: list[str], name: str) -> list[str]:
    """Drop lines indented deeper than four spaces below `  pull_request:` before `trigger_faults`."""
    kept: list[str] = []
    in_pr = False
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if stripped.strip() and not reader.COMMENT.match(line):
            if indent <= 2:
                in_pr = indent == 2 and stripped.startswith("pull_request:")
            elif in_pr and indent > 4:
                continue
        kept.append(line)
    return trigger_faults("".join(kept), branches, name)


class TriggerOracleTest(unittest.TestCase):
    """Differential checks comparing `trigger_faults` against PyYAML `safe_load`."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail closed when PyYAML is not importable instead of skipping."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_required_check_workflows_agree_with_yaml(self) -> None:
        """Every workflow holding a required check of the ruleset has zero oracle disagreements."""
        branches, contexts = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        checked = 0
        for path in workflow_files():
            text = path.read_text(encoding="utf-8")
            if any(holds_check(text, context, path.name) for context in contexts):
                checked += 1
                with self.subTest(workflow=path.name):
                    self.assertEqual(disagreements([text], branches), [])
        self.assertGreater(checked, 0, "no required-check workflow found")

    def test_corpus_agrees_with_yaml_and_is_not_vacuous(self) -> None:
        """PyYAML accepts every text the reader accepts, with floors for both reader outcomes."""
        branches = ["main", "lts-*"]
        texts = corpus()
        self.assertEqual(disagreements(texts, branches), [])
        accepted = sum(1 for text in texts if trigger_faults(text, branches, "x.yml") == [])
        refused = len(texts) - accepted
        self.assertGreaterEqual(accepted, 333, f"expected >= 333 accepted texts, got {accepted}")
        self.assertGreaterEqual(refused, 748, f"expected >= 748 refused texts, got {refused}")

    def test_yaml_constructor_value_error_is_a_fault(self) -> None:
        """Report the first line of the constructor's ValueError for an invalid explicit integer."""
        text = f"env:\n  FOO: !!int x\n{GOOD}"
        self.assertEqual(yaml_faults(text, ["main", "lts-*"]),
                         ["YAML constructor error (ValueError): invalid literal for int() with base 10: 'x'"])

    def test_deep_blocks_stay_within_the_oracle_stack(self) -> None:
        """The deepest accepted block parses, and the next level gives an exact depth fault."""
        branches = ["main", "lts-*"]
        limit = reader.MAX_BLOCK_DEPTH
        nested = "env:\n" + "".join(f"{' ' * indent}key:\n" for indent in range(1, limit + 1))
        self.assertEqual(trigger_faults(nested + GOOD, branches, "x.yml"), [])
        self.assertEqual(yaml_faults(nested + GOOD, branches), [])
        too_deep = f"{nested}{' ' * (limit + 1)}key:\n{GOOD}"
        self.assertEqual(trigger_faults(too_deep, branches, "x.yml"),
                         [f"x.yml:{limit + 2}: block depth exceeds {limit}; reduce the nesting"])

    def test_simple_key_size_matches_the_oracle(self) -> None:
        """Use YAML's simple-key bound for block entries and for keys under on."""
        branches = ["main", "lts-*"]
        on, _, on_tail = GOOD.partition("\n")
        block = "unsupported block entry; use a mapping key or a sequence item with a supported value"
        event = "unsupported on: layout; write each event as `  <event>:`"
        child = ("unsupported child of release; quote each scalar unless it holds one of _.*/- "
                 "or is a GitHub activity type, or use a one-line [...] list")
        for before, entry, tail, line, fault in (
            ("env:\n", "  {}:\n", GOOD, 2, block),
            (f"{on}\n", "  {}:\n", on_tail, 2, event),
            (f"{on}\n  release:\n", "    {}:\n", on_tail, 3, child),
            (f"{on}\n  release:\n", "    - {}: published\n", on_tail, 3, child),
        ):
            key = "a" * reader.MAX_SIMPLE_KEY
            accepted = before + entry.format(key) + tail
            with self.subTest(before=before, entry=entry):
                self.assertEqual(trigger_faults(accepted, branches, "x.yml"), [])
                self.assertEqual(yaml_faults(accepted, branches), [])
                refused = before + entry.format(key + "a") + tail
                self.assertEqual(trigger_faults(refused, branches, "x.yml"), [f"x.yml:{line}: {fault}"])
                self.assertTrue(yaml_faults(refused, branches))

    def test_yaml_accepts_character_controls(self) -> None:
        """Pin YAML acceptance for the preserved forms and the reader's stricter character refusals."""
        cases = (
            GOOD.replace("\n", "\r\n"),
            GOOD.replace("\n", "\r"),
            f"# résumé\n{GOOD}",
            f"name: 'Café'\n{GOOD}",
            f'name: "a — b"\n{GOOD}',
            f"#\tx\n{GOOD}",
            f"\ufeff{GOOD}",
            GOOD.replace(BRANCHES_LINE, f"{BRANCHES_LINE}\x85", 1),
            f"\u2028{GOOD}",
            f"\u2029{GOOD}",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(yaml_faults(text, ["main", "lts-*"]), [])

    def test_implicit_quoted_branch_positive_controls(self) -> None:
        """Quoted `SPELLINGS` branch items pass for `[A-Za-z0-9_.*/-]+` and fail for `'~'`, `'12:30'`, `'<<'`, `'='`."""
        branches = ["main", "lts-*"]
        accepted: set[str] = set()
        refused: set[str] = set()
        quoted_variants: list[str] = []
        for spelling in SPELLINGS:
            candidate = GOOD.replace(BRANCHES_LINE, f"    branches: ['main', 'lts-*', '{spelling}']", 1)
            quoted_variants.append(candidate)
            if trigger_faults(candidate, branches, "x.yml") == []:
                accepted.add(spelling)
            else:
                refused.add(spelling)
        want_refused = {"~", "12:30", "<<", "="}
        want_accepted = set(SPELLINGS) - want_refused
        self.assertEqual(len(want_accepted), 27)
        self.assertEqual(refused, want_refused)
        self.assertEqual(accepted, want_accepted)
        self.assertEqual(disagreements(quoted_variants, branches), [])

    def test_planted_reader_a_catches_deep_pull_request_filter(self) -> None:
        """Dropping lines indented > 4 spaces below `  pull_request:` disagrees on `      paths: ['tools/**']`."""
        found = disagreements(corpus(), ["main", "lts-*"], read=_planted_reader_a)
        self.assertTrue(found)
        self.assertTrue(any("      paths: ['tools/**']" in item for item in found), found)

    def test_planted_reader_b_catches_quoted_comma_item(self) -> None:
        """Splitting flow items on commas before quote matching disagrees on `'main, lts-*'`."""
        lax_item = re.compile(r"""^(?P<quote>['"]?)(?P<value>[^'"]*)['"]?$""")
        with unittest.mock.patch.object(reader, "FLOW_ITEM", lax_item):
            found = disagreements(corpus(), ["main", "lts-*"])
        self.assertTrue(found)
        self.assertTrue(any("'main, lts-*'" in item for item in found), found)

    def test_yaml_faults_on_good_and_skipping_variants(self) -> None:
        """`yaml_faults` accepts `GOOD` and rejects missing types, `paths:`, and negated branches."""
        branches = ["main", "lts-*"]
        self.assertEqual(yaml_faults(GOOD, branches), [])
        without_types = GOOD.replace(f"{reader.TYPES}\n", "", 1)
        with_paths = GOOD.replace("  pull_request:\n", "  pull_request:\n    paths: ['x']\n", 1)
        with_negated = GOOD.replace("['main', 'lts-*']", "['main', 'lts-*', '!lts-old']", 1)
        for label, candidate in (("no_types", without_types), ("paths", with_paths), ("negated", with_negated)):
            with self.subTest(case=label):
                self.assertTrue(yaml_faults(candidate, branches))
        with unittest.mock.patch.object(sys.modules[__name__], "yaml", None):
            with self.assertRaises(AssertionError) as ctx:
                self.setUpClass()
            self.assertEqual(str(ctx.exception), MISSING_YAML)

    def test_disagreements_text_bound(self) -> None:
        """`disagreements` accepts `MAX_TEXTS` items and stops with `ValueError` on `MAX_TEXTS + 1` or endless input."""
        branches = ["main", "lts-*"]
        with self.assertRaises(ValueError) as endless:
            disagreements(itertools.repeat(GOOD), branches)
        self.assertEqual(str(endless.exception), f"more than {MAX_TEXTS} texts")
        with unittest.mock.patch.object(sys.modules[__name__], "MAX_TEXTS", 3):
            self.assertEqual(disagreements([GOOD] * 3, branches), [])
            with self.assertRaises(ValueError) as four:
                disagreements([GOOD] * 4, branches)
            self.assertEqual(str(four.exception), "more than 3 texts")
            stream = iter([GOOD] * 10)
            with self.assertRaises(ValueError):
                disagreements(stream, branches)
            self.assertEqual(len(list(stream)), 6)


if __name__ == "__main__":
    unittest.main()

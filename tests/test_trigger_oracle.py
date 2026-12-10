# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Differential YAML 1.2 core oracle for the workflow `on:` trigger reader.

Whole-document soundness property: whenever `trigger_faults(text, branches,
name)` returns `[]`, `load_core12(text)` parses and constructs the entire
workflow with the rules of GitHub's workflow parser (the npm `yaml` package v2
`parseDocument` defaults: YAML 1.2, core schema, no `<<` merge keys), so `on`,
`yes`, `no`, dates and `=` are strings. Its `on` mapping (the string key
`"on"`) holds a `pull_request` mapping whose keys are a subset of `{branches, types}`; `types`
is present, a list of strings holding `opened`, `synchronize`, `reopened`,
`ready_for_review` and `edited`; `branches`, when present, is a list of strings
holding every ruleset branch and no item starting with `!`.

Main's reader now parses through tests/unique_yaml.py (#42); this oracle
keeps its own loader, so it stays independent of the code it checks. Review
rounds on PR 25 and PR 31 exposed unverified assumptions in the earlier
line-based reader where accepted text disagreed with YAML; the corpus keeps a
family for each:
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

try:
    import unique_yaml
except ModuleNotFoundError:  # pragma: no cover
    from tests import unique_yaml  # type: ignore[no-redef]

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
# PyYAML's scanner ends a simple (implicit) key after 1024 characters.
SIMPLE_KEY_LIMIT = 1024
Reader = Callable[[str, list[str], str], list[str]]
QUOTED_COMMA_ITEM = re.compile(r"'([^',]*),\s*([^']*)'")

if yaml is not None:

    class Core12Resolver(yaml.resolver.BaseResolver):
        """Resolve plain scalars by the YAML 1.2 core schema only, as GitHub's workflow parser does.

        The parser (yaml v2 parseDocument defaults) reads null, true/false, core ints and floats and makes
        every other plain scalar a string: no YAML 1.1 booleans (`on`, `yes`), timestamps or `=` value tag."""

        yaml_implicit_resolvers: dict = {}

    Core12Resolver.add_implicit_resolver(
        "tag:yaml.org,2002:null", re.compile(r"^(?:~|null|Null|NULL|)\Z"), ["~", "n", "N", ""])
    Core12Resolver.add_implicit_resolver(
        "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)\Z"), list("tTfF"))
    Core12Resolver.add_implicit_resolver(
        "tag:yaml.org,2002:int", re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)\Z"), list("-+0123456789"))
    Core12Resolver.add_implicit_resolver(
        "tag:yaml.org,2002:float",
        re.compile(r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
                   r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))\Z"),
        list("-+0123456789."))

    class Core12Constructor(yaml.constructor.SafeConstructor):
        """Construct like GitHub's workflow parser: core ints in 0o and 0x form, no `<<` merge keys; an int or
        float scalar the oracle cannot read raises ValueError, which yaml_faults reports as one fault."""

        def construct_yaml_int(self, node: yaml.ScalarNode) -> int:
            """Read a core int; a value that is no int raises ValueError, as PyYAML's own int constructor does."""
            value = self.construct_scalar(node)
            if value.startswith("0o"):
                return int(value[2:], 8)
            if value.startswith("0x"):
                return int(value[2:], 16)
            return int(value)

        def construct_yaml_float(self, node: yaml.ScalarNode) -> float:
            """Read a float with PyYAML's float constructor; valid floats decode as before.

            That constructor drops underscores and reads the first character, so a scalar with nothing left (`''`,
            `_`) raises IndexError there; this method raises float()'s ValueError text for it instead. Any other
            scalar that is no float already raises float()'s ValueError."""
            try:
                return yaml.constructor.SafeConstructor.construct_yaml_float(self, node)
            except LookupError as error:
                raise ValueError(
                    f"could not convert string to float: {self.construct_scalar(node)!r}") from error

        def flatten_mapping(self, node: yaml.MappingNode) -> None:
            """Keep `<<` as an ordinary key: YAML 1.2 has no merge keys."""
            return None

    Core12Constructor.add_constructor("tag:yaml.org,2002:int", Core12Constructor.construct_yaml_int)
    Core12Constructor.add_constructor("tag:yaml.org,2002:float", Core12Constructor.construct_yaml_float)

    class Core12Loader(yaml.reader.Reader, yaml.scanner.Scanner, yaml.parser.Parser, yaml.composer.Composer,
                       Core12Constructor, Core12Resolver):
        """PyYAML loader with GitHub's workflow parser rules: YAML 1.2, core schema, no merge keys."""

        def __init__(self, stream: str) -> None:
            """Initialise each PyYAML stage over `stream`."""
            yaml.reader.Reader.__init__(self, stream)
            yaml.scanner.Scanner.__init__(self)
            yaml.parser.Parser.__init__(self)
            yaml.composer.Composer.__init__(self)
            Core12Constructor.__init__(self)
            Core12Resolver.__init__(self)


def load_core12(text: str) -> object:
    """Construct the single document of `text` with `Core12Loader`; raise PyYAML's error for a second document."""
    loader = Core12Loader(text)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def _on_mapping(doc: object) -> tuple[dict[object, object] | None, str | None]:
    """Return the parsed top-level `on` mapping of `doc`, or `(None, fault)`."""
    if not isinstance(doc, dict):
        return None, f"workflow document is {type(doc).__name__}, not a mapping"
    on_keys = [key for key in doc if type(key) is str and key == "on"]
    if not on_keys:
        return None, "missing top-level on mapping"
    if len(on_keys) > 1:
        return None, "multiple top-level on keys"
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
    """Return why the YAML 1.2 core oracle (`load_core12`) disagrees that `text` starts on every pull request to
    `branches`; a parse or constructor error is one fault."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    try:
        doc = load_core12(text)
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
    """Return `F-block`: block shapes crossed with indentation and follower positions."""
    shapes = ("", "# comment", "A:", "A: x", "- A:", "- A: x", "- x", "A: |", "- A: >-")
    on = GOOD.partition("jobs:\n")[0]
    examples: list[str] = []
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
        if stripped.strip() and not stripped.startswith("#"):
            if indent <= 2:
                in_pr = indent == 2 and stripped.startswith("pull_request:")
            elif in_pr and indent > 4:
                continue
        kept.append(line)
    return trigger_faults("".join(kept), branches, name)


def _planted_reader_b(text: str, branches: list[str], name: str) -> list[str]:
    """Split each single-quoted flow item holding a comma into two items before `trigger_faults`.

    `'main, lts-*'` becomes `'main', 'lts-*'`, as a reader that splits on commas before matching quotes reads
    it. At most one split per line; lines past `MAX_TEXTS` are kept unchanged."""
    lines = text.splitlines(keepends=True)
    rewritten = [QUOTED_COMMA_ITEM.sub(r"'\1', '\2'", line, count=1) for line in lines[:MAX_TEXTS]]
    return trigger_faults("".join(rewritten + lines[MAX_TEXTS:]), branches, name)


class TriggerOracleTest(unittest.TestCase):
    """Differential checks comparing `trigger_faults` against the YAML 1.2 core oracle `load_core12`."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail closed when PyYAML is not importable instead of skipping."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_every_workflow_agrees_with_yaml(self) -> None:
        """Every workflow file has zero oracle disagreements, and at least one of them holds a required check.

        `disagreements` reads each text under the name x.yml, so a reader exemption tied to a file name does not
        apply: secrets.yml, which starts on pull_request_target only, is refused by the reader under that name and
        so is not compared."""
        branches, contexts = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        held = 0
        for path in workflow_files():
            text = path.read_text(encoding="utf-8")
            held += any(holds_check(text, context) for context in contexts)
            with self.subTest(workflow=path.name):
                self.assertEqual(disagreements([text], branches), [])
        self.assertGreater(held, 0, "no required-check workflow found")

    def test_corpus_agrees_with_yaml_and_is_not_vacuous(self) -> None:
        """The YAML 1.2 core oracle accepts every text the reader accepts, with floors for both reader outcomes."""
        branches = ["main", "lts-*"]
        texts = corpus()
        self.assertEqual(disagreements(texts, branches), [])
        accepted = sum(1 for text in texts if trigger_faults(text, branches, "x.yml") == [])
        refused = len(texts) - accepted
        # Measured 2026-12-09 on main 147c3a4: 1046 texts, 505 accepted, 541 refused.
        self.assertGreaterEqual(accepted, 505, f"expected >= 505 accepted texts, got {accepted}")
        self.assertGreaterEqual(refused, 541, f"expected >= 541 refused texts, got {refused}")

    def test_yaml_constructor_value_error_is_a_fault(self) -> None:
        """Report the first line of the constructor's ValueError for an invalid explicit integer."""
        text = f"env:\n  FOO: !!int x\n{GOOD}"
        self.assertEqual(yaml_faults(text, ["main", "lts-*"]),
                         ["YAML constructor error (ValueError): invalid literal for int() with base 10: 'x'"])

    def test_unreadable_float_is_a_fault(self) -> None:
        """Report an explicit float with nothing left to read as one ValueError fault, never an IndexError.

        `!!float ''` and `!!float _` (PyYAML's float constructor indexes an empty string) each give float()'s
        ValueError text; `!!float .5` and `!!float -1_0.5` (valid floats) give none."""
        branches = ["main", "lts-*"]
        for scalar, value in [("!!float ''", ""), ("!!float _", "_")]:  # bound: 2
            with self.subTest(scalar=scalar):
                text = f"env:\n  FOO: {scalar}\n{GOOD}"
                self.assertEqual(
                    yaml_faults(text, branches),
                    [f"YAML constructor error (ValueError): could not convert string to float: {value!r}"])
        for scalar in ["!!float .5", "!!float -1_0.5"]:  # bound: 2
            with self.subTest(scalar=scalar):
                text = f"env:\n  FOO: {scalar}\n{GOOD}"
                self.assertEqual(yaml_faults(text, branches), [])

    def test_depth_limit_matches_the_shared_loader(self) -> None:
        """`env:` plus `MAX_DEPTH - 1` nested keys parses in the reader and the oracle; one more level gives the
        shared loader's exact depth fault from `trigger_faults` (the oracle has no depth limit of its own)."""
        branches = ["main", "lts-*"]
        limit = unique_yaml.MAX_DEPTH
        nested = "env:\n" + "".join(f"{' ' * indent}key:\n" for indent in range(1, limit))
        self.assertEqual(trigger_faults(nested + GOOD, branches, "x.yml"), [])
        self.assertEqual(yaml_faults(nested + GOOD, branches), [])
        too_deep = f"{nested}{' ' * limit}key:\n{GOOD}"
        self.assertEqual(trigger_faults(too_deep, branches, "x.yml"),
                         [f"x.yml: invalid YAML: YAML collection depth exceeds {limit}"])

    def test_simple_key_size_matches_the_oracle(self) -> None:
        """A key of `SIMPLE_KEY_LIMIT` characters is accepted by the reader and the oracle in each of four positions;
        one character more ends PyYAML's simple key, so both refuse it."""
        branches = ["main", "lts-*"]
        on, _, on_tail = GOOD.partition("\n")
        for before, entry, tail in (
            ("env:\n", "  {}:\n", GOOD),
            (f"{on}\n", "  {}:\n", on_tail),
            (f"{on}\n  release:\n", "    {}:\n", on_tail),
            (f"{on}\n  release:\n", "    - {}: published\n", on_tail),
        ):
            key = "a" * SIMPLE_KEY_LIMIT
            accepted = before + entry.format(key) + tail
            with self.subTest(before=before, entry=entry):
                self.assertEqual(trigger_faults(accepted, branches, "x.yml"), [])
                self.assertEqual(yaml_faults(accepted, branches), [])
                refused = before + entry.format(key + "a") + tail
                self.assertEqual(trigger_faults(refused, branches, "x.yml"),
                                 ["x.yml: invalid YAML: mapping values are not allowed here"])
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
        """Every one of the 31 quoted `SPELLINGS` passes as a branch item: a quoted scalar is a string in YAML, so the
        reader accepts all and the oracle agrees."""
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
        self.assertEqual(len(SPELLINGS), 31)
        self.assertEqual(refused, set())
        self.assertEqual(accepted, set(SPELLINGS))
        self.assertEqual(disagreements(quoted_variants, branches), [])

    def test_planted_reader_a_catches_deep_pull_request_filter(self) -> None:
        """Dropping lines indented > 4 spaces below `  pull_request:` disagrees on `      paths: ['tools/**']`."""
        found = disagreements(corpus(), ["main", "lts-*"], read=_planted_reader_a)
        self.assertTrue(found)
        self.assertTrue(any("      paths: ['tools/**']" in item for item in found), found)

    def test_planted_reader_b_catches_quoted_comma_item(self) -> None:
        """Splitting a quoted flow item on its comma (`_planted_reader_b`) disagrees on `'main, lts-*'`."""
        found = disagreements(corpus(), ["main", "lts-*"], read=_planted_reader_b)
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

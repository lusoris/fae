# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Refuse tracked Python modules that import tests/unique_yaml.py without using it, or that name a YAML file
without a counted call or an exemption row.

A counted call or a read of an attribute on a bound reader module marks the import as used.
Counted imports and calls follow a closed set across module level, functions, classes and try blocks.
Direct calls use bindings of `load_unique_yaml` or `construct_strict_yaml`.
See the case tables in `test_unique_yaml_call_forms_pass`, `test_lookalike_calls_do_not_count`,
`test_import_without_call_is_refused`, `test_attribute_read_of_the_import_clears_only_the_import_fault`,
`test_imports_without_an_attribute_read_keep_the_import_fault`, `test_rebound_loader_names_do_not_count`,
`test_rebinding_that_keeps_the_loader_passes`, `test_star_import_and_attribute_store_limits`,
`test_relative_imports_do_not_count`, `test_duplicate_and_stale_rows_are_refused`,
`test_exempt_category_a_empty_reason_bad_rule_and_future_date_are_refused` and `test_exempt_category_boundaries`.
"""

from __future__ import annotations

import ast
import collections.abc
import datetime
import itertools
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
YAML_FILE_RE = re.compile(r"(?:[\w.-]+/)*\.?[\w-][\w.-]*\.ya?ml")
EXEMPT_DAYS = {"B": 3, "C": 10, "D": 120}
RULE_NAME = "unique-yaml-reader"
UNIQUE_YAML_CALLS = frozenset({"load_unique_yaml", "construct_strict_yaml"})
UNIQUE_YAML_MODULES = frozenset({"unique_yaml", "tests.unique_yaml"})
TYPE_PARAM_NODES = tuple(
    node for node in (getattr(ast, name, None) for name in ("TypeVar", "ParamSpec", "TypeVarTuple")) if node is not None
)
MAX_FILES = 500
MAX_SOURCE_BYTES = 1024 * 1024
MAX_AST_NODES = 200_000
GIT_TIMEOUT_S = 30
NAMES_FAULT = (
    "names a YAML file but calls neither load_unique_yaml nor construct_strict_yaml from tests/unique_yaml.py "
    "and has no exemption row"
)
IMPORT_FAULT = (
    "imports tests/unique_yaml.py but neither calls load_unique_yaml or construct_strict_yaml nor reads an "
    "attribute of the module"
)


class Exempt(NamedTuple):
    """Time-bounded MEL exemption row for a module that names a YAML file without calling tests/unique_yaml.py."""

    reader: str
    rule: str
    reason: str
    category: str
    entered: datetime.date


class ModuleFacts(NamedTuple):
    """What the AST of one module shows: a YAML file name, a tests/unique_yaml.py import, a counted call, and a use
    of the import (a counted call or a read of an attribute of a bound module name)."""

    names_yaml: bool
    imports_unique: bool
    calls_unique: bool
    uses_unique: bool


def _exempt_d(reader: str, reason: str) -> Exempt:
    """Return a category D row of this rule entered on 2026-12-09 (expires 2027-04-08)."""
    return Exempt(reader=reader, rule=RULE_NAME, reason=reason, category="D", entered=datetime.date(2026, 12, 9))


REGISTRY: tuple[Exempt, ...] = (
    _exempt_d(
        ".config/lefthook/scripts/checkpoint.py",
        "names hosts.yml only to check that the gh CLI config file exists; parses no YAML",
    ),
    _exempt_d(
        "tests/test_actionlint_gate.py",
        "parses workflow text through tests/test_required_triggers.py helpers, which call tests/unique_yaml.py; "
        "no direct call",
    ),
    _exempt_d(
        "tests/test_checkout_scope.py",
        "names workflow paths as changed-path fixtures for tools/checkout_scope; parses no YAML",
    ),
    _exempt_d(
        "tests/test_exception_expiry.py",
        "reads .standards.yaml with plain yaml.safe_load, which keeps the last of two equal keys; move it to "
        "tests/unique_yaml.py (issue 45)",
    ),
    _exempt_d(
        "tests/test_lane_brief_policy.py",
        "parses lane-brief policy YAML with its own PyYAML unique-key loader; fold it into tests/unique_yaml.py "
        "(issue 45)",
    ),
    _exempt_d(
        "tests/test_pin_oracle.py",
        "PyYAML oracle for tests/test_workflow_pins.py; uses plain yaml.safe_load_all on purpose so the oracle stays "
        "independent of the reader it checks",
    ),
    _exempt_d(
        "tests/test_pr_body_check.py",
        "hand line reader of the pr-body workflow job condition and steps; move it to tests/unique_yaml.py (issue 45)",
    ),
    _exempt_d(
        "tests/test_scope_owners.py",
        "names lane-brief and other config paths as owner-scope fixtures; parses no YAML",
    ),
    _exempt_d(
        "tests/test_secret_scope.py",
        "hand line reader of the secrets workflow steps, triggers and concurrency; move it to tests/unique_yaml.py "
        "(issue 45)",
    ),
    _exempt_d(
        "tests/test_semgrep_scope.py",
        "hand text reader of the semgrep workflow; move it to tests/unique_yaml.py (issue 45)",
    ),
    _exempt_d(
        "tests/test_trigger_oracle.py",
        "YAML 1.2 core oracle for tests/test_required_triggers.py; parses with its own load_core12 on purpose so the "
        "oracle stays independent of the reader it checks, and reads unique_yaml.MAX_DEPTH for its depth boundary test",
    ),
    _exempt_d(
        "tests/test_trivy_scope.py",
        "hand text reader of the trivy workflow; move it to tests/unique_yaml.py (issue 45)",
    ),
    _exempt_d(
        "tests/test_workflow_pins.py",
        "hand pin reader; pull request 43 replaces it with a node walk through tests/unique_yaml.py",
    ),
    _exempt_d("tools/checkout_scope/tree.py", "names lefthook.yml only to match a changed path; parses no YAML"),
    _exempt_d(
        "tools/trivy_scan/scan.py",
        "names fae-trivy-secret.yaml as the Trivy secret config file it writes and passes to Trivy; parses no YAML",
    ),
)


def git_environment() -> dict[str, str]:
    """Return os.environ without GIT_* variables, so git reads the index of the -C directory and not a hook's."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def tracked_python_files(root: pathlib.Path, run=subprocess.run) -> list[str]:
    """Return the sorted paths git tracks under `root` that match the pathspec `*.py`.

    Runs `git -C <root> ls-files -z --cached -- *.py` with a 30-second timeout and check=True, without inherited
    GIT_* variables. git's `*.py` pathspec matches in every directory, hidden ones included; untracked and ignored
    files are not listed. Raises ValueError above MAX_FILES paths, and git's CalledProcessError or TimeoutExpired."""
    result = run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--", "*.py"],
        capture_output=True,
        timeout=GIT_TIMEOUT_S,
        check=True,
        env=git_environment(),
    )
    names = [item.decode("utf-8") for item in result.stdout.split(b"\0") if item]
    if len(names) > MAX_FILES:
        raise ValueError(f"{root}: exceeds {MAX_FILES} tracked Python files")
    return sorted(names)


def _is_eligible_path(rel_path: str) -> bool:
    """Return whether `rel_path` is a relative POSIX path of a `.py` file (leaf not exactly `.py`).

    Refuses an empty path, a leading `/`, a backslash, `//`, and any empty, `.` or `..` part; any directory counts."""
    if not rel_path or rel_path.startswith("/") or "\\" in rel_path or "//" in rel_path:
        return False
    parts = pathlib.PurePosixPath(rel_path).parts
    if any(part in ("", ".", "..") for part in parts):
        return False
    leaf = parts[-1]
    return leaf.endswith(".py") and leaf != ".py"


def _read_python_source(path: pathlib.Path, rel: str) -> str:
    """Read UTF-8 Python source from regular file `path`, enforcing `MAX_SOURCE_BYTES`.

    Raises ValueError when the leaf is a symlink or not a regular file, or the file exceeds MAX_SOURCE_BYTES."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{rel}: not a regular file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError(f"{rel}: exceeds {MAX_SOURCE_BYTES} bytes")
    return raw.decode("utf-8")


def collect_sources(root: pathlib.Path, paths: collections.abc.Sequence[str]) -> dict[str, str]:
    """Return the source text of each eligible path in `paths`, read from `root`, keyed by the path.

    Raises ValueError above MAX_FILES paths, and from _read_python_source for a symlink, a non-file or an oversize
    file. Paths that fail _is_eligible_path are skipped."""
    if len(paths) > MAX_FILES:
        raise ValueError(f"paths count {len(paths)} exceeds {MAX_FILES}")
    sources: dict[str, str] = {}
    for rel in paths:
        if _is_eligible_path(rel):
            sources[rel] = _read_python_source(root / rel, rel)
    return sources


def _ast_nodes(tree: ast.AST, path: str) -> list[ast.AST]:
    """Collect AST nodes of `tree` iteratively via `ast.walk`, bounded by `MAX_AST_NODES`."""
    nodes = list(itertools.islice(ast.walk(tree), MAX_AST_NODES + 1))
    if len(nodes) > MAX_AST_NODES:
        raise ValueError(f"{path}: AST exceeds {MAX_AST_NODES} nodes")
    return nodes


def _has_yaml_filename(nodes: list[ast.AST]) -> bool:
    """Return whether `nodes` hold a `str` constant matching `YAML_FILE_RE`."""
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and YAML_FILE_RE.fullmatch(node.value) is not None
        for node in nodes
    )


def _counted_import_target(node: ast.Import | ast.ImportFrom, alias: ast.alias) -> tuple[str, str] | None:
    """Return the canonical (kind, name) for a counted reader import, or None for other imports."""
    if isinstance(node, ast.Import):
        if alias.name in UNIQUE_YAML_MODULES:
            return ("module", "unique_yaml")
        return None
    if node.level != 0:
        return None
    if node.module in UNIQUE_YAML_MODULES and alias.name in UNIQUE_YAML_CALLS:
        return ("function", alias.name)
    if node.module == "tests" and alias.name == "unique_yaml":
        return ("module", "unique_yaml")
    return None


def _node_binding(node: ast.AST) -> str | None:
    """Return the name a non-import node binds, or None: a def or class name, a stored or deleted name (assignment,
    loop, with, comprehension and walrus targets, type aliases), a parameter, an except, match or type-parameter
    name, or a match-mapping rest name."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return node.id
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar, *TYPE_PARAM_NODES)):
        return node.name
    if isinstance(node, ast.MatchMapping):
        return node.rest
    return None


def _rebound_names(nodes: list[ast.AST]) -> set[str]:
    """Return names bound or deleted by non-import nodes anywhere in the module, regardless of order or scope."""
    # Bound: len(nodes), at most MAX_AST_NODES collected nodes.
    return {name for node in nodes if (name := _node_binding(node)) is not None}


def _unique_yaml_bindings(nodes: list[ast.AST]) -> tuple[set[str], set[str]]:
    """Return the function and module names that counted reader imports bind without a conflicting rebinding.

    Record import targets under their bound Python names. An unaliased dotted import records its package root
    and, for the reader, its dotted module accessor. Both `import tests` and `import tests as tests` record the
    same package target as `import tests.unique_yaml`. Direct imports of either reader path share a module target,
    including an explicitly aliased dotted reader import. Star imports add no bindings and leave existing bindings
    in place.

    A reader binding survives only when its name has one import target and no non-import rebinding anywhere in
    the module. A dotted module accessor depends on its root's package target, and an attribute store leaves the
    root binding in place."""
    targets_by_name: dict[str, set[tuple[str, str] | None]] = {}
    dotted_modules_by_root: dict[str, set[str]] = {}
    for node in nodes:  # bound: collected AST nodes
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for alias in node.names:  # bound: aliases of one import statement
            if alias.name == "*":
                continue
            name = alias.asname or alias.name
            target = _counted_import_target(node, alias)
            if isinstance(node, ast.Import) and alias.asname in (None, alias.name):
                name, dot, _ = alias.name.partition(".")
                if dot and target is not None:
                    dotted_modules_by_root.setdefault(name, set()).add(alias.name)
                if dot or target is None:
                    target = ("package", name)
            targets_by_name.setdefault(name, set()).add(target)

    rebound_names = _rebound_names(nodes)
    functions: set[str] = set()
    modules: set[str] = set()
    for name, targets in targets_by_name.items():  # bound: names bound by import aliases
        if name in rebound_names or len(targets) != 1:
            continue
        target = next(iter(targets))
        if target is None:
            continue
        kind, _ = target
        if kind == "function":
            functions.add(name)
        elif kind == "module":
            modules.add(name)
        elif kind == "package":
            modules.update(dotted_modules_by_root.get(name, ()))
    return functions, modules


def _imports_unique_yaml(nodes: list[ast.AST]) -> bool:
    """Return whether `nodes` hold any counted import form of tests/unique_yaml.py, whatever name it imports."""
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module in UNIQUE_YAML_MODULES:
                return True
            if node.module == "tests" and any(alias.name == "unique_yaml" for alias in node.names):
                return True
        elif isinstance(node, ast.Import) and any(alias.name in UNIQUE_YAML_MODULES for alias in node.names):
            return True
    return False


def _is_module_ref(value: ast.expr, modules: set[str]) -> bool:
    """Return whether `value` is a bound module name, or `tests.unique_yaml` when that dotted import is bound."""
    if isinstance(value, ast.Name):
        return value.id in modules
    return (
        "tests.unique_yaml" in modules
        and isinstance(value, ast.Attribute)
        and value.attr == "unique_yaml"
        and isinstance(value.value, ast.Name)
        and value.value.id == "tests"
    )


def _calls_unique_yaml(nodes: list[ast.AST], functions: set[str], modules: set[str]) -> bool:
    """Return whether `nodes` hold a call of a bound function name or of a UNIQUE_YAML_CALLS attribute of a bound
    module; a reference without a call or a call on any other object does not count."""
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in functions:
            return True
        if isinstance(func, ast.Attribute) and func.attr in UNIQUE_YAML_CALLS and _is_module_ref(func.value, modules):
            return True
    return False


def _reads_unique_yaml_attribute(nodes: list[ast.AST], modules: set[str]) -> bool:
    """Return whether `nodes` load any attribute of a bound tests/unique_yaml.py module name (`module.MAX_DEPTH`);
    an attribute store, an attribute of another object and a name a `from` import binds do not count."""
    return any(
        isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and _is_module_ref(node.value, modules)
        for node in nodes
    )


def _exempt_faults(row: Exempt, today: datetime.date) -> list[str]:
    """Return rule, reason, category, entered-date and expiry faults for one `Exempt` row."""
    faults: list[str] = []
    if row.rule != RULE_NAME:
        faults.append(f"{row.reader}: exempt rule must be {RULE_NAME!r}, got {row.rule!r}")
    if not isinstance(row.reason, str) or not row.reason.strip():
        faults.append(f"{row.reader}: exempt reason is empty")
    if not isinstance(row.entered, datetime.date) or isinstance(row.entered, datetime.datetime):
        faults.append(f"{row.reader}: exempt entered must be a datetime.date")
        return faults
    if row.entered > today:
        faults.append(f"{row.reader}: exempt entered {row.entered} is after today {today}")
    days = EXEMPT_DAYS.get(row.category)
    if days is None:
        faults.append(f"{row.reader}: unsupported exempt category {row.category!r}")
    elif today > row.entered + datetime.timedelta(days=days):
        expiry = row.entered + datetime.timedelta(days=days)
        faults.append(f"{row.reader}: exempt row expired on {expiry} (today is {today})")
    return faults


def _parse_sources(sources: dict[str, str]) -> tuple[dict[str, ModuleFacts], list[str]]:
    """Parse each eligible entry of `sources` in sorted path order into ModuleFacts.

    Raises ValueError above MAX_FILES sources or MAX_AST_NODES nodes; a SyntaxError becomes a fault and leaves the
    path out of the returned facts."""
    if len(sources) > MAX_FILES:
        raise ValueError(f"sources count {len(sources)} exceeds {MAX_FILES}")
    facts: dict[str, ModuleFacts] = {}
    faults: list[str] = []
    for path, source in sorted(sources.items()):
        if not _is_eligible_path(path):
            continue
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as exc:
            faults.append(f"{path}: invalid Python syntax ({exc.msg})")
            continue
        nodes = _ast_nodes(tree, path)
        functions, modules = _unique_yaml_bindings(nodes)
        calls = _calls_unique_yaml(nodes, functions, modules)
        facts[path] = ModuleFacts(
            names_yaml=_has_yaml_filename(nodes),
            imports_unique=_imports_unique_yaml(nodes),
            calls_unique=calls,
            uses_unique=calls or _reads_unique_yaml_attribute(nodes, modules),
        )
    return facts, faults


def _row_faults(
    row: object,
    index: int,
    facts: dict[str, ModuleFacts],
    seen: set[str],
    today: datetime.date,
) -> list[str]:
    """Validate `registry[index]`: an Exempt, not a duplicate, a parsed module that names a YAML file without a
    counted call, then the row's own fields; adds the reader of every Exempt that is not a duplicate to `seen`."""
    if not isinstance(row, Exempt):
        return [f"registry[{index}]: expected Exempt, got {type(row).__name__}"]
    if row.reader in seen:
        return [f"{row.reader}: duplicate registry row"]
    seen.add(row.reader)
    fact = facts.get(row.reader)
    if fact is None:
        return [f"{row.reader}: stale registry row (does not exist)"]
    if fact.calls_unique:
        return [f"{row.reader}: stale registry row (calls tests/unique_yaml.py)"]
    if not fact.names_yaml:
        return [f"{row.reader}: stale registry row (names no YAML file)"]
    return _exempt_faults(row, today)


def registry_faults(
    sources: dict[str, str],
    registry: collections.abc.Sequence[Exempt],
    today: datetime.date,
) -> list[str]:
    """Return the sorted faults of `sources` against `registry` on `today`.

    Row faults come from _row_faults. A module that imports tests/unique_yaml.py and neither makes a counted call nor
    reads an attribute of a bound module name gets IMPORT_FAULT, with or without a row; a module that names a YAML
    file without a counted call and without a row gets NAMES_FAULT.
    Raises TypeError when `today` is not a datetime.date and ValueError above MAX_FILES rows."""
    if not isinstance(today, datetime.date) or isinstance(today, datetime.datetime):
        raise TypeError("today must be a datetime.date")
    if len(registry) > MAX_FILES:
        raise ValueError(f"registry count {len(registry)} exceeds {MAX_FILES}")
    facts, faults = _parse_sources(sources)
    seen: set[str] = set()
    for index, row in enumerate(registry):
        faults.extend(_row_faults(row, index, facts, seen, today))
    for path, fact in sorted(facts.items()):
        if fact.imports_unique and not fact.uses_unique:
            faults.append(f"{path}: {IMPORT_FAULT}")
        if fact.names_yaml and not fact.calls_unique and path not in seen:
            faults.append(f"{path}: {NAMES_FAULT}")
    return sorted(faults)


TODAY = datetime.date(2026, 12, 2)
SAMPLE_READER = "tests/test_sample_reader.py"
WORKFLOW_LINE = 'WORKFLOW = ".github/workflows/x.yml"\n'
UNREGISTERED_READER_SRC = (
    "# hand regex reader without tests/unique_yaml.py\n"
    "import re\n"
    'WORKFLOW = ".github/workflows/x.yml"\n'
    'USES = re.compile(r"^\\s*uses:\\s*(.+)$")\n'
)
CALL_FORMS = (
    "from unique_yaml import load_unique_yaml\nload_unique_yaml(TEXT)\n",
    "from tests.unique_yaml import construct_strict_yaml as strict\nstrict(SRC)\n",
    "import unique_yaml\nunique_yaml.load_unique_yaml(TEXT)\n",
    "import unique_yaml as uy\nuy.construct_strict_yaml(SRC)\n",
    "import tests.unique_yaml\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
    "from tests import unique_yaml\nunique_yaml.load_unique_yaml(TEXT)\n",
    "try:\n    from unique_yaml import load_unique_yaml\n"
    "except ModuleNotFoundError:\n    from tests.unique_yaml import load_unique_yaml\n"
    "load_unique_yaml(TEXT)\n",
    "def read():\n    from unique_yaml import load_unique_yaml\n    return load_unique_yaml(TEXT)\n",
    "class Reader:\n    from unique_yaml import construct_strict_yaml\n    document = construct_strict_yaml(TEXT)\n",
    "try:\n    import unique_yaml\n    unique_yaml.load_unique_yaml(TEXT)\nexcept ValueError:\n    pass\n",
)
IMPORT_ONLY_SRC = "from unique_yaml import load_unique_yaml\n"


def _yml_name(stem: str, suffix: str) -> str:
    """Assemble `stem` + `suffix` at runtime so this test module holds no YAML file constant."""
    return f"{stem}{suffix}"


def _sample_faults(*kinds: str) -> list[str]:
    """Return the sorted SAMPLE_READER faults named by `kinds` ("import" or "names")."""
    texts = {"import": IMPORT_FAULT, "names": NAMES_FAULT}
    return sorted(f"{SAMPLE_READER}: {texts[kind]}" for kind in kinds)


def _row(category: str = "C", entered: datetime.date = TODAY, **overrides: str) -> Exempt:
    """Return an Exempt row for SAMPLE_READER with `category` and `entered`, fields overridden by `overrides`."""
    fields = {"reader": SAMPLE_READER, "rule": RULE_NAME, "reason": "pending move", **overrides}
    return Exempt(category=category, entered=entered, **fields)


class YamlReaderRuleTests(unittest.TestCase):
    """Positive, negative and boundary tests of the unique-yaml-reader rule."""

    def test_repository_modules_match_registry(self) -> None:
        """Replay every tracked Python module against REGISTRY today (green: zero faults; hidden directories and
        this module are read, and this module names no YAML file)."""
        sources = collect_sources(ROOT, tracked_python_files(ROOT))
        self_path = "tests/test_yaml_reader_rule.py"
        self.assertIn(self_path, sources)
        self.assertIn(".config/lefthook/scripts/checkpoint.py", sources)
        facts, faults = _parse_sources({self_path: sources[self_path]})
        self.assertEqual(faults, [])
        self.assertFalse(facts[self_path].names_yaml)
        self.assertEqual(registry_faults(sources, REGISTRY, datetime.date.today()), [])

    def assert_body_faults(self, cases: tuple[tuple[str, tuple[str, ...]], ...]) -> None:
        """Replay each body after a workflow file name with no row and expect the listed fault kinds."""
        for body, kinds in cases:  # bound: len(cases), a fixed tuple of the caller
            with self.subTest(body=body):
                faults = registry_faults({SAMPLE_READER: WORKFLOW_LINE + body}, (), TODAY)
                self.assertEqual(faults, _sample_faults(*kinds))

    def test_unique_yaml_call_forms_pass(self) -> None:
        """Replay each counted import and call form next to a workflow file name, with no row (green)."""
        for form in CALL_FORMS:  # bound: ten forms
            with self.subTest(form=form):
                self.assertEqual(registry_faults({SAMPLE_READER: WORKFLOW_LINE + form}, (), TODAY), [])

    def test_exempt_on_expiry_day_passes(self) -> None:
        """Replay a category C Exempt row on its exact 10-day expiry date (green: zero faults)."""
        faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (_row(),), datetime.date(2026, 12, 12))
        self.assertEqual(faults, [])

    def test_bare_suffix_module_passes(self) -> None:
        """Replay a module naming only the bare suffixes .yaml and .yml, no file name (green: zero faults)."""
        source = 'TEXT_SUFFIXES = {".yaml", ".yml"}\n'
        self.assertEqual(registry_faults({SAMPLE_READER: source}, (), TODAY), [])

    def test_tracked_python_files_lists_hidden_and_deep_files(self) -> None:
        """Replay git ls-files in a scratch repository: hidden, deep and top-level tracked .py files are listed,
        a tracked .txt file and an untracked .py file are not (green)."""
        git = shutil.which("git")
        if git is None:
            self.skipTest("git not on PATH")
        env = dict(git_environment(), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            subprocess.run([git, "-C", tmp, "init", "-q"], env=env, timeout=GIT_TIMEOUT_S, check=True)
            tracked = (".config/hooks/a.py", "tests/t.py", "a/b/c/d/e/f.py", "notes.txt")
            for rel in (*tracked, "untracked.py"):  # bound: five files
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("X = 1\n", encoding="utf-8")
            add = [git, "-C", tmp, "add", "--", *tracked]
            subprocess.run(add, env=env, timeout=GIT_TIMEOUT_S, check=True)
            self.assertEqual(tracked_python_files(root), [".config/hooks/a.py", "a/b/c/d/e/f.py", "tests/t.py"])

    def test_unregistered_reader_is_refused(self) -> None:
        """Replay a regex reader over .github/workflows/x.yml with no row (red: the names fault)."""
        faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (), TODAY)
        self.assertEqual(faults, _sample_faults("names"))

    def test_yaml_and_ruamel_readers_are_refused(self) -> None:
        """Replay a PyYAML reader and a ruamel.yaml reader of a workflow file, which the old oracle rule passed
        (red: the names fault each)."""
        readers = (
            WORKFLOW_LINE + "import yaml\nyaml.safe_load(TEXT)\n",
            WORKFLOW_LINE + "from ruamel.yaml import YAML\n",
        )
        for source in readers:  # bound: two readers
            with self.subTest(source=source):
                self.assertEqual(registry_faults({SAMPLE_READER: source}, (), TODAY), _sample_faults("names"))

    def test_import_without_call_is_refused(self) -> None:
        """Replay an import of tests/unique_yaml.py without a counted call: with a workflow name (red: both faults),
        without one (red: import fault), with a bare reference (red: both faults), with a row (red: import fault),
        and the package form `from tests import unique_yaml` with a workflow name (red: both faults)."""
        with_name = WORKFLOW_LINE + IMPORT_ONLY_SRC
        cases = (
            ({SAMPLE_READER: with_name}, (), _sample_faults("import", "names")),
            ({SAMPLE_READER: IMPORT_ONLY_SRC}, (), _sample_faults("import")),
            ({SAMPLE_READER: with_name + "loader = load_unique_yaml\n"}, (), _sample_faults("import", "names")),
            ({SAMPLE_READER: with_name}, (_row(),), _sample_faults("import")),
            ({SAMPLE_READER: WORKFLOW_LINE + "from tests import unique_yaml\n"}, (), _sample_faults("import", "names")),
        )
        for sources, registry, expected in cases:  # bound: five cases
            with self.subTest(source=sources[SAMPLE_READER], rows=len(registry)):
                self.assertEqual(registry_faults(sources, registry, TODAY), expected)

    def test_lookalike_calls_do_not_count(self) -> None:
        """Replay a same-named local function, a call on another module, an import of another name from
        tests/unique_yaml.py without a call, a call of another reader function imported directly (red: both faults) or
        through the module (red: names fault; the attribute read uses the import), and dotted calls whose root or
        member differs from tests.unique_yaml (red: both faults)."""
        cases = (
            ("def load_unique_yaml(text):\n    return text\nload_unique_yaml(TEXT)\n", ("names",)),
            ("import other\nother.load_unique_yaml(TEXT)\n", ("names",)),
            ("from unique_yaml import YamlSource\n", ("import", "names")),
            ("from unique_yaml import render_decoded_key\nrender_decoded_key(TEXT)\n", ("import", "names")),
            ("import unique_yaml\nunique_yaml.render_decoded_key(TEXT)\n", ("names",)),
            ("import tests.unique_yaml\nother.unique_yaml.load_unique_yaml(TEXT)\n", ("import", "names")),
            ("import tests.unique_yaml\ntests.other.load_unique_yaml(TEXT)\n", ("import", "names")),
        )
        self.assert_body_faults(cases)

    def test_attribute_read_of_the_import_clears_only_the_import_fault(self) -> None:
        """Replay modules that import tests/unique_yaml.py as a module and read one of its attributes without a
        counted call: the import fault goes, the names fault stays without a row (green with no YAML name or with a
        row; red: names fault with a YAML name and no row)."""
        reads = (
            "import unique_yaml\nLIMIT = unique_yaml.MAX_DEPTH\n",
            "import tests.unique_yaml\nLIMIT = tests.unique_yaml.MAX_DEPTH\n",
            "from tests import unique_yaml as uy\nLIMIT = uy.MAX_DEPTH\n",
        )
        for body in reads:  # bound: three bodies
            with self.subTest(body=body):
                self.assertEqual(registry_faults({SAMPLE_READER: body}, (), TODAY), [])
                with_name = {SAMPLE_READER: WORKFLOW_LINE + body}
                self.assertEqual(registry_faults(with_name, (), TODAY), _sample_faults("names"))
                self.assertEqual(registry_faults(with_name, (_row(),), TODAY), [])

    def test_imports_without_an_attribute_read_keep_the_import_fault(self) -> None:
        """Replay imports of tests/unique_yaml.py whose module attributes are never read: a bare import, an
        attribute store, a read on another module or on the tests package, a read through a rebound module name, and
        a `from` import of another name used as a plain name (red: the import fault each, also with a row)."""
        bodies = (
            "import unique_yaml\n",
            "import unique_yaml\nunique_yaml.MAX_DEPTH = 3\n",
            "import unique_yaml\nimport other\nLIMIT = other.MAX_DEPTH\n",
            "import tests.unique_yaml\nLIMIT = tests.MAX_DEPTH\n",
            "import unique_yaml as uy\nuy = None\nLIMIT = uy.MAX_DEPTH\n",
            "from unique_yaml import MAX_DEPTH\nLIMIT = MAX_DEPTH\n",
        )
        for body in bodies:  # bound: six bodies
            with self.subTest(body=body):
                self.assertEqual(registry_faults({SAMPLE_READER: body}, (), TODAY), _sample_faults("import"))
                with_row = {SAMPLE_READER: WORKFLOW_LINE + body}
                self.assertEqual(registry_faults(with_row, (_row(),), TODAY), _sample_faults("import"))

    def test_rebound_loader_names_do_not_count(self) -> None:
        """Expect both faults for conflicting rebindings, including after the call or in another scope.
        Exercise defs, async defs, assignments, deletions, classes, parameters, loop targets and conflicting import
        targets.
        Equivalent import repeats pass in `test_rebinding_that_keeps_the_loader_passes`."""
        imported = "from unique_yaml import load_unique_yaml\n"
        bodies = (
            imported + "def load_unique_yaml(text):\n    return text\nload_unique_yaml(TEXT)\n",
            imported + "async def load_unique_yaml(text):\n    return text\nload_unique_yaml(TEXT)\n",
            imported + "load_unique_yaml = str\nload_unique_yaml(TEXT)\n",
            imported + "import other as load_unique_yaml\nload_unique_yaml(TEXT)\n",
            imported + "from other import load_unique_yaml\nload_unique_yaml(TEXT)\n",
            imported + "class load_unique_yaml:\n    pass\nload_unique_yaml(TEXT)\n",
            imported + "def f(load_unique_yaml):\n    return load_unique_yaml(TEXT)\n",
            imported + "for load_unique_yaml in ():\n    pass\nload_unique_yaml(TEXT)\n",
            imported + "load_unique_yaml(TEXT)\nload_unique_yaml = str\n",
            imported + "del load_unique_yaml\nload_unique_yaml(TEXT)\n",
            imported + "def f(load_unique_yaml):\n    pass\nload_unique_yaml(TEXT)\n",
            "import unique_yaml as uy\nuy = None\nuy.load_unique_yaml(TEXT)\n",
            "import unique_yaml as uy\nimport uy\nuy.load_unique_yaml(TEXT)\n",
            "import tests.unique_yaml\ntests = None\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import unique_yaml as tests\nimport tests.other\ntests.load_unique_yaml(TEXT)\n",
            "from unique_yaml import load_unique_yaml as loader\nimport unique_yaml as loader\nloader(TEXT)\n",
            "import unique_yaml as loader\nfrom unique_yaml import load_unique_yaml as loader\nloader(TEXT)\n",
            "from unique_yaml import load_unique_yaml as f\nfrom unique_yaml import construct_strict_yaml as f\n"
            "f(TEXT)\n",
            "from unique_yaml import load_unique_yaml as f, construct_strict_yaml as f\nf(TEXT)\n",
            "from tests import unique_yaml as loader\nfrom unique_yaml import load_unique_yaml as loader\n"
            "loader.load_unique_yaml(TEXT)\n",
            "from unique_yaml import load_unique_yaml as tests\nimport tests.unique_yaml\ntests(TEXT)\n",
            "import tests.unique_yaml\nfrom unique_yaml import load_unique_yaml as tests\n"
            "tests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import unique_yaml as tests\nimport tests.unique_yaml\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import tests.unique_yaml\nimport tests.unique_yaml as tests\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import tests.unique_yaml\nimport tests.other as tests\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
        )
        for body in bodies:  # bound: twenty-five bodies
            with self.subTest(body=body):
                faults = registry_faults({SAMPLE_READER: WORKFLOW_LINE + body}, (), TODAY)
                self.assertEqual(faults, _sample_faults("import", "names"))

    def test_rebinding_that_keeps_the_loader_passes(self) -> None:
        """Expect zero faults for equivalent function, module and package-root imports, and an unrelated assignment.
        Exercise the package self-alias before and after the dotted reader import."""
        bodies = (
            "from unique_yaml import load_unique_yaml\nfrom tests.unique_yaml import load_unique_yaml\n"
            "load_unique_yaml(TEXT)\n",
            "from unique_yaml import load_unique_yaml as lu\nother = 1\nlu(TEXT)\n",
            "import tests.unique_yaml\nimport tests.other\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import tests.unique_yaml\nimport tests\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import tests.unique_yaml\nimport tests as tests\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "import tests as tests\nimport tests.unique_yaml\ntests.unique_yaml.load_unique_yaml(TEXT)\n",
            "from unique_yaml import load_unique_yaml as loader\n"
            "from tests.unique_yaml import load_unique_yaml as loader\n"
            "loader(TEXT)\n",
            "import unique_yaml as uy\nfrom tests import unique_yaml as uy\nuy.load_unique_yaml(TEXT)\n",
            "import unique_yaml as uy\nimport tests.unique_yaml as uy\nuy.load_unique_yaml(TEXT)\n",
        )
        for body in bodies:  # bound: nine bodies
            with self.subTest(body=body):
                self.assertEqual(registry_faults({SAMPLE_READER: WORKFLOW_LINE + body}, (), TODAY), [])

    def test_star_import_and_attribute_store_limits(self) -> None:
        cases = {
            "reader star": "from unique_yaml import *\nload_unique_yaml(TEXT)\n",
            "unrelated star": "from unique_yaml import load_unique_yaml as loader\nfrom math import *\nloader(TEXT)\n",
            "reader star after alias": (
                "from unique_yaml import load_unique_yaml as loader\nfrom unique_yaml import *\nloader(TEXT)\n"
            ),
            "attribute store": (
                "import tests.unique_yaml\ntests.unique_yaml = None\ntests.unique_yaml.load_unique_yaml(TEXT)\n"
            ),
            "attribute deletion": (
                "import tests.unique_yaml\ndel tests.unique_yaml\ntests.unique_yaml.load_unique_yaml(TEXT)\n"
            ),
        }
        faults = {
            case: registry_faults({SAMPLE_READER: WORKFLOW_LINE + body}, (), TODAY)
            for case, body in cases.items()  # bound: five cases
        }
        self.assertEqual(
            faults,
            {
                "reader star": _sample_faults("import", "names"),
                "unrelated star": [],
                "reader star after alias": [],
                "attribute store": [],
                "attribute deletion": [],
            },
        )

    def test_relative_imports_do_not_count(self) -> None:
        """Replay relative reader imports: alone they count for nothing, beside an absolute import of the same name
        they end its binding in either order (red: the listed faults)."""
        absolute_import = "from tests.unique_yaml import load_unique_yaml as loader\n"
        relative_import = "from .unique_yaml import load_unique_yaml as loader\n"
        cases = (
            ("from .unique_yaml import load_unique_yaml\nload_unique_yaml(TEXT)\n", ("names",)),
            (absolute_import + relative_import + "loader(TEXT)\n", ("import", "names")),
            (relative_import + absolute_import + "loader(TEXT)\n", ("import", "names")),
        )
        self.assert_body_faults(cases)

    def test_expired_exempt_row_is_refused(self) -> None:
        """Replay a category C Exempt row one day past its 10-day expiry (red: one expired fault)."""
        faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (_row(),), datetime.date(2026, 12, 13))
        self.assertEqual(faults, [f"{SAMPLE_READER}: exempt row expired on 2026-12-12 (today is 2026-12-13)"])

    def test_duplicate_and_stale_rows_are_refused(self) -> None:
        """Replay a duplicate row and rows for a missing module, a module naming no YAML file and a module calling
        tests/unique_yaml.py (red: one fault each)."""
        row = _row()
        cases = (
            ({SAMPLE_READER: UNREGISTERED_READER_SRC}, (row, row), "duplicate registry row"),
            ({}, (row,), "stale registry row (does not exist)"),
            ({SAMPLE_READER: "X = 1\n"}, (row,), "stale registry row (names no YAML file)"),
            ({SAMPLE_READER: WORKFLOW_LINE + CALL_FORMS[0]}, (row,), "stale registry row (calls tests/unique_yaml.py)"),
        )
        for sources, registry, fault in cases:  # bound: four cases
            with self.subTest(fault=fault):
                self.assertEqual(registry_faults(sources, registry, TODAY), [f"{SAMPLE_READER}: {fault}"])

    def test_exempt_category_a_empty_reason_bad_rule_and_future_date_are_refused(self) -> None:
        """Replay Exempt rows with category A, empty reason, bad rule or future entered date (red: one fault each)."""
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC}
        cases = (
            (_row(category="A"), "unsupported exempt category 'A'"),
            (_row(reason=""), "exempt reason is empty"),
            (_row(reason="   "), "exempt reason is empty"),
            (_row(rule="other"), f"exempt rule must be {RULE_NAME!r}, got 'other'"),
            (_row(entered=datetime.date(2026, 12, 3)), "exempt entered 2026-12-03 is after today 2026-12-02"),
        )
        for row, fault in cases:  # bound: five cases
            with self.subTest(row=row):
                self.assertEqual(registry_faults(sources, (row,), TODAY), [f"{SAMPLE_READER}: {fault}"])

    def test_non_exempt_registry_entry_is_refused(self) -> None:
        """Replay a registry entry that is a plain tuple, the shape of a removed Oracle row (red: one fault)."""
        faults = registry_faults({}, (("tests/x.py", "oracle"),), TODAY)  # type: ignore[arg-type]
        self.assertEqual(faults, ["registry[0]: expected Exempt, got tuple"])

    def test_exempt_category_boundaries(self) -> None:
        """Replay Exempt categories B (+3d), C (+10d) and D (+120d) at expiry and expiry + 1 day (boundary)."""
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC}
        for category, days in sorted(EXEMPT_DAYS.items()):  # bound: three categories
            row = _row(category=category)
            expiry = TODAY + datetime.timedelta(days=days)
            with self.subTest(category=category, phase="at_expiry"):
                self.assertEqual(registry_faults(sources, (row,), expiry), [])
            with self.subTest(category=category, phase="after_expiry"):
                after = expiry + datetime.timedelta(days=1)
                self.assertEqual(
                    registry_faults(sources, (row,), after),
                    [f"{SAMPLE_READER}: exempt row expired on {expiry} (today is {after})"],
                )

    def test_yaml_filename_regex_boundaries(self) -> None:
        """Replay YAML_FILE_RE on a.yml, dir/x.yaml, the hidden .standards.yaml and dir/.h.yml, the non-ASCII
        \u00fcber.yml, then .yml, x.yml.bak, X-1.YML, a b.yml and a.yml plus newline (boundary).

        `X-1.YML` is not a YAML file name because `YAML_FILE_RE` matching is case-sensitive on `.yml`/`.yaml`; a bare
        suffix and a name with a space are not file names either."""
        matched_names = (
            _yml_name("a", ".yml"),
            _yml_name("dir/x", ".yaml"),
            _yml_name(".standards", ".yaml"),
            _yml_name("dir/.h", ".yml"),
            _yml_name("\u00fcber", ".yml"),
        )
        rejected_names = (".yml", "x.yml.bak", "X-1.YML", _yml_name("a b", ".yml"), _yml_name("a", ".yml\n"))
        for name in (*matched_names, *rejected_names):  # bound: ten names
            matched = name in matched_names
            with self.subTest(name=name):
                self.assertEqual(YAML_FILE_RE.fullmatch(name) is not None, matched)
                faults = registry_faults({SAMPLE_READER: f"TARGET = {name!r}\n"}, (), TODAY)
                self.assertEqual(faults, _sample_faults("names") if matched else [])

    def test_tracked_python_files_cap(self) -> None:
        """Replay a fake git run listing MAX_FILES names (boundary: all returned) and MAX_FILES + 1 names (red:
        ValueError); the run receives timeout=30 and check=True."""
        calls: list[dict[str, object]] = []

        def fake_run(count: int):
            def run(args: list[str], **kwargs: object) -> object:
                calls.append(kwargs)
                stdout = b"\0".join(f"m{i}.py".encode() for i in range(count)) + b"\0"
                return subprocess.CompletedProcess(args, 0, stdout=stdout)

            return run

        self.assertEqual(len(tracked_python_files(ROOT, run=fake_run(MAX_FILES))), MAX_FILES)
        with self.assertRaises(ValueError):
            tracked_python_files(ROOT, run=fake_run(MAX_FILES + 1))
        for kwargs in calls:  # bound: two calls
            self.assertEqual((kwargs["timeout"], kwargs["check"]), (30, True))

    def test_collect_sources_refuses_symlink_and_oversize(self) -> None:
        """Replay a symlinked module and a module of MAX_SOURCE_BYTES + 1 bytes (red: ValueError each), a module of
        exactly MAX_SOURCE_BYTES bytes (boundary: read) and the ineligible path ../x.py (skipped)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "target.py").write_text("X = 1\n", encoding="utf-8")
            (root / "link.py").symlink_to(root / "target.py")
            (root / "big.py").write_bytes(b"#" + b" " * MAX_SOURCE_BYTES)
            (root / "exact.py").write_bytes(b"#" + b" " * (MAX_SOURCE_BYTES - 1))
            for rel in ("link.py", "big.py"):  # bound: two refused files
                with self.subTest(rel=rel), self.assertRaises(ValueError):
                    collect_sources(root, [rel])
            sources = collect_sources(root, ["exact.py", "../x.py"])
            self.assertEqual(list(sources), ["exact.py"])
            self.assertEqual(len(sources["exact.py"]), MAX_SOURCE_BYTES)


if __name__ == "__main__":
    unittest.main()

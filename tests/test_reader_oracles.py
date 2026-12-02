# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""AST-based registry check ensuring every hand-written YAML reader has a PyYAML oracle or MEL exemption.

Pull requests 25 and 32 each caught a hand-written regex reader over workflow YAML whose hand-picked tests missed
YAML tags, anchors, and `uses:` text inside scalars or comments. This module inspects Python sources under
`tests/*.py` (top level) and `tools/**/*.py` (at most 4 directory levels, at most 500 files in total) via `ast`
without importing or executing them. Any module whose AST holds a `str` constant matching a YAML file name and that
imports neither `yaml` nor `ruamel` must appear once in `REGISTRY` as an `Oracle` row (backed by a module that
imports `yaml`, calls a PyYAML loader on `yaml`, and imports the reader) or a non-expired `Exempt` row under MEL
category B, C, or D.
"""

from __future__ import annotations

import ast
import collections.abc
import datetime
import itertools
import pathlib
import re
import tempfile
import unittest
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
YAML_FILE_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*\.ya?ml")
YAML_LIBRARIES = frozenset({"yaml", "ruamel"})
YAML_LOADERS = frozenset({
    "safe_load",
    "safe_load_all",
    "load",
    "compose",
    "compose_all",
    "parse",
    "scan",
})
EXEMPT_DAYS = {"B": 3, "C": 10, "D": 120}
RULE_NAME = "reader-oracle"
MAX_TOOLS_LEVELS = 4
MAX_FILES = 500
MAX_DIRS = 500
MAX_DIR_ENTRIES = 2000
MAX_SOURCE_BYTES = 1024 * 1024
MAX_AST_NODES = 200_000


class Oracle(NamedTuple):
    """Registry row pairing a hand YAML reader module with its PyYAML oracle module."""

    reader: str
    oracle: str


class Exempt(NamedTuple):
    """Time-bounded MEL exemption row for a hand YAML reader module without an oracle."""

    reader: str
    rule: str
    reason: str
    category: str
    entered: datetime.date


RegistryRow = Oracle | Exempt

REGISTRY: tuple[RegistryRow, ...] = (
    Oracle(
        reader="tests/test_workflow_pins.py",
        oracle="tests/test_pin_oracle.py",
    ),
    Exempt(
        reader="tests/test_pr_body_check.py",
        rule=RULE_NAME,
        reason="missing PyYAML oracle for pr_body_workflow_faults workflow reader",
        category="C",
        entered=datetime.date(2026, 12, 2),
    ),
    Exempt(
        reader="tests/test_required_triggers.py",
        rule=RULE_NAME,
        reason="oracle tests/test_group_oracle.py in open pull request 42",
        category="C",
        entered=datetime.date(2026, 12, 2),
    ),
    Exempt(
        reader="tests/test_secret_scope.py",
        rule=RULE_NAME,
        reason="missing PyYAML oracle for secrets_workflow_faults workflow reader",
        category="C",
        entered=datetime.date(2026, 12, 2),
    ),
)


def _is_eligible_path(rel_path: str) -> bool:
    """Return whether `rel_path` names a top-level `tests/*.py` or `tools/**/*.py` within 4 levels."""
    if not rel_path or rel_path.startswith("/") or "\\" in rel_path or "//" in rel_path:
        return False
    parts = pathlib.PurePosixPath(rel_path).parts
    if any(part in ("", ".", "..") for part in parts):
        return False
    leaf = parts[-1]
    if not leaf.endswith(".py") or leaf == ".py":
        return False
    if parts[0] == "tests":
        return len(parts) == 2
    if parts[0] == "tools":
        return 2 <= len(parts) <= MAX_TOOLS_LEVELS + 1
    return False


def _read_python_source(path: pathlib.Path, rel: str) -> str:
    """Read UTF-8 Python source from regular file `path`, enforcing `MAX_SOURCE_BYTES`."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{rel}: not a regular file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError(f"{rel}: exceeds {MAX_SOURCE_BYTES} bytes")
    return raw.decode("utf-8")


def _sorted_entries(directory: pathlib.Path) -> list[pathlib.Path]:
    """Return sorted directory entries up to `MAX_DIR_ENTRIES`, raising above the cap."""
    entries = list(itertools.islice(directory.iterdir(), MAX_DIR_ENTRIES + 1))
    if len(entries) > MAX_DIR_ENTRIES:
        raise ValueError(f"{directory}: exceeds {MAX_DIR_ENTRIES} entries")
    return sorted(entries, key=lambda item: item.name)


def _record_source(root: pathlib.Path, entry: pathlib.Path, sources: dict[str, str]) -> None:
    """Read `entry` into `sources` keyed by POSIX relative path, enforcing `MAX_FILES`."""
    if len(sources) >= MAX_FILES:
        raise ValueError(f"{root}: exceeds {MAX_FILES} Python files")
    rel = entry.relative_to(root).as_posix()
    sources[rel] = _read_python_source(entry, rel)


def _collect_tools_sources(root: pathlib.Path, tools_dir: pathlib.Path, sources: dict[str, str]) -> None:
    """Walk `tools_dir` iteratively up to `MAX_TOOLS_LEVELS` directory levels into `sources`."""
    queue: list[tuple[pathlib.Path, int]] = [(tools_dir, 1)]
    cursor = 0
    for _ in range(MAX_DIRS):
        if cursor >= len(queue):
            return
        current, level = queue[cursor]
        cursor += 1
        for entry in _sorted_entries(current):
            if entry.name == "__pycache__" or (entry.name.startswith(".") and entry.is_dir()):
                continue
            if entry.is_dir() and not entry.is_symlink():
                if level < MAX_TOOLS_LEVELS:
                    if len(queue) >= MAX_DIRS:
                        raise ValueError(f"{tools_dir}: exceeds {MAX_DIRS} directories")
                    queue.append((entry, level + 1))
            elif entry.name.endswith(".py") and entry.name != ".py":
                _record_source(root, entry, sources)
    if cursor < len(queue):
        raise ValueError(f"{tools_dir}: exceeds {MAX_DIRS} directories")


def collect_sources(root: pathlib.Path = ROOT) -> dict[str, str]:
    """Collect Python source texts under top-level `tests/` and bounded `tools/` from `root`."""
    sources: dict[str, str] = {}
    tests_dir = root / "tests"
    if tests_dir.is_dir() and not tests_dir.is_symlink():
        for entry in _sorted_entries(tests_dir):
            if entry.is_dir() and not entry.is_symlink():
                continue
            if entry.name.endswith(".py") and entry.name != ".py":
                _record_source(root, entry, sources)
    tools_dir = root / "tools"
    if tools_dir.is_dir() and not tools_dir.is_symlink():
        _collect_tools_sources(root, tools_dir, sources)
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


def _is_yaml_lib_name(module_name: str) -> bool:
    """Return whether dotted `module_name` belongs to top-level `yaml` or `ruamel`."""
    return module_name.partition(".")[0] in YAML_LIBRARIES


def _imports_yaml_library(nodes: list[ast.AST]) -> bool:
    """Return whether `nodes` import `yaml` or `ruamel` via absolute `import` or `from ... import`."""
    for node in nodes:
        if isinstance(node, ast.Import):
            if any(_is_yaml_lib_name(alias.name) for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module is not None and _is_yaml_lib_name(node.module):
                return True
    return False


def is_yaml_reader(source: str, path: str = "<memory>") -> bool:
    """Return whether Python `source` names a YAML file constant without importing a YAML library."""
    nodes = _ast_nodes(ast.parse(source, filename=path), path)
    return _has_yaml_filename(nodes) and not _imports_yaml_library(nodes)


def _imports_yaml_module(nodes: list[ast.AST]) -> bool:
    """Return whether `nodes` bind `yaml` via `import yaml` (or `import yaml.<submodule>`)."""
    for node in nodes:
        if not isinstance(node, ast.Import):
            continue
        for alias in node.names:
            if alias.name == "yaml" and alias.asname in (None, "yaml"):
                return True
            if alias.name.startswith("yaml.") and alias.asname is None:
                return True
    return False


def _calls_yaml_loader(nodes: list[ast.AST]) -> bool:
    """Return whether `nodes` contain an attribute call `yaml.<loader>(...)` from `YAML_LOADERS`."""
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "yaml"
            and func.attr in YAML_LOADERS
        ):
            return True
    return False


def _imports_reader(nodes: list[ast.AST], reader_path: str) -> bool:
    """Return whether `nodes` import the `tests/<stem>.py` reader module in one of the 5 allowed forms."""
    pure = pathlib.PurePosixPath(reader_path)
    if pure.parent != pathlib.PurePosixPath("tests"):
        return False
    stem = pure.stem
    qualified = f"tests.{stem}"
    for node in nodes:
        if isinstance(node, ast.Import):
            if any(alias.name in (stem, qualified) for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module == "tests" and any(alias.name == stem for alias in node.names):
                return True
            if node.module in (stem, qualified) and bool(node.names):
                return True
    return False


def _oracle_faults(row: Oracle, parsed: dict[str, list[ast.AST]], sources: dict[str, str]) -> list[str]:
    """Return faults for one `Oracle` row against `sources` and pre-parsed AST node lists."""
    if row.oracle not in sources or not _is_eligible_path(row.oracle):
        return [f"{row.reader}: oracle {row.oracle} does not exist"]
    if row.oracle not in parsed:
        return []
    oracle_nodes = parsed[row.oracle]
    faults: list[str] = []
    if not _imports_yaml_module(oracle_nodes):
        faults.append(f"{row.reader}: oracle {row.oracle} does not import yaml")
    if not _calls_yaml_loader(oracle_nodes):
        faults.append(f"{row.reader}: oracle {row.oracle} calls no PyYAML loader on yaml")
    if not _imports_reader(oracle_nodes, row.reader):
        faults.append(f"{row.reader}: oracle {row.oracle} does not import {row.reader}")
    return faults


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


def _parse_sources(sources: dict[str, str]) -> tuple[dict[str, list[ast.AST]], set[str], list[str]]:
    """Parse eligible `sources` entries into AST node lists and identify hand YAML readers."""
    if len(sources) > MAX_FILES:
        raise ValueError(f"sources count {len(sources)} exceeds {MAX_FILES}")
    parsed: dict[str, list[ast.AST]] = {}
    readers: set[str] = set()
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
        parsed[path] = nodes
        if _has_yaml_filename(nodes) and not _imports_yaml_library(nodes):
            readers.add(path)
    return parsed, readers, faults


def _row_faults(
    row: object,
    index: int,
    readers: set[str],
    parsed: dict[str, list[ast.AST]],
    sources: dict[str, str],
    seen: set[str],
    today: datetime.date,
) -> list[str]:
    """Validate one `registry[index]` entry against `readers`, `parsed` and `today`."""
    if not isinstance(row, (Oracle, Exempt)):
        return [f"registry[{index}]: expected Oracle or Exempt, got {type(row).__name__}"]
    if row.reader in seen:
        return [f"{row.reader}: duplicate registry row"]
    seen.add(row.reader)
    if row.reader not in readers:
        why = "does not exist" if row.reader not in sources else "is not a hand YAML reader"
        return [f"{row.reader}: stale registry row ({why})"]
    if isinstance(row, Oracle):
        return _oracle_faults(row, parsed, sources)
    return _exempt_faults(row, today)


def registry_faults(
    sources: dict[str, str],
    registry: collections.abc.Sequence[RegistryRow],
    today: datetime.date,
) -> list[str]:
    """Return sorted fault messages for `sources` and `registry` evaluated on `today`."""
    if not isinstance(today, datetime.date) or isinstance(today, datetime.datetime):
        raise TypeError("today must be a datetime.date")
    if len(registry) > MAX_FILES:
        raise ValueError(f"registry count {len(registry)} exceeds {MAX_FILES}")
    parsed, readers, faults = _parse_sources(sources)
    seen: set[str] = set()
    for index, row in enumerate(registry):
        faults.extend(_row_faults(row, index, readers, parsed, sources, seen, today))
    for path in sorted(readers - seen):
        faults.append(f"{path}: hand YAML reader without oracle or exemption")
    return sorted(faults)


TODAY = datetime.date(2026, 12, 2)
SAMPLE_READER = "tests/test_sample_reader.py"
SAMPLE_ORACLE = "tests/test_sample_oracle.py"
UNREGISTERED_READER_SRC = (
    "# hand regex reader without import yaml\n"
    "import re\n"
    'WORKFLOW = ".github/workflows/x.yml"\n'
    'USES = re.compile(r"^\\s*uses:\\s*(.+)$")\n'
)
VALID_ORACLE_SRC = (
    "import yaml\n"
    "import test_sample_reader\n"
    'yaml.safe_load("on: push\\n")\n'
)


def _yml_name(stem: str, suffix: str) -> str:
    """Assemble `stem` + `suffix` at runtime so this test module holds no YAML file constant."""
    return f"{stem}{suffix}"


class ReaderOracleTests(unittest.TestCase):
    """Positive, negative and boundary tests for hand-written YAML reader oracle enforcement."""

    def test_repository_readers_match_registry(self) -> None:
        """Replay real repository sources against REGISTRY today (green: zero faults, self excluded)."""
        sources = collect_sources(ROOT)
        self.assertIn("tests/test_reader_oracles.py", sources)
        self.assertFalse(is_yaml_reader(sources["tests/test_reader_oracles.py"], "tests/test_reader_oracles.py"))
        self.assertTrue(REGISTRY)
        self.assertEqual(registry_faults(sources, REGISTRY, datetime.date.today()), [])

    def test_unregistered_reader_is_refused(self) -> None:
        """Replay an unregistered regex reader over .github/workflows/x.yml (red: one unregistered fault)."""
        faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (), TODAY)
        self.assertEqual(faults, [f"{SAMPLE_READER}: hand YAML reader without oracle or exemption"])

    def test_oracle_without_yaml_import_is_refused(self) -> None:
        """Replay a registered Oracle whose source lacks AST import yaml despite comments (red: missing-yaml fault)."""
        oracle_src = (
            "# forgets import yaml in code\n"
            "import test_sample_reader\n"
            'yaml.safe_load("on: push\\n")\n'
        )
        row = Oracle(reader=SAMPLE_READER, oracle=SAMPLE_ORACLE)
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: oracle_src}
        self.assertEqual(
            registry_faults(sources, (row,), TODAY),
            [f"{SAMPLE_READER}: oracle {SAMPLE_ORACLE} does not import yaml"],
        )
        comment_only = "# import yaml only in comment\nimport test_sample_reader\n"
        self.assertEqual(
            registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: comment_only}, (row,), TODAY),
            [
                f"{SAMPLE_READER}: oracle {SAMPLE_ORACLE} calls no PyYAML loader on yaml",
                f"{SAMPLE_READER}: oracle {SAMPLE_ORACLE} does not import yaml",
            ],
        )

    def test_oracle_without_reader_import_is_refused(self) -> None:
        """Replay a registered Oracle that imports yaml and loads YAML without importing its reader (red: one fault)."""
        oracle_src = 'import yaml\nyaml.safe_load("on: push\\n")\n'
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: oracle_src}
        row = Oracle(reader=SAMPLE_READER, oracle=SAMPLE_ORACLE)
        faults = registry_faults(sources, (row,), TODAY)
        self.assertEqual(faults, [f"{SAMPLE_READER}: oracle {SAMPLE_ORACLE} does not import {SAMPLE_READER}"])

    def test_oracle_calling_only_yaml_dump_is_refused(self) -> None:
        """Replay a registered Oracle whose only yaml call is yaml.dump or non-call access (red: one fault each)."""
        bad_oracles = (
            "import yaml\nimport test_sample_reader\nyaml.dump({'on': 'push'})\n",
            "import yaml\nimport test_sample_reader\nloader = yaml.safe_load\n",
            'import yaml\nimport test_sample_reader\nother.safe_load("on: push\\n")\n',
        )
        row = Oracle(reader=SAMPLE_READER, oracle=SAMPLE_ORACLE)
        expected = [f"{SAMPLE_READER}: oracle {SAMPLE_ORACLE} calls no PyYAML loader on yaml"]
        for oracle_src in bad_oracles:
            with self.subTest(oracle_src=oracle_src):
                sources = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: oracle_src}
                self.assertEqual(registry_faults(sources, (row,), TODAY), expected)

    def test_missing_oracle_module_is_refused(self) -> None:
        """Replay a registered Oracle whose oracle module does not exist in sources (red: one fault)."""
        row = Oracle(reader=SAMPLE_READER, oracle=SAMPLE_ORACLE)
        faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (row,), TODAY)
        self.assertEqual(faults, [f"{SAMPLE_READER}: oracle {SAMPLE_ORACLE} does not exist"])

    def test_expired_exempt_row_is_refused(self) -> None:
        """Replay a category C Exempt row one day past its 10-day expiry (red: one expired fault)."""
        row = Exempt(reader=SAMPLE_READER, rule=RULE_NAME, reason="pending oracle", category="C", entered=TODAY)
        faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (row,), datetime.date(2026, 12, 13))
        self.assertEqual(faults, [f"{SAMPLE_READER}: exempt row expired on 2026-12-12 (today is 2026-12-13)"])

    def test_duplicate_and_stale_rows_are_refused(self) -> None:
        """Replay duplicate reader rows and stale missing or non-reader rows (red: one fault per case)."""
        row = Exempt(reader=SAMPLE_READER, rule=RULE_NAME, reason="pending oracle", category="C", entered=TODAY)
        dup_faults = registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (row, row), TODAY)
        self.assertEqual(dup_faults, [f"{SAMPLE_READER}: duplicate registry row"])

        missing_faults = registry_faults({}, (row,), TODAY)
        self.assertEqual(missing_faults, [f"{SAMPLE_READER}: stale registry row (does not exist)"])

        non_reader_faults = registry_faults({SAMPLE_READER: "VALUE = 1\n"}, (row,), TODAY)
        self.assertEqual(non_reader_faults, [f"{SAMPLE_READER}: stale registry row (is not a hand YAML reader)"])

    def test_exempt_category_a_empty_reason_bad_rule_and_future_date_are_refused(self) -> None:
        """Replay Exempt rows with category A, empty reason, bad rule or future entered date (red: one fault each)."""
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC}
        cases = (
            (
                Exempt(reader=SAMPLE_READER, rule=RULE_NAME, reason="stated", category="A", entered=TODAY),
                f"{SAMPLE_READER}: unsupported exempt category 'A'",
            ),
            (
                Exempt(reader=SAMPLE_READER, rule=RULE_NAME, reason="", category="C", entered=TODAY),
                f"{SAMPLE_READER}: exempt reason is empty",
            ),
            (
                Exempt(reader=SAMPLE_READER, rule=RULE_NAME, reason="   ", category="C", entered=TODAY),
                f"{SAMPLE_READER}: exempt reason is empty",
            ),
            (
                Exempt(reader=SAMPLE_READER, rule="other", reason="pending", category="C", entered=TODAY),
                f"{SAMPLE_READER}: exempt rule must be 'reader-oracle', got 'other'",
            ),
            (
                Exempt(
                    reader=SAMPLE_READER,
                    rule=RULE_NAME,
                    reason="pending",
                    category="C",
                    entered=datetime.date(2026, 12, 3),
                ),
                f"{SAMPLE_READER}: exempt entered 2026-12-03 is after today 2026-12-02",
            ),
        )
        for row, expected in cases:
            with self.subTest(row=row):
                self.assertEqual(registry_faults(sources, (row,), TODAY), [expected])

    def test_registered_reader_with_valid_oracle_passes(self) -> None:
        """Replay the planted reader with valid PyYAML loaders and all 5 reader import shapes (green: zero faults)."""
        row = Oracle(reader=SAMPLE_READER, oracle=SAMPLE_ORACLE)
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: VALID_ORACLE_SRC}
        self.assertEqual(registry_faults(sources, (row,), TODAY), [])

        for loader in sorted(YAML_LOADERS):
            with self.subTest(loader=loader):
                oracle_src = f'import yaml\nimport test_sample_reader\nyaml.{loader}("on: push\\n")\n'
                pair = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: oracle_src}
                self.assertEqual(registry_faults(pair, (row,), TODAY), [])

        reader_imports = (
            "import test_sample_reader",
            "import tests.test_sample_reader",
            "from tests import test_sample_reader",
            "from tests.test_sample_reader import WORKFLOW",
            "from test_sample_reader import WORKFLOW",
        )
        for imp in reader_imports:
            with self.subTest(reader_import=imp):
                oracle_src = f'import yaml\n{imp}\nyaml.safe_load("on: push\\n")\n'
                pair = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: oracle_src}
                self.assertEqual(registry_faults(pair, (row,), TODAY), [])

    def test_oracle_try_except_from_tests_import_passes(self) -> None:
        """Replay from tests import <stem> inside try/except ModuleNotFoundError as in test_pin_oracle (green)."""
        oracle_try = (
            "import yaml\n"
            "try:\n"
            "    from tests import test_sample_reader\n"
            "except ModuleNotFoundError:\n"
            "    test_sample_reader = None\n"
            'yaml.safe_load_all("on: push\\n")\n'
        )
        oracle_fallback = (
            "import yaml\n"
            "try:\n"
            "    import other_helper\n"
            "except ModuleNotFoundError:\n"
            "    from tests import test_sample_reader\n"
            'yaml.safe_load_all("on: push\\n")\n'
        )
        row = Oracle(reader=SAMPLE_READER, oracle=SAMPLE_ORACLE)
        for oracle_src in (oracle_try, oracle_fallback):
            with self.subTest(oracle_src=oracle_src):
                sources = {SAMPLE_READER: UNREGISTERED_READER_SRC, SAMPLE_ORACLE: oracle_src}
                self.assertEqual(registry_faults(sources, (row,), TODAY), [])

    def test_exempt_on_expiry_day_passes(self) -> None:
        """Replay a category C Exempt row on its exact 10-day expiry date (green: zero faults)."""
        row = Exempt(reader=SAMPLE_READER, rule=RULE_NAME, reason="pending oracle", category="C", entered=TODAY)
        self.assertEqual(
            registry_faults({SAMPLE_READER: UNREGISTERED_READER_SRC}, (row,), datetime.date(2026, 12, 12)),
            [],
        )

    def test_bare_suffix_and_yaml_importing_modules_pass_unregistered(self) -> None:
        """Replay modules naming only bare .yml/.yaml suffixes or importing yaml/ruamel (green: zero faults)."""
        bare_suffix_src = 'TEXT_SUFFIXES = {".yaml", ".yml"}\n'
        self.assertEqual(registry_faults({SAMPLE_READER: bare_suffix_src}, (), TODAY), [])

        yaml_imports = (
            "import yaml",
            "import yaml as y",
            "from yaml import safe_load",
            "import ruamel.yaml",
            "from ruamel import yaml",
            "from ruamel.yaml import YAML",
        )
        for imp in yaml_imports:
            with self.subTest(yaml_import=imp):
                src = f'{imp}\nWORKFLOW = ".github/workflows/x.yml"\n'
                self.assertEqual(registry_faults({SAMPLE_READER: src}, (), TODAY), [])

        rel_import_src = 'from . import yaml\nWORKFLOW = ".github/workflows/x.yml"\n'
        self.assertEqual(
            registry_faults({"tools/pkg/reader.py": rel_import_src}, (), TODAY),
            ["tools/pkg/reader.py: hand YAML reader without oracle or exemption"],
        )

    def test_exempt_category_boundaries(self) -> None:
        """Replay Exempt categories B (+3d), C (+10d) and D (+120d) at expiry and expiry + 1 day (boundary)."""
        sources = {SAMPLE_READER: UNREGISTERED_READER_SRC}
        for category, days in sorted(EXEMPT_DAYS.items()):
            row = Exempt(
                reader=SAMPLE_READER,
                rule=RULE_NAME,
                reason="bounded exemption",
                category=category,
                entered=TODAY,
            )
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
        """Replay YAML_FILE_RE on a.yml, .yml, dir/x.yaml, x.yml.bak and case-sensitive X-1.YML (boundary).

        `X-1.YML` is not a reader name because `YAML_FILE_RE` matching is case-sensitive on `.yml`/`.yaml`.
        """
        matched_names = (_yml_name("a", ".yml"), _yml_name("dir/x", ".yaml"))
        rejected_names = (".yml", "x.yml.bak", "X-1.YML", _yml_name("a", ".yml\n"))
        for valid_name in matched_names:
            with self.subTest(valid_name=valid_name):
                self.assertIsNotNone(YAML_FILE_RE.fullmatch(valid_name))
                self.assertTrue(is_yaml_reader(f"TARGET = {valid_name!r}\n"))
        for invalid_name in rejected_names:
            with self.subTest(invalid_name=invalid_name):
                self.assertIsNone(YAML_FILE_RE.fullmatch(invalid_name))
                self.assertFalse(is_yaml_reader(f"TARGET = {invalid_name!r}\n"))

    def test_collect_sources_depth_and_file_count_boundaries(self) -> None:
        """Replay collect_sources across top-level tests/, 4-level tools/ depth and the 500-file cap (boundary)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tests" / "nested").mkdir(parents=True)
            (root / "tests" / "top.py").write_text("X = 1\n", encoding="utf-8")
            (root / "tests" / "nested" / "ignored.py").write_text("X = 2\n", encoding="utf-8")
            (root / "tools" / "a" / "b" / "c" / "d").mkdir(parents=True)
            (root / "tools" / "l1.py").write_text("X = 1\n", encoding="utf-8")
            (root / "tools" / "a" / "l2.py").write_text("X = 2\n", encoding="utf-8")
            (root / "tools" / "a" / "b" / "l3.py").write_text("X = 3\n", encoding="utf-8")
            (root / "tools" / "a" / "b" / "c" / "l4.py").write_text("X = 4\n", encoding="utf-8")
            (root / "tools" / "a" / "b" / "c" / "d" / "l5.py").write_text("X = 5\n", encoding="utf-8")
            collected = collect_sources(root)
            self.assertEqual(
                sorted(collected),
                [
                    "tests/top.py",
                    "tools/a/b/c/l4.py",
                    "tools/a/b/l3.py",
                    "tools/a/l2.py",
                    "tools/l1.py",
                ],
            )
        with tempfile.TemporaryDirectory() as cap_tmp:
            cap_root = pathlib.Path(cap_tmp)
            (cap_root / "tests").mkdir()
            for index in range(MAX_FILES):
                (cap_root / "tests" / f"m_{index:03d}.py").write_text("X = 1\n", encoding="utf-8")
            self.assertEqual(len(collect_sources(cap_root)), MAX_FILES)
            (cap_root / "tests" / "m_overflow.py").write_text("X = 1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                collect_sources(cap_root)


if __name__ == "__main__":
    unittest.main()

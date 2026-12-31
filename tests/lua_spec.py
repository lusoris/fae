# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run a Lua spec under each installed Lua 5.1 runtime and prove it fails on planted defects.

A test module subclasses ``LuaSpecCase`` and sets ``SPEC`` (the spec under
``tests/lua``), ``MODULES`` (the module paths the spec takes as arguments, in
order), ``MUTATED`` (the module the mutants change), ``MUTANTS`` and ``MUTANT_CASES``. Import this
module as ``import lua_spec``, so unittest does not also collect the base class.
Use ``Lua54SpecCase`` and set ``LUA54_MUTANTS`` for additional integer-subtype checks on Lua 5.4.

Planted-defect runs go side by side in separate directories, with at most four workers
and no more than the available processors. Results are checked in mutant table order.

Only BULLSHIFT_LUA_REQUIRED=1 turns missing-runtime skips into failures. It requires lua5.1 and luajit
for every spec and lua5.4 for Lua54SpecCase. Unset or any other value keeps the skips and runs
the installed runtimes.
"""

from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
from typing import NoReturn
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUN_SECONDS = 60
MAX_MUTANT_WORKERS = 4
RUNTIMES = ("lua5.1", "luajit")
NO_RUNTIME = "no Lua 5.1 runtime (lua5.1 or luajit) is installed"


def available_processors() -> int:
    """Use process affinity where available, including on Python before 3.13, and one CPU if unknown."""
    if hasattr(os, "process_cpu_count"):
        return os.process_cpu_count() or 1
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0)) or 1
    return os.cpu_count() or 1


def lua_required() -> bool:
    """Only BULLSHIFT_LUA_REQUIRED=1 turns skips into failures. Unset and other values keep skips."""
    return os.environ.get("BULLSHIFT_LUA_REQUIRED") == "1"


def missing_runtime(case: unittest.TestCase, reason: str) -> NoReturn:
    """Fail with the reason for BULLSHIFT_LUA_REQUIRED=1, or skip with it when unset or set to any other value."""
    if lua_required():
        case.fail(f"{reason} (BULLSHIFT_LUA_REQUIRED=1)")
    case.skipTest(reason)


def run_spec(runtime: str, spec: pathlib.Path, modules: list[pathlib.Path]) -> subprocess.CompletedProcess[str]:
    """Run ``spec`` with ``modules`` as its arguments and return the finished process."""
    return subprocess.run(
        [runtime, str(spec), *map(str, modules)], capture_output=True, text=True, timeout=RUN_SECONDS, check=False
    )


def spec_cases(spec: pathlib.Path) -> set[str]:
    """Return the names of the cases ``spec`` defines with ``case("name", function()``.

    The ``function()`` may start the next line: a long case name wraps there to keep the line length.
    """
    return set(re.findall(r'(?m)^case\("([^"\n]+)",\s*function\(\)', spec.read_text(encoding="utf-8")))


def installed_runtimes() -> list[str]:
    """Return the installed Lua 5.1 runtimes, in the order of RUNTIMES."""
    return [name for name in RUNTIMES if shutil.which(name)]


class LuaSpecCase(unittest.TestCase):
    """The spec passes on the modules, fails on every planted defect, and fails when a module is missing."""

    SPEC: pathlib.Path
    MODULES: tuple[pathlib.Path, ...]
    MUTATED: pathlib.Path
    # Each mutant plants one defect the spec must catch: (name, original text, replacement).
    MUTANTS: tuple[tuple[str, str, str], ...]
    LUA54_MUTANTS: tuple[tuple[str, str, str], ...] = ()
    # The spec case each mutant must fail, by mutant name; a failure of another case alone does not catch it.
    MUTANT_CASES: dict[str, str]

    def modules_with(self, replacement: pathlib.Path) -> list[pathlib.Path]:
        """Return MODULES with MUTATED swapped for ``replacement``."""
        self.assertIn(self.MUTATED, self.MODULES)
        return [replacement if path == self.MUTATED else path for path in self.MODULES]

    def first_runtime(self) -> str:
        """Use the first installed runtime. If neither exists, fail for BULLSHIFT_LUA_REQUIRED=1 or skip otherwise."""
        installed = installed_runtimes()
        if not installed:
            missing_runtime(self, NO_RUNTIME)
        return installed[0]

    def test_spec_passes_on_each_installed_runtime(self) -> None:
        """Run each installed Lua 5.1 runtime and report each missing one when both are required."""
        installed = installed_runtimes()
        if not installed:
            missing_runtime(self, NO_RUNTIME)
        runtimes = RUNTIMES if lua_required() else installed
        for runtime in runtimes:  # bound: runtimes in RUNTIMES
            with self.subTest(runtime=runtime):
                if runtime not in installed:
                    missing_runtime(self, f"{runtime} is not installed")
                self.check_spec(runtime)

    def check_spec(self, runtime: str) -> None:
        """Require a successful exit and a positive case count on the selected runtime."""
        result = run_spec(runtime, self.SPEC, list(self.MODULES))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"(?m)^ok [1-9][0-9]*\n\Z")

    def test_spec_fails_on_each_planted_defect(self) -> None:
        """Each mutant makes the spec exit 1 with a FAIL line for the case it names."""
        self.check_mutants(self.first_runtime(), self.MUTANTS)

    def check_mutants(self, runtime: str, mutants: tuple[tuple[str, str, str], ...]) -> None:
        """Submit isolated spec runs and keep at most one pending result per worker, in table order."""
        source = self.MUTATED.read_text(encoding="utf-8")
        workers = min(MAX_MUTANT_WORKERS, available_processors())
        pending = deque()
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=workers) as pool:
            for index, (name, original, replacement) in enumerate(mutants):  # bound: selected mutant table
                if len(pending) == workers:
                    self._check_mutant_result(*pending.popleft())
                count = source.count(original)
                if count != 1:
                    pending.append((name, count, None))
                    continue
                with self.subTest(mutant=name):
                    mutant = pathlib.Path(folder) / str(index) / self.MUTATED.name
                    mutant.parent.mkdir()
                    mutant.write_text(source.replace(original, replacement), encoding="utf-8")
                    future = pool.submit(run_spec, runtime, self.SPEC, self.modules_with(mutant))
                    pending.append((name, count, future))
            for _ in range(len(pending)):  # bound: MAX_MUTANT_WORKERS remaining results
                self._check_mutant_result(*pending.popleft())

    def _check_mutant_result(
        self, name: str, count: int, future: Future[subprocess.CompletedProcess[str]] | None,
    ) -> None:
        """Report drift without a run, or surface the run's exception, exit code and named case under its mutant."""
        with self.subTest(mutant=name):
            self.assertEqual(count, 1, f"mutant anchor drifted: {name}")
            assert future is not None
            result = future.result()
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            case = re.escape(self.MUTANT_CASES[name])
            self.assertRegex(result.stdout, f"(?m)^FAIL {case}: ", f"{name} did not fail its case")

    def test_each_mutant_names_a_case_of_the_spec(self) -> None:
        """Every mutant, and only a mutant, names the spec case it must fail, and that case is in the spec."""
        mutants = self.MUTANTS + self.LUA54_MUTANTS
        self.assertEqual(sorted(self.MUTANT_CASES), sorted(name for name, _, _ in mutants))  # bound: both tables
        cases = spec_cases(self.SPEC)
        for name, case in self.MUTANT_CASES.items():  # bound: declared mutant cases
            with self.subTest(mutant=name):
                self.assertIn(case, cases)

    def test_missing_module_is_an_error_not_a_pass(self) -> None:
        """A wrong module path fails the run instead of reporting ok."""
        runtime = self.first_runtime()
        result = run_spec(runtime, self.SPEC, self.modules_with(ROOT / "lua" / "bullshift" / "Missing.lua"))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("ok ", result.stdout)


class Lua54SpecCase(LuaSpecCase):
    """Also run the spec and integer-specific mutants under Lua 5.4."""

    # A wrapper may delegate all numeric operations to another module in MODULES.
    LUA54_MUTATED: pathlib.Path | None = None

    def test_lua54_spec_and_mutants(self) -> None:
        """Require a clean Lua 5.4 run before checking its planted defects."""
        if not shutil.which("lua5.4"):
            missing_runtime(self, "lua5.4 is not installed for integer-subtype checks")
        self.check_spec("lua5.4")
        if self.LUA54_MUTATED is not None:
            self.MUTATED = self.LUA54_MUTATED
        self.check_mutants("lua5.4", self.LUA54_MUTANTS)

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run a Lua spec under each installed Lua 5.1 runtime and prove it fails on planted defects.

A test module subclasses ``LuaSpecCase`` and sets ``SPEC`` (the spec under
``tests/lua``), ``MODULES`` (the module paths the spec takes as arguments, in
order), ``MUTATED`` (the module the mutants change), ``MUTANTS`` and ``MUTANT_CASES``. Import this
module as ``import lua_spec``, so unittest does not also collect the base class.
Use ``Lua54SpecCase`` and set ``LUA54_MUTANTS`` for additional integer-subtype checks on Lua 5.4.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUN_SECONDS = 60
# Lua 5.1 and LuaJIT are the dialects the mod targets; LuaJIT is optional on a developer host.
RUNTIMES = ("lua5.1", "luajit")
NO_RUNTIME = "no Lua 5.1 runtime (lua5.1 or luajit) is installed"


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
        """Return the first installed runtime, or skip the test with the reason."""
        installed = installed_runtimes()
        if not installed:
            self.skipTest(NO_RUNTIME)
        return installed[0]

    def test_spec_passes_on_each_installed_runtime(self) -> None:
        """Every installed Lua 5.1 runtime reports ok with a positive case count."""
        installed = installed_runtimes()
        if not installed:
            self.skipTest(NO_RUNTIME)
        for runtime in installed:  # bound: runtimes in RUNTIMES
            with self.subTest(runtime=runtime):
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
        """Plant each defect separately and require its named FAIL line on the selected runtime."""
        source = self.MUTATED.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            mutant = pathlib.Path(folder) / self.MUTATED.name
            for name, original, replacement in mutants:  # bound: defects in the selected table
                with self.subTest(mutant=name):
                    self.assertEqual(source.count(original), 1, f"mutant anchor drifted: {name}")
                    mutant.write_text(source.replace(original, replacement), encoding="utf-8")
                    result = run_spec(runtime, self.SPEC, self.modules_with(mutant))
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
        result = run_spec(runtime, self.SPEC, self.modules_with(ROOT / "lua" / "fae" / "Missing.lua"))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("ok ", result.stdout)


class Lua54SpecCase(LuaSpecCase):
    """Also run the spec and integer-specific mutants under Lua 5.4."""

    # A wrapper may delegate all numeric operations to another module in MODULES.
    LUA54_MUTATED: pathlib.Path | None = None

    def test_lua54_spec_and_mutants(self) -> None:
        """Require a clean Lua 5.4 run before checking its planted defects."""
        if not shutil.which("lua5.4"):
            self.skipTest("lua5.4 is not installed for integer-subtype checks")
        self.check_spec("lua5.4")
        if self.LUA54_MUTATED is not None:
            self.MUTATED = self.LUA54_MUTATED
        self.check_mutants("lua5.4", self.LUA54_MUTANTS)

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua units spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

UNITS = lua_spec.ROOT / "lua" / "fae" / "Units.lua"

# Each mutant plants one defect in Units.lua the spec must catch: (name, original text, replacement).
# The first five plant a wrong unit.
UNITS_MUTANTS = (
    (
        "km off by ten",
        'km = { dimension = "length", num = 1000, den = 1 }',
        'km = { dimension = "length", num = 100, den = 1 }',
    ),
    (
        "km/h inverted",
        '["km/h"] = { dimension = "speed", num = 1000, den = 3600 }',
        '["km/h"] = { dimension = "speed", num = 3600, den = 1000 }',
    ),
    (
        "ms read as seconds",
        'ms = { dimension = "duration", num = 1, den = 1000 }',
        'ms = { dimension = "duration", num = 1, den = 1 }',
    ),
    (
        "tonne read as kilogram",
        't = { dimension = "mass", num = 1000, den = 1 }',
        't = { dimension = "mass", num = 1, den = 1 }',
    ),
    (
        "conversion direction swapped",
        "return value * source.num * target.den / (source.den * target.num)",
        "return value * source.den * target.num / (source.num * target.den)",
    ),
    (
        "dimension check dropped",
        "    if source.dimension ~= target.dimension then\n",
        "    if false then\n",
    ),
    (
        "frame sign ignored",
        "east = frame.east.sign * position[frame.east.name] * scale,",
        "east = position[frame.east.name] * scale,",
    ),
    (
        "toGame multiplies the scale",
        "[frame.east.name] = frame.east.sign * position.east / scale,",
        "[frame.east.name] = frame.east.sign * position.east * scale,",
    ),
    (
        "one game axis used twice",
        "    if east.name == north.name then\n",
        "    if false then\n",
    ),
    (
        "frame without probe source",
        '    if type(facts.source) ~= "string" or facts.source == "" then\n',
        "    if false then\n",
    ),
    ("zero scale accepted", "facts.metresPerUnit <= 0", "facts.metresPerUnit < 0"),
    (
        "forged frame accepted",
        'if type(frame) ~= "table" or frame[FRAME] ~= true then',
        'if type(frame) ~= "table" then',
    ),
    (
        "missing coordinate read",
        'if type(position) ~= "table" or not isFinite(position.x) or not isFinite(position.z) then',
        'if type(position) ~= "table" then',
    ),
    (
        "distance not euclidean",
        "return math.sqrt(dEast * dEast + dNorth * dNorth)",
        "return math.abs(dEast) + math.abs(dNorth)",
    ),
)


class UnitsSpecTest(lua_spec.LuaSpecCase):
    """The units spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "units_spec.lua"
    MODULES = (UNITS,)
    MUTATED = UNITS
    MUTANTS = UNITS_MUTANTS


if __name__ == "__main__":
    unittest.main()

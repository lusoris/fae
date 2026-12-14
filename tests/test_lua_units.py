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
        "local num, den = source.num * target.den, source.den * target.num",
        "local num, den = source.den * target.num, source.num * target.den",
    ),
    (
        "identical units go through the ratio",
        "    if from == to then\n",
        "    if false then\n",
    ),
    (
        "convert never divides first",
        "        converted = value / den * num\n",
        "        converted = converted\n",
    ),
    (
        "convert returns an overflowed value",
        'return nil, tostring(value) .. " " .. from .. " is too large to express in " .. to',
        "return converted",
    ),
    (
        "dimension check dropped",
        "    if source.dimension ~= target.dimension then\n",
        "    if false then\n",
    ),
    (
        "frame sign ignored",
        "local east = frame.east.sign * position[frame.east.name] * scale",
        "local east = position[frame.east.name] * scale",
    ),
    (
        "toGame multiplies the scale",
        "local east = frame.east.sign * position.east / scale",
        "local east = frame.east.sign * position.east * scale",
    ),
    (
        "toMap returns an infinite position",
        'local scaled = scaledProblem(east, north, "map")',
        "local scaled = nil",
    ),
    (
        "toGame returns an infinite position",
        'local scaled = scaledProblem(east, north, "game")',
        "local scaled = nil",
    ),
    (
        "position check reads one coordinate",
        "if not isFinite(first) or not isFinite(second) then",
        "if not isFinite(first) then",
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
        "local distance = larger * math.sqrt(1 + ratio * ratio)",
        "local distance = larger + smaller",
    ),
    (
        "distance squares unscaled offsets",
        "local distance = larger * math.sqrt(1 + ratio * ratio)",
        "local distance = math.sqrt(larger * larger + smaller * smaller)",
    ),
    (
        "coincident points divide zero by zero",
        "    if larger == 0 then\n        return 0\n    end\n",
        "",
    ),
    (
        "distance returns an overflowed value",
        'return nil, "the distance between the map positions is too large for a double"',
        "return distance",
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

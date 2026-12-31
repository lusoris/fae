# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the units spec and planted defects on Lua 5.1 runtimes and Lua 5.4 when installed."""

from __future__ import annotations

import unittest

import lua_spec

UNITS = lua_spec.ROOT / "lua" / "bullshift" / "Units.lua"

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
        "convert refuses magnitudes above 2^53",
        "    local source, sourceProblem = unitOf(from)\n",
        '    if math.abs(value) > 2^53 then return nil, "value too large" end\n'
        "    local source, sourceProblem = unitOf(from)\n",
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
        "shared frame axes",
        "return setmetatable({ name = axis.name, sign = axis.sign }, AXIS_MT)",
        "return axis",
    ),
    (
        "frame sign ignored",
        "local east = frame.east.sign * (position[frame.east.name] * 1.0) * scale",
        "local east = (position[frame.east.name] * 1.0) * scale",
    ),
    (
        "toGame multiplies the scale",
        "east = frame.east.sign * east / scale",
        "east = frame.east.sign * east * scale",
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
        "frame edits unchecked",
        '    return axisProblem(frame.east, "east") or axisProblem(frame.north, "north")\n'
        "        or factsProblem(frame, frame.east, frame.north)",
        "    return nil",
    ),
    ("axis sign unchecked", "if sign ~= 1 and sign ~= -1 then", "if false then"),
    ("unprotected record read", "record[key] = rawget(value, key)", "record[key] = value[key]"),
    ("hidden record accepted", "if mt == false then", "if false then"),
    (
        "unit refusal invokes tostring",
        'if type(name) == "table" and getmetatable(name) ~= nil then',
        "if false then",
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


UNITS_LUA54_MUTANTS = (
    ("integer conversion", "value = value * 1.0", "value = value"),
    ("integer scale", "frame.metresPerUnit * 1.0", "frame.metresPerUnit"),
    ("integer game east", "(position[frame.east.name] * 1.0)", "position[frame.east.name]"),
    ("integer game north", "(position[frame.north.name] * 1.0)", "position[frame.north.name]"),
    ("integer map east", "position.east * 1.0", "position.east"),
    ("integer map north", "position.north * 1.0", "position.north"),
)

UNITS_CASES = {
    "integer conversion": "large whole kilometres convert to finite metres without wrapping",
    "integer scale": "Units integer limits match float inputs",
    "integer game east": "Units integer limits match float inputs",
    "integer game north": "Units integer limits match float inputs",
    "integer map east": "Units integer limits match float inputs",
    "integer map north": "Units integer limits match float inputs",
    "km off by ten": "each unit converts to its SI unit exactly",
    "km/h inverted": "each unit converts to its SI unit exactly",
    "ms read as seconds": "each unit converts to its SI unit exactly",
    "tonne read as kilogram": "each unit converts to its SI unit exactly",
    "conversion direction swapped": "each SI unit converts back to the other unit exactly",
    "convert refuses magnitudes above 2^53": "large whole kilometres convert to finite metres without wrapping",
    "identical units go through the ratio": "a unit converted to itself keeps even the largest double unchanged",
    "convert never divides first": "convert divides first when multiplying first would overflow",
    "convert returns an overflowed value": "convert refuses a result too large for a double",
    "dimension check dropped": "convert refuses units of two dimensions and names both",
    "shared frame axes": "editing the axes of one frame leaves other frames unchanged",
    "frame sign ignored": "toMap applies the frame's scale and axis choice",
    "toGame multiplies the scale": "toGame inverts toMap",
    "toMap returns an infinite position":
        "a position too large for a double at the frame's scale is refused in both directions",
    "toGame returns an infinite position":
        "a position too large for a double at the frame's scale is refused in both directions",
    "position check reads one coordinate":
        "a position too large for a double at the frame's scale is refused in both directions",
    "one game axis used twice": "frame refuses unknown axes and two choices on one axis",
    "frame without probe source": "frame refuses facts without a probe source and a non-table",
    "zero scale accepted": "frame refuses a zero, negative or non-finite scale and keeps the smallest positive one",
    "forged frame accepted": "without a probe frame every position conversion is refused",
    "frame edits unchecked": "both conversions refuse invalid frame edits",
    "axis sign unchecked": "both conversions refuse invalid frame edits",
    "unprotected record read": "Units refuses unreadable tables",
    "hidden record accepted": "Units refuses unreadable tables",
    "unit refusal invokes tostring": "Units refuses unreadable tables",
    "missing coordinate read": "a missing coordinate is refused, never read as zero",
    "distance not euclidean": "distance is the horizontal distance in metres",
    "distance squares unscaled offsets": "distance neither overflows nor vanishes when the offsets are representable",
    "coincident points divide zero by zero": "distance is the horizontal distance in metres",
    "distance returns an overflowed value": "distance refuses a distance too large for a double",
}


class UnitsSpecTest(lua_spec.Lua54SpecCase):
    """The units spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "units_spec.lua"
    MODULES = (UNITS,)
    MUTATED = UNITS
    MUTANTS = UNITS_MUTANTS
    LUA54_MUTANTS = UNITS_LUA54_MUTANTS
    MUTANT_CASES = UNITS_CASES


if __name__ == "__main__":
    unittest.main()

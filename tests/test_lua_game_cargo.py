# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the game cargo spec and check each planted defect against its named Lua case."""

from __future__ import annotations

import unittest

import lua_spec

GAME_CARGO = lua_spec.ROOT / "lua" / "bullshift" / "GameCargo.lua"

# Defect, unique source text, replacement, case that must fail.
DEFECTS = (
    ("empty unit accepted", "assert(amount > 0,", "assert(amount >= 0,",
     "delivery checks every discharge unit for cargo"),
    ("other cargo accepted", 'call(member, "getFillUnitFillType", unit) == index', "true",
     "delivery checks every discharge unit for cargo"),
    ("tractor alone", "local size = member.size", "local size = vehicle.size",
     "clearance takes width and height from different trailers without an agent"),
    ("height from widest member", "widest, tallest = math.max(widest, width), math.max(tallest, height)",
     "if width > widest then widest, tallest = width, height end",
     "clearance takes width and height from different trailers without an agent"),
    ("unsorted chain", "table.sort(ids)", "",
     "chain sorts distinct ids and ground follows any counted vehicle"),
    ("ground overwritten", "result.ground == false", "result.ground ~= nil",
     "chain sorts distinct ids and ground follows any counted vehicle"),
    ("unavailable detection false", "if game.groundDischarge ~= nil then", "if true then",
     "chain sorts distinct ids and ground follows any counted vehicle"),
    ("numeric vehicle id accepted", 'assert(isText(id), "missing vehicle id")', "",
     "a counted vehicle needs a text id"),
    (
        "snapshot writes to the station",
        'local name = call(station, "getName")',
        'local name = call(station, "getName")\n    station.name = name',
        "two silos and a selling point expose engine names and optional targets",
    ),
    (
        "tied stations follow pairs",
        "if a.sells ~= b.sells then",
        "if a.name == b.name then return false end\n    if a.sells ~= b.sells then",
        "stations tied on name id and target keep their order across shuffles",
    ),
    (
        "selling point ignores accepted types",
        "include(station.acceptedFillTypes)",
        "include(nil)",
        "two silos and a selling point expose engine names and optional targets",
    ),
    (
        "station order follows pairs",
        "table.sort(items, before)",
        "",
        "station order by name id x z survives shuffled enumeration",
    ),
    (
        "station exception escapes",
        "guarded(snapshot, game, list[i])",
        "snapshot(game, list[i])",
        "bad stations are reported separately and good stations survive",
    ),
    (
        "missing storage system raises",
        "local list, reason = guarded(stationList, game, kind)\n        if list == nil",
        "local list, reason = stationList(game, kind)\n        if list == nil",
        "missing storage system and throwing table reads stay inside the adapter",
    ),
    (
        "find ignores kind",
        "local list, reason = guarded(stationList, game, kind)\n    if not list",
        'local list, reason = guarded(stationList, game, "loading")\n    if not list',
        "find returns the raw station by kind and id only",
    ),
    (
        "station cap too large",
        "5000, 200, 100",
        "5001, 200, 100",
        "station cap applies per kind before returning a list or match",
    ),
    (
        "shared storage counted twice",
        "if not seen[store] then",
        "if true then",
        "stock counts shared storage once and prefers a storage key to its value",
    ),
    (
        "storage key discarded",
        "store = key",
        "store = value",
        "stock counts shared storage once and prefers a storage key to its value",
    ),
    (
        "selling point reports stock",
        "assert(not station.isSellingPoint,",
        "assert(true,",
        "selling points absent storages and failed stock readings give no total",
    ),
    (
        "trailer counted twice",
        "if not seen[child] then",
        "if true then",
        "tractor and two trailers count each vehicle once and skip pallets without units",
    ),
    (
        "empty fill unit counted as cargo",
        "if level > 0 then",
        "if level >= 0 then",
        "empty units keep known free capacity and unknown units add nothing",
    ),
    (
        "empty trailer adds no space",
        'elseif supports and call(vehicle, "getFillUnitSupportsFillType", i, wanted.index) then',
        "elseif false then",
        "an empty unknown unit adds free capacity for a wanted cargo it supports",
    ),
    (
        "NaN treated as zero",
        "value = finite(value, what)",
        "value = value ~= value and 0 or finite(value, what)",
        "invalid levels and capacities refuse the entire reading",
    ),
    (
        "broken trailer silently discarded",
        "local held = addUnits(result, child, game, wanted, cargo)",
        "local ok, held = pcall(addUnits, result, child, game, wanted, cargo) if not ok then held = 0 end",
        "one broken trailer refuses the whole chain",
    ),
    (
        "invalid child mistaken for a pallet",
        'assert(type(vehicle) == "table" or type(vehicle) == "userdata", "invalid vehicle")',
        "",
        "one broken trailer refuses the whole chain",
    ),
    (
        "vehicle cap too large",
        "5000, 200, 100",
        "5000, 201, 100",
        "vehicle and unit caps accept the limit and refuse one more",
    ),
    (
        "unit cap too large",
        "5000, 200, 100",
        "5000, 200, 101",
        "vehicle and unit caps accept the limit and refuse one more",
    ),
    (
        "lookup returns a fixed index",
        'call(game.fillTypeManager, "getFillTypeIndexByName", name)',
        "3",
        "fill type resolves engine names and refuses unknown or broken lookups",
    ),
    (
        "shared title resolves",
        "        found[kind] = false\n",
        "        found[kind] = found[kind]\n",
        "resolve refuses a title two types share",
    ),
    (
        "title ignored",
        'remember(found, "title", name)',
        "",
        "resolve matches the shown title",
    ),
    (
        "folded name before exact name",
        "            if name == exact then\n",
        "            if false then\n",
        "resolve takes the exact engine name first",
    ),
)


class GameCargoSpecTest(lua_spec.Lua54SpecCase):
    """Check game reads on installed Lua runtimes and float conversions on Lua 5.4."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "game_cargo_spec.lua"
    MODULES = (GAME_CARGO,)
    MUTATED = GAME_CARGO
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    LUA54_MUTANTS = (
        ("integer coordinates", "return value * 1.0", "return value"),
        ("integer fill type", "return fillIndex(index) * 1.0", "return fillIndex(index)"),
    )
    MUTANT_CASES = {
        **{name: case for name, _, _, case in DEFECTS},  # bound: declared defects
        "integer coordinates": "integer inputs give floating point outputs",
        "integer fill type": "integer inputs give floating point outputs",
    }


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua road import spec under each installed runtime, Lua 5.4 included; prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

UNITS = lua_spec.ROOT / "lua" / "bullshift" / "Units.lua"
ROADS = lua_spec.ROOT / "lua" / "bullshift" / "RoadGraph.lua"
IMPORT = lua_spec.ROOT / "lua" / "bullshift" / "RoadImport.lua"

# Each mutant plants one defect in RoadImport.lua the spec must catch: (name, original text, replacement).
IMPORT_MUTANTS = (
    ("merged loop dropped", "from == to and loopSplit(piece, from.first, cfg)", "false"),
    ("loop measured from road end", "loopSplit(piece, from.first, cfg)", "loopSplit(piece, piece[1], cfg)"),
    ("width omitted", "clearanceText(info.width)", '"-"'),
    ("height omitted", "clearanceText(info.height)", '"-"'),
    (
        "discard node labels after counting components",
        "graph.componentOf, components = labelNodes(state.adj, state.nodeOrder)",
        "graph.componentOf, components = labelNodes(state.adj, state.nodeOrder)\n    graph.componentOf = nil",
    ),
    (
        "join limit doubled",
        "join = join * 1.0,",
        "join = join * 2.0,",
    ),
    (
        "join limit strict inequality",
        "    if dist == nil or dist > join then\n",
        "    if dist == nil or dist >= join then\n",
    ),
    (
        "node merge chains through later member",
        "    if bestNode ~= nil then\n        state.joins = state.joins + 1\n",
        "    if bestNode ~= nil then\n        bestNode.first = point\n        state.joins = state.joins + 1\n",
    ),
    (
        "rise check dropped",
        "    if math.abs(a.up - b.up) > rise then\n        return nil\n    end\n",
        "",
    ),
    (
        "vertical scale ignored on y",
        "local up = (point.y * 1.0) * cfg.scale",
        "local up = point.y * 1.0",
    ),
    (
        "direction always both",
        'both = options.direction == "both",',
        "both = true,",
    ),
    (
        "direction always forward",
        "        if cfg.both then\n",
        "        if false then\n",
    ),
    (
        "missing direction defaulted",
        '    if options.direction ~= "forward" and options.direction ~= "both" then\n',
        "    if false then\n",
    ),
    (
        "T junction split dropped",
        "        if #ends > 0 then\n",
        "        if false then\n",
    ),
    (
        "closed loop split dropped",
        "    if not road.closed and joinDistance(pts[1], pts[#pts], cfg.join, cfg.rise) == nil then\n",
        "    if true then\n",
    ),
    (
        "tiny closed road fails the map",
        "            skipped[#skipped + 1] = { id = road.id, reason = reason }\n",
        "            return nil, reason\n",
    ),
    (
        "length without start end piece",
        "    local total = startDist + 0.0\n",
        "    local total = 0.0\n",
    ),
    (
        "length without finish end piece",
        "    total = total + endDist\n",
        "",
    ),
    (
        "shape without node points",
        "for step = 0, #piece + 1 do",
        "for step = 1, #piece do",
    ),
    (
        "back shape not reversed",
        "local index = back and #piece + 1 - step or step",
        "local index = step",
    ),
    (
        "own-road check dropped",
        "local own = endEntry.roadIndex == roadIndex",
        "local own = false",
    ),
    (
        "driven-distance check dropped",
        "if own and endEntry.approach[seg] ~= nil then",
        "if false then",
    ),
    (
        "gaps always empty",
        "        gaps = state.gaps,\n",
        "        gaps = {},\n",
    ),
    (
        "road sort dropped",
        "    table.sort(kept, roadBefore)\n",
        "",
    ),
    (
        "sort ignores z before y",
        "    if a.z ~= b.z then\n        return a.z < b.z and -1 or 1\n    end\n",
        "",
    ),
    (
        "sort ignores length tiebreaker",
        "    if a.length ~= b.length then\n        return a.length < b.length\n    end\n",
        "",
    ),
    (
        "set shape spline keys ignored",
        'local id = type(value) == "number" and value or key',
        "local id = value",
    ),
    (
        "skip not reported",
        '        elseif kind == "skip" then\n'
        "            skipped[#skipped + 1] = { index = raw[index].key, reason = reason }\n",
        '        elseif kind == "skip" then\n',
    ),
    (
        "MAX_ROADS cap cut silently in read",
        "        if #raw >= cap then\n"
        '            return nil, "splines exceed MAX_ROADS (" .. cap .. ")"\n'
        "        end\n",
        "        if #raw >= cap then\n            break\n        end\n",
    ),
    (
        "MAX_SAMPLES cap cut silently in read",
        "    if not (segments <= cap - 1) then\n"
        '        return nil, "cap", "spline exceeds MAX_SAMPLES (" .. cap .. ") samples"\n'
        "    end\n",
        "    if not (segments <= cap - 1) then\n        segments = cap - 1\n    end\n",
    ),
    (
        "list cap cut silently",
        '        if count > cap then\n            return nil, what .. " exceeds " .. capName .. " (" .. cap .. ")"\n'
        "        end\n",
        "        if count > cap then\n            count = cap\n            break\n        end\n",
    ),
    (
        "compare within radius ignored",
        "if dist ~= nil and dist <= within and",
        "if dist ~= nil and",
    ),
    (
        "compare difference sign inverted",
        "difference = planned.length - baseline",
        "difference = baseline - planned.length",
    ),
    (
        "engine metatable read",
        'metatableProblem(engine, "engine")',
        "nil",
    ),
    (
        "options metatable read",
        'metatableProblem(options, "options")',
        "nil",
    ),
    (
        "compare vehicle metatable read",
        'metatableProblem(vehicle, "vehicle")',
        "nil",
    ),
    (
        "order of the list counts",
        "    table.sort(entries)\n",
        "",
    ),
    (
        "fingerprint ignores closed flag",
        'info.closed and "1" or "0"',
        '"0"',
    ),
    (
        "fingerprint skips middle position",
        "{ 0.0, 0.5, 1.0 }",
        "{ 0.0, 1.0 }",
    ),
    (
        "all edges closed",
        "matched = true",
        "matched = false",
    ),
    (
        "none closed",
        "if not matched and not oldEdge.closed then",
        "if false then",
    ),
    (
        "edge width change ignored",
        " or oldEdge.width * 1.0 ~= newEdge.width * 1.0",
        "",
    ),
    (
        "edge height change ignored",
        " or oldEdge.height * 1.0 ~= newEdge.height * 1.0",
        "",
    ),
    (
        "edge open state ignored",
        "oldEdge.closed ~= newEdge.closed or ",
        "",
    ),
)

# Defects only a runtime with an integer subtype shows.
IMPORT_LUA54_MUTANTS = (
    ("integer default width", "width = defaults.width * 1.0,", "width = defaults.width,"),
    ("integer road width", "width = road.width * 1.0,", "width = road.width,"),
    ("integer baseline metres", "local baseline = item.metres * 1.0", "local baseline = item.metres"),
    (
        "integer grid cell span wraps",
        "    local minX = math.floor(minE / cfg.join) * 1.0 - 1.0\n"
        "    local maxX = math.floor(maxE / cfg.join) * 1.0 + 1.0\n",
        "    local minX = math.floor(minE / cfg.join) - 1\n"
        "    local maxX = math.floor(maxE / cfg.join) + 1\n",
    ),
)

# The spec case each planted defect must fail.
IMPORT_CASES = {
    "merged loop dropped": "a loop whose ends merge into the stem keeps both legs",
    "loop measured from road end": "a merged loop above rise survives while a stub inside both limits disappears",
    "width omitted": "fingerprint tracks parsed width and height including missing attributes",
    "height omitted": "fingerprint tracks parsed width and height including missing attributes",
    "discard node labels after counting components":
        "the graph keeps weak component numbers in node order",
    "join limit doubled":
        "two ends 1.9 m apart join while two ends 2.1 m apart stay separate",
    "join limit strict inequality":
        "two ends 1.9 m apart join while two ends 2.1 m apart stay separate",
    "node merge chains through later member":
        "chain of ends each 1.5 m apart measures to the node's first member without chaining",
    "rise check dropped":
        "bridge over road and elevated ends above rise do not join or split",
    "vertical scale ignored on y":
        "frame axes, signs and metresPerUnit scale horizontal and vertical coordinates",
    "direction always both":
        "both directions adds reverse /back edges while forward only refuses the way back",
    "direction always forward":
        "both directions adds reverse /back edges while forward only refuses the way back",
    "missing direction defaulted":
        "both directions adds reverse /back edges while forward only refuses the way back",
    "T junction split dropped":
        "T junction splits the through road and routes across the split, while bare crossings do not join",
    "closed loop split dropped":
        "closed ring splits into at least two edges and routes around the loop",
    "tiny closed road fails the map":
        "map with one tiny closed road plus good roads",
    "length without start end piece":
        "crossroad of four ends merges into one centre node and routes with end pieces included",
    "length without finish end piece":
        "crossroad of four ends merges into one centre node and routes with end pieces included",
    "shape without node points":
        "crossroad of four ends merges into one centre node and routes with end pieces included",
    "back shape not reversed":
        "crossroad of four ends merges into one centre node and routes with end pieces included",
    "own-road check dropped":
        "P road routes from the stem around the loop and back to the junction",
    "driven-distance check dropped":
        "straight road does not split within join metres of driving from either end",
    "gaps always empty":
        "chain of ends each 1.5 m apart measures to the node's first member without chaining",
    "road sort dropped":
        "list shape and set shape give the same roads, and reordered entity ids give the same ids",
    "sort ignores z before y":
        "list shape and set shape give the same roads, and reordered entity ids give the same ids",
    "sort ignores length tiebreaker":
        "list shape and set shape give the same roads, and reordered entity ids give the same ids",
    "set shape spline keys ignored":
        "list shape and set shape give the same roads, and reordered entity ids give the same ids",
    "skip not reported":
        "bad attributes, non-positive lengths and NaN positions are skipped and reported with reasons",
    "MAX_ROADS cap cut silently in read":
        "caps MAX_ROADS and MAX_SAMPLES accept the limit and refuse one more naming the cap",
    "MAX_SAMPLES cap cut silently in read":
        "caps MAX_ROADS and MAX_SAMPLES accept the limit and refuse one more naming the cap",
    "list cap cut silently":
        "caps MAX_ROADS and MAX_SAMPLES accept the limit and refuse one more naming the cap",
    "compare within radius ignored":
        "compare matches nearest nodes within the radius and reports length differences and missing routes",
    "compare difference sign inverted":
        "compare matches nearest nodes within the radius and reports length differences and missing routes",
    "engine metatable read":
        "RoadImport refuses metatables and bad arguments across read, build and compare",
    "options metatable read":
        "RoadImport refuses metatables and bad arguments across read, build and compare",
    "compare vehicle metatable read":
        "RoadImport refuses metatables and bad arguments across read, build and compare",
    "order of the list counts":
        "fingerprint ignores spline order and uses at most seven calls per spline",
    "fingerprint ignores closed flag":
        "fingerprint ignores spline order and uses at most seven calls per spline",
    "fingerprint skips middle position":
        "fingerprint ignores spline order and uses at most seven calls per spline",
    "all edges closed":
        "closeChanged closes only altered edges on the old graph and leaves the new graph untouched",
    "none closed":
        "closeChanged closes only altered edges on the old graph and leaves the new graph untouched",
    "edge width change ignored":
        "closeChanged closes only altered edges on the old graph and leaves the new graph untouched",
    "edge height change ignored":
        "closeChanged closes only altered edges on the old graph and leaves the new graph untouched",
    "edge open state ignored":
        "closeChanged closes only altered edges on the old graph and leaves the new graph untouched",
    "integer default width":
        "RoadImport integer limits match float inputs",
    "integer road width":
        "RoadImport integer limits match float inputs",
    "integer baseline metres":
        "RoadImport integer limits match float inputs",
    "integer grid cell span wraps":
        "large integer coordinates and spans do not wrap on Lua 5.4",
}


class RoadImportSpecTest(lua_spec.Lua54SpecCase):
    """The road import spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "road_import_spec.lua"
    MODULES = (UNITS, ROADS, IMPORT)
    MUTATED = IMPORT
    MUTANTS = IMPORT_MUTANTS
    LUA54_MUTANTS = IMPORT_LUA54_MUTANTS
    MUTANT_CASES = IMPORT_CASES


if __name__ == "__main__":
    unittest.main()

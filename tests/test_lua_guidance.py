# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua guidance spec under each installed runtime, Lua 5.4 included; prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

UNITS = lua_spec.ROOT / "lua" / "bullshift" / "Units.lua"
ROADS = lua_spec.ROOT / "lua" / "bullshift" / "RoadGraph.lua"
GUIDANCE = lua_spec.ROOT / "lua" / "bullshift" / "Guidance.lua"

# Each mutant plants one defect in Guidance.lua the spec must catch: (name, original text, replacement).
GUIDANCE_MUTANTS = (
    (
        "ignore reverse twins",
        "(not best.onRoute or tied) and reverseTwin(graph, best, hit)",
        "false",
    ),
    (
        "keep any nearby route edge",
        "(not best.onRoute or tied) and reverseTwin(graph, best, hit)",
        "not best.onRoute",
    ),
    (
        "treat swapped junctions as identical projections",
        "and (Units.distance(best, hit) or math.huge) <= TWIN_TOLERANCE_METRES",
        "",
    ),
    (
        "ignore the reverse edge endpoints",
        "edge.from == other.to and edge.to == other.from",
        "true",
    ),
    (
        "always use the first traversal",
        "if i >= current then",
        "if true then",
    ),
    ("extra shape point", "#raw > Guidance.MAX_SHAPE_POINTS", "#raw > Guidance.MAX_SHAPE_POINTS + 1"),
    (
        "allow an unrelated heading to displace the active route",
        "local routeHit = locate(state.graph, state.index, pos,\n"
        "        { route = state.route, within = state.options.leave, heading = heading }, state.goalNode,",
        "local routeHit = locate(state.graph, state.index, pos,\n"
        "        { route = state.route, within = state.options.leave, heading = heading }, nil,",
    ),
    (
        "snap back to the nearest component on start",
        "{ within = opts.within, heading = opts.heading }, goalNode)",
        "{ within = opts.within, heading = opts.heading })",
    ),
    (
        "snap back to the nearest component on retarget",
        "{ within = state.options.within }, goalNode)",
        "{ within = state.options.within })",
    ),
    (
        "left/right swapped",
        '    if cross >= 0 then\n        return "left"\n    end\n    return "right"',
        '    if cross >= 0 then\n        return "right"\n    end\n    return "left"',
    ),
    (
        "patience ignored",
        "    if state.offSeconds < state.options.patience then\n",
        "    if false then\n",
    ),
    (
        "patience never expires",
        "    state.offSeconds = state.offSeconds + seconds\n",
        "    state.offSeconds = 0.0\n",
    ),
    (
        "route edge not preferred",
        "    if a.onRoute ~= b.onRoute then\n        return a.onRoute\n    end\n",
        "",
    ),
    (
        "heading ignored",
        "    if spec.heading.active then\n",
        "    if false then\n",
    ),
    (
        "against-heading lane penalty ignored",
        "    if a.against ~= b.against then\n        return not a.against\n    end\n",
        "",
    ),
    (
        "closed edge not noticed",
        "    if not RoadGraph.checkRoute(state.graph, state.route) then\n",
        "    if false then\n",
    ),
    (
        "closed edge matched by locate",
        "    if edge == nil or shape == nil or edge.closed then\n",
        "    if edge == nil or shape == nil then\n",
    ),
    (
        "arrival forgotten",
        '    if state.arrived then\n'
        '        return { status = "arrived", remaining = 0.0, next = nil, ahead = {}, replanned = false }\n'
        '    end\n',
        "",
    ),
    (
        "retarget keeps arrived",
        "    state.arrived = false\n",
        "    state.arrived = true\n",
    ),
    (
        "stop ignored",
        '    if state.stopped then\n'
        '        return { status = "stopped", remaining = 0.0, next = nil, ahead = {}, replanned = false }\n'
        '    end\n',
        "",
    ),
    (
        "retarget after stop accepted",
        '    if state.stopped then\n        return nil, "guidance is stopped"\n    end\n',
        "",
    ),
    (
        "metres not scaled to edge length",
        "    local scaled = proj.share * edge.length\n",
        "    local scaled = proj.driven\n",
    ),
    (
        "straight junction announced",
        '            if kind ~= "straight" then\n',
        "            if true then\n",
    ),
    (
        "single-exit bend announced",
        "        if outgoing ~= nil and #outgoing > 1 then\n",
        "        if outgoing ~= nil and #outgoing >= 1 then\n",
    ),
    (
        "turn chord uses whole edge instead of 10 m",
        "        pStart = pointAtShapeMetres(shape, math.max(0.0, shape.total - Guidance.TURN_SAMPLE_METRES))\n",
        "        pStart = shape.points[1]\n",
    ),
    (
        "u-turn threshold skipped",
        '    if degrees > Guidance.UTURN_MIN_DEGREES then\n        return "u_turn"\n    end\n',
        "",
    ),
    (
        "ahead view budget ignored",
        "            if pieceRoute <= budget then\n",
        "            if true then\n",
    ),
    (
        "grid index bypassed in locate",
        "    if span > MAX_WINDOW_CELLS then\n",
        "    if true then\n",
    ),
    (
        "unknown shape edge accepted",
        "        if not isText(edgeId) or graph.edges[edgeId] == nil then\n",
        "        if false then\n",
    ),
    (
        "missing shape accepted",
        "        if shapes[id] == nil then\n",
        "        if false then\n",
    ),
    (
        "negative seconds accepted",
        "    return isFinite(value) and value >= 0\n",
        "    return isFinite(value)\n",
    ),
    (
        "metatable check disabled",
        "    if type(value) == " + '"table" and getmetatable(value) ~= nil then\n',
        "    if false then\n",
    ),
    (
        "table name formatted with tostring",
        '    if kind == "table" or kind == "userdata" then\n',
        "    if false then\n",
    ),
)

# Defects only a runtime with an integer subtype shows.
GUIDANCE_LUA54_MUTANTS = (
    (
        "integer shape coordinates",
        "        points[i] = { east = raw[i].east + 0.0, north = raw[i].north + 0.0 }\n",
        "        points[i] = { east = raw[i].east, north = raw[i].north }\n",
    ),
)

# The spec case each planted defect must fail.
GUIDANCE_CASES = {
    "ignore reverse twins": "only track keeps the route when the reverse edge wins the snap",
    "keep any nearby route edge": "swapped endpoints alone do not join separate opposite lanes",
    "treat swapped junctions as identical projections": "swapped endpoints alone do not join separate opposite lanes",
    "ignore the reverse edge endpoints": "coincident projections need reversed graph endpoints",
    "always use the first traversal": "tracking selects the next matching traversal after a loop",
    "extra shape point": "guidance indexes a full spline with both endpoints merged",
    "allow an unrelated heading to displace the active route":
        "a disconnected lane facing the driver cannot pull tracking off the chosen road",
    "snap back to the nearest component on start":
        "start and retarget use the goal component even beside a closer stub",
    "snap back to the nearest component on retarget":
        "start and retarget use the goal component even beside a closer stub",
    "left/right swapped":
        "left, right and u-turn junctions announce hand-computed distances",
    "patience ignored":
        "leaving the route for 2 s and returning keeps the plan",
    "patience never expires":
        "leaving the route for 4 s replans from the new road",
    "route edge not preferred":
        "locate prefers a route edge, aligns with heading and scales metres to edge length",
    "heading ignored":
        "locate prefers a route edge, aligns with heading and scales metres to edge length",
    "against-heading lane penalty ignored":
        "locate prefers a route edge, aligns with heading and scales metres to edge length",
    "closed edge not noticed":
        "a closed or narrowed edge ahead replans on the same update",
    "closed edge matched by locate":
        "locate prefers a route edge, aligns with heading and scales metres to edge length",
    "arrival forgotten":
        "reaching the goal stays arrived across wobbles until retarget",
    "retarget keeps arrived":
        "reaching the goal stays arrived across wobbles until retarget",
    "stop ignored":
        "stop marks guidance stopped permanently",
    "retarget after stop accepted":
        "stop marks guidance stopped permanently",
    "metres not scaled to edge length":
        "locate prefers a route edge, aligns with heading and scales metres to edge length",
    "straight junction announced":
        "straight junctions and single-exit bends are not announced",
    "single-exit bend announced":
        "straight junctions and single-exit bends are not announced",
    "turn chord uses whole edge instead of 10 m":
        "left, right and u-turn junctions announce hand-computed distances",
    "u-turn threshold skipped":
        "left, right and u-turn junctions announce hand-computed distances",
    "ahead view budget ignored":
        "straight drive reports falling remaining metres and bounded ahead points",
    "grid index bypassed in locate":
        "index with 2000 edges visits only nearby grid cells in locate",
    "unknown shape edge accepted":
        "NaN positions, bad seconds, missing shapes and unknown shape edges are refused",
    "missing shape accepted":
        "NaN positions, bad seconds, missing shapes and unknown shape edges are refused",
    "negative seconds accepted":
        "NaN positions, bad seconds, missing shapes and unknown shape edges are refused",
    "metatable check disabled":
        "every guidance function refuses metatables on each table argument and nested record",
    "table name formatted with tostring":
        "every guidance function refuses metatables on each table argument and nested record",
    "integer shape coordinates":
        "large Lua 5.4 integers in shapes and elapsed seconds do not wrap",
}


class GuidanceSpecTest(lua_spec.Lua54SpecCase):
    """The guidance spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "guidance_spec.lua"
    MODULES = (UNITS, ROADS, ROADS.with_name("RoadImport.lua"), GUIDANCE)
    MUTATED = GUIDANCE
    MUTANTS = GUIDANCE_MUTANTS
    LUA54_MUTANTS = GUIDANCE_LUA54_MUTANTS
    MUTANT_CASES = GUIDANCE_CASES


if __name__ == "__main__":
    unittest.main()

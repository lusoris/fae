# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua road graph spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

UNITS = lua_spec.ROOT / "lua" / "fae" / "Units.lua"
ROADS = lua_spec.ROOT / "lua" / "fae" / "RoadGraph.lua"

# Each mutant plants one defect in RoadGraph.lua the spec must catch: (name, original text, replacement).
# Not planted: expanding a closed node again. The search orders by the length driven so far and every edge length is
# above zero, so a stale heap entry never improves a cost and the result is the same; only the work grows.
ROAD_MUTANTS = (
    ("zero measures accepted", "value == value and value > 0 and", "value == value and value >= 0 and"),
    ("edge shorter than the straight line", "    if fields.length < straight - RoadGraph.LENGTH_SLACK then\n",
     "    if false then\n"),
    ("slack applied the wrong way", "fields.length < straight - RoadGraph.LENGTH_SLACK",
     "fields.length < straight + RoadGraph.LENGTH_SLACK"),
    ("unavailable straight line reaches the arithmetic", "    if straight == nil then\n", "    if false then\n"),
    ("edge from a node to itself", "    if spec.from == spec.to then\n", "    if false then\n"),
    ("repeated edge id replaces the edge", "    if graph.edges[spec.id] ~= nil then\n", "    if false then\n"),
    ("node cap off by one", "graph.nodeCount >= RoadGraph.MAX_NODES", "graph.nodeCount > RoadGraph.MAX_NODES"),
    ("edge cap off by one", "graph.edgeCount >= RoadGraph.MAX_EDGES", "graph.edgeCount > RoadGraph.MAX_EDGES"),
    ("width ignored", "vehicle.width <= edge.width and ", ""),
    ("height ignored", " and vehicle.height <= edge.height", ""),
    ("closed edge routed", "return not edge.closed and vehicle.width", "return vehicle.width"),
    ("heap pops the largest key", "return a.key < b.key or", "return a.key > b.key or"),
    ("goal estimate added to the heap key", "heapPush(heap, { key = cost, seq = seq,",
     "heapPush(heap, { key = cost + (Units.distance(graph.nodes[edge.to], graph.nodes[to]) or 0), seq = seq,"),
    ("unavailable goal estimate reaches the arithmetic", "heapPush(heap, { key = cost, seq = seq,",
     "heapPush(heap, { key = cost + Units.distance(graph.nodes[edge.to], graph.nodes[to]), seq = seq,"),
    ("tie goes to the later push", "a.key == b.key and a.seq < b.seq", "a.key == b.key and a.seq > b.seq"),
    ("goal never recognised", "        if entry.node == to then\n", "        if false then\n"),
    ("change keeps the old revision", "fields.height, revision\n", "fields.height, edge.revision\n"),
    ("change skips the measure check", "    problem = measureProblem(graph, id, edge.from, edge.to, fields)\n",
     "    problem = nil\n"),
    ("close keeps the old revision", "edge.closed, edge.revision = true, revision", "edge.closed = true"),
    ("revision bound off by one", "graph.revision >= RoadGraph.MAX_REVISION", "graph.revision > RoadGraph.MAX_REVISION"),
    ("route of another map accepted", "    if route.mapId ~= graph.mapId then\n", "    if false then\n"),
    ("broken chain accepted", "        if graph.edges[id].from ~= at then\n", "        if false then\n"),
    ("wrong end accepted", "    if at ~= route.to or graph.nodes[at] == nil then\n", "    if false then\n"),
    ("revision drift accepted", "    if edge.revision ~= route.revisions[id] then\n", "    if false then\n"),
    ("off route reported on route", "    return { onRoute = false }\n",
     "    return { onRoute = true, travelled = 0, remaining = route.length }\n"),
    ("metres past the edge accepted", "metres > edge.length then", "metres > edge.length + 1 then"),
    ("reopen keeps the old revision", "edge.closed, edge.revision = false, revision", "edge.closed = false"),
    ("reopen of an open edge accepted", "    if not edge.closed then\n", "    if false then\n"),
    ("replan drives on a closed edge", '    if not usable(edge, vehicle) then\n        return nil, "manual guidance: edge "',
     '    if false then\n        return nil, "manual guidance: edge "'),
    ("replan drops the edge it stands on", "edges = { edgeId },", "edges = {},"),
    ("replan forgets the edge length", "length = edge.length + rest.length", "length = rest.length"),
    ("replan hides the manual fallback", 'return nil, "manual guidance: " .. reason', "return nil, reason"),
    ("replan takes a route of another map", "route.mapId ~= graph.mapId or graph.nodes[route.to] == nil",
     "graph.nodes[route.to] == nil"),
)


class RoadGraphSpecTest(lua_spec.LuaSpecCase):
    """The road graph spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "road_graph_spec.lua"
    MODULES = (UNITS, ROADS)
    MUTATED = ROADS
    MUTANTS = ROAD_MUTANTS


if __name__ == "__main__":
    unittest.main()

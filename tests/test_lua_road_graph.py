# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua road graph spec under each installed runtime, Lua 5.4 included; prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

UNITS = lua_spec.ROOT / "lua" / "bullshift" / "Units.lua"
ROADS = lua_spec.ROOT / "lua" / "bullshift" / "RoadGraph.lua"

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
    ("revision bound off by one", "graph.revision >= RoadGraph.MAX_REVISION",
     "graph.revision > RoadGraph.MAX_REVISION"),
    ("route of another map accepted", "    if route.mapId ~= graph.mapId then\n", "    if false then\n"),
    ("broken chain accepted", "        if graph.edges[id].from ~= at then\n", "        if false then\n"),
    ("wrong end accepted", "    if at ~= route.to or graph.nodes[at] == nil then\n", "    if false then\n"),
    ("revision drift accepted", "    if edge.revision ~= route.revisions[id] then\n", "    if false then\n"),
    ("off route reported on route", "    return { onRoute = false }\n",
     "    return { onRoute = true, travelled = 0, remaining = route.length }\n"),
    ("metres past the edge accepted", "metres > edge.length then", "metres > edge.length + 1 then"),
    ("reopen keeps the old revision", "edge.closed, edge.revision = false, revision", "edge.closed = false"),
    ("reopen of an open edge accepted", "    if not edge.closed then\n", "    if false then\n"),
    ("replan drives on a closed edge",
     '    if not usable(edge, vehicle) then\n        return nil, "manual guidance: edge "',
     '    if false then\n        return nil, "manual guidance: edge "'),
    ("replan drops the edge it stands on", "edges = { edgeId },", "edges = {},"),
    ("replan forgets the edge length", "    local length = edge.length\n", "    local length = 0\n"),
    ("replan hides the manual fallback", 'return nil, "manual guidance: " .. reason', "return nil, reason"),
    ("replan takes a route of another map", "route.mapId ~= graph.mapId or graph.nodes[route.to] == nil",
     "graph.nodes[route.to] == nil"),
    ("graph metatable read", 'metatableProblem(graph, "graph")', "nil"),
    ("edge metatable read", 'metatableProblem(spec, "edge")', "nil"),
    ("edge changes metatable read", 'metatableProblem(changes, "edge changes")', "nil"),
    ("vehicle metatable read", 'metatableProblem(vehicle, "vehicle")', "nil"),
    (
        "checked route metatable read",
        "function RoadGraph.checkRoute(graph, route)\n"
        '    local problem = graphProblem(graph) or metatableProblem(route, "route")',
        "function RoadGraph.checkRoute(graph, route)\n    local problem = graphProblem(graph)",
    ),
    (
        "replanned route metatable read",
        "function RoadGraph.replan(graph, route, edgeId, metres)\n"
        '    local problem = graphProblem(graph) or metatableProblem(route, "route")',
        "function RoadGraph.replan(graph, route, edgeId, metres)\n    local problem = graphProblem(graph)",
    ),
    ("route edges metatable read", 'metatableProblem(route.edges, "route edges")', "nil"),
    ("route revisions metatable read", 'metatableProblem(route.revisions, "route revisions")', "nil"),
    (
        "route length unchecked",
        '    if type(length) ~= "number" or length ~= length or length < 0 or length == math.huge then\n',
        "    if false then\n",
    ),
    ("negative route length accepted", " or length < 0 or length == math.huge then", " or length == math.huge then"),
    ("route length that is no number accepted", " or length ~= length or length < 0 or", " or length < 0 or"),
    ("infinite route length accepted", " or length < 0 or length == math.huge then", " or length < 0 then"),
    ("edge id read by tostring", '"no edge " .. shown(id)', '"no edge " .. tostring(id)'),
    ("route edge read by tostring", '"edge " .. shown(id)', '"edge " .. tostring(id)'),
    ("route revision read by tostring", "shown(route.revisions[id])", "tostring(route.revisions[id])"),
    ("route map read by tostring", "shown(route.mapId)", "tostring(route.mapId)"),
    ("route ends compared unchecked", "    if not isText(route.from) or not isText(route.to) then\n",
     "    if false then\n"),
    ("route start unchecked", "if not isText(route.from) or not isText(route.to) then", "if not isText(route.to) then"),
    ("route goal unchecked", "if not isText(route.from) or not isText(route.to) then",
     "if not isText(route.from) then"),
    ("changed length dropped", "= fields.length + 0.0, fields.width", "= edge.length, fields.width"),
    ("changed height dropped", "fields.width, fields.height, revision\n", "fields.width, edge.height, revision\n"),
    ("empty edge changes accepted", "    if next(changes) == nil then\n", "    if false then\n"),
    ("unknown edge change accepted",
     '        if name ~= "length" and name ~= "width" and name ~= "height" then\n', "        if false then\n"),
    ("edge ends swapped", "from = edge.from, to = edge.to, length = edge.length",
     "from = edge.to, to = edge.from, length = edge.length"),
    (
        "reopen past the last revision accepted",
        "    if revision == nil then\n        return nil, reason\n    end\n    edge.closed, edge.revision = false,",
        "    edge.closed, edge.revision = false,",
    ),
    ("endless route planned", '    if length == math.huge then\n        return nil, "the shortest',
     '    if false then\n        return nil, "the shortest'),
    ("endless route replanned", '    if length == math.huge then\n        return nil, "manual',
     '    if false then\n        return nil, "manual'),
    (
        "heap never sifts down",
        "    while 2 * index <= size do",
        "    while false do",
    ),
    (
        "heap compares the left child only",
        "        if child < size and before(heap[child + 1], heap[child]) then\n",
        "        if false then\n",
    ),
    (
        "planned route takes the width as its height",
        "height = vehicle.height }\n    for index = #reversed",
        "height = vehicle.width }\n    for index = #reversed",
    ),
    (
        "replanned route takes the width as its height",
        "width = vehicle.width, height = vehicle.height }\n    -- Summed",
        "width = vehicle.width, height = vehicle.width }\n    -- Summed",
    ),
    (
        "progress counts one earlier edge only",
        "travelled = travelled + graph.edges[id].length",
        "travelled = graph.edges[id].length",
    ),
    (
        "replan adds the rest as one sum",
        "    fresh.length = length\n",
        "    fresh.length = edge.length + rest.length\n",
    ),
    (
        "empty route at an unknown node accepted",
        "    if at ~= route.to or graph.nodes[at] == nil then\n",
        "    if at ~= route.to then\n",
    ),
    (
        "missing goal blamed on the start",
        "    if graph.nodes[from] == nil then\n        missing = from",
        "    if graph.nodes[from] == nil or not to then\n        missing = from",
    ),
    (
        "position metatable accepted",
        'metatableProblem(position, "node position")',
        "nil",
    ),
    (
        "missing node read by tostring",
        "shown(missing)",
        "tostring(missing)",
    ),
    ("hidden route keys ignored", "for _ in pairs(route.edges) do", "for _ = 1, #route.edges do"),
    ("negative remainder allowed", "if travelled > route.length then", "if false then"),
    ("equal parallel edge replaces the first", "cost < best[edge.to]", "cost <= best[edge.to]"),
    ("closed roads allowed in search", "if usable(edge, vehicle) and not done",
     "if vehicle.width <= edge.width and vehicle.height <= edge.height and not done"),
    ("earlier revision accepted after an edit", "edge.revision ~= route.revisions[id]",
     "edge.revision ~= route.revisions[id] and not usable(edge, route)"),
    ("replan keeps the old start", "from = edge.from, to = route.to", "from = route.from, to = route.to"),
    ("loop back to the start loses its tail", "ipairs(rest.edges)",
     "ipairs(edge.from == route.to and {} or rest.edges)"),
    ("progress stops at the graph edge count", "for index = 1, #route.edges do",
     "for index = 1, math.min(graph.edgeCount, #route.edges) do"),
    ("progress rounds down partial metres", "travelled = travelled + metres",
     "travelled = travelled + math.floor(metres)"),
    ("width admits the next double", "vehicle.width <= edge.width", "vehicle.width <= edge.width + 1e-15"),
    ("height admits the next double", "vehicle.height <= edge.height", "vehicle.height <= edge.height + 1e-15"),
    ("node retains caller position", "graph.nodes[id] = { east = position.east, north = position.north }",
     "graph.nodes[id] = position"),
)

# Defects only a runtime with an integer subtype shows.
ROAD_LUA54_MUTANTS = (
    ("integer search cost wraps", "local cost = entry.cost + edge.length",
     "local cost = entry.cost + (math.tointeger(edge.length) or edge.length)"),
    ("integer edge length", "length = spec.length + 0.0,", "length = spec.length,"),
    ("integer changed length", "= fields.length + 0.0, fields.width", "= fields.length, fields.width"),
    ("integer travelled metres", "local travelled = 0.0", "local travelled = 0"),
)

# The spec case each planted defect must fail.
ROAD_CASES = {
    "hidden route keys ignored":
        "checkRoute and progress refuse edge ids hidden outside a dense list",
    "negative remainder allowed":
        "progress refuses travel beyond the recorded length on a rebuilt map",
    "equal parallel edge replaces the first":
        "route improves the goal past stale parallel roads, a dead end and a cycle",
    "closed roads allowed in search":
        "route matches exhaustive walks with closures and vehicle limits",
    "earlier revision accepted after an edit":
        "only routes using an old revision fail after closing, reopening and editing a road",
    "replan keeps the old start":
        "a second closure behind allows replanning and one ahead can require manual guidance",
    "loop back to the start loses its tail":
        "replan can return through the start but cannot drive its first edge twice",
    "progress stops at the graph edge count":
        "progress uses the first occurrence in a long caller-supplied walk and checks the tail",
    "integer search cost wraps":
        "integer and float roads choose the same path and revisions across a large sum",
    "progress rounds down partial metres":
        "progress conserves rounded lengths at every joint and through the last metre",
    "width admits the next double":
        "one double above either clearance excludes the bridge from planning and replanning",
    "height admits the next double":
        "one double above either clearance excludes the bridge from planning and replanning",
    "node retains caller position":
        "caller edits to inputs, copies and plans leave the graph and other plans intact",
    "heap never sifts down":
        "route finds the shortest road in graphs with many branches of different lengths",
    "heap compares the left child only":
        "route finds the shortest road in graphs with many branches of different lengths",
    "planned route takes the width as its height":
        "a route and a replanned route keep the vehicle's own width and height",
    "replanned route takes the width as its height":
        "a route and a replanned route keep the vehicle's own width and height",
    "progress counts one earlier edge only":
        "replan after a closure ahead: the vehicle finishes its edge and turns off by the shortest open road",
    "replan adds the rest as one sum":
        "a replanned route has nothing left to drive at its goal, also when lengths round",
    "empty route at an unknown node accepted":
        "checkRoute refuses a route of another map, a broken chain, a wrong end and a vehicle the road no longer fits",
    "missing goal blamed on the start":
        "a missing end of an edge or route is the one the reason names",
    "position metatable accepted":
        "addNode refuses a position with a metatable even when it holds east and north itself",
    "missing node read by tostring":
        "a table used as a node, edge, map or revision name is named by its type",
    "zero measures accepted":
        "addEdge gives each edge the next revision and refuses edges that break the rules",
    "edge shorter than the straight line":
        "addEdge gives each edge the next revision and refuses edges that break the rules",
    "slack applied the wrong way":
        "addEdge accepts a length within LENGTH_SLACK below the straight line",
    "unavailable straight line reaches the arithmetic":
        "addEdge refuses nodes whose straight line is too large for a double, and adds nothing",
    "edge from a node to itself":
        "addEdge gives each edge the next revision and refuses edges that break the rules",
    "repeated edge id replaces the edge":
        "addEdge gives each edge the next revision and refuses edges that break the rules",
    "node cap off by one":
        "addNode and addEdge take MAX_NODES and MAX_EDGES and refuse one more",
    "edge cap off by one":
        "addNode and addEdge take MAX_NODES and MAX_EDGES and refuse one more",
    "width ignored":
        "route keeps a wide or a high vehicle off the narrow, low bridge",
    "height ignored":
        "route keeps a wide or a high vehicle off the narrow, low bridge",
    "closed edge routed":
        "closing an edge fails the routes over it by name, and only those (VS09)",
    "heap pops the largest key":
        "route takes the shortest road a car fits and records each edge's revision",
    "goal estimate added to the heap key":
        "route finds the shortest road when its edges are up to LENGTH_SLACK below their straight lines",
    "unavailable goal estimate reaches the arithmetic":
        "route plans past a node whose straight line to the goal is too large for a double",
    "tie goes to the later push":
        "route breaks a tie between roads of equal legs by the order the edges were added, every time",
    "goal never recognised":
        "route takes the shortest road a car fits and records each edge's revision",
    "change keeps the old revision":
        "changing an edge fails the routes over it, and a refused change changes nothing",
    "change skips the measure check":
        "changing an edge fails the routes over it, and a refused change changes nothing",
    "close keeps the old revision":
        "closing an edge fails the routes over it by name, and only those (VS09)",
    "revision bound off by one":
        "revisions stop at MAX_REVISION: no change reuses an old revision",
    "route of another map accepted":
        "checkRoute refuses a route of another map, a broken chain, a wrong end and a vehicle the road no longer fits",
    "broken chain accepted":
        "checkRoute refuses a route of another map, a broken chain, a wrong end and a vehicle the road no longer fits",
    "wrong end accepted":
        "checkRoute refuses a route of another map, a broken chain, a wrong end and a vehicle the road no longer fits",
    "revision drift accepted":
        "closing an edge fails the routes over it by name, and only those (VS09)",
    "off route reported on route":
        "progress measures travelled and remaining metres and reports a vehicle off the route",
    "metres past the edge accepted":
        "progress measures travelled and remaining metres and reports a vehicle off the route",
    "reopen keeps the old revision":
        "reopening a closed edge, as when a dynamic obstacle clears, lets new routes use it again",
    "reopen of an open edge accepted":
        "reopening a closed edge, as when a dynamic obstacle clears, lets new routes use it again",
    "replan drives on a closed edge":
        "replan falls back to manual guidance when the vehicle cannot go on by itself (issue 157)",
    "replan drops the edge it stands on":
        "replan after a closure ahead: the vehicle finishes its edge and turns off by the shortest open road",
    "replan forgets the edge length":
        "replan after a closure ahead: the vehicle finishes its edge and turns off by the shortest open road",
    "replan hides the manual fallback":
        "replan falls back to manual guidance when the vehicle cannot go on by itself (issue 157)",
    "replan takes a route of another map":
        "replan refuses an unknown edge, metres off the edge and a route of another map",
    "graph metatable read":
        "every road graph function refuses metatables on each table argument",
    "edge metatable read":
        "every road graph function refuses metatables on each table argument",
    "edge changes metatable read":
        "changeEdge refuses changes that name no field or another field, and changes nothing",
    "vehicle metatable read":
        "every road graph function refuses metatables on each table argument",
    "checked route metatable read":
        "every road graph function refuses metatables on each table argument",
    "replanned route metatable read":
        "every road graph function refuses metatables on each table argument",
    "route edges metatable read":
        "route edges or revisions with a metatable are refused without reading them",
    "route revisions metatable read":
        "route edges or revisions with a metatable are refused without reading them",
    "route length unchecked":
        "checkRoute and progress refuse a route length that is no finite number from zero up",
    "negative route length accepted":
        "checkRoute and progress refuse a route length that is no finite number from zero up",
    "route length that is no number accepted":
        "checkRoute and progress refuse a route length that is no finite number from zero up",
    "edge id read by tostring":
        "a table used as a node, edge, map or revision name is named by its type",
    "route edge read by tostring":
        "a table used as a node, edge, map or revision name is named by its type",
    "route revision read by tostring":
        "a table used as a node, edge, map or revision name is named by its type",
    "route map read by tostring":
        "a table used as a node, edge, map or revision name is named by its type",
    "infinite route length accepted":
        "checkRoute and progress refuse a route length that is no finite number from zero up",
    "route ends compared unchecked":
        "checkRoute and progress refuse route ends that are no names before comparing them",
    "route start unchecked":
        "a table used as a node, edge, map or revision name is named by its type",
    "route goal unchecked":
        "a table used as a node, edge, map or revision name is named by its type",
    "changed length dropped":
        "changing an edge's length and height shows in the edge and in the next route",
    "changed height dropped":
        "changing an edge's length and height shows in the edge and in the next route",
    "empty edge changes accepted":
        "changeEdge refuses changes that name no field or another field, and changes nothing",
    "unknown edge change accepted":
        "changeEdge refuses changes that name no field or another field, and changes nothing",
    "edge ends swapped":
        "edge returns a copy",
    "reopen past the last revision accepted":
        "revisions stop at MAX_REVISION: no change reuses an old revision",
    "endless route planned":
        "a route too long for a double is refused, so progress never returns a value that is no number",
    "endless route replanned":
        "a route too long for a double is refused, so progress never returns a value that is no number",
    "integer edge length":
        "roads of the largest integer length do not wrap",
    "integer changed length":
        "roads of the largest integer length do not wrap",
    "integer travelled metres":
        "RoadGraph integer limits match float inputs",
}


class RoadGraphSpecTest(lua_spec.Lua54SpecCase):
    """The road graph spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "road_graph_spec.lua"
    MODULES = (UNITS, ROADS)
    MUTATED = ROADS
    MUTANTS = ROAD_MUTANTS
    LUA54_MUTANTS = ROAD_LUA54_MUTANTS
    MUTANT_CASES = ROAD_CASES


if __name__ == "__main__":
    unittest.main()

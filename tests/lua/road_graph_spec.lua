-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/RoadGraph.lua, run outside the game.
-- usage: lua5.1 road_graph_spec.lua <path to Units.lua> <path to RoadGraph.lua>
-- The graph needs the units module loaded first. Output and exit status come from tests/lua/spec_harness.lua.

dofile(arg[1])
local Roads = dofile(arg[2])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

local CAR = { width = 2, height = 2 }
local WIDE = { width = 5, height = 4 }
local HIGH = { width = 2, height = 4.5 }

--- Return the map position at east, north.
local function at(east, north)
    return { east = east, north = north }
end

--- Return a graph of map-1 with nodes A(0,0), B(100,0), C(200,0), D(100,60) and edges A-B-C over a narrow, low
-- bridge (e2: 3.5 m wide, 4 m high) and A-D-C on a wide road (5.5 m wide, 5 m high), all directed towards C.
local function bridgeGraph()
    local graph = assert(Roads.new("map-1"))
    for _, node in ipairs({ { "A", at(0, 0) }, { "B", at(100, 0) }, { "C", at(200, 0) }, { "D", at(100, 60) } }) do
        assert(Roads.addNode(graph, node[1], node[2])) -- bound: four nodes
    end
    local edges = {
        { id = "e1", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e2", from = "B", to = "C", length = 100, width = 3.5, height = 4 },
        { id = "e3", from = "A", to = "D", length = 120, width = 5.5, height = 5 },
        { id = "e4", from = "D", to = "C", length = 120, width = 5.5, height = 5 },
    }
    for _, edge in ipairs(edges) do -- bound: four edges
        assert(Roads.addEdge(graph, edge))
    end
    return graph
end

--- Return the edge ids of a route joined with commas.
local function path(route)
    return table.concat(route.edges, ",")
end

--- Return metres as text that is the same on every runtime: Lua 5.4 prints a whole float with a decimal point.
local function metres(value)
    return string.format("%g", value)
end

case("new needs a map id and starts at revision zero", function()
    expectRefused("map id", Roads.new(""))
    expectRefused("map id", Roads.new(nil))
    expectEqual(assert(Roads.new("map-1")).revision, 0, "revision")
end)

case("addNode refuses a bad id, a repeated id and a position without finite east and north", function()
    local graph = assert(Roads.new("map-1"))
    expectEqual(Roads.addNode(graph, "A", at(0, 0)), true, "first node")
    expectRefused("node id", Roads.addNode(graph, "", at(1, 1)))
    expectRefused("already in the graph", Roads.addNode(graph, "A", at(5, 5)))
    for _, bad in ipairs({ 42, at(1, nil), at(0 / 0, 1), at(1, math.huge), { x = 1, z = 2 } }) do -- bound: five
        expectRefused("finite east and north", Roads.addNode(graph, "B", bad))
    end
    expectRefused("finite east and north", Roads.addNode(graph, "B", nil))
    expectEqual(graph.nodeCount, 1, "node count")
end)

case("addNode and addEdge take MAX_NODES and MAX_EDGES and refuse one more", function()
    local nodes, edges = Roads.MAX_NODES, Roads.MAX_EDGES
    Roads.MAX_NODES, Roads.MAX_EDGES = 2, 1
    local graph = assert(Roads.new("map-1"))
    local first = Roads.addNode(graph, "A", at(0, 0))
    local second = Roads.addNode(graph, "B", at(10, 0))
    local third = { Roads.addNode(graph, "C", at(20, 0)) }
    local edge = Roads.addEdge(graph, { id = "e1", from = "A", to = "B", length = 10, width = 3, height = 4 })
    local extra = { Roads.addEdge(graph, { id = "e2", from = "B", to = "A", length = 10, width = 3, height = 4 }) }
    Roads.MAX_NODES, Roads.MAX_EDGES = nodes, edges
    expectEqual(tostring(first) .. tostring(second) .. tostring(edge), "truetrue1", "within the caps")
    expectRefused("the most it takes", third[1], third[2])
    expectRefused("the most it takes", extra[1], extra[2])
end)

case("addEdge gives each edge the next revision and refuses edges that break the rules", function()
    local graph = bridgeGraph()
    expectEqual(graph.revision, 4, "four edges")
    expectEqual(assert(Roads.edge(graph, "e3")).revision, 3, "third edge")
    local good = { id = "e5", from = "B", to = "D", length = 60, width = 3, height = 4 }
    local function with(field, value)
        local spec = {}
        for key, item in pairs(good) do -- bound: six fields
            spec[key] = item
        end
        spec[field] = value
        return Roads.addEdge(graph, spec)
    end
    expectRefused("non-empty string id", Roads.addEdge(graph, "e5"))
    expectRefused("non-empty string id", with("id", ""))
    expectRefused("e1 is already in the graph", with("id", "e1"))
    expectRefused("node X is not in the graph", with("to", "X"))
    expectRefused("node Y is not in the graph", with("from", "Y"))
    expectRefused("two different nodes", with("to", "B"))
    expectRefused("shorter than the straight line", with("length", 59.9))
    for _, field in ipairs({ "length", "width", "height" }) do -- bound: three fields
        for _, bad in ipairs({ 0, -1, 0 / 0, math.huge, "3" }) do -- bound: five values
            expectRefused("finite numbers above zero", with(field, bad))
        end
    end
    expectEqual(graph.revision, 4, "nothing added")
    expectEqual(with("length", 60), 5, "exactly the straight line")
end)

case("addEdge accepts a length within LENGTH_SLACK below the straight line", function()
    local graph = assert(Roads.new("map-1"))
    assert(Roads.addNode(graph, "A", at(0, 0)))
    assert(Roads.addNode(graph, "B", at(3, 4)))
    expectEqual(Roads.addEdge(graph, { id = "e1", from = "A", to = "B", length = 5 - Roads.LENGTH_SLACK / 2,
        width = 3, height = 4 }), 1, "inside the slack")
    expectRefused("shorter than the straight line", Roads.addEdge(graph, { id = "e2", from = "A", to = "B",
        length = 5 - 2 * Roads.LENGTH_SLACK, width = 3, height = 4 }))
end)

case("addEdge refuses nodes whose straight line is too large for a double, and adds nothing", function()
    local graph = assert(Roads.new("map-1"))
    assert(Roads.addNode(graph, "W", at(-1e308, 0)))
    assert(Roads.addNode(graph, "E", at(1e308, 0)))
    expectRefused("too large for a double", Roads.addEdge(graph, { id = "we", from = "W", to = "E", length = 1e308,
        width = 3, height = 4 }))
    expectEqual(graph.revision, 0, "nothing added")
    expectEqual(Roads.edge(graph, "we"), nil, "no edge")
end)

case("route takes the shortest road a car fits and records each edge's revision", function()
    local route = assert(Roads.route(bridgeGraph(), "A", "C", CAR))
    expectEqual(path(route), "e1,e2", "edges")
    expectEqual(route.length, 200, "length")
    expectEqual(route.revisions.e1 .. "," .. route.revisions.e2, "1,2", "revisions")
    expectEqual(route.mapId .. route.from .. route.to .. route.width .. route.height, "map-1AC22", "request")
end)

case("route keeps a wide or a high vehicle off the narrow, low bridge", function()
    local graph = bridgeGraph()
    local wide = assert(Roads.route(graph, "A", "C", WIDE))
    expectEqual(path(wide) .. " " .. metres(wide.length), "e3,e4 240", "wide vehicle")
    local high = assert(Roads.route(graph, "A", "C", HIGH))
    expectEqual(path(high), "e3,e4", "high vehicle")
    local fits = assert(Roads.route(graph, "A", "C", { width = 3.5, height = 4 }))
    expectEqual(path(fits), "e1,e2", "exactly the bridge's width and height")
end)

case("route refuses when no open road fits the vehicle, and roads are one way", function()
    local graph = bridgeGraph()
    expectRefused("no route from A to C", Roads.route(graph, "A", "C", { width = 6, height = 4 }))
    expectRefused("no route from C to A", Roads.route(graph, "C", "A", CAR))
end)

case("route from a node to itself is empty and holds", function()
    local graph = bridgeGraph()
    local route = assert(Roads.route(graph, "B", "B", CAR))
    expectEqual(#route.edges .. " " .. metres(route.length), "0 0", "empty route")
    expectEqual(Roads.checkRoute(graph, route), true, "holds")
end)

case("route refuses an unknown node and a vehicle without a finite width and height above zero", function()
    local graph = bridgeGraph()
    expectRefused("node X is not in the graph", Roads.route(graph, "X", "C", CAR))
    expectRefused("node Y is not in the graph", Roads.route(graph, "A", "Y", CAR))
    for _, bad in ipairs({ { width = 0, height = 2 }, { width = 2 }, { width = 0 / 0, height = 2 }, "car" }) do
        expectRefused("vehicle must have", Roads.route(graph, "A", "C", bad)) -- bound: four vehicles
    end
end)

--- Return a graph of map-1 whose nodes all stand at one place, so an edge may have any length: `edges` lists
-- { id, from, to, length }, each 3 m wide and 5 m high.
local function lengthGraph(nodes, edges)
    local graph = assert(Roads.new("map-1"))
    for _, id in ipairs(nodes) do -- bound: the nodes given
        assert(Roads.addNode(graph, id, at(0, 0)))
    end
    for _, edge in ipairs(edges) do -- bound: the edges given
        assert(Roads.addEdge(graph, { id = edge[1], from = edge[2], to = edge[3], length = edge[4], width = 3,
            height = 5 }))
    end
    return graph
end

--- Return the shortest distance from node 1 to node `count` over `edges` { id, from, to, length } by trying every
-- edge `count` times, or nil when no road leads there: a second method to check the planner against.
local function shortestByRounds(edges, count)
    local best = { ["1"] = 0 }
    for _ = 1, count do -- bound: the number of nodes
        for _, edge in ipairs(edges) do -- bound: the edges given
            local reached = best[edge[2]] and best[edge[2]] + edge[4]
            if reached and (best[edge[3]] == nil or reached < best[edge[3]]) then
                best[edge[3]] = reached
            end
        end
    end
    return best[tostring(count)]
end

case("route finds the shortest road in graphs with many branches of different lengths", function()
    local seed, found = 1, 0
    local function draw(max)
        seed = (seed * 1103 + 12345) % 65536
        return math.floor(seed / 65536 * max) + 1
    end
    for number = 1, 60 do -- bound: sixty graphs
        local edges = {}
        for index = 1, 40 do -- bound: forty edges
            local from = draw(12)
            edges[index] = { "e" .. index, tostring(from), tostring((from + draw(11) - 1) % 12 + 1), draw(90) }
        end
        local graph = lengthGraph({ "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12" }, edges)
        local route, known = Roads.route(graph, "1", "12", CAR), shortestByRounds(edges, 12)
        expectEqual(route and metres(route.length), known and metres(known), "graph " .. number)
        found = found + (route and 1 or 0)
    end
    expectEqual(found > 30, true, "most graphs have a road")
end)

case("equal roads with unequal legs: the road whose first leg is shorter wins, whatever was added first", function()
    local graph = lengthGraph({ "A", "S", "N", "C" },
        { { "s1", "A", "S", 60 }, { "s2", "S", "C", 40 }, { "n1", "A", "N", 40 }, { "n2", "N", "C", 60 } })
    for _ = 1, 3 do -- bound: three runs
        expectEqual(path(assert(Roads.route(graph, "A", "C", CAR))), "n1,n2", "N is reached before S")
    end
end)

case("a route and a replanned route keep the vehicle's own width and height", function()
    local graph = bridgeGraph()
    assert(Roads.addEdge(graph, { id = "e5", from = "B", to = "D", length = 60, width = 6, height = 5 }))
    local route = assert(Roads.route(graph, "A", "C", HIGH))
    expectEqual(route.width .. " " .. route.height, "2 4.5", "planned")
    local fresh = assert(Roads.replan(graph, route, "e1", 10))
    expectEqual(path(fresh), "e1,e5,e4", "still kept off the low bridge")
    expectEqual(fresh.width .. " " .. fresh.height, "2 4.5", "replanned")
end)

case("route breaks a tie between roads of equal legs by the order the edges were added, every time", function()
    local graph = assert(Roads.new("map-1"))
    for _, node in ipairs({ { "A", at(0, 0) }, { "N", at(50, 30) }, { "S", at(50, -30) }, { "C", at(100, 0) } }) do
        assert(Roads.addNode(graph, node[1], node[2])) -- bound: four nodes
    end
    for _, edge in ipairs({ { "s1", "A", "S" }, { "n1", "A", "N" }, { "s2", "S", "C" }, { "n2", "N", "C" } }) do
        assert(Roads.addEdge(graph, { id = edge[1], from = edge[2], to = edge[3], length = 60, width = 3, height = 4 }))
    end
    for _ = 1, 3 do -- bound: three runs
        expectEqual(path(assert(Roads.route(graph, "A", "C", CAR))), "s1,s2", "first added wins")
    end
end)

case("route finds the shortest road when the road heading towards the goal is the long one", function()
    local graph = assert(Roads.new("map-1"))
    for _, node in ipairs({ { "A", at(0, 0) }, { "X", at(90, 0) }, { "Y", at(0, 50) }, { "C", at(100, 0) } }) do
        assert(Roads.addNode(graph, node[1], node[2])) -- bound: four nodes
    end
    local edges = { { "ax", "A", "X", 90 }, { "xc", "X", "C", 400 }, { "ay", "A", "Y", 50 }, { "yc", "Y", "C", 120 } }
    for _, edge in ipairs(edges) do -- bound: four edges
        assert(Roads.addEdge(graph, { id = edge[1], from = edge[2], to = edge[3], length = edge[4], width = 3,
            height = 4 }))
    end
    local route = assert(Roads.route(graph, "A", "C", CAR))
    expectEqual(path(route) .. " " .. metres(route.length), "ay,yc 170", "shortest")
end)

case("route plans past a node whose straight line to the goal is too large for a double", function()
    local graph = assert(Roads.new("map-1"))
    local nodes = { { "S", at(-5e307, 0) }, { "X", at(-1e308, 0) }, { "M", at(0, 0) }, { "T", at(1e308, 0) } }
    for _, node in ipairs(nodes) do
        assert(Roads.addNode(graph, node[1], node[2])) -- bound: four nodes
    end
    for _, edge in ipairs({ { "sx", "S", "X", 5e307 }, { "sm", "S", "M", 5e307 }, { "mt", "M", "T", 1e308 } }) do
        assert(Roads.addEdge(graph, { id = edge[1], from = edge[2], to = edge[3], length = edge[4], width = 3,
            height = 4 })) -- bound: three edges
    end
    local route = assert(Roads.route(graph, "S", "T", CAR))
    expectEqual(path(route), "sm,mt", "the route past M")
    expectEqual(route.length, 5e307 + 1e308, "length")
end)

case("route finds the shortest road when its edges are up to LENGTH_SLACK below their straight lines", function()
    local slack = Roads.LENGTH_SLACK
    local graph = assert(Roads.new("map-1"))
    for _, node in ipairs({ { "S", at(0, 0) }, { "M", at(5, 0) }, { "N", at(7.5, 0) }, { "G", at(10, 0) } }) do
        assert(Roads.addNode(graph, node[1], node[2])) -- bound: four nodes
    end
    local edges = { { "sg", "S", "G", 10 - slack }, { "sm", "S", "M", 5 }, { "mn", "M", "N", 2.5 - slack },
        { "ng", "N", "G", 2.5 - slack } }
    for _, edge in ipairs(edges) do -- bound: four edges
        assert(Roads.addEdge(graph, { id = edge[1], from = edge[2], to = edge[3], length = edge[4], width = 3,
            height = 4 }))
    end
    local route = assert(Roads.route(graph, "S", "G", CAR))
    expectEqual(path(route), "sm,mn,ng", "two slack edges beat one")
    expectEqual(route.length, 5 + (2.5 - slack) + (2.5 - slack), "length")
end)

case("closing an edge fails the routes over it by name, and only those (VS09)", function()
    local graph = bridgeGraph()
    local over = assert(Roads.route(graph, "A", "C", CAR))
    local other = assert(Roads.route(graph, "A", "D", CAR))
    expectEqual(Roads.closeEdge(graph, "e2"), 5, "new revision")
    local reason = "edge e2 changed since the route was planned (revision 5, route has 2)"
    expectRefused(reason, Roads.checkRoute(graph, over))
    expectEqual(Roads.checkRoute(graph, other), true, "unaffected route")
    expectEqual(path(assert(Roads.route(graph, "A", "C", CAR))), "e3,e4", "replanned")
    expectRefused("already closed", Roads.closeEdge(graph, "e2"))
    expectRefused("no edge e9", Roads.closeEdge(graph, "e9"))
    expectEqual(graph.revision, 5, "refusals change nothing")
end)

case("changing an edge fails the routes over it, and a refused change changes nothing", function()
    local graph = bridgeGraph()
    local over = assert(Roads.route(graph, "A", "C", CAR))
    local wide = assert(Roads.route(graph, "A", "C", WIDE))
    expectEqual(Roads.changeEdge(graph, "e1", { width = 2.5 }), 5, "narrowed")
    expectRefused("edge e1 changed", Roads.checkRoute(graph, over))
    expectEqual(Roads.checkRoute(graph, wide), true, "route not over e1")
    local edge = assert(Roads.edge(graph, "e1"))
    expectEqual(edge.width .. " " .. metres(edge.length) .. " " .. edge.height, "2.5 100 5", "other fields kept")
    expectRefused("shorter than the straight line", Roads.changeEdge(graph, "e1", { length = 99 }))
    expectRefused("finite numbers above zero", Roads.changeEdge(graph, "e1", { height = 0 }))
    expectRefused("must be a table", Roads.changeEdge(graph, "e1", 3))
    expectRefused("no edge e9", Roads.changeEdge(graph, "e9", { width = 3 }))
    expectEqual(graph.revision .. " " .. assert(Roads.edge(graph, "e1")).width, "5 2.5", "unchanged after refusals")
end)

case("changing an edge's length and height shows in the edge and in the next route", function()
    local graph = bridgeGraph()
    expectEqual(Roads.changeEdge(graph, "e1", { length = 130 }), 5, "lengthened")
    expectEqual(Roads.changeEdge(graph, "e1", { height = 4.5 }), 6, "lowered")
    local edge = assert(Roads.edge(graph, "e1"))
    expectEqual(metres(edge.length) .. " " .. edge.width .. " " .. edge.height, "130 6 4.5", "changed fields")
    expectEqual(metres(assert(Roads.route(graph, "A", "C", CAR)).length), "230", "route over the longer edge")
end)

case("changeEdge refuses changes that name no field or another field, and changes nothing", function()
    local graph = bridgeGraph()
    expectRefused("must name length, width or height", Roads.changeEdge(graph, "e1", {}))
    local raising = setmetatable({ width = 3 }, { __index = function() error("field read") end })
    expectRefused("edge changes must be a plain table without a metatable", Roads.changeEdge(graph, "e1", raising))
    expectRefused("height only, not widht", Roads.changeEdge(graph, "e1", { widht = 3 }))
    expectRefused("height only, not closed", Roads.changeEdge(graph, "e1", { width = 3, closed = true }))
    expectEqual(graph.revision .. " " .. assert(Roads.edge(graph, "e1")).width, "4 6", "unchanged after refusals")
end)

case("checkRoute refuses a route of another map, a broken chain, a wrong end and a vehicle the road no longer fits",
    function()
        local graph = bridgeGraph()
        local route = assert(Roads.route(graph, "A", "C", CAR))
        local function changed(field, value)
            local copy = { mapId = route.mapId, from = route.from, to = route.to, edges = { "e1", "e2" },
                revisions = route.revisions, length = route.length, width = route.width, height = route.height }
            copy[field] = value
            return Roads.checkRoute(graph, copy)
        end
        expectEqual(changed("length", 200), true, "unchanged copy holds")
        expectRefused("for map map-2", changed("mapId", "map-2"))
        expectRefused("does not start where the route stands", changed("edges", { "e2", "e1" }))
        expectRefused("does not start where the route stands", changed("from", "B"))
        expectRefused("does not end at D", changed("to", "D"))
        expectRefused("does not end at", changed("edges", { "e1" }))
        expectRefused("closed or does not fit", changed("width", 4))
        expectRefused("route vehicle must have", changed("height", 0))
        expectRefused("not in the graph", changed("edges", { "e1", "e7" }))
        expectRefused("with edges and revisions", changed("revisions", nil))
        expectRefused("route does not end at Z", Roads.checkRoute(graph, { mapId = "map-1", from = "Z", to = "Z",
            edges = {}, revisions = {}, length = 0, width = 2, height = 2 }))
        expectRefused("with edges and revisions", Roads.checkRoute(graph, "route"))
    end)

case("progress measures travelled and remaining metres and reports a vehicle off the route", function()
    local graph = bridgeGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    local mid = assert(Roads.progress(graph, route, "e2", 50))
    expectEqual(metres(mid.travelled) .. " " .. metres(mid.remaining), "150 50", "on e2")
    expectEqual(mid.onRoute, true, "on the route")
    local start = assert(Roads.progress(graph, route, "e1", 0))
    expectEqual(metres(start.travelled) .. " " .. metres(start.remaining), "0 200", "at the start")
    local finish = assert(Roads.progress(graph, route, "e2", 100))
    expectEqual(finish.remaining, 0, "at the end")
    expectEqual(assert(Roads.progress(graph, route, "e3", 10)).onRoute, false, "off the route")
    expectRefused("from 0 to its length 100", Roads.progress(graph, route, "e2", 100.5))
    expectRefused("from 0 to its length", Roads.progress(graph, route, "e2", -1))
    expectRefused("from 0 to its length", Roads.progress(graph, route, "e2", 0 / 0))
    expectRefused("no edge e9", Roads.progress(graph, route, "e9", 0))
    assert(Roads.closeEdge(graph, "e2"))
    expectRefused("edge e2 changed", Roads.progress(graph, route, "e1", 10))
end)

--- Return the bridge graph with one more wide road e5 from B to D (60 m), so a vehicle on e1 can turn off at B.
local function turnOffGraph()
    local graph = bridgeGraph()
    assert(Roads.addEdge(graph, { id = "e5", from = "B", to = "D", length = 60, width = 6, height = 5 }))
    return graph
end

case("reopening a closed edge, as when a dynamic obstacle clears, lets new routes use it again", function()
    local graph = bridgeGraph()
    local before = assert(Roads.route(graph, "A", "C", CAR))
    assert(Roads.closeEdge(graph, "e2"))
    local during = assert(Roads.route(graph, "A", "C", CAR))
    expectEqual(Roads.reopenEdge(graph, "e2"), 6, "new revision")
    expectEqual(assert(Roads.edge(graph, "e2")).revision .. " " .. tostring(assert(Roads.edge(graph, "e2")).closed),
        "6 false", "edge open with the new revision")
    expectEqual(path(assert(Roads.route(graph, "A", "C", CAR))), "e1,e2", "bridge used again")
    expectEqual(Roads.checkRoute(graph, during), true, "route planned during the closure holds")
    expectRefused("edge e2 changed", Roads.checkRoute(graph, before))
    expectRefused("already open", Roads.reopenEdge(graph, "e2"))
    expectRefused("no edge e9", Roads.reopenEdge(graph, "e9"))
    expectEqual(graph.revision, 6, "refusals change nothing")
end)

case("replan after a closure ahead: the vehicle finishes its edge and turns off by the shortest open road", function()
    local graph = turnOffGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    expectEqual(path(route), "e1,e2", "first plan")
    assert(Roads.closeEdge(graph, "e2"))
    local fresh = assert(Roads.replan(graph, route, "e1", 30))
    expectEqual(path(fresh) .. " " .. metres(fresh.length), "e1,e5,e4 280", "new route")
    expectEqual(fresh.from .. fresh.to .. fresh.width .. fresh.height, "AC22", "same goal and vehicle")
    expectEqual(Roads.checkRoute(graph, fresh), true, "new route holds")
    local at = assert(Roads.progress(graph, fresh, "e1", 30))
    expectEqual(metres(at.travelled) .. " " .. metres(at.remaining), "30 250", "progress counts from the start of e1")
    local last = assert(Roads.progress(graph, fresh, "e4", 10))
    expectEqual(metres(last.travelled) .. " " .. metres(last.remaining), "170 110", "every earlier edge counts")
end)

case("a replanned route has nothing left to drive at its goal, also when lengths round", function()
    local graph = lengthGraph({ "A", "B", "C", "D" },
        { { "ab", "A", "B", 0.1 }, { "bc", "B", "C", 0.2 }, { "cd", "C", "D", 0.3 } })
    local route = assert(Roads.route(graph, "A", "D", CAR))
    expectEqual(assert(Roads.progress(graph, route, "cd", 0.3)).remaining, 0, "planned")
    local fresh = assert(Roads.replan(graph, route, "ab", 0))
    expectEqual(assert(Roads.progress(graph, fresh, "cd", 0.3)).remaining, 0, "replanned")
end)

case("replan after leaving the route plans from the edge the vehicle is on", function()
    local graph = turnOffGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    expectEqual(assert(Roads.progress(graph, route, "e3", 40)).onRoute, false, "left the route")
    local fresh = assert(Roads.replan(graph, route, "e3", 40))
    expectEqual(path(fresh) .. " " .. metres(fresh.length), "e3,e4 240", "from e3")
end)

case("replan on the last edge gives a route of that edge alone", function()
    local graph = bridgeGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    local fresh = assert(Roads.replan(graph, route, "e2", 100))
    expectEqual(path(fresh) .. " " .. metres(fresh.length), "e2 100", "last edge")
    expectEqual(assert(Roads.progress(graph, fresh, "e2", 100)).remaining, 0, "at the goal")
end)

case("replan falls back to manual guidance when the vehicle cannot go on by itself (issue 157)", function()
    local graph = bridgeGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    assert(Roads.closeEdge(graph, "e2"))
    expectRefused("manual guidance: no route from B to C", Roads.replan(graph, route, "e1", 50))
    expectRefused("manual guidance: edge e2 is closed", Roads.replan(graph, route, "e2", 10))
    assert(Roads.changeEdge(graph, "e3", { width = 1.5 }))
    expectRefused("manual guidance: edge e3 is closed or does not fit", Roads.replan(graph, route, "e3", 0))
end)

case("replan refuses an unknown edge, metres off the edge and a route of another map", function()
    local graph = turnOffGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    expectRefused("no edge e9", Roads.replan(graph, route, "e9", 0))
    expectRefused("from 0 to its length 100", Roads.replan(graph, route, "e1", 100.5))
    expectRefused("from 0 to its length", Roads.replan(graph, route, "e1", -0.5))
    local other = { mapId = "map-2", to = "C", width = 2, height = 2 }
    expectRefused("route of map map-1", Roads.replan(graph, other, "e1", 0))
    expectRefused("with a goal in the graph", Roads.replan(graph, { mapId = "map-1", to = "Z" }, "e1", 0))
    expectRefused("route vehicle must have", Roads.replan(graph, { mapId = "map-1", to = "C" }, "e1", 0))
    expectRefused("graph must be", Roads.replan({}, route, "e1", 0))
end)

case("revisions stop at MAX_REVISION: no change reuses an old revision", function()
    local graph = bridgeGraph()
    graph.revision = Roads.MAX_REVISION - 1
    expectEqual(Roads.closeEdge(graph, "e1"), Roads.MAX_REVISION, "last revision")
    expectRefused("used up", Roads.closeEdge(graph, "e2"))
    expectRefused("used up", Roads.changeEdge(graph, "e2", { width = 3 }))
    expectRefused("used up", Roads.reopenEdge(graph, "e1"))
    expectEqual(assert(Roads.edge(graph, "e1")).closed, true, "e1 still closed")
    expectRefused("used up", Roads.addEdge(graph, { id = "e5", from = "B", to = "D", length = 60, width = 3,
        height = 4 }))
    expectEqual(assert(Roads.edge(graph, "e2")).closed, false, "e2 unchanged")
    expectEqual(Roads.edge(graph, "e5"), nil, "e5 not added")
end)

case("edge returns a copy", function()
    local graph = bridgeGraph()
    local copy = assert(Roads.edge(graph, "e1"))
    expectEqual(copy.id .. " " .. copy.from .. " " .. copy.to, "e1 A B", "id and ends")
    copy.width, copy.closed = 99, true
    local again = assert(Roads.edge(graph, "e1"))
    expectEqual(tostring(again.width) .. " " .. tostring(again.closed), "6 false", "graph unchanged")
end)

case("no function raises when handed something that is not a graph", function()
    for _, bad in ipairs({ 42, "graph", {}, { nodes = {}, edges = {} } }) do -- bound: four values
        expectRefused("graph must be", Roads.addNode(bad, "A", at(0, 0)))
        expectRefused("graph must be", Roads.addEdge(bad, { id = "e1" }))
        expectRefused("graph must be", Roads.changeEdge(bad, "e1", {}))
        expectRefused("graph must be", Roads.closeEdge(bad, "e1"))
        expectRefused("graph must be", Roads.edge(bad, "e1"))
        expectRefused("graph must be", Roads.route(bad, "A", "C", CAR))
        expectRefused("graph must be", Roads.checkRoute(bad, {}))
        expectRefused("graph must be", Roads.progress(bad, {}, "e1", 0))
        expectRefused("graph must be", Roads.reopenEdge(bad, "e1"))
        expectRefused("graph must be", Roads.replan(bad, {}, "e1", 0))
    end
    expectRefused("graph must be", Roads.route(nil, "A", "C", CAR))
end)

case("loading defines the global the game's source() relies on", function()
    expectEqual(BullShiftRoadGraph, Roads, "global")
end)

--- Return two tables whose field reads, tostring and concatenation raise; the second also hides its metatable.
local function hostileTables()
    local function raise() error("field read") end
    return {
        setmetatable({}, { __index = raise, __tostring = raise, __concat = raise }),
        setmetatable({}, { __index = raise, __tostring = raise, __concat = raise, __metatable = false }),
    }
end

--- Return the graph of bridgeGraph and a car's route A-B-C on it, with any route field replaced by `changes`.
local function plannedRoute(changes)
    local graph = bridgeGraph()
    local route = assert(Roads.route(graph, "A", "C", CAR))
    for key, value in pairs(changes or {}) do -- bound: fields of one change set
        route[key] = value
    end
    return graph, route
end

--- Return a graph of nodes A(0,0), B(10,0), C(20,0) with edges e1 A-B and e2 B-C of the given measures, or nil and
-- the reason the first edge was refused.
local function straightRoad(length, width, height)
    local graph = assert(Roads.new("map-1"))
    assert(Roads.addNode(graph, "A", at(0, 0)))
    assert(Roads.addNode(graph, "B", at(10, 0)))
    assert(Roads.addNode(graph, "C", at(20, 0)))
    for index, ends in ipairs({ { "A", "B" }, { "B", "C" } }) do -- bound: two edges
        local revision, reason = Roads.addEdge(graph, { id = "e" .. index, from = ends[1], to = ends[2],
            length = length, width = width or 3, height = height or 3 })
        if revision == nil then
            return nil, reason
        end
    end
    return graph
end

case("every road graph function refuses metatables on each table argument", function()
    local graph, route = plannedRoute()
    local rows = {
        new = { tables = { 1 }, "map-1" },
        addNode = { tables = { 1, 2, 3 }, graph, "E", at(1, 1) },
        addEdge = { tables = { 1, 2 }, graph,
            { id = "e5", from = "A", to = "C", length = 200, width = 6, height = 5 } },
        changeEdge = { tables = { 1, 2, 3 }, graph, "e1", { width = 5 } },
        closeEdge = { tables = { 1, 2 }, graph, "e1" },
        reopenEdge = { tables = { 1, 2 }, graph, "e1" },
        edge = { tables = { 1, 2 }, graph, "e1" },
        route = { tables = { 1, 2, 3, 4 }, graph, "A", "C", CAR },
        checkRoute = { tables = { 1, 2 }, graph, route },
        progress = { tables = { 1, 2, 3, 4 }, graph, route, "e1", 10 },
        replan = { tables = { 1, 2, 3, 4 }, graph, route, "e1", 10 },
    }
    -- A real graph still has the private marker after a caller adds a metatable.
    local marked = setmetatable(bridgeGraph(), { __index = function() error("field read") end, __metatable = false })
    Spec.expectTableRefusals(Roads, rows, { [graph] = marked })
    expectEqual(Roads.checkRoute(graph, route), true, "the route still holds")
end)

case("route edges or revisions with a metatable are refused without reading them", function()
    for _, hostile in ipairs(hostileTables()) do -- bound: two tables
        for _, name in ipairs({ "edges", "revisions" }) do -- bound: two fields
            local reason = "route " .. name .. " must be a plain table without a metatable"
            local graph, route = plannedRoute({ [name] = hostile })
            expectRefused(reason, Roads.checkRoute(graph, route))
            expectRefused(reason, Roads.progress(graph, route, "e1", 10))
        end
    end
end)

case("addNode refuses a position with a metatable even when it holds east and north itself", function()
    local graph = assert(Roads.new("map-1"))
    expectRefused("node position must be a plain table without a metatable",
        Roads.addNode(graph, "A", setmetatable(at(1, 2), {})))
    expectEqual(graph.nodeCount, 0, "nothing added")
end)

case("a missing end of an edge or route is the one the reason names", function()
    local graph = bridgeGraph()
    for _, id in ipairs({ "nil", "false", "Z" }) do -- bound: three ids no node has
        local missing = id
        if id == "nil" then
            missing = nil
        elseif id == "false" then
            missing = false
        end
        local reason = "node " .. id .. " is not in the graph"
        expectRefused(reason, Roads.route(graph, "A", missing, CAR))
        expectRefused(reason, Roads.route(graph, missing, "C", CAR))
        expectRefused(reason, Roads.addEdge(graph,
            { id = "e5", from = "A", to = missing, length = 200, width = 6, height = 5 }))
        expectRefused(reason, Roads.addEdge(graph,
            { id = "e5", from = missing, to = "C", length = 200, width = 6, height = 5 }))
    end
end)

case("a table used as a node, edge, map or revision name is named by its type", function()
    for _, hostile in ipairs(hostileTables()) do -- bound: two tables
        local graph = bridgeGraph()
        local edge = { id = "e5", from = hostile, to = "C", length = 200, width = 6, height = 5 }
        expectRefused("edge e5: node a table is not in the graph", Roads.addEdge(graph, edge))
        edge.from, edge.to = "A", hostile
        expectRefused("edge e5: node a table is not in the graph", Roads.addEdge(graph, edge))
        expectRefused("no edge a table in the graph", Roads.edge(graph, hostile))
        expectRefused("node a table is not in the graph", Roads.route(graph, hostile, "C", CAR))
        expectRefused("node a table is not in the graph", Roads.route(graph, "A", hostile, CAR))
        expectRefused("edge a table of the route is not in the graph",
            Roads.checkRoute(plannedRoute({ edges = { hostile } })))
        expectRefused("route has a table)", Roads.checkRoute(plannedRoute({ revisions = { e1 = hostile } })))
        expectRefused("route is for map a table, the graph for map map-1",
            Roads.checkRoute(plannedRoute({ mapId = hostile })))
        for _, name in ipairs({ "from", "to" }) do -- bound: two ends
            expectRefused("route from and to must be non-empty strings",
                Roads.checkRoute(plannedRoute({ [name] = hostile })))
        end
    end
end)

case("checkRoute and progress refuse route ends that are no names before comparing them", function()
    local raising = { __eq = function() error("compared") end }
    local reason = "route from and to must be non-empty strings"
    local ends = { { setmetatable({}, raising), setmetatable({}, raising) }, { 7, 7 }, { "", "" } }
    for _, pair in ipairs(ends) do -- bound: three pairs
        local graph, route = plannedRoute({ from = pair[1], to = pair[2], edges = {}, revisions = {}, length = 0 })
        expectRefused(reason, Roads.checkRoute(graph, route))
        expectRefused(reason, Roads.progress(graph, route, "e1", 10))
    end
end)

case("a route too long for a double is refused, so progress never returns a value that is no number", function()
    local graph = assert(straightRoad(1e308))
    expectRefused("the shortest route from A to C is too long for a double", Roads.route(graph, "A", "C", CAR))
    local route = { mapId = "map-1", to = "C", width = 2, height = 2 }
    expectRefused("manual guidance: the route from A to C is too long for a double",
        Roads.replan(graph, route, "e1", 0))
    expectEqual(assert(Roads.route(graph, "B", "C", CAR)).length, 1e308, "one edge still fits")
end)

case("checkRoute and progress refuse a route length that is no finite number from zero up", function()
    for _, bad in ipairs({ "200", 0 / 0, -1, false, math.huge }) do -- bound: five values
        local graph, route = plannedRoute({ length = bad })
        expectRefused("route length must be a finite number from zero up", Roads.checkRoute(graph, route))
        expectRefused("route length must be a finite number from zero up", Roads.progress(graph, route, "e1", 10))
    end
    local graph, route = plannedRoute()
    route.length = nil
    expectRefused("route length must be a finite number from zero up", Roads.checkRoute(graph, route))
    expectRefused("route length must be a finite number from zero up", Roads.progress(graph, route, "e1", 10))
    expectEqual(assert(Roads.replan(graph, route, "e1", 10)).length, 200, "replan does not read the old length")
end)

case("RoadGraph integer limits match float inputs", function()
    local function onRoad(call)
        return function(_, ...) return call(assert(straightRoad(10)), ...) end
    end
    local function onRoute(call)
        return function(_, length, ...)
            local graph = assert(straightRoad(10))
            local route = assert(Roads.route(graph, "A", "C", CAR))
            route.length = length
            return call(graph, route, ...)
        end
    end
    -- Plan over two edges of the given measures and return the route's length.
    local function planned(call, length, width, height, driven)
        local graph, reason = straightRoad(length, width, height)
        if graph == nil then
            return nil, reason
        end
        local route = { mapId = "map-1", to = "C", width = 2, height = 2 }
        if call == Roads.route then
            route, reason = call(graph, "A", "C", CAR)
        else
            route, reason = call(graph, route, "e1", driven)
        end
        return route and route.length, reason
    end
    local graph = bridgeGraph()
    Spec.expectIntegerLimits(Roads, {
        new = { args = { "map-1" }, numbers = {} },
        addNode = { args = { 0, 0 }, numbers = { 1, 2 }, result = "boolean",
            invoke = onRoad(function(road, east, north) return Roads.addNode(road, "D", at(east, north)) end) },
        addEdge = { args = { 20, 3, 3 }, numbers = { 1, 2, 3 }, invoke = onRoad(function(road, length, width, height)
            return Roads.addEdge(road, { id = "e3", from = "A", to = "C", length = length, width = width,
                height = height })
        end) },
        changeEdge = { args = { 10, 3, 3 }, numbers = { 1, 2, 3 }, invoke = onRoad(function(road, length, width, height)
            return Roads.changeEdge(road, "e1", { length = length, width = width, height = height })
        end) },
        closeEdge = { args = { graph, "e1" }, numbers = {} },
        reopenEdge = { args = { graph, "e1" }, numbers = {} },
        edge = { args = { graph, "e1" }, numbers = {} },
        route = { args = { 10, 3, 3 }, numbers = { 1, 2, 3 }, invoke = planned },
        checkRoute = { args = { 20 }, numbers = { 1 }, result = "boolean", invoke = onRoute(Roads.checkRoute) },
        progress = { args = { 20, "e1", 4 }, numbers = { 1, 3 }, result = "table", invoke = onRoute(Roads.progress) },
        replan = { args = { 10, 3, 3, 4 }, numbers = { 1, 2, 3, 4 }, invoke = planned },
    })
end)

case("roads of the largest integer length do not wrap", function()
    if not math.type then
        return -- Lua 5.1 and LuaJIT have no integer subtype.
    end
    local largest = math.maxinteger + 0.0
    local changed = assert(straightRoad(10))
    assert(Roads.changeEdge(changed, "e1", { length = math.maxinteger }))
    assert(Roads.changeEdge(changed, "e2", { length = math.maxinteger }))
    for _, graph in ipairs({ assert(straightRoad(math.maxinteger)), changed }) do -- bound: two graphs
        local route = assert(Roads.route(graph, "A", "C", CAR))
        expectEqual(route.length, 2 * largest, "route length")
        local place = assert(Roads.progress(graph, route, "e2", 0))
        expectEqual(place.travelled, largest, "travelled")
        expectEqual(place.remaining, largest, "remaining")
        expectEqual(assert(Roads.replan(graph, route, "e1", 0)).length, 2 * largest, "replanned length")
    end
end)

--- Return the minimum length of all fitting walks from A to first arrival at E, or nil if unreachable.
-- Four edges suffice for a shortest path on these five nodes.
local function shortestWalk(edges, vehicle)
    local walks, best = { { node = "A", length = 0 } }, nil
    for _ = 1, 4 do -- bound: four edges per walk
        local longer = {}
        for _, walk in ipairs(walks) do -- bound: at most 3^3 prefixes
            for _, edge in pairs(edges) do -- bound: fifteen edges, three from each node
                if edge.from == walk.node and not edge.closed and edge.width >= vehicle.width
                    and edge.height >= vehicle.height then
                    local length = walk.length + edge.length
                    if edge.to == "E" then
                        best = math.min(best or length, length)
                    else
                        longer[#longer + 1] = { node = edge.to, length = length }
                    end
                end
            end
        end
        walks = longer
    end
    return best
end

--- Check the returned chain against the input roads, independently of checkRoute and the graph's edge copies.
local function checkWalk(route, edges, vehicle, best)
    local node, length = "A", 0
    for _, id in ipairs(route.edges) do -- bound: edges of the returned path
        local edge = assert(edges[id])
        expectEqual(edge.from, node, id .. " joins")
        expectEqual(not edge.closed and edge.width >= vehicle.width and edge.height >= vehicle.height, true, id)
        expectEqual(route.revisions[id], edge.revision, id .. " revision")
        node, length = edge.to, length + edge.length
    end
    expectEqual(node, "E", "goal")
    expectEqual(length, best, "shortest fitting walk")
    expectEqual(route.length, length, "recorded length")
end

case("route matches exhaustive walks with closures and vehicle limits", function()
    local seed, found = 157, 0
    local function draw(max)
        seed = (seed * 16807) % 2147483647
        return math.floor(seed * max / 2147483647) + 1
    end
    local nodes = { "A", "B", "C", "D", "E" }
    for number = 1, 48 do -- bound: 48 seeded graphs
        local graph, edges = lengthGraph(nodes, {}), {}
        for index, from in ipairs(nodes) do -- bound: five nodes
            for slot = 1, 3 do -- bound: three outgoing roads
                local id, to = from .. slot, nodes[(index - 1 + draw(4)) % 5 + 1]
                local edge = { id = id, from = from, to = to, length = draw(12), width = draw(4), height = draw(4) }
                edge.revision = assert(Roads.addEdge(graph, edge))
                edge.closed = draw(4) == 1
                if edge.closed then
                    edge.revision = assert(Roads.closeEdge(graph, id))
                end
                edges[id] = edge
            end
        end
        local vehicle = { width = draw(3), height = draw(3) }
        local best = shortestWalk(edges, vehicle)
        local route, reason = Roads.route(graph, "A", "E", vehicle)
        if best then
            checkWalk(assert(route, reason), edges, vehicle, best)
            expectEqual(path(assert(Roads.route(graph, "A", "E", vehicle))), path(route), "repeat " .. number)
            found = found + 1
        else
            expectRefused("no route from A to E", route, reason)
        end
    end
    expectEqual(found > 0 and found < 48, true, "both reachable and unreachable goals")
end)

case("route improves the goal past stale parallel roads, a dead end and a cycle", function()
    local graph = lengthGraph({ "A", "B", "C", "D" }, {
        { "direct", "A", "C", 20 }, { "slow", "A", "B", 4 }, { "fast", "A", "B", 2 },
        { "tie", "A", "B", 2 }, { "dead", "A", "D", 1 }, { "back", "B", "A", 1 },
        { "reverse", "B", "A", 3 }, { "finish", "B", "C", 5 },
    })
    local route = assert(Roads.route(graph, "A", "C", CAR))
    expectEqual(path(route), "fast,finish", "first minimum wins")
    expectEqual(route.length, 7, "improved cost")
    expectEqual(path(assert(Roads.route(graph, "B", "A", CAR))), "back", "reverse direction")
    assert(Roads.closeEdge(graph, "fast"))
    expectEqual(path(assert(Roads.route(graph, "A", "C", CAR))), "tie,finish", "parallel road still open")
end)

case("only routes using an old revision fail after closing, reopening and editing a road", function()
    local graph, old = plannedRoute()
    assert(Roads.closeEdge(graph, "e2"))
    local detour = assert(Roads.route(graph, "A", "C", CAR))
    assert(Roads.reopenEdge(graph, "e2"))
    local middle = assert(Roads.route(graph, "A", "C", CAR))
    assert(Roads.changeEdge(graph, "e2", { length = 105 }))
    local new = assert(Roads.route(graph, "A", "C", CAR))
    expectRefused("edge e2 changed since the route was planned (revision 7, route has 2)", Roads.checkRoute(graph, old))
    expectRefused("edge e2 changed since the route was planned (revision 7, route has 6)",
        Roads.checkRoute(graph, middle))
    expectEqual(Roads.checkRoute(graph, detour), true, "unused road")
    expectEqual(Roads.checkRoute(graph, new), true, "current revision")
    expectEqual(new.length, 205, "edited road")
    expectRefused("finite numbers", Roads.changeEdge(graph, "e2", { width = 1, height = false, length = 110 }))
    expectEqual(graph.revision, 7, "failed edit costs no revision")
    expectEqual(Roads.checkRoute(graph, new), true, "no partial width change")
    expectEqual(assert(Roads.edge(graph, "e2")).length, 105, "no partial length change")
end)

case("a second closure behind allows replanning and one ahead can require manual guidance", function()
    for _, closed in ipairs({ "e1", "e4" }) do -- bound: behind and ahead of e5
        local graph = turnOffGraph()
        local route = assert(Roads.route(graph, "A", "C", CAR))
        assert(Roads.closeEdge(graph, "e2"))
        local first = assert(Roads.replan(graph, route, "e1", 100))
        assert(Roads.closeEdge(graph, closed))
        expectRefused("edge " .. closed .. " changed", Roads.checkRoute(graph, first))
        if closed == "e1" then
            local second = assert(Roads.replan(graph, first, "e5", 0))
            expectEqual(path(second), "e5,e4", "drop the closed road behind")
            expectEqual(second.length, 180, "start at the current edge")
            expectEqual(Roads.checkRoute(graph, second), true, "second plan holds")
        else
            expectRefused("manual guidance: no route from D to C", Roads.replan(graph, first, "e5", 60))
        end
    end
end)

--- Return a graph with a two-edge loop through A and a single exit from A to C.
local function loopGraph()
    return lengthGraph({ "A", "B", "C" },
        { { "ab", "A", "B", 2 }, { "ba", "B", "A", 3 }, { "ac", "A", "C", 4 } })
end

case("replan can return through the start but cannot drive its first edge twice", function()
    local graph = loopGraph()
    local goal = assert(Roads.route(graph, "A", "C", CAR))
    local home = assert(Roads.route(graph, "B", "A", CAR))
    for _, driven in ipairs({ 0, 2 }) do -- bound: both ends of ab
        local fresh = assert(Roads.replan(graph, goal, "ab", driven))
        expectEqual(path(fresh), "ab,ba,ac", "return to A without repeating ab")
        expectEqual(fresh.length, 9, "each leg once")
        expectEqual(fresh.revisions.ab, 1, "current edge revision")
        expectEqual(Roads.checkRoute(graph, fresh), true, "all legs hold")
        expectEqual(assert(Roads.progress(graph, fresh, "ab", driven)).remaining, 9 - driven, "on ab")
        expectEqual(assert(Roads.progress(graph, fresh, "ac", 0)).travelled, 5, "back at A")
        local loop = assert(Roads.replan(graph, home, "ab", driven))
        expectEqual(path(loop), "ab,ba", "goal is the start of ab")
        expectEqual(loop.from, loop.to, "same endpoints with edges")
        expectEqual(Roads.checkRoute(graph, loop), true, "closed walk holds")
        expectEqual(assert(Roads.progress(graph, loop, "ba", 3)).remaining, 0, "back home")
        local last = assert(Roads.replan(graph, loop, "ba", 0))
        expectEqual(path(last), "ba", "on the road ending at the goal")
    end
end)

case("progress uses the first occurrence in a long caller-supplied walk and checks the tail", function()
    local graph, laps = loopGraph(), 4096
    local goal = assert(Roads.route(graph, "A", "C", CAR))
    local route = assert(Roads.replan(graph, goal, "ab", 0))
    for i = 1, laps do -- bound: 4096 laps supplied by the caller
        route.edges[2 * i - 1], route.edges[2 * i] = "ab", "ba"
    end
    route.edges[2 * laps + 1], route.length = "ac", laps * 5 + 4
    expectEqual(Roads.checkRoute(graph, route), true, "repeated joined edges")
    expectEqual(assert(Roads.progress(graph, route, "ab", 1)).travelled, 1, "first occurrence")
    expectEqual(assert(Roads.progress(graph, route, "ac", 4)).remaining, 0, "all occurrences counted")
    assert(Roads.changeEdge(graph, "ac", { length = 5 }))
    expectRefused("edge ac changed", Roads.progress(graph, route, "ab", 0))
    assert(Roads.closeEdge(graph, "ab"))
    expectRefused("edge ab changed", Roads.checkRoute(graph, route))
end)

case("checkRoute and progress refuse edge ids hidden outside a dense list", function()
    local graph, route = plannedRoute()
    for _, key in ipairs({ 10000, 0, -1, 1.5, "extra", hostileTables()[1] }) do -- bound: six invalid indices
        route.edges[key] = "e3"
        expectRefused("route edges must be a dense list", Roads.checkRoute(graph, route))
        expectRefused("route edges must be a dense list", Roads.progress(graph, route, "e1", 0))
        route.edges[key] = nil
    end
    route.edges = { [1] = "e1", [3] = "e2" }
    expectRefused("route edges must be a dense list", Roads.checkRoute(graph, route))
    expectRefused("route edges must be a dense list", Roads.progress(graph, route, "e1", 0))
    route.edges = { "e1", "e2", "e1" }
    expectRefused("edge e1 does not start", Roads.checkRoute(graph, route))
end)

case("progress refuses travel beyond the recorded length on a rebuilt map", function()
    local graph = assert(straightRoad(10))
    local route = assert(Roads.route(graph, "A", "C", CAR))
    local fresh = assert(Roads.replan(graph, route, "e1", 0))
    for _, length in ipairs({ 20, 1e308 }) do -- bound: a longer road and a sum that overflows
        local rebuilt = assert(straightRoad(length))
        for _, plan in ipairs({ route, fresh }) do -- bound: two plans with matching ids and revisions
            expectEqual(Roads.checkRoute(rebuilt, plan), true, "same map and revisions")
            expectRefused("travelled metres exceed route length", Roads.progress(rebuilt, plan, "e2", length))
            expectEqual(assert(Roads.progress(graph, plan, "e2", 10)).remaining, 0, "original plan holds")
        end
    end
end)

case("progress conserves rounded lengths at every joint and through the last metre", function()
    local graph = lengthGraph({ "A", "B", "C", "D", "E" }, {
        { "ab", "A", "B", 0.1 }, { "bc", "B", "C", 0.2 }, { "cd", "C", "D", 0.3 }, { "de", "D", "E", 1.1 },
    })
    local route = assert(Roads.route(graph, "A", "E", CAR))
    local fresh = assert(Roads.replan(graph, route, "ab", 0.1))
    for _, plan in ipairs({ route, fresh }) do -- bound: planned and replanned
        local function check(id, offset, expected)
            local place = assert(Roads.progress(graph, plan, id, offset))
            expectEqual(place.travelled, expected, "travelled on " .. id)
            expectEqual(place.remaining >= 0, true, "nonnegative remainder")
            local errorMetres = math.abs(place.travelled + place.remaining - plan.length)
            expectEqual(errorMetres <= plan.length * 1e-9, true, "length conserved")
        end
        local sum = 0
        for _, id in ipairs(plan.edges) do -- bound: four edges
            local length = assert(Roads.edge(graph, id)).length
            check(id, 0, sum)
            if id == "de" then
                check(id, length - 1, sum + (length - 1))
                check(id, 1, sum + 1)
            end
            sum = sum + length
            check(id, length, sum)
        end
        expectEqual(sum, plan.length, "whole road")
        expectEqual(assert(Roads.progress(graph, plan, "de", 1.1)).remaining, 0, "finish")
    end
end)

case("one double above either clearance excludes the bridge from planning and replanning", function()
    local graph = bridgeGraph()
    local exact = assert(Roads.route(graph, "A", "C", { width = 3.5, height = 4 }))
    expectEqual(path(assert(Roads.replan(graph, exact, "e2", 0))), "e2", "equal limits")
    local over = { { width = 3.5 + 2 ^ -51, height = 4 }, { width = 3.5, height = 4 + 2 ^ -50 } }
    for _, vehicle in ipairs(over) do -- bound: next double above each limit
        local detour = assert(Roads.route(graph, "A", "C", vehicle))
        expectEqual(path(detour), "e3,e4", "bridge excluded")
        expectRefused("manual guidance: edge e2 is closed or does not fit", Roads.replan(graph, detour, "e2", 0))
        exact.width, exact.height = vehicle.width, vehicle.height
        expectRefused("edge e2 is closed or does not fit", Roads.checkRoute(graph, exact))
    end
end)

case("caller edits to inputs, copies and plans leave the graph and other plans intact", function()
    local graph, position = assert(Roads.new("map-1")), at(0, 0)
    assert(Roads.addNode(graph, "A", position))
    position.east = 100
    assert(Roads.addNode(graph, "B", at(10, 0)))
    local spec = { id = "ab", from = "A", to = "B", length = 10, width = 3, height = 4 }
    assert(Roads.addEdge(graph, spec))
    spec.length, spec.from, spec.width = 100, "B", 1
    local changes = { length = 11, height = 3 }
    assert(Roads.changeEdge(graph, "ab", changes))
    changes.length, changes.height = 30, 1
    local vehicle = { width = 2, height = 3 }
    local route = assert(Roads.route(graph, "A", "B", vehicle))
    local other = assert(Roads.route(graph, "A", "B", vehicle))
    local fresh = assert(Roads.replan(graph, route, "ab", 1))
    local copy = assert(Roads.edge(graph, "ab"))
    copy.closed, copy.revision, copy.length = true, 99, 1
    vehicle.height, route.edges[1], route.revisions.ab, route.width = 9, "bad", 0, 10
    expectEqual(path(fresh), "ab", "replan owns its edges")
    expectEqual(Roads.checkRoute(graph, fresh), true, "replan owns its revisions")
    fresh.edges[1], fresh.revisions.ab = "bad", 0
    expectEqual(Roads.checkRoute(graph, other), true, "independent route")
    expectEqual(other.height, 3, "vehicle copied")
    expectEqual(other.length, 11, "edit copied")
    expectEqual(assert(Roads.route(graph, "A", "B", CAR)).length, 11, "graph unchanged")
end)

case("integer and float roads choose the same path and revisions across a large sum", function()
    if not math.type then
        return -- Lua 5.1 and LuaJIT have no integer subtype.
    end
    local function plan(unit)
        local leg = 5000000000000000000 * unit
        local graph = lengthGraph({ "A", "B", "C" },
            { { "ab", "A", "B", leg }, { "bc", "B", "C", leg }, { "ac", "A", "C", leg } })
        assert(Roads.changeEdge(graph, "ac", { length = leg + 1024 * unit }))
        local vehicle = { width = 3 * unit, height = 5 * unit }
        local route = assert(Roads.route(graph, "A", "C", vehicle))
        return route, assert(Roads.replan(graph, route, "ab", leg))
    end
    local integer, via = plan(1)
    local float, other = plan(1.0)
    expectEqual(path(integer), "ac", "no overflowing shortcut")
    expectEqual(path(via), "ab,bc", "forced first edge")
    for _, pair in ipairs({ { integer, float }, { via, other } }) do -- bound: two route pairs
        expectEqual(path(pair[1]), path(pair[2]), "same edges")
        expectEqual(pair[1].length, pair[2].length, "same length")
        for _, id in ipairs(pair[1].edges) do -- bound: at most two edges
            expectEqual(pair[1].revisions[id], pair[2].revisions[id], id .. " revision")
        end
    end
end)

Spec.run()

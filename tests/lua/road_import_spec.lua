-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/RoadImport.lua, run outside the game.
-- usage: lua5.1 road_import_spec.lua <path to Units.lua> <path to RoadGraph.lua> <path to RoadImport.lua>
-- RoadImport needs Units and RoadGraph loaded first. Output and exit status come from tests/lua/spec_harness.lua.

local Units = dofile(arg[1])
local RoadGraph = dofile(arg[2])
local RoadImport = dofile(arg[3])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

local DEFAULTS = { width = 6, height = 10 }
local CAR = { width = 2, height = 2 }

--- Build a fixture frame; defaults to east = +x, north = +z, 1 metre per game unit.
local function fixtureFrame(overrides)
    local facts = { east = "x", north = "z", metresPerUnit = 1, source = "spec fixture" }
    for key, value in pairs(overrides or {}) do -- bound: four frame fields
        facts[key] = value
    end
    return assert(Units.frame(facts))
end

--- Return a 3D game point `{ x, y, z }`.
local function pt(x, y, z)
    return { x = x, y = y, z = z }
end

--- Return a 2D map position `{ east, north }`.
local function at(east, north)
    return { east = east, north = north }
end

--- Check that two numbers match within `1e-9`.
local function expectNear(actual, expected, what)
    if type(actual) ~= "number" or not (math.abs(actual - expected) <= 1e-9) then
        error(what .. ": expected " .. tostring(expected) .. ", got " .. tostring(actual), 2)
    end
end

--- Unordered values must fail even when the expected distance is zero.
case("distance comparison rejects NaN", function()
    expectEqual(pcall(expectNear, 0 / 0, 0, "distance"), false, "NaN accepted")
end)

--- Check every horizontal position of a directed edge, including the number and order of points.
local function expectShape(report, id, expected)
    local shape = assert(report.shapes[id], "missing shape " .. id)
    expectEqual(#shape, #expected, id .. " shape point count")
    for i = 1, #expected do -- bound: expected fixture positions
        expectNear(shape[i].east, expected[i].east, id .. " east " .. i)
        expectNear(shape[i].north, expected[i].north, id .. " north " .. i)
        expectEqual(shape[i].up, nil, id .. " horizontal only")
    end
end

--- Build a mock engine over catalog entries with length, optional attributes and either at(t) or from/to points.
local function mockEngine(catalog)
    local function entryOf(id)
        return catalog[id] or catalog[id * 1.0]
    end
    return {
        getSplineLength = function(id)
            local item = entryOf(id)
            return item and item.length or 0
        end,
        getIsSplineClosed = function(id)
            local item = entryOf(id)
            return item ~= nil and item.closed == true
        end,
        getUserAttribute = function(id, name)
            local item = entryOf(id)
            if item == nil then
                return nil
            end
            return item[name]
        end,
        getSplinePosition = function(id, t)
            local item = entryOf(id)
            if item.at ~= nil then
                return item.at(t)
            end
            local a, b = item.from, item.to
            return a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t
        end,
    }
end

--- Find the node id in `graph` nearest to `{ east, north }` within `0.01` m, or raise.
local function nodeAt(graph, east, north)
    for id, pos in pairs(graph.nodes) do -- bound: graph.nodeCount
        if assert(Units.distance(pos, at(east, north))) <= 0.01 then
            return id
        end
    end
    error("no node near " .. east .. "," .. north, 2)
end

--- Serialize a road list so two imports can be compared value for value.
local function serializeRoads(roads)
    local parts = {}
    for index = 1, #roads do -- bound: #roads
        local r = roads[index]
        local coords = {}
        for k = 1, #r.points do -- bound: #r.points
            local p = r.points[k]
            coords[k] = string.format("%.4f,%.4f,%.4f", p.x, p.y, p.z)
        end
        parts[index] = string.format("%s:%.3f:%.3f:%s:[%s]", r.id, r.width, r.height,
            tostring(r.closed), table.concat(coords, ";"))
    end
    return table.concat(parts, "|")
end

case("the graph keeps weak component numbers in node order", function()
    local roads = {
        { id = "a", width = 6, height = 5, points = { pt(0, 0, 0), pt(100, 0, 0) } },
        { id = "b", width = 6, height = 5, points = { pt(200, 0, 0), pt(100, 0, 0) } },
        { id = "stub", width = 6, height = 5, points = { pt(0, 0, 43), pt(19, 0, 43) } },
    }
    local graph, report = assert(RoadImport.build("roads", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.components, 2, "component count")
    expectEqual(RoadImport.components(graph), graph.componentOf, "reuse the import walk")
    expectEqual(graph.componentOf[nodeAt(graph, 0, 0)], 1, "first node")
    expectEqual(graph.componentOf[nodeAt(graph, 200, 0)], 1, "incoming road")
    expectEqual(graph.componentOf[nodeAt(graph, 19, 43)], 2, "stub")
end)

case("straight road samples by step and routes at its hand-computed length", function()
    local engine = mockEngine({
        [10] = { length = 30, from = pt(0, 0, 0), to = pt(30, 0, 0) },
        [20] = { length = 2, from = pt(0, 0, 10), to = pt(2, 0, 10) },
    })
    local roads, meta = assert(RoadImport.read(engine, { 10, 20 }, DEFAULTS))
    expectEqual(#meta.skipped, 0, "no skipped splines")
    expectEqual(#roads, 2, "two roads")
    expectEqual(#roads[1].points, 7, "30 / 5 gives 7 samples")
    expectEqual(#roads[2].points, 2, "short spline still gets 2 samples")
    local custom = assert(RoadImport.read(engine, { 10 }, { width = 6, height = 10, step = 10 }))
    expectEqual(#custom[1].points, 4, "30 / 10 gives 4 samples")

    local graph, report = assert(RoadImport.build("map-1", { roads[1] },
        { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.nodes .. "," .. report.edges .. "," .. report.joins .. "," ..
        report.components .. "," .. report.isolated, "2,1,0,1,1", "straight report")
    local startId, endId = nodeAt(graph, 0, 0), nodeAt(graph, 30, 0)
    local route = assert(RoadGraph.route(graph, startId, endId, CAR))
    expectNear(route.length, 30, "straight length")
    expectEqual(table.concat(route.edges, ","), "spline-1", "edge id")
    expectShape(report, "spline-1", { at(0, 0), at(5, 0), at(10, 0), at(15, 0), at(20, 0), at(25, 0), at(30, 0) })
    expectEqual(report.shapes["spline-1/back"], nil, "no reverse shape on a forward road")
end)

case("straight road does not split within join metres of driving from either end", function()
    local points = { pt(0, 0, 0), pt(1, 0, 0), pt(2, 0, 0), pt(2, 0, 0), pt(8, 0, 0), pt(10, 0, 0) }
    local _, report = assert(RoadImport.build("map-1", { { id = "line", width = 6, height = 10, points = points } },
        { frame = fixtureFrame(), direction = "forward", join = 2 }))
    expectEqual(report.joins, 0, "nearby samples including the exact limit are not junctions")
    expectEqual(report.edges, 1, "one straight edge")
    expectShape(report, "line", { at(0, 0), at(1, 0), at(2, 0), at(8, 0), at(10, 0) })
end)

case("T junction splits the through road and routes across the split, while bare crossings do not join", function()
    local engine = mockEngine({
        [1] = { length = 100, from = pt(0, 0, 0), to = pt(100, 0, 0) },
        [2] = { length = 39.5, from = pt(52.5, 0, -40), to = pt(52.5, 0, -0.5) },
    })
    local roads = assert(RoadImport.read(engine, { 1, 2 }, DEFAULTS))
    local graph, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "both" }))
    expectEqual(report.nodes .. "," .. report.edges .. "," .. report.joins .. "," ..
        report.components .. "," .. report.isolated, "4,6,2,1,0", "T junction report")
    local south = nodeAt(graph, 52.5, -40)
    local west, east = nodeAt(graph, 0, 0), nodeAt(graph, 100, 0)
    expectNear(assert(RoadGraph.route(graph, south, west, CAR)).length, 92.5, "stem to west")
    expectNear(assert(RoadGraph.route(graph, south, east, CAR)).length, 87.5, "stem to east")
    expectNear(assert(RoadGraph.route(graph, west, east, CAR)).length, 100, "through road unchanged")
    expectEqual(#report.gaps, 0, "no gap at T junction")
    expectShape(report, "spline-1/1", { at(0, 0), at(5, 0), at(10, 0), at(15, 0), at(20, 0), at(25, 0),
        at(30, 0), at(35, 0), at(40, 0), at(45, 0), at(50, 0), at(52.5, 0) })
    expectShape(report, "spline-1/2", { at(52.5, 0), at(55, 0), at(60, 0), at(65, 0), at(70, 0), at(75, 0),
        at(80, 0), at(85, 0), at(90, 0), at(95, 0), at(100, 0) })

    local crossing = {
        { id = "ew", points = { pt(0, 0, 0), pt(100, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "sn", points = { pt(50, 0, -50), pt(50, 0, 50) }, width = 6, height = 10, closed = false },
    }
    local crossGraph, crossReport = assert(RoadImport.build("map-1", crossing,
        { frame = fixtureFrame(), direction = "both" }))
    expectEqual(crossReport.nodes .. "," .. crossReport.joins .. "," ..
        crossReport.components .. "," .. crossReport.isolated, "4,0,2,2", "bare crossing stays unjoined")
    expectRefused("no route", RoadGraph.route(crossGraph,
        nodeAt(crossGraph, 0, 0), nodeAt(crossGraph, 50, 50), CAR))
end)

case("crossroad of four ends merges into one centre node and routes with end pieces included", function()
    local roads = {
        { id = "west", points = { pt(0, 0, 50), pt(49.5, 0, 50) }, width = 6, height = 10, closed = false },
        { id = "east", points = { pt(50.5, 0, 50), pt(50.5, 0, 60), pt(100, 0, 60) },
            width = 6, height = 10, closed = false },
        { id = "south", points = { pt(50, 0, 0), pt(40, 0, 0), pt(40, 0, 49.5), pt(49.5, 0, 49.5) },
            width = 6, height = 10, closed = false },
        { id = "north", points = { pt(49.5, 0, 50.5), pt(49.5, 0, 100) }, width = 6, height = 10, closed = false },
    }
    local graph, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "both" }))
    expectEqual(report.nodes .. "," .. report.edges .. "," .. report.joins .. "," ..
        report.components .. "," .. report.isolated, "5,8,3,1,0", "crossroad report")
    local wNode, eNode = nodeAt(graph, 0, 50), nodeAt(graph, 100, 60)
    local sNode, nNode = nodeAt(graph, 50, 0), nodeAt(graph, 49.5, 100)
    -- west = 49.5 m; east = 1.0 (start end piece) + 10 + 49.5 = 60.5 m -> total 110.0 m.
    expectNear(assert(RoadGraph.route(graph, wNode, eNode, CAR)).length, 110.0, "west to east with start piece")
    -- south = 10 + 49.5 + 9.5 + 0.5 (finish end piece) = 69.5 m; north = 0.5 + 49.5 = 50.0 m -> total 119.5 m.
    expectNear(assert(RoadGraph.route(graph, sNode, nNode, CAR)).length, 119.5, "south to north with finish piece")
    expectShape(report, "east", { at(49.5, 50), at(50.5, 50), at(50.5, 60), at(100, 60) })
    expectShape(report, "east/back", { at(100, 60), at(50.5, 60), at(50.5, 50), at(49.5, 50) })
    for id, edge in pairs(graph.edges) do -- bound: eight directed edges
        local shape, length = report.shapes[id], 0.0
        expectNear(assert(Units.distance(shape[1], graph.nodes[edge.from])), 0, id .. " starts at from")
        expectNear(assert(Units.distance(shape[#shape], graph.nodes[edge.to])), 0, id .. " ends at to")
        for i = 2, #shape do -- bound: at most five points per crossroad shape
            local metres = assert(Units.distance(shape[i - 1], shape[i]))
            expectEqual(metres > 0, true, id .. " no consecutive duplicates")
            length = length + metres
        end
        expectNear(length, edge.length, id .. " shape length")
    end
    report.shapes.east[1].east = -100
    report.shapes.east[2].north = -100
    expectNear(graph.nodes[graph.edges.east.from].east, 49.5, "shape point is a copy of the node")
    expectShape(report, "east/back", { at(100, 60), at(50.5, 60), at(50.5, 50), at(49.5, 50) })
end)

case("bridge over road and elevated ends above rise do not join or split", function()
    local bridgeRoads = {
        { id = "lower", points = { pt(0, 0, 0), pt(100, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "deck", points = { pt(50, 6, -50), pt(50, 6, 50) }, width = 6, height = 10, closed = false },
        { id = "high-ramp", points = { pt(50, 2.1, -30), pt(50, 2.1, -0.5) },
            width = 6, height = 10, closed = false },
    }
    local graph, report = assert(RoadImport.build("map-1", bridgeRoads,
        { frame = fixtureFrame(), direction = "both", rise = 2 }))
    expectEqual(report.joins .. "," .. report.components .. "," .. report.isolated, "0,3,3", "no vertical join")
    expectRefused("no route", RoadGraph.route(graph, nodeAt(graph, 0, 0), nodeAt(graph, 50, -30), CAR))

    local highEnds = {
        { id = "a", points = { pt(0, 0, 0), pt(20, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "b", points = { pt(20.5, 2.1, 0), pt(40, 2.1, 0) }, width = 6, height = 10, closed = false },
    }
    local _, highReport = assert(RoadImport.build("map-1", highEnds,
        { frame = fixtureFrame(), direction = "forward", rise = 2 }))
    expectEqual(highReport.joins .. "," .. highReport.components, "0,2", "2.1 m rise stays apart")
    expectEqual(#highReport.gaps, 0, "ends above rise do not count as a gap")

    local lowEnds = {
        { id = "a", points = { pt(0, 0, 0), pt(20, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "b", points = { pt(20.5, 1.9, 0), pt(40, 1.9, 0) }, width = 6, height = 10, closed = false },
    }
    local lowGraph, lowReport = assert(RoadImport.build("map-1", lowEnds,
        { frame = fixtureFrame(), direction = "forward", rise = 2 }))
    expectEqual(lowReport.joins .. "," .. lowReport.components, "1,1", "1.9 m rise joins")
    expectNear(assert(RoadGraph.route(lowGraph, nodeAt(lowGraph, 0, 0), nodeAt(lowGraph, 40, 0), CAR)).length,
        40, "joined across 1.9 m rise")
end)

case("two ends 1.9 m apart join while two ends 2.1 m apart stay separate", function()
    local function gapGraph(gap)
        local roads = {
            { id = "r1", points = { pt(0, 0, 0), pt(40, 0, 0) }, width = 6, height = 10, closed = false },
            { id = "r2", points = { pt(40 + gap, 0, 0), pt(80, 0, 0) }, width = 6, height = 10, closed = false },
        }
        return assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward", join = 2 }))
    end
    local nearGraph, nearReport = gapGraph(1.9)
    expectEqual(nearReport.nodes .. "," .. nearReport.joins .. "," ..
        nearReport.components .. "," .. nearReport.isolated, "3,1,1,0", "1.9 m joins")
    expectNear(assert(RoadGraph.route(nearGraph, nodeAt(nearGraph, 0, 0), nodeAt(nearGraph, 80, 0), CAR)).length,
        80, "40 + 1.9 + 38.1 = 80")

    local exactGraph, exactReport = gapGraph(2.0)
    expectEqual(exactReport.joins .. "," .. exactReport.components, "1,1", "2.0 m boundary joins")
    expectNear(assert(RoadGraph.route(exactGraph, nodeAt(exactGraph, 0, 0), nodeAt(exactGraph, 80, 0), CAR)).length,
        80, "2.0 m length")

    local farGraph, farReport = gapGraph(2.1)
    expectEqual(farReport.nodes .. "," .. farReport.joins .. "," ..
        farReport.components .. "," .. farReport.isolated, "4,0,2,2", "2.1 m stays apart")
    expectRefused("no route", RoadGraph.route(farGraph, nodeAt(farGraph, 0, 0), nodeAt(farGraph, 80, 0), CAR))
end)

case("chain of ends each 1.5 m apart measures to the node's first member without chaining", function()
    local roads = {
        { id = "r1", points = { pt(-20, 0, 0), pt(0, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "r2", points = { pt(1.5, 0, 0), pt(1.5, 0, 20) }, width = 6, height = 10, closed = false },
        { id = "r3", points = { pt(3.0, 0, 0), pt(23.0, 0, 0) }, width = 6, height = 10, closed = false },
    }
    local graph, report = assert(RoadImport.build("map-1", roads,
        { frame = fixtureFrame(), direction = "forward", join = 2 }))
    expectEqual(report.nodes .. "," .. report.joins .. "," ..
        report.components .. "," .. report.isolated, "5,1,2,1", "r3 does not chain through r2")
    local startId = nodeAt(graph, -20, 0)
    local r2End = nodeAt(graph, 1.5, 20)
    local r3End = nodeAt(graph, 23.0, 0)
    expectNear(assert(RoadGraph.route(graph, startId, r2End, CAR)).length, 41.5, "r1 to r2")
    expectRefused("no route", RoadGraph.route(graph, startId, r3End, CAR))
    expectEqual(#report.gaps, 1, "one gap between r2 and r3")
    expectEqual(report.gaps[1].from, nodeAt(graph, 0, 0), "earlier node of gap")
    expectEqual(report.gaps[1].to, nodeAt(graph, 3, 0), "later node of gap")
    expectNear(report.gaps[1].metres, 1.5, "gap measures ends, not node positions")
end)

case("gaps keep the closest ends once per pair in numeric node order", function()
    local roads = {}
    -- Place nodes 1, 2, 3 and 10 at 0, 3, 6 and -3. Each stub repeats its end.
    for i, x in ipairs({ 0, 3, 6, 20, 30, 40, 50, 60, 70, -3, 4.5, -1.5, 1.5, 1.75 }) do -- bound: 14 stubs
        roads[i] = { id = "stub-" .. i, width = 6, height = 10, points = { pt(x, 0, 0), pt(x, 0, 0) } }
    end
    local _, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.edges, 0, "gaps do not add edges")
    expectEqual(#report.gaps, 3, "repeated ends give one gap per pair")
    for i, pair in ipairs({ "node-1/node-2", "node-1/node-10", "node-2/node-3" }) do -- bound: three gaps
        local gap = report.gaps[i]
        expectEqual(gap.from .. "/" .. gap.to, pair, "numeric gap order " .. i)
        expectNear(gap.metres, i == 1 and 0.25 or 1.5, "shortest end distance " .. i)
    end
end)

case("P road routes from the stem around the loop and back to the junction", function()
    local points = { pt(0, 0, 0), pt(0, 0, 20), pt(10, 0, 20), pt(10, 0, 10), pt(0, 0, 10) }
    local roads = { { id = "p", width = 6, height = 10, points = points } }
    local options = { frame = fixtureFrame(), direction = "forward" }
    local graph, report = assert(RoadImport.build("map-1", roads, options))
    expectEqual(report.edges, 3, "stem and two loop legs")
    local stem, junction, turn = nodeAt(graph, 0, 0), nodeAt(graph, 0, 10), nodeAt(graph, 10, 20)
    local out = assert(RoadGraph.route(graph, stem, turn, CAR))
    local back = assert(RoadGraph.route(graph, turn, junction, CAR))
    expectEqual(table.concat(out.edges, ",") .. "," .. table.concat(back.edges, ","), "p/1,p/2,p/3", "P legs")
    expectNear(out.length, 30, "10 m stem and two 10 m sides")
    expectNear(back.length, 20, "two remaining 10 m sides")
    expectNear(out.length + back.length, 50, "stem plus square perimeter")

    roads[1].points = { points[5], points[4], points[3], points[2], points[1] }
    local reversed = assert(RoadImport.build("map-1", roads, options))
    local first, far, last = nodeAt(reversed, 0, 10), nodeAt(reversed, 10, 20), nodeAt(reversed, 0, 0)
    expectNear(assert(RoadGraph.route(reversed, first, far, CAR)).length, 20, "first end meets the interior")
    expectNear(assert(RoadGraph.route(reversed, far, last, CAR)).length, 30, "loop returns to stem")
end)

case("hairpin arms 1 m apart form a junction when the drive around the bend exceeds join", function()
    local points = { pt(0, 0, 0), pt(20, 0, 0), pt(20, 0, 1), pt(5, 0, 1) }
    local roads = { { id = "pin", width = 6, height = 10, points = points } }
    local graph, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.edges, 3, "hairpin becomes a stem and a loop")
    local stem, junction, bend = nodeAt(graph, 0, 0), nodeAt(graph, 5, 0), nodeAt(graph, 20, 1)
    expectNear(assert(RoadGraph.route(graph, stem, bend, CAR)).length, 21, "20 m out and 1 m across")
    expectNear(assert(RoadGraph.route(graph, bend, junction, CAR)).length, 16, "15 m back and 1 m snap")
    expectShape(report, "pin/3", { at(20, 1), at(5, 1), at(5, 0) })

    points[4].y = 2.1
    local _, raised = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(raised.edges, 1, "an end above rise does not split its own road")
    expectEqual(raised.joins, 0, "no elevated self-junction")
end)

case("open road with nearby opposite ends keeps the loop split despite a close interior sample", function()
    local points = { pt(0, 0, 0), pt(10, 0, 0), pt(0, 0, 1), pt(-8, 0, 0), pt(0, 0, 0.5) }
    local roads = { { id = "loop", width = 6, height = 10, points = points } }
    local _, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.edges, 2, "one split at the farthest sample")
    expectShape(report, "loop/2", { at(10, 0), at(0, 1), at(-8, 0), at(0, 0.5), at(0, 0) })
end)

--- These ends are three metres apart but each lies within two metres of the stem's junction.
local function mergedEnds(points, direction)
    local roads = {
        { id = "stem", width = 6, height = 10, points = { pt(-50, 0, 0), pt(0, 0, 0) } },
        { id = "loop", width = 6, height = 10, points = points },
    }
    return assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = direction, join = 2 }))
end

--- Both directions must route through the junction and retain the sampled road in travel order.
case("a loop whose ends merge into the stem keeps both legs", function()
    for _, x in ipairs({ -1.5, 1.5 }) do -- bound: original and reversed road
        local graph, report = mergedEnds({ pt(x, 0, 0), pt(0, 0, 20), pt(-x, 0, 0) }, "forward")
        expectEqual(report.edges, 3, "stem and both merged loop legs")
        expectEqual(report.joins, 3, "two ends at the stem and one shared turn")
        local start, junction, turn = nodeAt(graph, -50, 0), nodeAt(graph, 0, 0), nodeAt(graph, 0, 20)
        expectEqual(table.concat(assert(RoadGraph.route(graph, start, turn, CAR)).edges, ","), "stem,loop/1", "out")
        expectEqual(assert(RoadGraph.route(graph, turn, junction, CAR)).edges[1], "loop/2", "back")
        expectShape(report, "loop/1", { at(0, 0), at(x, 0), at(0, 20) })
        expectShape(report, "loop/2", { at(0, 20), at(-x, 0), at(0, 0) })
    end
end)

--- Only the height of the middle sample takes this road outside the junction.
case("a merged loop above rise survives while a stub inside both limits disappears", function()
    local a, b = pt(-1.5, 0, 0), pt(1.5, 0, 0)
    local _, raised = mergedEnds({ a, pt(0, 3, 1), b }, "both")
    expectEqual(raised.edges, 6, "raised loop in both directions")
    expectShape(raised, "loop/1/back", { at(0, 1), at(-1.5, 0), at(0, 0) })
    expectShape(raised, "loop/2/back", { at(0, 0), at(1.5, 0), at(0, 1) })
    -- This sample is more than two metres from a, but within the junction's limits.
    local _, stub = mergedEnds({ a, pt(0.5, 2, 1), b }, "forward")
    expectEqual(stub.edges, 1, "only stem at rise limit")
    expectShape(stub, "stem", { at(-50, 0), at(0, 0) })
end)

--- Choose the farthest eligible interior sample relative to the resolved node.
case("a merged loop splits at its farthest sample", function()
    local _, report = mergedEnds({ pt(-1.5, 0, 0), pt(-1, 0, 6), pt(0, 0, 20), pt(1.5, 0, 0) }, "forward")
    expectShape(report, "loop/1", { at(0, 0), at(-1.5, 0), at(-1, 6), at(0, 20) })
end)

case("closed ring splits into at least two edges and routes around the loop", function()
    local ringPoints = { pt(0, 0, 0), pt(20, 0, 0), pt(20, 0, 10), pt(0, 0, 10), pt(0, 0, 0) }
    local roads = { { id = "ring", points = ringPoints, width = 6, height = 10, closed = true } }
    local graph, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.nodes .. "," .. report.edges .. "," .. report.joins .. "," ..
        report.components .. "," .. report.isolated, "2,2,2,1,1", "closed ring splits into 2 edges")
    local a, b = nodeAt(graph, 0, 0), nodeAt(graph, 20, 10)
    local leg1 = assert(RoadGraph.route(graph, a, b, CAR))
    local leg2 = assert(RoadGraph.route(graph, b, a, CAR))
    expectEqual(table.concat(leg1.edges, ",") .. ";" .. table.concat(leg2.edges, ","),
        "ring/1;ring/2", "forward ring legs")
    expectNear(leg1.length, 30, "first half")
    expectNear(leg2.length, 30, "second half")

    -- A short closed spline read with step > length still samples 3 points so build can split it.
    local smallCircle = mockEngine({
        [1] = { length = 12, closed = true, at = function(t)
            local angle = 2 * math.pi * t
            return 4 * math.cos(angle), 0, 4 * math.sin(angle)
        end },
    })
    local readRing = assert(RoadImport.read(smallCircle, { 1 }, { width = 6, height = 10, step = 20 }))
    expectEqual(#readRing[1].points, 3, "closed spline takes at least 3 samples")
    local _, smallReport = assert(RoadImport.build("map-1", readRing, { frame = fixtureFrame(), direction = "both" }))
    expectEqual(smallReport.nodes .. "," .. smallReport.edges, "2,4", "split closed spline in both directions")

    local tiny = { { id = "dot", points = { pt(0, 0, 0), pt(0.5, 0, 0), pt(0, 0, 0) },
        width = 6, height = 10, closed = true } }
    local _, tinyReport = assert(RoadImport.build("map-1", tiny,
        { frame = fixtureFrame(), direction = "forward", join = 2 }))
    expectEqual(tinyReport.edges, 0, "tiny closed spline adds no edge")
    expectEqual(tinyReport.skipped[1].id, "dot", "tiny closed spline skipped")
    assert(tinyReport.skipped[1].reason:find("within one join radius", 1, true), "skip reason")
end)

case("map with one tiny closed road plus good roads", function()
    local roads = {
        { id = "a", points = { pt(0, 0, 0), pt(50, 0, 0) }, width = 6, height = 10 },
        { id = "dot", points = { pt(200, 0, 0), pt(200.5, 0, 0), pt(200, 0, 0) }, width = 6, height = 10,
            closed = true },
        { id = "b", points = { pt(50, 0, 0), pt(50, 0, 40) }, width = 6, height = 10 },
    }
    local graph, report = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(report.nodes .. "," .. report.edges .. "," .. report.components .. "," .. report.isolated,
        "3,2,1,0", "good roads kept")
    expectEqual(#report.skipped, 1, "one skipped road")
    expectEqual(report.skipped[1].id, "dot", "skipped id")
    assert(report.skipped[1].reason:find("within one join radius", 1, true), "skipped reason")
    local _, clean = assert(RoadImport.build("map-1", { roads[1], roads[3] },
        { frame = fixtureFrame(), direction = "forward" }))
    expectEqual(#clean.skipped, 0, "nothing skipped without the tiny road")
end)

case("both directions adds reverse /back edges while forward only refuses the way back", function()
    local roads = { { id = "spline-1", points = { pt(0, 0, 0), pt(50, 0, 0) }, width = 5, height = 4.5,
        closed = false } }
    expectRefused("direction", RoadImport.build("map-1", roads, { frame = fixtureFrame() }))
    expectRefused("direction", RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "reverse" }))

    local fwdGraph = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    local fwdStart, fwdEnd = nodeAt(fwdGraph, 0, 0), nodeAt(fwdGraph, 50, 0)
    expectNear(assert(RoadGraph.route(fwdGraph, fwdStart, fwdEnd, CAR)).length, 50, "forward allowed")
    expectRefused("no route", RoadGraph.route(fwdGraph, fwdEnd, fwdStart, CAR))
    expectRefused("no edge", RoadGraph.edge(fwdGraph, "spline-1/back"))

    local bothGraph = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "both" }))
    local bStart, bEnd = nodeAt(bothGraph, 0, 0), nodeAt(bothGraph, 50, 0)
    expectNear(assert(RoadGraph.route(bothGraph, bStart, bEnd, CAR)).length, 50, "both forward")
    local backRoute = assert(RoadGraph.route(bothGraph, bEnd, bStart, CAR))
    expectNear(backRoute.length, 50, "both backward")
    expectEqual(table.concat(backRoute.edges, ","), "spline-1/back", "back edge id")
    local backEdge = assert(RoadGraph.edge(bothGraph, "spline-1/back"))
    expectEqual(string.format("%g,%g", backEdge.width, backEdge.height), "5,4.5", "back edge clearance")
end)

case("attributes as text parse as numbers and enforce vehicle width and height limits", function()
    local engine = mockEngine({
        [1] = { length = 25, from = pt(0, 0, 0), to = pt(25, 0, 0), maxWidth = "4.5", maxHeight = "3.8" },
        [2] = { length = 25, from = pt(25, 0, 0), to = pt(50, 0, 0) },
    })
    local roads, meta = assert(RoadImport.read(engine, { 1, 2 }, DEFAULTS))
    expectEqual(#meta.skipped, 0, "none skipped")
    expectEqual(string.format("%g,%g", roads[1].width, roads[1].height), "4.5,3.8", "parsed text attributes")
    expectEqual(string.format("%g,%g", roads[2].width, roads[2].height), "6,10", "default attributes")

    local graph = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    local startId, endId = nodeAt(graph, 0, 0), nodeAt(graph, 50, 0)
    expectNear(assert(RoadGraph.route(graph, startId, endId, { width = 4.5, height = 3.8 })).length, 50, "fits")
    expectRefused("no route", RoadGraph.route(graph, startId, endId, { width = 4.6, height = 3.8 }))
    expectRefused("no route", RoadGraph.route(graph, startId, endId, { width = 4.5, height = 3.9 }))
end)

case("bad attributes, non-positive lengths and NaN positions are skipped and reported with reasons", function()
    local engine = mockEngine({
        [1] = { length = 20, from = pt(0, 0, 0), to = pt(20, 0, 0) },
        [2] = { length = 20, from = pt(0, 0, 5), to = pt(20, 0, 5), maxWidth = "wide" },
        [3] = { length = 20, from = pt(0, 0, 10), to = pt(20, 0, 10), maxWidth = 0 },
        [4] = { length = 20, from = pt(0, 0, 15), to = pt(20, 0, 15), maxHeight = "-2" },
        [5] = { length = 20, from = pt(0, 0, 20), to = pt(20, 0, 20), maxHeight = false },
        [6] = { length = 0, from = pt(0, 0, 25), to = pt(20, 0, 25) },
        [7] = { length = -3, from = pt(0, 0, 30), to = pt(20, 0, 30) },
        [8] = { length = 0 / 0, from = pt(0, 0, 35), to = pt(20, 0, 35) },
        [9] = { length = 20, at = function(t) return t == 0 and 0 or (0 / 0), 0, 0 end },
        [10] = { length = 20, at = function(t) return 0, t > 0.4 and math.huge or 0, 0 end },
    })
    local splines = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 0 / 0, math.huge }
    local roads, meta = assert(RoadImport.read(engine, splines, DEFAULTS))
    expectEqual(#roads, 1, "only valid road kept")
    expectEqual(roads[1].id, "spline-1", "kept id")
    expectEqual(#meta.skipped, 11, "11 invalid entries reported")
    for index = 1, #meta.skipped do -- bound: 11 skipped entries
        expectEqual(meta.skipped[index].index, index + 1, "skipped index " .. index)
        expectEqual(type(meta.skipped[index].reason) == "string" and meta.skipped[index].reason ~= "",
            true, "non-empty skip reason")
    end
end)

case("engine function that raises is caught by pcall and refused with a reason", function()
    local names = { "getSplineLength", "getIsSplineClosed", "getUserAttribute", "getSplinePosition" }
    for _, failing in ipairs(names) do -- bound: four engine functions
        local engine = mockEngine({ [1] = { length = 10, from = pt(0, 0, 0), to = pt(10, 0, 0) } })
        engine[failing] = function() error("engine fault in " .. failing) end
        local ok, roads, reason = pcall(RoadImport.read, engine, { 1 }, DEFAULTS)
        expectEqual(ok, true, failing .. " did not raise out of read")
        expectRefused("engine fault in " .. failing, roads, reason)
    end
    local badClosed = mockEngine({ [1] = { length = 10, from = pt(0, 0, 0), to = pt(10, 0, 0) } })
    badClosed.getIsSplineClosed = function() return "no" end
    expectRefused("boolean", RoadImport.read(badClosed, { 1 }, DEFAULTS))
end)

case("list shape and set shape give the same roads, and reordered entity ids give the same ids", function()
    -- Same x=10 with different z and inverse y proves z sorts before y; same start with lengths 15 vs 30 tests length.
    local specs = {
        { length = 20, from = pt(30, 0, 0), to = pt(50, 0, 0), maxWidth = 5 },
        { length = 20, from = pt(10, 5, 2), to = pt(30, 5, 2), maxWidth = 6 },
        { length = 20, from = pt(10, 1, 8), to = pt(30, 1, 8), maxWidth = 6 },
        { length = 30, from = pt(0, 0, 0), to = pt(0, 0, 30), maxWidth = 6 },
        { length = 15, from = pt(0, 0, 0), to = pt(15, 0, 0), maxWidth = 6 },
    }
    local engineA = mockEngine({ [11] = specs[1], [22] = specs[2], [33] = specs[3], [44] = specs[4], [55] = specs[5] })
    local engineB = mockEngine({ [900] = specs[4], [7] = specs[1], [400] = specs[5], [3] = specs[3], [88] = specs[2] })

    local fromList = assert(RoadImport.read(engineA, { 11, 22, 33, 44, 55 }, DEFAULTS))
    local fromSet = assert(RoadImport.read(engineA,
        { [11] = true, [22] = true, [33] = true, [44] = true, [55] = true }, DEFAULTS))
    local reordered = assert(RoadImport.read(engineB, { 900, 7, 400, 3, 88 }, DEFAULTS))

    expectEqual(serializeRoads(fromList), serializeRoads(fromSet), "list and set match")
    expectEqual(serializeRoads(fromList), serializeRoads(reordered), "reordered entity ids match")
    expectEqual(string.format("%d,%g,%g", #fromList[1].points, fromList[3].points[1].z, fromList[4].points[1].z),
        "4,2,8", "sorted by x, then z, then y, then length")
end)

case("caps MAX_ROADS and MAX_SAMPLES accept the limit and refuse one more naming the cap", function()
    local savedRoads, savedSamples = RoadImport.MAX_ROADS, RoadImport.MAX_SAMPLES
    RoadImport.MAX_ROADS, RoadImport.MAX_SAMPLES = 2, 4
    local engine = mockEngine({
        [1] = { length = 15, from = pt(0, 0, 0), to = pt(15, 0, 0) },
        [2] = { length = 15, from = pt(20, 0, 0), to = pt(35, 0, 0) },
        [3] = { length = 15, from = pt(40, 0, 0), to = pt(55, 0, 0) },
        [4] = { length = 16, from = pt(0, 0, 10), to = pt(16, 0, 10) },
    })
    local okTwo = { RoadImport.read(engine, { 1, 2 }, DEFAULTS) }
    local overRoads = { RoadImport.read(engine, { 1, 2, 3 }, DEFAULTS) }
    local overSamples = { RoadImport.read(engine, { 4 }, DEFAULTS) }
    local buildOverRoads = { RoadImport.build("map-1", {
        { id = "a", points = { pt(0, 0, 0), pt(5, 0, 0) }, width = 6, height = 10 },
        { id = "b", points = { pt(10, 0, 0), pt(15, 0, 0) }, width = 6, height = 10 },
        { id = "c", points = { pt(20, 0, 0), pt(25, 0, 0) }, width = 6, height = 10 },
    }, { frame = fixtureFrame(), direction = "forward" }) }
    local buildOverSamples = { RoadImport.build("map-1", {
        { id = "long", points = { pt(0, 0, 0), pt(1, 0, 0), pt(2, 0, 0), pt(3, 0, 0), pt(4, 0, 0) },
            width = 6, height = 10 },
    }, { frame = fixtureFrame(), direction = "forward" }) }
    RoadImport.MAX_ROADS, RoadImport.MAX_SAMPLES = savedRoads, savedSamples

    expectEqual(#assert(okTwo[1]), 2, "at MAX_ROADS and MAX_SAMPLES")
    expectRefused("MAX_ROADS", overRoads[1], overRoads[2])
    expectRefused("MAX_SAMPLES", overSamples[1], overSamples[2])
    expectRefused("MAX_ROADS", buildOverRoads[1], buildOverRoads[2])
    expectRefused("MAX_SAMPLES", buildOverSamples[1], buildOverSamples[2])
end)

case("compare matches nearest nodes within the radius and reports length differences and missing routes", function()
    local roads = {
        { id = "r1", points = { pt(0, 0, 0), pt(40, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "r2", points = { pt(40, 0, 0), pt(40, 0, 50) }, width = 6, height = 10, closed = false },
        { id = "narrow", points = { pt(100, 0, 0), pt(130, 0, 0) }, width = 2.5, height = 10, closed = false },
    }
    local graph = assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "forward" }))
    local baselines = {
        { from = at(1.2, -0.5), to = at(40.5, 49.0), metres = 87.5 },
        { from = at(-3.0, 0), to = at(40, 50), metres = 90 },
        { from = at(0, 0), to = at(40, 53.0), metres = 90 },
        { from = at(100, 0), to = at(130, 0), metres = 30 },
    }
    local compared = assert(RoadImport.compare(graph, baselines, { width = 3, height = 3 }, 2))
    expectEqual(#compared, 4, "four comparisons")
    expectNear(compared[1].length, 90, "planned length")
    expectNear(compared[1].baseline, 87.5, "baseline kept")
    expectNear(compared[1].difference, 2.5, "90 - 87.5 = +2.5 m")
    expectEqual(compared[1].reason, nil, "found route has no failure reason")
    expectEqual(table.concat(compared[1].edges, ","), "r1,r2", "compared edges")

    expectEqual(compared[2].length, nil, "start too far")
    expectEqual(string.find(compared[2].reason, "no start node within 2 m", 1, true) ~= nil, true, "start reason")
    expectEqual(compared[3].length, nil, "goal too far")
    expectEqual(string.find(compared[3].reason, "no goal node within 2 m", 1, true) ~= nil, true, "goal reason")
    expectEqual(compared[4].length, nil, "narrow road refused for 3 m wide vehicle")
    expectEqual(string.find(compared[4].reason, "no route", 1, true) ~= nil, true, "route failure reason")
end)

case("frame axes, signs and metresPerUnit scale horizontal and vertical coordinates", function()
    local frame = fixtureFrame({ east = "-z", north = "x", metresPerUnit = 2 })
    local roads = {
        { id = "low", points = { pt(0, 0, 0), pt(0, 0, -25) }, width = 6, height = 10, closed = false },
        { id = "over", points = { pt(0.2, 1.2, -25), pt(10, 1.2, -25) }, width = 6, height = 10, closed = false },
    }
    -- Horizontal gap is 0.4 m <= join, while y = 1.2 * 2 = 2.4 m > rise = 2 m, so the ends do not merge.
    local graph, report = assert(RoadImport.build("map-1", roads,
        { frame = frame, direction = "forward", rise = 2 }))
    expectEqual(report.joins .. "," .. report.components, "0,2", "scaled y exceeds rise")
    expectShape(report, "low", { at(0, 0), at(50, 0) })
    local startId, endId = nodeAt(graph, 0, 0), nodeAt(graph, 50, 0)
    expectNear(assert(RoadGraph.route(graph, startId, endId, CAR)).length, 50, "25 units * 2 m/unit = 50 m")
end)

case("RoadImport refuses metatables and bad arguments across read, build and compare", function()
    local engine = mockEngine({ [1] = { length = 10, from = pt(0, 0, 0), to = pt(10, 0, 0) } })
    local splines = { 1 }
    local roads = { { id = "r1", points = { pt(0, 0, 0), pt(10, 0, 0) }, width = 6, height = 10, closed = false } }
    local opts = { frame = fixtureFrame(), direction = "forward" }
    local graph, report = assert(RoadImport.build("map-1", roads, opts))
    local otherGraph, otherReport = assert(RoadImport.build("map-1", roads, opts))
    local routes = { { from = at(0, 0), to = at(10, 0), metres = 10 } }
    Spec.expectTableRefusals(RoadImport, {
        components = { tables = { 1 }, graph },
        fingerprint = { tables = { 1, 2 }, engine, splines },
        read = { tables = { 1, 2, 3 }, engine, splines, DEFAULTS },
        build = { tables = { 2, 3 }, "map-1", roads, opts },
        closeChanged = { tables = { 1, 2, 3, 4 }, graph, report.shapes, otherGraph, otherReport.shapes },
        compare = { tables = { 1, 2, 3 }, graph, routes, CAR, 2 },
    })

    local mt = { __index = function() error("read") end }
    expectRefused("plain table", RoadImport.build("map-1", { setmetatable({}, mt) }, opts))
    expectRefused("plain table", RoadImport.build("map-1",
        { { id = "r1", points = setmetatable({}, mt), width = 6, height = 10 } }, opts))
    expectRefused("plain table", RoadImport.build("map-1",
        { { id = "r1", points = { setmetatable({}, mt), pt(1, 0, 0) }, width = 6, height = 10 } }, opts))
    expectRefused("plain table", RoadImport.build("map-1", roads,
        { frame = setmetatable(fixtureFrame(), mt), direction = "forward" }))
    expectRefused("plain table", RoadImport.compare(graph, { setmetatable({}, mt) }, CAR, 2))
    expectRefused("plain table", RoadImport.compare(graph,
        { { from = setmetatable({}, mt), to = at(10, 0), metres = 10 } }, CAR, 2))
    expectRefused("plain table", RoadImport.compare(graph,
        { { from = at(0, 0), to = setmetatable({}, mt), metres = 10 } }, CAR, 2))
    expectRefused("splines keys", RoadImport.read(engine, { bad = 1 }, DEFAULTS))
    expectRefused("splines keys", RoadImport.fingerprint(engine, { bad = 1 }))
    expectRefused("distinct", RoadImport.closeChanged(graph, report.shapes, graph, report.shapes))
    expectRefused("plain table", RoadImport.closeChanged(graph, { r1 = setmetatable({}, mt) },
        otherGraph, otherReport.shapes))
    expectRefused("plain table", RoadImport.closeChanged(graph, { r1 = { setmetatable({}, mt), at(10, 0) } },
        otherGraph, otherReport.shapes))
    expectRefused("missing shape", RoadImport.closeChanged(graph, {}, otherGraph, otherReport.shapes))
    expectRefused("unknown edge", RoadImport.closeChanged(graph, { r1 = report.shapes.r1, extra = report.shapes.r1 },
        otherGraph, otherReport.shapes))
    expectRefused("repeated", RoadImport.build("map-1", { roads[1], roads[1] }, opts))
    expectRefused("RoadGraph.new", RoadImport.compare({}, routes, CAR, 2))
end)

local function invokeFingerprint(_, id, length, x2, y2, z2)
    local cat = { [id * 1.0] = { length = length, from = pt(0, 0, 0), to = pt(x2, y2, z2) } }
    return RoadImport.fingerprint(mockEngine(cat), { id })
end

local function invokeCloseChanged(_, east, north, width, height)
    local oldG, newG = assert(RoadGraph.new("m")), assert(RoadGraph.new("m"))
    if not RoadGraph.addNode(oldG, "a", at(0, 0)) or not RoadGraph.addNode(oldG, "b", at(east, north)) then
        return nil, "node refused"
    end
    local dist = Units.distance(at(0, 0), at(east, north))
    if not dist or dist == 0 or not RoadGraph.addEdge(oldG, { id = "e", from = "a", to = "b", length = dist,
        width = width, height = height }) then
        return nil, "edge refused"
    end
    assert(RoadGraph.addNode(newG, "a", at(0, 0)))
    assert(RoadGraph.addNode(newG, "b", at(east, north)))
    assert(RoadGraph.addEdge(newG, { id = "e2", from = "a", to = "b", length = dist, width = width, height = height }))
    local closed, why = RoadImport.closeChanged(oldG, { e = { at(0, 0), at(east, north) } },
        newG, { e2 = { at(0, 0), at(east, north) } })
    return closed and { count = #closed } or nil, why
end

case("RoadImport integer limits match float inputs", function()
    local engine = mockEngine({ [1] = { length = 10, from = pt(0, 0, 0), to = pt(10, 0, 0) } })
    local frame = fixtureFrame()
    local function invokeRead(_, id, width, height, step)
        local cat = { [id * 1.0] = { length = 10, from = pt(0, 0, 0), to = pt(10, 0, 0) } }
        local out, reason = RoadImport.read(mockEngine(cat), { id }, { width = width, height = height, step = step })
        if out == nil then
            return nil, reason
        end
        local r = out[1]
        return { width = r.width, height = r.height, x = r.points[2].x, y = r.points[2].y, z = r.points[2].z }
    end
    local function invokeBuild(_, x2, y2, z2, width, height, join, rise)
        local roadList = { { id = "r1", points = { pt(0, 0, 0), pt(x2, y2, z2) },
            width = width, height = height, closed = false } }
        local built, rep = RoadImport.build("map-1", roadList,
            { frame = frame, direction = "forward", join = join, rise = rise })
        if built == nil then
            return nil, rep
        end
        local e = RoadGraph.edge(built, "r1")
        return {
            nodes = rep.nodes,
            edges = rep.edges,
            length = e and e.length or 0.0,
            width = e and e.width or 0.0,
            height = e and e.height or 0.0,
        }
    end
    local baseGraph = assert(RoadImport.build("map-1",
        { { id = "r1", points = { pt(0, 0, 0), pt(10, 0, 0) }, width = 6, height = 10 } },
        { frame = frame, direction = "forward" }))
    local function invokeCompare(_, east, north, metres, vWidth, vHeight, within)
        local res, reason = RoadImport.compare(baseGraph,
            { { from = at(0, 0), to = at(east, north), metres = metres } },
            { width = vWidth, height = vHeight }, within)
        if res == nil then
            return nil, reason
        end
        return { baseline = res[1].baseline, difference = res[1].difference or -1.0 }
    end
    Spec.expectIntegerLimits(RoadImport, {
        components = { args = { baseGraph }, numbers = {} },
        fingerprint = { args = { 1, 10, 10, 0, 0 }, numbers = { 1, 2, 3, 4, 5 }, result = "string",
            invoke = invokeFingerprint },
        read = { args = { 1, 6, 10, 5 }, numbers = { 1, 2, 3, 4 }, result = "table", invoke = invokeRead },
        build = { args = { 10, 0, 0, 6, 10, 2, 2 }, numbers = { 1, 2, 3, 4, 5, 6, 7 },
            result = "table", invoke = invokeBuild },
        closeChanged = { args = { 10, 0, 6, 10 }, numbers = { 1, 2, 3, 4 }, result = "table",
            invoke = invokeCloseChanged },
        compare = { args = { 10, 0, 10, 2, 2, 2 }, numbers = { 1, 2, 3, 4, 5, 6 },
            result = "table", invoke = invokeCompare },
    })
    expectEqual(type(engine), "table", "engine fixture stays valid")
end)

case("large integer coordinates and spans do not wrap on Lua 5.4", function()
    if not math.type then
        return -- Lua 5.1 and LuaJIT have no integer subtype.
    end
    local span = 5000000000000000000
    local roads = {
        { id = "span", points = { pt(-span, 0, 0), pt(span, 0, 0) }, width = 6, height = 10, closed = false },
        { id = "stem", points = { pt(0, 0, 10), pt(0, 0, 0.5) }, width = 6, height = 10, closed = false },
    }
    local _, report = assert(RoadImport.build("map-1", roads,
        { frame = fixtureFrame(), direction = "both", join = 1 }))
    expectEqual(report.joins .. "," .. report.components, "2,1", "wide span still splits at T junction")
end)

case("fingerprint tracks parsed width and height including missing attributes", function()
    local road = { length = 30, from = pt(0, 0, 0), to = pt(30, 0, 0) }
    local engine = mockEngine({ road })
    local function digest() return assert(RoadImport.fingerprint(engine, { 1 })) end
    local absent = digest()
    for _, key in ipairs({ "maxWidth", "maxHeight" }) do -- bound: two clearance attributes
        road[key] = "4.5"
        local present = digest()
        expectEqual(present ~= absent, true, key .. " appeared")
        road[key] = 4.5
        expectEqual(digest(), present, "equivalent number")
        road[key] = 4
        expectEqual(digest() ~= present, true, key .. " changed")
        road[key] = 0
        expectEqual(digest(), "", "invalid road skipped")
        road[key] = nil
        expectEqual(digest(), absent, "fixed marker")
        engine.getUserAttribute = function(_, name) if name == key then error("clearance", 0) end end
        expectRefused("getUserAttribute failed: clearance", RoadImport.fingerprint(engine, { 1 }))
        engine = mockEngine({ road })
    end
end)

case("fingerprint ignores spline order and uses at most seven calls per spline", function()
    local arch = 0
    local catalog = {
        [10] = { length = 40, closed = false, at = function(t) return 40 * t, 0, t == 0.5 and arch or 0 end },
        [20] = { length = 25, closed = true, from = pt(0, 0, 10), to = pt(25, 0, 10) },
        [30] = { length = 0, from = pt(0, 0, 0), to = pt(1, 0, 0) },
    }
    local engine = mockEngine(catalog)
    local digest = assert(RoadImport.fingerprint(engine, { 10, 20, 30, 0 / 0 }))
    expectEqual(RoadImport.fingerprint(engine, { 30, 20, 10 }), digest, "reordered list")
    expectEqual(RoadImport.fingerprint(engine, { [20] = true, [10] = true, [30] = true }), digest, "set shape")
    expectEqual(RoadImport.fingerprint(engine, {}), "", "empty spline table")
    arch = 1
    expectEqual(RoadImport.fingerprint(engine, { 10, 20, 30 }) ~= digest, true, "middle point moved by 1 m")
    arch = 0
    catalog[10].closed = true
    expectEqual(RoadImport.fingerprint(engine, { 10, 20, 30 }) ~= digest, true, "closed flag toggled")
    catalog[10].closed = false
    catalog[40] = catalog[10]
    expectEqual(RoadImport.fingerprint(engine, { 40, 20, 30 }) ~= digest, true, "spline id changed")

    local calls, maxList, overList = 0, {}, {}
    local counted = {
        getSplineLength = function() calls = calls + 1 return 500 end,
        getIsSplineClosed = function() calls = calls + 1 return false end,
        getSplinePosition = function(id, t) calls = calls + 1 return id, 0, 500 * t end,
        getUserAttribute = function() calls = calls + 1 return nil end,
    }
    for i = 1, RoadImport.MAX_ROADS do -- bound: RoadImport.MAX_ROADS
        maxList[i], overList[i] = i, i
    end
    overList[RoadImport.MAX_ROADS + 1] = RoadImport.MAX_ROADS + 1
    assert(RoadImport.fingerprint(counted, maxList))
    expectEqual(calls, 7 * RoadImport.MAX_ROADS, "seven engine calls per spline at MAX_ROADS")
    expectRefused("MAX_ROADS", RoadImport.fingerprint(counted, overList))
    counted.getSplinePosition = function() error("spline fault") end
    expectRefused("spline fault", RoadImport.fingerprint(counted, { 1 }))
end)

local function buildBoth(roads)
    return assert(RoadImport.build("map-1", roads, { frame = fixtureFrame(), direction = "both" }))
end

case("closeChanged closes only altered edges on the old graph and leaves the new graph untouched", function()
    local oldGraph, oldRep = buildBoth({
        { id = "keep", points = { pt(0, 0, 0), pt(60, 0, 0) }, width = 6, height = 10 },
        { id = "gone", points = { pt(60, 0, 0), pt(120, 0, 0) }, width = 6, height = 10 },
        { id = "move", points = { pt(0, 0, 20), pt(30, 0, 20), pt(60, 0, 20) }, width = 6, height = 10 },
        { id = "thin", points = { pt(0, 0, 40), pt(60, 0, 40) }, width = 6, height = 10 },
        { id = "low", points = { pt(0, 0, 60), pt(60, 0, 60) }, width = 6, height = 10 },
        { id = "split", points = { pt(0, 0, 80), pt(100, 0, 80) }, width = 6, height = 10 },
        { id = "shut", points = { pt(0, 0, 100), pt(60, 0, 100) }, width = 6, height = 10 },
    })
    local keepRoute = assert(RoadGraph.route(oldGraph, nodeAt(oldGraph, 0, 0), nodeAt(oldGraph, 60, 0), CAR))
    local goneRoute = assert(RoadGraph.route(oldGraph, nodeAt(oldGraph, 0, 0), nodeAt(oldGraph, 120, 0), CAR))
    local newGraph, newRep = buildBoth({
        { id = "added", points = { pt(-40, 0, 0), pt(-10, 0, 0) }, width = 6, height = 10 },
        { id = "keep2", points = { pt(0, 0, 0), pt(60, 0, 0) }, width = 6, height = 10 },
        { id = "move", points = { pt(0, 0, 20), pt(30, 0, 21), pt(60, 0, 20) }, width = 6, height = 10 },
        { id = "thin", points = { pt(0, 0, 40), pt(60, 0, 40) }, width = 2.5, height = 10 },
        { id = "low", points = { pt(0, 0, 60), pt(60, 0, 60) }, width = 6, height = 3.5 },
        { id = "split", points = { pt(0, 0, 80), pt(100, 0, 80) }, width = 6, height = 10 },
        { id = "stem", points = { pt(50, 0, 110), pt(50, 0, 80.5) }, width = 6, height = 10 },
        { id = "shut", points = { pt(0, 0, 100), pt(60, 0, 100) }, width = 6, height = 10 },
    })
    assert(RoadGraph.closeEdge(newGraph, "shut"))
    local closed = assert(RoadImport.closeChanged(oldGraph, oldRep.shapes, newGraph, newRep.shapes))
    expectEqual(table.concat(closed, ","),
        "gone,gone/back,move,move/back,thin,thin/back,low,low/back,split,split/back,shut", "closed old edges")
    expectEqual(RoadGraph.checkRoute(oldGraph, keepRoute), true, "unchanged route holds despite renumbering")
    expectRefused("gone", RoadGraph.checkRoute(oldGraph, goneRoute))
    expectEqual(RoadGraph.edge(oldGraph, "shut/back").closed, false, "open direction preserved")
    expectEqual(RoadGraph.edge(newGraph, "keep2").closed, false, "new graph untouched")
    expectEqual(#assert(RoadImport.closeChanged(oldGraph, oldRep.shapes, newGraph, newRep.shapes)), 0, "idempotent")
end)

case("closeChanged stays within bounds on large graphs", function()
    local oldRoads, newRoads = {}, {}
    for i = 1, 2048 do -- bound: 2048 roads (4096 directed edges per graph)
        local z = i * 10
        oldRoads[i] = { id = "r" .. i, points = { pt(0, 0, z), pt(50, 0, z) }, width = 6, height = 10 }
        local shift = (i % 2 == 0) and 1 or 0
        newRoads[i] = { id = "n" .. i, points = { pt(0, 0, z + shift), pt(50, 0, z + shift) }, width = 6, height = 10 }
    end
    local oldG, oldR = buildBoth(oldRoads)
    local newG, newR = buildBoth(newRoads)
    local closed = assert(RoadImport.closeChanged(oldG, oldR.shapes, newG, newR.shapes))
    expectEqual(#closed, 2048, "half of the 4096 directed edges closed")
    expectEqual(RoadGraph.edge(oldG, "r1").closed, false, "odd road stays open")
    expectEqual(RoadGraph.edge(oldG, "r2").closed, true, "even road shifted by 1 m closes")
    expectEqual(RoadGraph.edge(newG, "n2").closed, false, "new graph stays open")
end)

Spec.run()

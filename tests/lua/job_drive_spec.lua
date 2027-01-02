-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Job drive spec with the real Units, RoadGraph, RoadImport, Guidance and GameCargo modules, loaded in that order.
local Units = dofile(arg[1])
local Roads = dofile(arg[2])
local Import = dofile(arg[3])
local Guidance = dofile(arg[4])
dofile(arg[5])
local Drive = dofile(arg[6])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused

local CAR = { width = 2, height = 3 }
local JOB = { id = "j1", cargo = "WHEAT", quantity = 100, delivered = 0 }

local function at(east, north)
    return { east = east, north = north }
end

local function station(id, name, east, north)
    return { id = id, name = name, east = east, north = north, cargo = { WHEAT = true } }
end

local function places()
    return { source = station("s", "Farm", 200, 10), destination = station("d", "Mill", 400, 200) }
end

local function seen(east, north, carried, capacity, delivered)
    return { position = at(east, north), carried = carried or 0, capacity = capacity or 100,
        delivered = delivered or 0 }
end

local function step(drive, observation, seconds)
    return assert(Drive.update(drive, observation, seconds or 0.1))
end

local function close(actual, expected)
    assert(math.abs(actual - expected) < 1e-6, tostring(actual) .. " differs from " .. tostring(expected))
end

--- A -> B -> C -> D, a detour B -> E -> C and a return road D -> B.
local function network()
    local graph, shapes = assert(Roads.new("trip")), {}
    local points = { A = at(0, 0), B = at(200, 0), C = at(200, 200), D = at(600, 200), E = at(400, 0) }
    for id, point in pairs(points) do -- bound: five fixture nodes
        assert(Roads.addNode(graph, id, point))
    end
    local function edge(a, b, length)
        local id = a .. b
        assert(Roads.addEdge(graph, { id = id, from = a, to = b, length = length, width = 6, height = 5 }))
        shapes[id] = { points[a], points[b] }
    end
    edge("A", "B", 200)
    edge("B", "C", 200)
    edge("C", "D", 400)
    edge("B", "E", 200)
    edge("E", "C", 283)
    edge("D", "B", 448)
    return { graph = graph, index = assert(Guidance.index(graph, shapes, 50)) }
end

local function emptyMap()
    local graph = assert(Roads.new("fields"))
    return { graph = graph, index = assert(Guidance.index(graph, {}, 50)) }
end

local function start(observation, world)
    return assert(Drive.start(world or network(), JOB, places(), observation or seen(20, 0), CAR))
end

case("place prefers exact ids and filters duplicate names by cargo", function()
    equal(BullShiftJobDrive, Drive, "source global")
    local a, b = station("only", " Farm ", 1, 2), station("other", "FARM", 3, 4)
    a.cargo = { OATS = true }
    equal(assert(Drive.place({ a, b }, "  fArM\t", "WHEAT")).id, b.id, "second matches")
    equal(assert(Drive.place({ b, a }, "farm", "WHEAT")).id, b.id, "first matches")
    refused("bullshift_drive_wrong_cargo", Drive.place({ a, b }, "only", "WHEAT"))
    a.cargo.WHEAT = true
    refused("bullshift_drive_place_twice", Drive.place({ a, b }, "farm", "WHEAT"))
    b.id = " Farm "
    equal(assert(Drive.place({ a, b }, b.id, "WHEAT")).east, 3, "id beats both names")
    local copy = assert(Drive.place({ a }, "only", "WHEAT"))
    copy.cargo.WHEAT, copy.east = false, 5
    equal(a.cargo.WHEAT, true, "cargo copied")
    equal(a.east, 1, "station copied")
end)

case("place refuses unknown names unsuitable cargo and missing coordinates", function()
    local a = station(nil, "Höfe", 0, 0)
    refused("bullshift_drive_no_place", Drive.place({ a }, "Höfe!", "WHEAT"))
    refused("bullshift_drive_no_place", Drive.place({ a }, "HÖFE", "WHEAT"))
    refused("bullshift_drive_wrong_cargo", Drive.place({ a }, "höfe", "OATS"))
    refused("bullshift_drive_no_place", Drive.place({ a, [100] = a }, "höfe", "WHEAT"))
    a.north = nil
    refused("bullshift_drive_no_position", Drive.place({ a }, "höfe", "WHEAT"))
end)

case("goal compares reachable endpoints and enforces the road radius", function()
    local world = network()
    local goal = assert(Drive.goal(world, at(200, 190), at(50, 0), CAR))
    equal(goal.node, "B", "shorter total despite longer walk")
    close(goal.off, 190)
    -- On E -> C both ends cost 200 m by road from B. The last stretch breaks the tie.
    equal(assert(Drive.goal(world, at(215, 185), at(50, 0), CAR)).node, "C", "shorter walk")
    equal(assert(Drive.goal(world, at(100, 0), at(50, 0), CAR)).node, "B", "A unreachable")
    equal(assert(Drive.goal(world, at(100, -250), at(50, 0), CAR)).node, "B", "reach inclusive")
    refused("bullshift_drive_no_road", Drive.goal(world, at(100, -251), at(50, 0), CAR))
    refused("bullshift_drive_no_route", Drive.goal(world, at(400, 200), at(50, 0), { width = 7, height = 2 }))
    refused("bullshift_drive_no_road", Drive.goal(world, at(400, 200), at(-500, 0), CAR))
end)

--- Rows give edge id, north, east endpoints, optional length, width and shared node ids.
local function lanes(rows)
    local graph, shapes = assert(Roads.new("lanes")), {}
    for _, row in ipairs(rows) do -- bound: at most nine fixture roads
        local id, y, x, z = row[1], row[2], row[3], row[4]
        local a, b = row[7] or id .. "A", row[8] or id .. "B"
        if not graph.nodes[a] then assert(Roads.addNode(graph, a, at(x, y))) end
        if not graph.nodes[b] then assert(Roads.addNode(graph, b, at(z, y))) end
        assert(Roads.addEdge(graph, { id = id, from = a, to = b, length = row[5] or math.abs(z - x),
            width = row[6] or 6, height = 5 }))
        shapes[id] = { at(x, y), at(z, y) }
    end
    return { graph = graph, index = assert(Guidance.index(graph, shapes, 50)) }
end

local function pickup(world, sample, north)
    local pair = places()
    pair.source = station("s", "Silo", 400, north or 0)
    return assert(Drive.start(world, JOB, pair, sample, CAR))
end

case("silo stub leaves a route on the main road 43 m away", function()
    -- Silo and both terminals, with measured stub lengths and station distances.
    for _, row in ipairs({ { 19, 0, 43 }, { 88, 0, 28 }, { 89, 2, 18 } }) do -- bound: three stations
        local length, gap, main = row[1], row[2], row[3]
        local world = lanes({ { "yard", gap, 400 - length, 400 }, { "main", main, 0, 400 } })
        local drive = pickup(world, seen(10, main))
        equal(drive.guidance.route.edges[1], "main", "connected road")
        close(drive.off, main)
        close(step(drive, seen(10, main)).metres, 390 + main)
    end
end)

case("the driver starts on the connected road past a nearer stub", function()
    local world = lanes({ { "yard", 0, 0, 19 }, { "main", 18, 0, 400 } })
    local drive = pickup(world, seen(10, 0), 18)
    equal(drive.guidance.route.edges[1], "main", "start")
    close(step(drive, seen(10, 0), 4).ahead[1].north, 18)
    local barn = lanes({ { "yard", 48, 0, 19 }, { "main", 76, 0, 400 } })
    equal(assert(Drive.goal(barn, at(400, 76), at(10, 0), CAR)).node, "mainB", "wide lookup")
    equal(step(pickup(barn, seen(10, 0)), seen(10, 0)).status, "direct", "live snap still 25 m")
end)

case("both ends on a 19 m stub stay there", function()
    local world = lanes({ { "main", 43, 0, 400 }, { "yard", 0, 381, 400 } })
    equal(assert(Drive.goal(world, at(400, 0), at(385, 0), CAR)).node, "yardB", "short trip")
end)

case("a shorter route beats smaller road offsets", function()
    local world = lanes({ { "slow", 0, 0, 400, 500 }, { "fast", 18, 0, 400 } })
    equal(pickup(world, seen(40, 0)).guidance.route.edges[1], "fast", "total")
end)

case("the driver offset counts in the total", function()
    local world = lanes({ { "far", 18, 0, 400 }, { "near", 0, 0, 400, 410 } })
    equal(pickup(world, seen(40, 0), 9).guidance.route.edges[1], "near", "18 m costs more than 9 m")
end)

case("equal totals prefer the from end before component number", function()
    local world = lanes({ { "first", -10, 0, 400 }, { "second", 10, 0, 400 },
        { "tail", 10, 400, 500, nil, nil, "secondB" } })
    equal(assert(Drive.goal(world, at(410, 0), at(10, 0), CAR)).node, "secondB", "from before to")
end)

case("equal totals and ends prefer the lower component number", function()
    local world = lanes({ { "first", 10, 0, 400 }, { "second", -10, 0, 400 } })
    equal(pickup(world, seen(10, 0)).guidance.route.edges[1], "first", "component order")
end)

case("only a common road within 250 m inclusive can win", function()
    local world = lanes({ { "yard", 0, 381, 400 }, { "main", 250, 0, 400 } })
    equal(assert(Drive.goal(world, at(400, 0), at(10, 250), CAR)).node, "mainB", "exact reach")
    refused("bullshift_drive_no_route", Drive.goal(world, at(400, -1), at(10, 250), CAR))
end)

local function divided()
    return lanes({ { "in", 0, 0, 100 }, { "bridge", 0, 100, 300, nil, nil, "inB", "outA" },
        { "out", 0, 300, 400 }, { "other", 18, 0, 400 } })
end

case("a closed bridge forces the next component or no route", function()
    local world = divided()
    assert(Roads.closeEdge(world.graph, "bridge"))
    equal(pickup(world, seen(10, 0)).guidance.goalNode, "otherB", "second component")
    assert(Roads.closeEdge(world.graph, "other"))
    refused("bullshift_drive_no_route", Drive.goal(world, at(400, 0), at(10, 0), CAR))
end)

case("breaking a live route reselects both roads immediately", function()
    local world = divided()
    local drive = pickup(world, seen(10, 0))
    equal(drive.guidance.goalNode, "outA", "from end wins the tie before closure")
    assert(Roads.closeEdge(world.graph, "bridge"))
    close(step(drive, seen(10, 0), 0).metres, 408)
    equal(drive.guidance.goalNode, "otherB", "replacement goal")
end)

case("leaving the road reselects both ends after patience", function()
    local world = lanes({ { "old", 0, 0, 400 }, { "yard", 58, 0, 19 }, { "new", 76, 0, 400 } })
    local drive = pickup(world, seen(10, 0))
    equal(step(drive, seen(10, 58), 2).status, "off_route", "wait")
    equal(step(drive, seen(10, 58), 1).status, "driving", "new road")
    equal(drive.guidance.goalNode, "newB", "new endpoint")
    close(drive.off, 76)
end)

case("rebase uses the new graph labels beside a yard stub", function()
    local old = lanes({ { "main", 0, 0, 400 } })
    local drive = pickup(old, seen(10, 0))
    assert(Roads.closeEdge(old.graph, "main"))
    local frame = assert(Units.frame({ east = "x", north = "z", metresPerUnit = 1, source = "fixture" }))
    local graph, stats = assert(Import.build("lanes", {
        { id = "barn", width = 6, height = 5, points = { { x = 0, y = 0, z = 0 }, { x = 19, y = 0, z = 0 } } },
        { id = "main", width = 6, height = 5, points = { { x = 0, y = 0, z = 18 }, { x = 400, y = 0, z = 18 } } },
    }, { frame = frame, direction = "both" }))
    local fresh = { graph = graph, index = assert(Guidance.index(graph, stats.shapes, 50)) }
    equal(fresh.index.componentOf, graph.componentOf, "reuse the import walk")
    assert(Drive.rebase(drive, fresh))
    equal(drive.guidance.graph, fresh.graph, "fresh graph")
    equal(drive.guidance.route.edges[1], "main", "shared component")
    close(step(drive, seen(10, 0), 0).ahead[1].north, 18)
    close(drive.off, 18)
end)

case("a single component preserves the original guidance fields", function()
    local world = network()
    local sample = seen(20, 5)
    sample.heading = at(1, 0)
    local drive = start(sample, world)
    local expected = assert(Guidance.start(world.graph, world.index, sample.position, "B", CAR,
        { within = 25, heading = sample.heading }))
    local actual = drive.guidance
    for key, value in pairs(expected) do -- bound: fields of one guidance state
        if type(value) ~= "table" or key == "graph" or key == "index" then
            equal(actual[key], value, "state field")
        end
    end
    for _, key in ipairs({ "options", "route", "vehicle" }) do -- bound: three records
        for field, value in pairs(expected[key]) do -- bound: fields of one guidance record
            if type(value) ~= "table" then equal(actual[key][field], value, field) end
        end
    end
    equal(actual.options.heading.east, 1, "heading east")
    equal(actual.options.heading.north, 0, "heading north")
    equal(table.concat(actual.route.edges, ","), "AB", "directed edge")
    equal(actual.route.revisions.AB, expected.route.revisions.AB, "revision")
    close(drive.off, 10)
end)

case("only eight components in combined offset order reach the planner", function()
    -- The ninth road touches the driver, the eighth touches the station. Both lose to short combined gaps.
    local rows = { { "ninth", 0, 0, 380 }, { "road8", 0, 400, 26, nil, 1 } }
    for i = 7, 1, -1 do -- bound: seven closer narrow roads
        rows[#rows + 1] = { "road" .. i, i, 0, 400, nil, 1 }
    end
    local world, calls, original = lanes(rows), {}, Guidance.start
    Guidance.start = function(graph, index, pos, goal, ...)
        calls[#calls + 1] = goal
        return original(graph, index, pos, goal, ...)
    end
    local goal, reason = Drive.goal(world, at(400, 0), at(10, 0), CAR)
    Guidance.start = original
    refused("bullshift_drive_no_route", goal, reason)
    equal(#calls, 16, "both ends of eight")
    equal(calls[1], "road1A", "closest first")
    equal(calls[16], "road8B", "eighth last")
end)

case("straight and detour legs include the arrival step and reset between stations", function()
    local world = lanes({ { "in", 0, 0, 200 }, { "out", 0, 200, 400, nil, nil, "inB" } })
    local pair = { source = station("s", "Farm Silo", 200, 0), destination = station("d", "Mill", 400, 0) }
    local drive = assert(Drive.start(world, JOB, pair, seen(20, 0), CAR))
    for _, x in ipairs({ 70, 120 }) do -- bound: two 50 m steps
        equal(step(drive, seen(x, 0)).legLine, nil, "no early log")
    end
    equal(step(drive, seen(160, 0)).legLine, "leg to Farm Silo: planned 180 m, driven 140 m", "straight")
    equal(step(drive, seen(200, 0)).legLine, nil, "no repeat while loading")
    local delivery = step(drive, seen(200, 0, 100))
    equal(delivery.metres, 200, "new plan")
    step(drive, seen(230, 40, 100))
    step(drive, seen(260, 0, 100))
    step(drive, seen(310, 0, 100))
    step(drive, seen(350, 0, 100))
    equal(step(drive, seen(380, 0, 100)).legLine, "leg to Mill: planned 200 m, driven 220 m", "detour")
    equal(step(drive, seen(390, 0, 100)).legLine, nil, "no repeat while unloading")
end)

case("a sixty metre jump is omitted and subsequent driving still counts", function()
    local drive = start()
    step(drive, seen(70, 0))
    step(drive, seen(130, 0))
    equal(step(drive, seen(170, 0)).legLine,
        "leg to Farm: planned 190 m, driven 90 m, incomplete", "jump excluded")
end)

case("a roadless leg logs only driven metres even after a failed retry", function()
    local drive = start(seen(110, 10), emptyMap())
    step(drive, seen(150, 10), 5)
    equal(step(drive, seen(160, 10)).legLine, "leg to Farm: no road route, driven 50 m", "direct")
    equal(step(start(seen(180, 10)), seen(185, 10)).legLine, nil, "already at station")
end)

case("the first road plan on retry does not count as a replan", function()
    local world = lanes({ { "road", 0, 0, 400 } })
    assert(Roads.closeEdge(world.graph, "road"))
    local drive = pickup(world, seen(280, 0))
    equal(drive.leg.planned, nil, "no initial route")
    assert(Roads.reopenEdge(world.graph, "road"))
    equal(step(drive, seen(320, 0), 5).status, "driving", "retry found a road")
    equal(step(drive, seen(360, 0)).legLine, "leg to Silo: no road route, driven 80 m", "first plan")
end)

case("a resize replaces a plan first found on retry", function()
    local world = lanes({ { "road", 0, 0, 400 } })
    assert(Roads.closeEdge(world.graph, "road"))
    local drive = pickup(world, seen(240, 0))
    assert(Roads.reopenEdge(world.graph, "road"))
    equal(step(drive, seen(280, 0), 5).status, "driving", "retry")
    equal(drive.leg.replans, 0, "first success")
    assert(Drive.resize(drive, { width = 3, height = 3 }))
    step(drive, seen(320, 0))
    equal(step(drive, seen(360, 0)).legLine,
        "leg to Silo: no road route, driven 120 m, replanned 1 time", "one replacement")
end)

case("road edits count replans without replacing the first planned distance", function()
    local world = lanes({ { "road", 0, 0, 400 } })
    local drive = pickup(world, seen(260, 0))
    step(drive, seen(300, 0))
    assert(Roads.closeEdge(world.graph, "road"))
    assert(Drive.rebase(drive, lanes({ { "new", 0, 0, 400, 800 } })))
    local first = step(drive, seen(330, 0))
    equal(first.metres, 140, "changed distance")
    assert(Roads.closeEdge(drive.world.graph, "new"))
    assert(Drive.rebase(drive, lanes({ { "again", 0, 0, 400 } })))
    equal(step(drive, seen(360, 0)).legLine,
        "leg to Silo: planned 140 m, driven 100 m, replanned 2 times", "original plan")
end)

case("a road refresh and movement onto the new road count one replan", function()
    local world = lanes({ { "old", 0, 0, 400 } })
    local drive = pickup(world, seen(260, 0))
    assert(Roads.closeEdge(world.graph, "old"))
    assert(Drive.rebase(drive, lanes({ { "new", 40, 0, 400 } })))
    assert(drive.retry, "old position outside the new road snap limit")
    equal(step(drive, seen(260, 40), 0).status, "driving", "new position on road")
    equal(drive.leg.replans, 1, "one route change")
    step(drive, seen(310, 40))
    step(drive, seen(360, 40))
    equal(step(drive, seen(400, 40)).legLine,
        "leg to Silo: planned 140 m, driven 180 m, replanned 1 time", "one successful replan on arrival")
end)

case("failed road searches after a refresh and movement never count", function()
    local world = lanes({ { "old", 0, 0, 400 } })
    local drive = pickup(world, seen(260, 0))
    assert(Roads.closeEdge(world.graph, "old"))
    assert(Drive.rebase(drive, emptyMap()))
    equal(step(drive, seen(300, 0), 0).status, "direct", "still roadless after moving")
    equal(drive.leg.replans, 0, "two failed searches")
    step(drive, seen(330, 0), 5)
    equal(step(drive, seen(360, 0)).legLine, "leg to Silo: planned 140 m, driven 100 m", "failed retry")
end)

case("height changes survive retargeting and preserve the original leg", function()
    local drive = start(seen(110, 0))
    local first = drive.guidance
    refused("bullshift_drive_no_route", Drive.resize(drive, { width = 2, height = 0 }))
    equal(drive.guidance, first, "invalid dimensions cannot clear a plan")
    local size = { width = 2, height = 5.01 }
    assert(Drive.resize(drive, size))
    size.height = 3
    equal(step(drive, seen(150, 0)).status, "no_route", "height alone invalidates plan")
    equal(step(drive, seen(170, 0)).legLine,
        "leg to Farm: planned 100 m, driven 60 m", "first plan and both steps after failed search")
    equal(step(drive, seen(200, 0, 100)).status, "no_route", "new leg keeps height")
    assert(Drive.resize(drive, CAR))
    equal(step(drive, seen(200, 0, 100)).status, "driving", "smaller vehicle clears retry")
end)

case("full trip counts road and final metres then loads unloads and finishes", function()
    local drive = start()
    local first = step(drive, seen(20, 0))
    equal(first.phase, "to_source", "empty")
    equal(first.place, "Farm", "source name")
    equal(first.status, "driving", "on road")
    close(first.metres, 190)
    close(first.left, 100)
    close(first.bearing, 90)
    close(step(drive, seen(100, 0)).metres, 110)
    equal(step(drive, seen(200, 0)).phase, "loading", "beside farm")
    equal(step(drive, seen(200, 10, 25)).phase, "loading", "keep loading")
    local loaded = step(drive, seen(200, 10, 100))
    equal(loaded.phase, "to_destination", "full order")
    equal(loaded.place, "Mill", "next station")
    close(loaded.left, 0)
    close(loaded.metres, 390)
    close(step(drive, seen(200, 100, 100)).metres, 300)
    local direct = step(drive, seen(200, 200, 100))
    equal(direct.status, "direct", "road ended")
    close(direct.metres, 200)
    close(direct.bearing, 90)
    equal(step(drive, seen(360, 200, 100)).phase, "unloading", "40 m inclusive")
    equal(step(drive, seen(400, 200, 50, 50, 50)).phase, "unloading", "half unloaded")
    equal(step(drive, seen(400, 200, 0, 100, 100)).phase, "done", "all delivered")
end)

case("capacity and half litre tolerance allow a second trip", function()
    local drive = start()
    step(drive, seen(200, 10))
    local partial = step(drive, seen(200, 10, 35, 0.5))
    equal(partial.phase, "to_destination", "no room")
    close(partial.left, 65)
    equal(step(drive, seen(200, 10, 35, 80)).phase, "to_destination", "leg latched")
    equal(step(drive, seen(400, 200, 35)).phase, "unloading", "at mill")
    local back = step(drive, seen(400, 200, 0.5, 95, 35))
    equal(back.phase, "to_source", "empty within tolerance")
    close(back.left, 64.5)
    equal(step(drive, seen(200, 10, 0, 95, 35)).phase, "loading", "load again")
    equal(step(drive, seen(200, 10, 64.5, 30, 35)).phase, "to_destination", "enough")
    equal(step(drive, seen(400, 200, 0, 100, 99.49)).phase, "to_source", "just short")
    equal(step(drive, seen(400, 200, 0, 100, 99.5)).phase, "done", "within tolerance")
end)

case("cargo at start and arrival before the edge end override the road goal", function()
    local drive = start(seen(200, 10, 8))
    equal(step(drive, seen(200, 10, 8)).phase, "to_destination", "partial on board at start")
    drive = start(seen(250, 200, 80))
    equal(step(drive, seen(300, 200, 80)).status, "driving", "toward D")
    local mid = step(drive, seen(385, 200, 80))
    equal(mid.phase, "unloading", "before D")
    equal(mid.status, "direct", "station overrides D")
    close(mid.metres, 15)
    equal(#mid.ahead, 0, "no points beyond station")
    close(step(drive, seen(400, 200, 150)).left, 0)
end)

case("a partial load stays at 50 m for 100 frames and leaves beyond 60 m", function()
    local drive = start()
    equal(step(drive, seen(200, 50)).phase, "loading", "enter at 40 m")
    for _ = 1, 100 do -- bound: 100 stationary frames
        equal(step(drive, seen(200, 60, 25)).phase, "loading", "hold at 50 m")
    end
    equal(step(drive, seen(200, 70, 25)).phase, "loading", "60 m inclusive")
    equal(step(drive, seen(200, 71, 25)).phase, "to_destination", "past 60 m")
end)

case("guidance forwards turns and points and recovers after leaving the road", function()
    local world = network()
    local drive = start(seen(50, 0, 70), world)
    local original = drive.guidance.route
    local first = step(drive, seen(80, 0, 70))
    equal(first.turn.turn, "left", "turn at B")
    close(first.turn.distance, 120)
    close(first.turn.point.east, 200)
    close(first.ahead[1].east, 80)
    close(first.ahead[2].east, 200)
    close(first.bearing, 90)
    equal(step(drive, seen(80, -100, 70)).status, "direct", "field")
    equal(step(drive, seen(90, 0, 70)).status, "driving", "back on road")
    equal(drive.guidance.route, original, "kept the plan")
    assert(Roads.closeEdge(world.graph, "BC"))
    close(step(drive, seen(100, 0, 70)).metres, 100 + 200 + 283 + 200)
end)

case("no roads give direct bearings clockwise from north", function()
    local drive = start(seen(200, -90), emptyMap())
    local directions = { { 200, -90, 0 }, { 100, 10, 90 }, { 200, 110, 180 }, { 300, 10, 270 } }
    for _, row in ipairs(directions) do -- bound: four cardinal directions
        local report = step(drive, seen(row[1], row[2]), 5)
        equal(report.status, "direct", "roadless")
        close(report.bearing, row[3])
        close(report.metres, 100)
    end
end)

case("a roadless start retries only after five seconds", function()
    local drive = start(seen(-500, 0))
    equal(step(drive, seen(20, 0), 4).status, "direct", "wait for retry")
    equal(step(drive, seen(20, 0), 1).status, "driving", "retry at five")
    drive = start(seen(-500, 0))
    for _ = 1, 49 do -- bound: 49 frames of 0.1 seconds
        equal(step(drive, seen(20, 0)).status, "direct", "wait for five seconds")
    end
    equal(step(drive, seen(20, 0)).status, "driving", "retry on frame 50")
end)

case("already delivered jobs still check the world and accept corrected observations", function()
    local world, done = network(), seen(20, 0, 0, 0, 100)
    refused("", Drive.start({ graph = world.graph, index = {} }, JOB, places(), done, CAR))
    local drive = start(done, world)
    equal(step(drive, done).phase, "done", "nothing to drive")
    equal(step(drive, seen(20, 0, 100)).status, "driving", "corrected cargo")
end)

-- A detached yard beyond the main road's 250 m reach keeps the retarget genuinely unroutable.
local function refusedRetarget()
    local drive = start(seen(20, 0), lanes({ { "main", 0, 0, 400 }, { "yard", -300, -210, -190 } }))
    return drive, step(drive, seen(-200, -300, 100))
end

case("a refused retarget waits five seconds before resuming", function()
    local drive, failed = refusedRetarget()
    equal(failed.status, "no_route", "retarget refused")
    close(failed.bearing, math.deg(math.atan(300 / 250)))
    equal(#failed.ahead, 0, "no old route")
    local road = seen(100, 0, 100)
    equal(step(drive, road, 4.5).status, "no_route", "no early retry")
    local recovered = step(drive, road, 0.5)
    equal(recovered.status, "driving", "retry at five")
    close(recovered.metres, 500)
end)

case("refused samples leave the leg and retry timer unchanged", function()
    local drive = refusedRetarget()
    local bad = seen(0 / 0, 0)
    refused("", Drive.update(drive, bad, 5))
    bad = seen(20, 0)
    bad.heading = at(0, "north")
    refused("", Drive.update(drive, bad, 5))
    for _, value in ipairs({ 0 / 0, math.huge, -1, "3", false }) do -- bound: five invalid values
        bad = seen(20, 0)
        refused("", Drive.update(drive, bad, value))
        for _, name in ipairs({ "capacity", "carried", "delivered" }) do -- bound: three readings
            bad = seen(20, 0)
            bad[name] = value
            refused("", Drive.update(drive, bad, 5))
        end
    end
    equal(step(drive, seen(100, 0, 100), 4).status, "no_route", "timer unchanged")
    equal(step(drive, seen(100, 0, 100), 1).status, "driving", "leg unchanged")
end)

case("caller snapshots are independent and stop is permanent", function()
    local job = { id = "copy", quantity = 10, delivered = 1, cargo = "WHEAT" }
    local world, pair, sample, car = network(), places(), seen(20, 0, 0, 100, 1), { width = 2, height = 3 }
    local drive = assert(Drive.start(world, job, pair, sample, car))
    local first = step(drive, sample)
    equal(job.delivered, 1, "job untouched")
    equal(pair.source.east, 200, "source untouched")
    equal(sample.position.east, 20, "sample untouched")
    equal(car.width, 2, "car untouched")
    job.quantity, pair.source.east, sample.position.east, car.width = 500, 999, 300, 50
    world.graph, first.ahead[1].east = nil, 900
    local nextReport = step(drive, seen(20, 0, 0, 100, 1))
    close(nextReport.left, 9)
    close(nextReport.metres, 190)
    close(nextReport.ahead[1].east, 20)
    equal(step(drive, seen(50, 0, 9, 100, 1)).status, "driving", "copied vehicle")
    equal(Drive.stop(drive), true, "stop")
    equal(step(drive, seen(100, 0), 10).phase, "stopped", "stopped")
    equal(step(drive, seen(400, 200, 0, 0, 10)).phase, "stopped", "still stopped")
end)

local function translate(key)
    local formats = {
        bullshift_drive_to_source = "From %s %s %s l", bullshift_drive_to_destination = "To %s %s %s l",
        bullshift_drive_loading = "Load at %s %s %s l left", bullshift_drive_unloading = "Unload at %s %s %s l aboard",
        bullshift_drive_turn_around = "Turn around",
        bullshift_drive_turn_left = "Left in %s", bullshift_drive_turn_right = "Right in %s",
        bullshift_drive_direct = "Direct %d", bullshift_drive_straight = "Straight", bullshift_drive_no_route = "No route",
        bullshift_drive_done = "Done",
    }
    return formats[key]
end

case("pickup shows litres left and delivery shows litres aboard", function()
    local drive = start()
    local function first(sample)
        return assert(Drive.lines(step(drive, sample), translate))[1]
    end
    equal(first(seen(20, 0)), "From Farm 190 m 100 l", "pickup")
    equal(first(seen(200, 10, 25)), "Load at Farm 0 m 75 l left", "loading")
    equal(first(seen(200, 100, 25)), "To Mill 300 m 25 l", "delivery")
    equal(first(seen(400, 200, 12, 88, 13)), "Unload at Mill 0 m 12 l aboard", "unloading")
end)

case("the report carries valid litres aboard even at pickup", function()
    local report = step(start(), seen(20, 0))
    equal(report.aboard, 0, "empty")
    report.turnAround = "yes"
    refused("bullshift_reason_view", Drive.lines(report, translate))
    report.turnAround = false
    report.aboard = nil
    refused("bullshift_reason_view", Drive.lines(report, translate))
    for _, value in ipairs({ -1, "1", false, math.huge, 0 / 0 }) do -- bound: five invalid amounts
        report.aboard = value
        refused("bullshift_reason_view", Drive.lines(report, translate))
    end
end)

local function facing(drive, sample, heading)
    sample.heading = heading
    local report = step(drive, sample)
    equal(report.status, "driving", "still driving")
    return assert(Drive.lines(report, translate))[2]
end

case("turn around overrides the next turn above 120 degrees until below 90", function()
    local sample = seen(80, 0, 10)
    local drive = start(sample)
    local route = drive.guidance.route
    local function line(degrees)
        local angle = math.rad(degrees)
        return facing(drive, sample, at(math.cos(angle), math.sin(angle)))
    end
    equal(line(119), "Left in 120 m", "119 degrees")
    equal(line(120), "Left in 120 m", "120 degrees")
    equal(line(121), "Turn around", "121 degrees")
    equal(line(91), "Turn around", "91 degrees")
    equal(facing(drive, sample, at(0, 1)), "Turn around", "90 degrees")
    equal(line(89), "Left in 120 m", "89 degrees")
    equal(drive.guidance.route, route, "same route")
    equal(drive.leg.replans, 0, "no replan")
    equal(drive.guidance.offSeconds, 0, "no off-route delay")
    equal(facing(drive, seen(200, 80, 10), at(0, -1)), "Turn around", "northbound segment")
end)

--- The two one-way lanes share endpoints but run 8 m apart between them.
local function importedRoads()
    local frame = assert(Units.frame({ east = "x", north = "z", metresPerUnit = 1, source = "fixture" }))
    local function point(x, z)
        return { x = x, y = 0, z = z or 0 }
    end
    local graph, stats = assert(Import.build("trip", {
        { id = "exit", width = 6, height = 5, points = { point(400), point(500) } },
        { id = "end", width = 6, height = 5, points = { point(-200), point(0) } },
        { id = "main", width = 6, height = 5, points = { point(0), point(200) } },
        { id = "east", width = 6, height = 5, points = { point(200), point(400) } },
        { id = "west", width = 6, height = 5, points = { point(400), point(380, 8), point(220, 8), point(200) } },
    }, { frame = frame, direction = "both" }))
    assert(Roads.closeEdge(graph, "east/back"))
    assert(Roads.closeEdge(graph, "west/back"))
    return { graph = graph, index = assert(Guidance.index(graph, stats.shapes, 50)) }
end

local function headed(x, z, degrees)
    local sample, angle = seen(x, z), math.rad(degrees)
    sample.heading = degrees == 90 and at(0, 1) or at(math.cos(angle), math.sin(angle))
    return sample
end

case("turning against an imported two-way road keeps the route and warns", function()
    local drive = pickup(importedRoads(), headed(60, 0, 0))
    local route = drive.guidance.route
    equal(step(drive, headed(100, 0, 0)).turnAround, false, "along the road")
    local x = 100
    for _, degrees in ipairs({ 180, 150, 121, 95, 90, 89 }) do -- bound: six headings
        for frame = 1, 50 do -- bound: five seconds per heading, stationary then moving
            if frame > 25 then x = x - 0.4 end
            local sample = headed(x, 0, degrees)
            local report = step(drive, sample)
            equal(assert(Drive.lines(report, translate))[2], degrees >= 90 and "Turn around" or "Straight",
                degrees .. " degrees")
            equal(report.status, "driving", "still driving")
            equal(drive.guidance.route, route, "same plan")
            equal(table.concat(route.edges, ","), "main,east", "same edges")
            equal(drive.leg.replans, 0, "no replan")
            equal(drive.guidance.offSeconds, 0, "no delay")
        end
    end
end)

case("the opposite lane and the road before the start both trigger a replan", function()
    for _, row in ipairs({ { 300, 8, "west" }, { -10, 0, "end/back" } }) do -- bound: two departures
        local drive = pickup(importedRoads(), headed(80, 0, 0))
        local sample = headed(row[1], row[2], 180)
        local first = step(drive, sample, 2)
        equal(first.status, "off_route", row[3])
        equal(first.turnAround, false, "no warning off route")
        equal(drive.leg.replans, 0, "wait for patience")
        local nextRoad = step(drive, sample, 1)
        equal(nextRoad.status, "driving", "new plan")
        equal(nextRoad.turnAround, false, "no warning after replan")
        equal(drive.guidance.route.edges[1], row[3], "new first edge")
        equal(drive.leg.replans, 1, "one replan")
    end
end)

case("a first plan facing away follows the heading then turns at the road end", function()
    local drive = pickup(importedRoads(), headed(-100, 0, 180))
    local route = drive.guidance.route
    equal(table.concat(route.edges, ","), "end/back,end,main,east", "planned U-turn")
    equal(step(drive, headed(-200, 0, 180)).turnAround, false, "at the end")
    equal(drive.routeIndex, 1, "outbound")
    step(drive, headed(-200, 0, 90))
    equal(drive.routeIndex, 1, "perpendicular heading keeps the current traversal")
    local returning = step(drive, headed(-160, 0, 0), 4)
    equal(drive.routeIndex, 2, "return edge")
    equal(returning.turnAround, false, "heading along return")
    close(returning.metres, 560)
    step(drive, headed(-160, 0, 90))
    equal(drive.routeIndex, 2, "perpendicular heading stays on the return edge")
    equal(drive.guidance.route, route, "same plan")
    equal(drive.leg.replans, 0, "no replan")
end)

case("leaving a rebased station ignores heading but a resize on the road uses it", function()
    for _, load in ipairs({ 0, 100 }) do -- bound: loading and unloading
        local pair = places()
        pair.source, pair.destination = station("s", "Farm", 400, 0), station("d", "Mill", 400, 0)
        local drive = assert(Drive.start(importedRoads(), JOB, pair, seen(100, 0, load), CAR))
        equal(step(drive, seen(400, 0, load)).phase, load == 0 and "loading" or "unloading", "at station")
        assert(Drive.rebase(drive, importedRoads()))
        local away = headed(100, 0, 180)
        away.carried = load
        step(drive, away)
        equal(drive.guidance.route.edges[1], "main", "same target after station departure")
        equal(drive.guidance.options.heading, nil, "retarget without heading")
        assert(Drive.resize(drive, { width = 3, height = 3 }))
        step(drive, away)
        equal(drive.guidance.route.edges[1], "main/back", "resize follows heading")
        equal(drive.leg.replans, 1, "resize replaces one plan")
    end
end)

case("leaving a rebased station uses wide access without a heading", function()
    local drive = pickup(emptyMap(), seen(400, 0))
    equal(drive.phase, "loading", "at a roadless station")
    assert(Drive.rebase(drive, importedRoads()))
    local report = step(drive, headed(-80, 250, 180))
    equal(report.status, "direct", "outside the live snap")
    close(drive.entry.north, 0)
    close(report.metres, 250 + 480)
end)

case("unknown headings and direct guidance keep their usual line", function()
    local sample = seen(80, 0, 10)
    local drive = start(sample)
    for _, heading in ipairs({ false, at(0, 0), at(math.huge, 1), at(1, 0 / 0) }) do -- bound: four unknowns
        equal(facing(drive, sample, at(-2, 0)), "Turn around", "reverse")
        equal(facing(drive, sample, heading or nil), "Left in 120 m", "unknown")
    end
    sample.heading = at(-1, 0)
    local direct = step(start(sample, emptyMap()), sample)
    equal(direct.status, "direct", "no road")
    equal(assert(Drive.lines(direct, translate))[2], "Direct 58", "direct bearing")
end)

case("turn around stops at thirty route metres even with a long station approach", function()
    local world = lanes({ { "main", 0, 0, 400 } })
    local drive = pickup(world, seen(100, 0), 70)
    equal(facing(drive, seen(369, 0), at(-1, 0)), "Turn around", "31 m")
    equal(facing(drive, seen(370, 0), at(-1, 0)), "Straight", "30 m")
end)

local function siloTrip(load)
    local world = lanes({ { "silo", 0, 0, 19 }, { "main", 43, 0, 400 }, { "terminal", 15, 312, 400 } })
    local pair = { source = station("s", "Silo", 10, 0),
        destination = station("d", "Grain Barge Terminal 02", 400, 15) }
    return assert(Drive.start(world, JOB, pair, seen(10, 0, load), CAR))
end

case("the Silo bearing leads to the main road past both detached stubs", function()
    local drive = siloTrip(100)
    local report = step(drive, seen(10, 0, 100), 0)
    equal(report.status, "direct", "approach")
    close(report.bearing, 0)
    close(report.metres, 43 + 390 + 28)
    equal(drive.guidance, nil, "no live guidance")
    equal(#report.ahead, 0, "no route points")
    equal(report.turn, nil, "no turn")
    local lines = assert(Drive.lines(report, translate))
    equal(lines[2], "Direct 0", "bearing to the projection")
    equal(#lines, 2, "no refusal")
end)

case("loading at the Silo retargets from the yard to the main road entry", function()
    local drive = siloTrip(0)
    assert(drive.guidance)
    local report = step(drive, seen(10, 0, 100))
    equal(report.status, "direct", "next leg")
    equal(drive.guidance, nil, "old leg dropped")
    close(report.bearing, 0)
    close(report.metres, 43 + 390 + 28)
end)

case("a broken route replans to a road entry", function()
    local world = lanes({ { "old", 0, 0, 400 }, { "main", 43, 0, 400 } })
    local drive = pickup(world, seen(10, 0))
    assert(Roads.closeEdge(world.graph, "old"))
    local report = step(drive, seen(10, 0))
    equal(report.status, "direct", "replan")
    close(report.bearing, 0)
    close(report.metres, 43 + 390 + 43)
end)

case("entry bearing and distance follow the driver without planning between retries", function()
    local drive, calls, original = siloTrip(100), 0, Guidance.start
    Guidance.start = function(...)
        calls = calls + 1
        return original(...)
    end
    local moved = step(drive, seen(40, 3, 100), 4.9)
    local before = calls
    local fresh = step(drive, seen(40, 3, 100), 0.1)
    Guidance.start = original
    equal(before, 0, "no search between retries")
    equal(calls, 2, "try both endpoints at five seconds")
    close(moved.bearing, 360 - math.deg(math.atan(30 / 40)))
    close(moved.metres, 50 + 390 + 28)
    close(fresh.bearing, 0)
    close(fresh.metres, 40 + 360 + 28)
end)

case("a retry at exactly 25 m starts normal guidance and clears the entry", function()
    local drive = siloTrip(100)
    assert(drive.entry)
    local report = step(drive, seen(10, 18, 100), 5)
    equal(report.status, "driving", "snap")
    equal(drive.entry, nil, "entry cleared")
    equal(drive.retry, nil, "no retry")
    close(report.metres, 390 + 28)
    close(report.bearing, math.deg(math.atan(150 / 25)))
    close(report.ahead[1].north, 43)
end)

case("the barn to Silo trip goes straight to the station", function()
    local world = lanes({ { "yard", 48, 0, 19 }, { "main", 76, 0, 400 } })
    local pair = places()
    pair.source = station("s", "Silo", 14, 48)
    local drive = assert(Drive.start(world, JOB, pair, seen(0, 0), CAR))
    local report = step(drive, seen(0, 0))
    equal(drive.entry, nil, "skip the yard detour")
    equal(report.status, "direct", "short trip")
    close(report.metres, 50)
    close(report.bearing, math.deg(math.atan(14 / 48)))
end)

case("equal direct and off-road distances favour the station", function()
    local world = lanes({ { "main", 50, 400, 600 } })
    local drive = pickup(world, seen(400, 0), 100)
    equal(drive.entry, nil, "tie")
    close(step(drive, seen(400, 0)).metres, 100)
end)

case("the entry search includes 250 m and stops there", function()
    local world = lanes({ { "main", 250, 0, 400 } })
    local exact = step(pickup(world, seen(10, 0), 250), seen(10, 0))
    equal(exact.status, "direct", "at reach")
    close(exact.bearing, 0)
    close(exact.metres, 250 + 390)
    local beyond = step(pickup(world, seen(10, -1), 250), seen(10, -1))
    equal(beyond.status, "direct", "no road")
    close(beyond.bearing, math.deg(math.atan(390 / 251)))
    close(beyond.metres, math.sqrt(390^2 + 251^2))
end)

case("detached roads at both ends still show no route", function()
    local world = lanes({ { "start", 0, 0, 19 }, { "finish", 0, 312, 400 } })
    local report = step(pickup(world, seen(10, 0)), seen(10, 0))
    equal(report.status, "no_route", "disconnected")
    close(report.bearing, 90)
    equal(assert(Drive.lines(report, translate))[3], "No route", "third line")
end)

case("a new target discards the previous entry", function()
    local drive = siloTrip(100)
    assert(drive.entry)
    local report = step(drive, seen(10, -300))
    equal(report.phase, "to_source", "empty")
    equal(drive.entry, nil, "target changed")
    close(report.metres, 300)
end)

case("loading clears the entry", function()
    local drive = pickup(lanes({ { "main", 43, 0, 400 } }), seen(10, 0))
    assert(drive.entry)
    equal(step(drive, seen(400, 0)).phase, "loading", "at source")
    equal(drive.entry, nil, "loading")
end)

case("unloading clears the entry", function()
    local drive = siloTrip(100)
    assert(drive.entry)
    equal(step(drive, seen(400, 15, 100)).phase, "unloading", "at destination")
    equal(drive.entry, nil, "unloading")
end)

case("completion clears the entry", function()
    local drive = siloTrip(100)
    assert(drive.entry)
    equal(step(drive, seen(10, 0, 0, 0, 100)).phase, "done", "delivered")
    equal(drive.entry, nil, "done")
end)

case("stop clears the entry immediately", function()
    local drive = siloTrip(100)
    assert(drive.entry)
    assert(Drive.stop(drive))
    equal(drive.entry, nil, "stopped")
end)

case("rebase drops the entry on the old graph", function()
    local drive = siloTrip(100)
    assert(drive.entry)
    assert(Drive.rebase(drive, emptyMap()))
    equal(drive.entry, nil, "old graph")
    close(step(drive, seen(10, 0, 100), 0).metres, math.sqrt(390^2 + 15^2))
end)

case("a retry tries at most eight components twice at both ends", function()
    local rows = {}
    for i = 1, 9 do -- bound: nine roads too narrow for the vehicle
        rows[i] = { "road" .. i, i, 0, 400, nil, 1 }
    end
    local drive, calls, original = pickup(lanes(rows), seen(10, 0)), 0, Guidance.start
    Guidance.start = function(...)
        calls = calls + 1
        return original(...)
    end
    local report = step(drive, seen(10, 0), 5)
    Guidance.start = original
    equal(report.status, "no_route", "too narrow")
    equal(calls, 32, "two searches of eight endpoint pairs")
end)

case("a live plan at 25 m wins without a wider search", function()
    local world = lanes({ { "near", 25, 0, 400, 500 }, { "fast", 26, 0, 400 } })
    local original, calls = Guidance.start, 0
    Guidance.start = function(...)
        calls = calls + 1
        return original(...)
    end
    local drive = pickup(world, seen(10, 0))
    Guidance.start = original
    equal(calls, 2, "only the near road")
    equal(drive.entry, nil, "no approach")
    local report = step(drive, seen(10, 0))
    equal(report.phase, "to_source", "pickup")
    equal(report.place, "Silo", "station")
    equal(report.status, "driving", "live guidance")
    equal(report.turn, nil, "no turn")
    close(report.left, 100)
    close(report.bearing, math.deg(math.atan(120 / 25)))
    close(report.metres, 487.5 + 25)
    equal(#report.ahead, 2, "projection and lookahead")
    close(report.ahead[1].east, 10)
    close(report.ahead[1].north, 25)
    close(report.ahead[2].east, 130)
    close(report.ahead[2].north, 25)
end)

case("a U-turn spells out the manoeuvre and distance in both languages", function()
    local report = step(start(seen(20, 0, 10)), seen(25, 0, 10))
    report.turn.turn, report.turn.distance = "u_turn", 20
    local function instruction(format)
        local lines = assert(Drive.lines(report, function(key)
            if key == "bullshift_drive_u_turn" then return format end
            return translate(key)
        end))
        return lines[2]
    end
    equal(instruction("Turn around in %s"), "Turn around in 20 m", "English")
    equal(instruction("In %s wenden"), "In 20 m wenden", "German")
    refused("bullshift_reason_translate", Drive.lines(report, translate))
end)

case("lines round metres and kilometres and show the next turn", function()
    local drive = start(seen(20, 0, 10))
    local report = step(drive, seen(25, 0, 10))
    local lines = assert(Drive.lines(report, translate))
    equal(lines[1], "To Mill 580 m 10 l", "nearest ten")
    equal(lines[2], "Left in 180 m", "next turn")
    report.turn.turn, report.turn.distance = "right", 1000
    equal(assert(Drive.lines(report, translate))[2], "Right in 1.0 km", "kilometre threshold")
    local far = step(start(seen(-1060, 10)), seen(-1060, 10))
    lines = assert(Drive.lines(far, translate))
    equal(lines[1], "From Farm 1.3 km 100 l", "tenths of km")
    equal(lines[2], "Direct 90", "bearing")
    local _, blocked = refusedRetarget()
    lines = assert(Drive.lines(blocked, translate))
    equal(#lines, 3, "line limit")
    equal(lines[3], "No route", "failure shown")
    equal(assert(Drive.lines(step(drive, seen(400, 200, 0, 0, 100)), translate))[1], "Done", "complete")
    assert(Drive.stop(drive))
    equal(#assert(Drive.lines(step(drive, seen(0, 0)), translate)), 0, "hide stopped")
    refused("", Drive.lines(far, function() error("translation failed") end))
    refused("", Drive.lines(far, function() return "%" end))
    far.ahead = { at(math.huge, 0) }
    refused("", Drive.lines(far, translate))
end)

case("plain tables required at public boundaries and inside snapshots", function()
    local world, pair, sample = network(), places(), seen(20, 0)
    local drive = start(sample, world)
    local report = step(drive, sample)
    Spec.expectTableRefusals(Drive, {
        place = { tables = { 1 }, { pair.source }, "s", "WHEAT" },
        goal = { tables = { 1, 2, 3, 4 }, world, pair.source, sample.position, CAR },
        start = { tables = { 1, 2, 3, 4, 5 }, world, JOB, pair, sample, CAR },
        update = { tables = { 1, 2 }, drive, sample, 1 },
        resize = { tables = { 1, 2 }, drive, CAR },
        rebase = { tables = { 1, 2 }, drive, world },
        stop = { tables = { 1 }, drive },
        lines = { tables = { 1 }, report, translate },
    })
    local bad = setmetatable({}, { __metatable = false, __index = function() error("field read") end })
    refused("", Drive.place({ bad }, "s", "WHEAT"))
    refused("", Drive.start({ graph = world.graph, index = {} }, JOB, pair, sample, CAR))
    refused("", Drive.rebase({}, world))
    refused("", Drive.rebase(drive, { graph = world.graph, index = {} }))
    refused("", Drive.start(world, JOB, pair, sample, { width = math.huge, height = 1 }))
    refused("", Drive.start(world, {}, pair, sample, CAR))
    refused("", Drive.stop({}))
    pair.source.cargo = bad
    refused("", Drive.start(world, JOB, pair, sample, CAR))
    sample.heading = bad
    refused("", Drive.update(drive, sample, 1))
    sample.heading, sample.position = nil, bad
    refused("", Drive.update(drive, sample, 1))
    report.turn = bad
    refused("", Drive.lines(report, translate))
end)

case("large integer coordinates become floats before subtraction", function()
    if math.type then
        local pair = places()
        pair.source.east = math.maxinteger
        local sample = seen(math.mininteger, 10)
        local report = step(assert(Drive.start(emptyMap(), JOB, pair, sample, CAR)), sample)
        close(report.bearing, 90)
        equal(math.type(report.metres), "float", "distance float")
        equal(math.type(report.left), "float", "litres float")
    end
end)

local function shortcutNetwork(extra)
    local graph, shapes = assert(Roads.new("trip")), {}
    local points = {
        A = at(0, 0), B = at(200, 0), C = at(200, 200), D = at(600, 200), E = at(400, 0),
        M = at(400, 200), F = at(0, -80), G = at(200, -80),
    }
    for id, point in pairs(points) do -- bound: seven fixture nodes
        assert(Roads.addNode(graph, id, point))
    end
    local function edge(a, b, length, width)
        local id = a .. b
        assert(Roads.addEdge(graph, { id = id, from = a, to = b, length = length, width = width or 6, height = 5 }))
        shapes[id] = { points[a], points[b] }
    end
    edge("A", "B", 200, extra and extra.width)
    if not (extra and extra.dropBC) then edge("B", "C", 200, extra and extra.width) end
    edge("C", "M", 200, extra and extra.width)
    edge("M", "D", 200, extra and extra.width)
    edge("B", "E", 200, extra and extra.width)
    edge("E", "C", 283, extra and extra.width)
    if extra and extra.shortcut then edge("B", "M", extra.shortcut) end
    if extra and extra.returnRoad then edge("M", "B", 283) end
    if extra and extra.fieldRoad then
        edge("F", "G", 200)
        edge("G", "B", 80)
    end
    return { graph = graph, index = assert(Guidance.index(graph, shapes, 50)) }
end

case("broken remaining route replans at once on the new network and falls back when roadless", function()
    local world1 = network()
    local drive = start(seen(50, 0, 80), world1)
    step(drive, seen(200, 80, 80))
    -- Closing already-passed AB leaves the remaining BC -> CD tail valid on world1.
    assert(Roads.closeEdge(world1.graph, "AB"))
    local keptRoute = drive.guidance.route
    assert(Drive.rebase(drive, shortcutNetwork({ dropBC = true })))
    equal(drive.guidance.graph, world1.graph, "passed edge closure keeps remaining tail")
    close(step(drive, seen(200, 80, 80), 0).metres, 320)

    -- Closing BC ahead invalidates the remaining route, names BC and replans at once.
    world1 = network()
    drive = start(seen(50, 0, 80), world1)
    keptRoute = drive.guidance.route
    assert(Roads.closeEdge(world1.graph, "BC"))
    refused("BC", Roads.checkRoute(world1.graph, keptRoute))
    local detourWorld = shortcutNetwork({ dropBC = true })
    assert(Drive.rebase(drive, detourWorld))
    equal(drive.guidance.graph, detourWorld.graph, "replanned immediately")
    local replanned = step(drive, seen(50, 0, 80), 0)
    equal(replanned.phase, "to_destination", "phase preserved")
    close(replanned.metres, 150 + 200 + 283 + 200)

    assert(Roads.closeEdge(detourWorld.graph, "BE"))
    assert(Drive.rebase(drive, emptyMap()))
    local roadless = step(drive, seen(50, 0, 80), 0)
    equal(roadless.status, "direct", "only road removed")
    equal(roadless.phase, "to_destination", "phase unchanged without roads")
    assert(Drive.rebase(drive, shortcutNetwork({ width = 1.5 })))
    equal(step(drive, seen(50, 0, 80), 0).status, "no_route", "width reduced under vehicle")
    assert(Drive.rebase(drive, network()))
    equal(step(drive, seen(50, 0, 80), 0).status, "driving", "road restored")
end)

case("unaffected routes stay steady through rebase and switch networks on the next leg or replan", function()
    local world1 = network()
    local drive = start(seen(20, 0), world1)
    local before = step(drive, seen(80, 0))
    local kept = drive.guidance.route
    assert(Roads.closeEdge(world1.graph, "BE"))
    -- Two edits before the next leg: world3's shorter BM (285 m vs 350 m) must win over world2.
    local world2 = shortcutNetwork({ shortcut = 350 })
    local world3 = shortcutNetwork({ shortcut = 285, fieldRoad = true })
    assert(Drive.rebase(drive, world2))
    assert(Drive.rebase(drive, world3))
    local after = step(drive, seen(80, 0), 0)
    equal(drive.guidance.route, kept, "same route object")
    close(after.metres, before.metres)
    equal(#after.ahead, #before.ahead, "same ahead count")
    close(after.ahead[1].east, before.ahead[1].east)
    close(after.ahead[2].east, before.ahead[2].east)

    -- Leaving onto a newly added road in world3 replans on world3 after patience.
    equal(step(drive, seen(80, -130), 1).status, "direct", "off road in field")
    equal(step(drive, seen(80, -80), 2).status, "off_route", "on new road before patience")
    local rerouted = step(drive, seen(90, -80), 1.1)
    equal(rerouted.status, "driving", "replanned on new network")
    equal(drive.guidance.graph, world3.graph, "switched to world3 on off-route replan")

    -- Re-run clean leg switch to prove next leg takes world3 without any off-route detour.
    world1 = network()
    drive = start(seen(80, 0), world1)
    assert(Drive.rebase(drive, world2))
    assert(Drive.rebase(drive, world3))
    local nextLeg = step(drive, seen(200, -10, 100))
    equal(nextLeg.phase, "to_destination", "switched leg")
    equal(drive.guidance.graph, world3.graph, "newest network used on next leg")
    -- At (200, -10) on world3's fieldRoad G -> B, 10 m remain to B before BM (285 m).
    close(nextLeg.metres, 295)
end)

case("rebase during loading and unloading keeps phase and cargo and plans the next leg on the new network", function()
    local drive = start(seen(20, 0), network())
    equal(step(drive, seen(200, -25)).phase, "loading", "entered loading within 40 m")
    equal(step(drive, seen(200, -40, 25)).phase, "loading", "held at 50 m")
    local fastDelivery = shortcutNetwork({ shortcut = 285, returnRoad = true })
    assert(Drive.rebase(drive, fastDelivery))
    local stillLoading = step(drive, seen(200, -40, 25), 0)
    equal(stillLoading.phase, "loading", "loading preserved in 40-60 m band")
    close(stillLoading.left, 75)
    local delivery = step(drive, seen(200, -10, 50, 0))
    equal(delivery.phase, "to_destination", "trailer full")
    equal(drive.guidance.graph, fastDelivery.graph, "delivery leg uses new network")
    close(delivery.metres, 285)

    equal(step(drive, seen(400, 230, 50, 0)).phase, "unloading", "entered unloading within 40 m")
    equal(step(drive, seen(400, 250, 20, 80, 30)).phase, "unloading", "held unloading at 50 m")
    local fastReturn = shortcutNetwork({ returnRoad = true })
    assert(Drive.rebase(drive, fastReturn))
    local stillUnloading = step(drive, seen(400, 250, 20, 80, 30), 0)
    equal(stillUnloading.phase, "unloading", "unloading preserved in 40-60 m band")
    close(stillUnloading.left, 50)
    local back = step(drive, seen(400, 210, 0, 100, 50))
    equal(back.phase, "to_source", "second pickup trip")
    equal(drive.guidance.graph, fastReturn.graph, "return leg uses new network")
    close(back.metres, 293)
end)

Spec.run()

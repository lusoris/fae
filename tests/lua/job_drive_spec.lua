-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Job drive spec with the real Units, RoadGraph, Guidance and GameCargo modules, loaded in that order.
dofile(arg[1])
local Roads = dofile(arg[2])
local Guidance = dofile(arg[3])
dofile(arg[4])
local Drive = dofile(arg[5])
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
    equal(FaeJobDrive, Drive, "source global")
    local a, b = station("only", " Farm ", 1, 2), station("other", "FARM", 3, 4)
    a.cargo = { OATS = true }
    equal(assert(Drive.place({ a, b }, "  fArM\t", "WHEAT")).id, b.id, "second matches")
    equal(assert(Drive.place({ b, a }, "farm", "WHEAT")).id, b.id, "first matches")
    refused("fae_drive_wrong_cargo", Drive.place({ a, b }, "only", "WHEAT"))
    a.cargo.WHEAT = true
    refused("fae_drive_place_twice", Drive.place({ a, b }, "farm", "WHEAT"))
    b.id = " Farm "
    equal(assert(Drive.place({ a, b }, b.id, "WHEAT")).east, 3, "id beats both names")
    local copy = assert(Drive.place({ a }, "only", "WHEAT"))
    copy.cargo.WHEAT, copy.east = false, 5
    equal(a.cargo.WHEAT, true, "cargo copied")
    equal(a.east, 1, "station copied")
end)

case("place refuses unknown names unsuitable cargo and missing coordinates", function()
    local a = station(nil, "Höfe", 0, 0)
    refused("fae_drive_no_place", Drive.place({ a }, "Höfe!", "WHEAT"))
    refused("fae_drive_no_place", Drive.place({ a }, "HÖFE", "WHEAT"))
    refused("fae_drive_wrong_cargo", Drive.place({ a }, "höfe", "OATS"))
    refused("fae_drive_no_place", Drive.place({ a, [100] = a }, "höfe", "WHEAT"))
    a.north = nil
    refused("fae_drive_no_position", Drive.place({ a }, "höfe", "WHEAT"))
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
    refused("fae_drive_no_road", Drive.goal(world, at(100, -251), at(50, 0), CAR))
    refused("fae_drive_no_route", Drive.goal(world, at(400, 200), at(50, 0), { width = 7, height = 2 }))
    refused("fae_drive_no_road", Drive.goal(world, at(400, 200), at(-500, 0), CAR))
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

case("a refused retarget waits five seconds before resuming", function()
    local drive = start()
    -- Within the 250 m planning radius but outside Guidance's 25 m snap radius.
    local failed = step(drive, seen(100, -50, 100))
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
    local drive = start()
    step(drive, seen(100, -50, 100))
    local bad = seen(0 / 0, 0)
    refused("", Drive.update(drive, bad, 5))
    bad = seen(20, 0)
    bad.heading = at(0, math.huge)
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
        fae_drive_to_source = "From %s %s %s l", fae_drive_to_destination = "To %s %s %s l",
        fae_drive_turn_left = "Left in %s", fae_drive_turn_right = "Right in %s",
        fae_drive_direct = "Direct %d", fae_drive_straight = "Straight", fae_drive_no_route = "No route",
        fae_drive_done = "Done",
    }
    return formats[key]
end

case("lines round metres and kilometres and show the next turn", function()
    local drive = start(seen(20, 0, 10))
    local report = step(drive, seen(25, 0, 10))
    local lines = assert(Drive.lines(report, translate))
    equal(lines[1], "To Mill 580 m 90 l", "nearest ten")
    equal(lines[2], "Left in 180 m", "next turn")
    report.turn.turn, report.turn.distance = "right", 1000
    equal(assert(Drive.lines(report, translate))[2], "Right in 1.0 km", "kilometre threshold")
    local far = step(start(seen(-1060, 10)), seen(-1060, 10))
    lines = assert(Drive.lines(far, translate))
    equal(lines[1], "From Farm 1.3 km 100 l", "tenths of km")
    equal(lines[2], "Direct 90", "bearing")
    local blocked = step(start(), seen(100, -50, 100))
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

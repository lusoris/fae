-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/Guidance.lua, run outside the game.
-- usage: lua5.1 guidance_spec.lua <path to Units.lua> <RoadGraph.lua> <RoadImport.lua> <Guidance.lua>
-- Load the modules in game order. Output and exit status come from spec_harness.lua.

dofile(arg[1])
local Roads = dofile(arg[2])
dofile(arg[3])
local Guidance = dofile(arg[4])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

local CAR = { width = 2, height = 2 }

--- Return the map position at east, north.
local function at(east, north)
    return { east = east, north = north }
end

--- Fail unless `actual` lies within `eps` (default 1e-6) of `expected`.
local function expectClose(actual, expected, what, eps)
    local limit = eps or 1e-6
    if type(actual) ~= "number" or not (math.abs(actual - expected) <= limit) then
        error(what .. ": expected " .. tostring(expected) .. ", got " .. tostring(actual), 2)
    end
end

--- Unordered values must fail even when the expected distance is zero.
case("distance comparison rejects NaN", function()
    expectEqual(pcall(expectClose, 0 / 0, 0, "distance"), false, "NaN accepted")
end)

--- Build a RoadGraph and straight two-point shapes from `nodes` and `edges` lists.
local function buildNetwork(nodes, edges, customShapes)
    local graph = assert(Roads.new("map-1"))
    for _, node in ipairs(nodes) do -- bound: fixture nodes
        assert(Roads.addNode(graph, node[1], node[2]))
    end
    local shapes = {}
    for _, spec in ipairs(edges) do -- bound: fixture edges
        assert(Roads.addEdge(graph, spec))
        local fromPos, toPos = nodes[1][2], nodes[1][2]
        for _, node in ipairs(nodes) do -- bound: fixture nodes
            if node[1] == spec.from then
                fromPos = node[2]
            elseif node[1] == spec.to then
                toPos = node[2]
            end
        end
        shapes[spec.id] = (customShapes and customShapes[spec.id])
            or { at(fromPos.east, fromPos.north), at(toPos.east, toPos.north) }
    end
    return graph, shapes
end

case("guidance indexes a full spline with both endpoints merged", function()
    local import = BullShiftRoadImport
    local length = 5 * (4096 - 1)
    local engine = {
        getSplineLength = function() return length end,
        getIsSplineClosed = function() return false end,
        getUserAttribute = function() return nil end,
        getSplinePosition = function(id, t) return length * t + id - 2, 0, 0 end,
    }
    local roads = assert(import.read(engine, { 1, 2 }, { width = 6, height = 5 }))
    expectEqual(#roads[2].points, 4096, "full sample count")
    local frame = assert(BullShiftUnits.frame({ east = "x", north = "z", metresPerUnit = 1, source = "fixture" }))
    local graph, report = assert(import.build("map-1", roads, { frame = frame, direction = "forward" }))
    local shape = report.shapes[roads[2].id]
    expectEqual(#shape, 4098, "two distinct node positions")
    assert(Guidance.index(graph, report.shapes, 50))
    expectEqual(Guidance.MAX_SHAPE_POINTS, import.MAX_SAMPLES + 2, "import and guidance limits")
    shape[#shape + 1] = at(length + 1, 0)
    expectRefused("exceeds 4098 points", Guidance.index(graph, report.shapes, 50))
end)

--- Build a straight eastbound three-edge road A(0,0) -> B(100,0) -> C(200,0) -> D(300,0).
local function straightCorridor()
    local nodes = { { "A", at(0, 0) }, { "B", at(100, 0) }, { "C", at(200, 0) }, { "D", at(300, 0) } }
    local edges = {
        { id = "e1", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e2", from = "B", to = "C", length = 100, width = 6, height = 5 },
        { id = "e3", from = "C", to = "D", length = 100, width = 6, height = 5 },
    }
    local graph, shapes = buildNetwork(nodes, edges)
    return graph, assert(Guidance.index(graph, shapes, 50)), shapes
end

--- Build a road A(0,0) -> B(100,0) -> C(200,0) with detour B -> D(100,100) -> C and dead-end B -> Z(100,-100).
local function detourNetwork()
    local nodes = {
        { "A", at(0, 0) },
        { "B", at(100, 0) },
        { "C", at(200, 0) },
        { "D", at(100, 100) },
        { "Z", at(100, -100) },
    }
    local edges = {
        { id = "e_ab", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e_bc", from = "B", to = "C", length = 100, width = 6, height = 5 },
        { id = "e_bd", from = "B", to = "D", length = 100, width = 6, height = 5 },
        { id = "e_dc", from = "D", to = "C", length = 142, width = 6, height = 5 },
        { id = "e_bz", from = "B", to = "Z", length = 100, width = 6, height = 5 },
    }
    local graph, shapes = buildNetwork(nodes, edges)
    return graph, assert(Guidance.index(graph, shapes, 50))
end

--- Return two tables whose field reads, tostring, comparison and concatenation raise.
local function hostileTables()
    local function raise() error("metamethod ran") end
    local methods = { __index = raise, __tostring = raise, __concat = raise, __eq = raise }
    local hidden = { __index = raise, __tostring = raise, __concat = raise, __eq = raise, __metatable = false }
    return { setmetatable({}, methods), setmetatable({}, hidden) }
end

local function besideStub()
    local graph, shapes = buildNetwork({
        { "A", at(0, 18) }, { "B", at(400, 18) }, { "X", at(0, 0) }, { "Y", at(19, 0) },
    }, {
        { id = "main", from = "A", to = "B", length = 400, width = 6, height = 5 },
        { id = "stub", from = "Y", to = "X", length = 19, width = 6, height = 5 },
    })
    return graph, assert(Guidance.index(graph, shapes, 50))
end

case("component hits include the projection on each road shape", function()
    local graph, index = besideStub()
    local hits = assert(Guidance.byComponent(graph, index, at(30, 5), 25))
    local main, stub = hits[index.componentOf.A], hits[index.componentOf.X]
    expectClose(main.east, 30, "inside the main road")
    expectClose(main.north, 18, "main road north")
    expectClose(stub.east, 19, "clamped to stub end")
    expectClose(stub.north, 0, "stub north")
end)

case("start and retarget use the goal component even beside a closer stub", function()
    local graph, index = besideStub()
    local state = assert(Guidance.start(graph, index, at(10, 0), "B", CAR))
    expectEqual(state.route.edges[1], "main", "initial road")
    expectEqual(assert(Guidance.update(state, at(10, 0), nil, 4)).status, "driving", "stay on main")
    assert(Guidance.retarget(state, at(10, 0), "B"))
    expectEqual(state.route.edges[1], "main", "next leg")
    expectRefused("", Guidance.start(graph, index, at(10, 0), "B", CAR, { within = 17 }))
end)

case("a disconnected lane facing the driver cannot pull tracking off the chosen road", function()
    local graph, index = besideStub()
    local state = assert(Guidance.start(graph, index, at(10, 18), "B", CAR))
    local report = assert(Guidance.update(state, at(10, 0), at(-1, 0), 1))
    expectEqual(report.status, "driving", "the opposite lane is on another component")
end)

local function opposedRoads(offset)
    local graph, shapes = buildNetwork({ { "A", at(0, 0) }, { "B", at(200, 0) } }, {
        { id = "out", from = "A", to = "B", length = 200, width = 6, height = 5 },
        { id = "return", from = "B", to = "A", length = 200, width = 6, height = 5 },
    }, { ["return"] = { at(200, 0), at(180, offset), at(20, offset), at(0, 0) } })
    local world = { graph = graph, index = assert(Guidance.index(graph, shapes, 50)) }
    return world, assert(Guidance.start(graph, world.index, at(40, 0), "B", CAR))
end

case("only track keeps the route when the reverse edge wins the snap", function()
    local world, state = opposedRoads(0)
    local pos, heading, route = at(75, 3), at(-1, 0), state.route
    local near = { within = 30, route = route, heading = heading }
    expectEqual(assert(Guidance.locate(world.graph, world.index, pos, near)).edge, "return", "normal snap")
    local hits = assert(Guidance.byComponent(world.graph, world.index, pos, near))
    expectEqual(hits[world.index.componentOf.A].edge, "return", "component snap")
    expectEqual(assert(Guidance.update(state, pos, heading, 2)).status, "off_route", "standalone update")
    expectClose(state.offSeconds, 2, "patience started")
    local report = assert(Guidance.track(state, pos, heading, 4, world))
    expectEqual(report.status, "driving", "reverse twin")
    expectEqual(report.routeIndex, 1, "original edge")
    expectClose(report.cosAngle, -1, "against route direction")
    expectClose(report.remaining, 125, "route projection")
    expectClose(state.offSeconds, 0, "patience reset")
    expectEqual(state.route, route, "same plan")
    expectEqual(assert(Guidance.track(state, pos, nil, 4, world)).cosAngle, nil, "no heading")
    expectEqual(assert(Guidance.track(state, pos, at(0, 0), 4, world)).cosAngle, nil, "zero heading")
    expectEqual(assert(Guidance.update(state, pos, heading, 3)).replanned, true, "standalone replan")
end)

case("swapped endpoints alone do not join separate opposite lanes", function()
    local world, state = opposedRoads(8)
    local function track(north)
        return assert(Guidance.track(state, at(75, north), at(-1, 0), 1, world))
    end
    expectEqual(track(4).status, "off_route", "equal distances but different projections")
    expectEqual(track(8).status, "off_route", "on the other lane")
    expectEqual(track(8).status, "replan", "patience expired")
end)

case("coincident projections need reversed graph endpoints", function()
    local graph, shapes = buildNetwork({ { "A", at(0, 0) }, { "B", at(200, 0) }, { "C", at(-50, 0) } }, {
        { id = "out", from = "A", to = "B", length = 200, width = 6, height = 5 },
        { id = "other", from = "B", to = "C", length = 250, width = 6, height = 5 },
    })
    local world = { graph = graph, index = assert(Guidance.index(graph, shapes, 50)) }
    local state = assert(Guidance.start(graph, world.index, at(40, 0), "B", CAR))
    local report = assert(Guidance.track(state, at(75, 0), at(-1, 0), 1, world))
    expectEqual(report.status, "off_route", "different end node")
end)

case("tracking selects the next matching traversal after a loop", function()
    local graph, shapes = buildNetwork({ { "A", at(0, 0) }, { "B", at(200, 0) }, { "C", at(200, 150) } }, {
        { id = "out", from = "A", to = "B", length = 200, width = 6, height = 5 },
        { id = "reverse", from = "B", to = "A", length = 200, width = 6, height = 5 },
        { id = "up", from = "B", to = "C", length = 150, width = 6, height = 5 },
        { id = "home", from = "C", to = "A", length = 250, width = 6, height = 5 },
        { id = "again", from = "A", to = "B", length = 200, width = 6, height = 5 },
    })
    local world = { graph = graph, index = assert(Guidance.index(graph, shapes, 50)) }
    for _, last in ipairs({ "out", "again" }) do -- bound: repeated id and distinct matching edge
        local state = assert(Guidance.start(graph, world.index, at(40, 0), "B", CAR))
        local route = state.route
        route.edges, route.length = { "out", "up", "home", last }, 800
        for _, id in ipairs(route.edges) do -- bound: four edges in the walk
            route.revisions[id] = graph.edges[id].revision
        end
        local function track(x, y, heading)
            return assert(Guidance.track(state, at(x, y), heading, 1, world))
        end
        expectEqual(track(75, 0, at(-1, 0)).routeIndex, 1, "first traversal")
        expectEqual(track(200, 75, at(0, 1)).routeIndex, 2, "loop")
        local report = track(75, 0, at(-1, 0))
        expectEqual(report.routeIndex, 4, "next traversal")
        expectClose(report.remaining, 125, "distance on the final traversal")
    end
end)

case("straight drive reports falling remaining metres and bounded ahead points", function()
    local graph, index = straightCorridor()
    local state = assert(Guidance.start(graph, index, at(20, 0), "D", CAR, { view = 120 }))
    local first = assert(Guidance.update(state, at(50, 0), at(1, 0), 1))
    expectEqual(first.status, "driving", "first status")
    expectClose(first.remaining, 250, "first remaining")
    expectEqual(first.next, nil, "no turn on straight corridor")
    expectEqual(first.replanned, false, "not replanned")
    expectEqual(#first.ahead, 3, "ahead point count")
    expectClose(first.ahead[1].east, 50, "ahead start")
    expectClose(first.ahead[2].east, 100, "ahead node B")
    expectClose(first.ahead[3].east, 170, "ahead capped at 120 m view")
    local second = assert(Guidance.update(state, at(130, 0), at(1, 0), 2))
    expectClose(second.remaining, 170, "second remaining")
    expectClose(second.ahead[#second.ahead].east, 250, "second ahead cap")
    local third = assert(Guidance.update(state, at(240, 0), at(1, 0), 2))
    expectClose(third.remaining, 60, "third remaining")
    expectEqual(#third.ahead, 2, "ahead reaches goal within view")
    expectClose(third.ahead[2].east, 300, "ahead ends at goal")
end)

case("left, right and u-turn junctions announce hand-computed distances", function()
    local nodes = {
        { "A", at(0, 0) }, { "B", at(100, 0) }, { "B2", at(200, 0) },
        { "C", at(100, 80) }, { "C2", at(100, 160) },
        { "D", at(160, 80) }, { "D2", at(240, 80) },
        { "E", at(100, 82) }, { "F", at(110, 92) }, { "F2", at(110, 150) },
    }
    local edges = {
        { id = "e1", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e1_alt", from = "B", to = "B2", length = 100, width = 6, height = 5 },
        { id = "e2", from = "B", to = "C", length = 80, width = 6, height = 5 },
        { id = "e2_alt", from = "C", to = "C2", length = 80, width = 6, height = 5 },
        { id = "e3", from = "C", to = "D", length = 60, width = 6, height = 5 },
        { id = "e3_alt", from = "D", to = "D2", length = 80, width = 6, height = 5 },
        { id = "e4", from = "D", to = "E", length = 75, width = 6, height = 5 },
        { id = "e5", from = "E", to = "F", length = 15, width = 6, height = 5 },
        { id = "e5_alt", from = "E", to = "F2", length = 70, width = 6, height = 5 },
    }
    -- e4 bends in its final 10 m to head north-east (45 deg), matching e5 so E is straight over the 10 m window.
    local custom = { e4 = { at(160, 80), at(90, 72), at(100, 82) } }
    local graph, shapes = buildNetwork(nodes, edges, custom)
    local index = assert(Guidance.index(graph, shapes, 50))
    local state = assert(Guidance.start(graph, index, at(30, 0), "F", CAR, { arrive = 5 }))
    local r1 = assert(Guidance.update(state, at(30, 0), at(1, 0), 0))
    expectEqual(r1.next.turn, "left", "B turn")
    expectClose(r1.next.distance, 70, "B distance")
    expectClose(r1.next.point.east, 100, "B east")
    expectClose(r1.next.point.north, 0, "B north")
    local r2 = assert(Guidance.update(state, at(100, 20), at(0, 1), 1))
    expectEqual(r2.next.turn, "right", "C turn")
    expectClose(r2.next.distance, 60, "C distance")
    expectClose(r2.next.point.north, 80, "C north")
    local r3 = assert(Guidance.update(state, at(115, 80), at(1, 0), 1))
    expectEqual(r3.next.turn, "u_turn", "D turn")
    expectClose(r3.next.distance, 45, "D distance")
    local r4 = assert(Guidance.update(state, at(95, 77), at(1, 1), 1))
    expectEqual(r4.next, nil, "10 m chord at E is straight so E is unannounced")
end)

case("straight junctions and single-exit bends are not announced", function()
    local nodes = {
        { "A", at(0, 0) },
        { "B", at(100, 0) },
        { "S", at(100, -80) },
        { "C", at(200, 20) },
        { "D", at(200, 120) },
        { "N", at(200, 200) },
        { "E", at(100, 120) },
    }
    local edges = {
        { id = "e_ab", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e_bs", from = "B", to = "S", length = 80, width = 6, height = 5 },
        { id = "e_bc", from = "B", to = "C", length = 102, width = 6, height = 5 },
        { id = "e_cd", from = "C", to = "D", length = 100, width = 6, height = 5 },
        { id = "e_dn", from = "D", to = "N", length = 80, width = 6, height = 5 },
        { id = "e_de", from = "D", to = "E", length = 100, width = 6, height = 5 },
    }
    local graph, shapes = buildNetwork(nodes, edges)
    local index = assert(Guidance.index(graph, shapes, 50))
    local state = assert(Guidance.start(graph, index, at(40, 0), "E", CAR))
    local report = assert(Guidance.update(state, at(40, 0), at(1, 0), 0))
    expectEqual(report.next.turn, "left", "skips straight B and 1-exit C to announce D")
    expectClose(report.next.distance, 262, "60 on e_ab + 102 on e_bc + 100 on e_cd")
    expectClose(report.next.point.east, 200, "D east")
    expectClose(report.next.point.north, 120, "D north")
end)

case("leaving the route for 2 s and returning keeps the plan", function()
    local graph, index = detourNetwork()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
    local off = assert(Guidance.update(state, at(100, 50), at(0, 1), 2))
    expectEqual(off.status, "off_route", "off route under patience")
    expectEqual(off.replanned, false, "no new plan at 2 s")
    local back = assert(Guidance.update(state, at(120, 0), at(1, 0), 2))
    expectEqual(back.status, "driving", "back on route")
    expectEqual(back.replanned, false, "kept original plan")
    expectClose(back.remaining, 80, "remaining on original route")
    local offAgain = assert(Guidance.update(state, at(100, 50), at(0, 1), 2))
    expectEqual(offAgain.status, "off_route", "timer reset on return")
    expectEqual(offAgain.replanned, false, "still under patience")
end)

case("leaving the route for 4 s replans from the new road", function()
    local graph, index = detourNetwork()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
    local step1 = assert(Guidance.update(state, at(100, 50), at(0, 1), 2))
    expectEqual(step1.status, "off_route", "2 s off route")
    expectEqual(step1.replanned, false, "not replanned yet")
    local step2 = assert(Guidance.update(state, at(100, 60), at(0, 1), 2))
    expectEqual(step2.status, "driving", "driving on new plan at 4 s")
    expectEqual(step2.replanned, true, "replanned after patience")
    expectClose(step2.remaining, 182, "40 left on e_bd + 142 on e_dc")
    -- Now deviate onto dead-end e_bz for 4 s: replan refuses, state stays, retries after patience.
    local dead = assert(Guidance.update(state, at(100, -50), at(0, -1), 4))
    expectEqual(dead.status, "no_route", "dead end refuses replan")
    expectEqual(dead.replanned, false, "refused replan")
    assert(type(dead.reason) == "string" and string.find(dead.reason, "manual guidance:", 1, true), "reason")
    local wait = assert(Guidance.update(state, at(100, -55), at(0, -1), 1))
    expectEqual(wait.status, "off_route", "waits patience before retrying")
    local retry = assert(Guidance.update(state, at(100, -60), at(0, -1), 3))
    expectEqual(retry.status, "no_route", "retries after patience")
    local recovered = assert(Guidance.update(state, at(100, 60), at(0, 1), 1))
    expectEqual(recovered.status, "driving", "old route kept in state")
end)

case("driving the wrong way on a two-way road triggers off_route and replans", function()
    local nodes = { { "A", at(0, 0) }, { "B", at(100, 0) }, { "C", at(200, 0) }, { "D", at(100, -80) } }
    local edges = {
        { id = "e_ab", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e_ba", from = "B", to = "A", length = 100, width = 6, height = 5 },
        { id = "e_bc", from = "B", to = "C", length = 100, width = 6, height = 5 },
        { id = "e_ad", from = "A", to = "D", length = 130, width = 6, height = 5 },
        { id = "e_dc", from = "D", to = "C", length = 130, width = 6, height = 5 },
    }
    local graph, shapes = buildNetwork(nodes, edges)
    local index = assert(Guidance.index(graph, shapes, 50))
    local state = assert(Guidance.start(graph, index, at(60, 0), "C", CAR, { heading = at(1, 0) }))
    local forward = assert(Guidance.update(state, at(60, 0), at(1, 0), 0.5))
    expectEqual(forward.status, "driving", "eastbound on route")
    expectClose(forward.remaining, 140, "remaining eastbound")
    local wrong1 = assert(Guidance.update(state, at(60, 0), at(-1, 0), 1))
    expectEqual(wrong1.status, "off_route", "westbound matched e_ba")
    expectEqual(wrong1.replanned, false, "under patience")
    local wrong2 = assert(Guidance.update(state, at(40, 0), at(-1, 0), 3))
    expectEqual(wrong2.status, "driving", "replanned via e_ba -> A -> B -> C")
    expectEqual(wrong2.replanned, true, "replanned true")
    expectClose(wrong2.remaining, 240, "40 to A + 200 via A -> B -> C")
end)

case("driving far from any road reports no_road and back, then recovers", function()
    local graph, index = straightCorridor()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
    local field = assert(Guidance.update(state, at(80, 75), at(0, 1), 5))
    expectEqual(field.status, "no_road", "far in field")
    expectEqual(field.replanned, false, "not replanned")
    expectClose(field.back.east, 80, "nearest route east")
    expectClose(field.back.north, 0, "nearest route north")
    expectClose(field.back.distance, 75, "straight distance back")
    assert(type(field.reason) == "string" and string.find(field.reason, "no road within", 1, true), "reason")
    local returned = assert(Guidance.update(state, at(90, 4), at(1, 0), 1))
    expectEqual(returned.status, "driving", "recovered on route")
    expectEqual(returned.replanned, false, "same plan")
    expectEqual(returned.back, nil, "no back field while driving")
    expectClose(returned.remaining, 110, "remaining")
end)

case("a closed or narrowed edge ahead replans on the same update", function()
    local graph, index = detourNetwork()
    local state = assert(Guidance.start(graph, index, at(30, 0), "C", CAR))
    assert(Roads.closeEdge(graph, "e_bc"))
    local detour = assert(Guidance.update(state, at(40, 0), at(1, 0), 0.1))
    expectEqual(detour.status, "driving", "replanned immediately")
    expectEqual(detour.replanned, true, "replanned on same update")
    expectClose(detour.remaining, 302, "60 on e_ab + 100 on e_bd + 142 on e_dc")
    assert(Roads.changeEdge(graph, "e_dc", { width = 1.5 }))
    local blocked = assert(Guidance.update(state, at(50, 0), at(1, 0), 0.1))
    expectEqual(blocked.status, "no_route", "narrowed detour fails")
    expectEqual(blocked.replanned, false, "no valid detour left")
    assert(type(blocked.reason) == "string" and string.find(blocked.reason, "manual guidance:", 1, true), "reason")
end)

case("reaching the goal stays arrived across wobbles until retarget", function()
    local graph, index = straightCorridor()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR, { arrive = 15, view = 60 }))
    local arrived = assert(Guidance.update(state, at(188, 0), at(1, 0), 1))
    expectEqual(arrived.status, "arrived", "arrived within 15 m")
    expectEqual(arrived.remaining, 0, "zero remaining")
    expectEqual(arrived.next, nil, "no next turn")
    expectEqual(#arrived.ahead, 0, "empty ahead")
    local wobbleRoad = assert(Guidance.update(state, at(150, 5), at(-1, 0), 4))
    expectEqual(wobbleRoad.status, "arrived", "wobble outside arrive stays arrived")
    expectEqual(wobbleRoad.replanned, false, "no replan while arrived")
    local wobbleField = assert(Guidance.update(state, at(150, 90), at(0, 1), 5))
    expectEqual(wobbleField.status, "arrived", "field wobble stays arrived")
    expectRefused("node Z is not in the graph", Guidance.retarget(state, at(195, 0), "Z"))
    expectEqual( assert(Guidance.update(state, at(150, 90), nil, 1)).status, "arrived", "failed retarget keeps state")
    expectEqual(Guidance.retarget(state, at(195, 0), "D"), state, "retarget returns state")
    local resumed = assert(Guidance.update(state, at(210, 0), at(1, 0), 1))
    expectEqual(resumed.status, "driving", "driving to new destination")
    expectClose(resumed.remaining, 90, "90 m to D")
    expectClose(resumed.ahead[#resumed.ahead].east, 270, "kept 60 m view option")
    expectEqual(assert(Guidance.update(state, at(290, 0), at(1, 0), 1)).status, "arrived", "arrived at D")
end)

case("stop marks guidance stopped permanently", function()
    local graph, index = straightCorridor()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
    expectEqual(assert(Guidance.update(state, at(30, 0), at(1, 0), 1)).status, "driving", "driving before stop")
    expectEqual(Guidance.stop(state), true, "stop returns true")
    for _, pos in ipairs({ at(40, 0), at(198, 0), at(40, 90) }) do -- bound: three positions
        local report = assert(Guidance.update(state, pos, at(1, 0), 5))
        expectEqual(report.status, "stopped", "stays stopped")
        expectEqual(report.remaining, 0, "stopped remaining")
        expectEqual(report.next, nil, "stopped next")
        expectEqual(#report.ahead, 0, "stopped ahead")
        expectEqual(report.replanned, false, "stopped replanned")
    end
    expectRefused("stopped", Guidance.retarget(state, at(40, 0), "D"))
end)

case("locate prefers a route edge, aligns with heading and scales metres to edge length", function()
    local nodes = {
        { "A", at(0, 0) }, { "B", at(100, 0) },
        { "A2", at(0, 4) }, { "B2", at(100, 4) },
        { "P", at(0, 10) }, { "Q", at(100, 10) },
        { "M", at(0, 60) }, { "N", at(100, 60) },
    }
    local edges = {
        { id = "e_ab", from = "A", to = "B", length = 100, width = 6, height = 5 },
        { id = "e_ba", from = "B2", to = "A2", length = 100, width = 6, height = 5 },
        { id = "e_pq", from = "P", to = "Q", length = 100, width = 6, height = 5 },
        { id = "e_mn", from = "M", to = "N", length = 120, width = 6, height = 5 },
    }
    local custom = { e_mn = { at(2, 60), at(98, 60) } }
    local graph, shapes = buildNetwork(nodes, edges, custom)
    local index = assert(Guidance.index(graph, shapes, 50))
    local eastHit = assert(Guidance.locate(graph, index, at(40, 1), { within = 25, heading = at(1, 0) }))
    expectEqual(eastHit.edge, "e_ab", "east heading")
    expectClose(eastHit.metres, 40, "east metres")
    local westHit = assert(Guidance.locate(graph, index, at(40, 1), { within = 25, heading = at(-1, 0) }))
    expectEqual(westHit.edge, "e_ba", "west heading beats closer against-heading e_ab")
    expectClose(westHit.metres, 60, "west metres")
    expectEqual(assert(Guidance.locate(graph, index, at(50, 9), 25)).edge, "e_pq", "closer non-route without route")
    local route = assert(Roads.route(graph, "A", "B", CAR))
    local routeHit = assert(Guidance.locate(graph, index, at(50, 9), { within = 25, route = route }))
    expectEqual(routeHit.edge, "e_ab", "route edge wins within 25 m")
    expectClose(routeHit.off, 9, "route off")
    local scaled = assert(Guidance.locate(graph, index, at(26, 60), 10))
    expectEqual(scaled.edge, "e_mn", "merged edge")
    expectClose(scaled.metres, 30, "24/96 share scaled by 120 m edge length")
    assert(Roads.closeEdge(graph, "e_pq"))
    expectEqual(assert(Guidance.locate(graph, index, at(50, 9), 25)).edge, "e_ba", "closed edge skipped")
end)

case("NaN positions, bad seconds, missing shapes and unknown shape edges are refused", function()
    local graph, index, shapes = straightCorridor()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
    for _, badPos in ipairs({ at(0 / 0, 0), at(0, 0 / 0), at(math.huge, 0), { x = 1, z = 2 }, 7 }) do -- bound: five
        expectRefused("finite east and north", Guidance.locate(graph, index, badPos, 25))
        expectRefused("finite east and north", Guidance.start(graph, index, badPos, "C", CAR))
        expectRefused("finite east and north", Guidance.update(state, badPos, nil, 1))
        expectRefused("finite east and north", Guidance.retarget(state, badPos, "C"))
    end
    for _, badSec in ipairs({ -0.1, -5, 0 / 0, math.huge, -math.huge, "1", false }) do -- bound: seven
        expectRefused("elapsed seconds", Guidance.update(state, at(20, 0), nil, badSec))
    end
    expectRefused("elapsed seconds", Guidance.update(state, at(20, 0), nil, nil))
    expectRefused("missing shape for edge e3", Guidance.index(graph, { e1 = shapes.e1, e2 = shapes.e2 }, 50))
    expectRefused("edge ghost in shapes is not in the graph", Guidance.index(graph,
        { e1 = shapes.e1, e2 = shapes.e2, e3 = shapes.e3, ghost = { at(0, 0), at(10, 0) } }, 50))
    expectRefused("at least two", Guidance.index(graph, { e1 = { at(0, 0) }, e2 = shapes.e2, e3 = shapes.e3 }, 50))
    expectRefused("positive length", Guidance.index(graph,
        { e1 = { at(5, 5), at(5, 5) }, e2 = shapes.e2, e3 = shapes.e3 }, 50))
    for _, badCell in ipairs({ 0, -10, 0 / 0, math.huge, 1e-6 }) do -- bound: five bad cell sizes
        expectRefused("cell", Guidance.index(graph, shapes, badCell))
    end
    expectRefused("no road within 5 m", Guidance.locate(graph, index, at(50, 20), 5))
    expectRefused("unknown guidance option", Guidance.start(graph, index, at(20, 0), "C", CAR, { bogus = 1 }))
end)

case("index with 2000 edges visits only nearby grid cells in locate", function()
    local graph = assert(Roads.new("grid-2000"))
    local shapes = {}
    for col = 0, 50 do -- bound: 51 columns
        for row = 0, 39 do -- bound: 40 rows (2040 nodes)
            assert(Roads.addNode(graph, "n_" .. col .. "_" .. row, at(col * 100, row * 100)))
        end
    end
    for col = 0, 49 do -- bound: 50 columns
        for row = 0, 39 do -- bound: 40 rows (2000 edges)
            local id = "e_" .. col .. "_" .. row
            local fromId, toId = "n_" .. col .. "_" .. row, "n_" .. (col + 1) .. "_" .. row
            assert(Roads.addEdge(graph, { id = id, from = fromId, to = toId, length = 100, width = 6, height = 5 }))
            shapes[id] = { at(col * 100, row * 100), at((col + 1) * 100, row * 100) }
        end
    end
    expectEqual(graph.edgeCount, 2000, "2000 edges built")
    local index = assert(Guidance.index(graph, shapes, 100))
    local visited = {}
    local hit = assert(Guidance.locate(graph, index, at(2340, 1706), { within = 20, visited = visited }))
    expectEqual(hit.edge, "e_23_17", "matched grid edge")
    expectClose(hit.metres, 40, "40 m along edge")
    expectClose(hit.off, 6, "6 m north of edge")
    assert(visited.cells >= 1 and visited.cells <= 4, "visited too many cells: " .. tostring(visited.cells))
    assert(visited.edges >= 1 and visited.edges <= 8, "visited too many edges: " .. tostring(visited.edges))
end)

case("loading defines BullShiftGuidance and refuses non-guidance values", function()
    expectEqual(BullShiftGuidance, Guidance, "global")
    local graph, index = straightCorridor()
    local otherGraph = assert(Roads.new("map-2"))
    for _, bad in ipairs({ 42, "bad", {} }) do -- bound: three non-graph values
        expectRefused("", Guidance.index(bad, {}, 50))
        expectRefused("", Guidance.locate(bad, index, at(0, 0), 25))
        expectRefused("", Guidance.locate(graph, bad, at(0, 0), 25))
        expectRefused("", Guidance.start(bad, index, at(0, 0), "C", CAR))
        expectRefused("", Guidance.start(graph, bad, at(0, 0), "C", CAR))
        expectRefused("", Guidance.update(bad, at(0, 0), nil, 1))
        expectRefused("", Guidance.retarget(bad, at(0, 0), "C"))
        expectRefused("", Guidance.stop(bad))
    end
    expectRefused("map map-2", Guidance.locate(otherGraph, index, at(0, 0), 25))
    expectRefused("map map-2", Guidance.start(otherGraph, index, at(0, 0), "C", CAR))
end)

case("every guidance function refuses metatables on each table argument and nested record", function()
    local graph, index, shapes = straightCorridor()
    local state = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
    local rows = {
        index = { tables = { 1, 2, 3 }, graph, shapes, 50 },
        byComponent = { tables = { 1, 2, 3, 4 }, graph, index, at(20, 0), { within = 25 } },
        locate = { tables = { 1, 2, 3, 4 }, graph, index, at(20, 0), { within = 25 } },
        start = { tables = { 1, 2, 3, 4, 5, 6 }, graph, index, at(20, 0), "C", CAR, { within = 25 } },
        track = { tables = { 1, 2, 3, 4, 5 }, state, at(20, 0), at(1, 0), 1, { graph = graph, index = index } },
        update = { tables = { 1, 2, 3, 4 }, state, at(20, 0), at(1, 0), 1 },
        retarget = { tables = { 1, 2, 3 }, state, at(20, 0), "D" },
        stop = { tables = { 1 }, state },
    }
    local function hide(tbl)
        return setmetatable(tbl, { __index = function() error("read") end, __metatable = false })
    end
    local g2, i2, s2 = straightCorridor()
    local st2 = assert(Guidance.start(g2, i2, at(20, 0), "C", CAR))
    Spec.expectTableRefusals(Guidance, rows, { [graph] = hide(g2), [index] = hide(i2), [state] = hide(st2) })
    for _, hostile in ipairs(hostileTables()) do -- bound: two hostile tables
        expectRefused("plain table", Guidance.index(graph, { e1 = hostile, e2 = s2.e2, e3 = s2.e3 }, 50))
        expectRefused("plain table", Guidance.index(graph, { e1 = { hostile, at(100, 0) }, e2 = s2.e2, e3 = s2.e3 },
            50))
        expectRefused("plain table", Guidance.locate(graph, index, at(20, 0), { within = 25, route = hostile }))
        expectRefused("plain table", Guidance.locate(graph, index, at(20, 0),
            { within = 25, route = { edges = hostile } }))
        expectRefused("plain table", Guidance.locate(graph, index, at(20, 0), { within = 25, heading = hostile }))
        expectRefused("plain table", Guidance.locate(graph, index, at(20, 0), { within = 25, visited = hostile }))
        expectRefused("plain table", Guidance.start(graph, index, at(20, 0), "C", CAR, { heading = hostile }))
        expectRefused("edge a table in shapes", Guidance.index(graph,
            { [hostile] = { at(0, 0), at(10, 0) }, e1 = s2.e1, e2 = s2.e2, e3 = s2.e3 }, 50))
        expectRefused("not a table", Guidance.locate(graph, index, at(20, 0), { within = 25, [hostile] = 1 }))
        expectRefused("unknown guidance option a table", Guidance.start(graph, index, at(20, 0), "C", CAR,
            { [hostile] = 1 }))
        expectRefused("node a table is not in the graph", Guidance.start(graph, index, at(20, 0), hostile, CAR))
        expectRefused("route is for map a table", Guidance.locate(graph, index, at(20, 0),
            { within = 25, route = { mapId = hostile, edges = {} } }))
    end
end)

case("Guidance integer limits match float inputs", function()
    local graph, index, shapes = straightCorridor()
    local function runIndex(_, cell)
        local built, reason = Guidance.index(graph, shapes, cell)
        return built and built.cellCount, reason
    end
    local function runStart(_, east, north, width, height, within, leave, patience, arrive, view)
        local st, reason = Guidance.start(graph, index, at(east, north), "C",
            { width = width, height = height },
            { within = within, leave = leave, patience = patience, arrive = arrive, view = view })
        return st and st.route.length, reason
    end
    local function runUpdate(fn, east, north, hEast, hNorth, seconds)
        local st = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
        local rep, reason = fn(st, at(east, north), at(hEast, hNorth), seconds, { graph = graph, index = index })
        return rep and rep.remaining, reason
    end
    local function runRetarget(_, east, north)
        local st = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
        local out, reason = Guidance.retarget(st, at(east, north), "D")
        return out and out.route.length, reason
    end
    local function runStop(_)
        local st = assert(Guidance.start(graph, index, at(20, 0), "C", CAR))
        return Guidance.stop(st)
    end
    Spec.expectIntegerLimits(Guidance, {
        index = { args = { 50 }, numbers = { 1 }, invoke = runIndex },
        byComponent = { args = { graph, index, at(20, 0), { within = 25 } },
            numbers = { { 3, "east" }, { 3, "north" }, { 4, "within" } }, result = "table",
            invoke = function(fn, g, idx, pos, near)
                local hits, reason = fn(g, idx, pos, near)
                return hits and hits[1], reason
            end },
        locate = { args = { graph, index, at(20, 0), { within = 25 } },
            numbers = { { 3, "east" }, { 3, "north" }, { 4, "within" } }, result = "table" },
        start = { args = { 20, 0, 2, 2, 25, 30, 3, 15, 150 }, numbers = { 1, 2, 3, 4, 5, 6, 7, 8, 9 },
            invoke = runStart },
        track = { args = { 40, 0, 1, 0, 1 }, numbers = { 1, 2, 3, 4, 5 }, invoke = runUpdate },
        update = { args = { 40, 0, 1, 0, 1 }, numbers = { 1, 2, 3, 4, 5 }, invoke = runUpdate },
        retarget = { args = { 40, 0 }, numbers = { 1, 2 }, invoke = runRetarget },
        stop = { args = { 1 }, numbers = {}, result = "boolean", invoke = runStop },
    })
end)

case("large Lua 5.4 integers in shapes and elapsed seconds do not wrap", function()
    if not math.type then
        return -- Lua 5.1 and LuaJIT have no integer subtype.
    end
    local maxInt = math.maxinteger
    local span = (maxInt + 0.0) + 100.0
    local graph = assert(Roads.new("huge-int"))
    assert(Roads.addNode(graph, "A", at(-100, 0)))
    assert(Roads.addNode(graph, "B", at(maxInt, 0)))
    assert(Roads.addEdge(graph, { id = "e1", from = "A", to = "B", length = span, width = 6, height = 5 }))
    local shapes = { e1 = { at(-100, 0), at(maxInt, 0) } }
    local index = assert(Guidance.index(graph, shapes, span))
    local hit = assert(Guidance.locate(graph, index, at(0, 0), 25))
    expectEqual(hit.edge, "e1", "wide integer shape edge")
    expectClose(hit.off, 0, "projected onto segment without integer wrap")
end)

Spec.run()

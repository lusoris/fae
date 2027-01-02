-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Guide a player or helper through one claimed job, including repeat trips and edits (issues 149, 155, 157, 159).
-- FS25 1.26.0.0, run 5: guidance and the marker label used engine station names. Turn lines followed
-- the drive in this map frame. Road edits during a session have not been tried in the game yet.
-- Show litres left to load at pickup and counted litres aboard on delivery. The heading warning
-- changes only the turn line. It has not been tried in the game yet. On a two-way road the first plan
-- follows the driver's heading. Turning back on that road keeps the plan. Passing the start of the route
-- onto another segment or taking a separate opposite lane can trigger a replan.
-- The caller supplies map metres and litres. No steering, job writes or game globals.
-- Copy job, station, vehicle and last-seen data. Keep the graph and its index as read-only handles so
-- Guidance can see road closures. `rebase` checks what remains of an active route on its graph, keeping an
-- unaffected route without a jump until the next leg or off-route replan (which uses the newest network) and
-- planning at once during a drive when the remaining route fails or no route was active. At a station it
-- waits for departure. Phase, cargo readings, job and places stay unchanged. Without a nearby road, show
-- a direct bearing.
-- Leaving a station after a road refresh uses the leg-change search without heading. A clearance change
-- of at least 5 cm on the way invalidates the plan and keeps the heading preference for its replacement.
-- Track the first distance and actual steps. Count only successful replacements after the first road plan
-- on each leg, even when that first plan takes a retry. Return one legLine on arrival for the caller to log.
-- Load Units, RoadGraph, Guidance and GameCargo first. source() defines BullShiftJobDrive, dofile also returns it.

local Units = BullShiftUnits or error("load lua/bullshift/Units.lua before lua/bullshift/JobDrive.lua")
local Roads = BullShiftRoadGraph or error("load lua/bullshift/RoadGraph.lua before lua/bullshift/JobDrive.lua")
local Guidance = BullShiftGuidance or error("load lua/bullshift/Guidance.lua before lua/bullshift/JobDrive.lua")
local Cargo = BullShiftGameCargo or error("load lua/bullshift/GameCargo.lua before lua/bullshift/JobDrive.lua")

local JobDrive = {}
local DRIVE = {}
local NEAR, LEAVE, REACH = 40.0, 60.0, 250.0
local SIZE_CHANGE, MAX_STEP = 0.05, 50.0
local MAX_COMPONENTS = 8
local RETRY, TOLERANCE = 5.0, 0.5
local CLOCK_EPSILON = 1e-9 -- Accumulated rounding when counting down in frame-sized steps.
local MAX_STATIONS = 5000 -- GameCargo's limit per station list.
local NO_ROAD, NO_ROUTE = "bullshift_drive_no_road", "bullshift_drive_no_route"
local NO_POSITION, NO_PLACE = "bullshift_drive_no_position", "bullshift_drive_no_place"
local atan2 = math.atan2 or math.atan
local ORIGIN = { east = 0.0, north = 0.0 }

local function plain(value)
    return type(value) == "table" and getmetatable(value) == nil
end

local function text(value)
    return type(value) == "string" and value ~= ""
end

local function finite(value)
    return type(value) == "number" and value > -math.huge and value < math.huge
end

local function amount(value)
    return finite(value) and value >= 0
end

local function position(value)
    return plain(value) and finite(value.east) and finite(value.north)
end

local function vehicleFitsSpec(vehicle)
    return plain(vehicle) and finite(vehicle.width) and vehicle.width > 0
        and finite(vehicle.height) and vehicle.height > 0
end

--- Station names fold like cargo names: trimmed, ASCII letters only, independent of the runtime's locale.
local folded = Cargo.folded

local function stationRecord(item)
    return plain(item) and text(item.name) and (item.id == nil or text(item.id)) and plain(item.cargo)
end

--- The length operator can miss holes. Check every key before using a list in index order.
local function listOf(items, limit, valid)
    if not plain(items) then
        return false
    end
    local count, last = 0, 0
    for i, item in pairs(items) do -- bound: limit entries plus one to detect overflow
        if count >= limit or not finite(i) or i < 1 or i % 1 ~= 0 or not valid(item) then
            return false
        end
        count, last = count + 1, math.max(last, i)
    end
    return count == last
end

--- Copy the selected station, including the union of GameCargo's two fill type sets.
local function copyStation(item, cargo)
    if not stationRecord(item) then
        return nil, NO_PLACE
    end
    if item.cargo[cargo] ~= true then
        return nil, "bullshift_drive_wrong_cargo"
    end
    if not position(item) then
        return nil, NO_POSITION
    end
    local types, count = {}, 0
    for name, takes in pairs(item.cargo) do -- bound: 2 * 5000 GameCargo fill types, then refuse
        count = count + 1
        if count > 10000 or not text(name) or type(takes) ~= "boolean" then
            return nil, "bullshift_drive_wrong_cargo"
        end
        types[name] = takes
    end
    return { id = item.id, name = item.name, east = item.east + 0.0, north = item.north + 0.0, cargo = types }
end

--- Exact ids win over names, including when that id cannot handle the cargo.
function JobDrive.place(stations, wanted, cargo)
    if not text(wanted) or not text(cargo) or not listOf(stations, MAX_STATIONS, stationRecord) then
        return nil, NO_PLACE
    end
    local name, exact, match = folded(wanted)
    local found, multiple, duplicate = false, false, false
    for i = 1, #stations do -- bound: at most 5000 stations per GameCargo list
        local item = stations[i]
        if item.id == wanted then
            duplicate, exact = exact ~= nil, item
        elseif name ~= "" and folded(item.name) == name then
            found = true
            if item.cargo[cargo] == true then
                multiple, match = match ~= nil, item
            end
        end
    end
    if duplicate or (not exact and multiple) then
        return nil, "bullshift_drive_place_twice"
    end
    if not exact and not match then
        return nil, found and "bullshift_drive_wrong_cargo" or NO_PLACE
    end
    return copyStation(exact or match, cargo)
end

--- Use Guidance's directed start-edge and junction rules. A route including the player's
-- current edge counts only the part still to drive, even when comparing against a zero-edge route.
local function candidate(world, place, from, vehicle, hit, node, options)
    local plan = Guidance.start(world.graph, world.index, from, node, vehicle, options)
    local off = Units.distance(world.graph.nodes[node], place)
    if not plan or not off then
        return nil
    end
    local length = plan.route.length
    if plan.route.edges[1] == hit.edge then
        length = length - hit.metres
    end
    if finite(length + off) then
        return { node = node, off = off + 0.0 }, length + off, plan
    end
end

--- Rank common components by the two projections before trying either endpoint.
local function commonRoads(starts, goals, within)
    local roads = {}
    for id, hit in pairs(starts) do -- bound: one hit per component <= Roads.MAX_NODES
        local near = goals[id]
        if near and hit.off <= within then
            roads[#roads + 1] = { id = id, hit = hit, edge = near.edge, offset = hit.off + near.off }
        end
    end
    table.sort(roads, function(a, b)
        if a.offset ~= b.offset then return a.offset < b.offset end
        return a.id < b.id
    end)
    return roads
end

--- Compare both ends of this component's nearest station edge. Keep the from end on a tie.
local function bestEnd(world, place, from, vehicle, road, options)
    local hit, edge = road.hit, world.graph.edges[road.edge]
    local first, a, firstPlan = candidate(world, place, from, vehicle, hit, edge.from, options)
    local second, b, secondPlan = candidate(world, place, from, vehicle, hit, edge.to, options)
    if second and (not first or b < a) then
        return second, b, secondPlan, false
    end
    return first, a, firstPlan, true
end

--- Two Guidance.start calls per shortlisted component. Only the winning plan survives.
local function chooseGoal(world, place, from, vehicle, options, retarget)
    local goals = Guidance.byComponent(world.graph, world.index, place, REACH)
    local starts = Guidance.byComponent(world.graph, world.index, from, retarget and REACH or options)
    if not goals or not starts then
        return nil, NO_ROAD
    end
    local roads = commonRoads(starts, goals, options.within)
    local best, total, plan, fromEnd, component
    for i = 1, math.min(#roads, MAX_COMPONENTS) do -- bound: eight shared components
        local road = roads[i]
        local goal, cost, guidance, first = bestEnd(world, place, from, vehicle, road, options)
        if goal then
            local distance = road.hit.off + cost
            local winsTie = distance == total
                and ((first and not fromEnd) or (first == fromEnd and road.id < component))
            if finite(distance) and (not best or distance < total or winsTie) then
                best, total, plan, fromEnd, component = goal, distance, guidance, first, road.id
            end
        end
    end
    if best then return best, nil, plan, starts[component], total end
    return nil, NO_ROUTE
end

--- Return the chosen node and the straight metres from that node to the station.
function JobDrive.goal(world, place, from, vehicle)
    if not plain(world) or not position(place) or not position(from) or not vehicleFitsSpec(vehicle) then
        return nil, NO_ROAD
    end
    local goal, reason = chooseGoal(world, place, from, vehicle, { within = REACH })
    return goal, reason
end

local function validSeen(seen)
    return plain(seen) and position(seen.position) and amount(seen.carried)
        and amount(seen.capacity) and amount(seen.delivered)
        and (seen.heading == nil or (plain(seen.heading) and type(seen.heading.east) == "number"
            and type(seen.heading.north) == "number"))
end

local function copySeen(seen)
    local heading = seen.heading
    if heading and (Units.distance(ORIGIN, heading) or 0) > 0 then
        heading = { east = heading.east + 0.0, north = heading.north + 0.0 }
    else
        heading = nil
    end
    return {
        position = { east = seen.position.east + 0.0, north = seen.position.north + 0.0 },
        heading = heading,
        carried = seen.carried + 0.0,
        capacity = seen.capacity + 0.0,
        delivered = seen.delivered + 0.0,
    }
end

--- Latch a destination trip until empty. Stay at a reached station through the 40-60 m gap.
local function nextPhase(drive, seen, source, destination)
    local need = drive.job.quantity - seen.delivered
    if drive.stopped then
        return "stopped", drive.target
    end
    if need <= TOLERANCE then
        return "done", drive.destination
    end
    if seen.carried > TOLERANCE and (not drive.target or drive.target == drive.destination
        or need - seen.carried <= TOLERANCE or seen.capacity <= TOLERANCE or source > LEAVE) then
        local near = destination <= NEAR or (drive.phase == "unloading" and destination <= LEAVE)
        return near and "unloading" or "to_destination", drive.destination
    end
    local near = source <= NEAR or (drive.phase == "loading" and source <= LEAVE)
    return near and "loading" or "to_source", drive.source
end

--- Keep just the entry point and the distance from there to the station until the next retry.
local function planEntry(drive, target, seen, options, retarget)
    options.within = REACH
    local wide, _, _, hit, total = chooseGoal(drive.world, target, seen.position, drive.vehicle, options, retarget)
    if not wide then return false end
    -- Skip the detour when the two off-road stretches alone cover the direct trip.
    local direct = Units.distance(seen.position, target)
    if direct and direct > hit.off + wide.off then
        drive.entry = { east = hit.east, north = hit.north, remaining = total - hit.off }
    end
    return true
end

--- A leg change ignores heading. Only a plan within the live snap limit can start guidance.
-- Keep refused same-graph retargets only for another attempt. Replans always use the latest world.
local function planLeg(drive, target, seen, replan)
    drive.turnAround = false
    drive.entry = nil
    local retarget = not replan and (drive.guidance ~= nil or drive.hadLeg == true)
    local options = { within = Guidance.DEFAULT_WITHIN }
    if not retarget then options.heading = seen.heading end
    local goal, reason, guidance = chooseGoal(drive.world, target, seen.position, drive.vehicle, options, retarget)
    if goal and retarget and drive.guidance and drive.guidance.graph == drive.world.graph then
        guidance = Guidance.retarget(drive.guidance, seen.position, goal.node)
    end
    if guidance then
        if drive.leg and target == drive.target then
            if drive.leg.hadPlan then drive.leg.replans = drive.leg.replans + 1 end
            drive.leg.hadPlan = true
        end
        drive.guidance, drive.off, drive.retry, drive.routeIndex = guidance, goal.off, nil, 1
        drive.hadLeg = true
    else
        local wide = not goal and planEntry(drive, target, seen, options, retarget)
        if wide or replan or (drive.guidance and drive.guidance.graph ~= drive.world.graph) then
            drive.guidance, drive.routeIndex = nil, nil
        end
        drive.retry = RETRY
        drive.fallback = (wide or reason == NO_ROAD) and "direct" or "no_route"
    end
end

--- Track the retained route, then choose both roads on the latest graph when replanning is due.
local function stepGuidance(drive, seen, seconds)
    local road = Guidance.track(drive.guidance, seen.position, seen.heading, seconds, drive.world)
    if road and road.status == "replan" then
        planLeg(drive, drive.target, seen, true)
        if drive.retry then return { status = drive.fallback } end
        road = Guidance.track(drive.guidance, seen.position, seen.heading, 0.0, drive.world)
    end
    if road and road.status == "driving" then
        drive.routeIndex = road.routeIndex or 1
    end
    return road
end

--- Start or retry a plan only when due. Arrival at a station overrides the road endpoint.
local function roadStep(drive, target, phase, seen, seconds, previousSeen)
    local rebased = drive.rebased
    drive.rebased = nil
    if phase == "done" or phase == "stopped" then
        drive.entry = nil
        return { status = phase == "stopped" and "stopped" or "direct" }
    end
    local needPlan = not drive.guidance and not drive.retry and phase ~= "loading" and phase ~= "unloading"
    local moved = rebased and drive.retry and previousSeen
        and (seen.position.east ~= previousSeen.position.east or seen.position.north ~= previousSeen.position.north)
    if target ~= drive.target or drive.phase == "done" or needPlan then
        planLeg(drive, target, seen, needPlan and target == drive.target and drive.leg ~= nil)
    elseif moved then
        planLeg(drive, drive.target, seen, true)
    elseif drive.retry and not rebased and seconds >= drive.retry - CLOCK_EPSILON then
        planLeg(drive, target, seen)
    elseif drive.retry and not rebased then
        drive.retry = drive.retry - seconds
    end
    if phase == "loading" or phase == "unloading" then
        drive.entry = nil
        return { status = "direct" }
    end
    if drive.retry then
        return { status = drive.fallback }
    end
    local road = stepGuidance(drive, seen, seconds)
    if not road then
        return nil, NO_POSITION
    end
    if road.status == "arrived" or road.status == "no_road" then
        return { status = "direct" }
    end
    return road
end

local function bearing(from, to)
    local east = (to.east + 0.0) - from.east
    local north = (to.north + 0.0) - from.north
    return math.deg(atan2(east, north)) % 360.0
end

local function legLine(leg, name)
    local plan = leg.planned and string.format("planned %.0f m", leg.planned) or "no road route"
    local line = string.format("leg to %s: %s, driven %.0f m", name, plan, leg.driven)
    if leg.replans > 0 then
        line = line .. string.format(", replanned %d %s", leg.replans, leg.replans == 1 and "time" or "times")
    end
    return leg.incomplete and line .. ", incomplete" or line
end

--- Include the step into the arrival radius even if the load changes on that observation.
local function measure(drive, seen, target, phase, metres, source, destination)
    local leg, line = drive.leg
    if leg then
        local step = Units.distance(drive.seen.position, seen.position)
        if step and step <= MAX_STEP then
            leg.driven = leg.driven + step
        else
            leg.incomplete = true
        end
        local remaining = drive.target == drive.source and source or destination
        if remaining <= NEAR and not drive.stopped then
            line = legLine(leg, drive.target.name)
        end
        if target ~= drive.target or phase ~= drive.phase then drive.leg = nil end
    end
    if not drive.leg and (phase == "to_source" or phase == "to_destination") then
        local planned = (not drive.retry or drive.entry) and metres or nil
        drive.leg = { planned = planned, driven = 0, replans = 0, hadPlan = drive.guidance ~= nil and not drive.retry }
    end
    return line
end

--- Compare against the last planned size. Adding the threshold avoids subtraction error at exactly 5 cm.
local function changed(a, b)
    return a ~= b and math.max(a, b) >= math.min(a, b) + SIZE_CHANGE
end

--- Drop the old guidance (including its vehicle copy) before the next update or road rebase.
function JobDrive.resize(drive, vehicle)
    if not plain(drive) or drive[DRIVE] ~= true or not vehicleFitsSpec(vehicle) then
        return nil, NO_ROUTE
    end
    if changed(vehicle.width, drive.vehicle.width) or changed(vehicle.height, drive.vehicle.height) then
        drive.vehicle.width, drive.vehicle.height = vehicle.width + 0.0, vehicle.height + 0.0
        drive.guidance, drive.retry, drive.routeIndex, drive.entry, drive.rebased = nil, nil, nil, nil, nil
    end
    return true
end

--- Use the snap's cosine. Enter above 120 degrees and hold through 90 on the same road plan.
local function turnAround(drive, road)
    if road.status ~= "driving" or not road.cosAngle or road.remaining <= 30 then return false end
    return road.cosAngle < -0.5 or (drive.turnAround == true and road.cosAngle <= 0)
end

--- Advance one frame. Guidance starts ahead at the projection on the road, then the next point.
function JobDrive.update(drive, seen, seconds)
    if not plain(drive) or drive[DRIVE] ~= true or not validSeen(seen) or not amount(seconds) then
        return nil, NO_POSITION
    end
    seen = copySeen(seen)
    local source = Units.distance(seen.position, drive.source)
    local destination = Units.distance(seen.position, drive.destination)
    if not source or not destination then
        return nil, NO_POSITION
    end
    local phase, target = nextPhase(drive, seen, source, destination)
    local previousSeen = drive.seen
    local road, reason = roadStep(drive, target, phase, seen, seconds + 0.0, previousSeen)
    if not road then
        return nil, reason
    end
    local ahead = road.ahead or {}
    local metres = target == drive.source and source or destination
    if road.remaining then
        metres = road.remaining + drive.off
    elseif drive.entry then
        local approach = Units.distance(seen.position, drive.entry)
        if not approach or not finite(approach + drive.entry.remaining) then return nil, NO_POSITION end
        metres = approach + drive.entry.remaining
    end
    local arrival = measure(drive, seen, target, phase, metres, source, destination)
    drive.seen = seen
    drive.turnAround = turnAround(drive, road)
    drive.phase, drive.target = phase, target
    return {
        phase = phase, place = target.name, status = road.status, metres = metres + 0.0,
        turn = road.next, turnAround = drive.turnAround, ahead = ahead, legLine = arrival,
        aboard = seen.carried,
        bearing = bearing(seen.position, ahead[2] or ahead[1] or drive.entry or target),
        left = math.max(0.0, drive.job.quantity - seen.delivered - seen.carried),
    }
end

--- Take a snapshot of the job and places. A first observation with cargo starts a delivery leg.
function JobDrive.start(world, job, places, seen, vehicle)
    if not plain(world) or not plain(world.graph) or not plain(world.index) or not vehicleFitsSpec(vehicle) then
        return nil, NO_ROAD
    end
    if not plain(job) or not text(job.id) or not text(job.cargo) or not amount(job.quantity)
        or job.quantity == 0 or not amount(job.delivered) then
        return nil, "bullshift_reason_no_job"
    end
    if not plain(places) then
        return nil, NO_PLACE
    end
    if not validSeen(seen) then
        return nil, NO_POSITION
    end
    -- A valid index reports visited counts even on an empty map. Check it even for a completed job.
    local visited = {}
    Guidance.locate(world.graph, world.index, seen.position, { within = Guidance.DEFAULT_WITHIN, visited = visited })
    if visited.edges == nil then
        return nil, NO_ROAD
    end
    local source, sourceReason = copyStation(places.source, job.cargo)
    if not source then
        return nil, sourceReason
    end
    local destination, destReason = copyStation(places.destination, job.cargo)
    if not destination then
        return nil, destReason
    end
    local drive = {
        [DRIVE] = true, world = { graph = world.graph, index = world.index },
        job = { id = job.id, cargo = job.cargo, quantity = job.quantity + 0.0, delivered = job.delivered + 0.0 },
        vehicle = { width = vehicle.width + 0.0, height = vehicle.height + 0.0 },
        source = source, destination = destination,
    }
    local report, reason = JobDrive.update(drive, seen, 0.0)
    if not report then
        return nil, reason
    end
    return drive
end

--- Check whether the part of `drive.guidance.route` still left to drive holds on its graph.
local function remainingRouteHolds(drive)
    local g = drive.guidance
    if not g then
        return false
    end
    if g.arrived then
        return true
    end
    local route = g.route
    local idx = drive.routeIndex or 1
    if #route.edges == 0 or idx <= 1 then
        return Roads.checkRoute(g.graph, route) == true
    end
    local firstEdge = g.graph.edges[route.edges[idx]]
    if not firstEdge then
        return false
    end
    local passed, tailSum, edges, revisions = 0.0, 0.0, {}, {}
    for i = 1, idx - 1 do -- bound: idx - 1 < #route.edges <= Roads.MAX_EDGES
        local past = g.graph.edges[route.edges[i]]
        passed = passed + (past and past.length or 0.0)
    end
    for i = idx, #route.edges do -- bound: #route.edges <= Roads.MAX_EDGES
        local id = route.edges[i]
        local edge = g.graph.edges[id]
        edges[#edges + 1] = id
        revisions[id] = route.revisions[id]
        tailSum = tailSum + (edge and edge.length or 0.0)
    end
    local tail = {
        mapId = route.mapId, from = firstEdge.from, to = route.to, edges = edges, revisions = revisions,
        length = math.max(tailSum, route.length - passed), width = route.width, height = route.height,
    }
    if not Roads.checkRoute(g.graph, tail) then
        return false
    end
    if not Roads.checkRoute(g.graph, route) then
        g.route, g.routeIndex, drive.routeIndex = tail, 1, 1
    end
    return true
end

--- Switch `drive` to `world`, keeping a still-valid active route until the next leg or off-route replan.
function JobDrive.rebase(drive, world)
    if not plain(drive) or drive[DRIVE] ~= true then
        return nil, NO_ROUTE
    end
    if not plain(world) or not plain(world.graph) or not plain(world.index) then
        return nil, NO_ROAD
    end
    local probe = {}
    Guidance.locate(world.graph, world.index, drive.seen.position,
        { within = Guidance.DEFAULT_WITHIN, visited = probe })
    if not probe.edges then
        return nil, NO_ROAD
    end
    drive.world = { graph = world.graph, index = world.index }
    if drive.stopped then
        return true
    end
    if drive.phase == "done" or drive.phase == "loading" or drive.phase == "unloading" then
        -- Departure is a leg change even if the previous network had no road at this station.
        if drive.phase ~= "done" then drive.hadLeg = true end
        drive.guidance, drive.retry, drive.routeIndex, drive.rebased = nil, nil, nil, nil
        return true
    end
    if remainingRouteHolds(drive) then
        drive.rebased = nil
        return true
    end
    planLeg(drive, drive.target, drive.seen, true)
    drive.rebased = true
    return true
end

--- A stopped drive cannot resume, even if a retry was pending.
function JobDrive.stop(drive)
    if not plain(drive) or drive[DRIVE] ~= true then
        return nil, NO_ROUTE
    end
    drive.stopped = true
    drive.entry = nil
    return true
end

local PHASE_KEYS = {
    to_source = "bullshift_drive_to_source", loading = "bullshift_drive_loading",
    to_destination = "bullshift_drive_to_destination", unloading = "bullshift_drive_unloading", done = "bullshift_drive_done",
}
local TURN_KEYS = {
    left = "bullshift_drive_turn_left", right = "bullshift_drive_turn_right", u_turn = "bullshift_drive_u_turn",
}

local function distanceText(metres)
    if metres < 1000 then
        return string.format("%.0f m", math.floor(metres / 10.0 + 0.5) * 10.0)
    end
    return string.format("%.1f km", metres / 1000.0)
end

local function display(report, translate)
    local function line(key, ...)
        local format = translate(key)
        assert(text(format))
        return string.format(format, ...)
    end
    if report.phase == "stopped" then
        return {}
    end
    local key = PHASE_KEYS[report.phase]
    if report.phase == "done" then
        return { line(key) }
    end
    local delivery = report.phase == "to_destination" or report.phase == "unloading"
    local litres = string.format("%.0f", delivery and report.aboard or report.left)
    local lines = { line(key, report.place, distanceText(report.metres), litres) }
    local turn = report.turn
    if report.status == "driving" and report.turnAround then
        lines[2] = line("bullshift_drive_turn_around")
    elseif turn then
        lines[2] = line(TURN_KEYS[turn.turn], distanceText(turn.distance))
    elseif report.status == "driving" then
        lines[2] = line("bullshift_drive_straight")
    else
        lines[2] = line("bullshift_drive_direct", math.floor(report.bearing + 0.5) % 360)
    end
    if report.status == "no_route" then
        lines[3] = line(NO_ROUTE)
    end
    return lines
end

--- Return up to three translated lines. A missing or malformed translation refuses the whole display.
function JobDrive.lines(report, translate)
    if not plain(report) or type(translate) ~= "function" or not text(report.place) or not text(report.status)
        or not amount(report.metres) or not amount(report.bearing) or not amount(report.left)
        or not amount(report.aboard) or (report.turnAround ~= nil and type(report.turnAround) ~= "boolean")
        or not listOf(report.ahead, Roads.MAX_EDGES * Guidance.MAX_SHAPE_POINTS, position)
        or (report.phase ~= "stopped" and not PHASE_KEYS[report.phase]) then
        return nil, "bullshift_reason_view"
    end
    local turn = report.turn
    if turn ~= nil and (not plain(turn) or not amount(turn.distance) or not position(turn.point)
        or not TURN_KEYS[turn.turn]) then
        return nil, "bullshift_reason_view"
    end
    local ok, lines = pcall(display, report, translate)
    if not ok then
        return nil, "bullshift_reason_translate"
    end
    return lines
end

BullShiftJobDrive = JobDrive
return JobDrive

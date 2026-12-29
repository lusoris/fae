-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Guide a human driver through one claimed job, including repeat trips and road edits (issues 149, 155, 157, 159).
-- Turns depend on the Guidance report. Station names, road edits and the map frame have not been tried in the game yet.
-- The caller supplies map metres and litres. No steering, job writes or game globals.
-- Copy job, station, vehicle and last-seen data. Keep the graph and its index as read-only handles so
-- Guidance can see road closures. `rebase` checks what remains of an active route on its graph, keeping an
-- unaffected route without a jump until the next leg or off-route replan (which uses the newest network) and
-- planning at once on the new network when the remaining route fails or no route was active, leaving phase,
-- cargo readings, job and places unchanged. Without a nearby road, show a direct bearing.
-- Load Units, RoadGraph and Guidance first. source() defines FaeJobDrive, dofile also returns it.

local Units = FaeUnits or error("load lua/fae/Units.lua before lua/fae/JobDrive.lua")
local Roads = FaeRoadGraph or error("load lua/fae/RoadGraph.lua before lua/fae/JobDrive.lua")
local Guidance = FaeGuidance or error("load lua/fae/Guidance.lua before lua/fae/JobDrive.lua")

local JobDrive = {}
local DRIVE = {}
local NEAR, LEAVE, REACH = 40.0, 60.0, 250.0
local RETRY, TOLERANCE = 5.0, 0.5
local CLOCK_EPSILON = 1e-9 -- Accumulated rounding when counting down in frame-sized steps.
local MAX_STATIONS = 5000 -- GameCargo's limit per station list.
local NO_ROAD, NO_ROUTE = "fae_drive_no_road", "fae_drive_no_route"
local NO_POSITION, NO_PLACE = "fae_drive_no_position", "fae_drive_no_place"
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

--- Fold only ASCII letters, independent of the runtime's locale.
local function folded(name)
    local trimmed = name:match("^%s*(.-)%s*$")
    return (trimmed:gsub("[A-Z]", function(letter) return string.char(letter:byte() + 32) end))
end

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
        return nil, "fae_drive_wrong_cargo"
    end
    if not position(item) then
        return nil, NO_POSITION
    end
    local types, count = {}, 0
    for name, takes in pairs(item.cargo) do -- bound: 2 * 5000 GameCargo fill types, then refuse
        count = count + 1
        if count > 10000 or not text(name) or type(takes) ~= "boolean" then
            return nil, "fae_drive_wrong_cargo"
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
        return nil, "fae_drive_place_twice"
    end
    if not exact and not match then
        return nil, found and "fae_drive_wrong_cargo" or NO_PLACE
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

--- Compare both ends of the nearest open edge. On equal total distance keep the from end.
local function chooseGoal(world, place, from, vehicle, options)
    local near = Guidance.locate(world.graph, world.index, place, REACH)
    if not near then
        return nil, NO_ROAD
    end
    local hit = Guidance.locate(world.graph, world.index, from, options)
    local edge = Roads.edge(world.graph, near.edge)
    if not hit or not edge then
        return nil, NO_ROAD
    end
    local first, a, firstPlan = candidate(world, place, from, vehicle, hit, edge.from, options)
    local second, b, secondPlan = candidate(world, place, from, vehicle, hit, edge.to, options)
    if second and (not first or b < a) then
        return second, nil, secondPlan
    end
    if first then
        return first, nil, firstPlan
    end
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
        and (seen.heading == nil or (position(seen.heading) and Units.distance(ORIGIN, seen.heading) ~= nil))
end

local function copySeen(seen)
    local heading = seen.heading and { east = seen.heading.east + 0.0, north = seen.heading.north + 0.0 } or nil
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

--- Plan from `seen` to `drive.target` on `drive.world` with initial snap options.
local function planCurrent(drive, seen)
    local options = { within = Guidance.DEFAULT_WITHIN, heading = seen.heading }
    local goal, reason, guidance = chooseGoal(drive.world, drive.target, seen.position, drive.vehicle, options)
    drive.offWait = 0.0
    if guidance then
        drive.guidance, drive.off, drive.retry, drive.routeIndex = guidance, goal.off, nil, 1
        drive.hadLeg = true
    else
        drive.guidance, drive.routeIndex = nil, nil
        drive.retry = RETRY
        drive.fallback = reason == NO_ROAD and "direct" or "no_route"
    end
end

--- Keep a refused retarget's old guidance only for the next attempt. Never show its old route.
local function planLeg(drive, target, seen)
    local retarget = drive.guidance ~= nil or drive.hadLeg == true
    -- Reuse the winning plan on first snap. Retarget keeps the original Guidance options.
    local options = retarget and { within = REACH }
        or { within = Guidance.DEFAULT_WITHIN, heading = seen.heading }
    local goal, reason, guidance = chooseGoal(drive.world, target, seen.position, drive.vehicle, options)
    if goal and retarget then
        if drive.guidance and drive.guidance.graph == drive.world.graph then
            guidance = Guidance.retarget(drive.guidance, seen.position, goal.node)
        else
            guidance = Guidance.start(drive.world.graph, drive.world.index, seen.position, goal.node, drive.vehicle)
        end
    end
    drive.offWait = 0.0
    if guidance then
        drive.guidance, drive.off, drive.retry, drive.routeIndex = guidance, goal.off, nil, 1
        drive.hadLeg = true
    else
        if drive.guidance and drive.guidance.graph ~= drive.world.graph then
            drive.guidance, drive.routeIndex = nil, nil
            drive.hadLeg = true
        end
        drive.retry = RETRY
        drive.fallback = reason == NO_ROAD and "direct" or "no_route"
    end
end

local function syncRouteIndex(drive, seen)
    local g = drive.guidance
    local edges = g and g.route and g.route.edges
    if not edges or #edges == 0 then
        drive.routeIndex = 1
        return
    end
    local hit = Guidance.locate(g.graph, g.index, seen.position,
        { route = g.route, within = g.options.leave, heading = seen.heading })
    if not hit then
        return
    end
    for i = 1, #edges do -- bound: #edges <= Roads.MAX_EDGES
        if edges[i] == hit.edge then
            drive.routeIndex = i
            return
        end
    end
end

--- Advance active guidance, routing off-route replans onto `drive.world` when riding a retained graph.
local function stepGuidance(drive, seen, seconds)
    if drive.guidance.graph == drive.world.graph then
        local road = Guidance.update(drive.guidance, seen.position, seen.heading, seconds)
        if road and road.status == "driving" then
            syncRouteIndex(drive, seen)
        end
        return road
    end
    local road = Guidance.update(drive.guidance, seen.position, seen.heading, 0.0)
    if not road then
        return nil
    end
    if road.status == "driving" or road.status == "arrived" then
        drive.offWait = 0.0
        if road.status == "driving" then
            syncRouteIndex(drive, seen)
        end
        return road
    end
    local hit = Guidance.locate(drive.world.graph, drive.world.index, seen.position,
        { within = Guidance.DEFAULT_WITHIN, heading = seen.heading })
    if not hit then
        return { status = "no_road" }
    end
    drive.offWait = (drive.offWait or 0.0) + seconds
    if drive.offWait < Guidance.DEFAULT_PATIENCE then
        return { status = "off_route", remaining = road.remaining, ahead = {} }
    end
    planCurrent(drive, seen)
    if drive.retry then
        return { status = drive.fallback }
    end
    local fresh = Guidance.update(drive.guidance, seen.position, seen.heading, 0.0)
    if fresh and fresh.status == "driving" then
        syncRouteIndex(drive, seen)
    end
    return fresh
end

--- Start or retry a plan only when due. Arrival at a station overrides the road endpoint.
local function roadStep(drive, target, phase, seen, seconds, previousSeen)
    local rebased = drive.rebased
    drive.rebased = nil
    if phase == "done" or phase == "stopped" then
        return { status = phase == "stopped" and "stopped" or "direct" }
    end
    local needPlan = not drive.guidance and not drive.retry and phase ~= "loading" and phase ~= "unloading"
    local moved = rebased and drive.retry and previousSeen
        and (seen.position.east ~= previousSeen.position.east or seen.position.north ~= previousSeen.position.north)
    if target ~= drive.target or drive.phase == "done" or needPlan then
        planLeg(drive, target, seen)
    elseif moved then
        planCurrent(drive, seen)
    elseif drive.retry and not rebased and seconds >= drive.retry - CLOCK_EPSILON then
        planLeg(drive, target, seen)
    elseif drive.retry and not rebased then
        drive.retry = drive.retry - seconds
    end
    if phase == "loading" or phase == "unloading" then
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
    if road.status == "no_route" then
        drive.retry, drive.fallback = RETRY, "no_route"
        return { status = drive.fallback }
    end
    return road
end

local function bearing(from, to)
    local east = (to.east + 0.0) - from.east
    local north = (to.north + 0.0) - from.north
    return math.deg(atan2(east, north)) % 360.0
end

--- Advance one frame. Guidance starts ahead at the projection on the road, then the next point.
function JobDrive.update(drive, seen, seconds)
    if not plain(drive) or drive[DRIVE] ~= true or not validSeen(seen) or not amount(seconds) then
        return nil, NO_POSITION
    end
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
    drive.seen = copySeen(seen)
    drive.phase, drive.target = phase, target
    local ahead = road.ahead or {}
    local metres = target == drive.source and source or destination
    if road.remaining then
        metres = road.remaining + drive.off
    end
    return {
        phase = phase, place = target.name, status = road.status, metres = metres + 0.0,
        turn = road.next, ahead = ahead, bearing = bearing(seen.position, ahead[2] or ahead[1] or target),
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
        return nil, "fae_reason_no_job"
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
        g.route, drive.routeIndex = tail, 1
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
        drive.hadLeg = drive.hadLeg or drive.guidance ~= nil
        drive.guidance, drive.retry, drive.routeIndex, drive.offWait, drive.rebased = nil, nil, nil, 0.0, nil
        return true
    end
    if remainingRouteHolds(drive) then
        if drive.guidance.graph ~= drive.world.graph then
            drive.offWait = (drive.offWait or 0.0) + drive.guidance.offSeconds
            drive.guidance.offSeconds = 0.0
        end
        drive.rebased = nil
        return true
    end
    planCurrent(drive, drive.seen)
    drive.rebased = true
    return true
end

--- A stopped drive cannot resume, even if a retry was pending.
function JobDrive.stop(drive)
    if not plain(drive) or drive[DRIVE] ~= true then
        return nil, NO_ROUTE
    end
    drive.stopped = true
    return true
end

local PHASE_KEYS = {
    to_source = "fae_drive_to_source", loading = "fae_drive_loading",
    to_destination = "fae_drive_to_destination", unloading = "fae_drive_unloading", done = "fae_drive_done",
}
local TURN_KEYS = { left = "fae_drive_turn_left", right = "fae_drive_turn_right" }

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
    local remaining = string.format("%.0f", report.left)
    local lines = { line(key, report.place, distanceText(report.metres), remaining) }
    local turn = report.turn
    if turn and turn.turn == "u_turn" then
        lines[2] = "↶ " .. distanceText(turn.distance)
    elseif turn then
        lines[2] = line(TURN_KEYS[turn.turn], distanceText(turn.distance))
    elseif report.status == "driving" then
        lines[2] = line("fae_drive_straight")
    else
        lines[2] = line("fae_drive_direct", math.floor(report.bearing + 0.5) % 360)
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
        or not listOf(report.ahead, Roads.MAX_EDGES * Guidance.MAX_SHAPE_POINTS, position)
        or (report.phase ~= "stopped" and not PHASE_KEYS[report.phase]) then
        return nil, "fae_reason_view"
    end
    local turn = report.turn
    if turn ~= nil and (not plain(turn) or not amount(turn.distance) or not position(turn.point)
        or (turn.turn ~= "u_turn" and not TURN_KEYS[turn.turn])) then
        return nil, "fae_reason_view"
    end
    local ok, lines = pcall(display, report, translate)
    if not ok then
        return nil, "fae_reason_translate"
    end
    return lines
end

FaeJobDrive = JobDrive
return JobDrive

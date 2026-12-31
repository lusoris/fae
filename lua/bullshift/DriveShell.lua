-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Observe one claimant's job and give JobDrive road geometry, station snapshots and live readings.
-- One shell per map. Keep the road index across claims. On a direct handover in either direction,
-- pass the fresh closing reading and elapsed time to Haul for the same job. Failed reads add to the
-- interval. An idle tick, a failed closing read or clearing guidance drops the reading.
-- Check the road spline fingerprint every ten seconds while a trip is held and before planning after an idle
-- period (no spline reads while idle); rebuild on change, close altered old edges, rebase JobDrive, keep the
-- previous network only while a drive still rides it, keep the current network on a failed refresh (logging
-- once per distinct reason), and retry a failed import only once its fingerprint changes; a failure before any
-- fingerprint is read retries at every check. Not tried in the game yet.
-- Sample vehicle and tool clearance, cargo and reachable station stock every half second. Keep the last valid
-- size for the same vehicle on this trip if a read fails. Combined clearance has not been tried in the game yet.
-- Log size warnings, refused routes and JobDrive's arrival distances for the player or helper.
-- Haul records transfers in the ledger and updates the board. The caller supplies engine functions, including the log.
-- A handover flush reports counted cargo aboard only when the fresh sample succeeds. Vehicle ids keep
-- job cargo with its trailer across claims. This tracking has not been tried in the game yet.
-- The typed cargo resolves to an engine name (GameCargo.resolve) at each station scan; stations, readings, the plan
-- and new receipts use that name, the board keeps the typed text. A station refusal names the typed station.
-- Load Units, RoadGraph, RoadImport, Guidance, GameCargo, JobBoard, Receipts, Haul and JobDrive first.

local Units, Graph, Import, Guidance = BullShiftUnits, BullShiftRoadGraph, BullShiftRoadImport, BullShiftGuidance
local Board, Cargo, Drive = BullShiftJobBoard, BullShiftGameCargo, BullShiftJobDrive
local Receipts, Haul = BullShiftReceipts, BullShiftHaul
local DriveShell = {}
local FRAME = assert(Units.frame({
    east = "x", north = "-z", metresPerUnit = 1, source = "FS25 1.26.0.0 run 5, turn lines followed the drive",
}))
local CELL, EPSILON = 50, 1e-9
local DEFAULT_SIZE = { width = 3, height = 4 }

--- Allow for rounding when the elapsed time arrives in small frame increments.
local function due(trip, deadline)
    return trip.now >= deadline - EPSILON
end

local function log(shell, line)
    pcall(shell.engine.log, "BullShift: " .. line)
end

local function warn(shell, key, line)
    if not shell.warned[key] then
        shell.warned[key] = true
        log(shell, line)
    end
end

local function emptyWorld()
    local graph = assert(Graph.new("map"))
    return { graph = graph, index = assert(Guidance.index(graph, {}, CELL)), shapes = {} }
end

--- Run inside one protected road check or import attempt, including the adapter call.
-- Remember the fingerprint of a failed import so the same splines are not read and built again.
local function probeRoads(shell, current)
    local adapter, splines, defaults = shell.engine.splines()
    local fingerprint = assert(Import.fingerprint(adapter, splines))
    if fingerprint == current or fingerprint == shell.failed then
        return false
    end
    shell.failed = fingerprint
    local roads, read = assert(Import.read(adapter, splines, defaults))
    local graph, stats = assert(Import.build("map", roads, { frame = FRAME, direction = "both" }))
    local index = assert(Guidance.index(graph, stats.shapes, CELL))
    local line = string.format("roads %d, nodes %d, edges %d, components %d, skipped %d, gaps %d",
        #roads, stats.nodes, stats.edges, stats.components, #read.skipped + #stats.skipped, #stats.gaps)
    shell.failed = nil
    return { graph = graph, index = index, shapes = stats.shapes, fingerprint = fingerprint }, line
end

local function world(shell)
    shell.roads, shell.idle = shell.now + 10, false
    local ok, result, line = pcall(probeRoads, shell, nil)
    if ok then
        log(shell, line)
        return result
    end
    local why = type(result) == "string" and result or "road import failed"
    warn(shell, "direct:" .. why, "using direct guidance: " .. why)
    return emptyWorld()
end

local function releaseOldWorld(trip)
    if trip.oldWorld and (not trip.drive or not trip.drive.guidance
        or trip.drive.guidance.graph ~= trip.oldWorld.graph) then
        trip.oldWorld = nil
    end
end

local function refreshRoads(shell, trip)
    shell.roads, shell.idle = shell.now + 10, false
    local current = shell.world.fingerprint
    local ok, result, line = pcall(probeRoads, shell, current)
    if not ok then
        local why = type(result) == "string" and result or "road import failed"
        if current ~= nil then
            warn(shell, "keep:" .. why, "road import failed, keeping current roads: " .. why)
        else
            warn(shell, "direct:" .. why, "using direct guidance: " .. why)
        end
        return
    end
    if not result then
        return
    end
    log(shell, line)
    local old = trip.oldWorld or shell.world
    assert(Import.closeChanged(old.graph, old.shapes, result.graph, result.shapes))
    shell.world = result
    -- Rebase after this tick's vehicle sample so a simultaneous attachment uses the new clearance.
    if trip.drive then trip.oldWorld = old end
end

--- Make a shell without reading the map or the player.
function DriveShell.new(engine, options)
    local vehicle = options and options.vehicle or nil
    local ledger = options and options.ledger or assert(Receipts.new("bullshift"))
    -- Remember warning ownership across claims without retaining a discarded game vehicle.
    local last = setmetatable({}, { __mode = "v" })
    return { engine = engine, vehicle = vehicle, last = last, warned = {}, ledger = ledger,
        now = 0, roads = 0, haul = Haul.new(ledger, { log = engine.log }) }
end

--- Return the live ledger shared by all trips on this map.
function DriveShell.ledger(shell)
    return shell.ledger
end

--- Drop only the current claim and its display.
function DriveShell.clear(shell)
    if shell.trip and shell.trip.drive then
        Drive.stop(shell.trip.drive)
    end
    Haul.reset(shell.haul)
    shell.trip = nil
    if shell.world then
        shell.idle = true
    end
end

local function held(job, claimant)
    return job and job.claimant == claimant and (job.state == "claimed" or job.state == "active")
end

--- Copy the current claim, station ids and total capacity for this cargo from the last sample.
-- Return nil without a plan. A still-held trip awaiting ids or a reading also returns its claimant.
function DriveShell.plan(shell)
    local trip = shell and shell.trip
    if not trip or not held(trip.job, trip.claimant) or trip.job.claimEpoch ~= trip.epoch then
        return nil
    end
    local places = trip.places
    if not places or not places.source.id or not places.destination.id or not trip.litres then
        return nil, trip.claimant
    end
    return { job = trip.job.id, claimant = trip.claimant, epoch = trip.epoch,
        source = places.source.id, destination = places.destination.id,
        cargo = trip.cargo, capacity = trip.litres + trip.capacity }
end

local function sameClaim(trip, board, claimant)
    local job = Board.get(board, trip.job.id)
    return job == trip.job and held(job, claimant) and job.claimEpoch == trip.epoch
end

--- Drop attribution for finished and removed jobs when leaving a claim.
local function selectTrip(shell, board, claimant, seconds)
    local trip = shell.trip
    local closing = shell.haul.closing
    local wasIdle = shell.idle
    if trip then
        if sameClaim(trip, board, claimant) then
            return trip
        end
        Haul.prune(shell.haul, board)
        DriveShell.clear(shell)
        shell.idle = wasIdle
    end
    for _, job in ipairs(Board.list(board) or {}) do -- bound: JobBoard.MAX_JOBS
        if held(job, claimant) then
            shell.world = shell.world or world(shell)
            -- Express the last successful sample on the new trip's clock, which starts at zero.
            local lastSample
            if closing and closing.job == job then
                shell.haul.closing = closing
                lastSample = trip.lastSample - trip.now - seconds
            end
            trip = { job = job, epoch = job.claimEpoch, claimant = claimant, carried = 0, capacity = 0,
                now = 0, lastSample = lastSample, sample = 0, refresh = 0, size = shell.vehicle or DEFAULT_SIZE,
                refused = {} }
            shell.trip = trip
            return trip
        end
    end
end

local function mapStations(items)
    for _, item in ipairs(items) do -- bound: GameCargo's 5000 stations per kind
        local point = Units.toMap(FRAME, item)
        if point then
            item.east, item.north = point.east, point.north
        end
    end
end

local function samePlace(a, b)
    return a and b and a.id == b.id and a.name == b.name and a.east == b.east and a.north == b.north
end

--- New receipts carry the engine name, or the typed text when this job's older receipts carry it (a save from before
-- names were resolved): the ledger keeps one cargo name per job.
local function receiptCargo(ledger, job, cargo)
    local first = (Receipts.list(ledger, job.id) or {})[1]
    if first and first.cargo == job.cargo then
        return job.cargo
    end
    return cargo
end

--- Recheck a refusal against cached stations after five seconds. Rescan stations and the cargo name only every ten.
-- A refusal sets trip.station to the typed station it concerns, the source first.
local function resolve(shell, trip)
    local job = trip.job
    if due(trip, trip.refresh) then
        trip.refresh = trip.now + 10
        local ok, game = pcall(shell.engine.cargo)
        game = ok and game or nil
        trip.stations = Cargo.stations(game)
        mapStations(trip.stations.loading)
        mapStations(trip.stations.unloading)
        -- Text that does not resolve stays as typed: it matches only a station listing that exact engine name.
        trip.cargo = Cargo.resolve(game, job.cargo) or job.cargo
        -- Haul reads the live job through this view; only the receipt's cargo name differs.
        trip.receiptJob = setmetatable({ cargo = receiptCargo(shell.ledger, job, trip.cargo) }, { __index = job })
    end
    trip.station = nil
    local source, why = Drive.place(trip.stations.loading, job.source, trip.cargo)
    local destination, reason = Drive.place(trip.stations.unloading, job.destination, trip.cargo)
    local old = trip.places
    if old and samePlace(old.source, source) and samePlace(old.destination, destination) then
        return true
    end
    if trip.drive then
        Drive.stop(trip.drive)
        trip.drive, trip.oldWorld = nil, nil
    end
    trip.places = nil
    if not source or not destination then
        trip.station = why and job.source or job.destination
        return nil, why or reason
    end
    trip.places = { source = source, destination = destination }
    return true
end

local function reachable(game, position, place, kind, cargo)
    local metres = Units.distance(position, place)
    if not metres or metres > 60 then
        return nil
    end
    local station = Cargo.find(game, kind, place.id)
    local index = station and Cargo.fillType(game, cargo)
    return { name = place.name, stock = index and Cargo.stock(station, index) }
end

local function sampleSize(shell, trip, vehicle)
    if shell.vehicle then return end -- Explicit fixed clearance supplied by the caller.
    local same = rawequal(shell.last.vehicle, vehicle)
    if not same then
        shell.last.vehicle, shell.sizeWarned = vehicle, false
    end
    local size, reason = Cargo.vehicleSize(vehicle, FRAME.metresPerUnit)
    if not size then
        local keep = same and trip.hasSize
        if keep and not reason then return end
        if not shell.sizeWarned then
            if keep then
                log(shell, "vehicle size unavailable, keeping the last size")
            else
                log(shell, string.format("vehicle size unavailable, using %g m wide and %g m high",
                    DEFAULT_SIZE.width, DEFAULT_SIZE.height))
            end
            shell.sizeWarned = true
        end
        if keep then return end
    end
    trip.size, trip.hasSize = size or DEFAULT_SIZE, size ~= nil
    if trip.drive then assert(Drive.resize(trip.drive, trip.size)) end
end

--- Pass the fresh per-vehicle readings to Haul before updating the guidance amounts.
local function sample(shell, trip, board, position, scheduled)
    trip.sample = trip.now + 0.5
    local ok, vehicle = pcall(shell.engine.vehicle)
    if ok and vehicle == nil then
        return
    end
    if scheduled and ok then sampleSize(shell, trip, vehicle) end
    local read, game = pcall(shell.engine.cargo)
    local cargo = ok and read and game and Cargo.carried(vehicle, game, trip.cargo)
    if cargo then
        local name = trip.cargo
        local litres = cargo.byCargo[name] or 0
        Haul.observe(shell.haul, board, trip.receiptJob, {
            holds = cargo.holds,
            carrier = cargo.carrier, chain = cargo.chain, litres = litres, ground = cargo.ground,
            source = reachable(game, position, trip.places.source, "loading", name),
            destination = reachable(game, position, trip.places.destination, "unloading", name),
        }, trip.now - (trip.lastSample or trip.now))
        trip.lastSample, trip.litres = trip.now, litres
        trip.carried, trip.capacity = Haul.carried(shell.haul, trip.job, litres), cargo.free[name] or 0
        return true
    else
        warn(shell, "cargo", "cargo read failed, keeping the last reading")
    end
end

local function observe(shell, trip, board)
    local ok, place = pcall(shell.engine.place)
    local position = ok and Units.toMap(FRAME, place)
    if not position then
        warn(shell, "position", "guidance position read failed")
        return nil, "bullshift_drive_no_position"
    end
    if due(trip, trip.sample) then
        sample(shell, trip, board, position, true)
        if trip.job.state == "finished" then
            return nil
        end
    end
    local heading = Units.toMap(FRAME, { x = place.dirX, z = place.dirZ })
    local custody = Board.custody(board, trip.job.id)
    if not custody then
        return nil, "bullshift_reason_no_job"
    end
    return { position = position, heading = heading, carried = trip.carried, capacity = trip.capacity,
        delivered = custody.delivered }
end

local function advance(shell, trip, board, seconds)
    if shell.idle or due(shell, shell.roads) then
        refreshRoads(shell, trip)
    end
    if not trip.places or due(trip, trip.refresh) then
        local resolved, reason = resolve(shell, trip)
        if not resolved then
            return nil, reason
        end
    end
    local seen, reason = observe(shell, trip, board)
    if not seen then
        return nil, reason
    end
    if not trip.drive then
        local job = trip.job
        local guided = { id = job.id, cargo = trip.cargo, quantity = job.quantity, delivered = job.delivered }
        trip.drive, reason = Drive.start(shell.world, guided, trip.places, seen, trip.size)
        if not trip.drive then
            return nil, reason
        end
        seconds = 0
    elseif trip.drive.world.graph ~= shell.world.graph then
        assert(Drive.rebase(trip.drive, shell.world))
    end
    local report, updateReason = Drive.update(trip.drive, seen, seconds)
    releaseOldWorld(trip)
    return report, updateReason
end

--- Update the marker only when the station identity, name or position changes.
local function show(shell, trip, report)
    if report.legLine then log(shell, report.legLine) end
    if report.status == "no_route" then
        local size = trip.drive.vehicle
        local heights = trip.refused[size.width] or {}
        if not heights[size.height] then
            trip.refused[size.width], heights[size.height] = heights, true
            log(shell, string.format("no road route found (vehicle %.1f m wide and %.1f m high)",
                size.width, size.height))
        end
    end
    if trip.phase ~= report.phase then
        trip.phase = report.phase
        log(shell, string.format("guidance %s %s, %.0f m", report.phase, report.place, report.metres))
    end
    local pickup = report.phase == "to_source" or report.phase == "loading"
    local place = pickup and trip.places.source or trip.places.destination
    if not samePlace(place, trip.place) then
        trip.place = place
        trip.target = assert(Units.toGame(FRAME, place))
        trip.target.name = place.name
    end
end

local function delivered(shell, job)
    log(shell, string.format("job %s delivered, %g l", job.id, job.delivered))
    DriveShell.clear(shell)
end

--- Close an in-progress transfer before a save, a board action or a stop of guidance. Take one fresh guarded
-- position and cargo sample first. A failed or missing read closes at the last reading.
-- Only a fresh reading supplies counted litres and full unload coverage.
function DriveShell.flush(shell, board)
    local trip = shell.trip
    if trip and trip.litres and sameClaim(trip, board, trip.claimant) then
        local ok, place = pcall(shell.engine.place)
        local position = ok and Units.toMap(FRAME, place)
        local sampled = position and trip.places and sample(shell, trip, board, position)
        Haul.flush(shell.haul, board, trip.receiptJob)
        if not sampled then shell.haul.closing = nil end
        if trip.job.state == "finished" then
            delivered(shell, trip.job)
        else
            trip.carried = Haul.carried(shell.haul, trip.job, trip.litres)
            if sampled then return trip.carried, Haul.canUnload(shell.haul, trip.job) end
        end
    end
    return nil, false
end

--- Advance by elapsed seconds. Check ownership even during the retry delay.
function DriveShell.tick(shell, board, claimant, seconds)
    local previous = shell.trip
    local trip = selectTrip(shell, board, claimant, seconds)
    if not trip then
        if shell.world then
            shell.idle = true
        end
        return
    end
    if previous == trip then
        trip.now = trip.now + seconds
        shell.now = shell.now + seconds
    elseif previous then
        shell.now = shell.now + seconds
    end
    if trip.retry and not due(trip, trip.retry) then
        return
    end
    trip.report, trip.reason = advance(shell, trip, board, seconds)
    if trip.job.state == "finished" then
        delivered(shell, trip.job)
    elseif trip.report then
        trip.retry = nil
        show(shell, trip, trip.report)
    else
        trip.retry = trip.now + 5
        trip.target, trip.place = nil, nil
    end
end

local function translated(translate, key)
    local ok, line = pcall(translate, key)
    return ok and type(line) == "string" and line or key
end

--- Return up to three guidance lines or a retry reason, followed by any haul notice. A station refusal reads
-- `<typed station>: <reason>`, the name whole as the board shows it.
function DriveShell.lines(shell, translate)
    local trip = shell.trip
    if not trip then
        return {}
    end
    local lines
    if trip.report then
        lines = Drive.lines(trip.report, translate) or {}
    else
        lines = { translated(translate, trip.reason) }
        if trip.station then
            lines[1] = trip.station .. ": " .. lines[1]
        end
    end
    local notice = Haul.notice(shell.haul)
    if notice then
        lines[#lines + 1] = translated(translate, notice)
    end
    return lines
end

--- Return the current marker in game coordinates, or nil while idle or waiting for a retry.
function DriveShell.target(shell)
    return shell.trip and shell.trip.target
end

BullShiftDriveShell = DriveShell
return DriveShell

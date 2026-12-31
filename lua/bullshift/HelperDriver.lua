-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Native helper adapter for Handover. GIANTS script documentation v1.20.0.0.
-- Plans give the vehicle, station ids, cargo name, trips, counted litres aboard and per-vehicle coverage.
-- After LOAD_AND_DELIVER fails validation with counted cargo aboard, try DELIVER once without looping
-- only when engine.canDeliver confirms every discharge unit holds the job crop and at least one exists.
-- Keep the original refusal if that fails. Run 10: with an empty silo the helper delivered the cargo aboard.
-- engine.now() counts seconds. engine.log receives the loading refusal when a delivery starts.
-- Run 5 (FS25 1.26.0.0, 2026-12-30, normal map, single player): with looping off, the helper made
-- one trip, unloaded and stopped. The job was delivered and the vehicle was free. The helper stayed
-- active the frame after startJob, within the two-second allowance. H stopped the helper and reopened
-- the job. Ctrl+K returned the job to the player.
-- source() defines BullShiftHelperDriver and dofile also returns it.

local HelperDriver = {}

--- Protect field lookups as well as calls. Keep text, never stringify a game error object.
local function guarded(failure, call, ...)
    local ok, value, detail, message = pcall(call, ...)
    if ok then return value, detail, message end
    return failure, type(value) == "string" and value or "helper call failed"
end

local function available(engine, vehicle)
    assert(engine.isServer == true, "server required")
    assert(engine.limitReached() == false, "helper limit reached")
    assert(vehicle:getIsAIActive() == false, "vehicle busy")
    assert(vehicle:getCanStartAIVehicle() == true, "vehicle cannot start AI")
end

local function create(types, name, vehicle)
    local index = assert(types:getJobTypeIndexByName(name), "missing job type")
    local job = assert(types:createJob(index), "unknown job type")
    assert(job:getIsAvailableForVehicle(vehicle), "job unavailable for vehicle")
    return job
end

--- Read the chain after loading validation. A missing or failed read keeps the loading refusal.
local function deliver(engine, vehicle, farm, destination, cargo)
    if engine.canDeliver(vehicle, cargo) ~= true then return nil end
    local job = create(engine.types, "DELIVER", vehicle)
    job:applyCurrentState(vehicle, engine.mission, farm, false)
    job.vehicleParameter:setVehicle(vehicle)
    job.unloadingStationParameter:setUnloadingStation(destination)
    if job.loopingParameter then job.loopingParameter:setIsLooping(false) end
    job:setValues()
    if job:validate(farm) == true then return job end
end

--- Validate loading first. Keep its refusal unless the entire load is covered and delivery validates.
local function prepare(engine, plan)
    local vehicle = plan.vehicle
    available(engine, vehicle)
    assert(type(plan.trips) == "number" and plan.trips >= 1 and plan.trips % 1 == 0, "invalid trip count")
    local job = create(engine.types, "LOAD_AND_DELIVER", vehicle)
    local farm = assert(engine.farmId(), "missing farm")
    job:applyCurrentState(vehicle, engine.mission, farm, false)
    local source = assert(engine.station("loading", plan.source), "missing loading station")
    local destination = assert(engine.station("unloading", plan.destination), "missing unloading station")
    local cargo = engine.fillType(plan.cargo)
    assert(type(cargo) == "number" and cargo > 0 and cargo % 1 == 0, "unknown cargo")
    job.vehicleParameter:setVehicle(vehicle)
    job.loadingStationParameter:setLoadingStation(source)
    job.unloadingStationParameter:setUnloadingStation(destination)
    job.fillTypeParameter:setFillTypeIndex(cargo)
    job.loopingParameter:setIsLooping(plan.trips > 1)
    job:setValues()
    local trip = { job = job, farm = farm, vehicle = vehicle, source = plan.source, destination = plan.destination,
        cargo = plan.cargo, trips = plan.trips }
    local valid, message = job:validate(farm)
    if valid ~= true then
        local aboard, delivery = plan.aboard
        if plan.covered == true and type(aboard) == "number" and aboard > 0 and aboard < math.huge then
            delivery = guarded(nil, deliver, engine, vehicle, farm, destination, cargo)
        end
        local reason = type(message) == "string" and message or "invalid helper job"
        if not delivery then return nil, reason, type(message) == "string" and message or nil end
        trip.job, trip.aboard = delivery, aboard
        trip.logLine = "BullShift: native helper delivers the cargo aboard, loading was refused: " .. reason
    end
    return trip
end

local function active(engine, trip)
    local jobs = engine.system.activeJobs
    assert(type(jobs) == "table", "invalid active job list")
    for i = 1, #jobs do -- bound: active job list length at entry
        if rawequal(jobs[i], trip.job) then return true end
    end
    return false
end

local function matches(trip, token)
    return trip and type(token) == "table" and trip.id == token.job
        and trip.claimant == token.claimant and trip.epoch == token.epoch
end

--- Check prepares one validated job. Start consumes that check for the same plan and keeps its token
-- even if startJob raises after publishing. Poll reports gone for other tokens and blocked on read failure.
-- Stop refuses a different token while a trip is held. A successful stop forgets the job immediately.
function HelperDriver.new(engine)
    local driver = { name = "native" }
    local checked, running

    function driver.check(plan)
        if running then return nil, "helper already running" end
        -- Only validation supplies player text. Other diagnostics belong in the log.
        local problem, message
        checked, problem, message = guarded(nil, prepare, engine, plan)
        if not checked then return nil, problem, message end
        return true
    end

    local function start(plan, token)
        local trip = checked
        checked = nil
        assert(trip and trip.vehicle == plan.vehicle and trip.source == plan.source
            and trip.destination == plan.destination and trip.cargo == plan.cargo
            and trip.trips == plan.trips and (not trip.aboard or trip.aboard == plan.aboard), "plan needs a check")
        available(engine, trip.vehicle)
        assert(trip.farm == engine.farmId(), "farm changed")
        trip.id, trip.claimant, trip.epoch = token.job, token.claimant, token.epoch
        assert(trip.id and trip.claimant and trip.epoch, "missing token fields")
        trip.started = engine.now()
        assert(type(trip.started) == "number" and trip.started < math.huge, "invalid start time")
        running = trip
        if engine.system:startJob(trip.job, trip.farm) == false then return nil, "start refused" end
        if trip.logLine then pcall(rawget(engine, "log") or print, trip.logLine) end
        return true
    end

    local function poll(token)
        if not matches(running, token) then return "gone" end
        if active(engine, running) and running.vehicle:getIsAIActive() then
            running.started = nil
            return "driving"
        end
        if running.started then
            local elapsed = engine.now() - running.started
            if elapsed >= 0 and elapsed < 2 then return "driving" end
        end
        return "ended"
    end

    local function stop(token)
        if not running then return true end
        if not matches(running, token) then return false end
        if active(engine, running) then
            engine.system:stopJob(running.job, engine.stopMessage())
        end
        running = nil
        return true
    end

    function driver.start(plan, token) return guarded(nil, start, plan, token) end
    function driver.poll(token) return guarded("blocked", poll, token) end
    function driver.stop(token) return guarded(false, stop, token) end
    return driver
end

BullShiftHelperDriver = HelperDriver
return HelperDriver

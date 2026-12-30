-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Handover adapter for AutoDrive by Stephan and contributors (MIT, 3.0.1.4, commit 8fc6741a4e5c).
-- API names only, no AutoDrive code copied. Check prepares one plan without writing. Start consumes it
-- with a claim token. Poll and stop use that token until cleanup succeeds, including after a partial start.
-- engine supplies isServer, place(kind, stationId) -> x, z and fillType(cargo) -> index.
-- The selection setter adds missing types. Copy the live list, remove other crops and verify the single
-- active selection before starting. On failure or inactivity try to restore the earlier selection.
-- Selection changes and restoration have not been tried in the game yet.
-- Open until a game run: marker distance, loading order at the trigger and whether AutoDrive fills
-- above the remaining job quantity. source() defines FaeAutoDriveDriver and dofile also returns it.

local AutoDriveDriver = {}
local METHODS = {
    "isActive", "getMode", "setMode", "getFirstMarkerId", "getSecondMarkerId", "getFillType", "setFillType",
    "getSelectedFillTypes", "toggleFillTypeSelection",
    "setSelectedFillTypes", "getLoopCounter", "setLoopCounter", "setLoopsDone", "setAutomaticPickupTarget",
    "setAutomaticUnloadTarget", "getStartHelper", "setStartHelper",
}

local function guarded(failure, call, ...)
    local ok, value, reason = pcall(call, ...)
    if ok then return value, reason end
    return failure, type(value) == "string" and value or "AutoDrive call failed"
end

local function available(engine, vehicle, state)
    assert(engine.isServer == true, "server required")
    assert(state:isActive() == false and vehicle:getIsAIActive() == false, "vehicle busy")
end

local function nearest(markers, x, z)
    assert(type(x) == "number" and type(z) == "number", "missing station position")
    local best, distance = nil, 40 * 40
    for id, marker in pairs(markers) do -- bound: destinations returned by AutoDrive, including sparse ids
        local dx, dz = marker.x - x, marker.z - z
        local squared = dx * dx + dz * dz
        if squared < distance or (squared == distance and (not best or id < best)) then
            best, distance = id, squared
        end
    end
    return best
end

--- Require all state methods before writing any settings.
local function prepare(engine, plan)
    local vehicle = plan.vehicle
    local spec = vehicle.spec_autodrive
    assert(type(spec) == "table", "AutoDrive unavailable")
    assert(type(spec.GetAvailableDestinations) == "function" and type(spec.StartDriving) == "function"
        and type(spec.MODE_PICKUPANDDELIVER) == "number", "incomplete AutoDrive interface")
    assert(type(vehicle.stopAutoDrive) == "function", "missing stopAutoDrive")
    local state = vehicle.ad.stateModule
    for _, name in ipairs(METHODS) do -- bound: seventeen required state methods
        assert(type(state[name]) == "function", "missing " .. name)
    end
    available(engine, vehicle, state)
    assert(type(plan.trips) == "number" and plan.trips >= 1 and plan.trips % 1 == 0, "invalid trip count")
    local fill = engine.fillType(plan.cargo)
    assert(type(fill) == "number" and fill > 0 and fill % 1 == 0, "unknown cargo")
    local markers = spec:GetAvailableDestinations()
    local first = assert(nearest(markers, engine.place("loading", plan.source)), "no loading marker")
    local second = assert(nearest(markers, engine.place("unloading", plan.destination)), "no unloading marker")
    assert(first ~= second, "same marker")
    return { vehicle = vehicle, spec = spec, state = state, mode = spec.MODE_PICKUPANDDELIVER,
        source = plan.source, destination = plan.destination, cargo = plan.cargo, trips = plan.trips,
        first = first, second = second, fill = fill }
end

local function matches(trip, token)
    return trip and type(token) == "table" and trip.id == token.job
        and trip.claimant == token.claimant and trip.epoch == token.epoch
end

local function ordered(trip)
    local state = trip.state
    return state:getMode() == trip.mode and state:getFirstMarkerId() == trip.first
        and state:getSecondMarkerId() == trip.second and state:getFillType() == trip.fill
end

local function restore(state, field, expected, original)
    if original ~= expected and state["get" .. field](state) == expected then
        state["set" .. field](state, original)
    end
end

--- Copy the live array before any setter or toggle can change it.
local function selection(state)
    local ids, copy = state:getSelectedFillTypes(), {}
    for i = 1, #ids do -- bound: selection length at entry
        copy[i] = ids[i]
    end
    return copy
end

--- Remove only unwanted ids. Toggling an absent id would add it.
local function trim(state, wanted)
    for _, id in ipairs(selection(state)) do -- bound: copied selection length
        if not wanted[id] then state:toggleFillTypeSelection(id) end
    end
end

--- The active type alone is insufficient when the player previously selected several crops.
local function exclusive(trip)
    local state = trip.state
    state:setFillType(trip.fill)
    state:setSelectedFillTypes({ trip.fill })
    trim(state, { [trip.fill] = true })
    local ids = state:getSelectedFillTypes()
    return #ids == 1 and ids[1] == trip.fill and state:getFillType() == trip.fill
end

--- Keep later player edits. A failed setup may still have a partially changed selection.
local function restoreFill(trip)
    local state = trip.state
    if trip.requested then
        local ids = state:getSelectedFillTypes()
        if state:getFillType() ~= trip.fill or #ids ~= 1 or ids[1] ~= trip.fill then return end
    end
    local wanted = {}
    for _, id in ipairs(trip.oldSelection) do -- bound: original selection length
        wanted[id] = true
    end
    local first = trip.oldSelection[1]
    if first then state:setFillType(first) end
    state:setSelectedFillTypes(trip.oldSelection)
    state:setFillType(trip.oldFill)
    trim(state, wanted)
end

--- Restore independently on the first observation of inactivity. A later run belongs to the player.
local function ended(trip)
    trip.ended = true
    pcall(restore, trip.state, "Mode", trip.mode, trip.oldMode)
    pcall(restoreFill, trip)
    pcall(restore, trip.state, "LoopCounter", trip.trips, trip.oldLoops)
    pcall(restore, trip.state, "StartHelper", false, trip.oldHelper)
end

local function stop(session, token)
    local trip = session.running
    if not trip then return true end
    if not matches(trip, token) then return false end
    if not trip.ended then
        local state = trip.state
        local active = state:isActive()
        if type(active) ~= "boolean" then return false end
        if active then
            if not trip.requested then return false end
            if state:getStartHelper() then trip.oldHelper = true end
            state:setStartHelper(false)
            trip.vehicle:stopAutoDrive()
            if state:isActive() ~= false then return false end
        end
        ended(trip)
    end
    session.running = nil
    return true
end

--- Verify the crop before publishing the order to AutoDrive.
local function start(session, plan, token)
    local trip = session.checked
    session.checked = nil
    assert(trip and rawequal(trip.vehicle, plan.vehicle) and trip.source == plan.source
        and trip.destination == plan.destination and trip.cargo == plan.cargo
        and trip.trips == plan.trips, "plan needs a check")
    local vehicle, state = trip.vehicle, trip.state
    assert(rawequal(vehicle.spec_autodrive, trip.spec) and rawequal(vehicle.ad.stateModule, state),
        "AutoDrive changed")
    available(session.engine, vehicle, state)
    trip.id, trip.claimant, trip.epoch = token.job, token.claimant, token.epoch
    assert(trip.id and trip.claimant and trip.epoch, "missing token fields")
    trip.oldMode, trip.oldFill = state:getMode(), state:getFillType()
    trip.oldLoops, trip.oldHelper = state:getLoopCounter(), state:getStartHelper()
    trip.oldSelection = selection(state)
    session.running = trip
    state:setStartHelper(false)
    state:setMode(trip.mode)
    state:setAutomaticPickupTarget(false)
    state:setAutomaticUnloadTarget(false)
    local ok, ready = pcall(exclusive, trip)
    if not ok or not ready then
        ended(trip)
        session.running = nil
        return nil, "AutoDrive order refused: fill selection failed"
    end
    state:setLoopCounter(trip.trips)
    state:setLoopsDone(0)
    trip.requested = true
    trip.spec:StartDriving(vehicle, trip.first, trip.second, nil, nil, nil)
    if state:isActive() ~= true or not ordered(trip) then
        stop(session, token)
        return nil, "AutoDrive did not start the requested order"
    end
    return true
end

local function poll(trip, token)
    if not matches(trip, token) then return "gone" end
    if trip.ended then return "ended" end
    local active = trip.state:isActive()
    if active == false then
        ended(trip)
        return "ended"
    end
    if active == true and ordered(trip) then return "driving" end
    return "blocked"
end

function AutoDriveDriver.new(engine)
    local driver = { name = "autodrive" }
    local session = { engine = engine }
    function driver.check(plan)
        if session.running then return nil, "AutoDrive already running" end
        local reason
        session.checked, reason = guarded(nil, prepare, engine, plan)
        if not session.checked then return nil, reason end
        return true
    end
    function driver.start(plan, token) return guarded(nil, start, session, plan, token) end
    function driver.poll(token) return guarded("blocked", poll, session.running, token) end
    function driver.stop(token) return guarded(false, stop, session, token) end
    return driver
end

FaeAutoDriveDriver = AutoDriveDriver
return AutoDriveDriver

-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Follow the guided job across manual and helper claims. Load JobBoard, DriveShell and Handover first.
-- Keep sampling for up to three seconds after the helper ends so a final transfer can settle.
-- Driving text uses fae_auto_driving for native and fae_auto_driving_<name> for other drivers.
-- source() defines FaeAutoShell and dofile also returns it.

local Board, DriveShell, Handover = FaeJobBoard, FaeDriveShell, FaeHandover
local AutoShell = {}
local AUTO, EPSILON = "fae_auto_", 1e-9

local function flush(auto, shell)
    if shell then DriveShell.flush(shell, auto.board) end
end

--- Forward driver calls. Retain the vehicle through failed stops, including cleanup after a failed start.
local function wrap(auto, driver)
    if type(driver) ~= "table" then return nil end
    local start, poll, stop = rawget(driver, "start"), rawget(driver, "poll"), rawget(driver, "stop")
    if type(start) ~= "function" or type(poll) ~= "function" or type(stop) ~= "function" then return nil end
    local check = rawget(driver, "check")
    if type(check) ~= "function" then return nil end
    local entry = { name = rawget(driver, "name") }

    function entry.check(plan)
        auto.refused = true
        local accepted, detail = check(plan)
        auto.refused = accepted ~= true
        if type(detail) == "string" then auto.detail = detail end
        return accepted, detail
    end

    function entry.start(plan, token)
        auto.vehicle, auto.deadline = plan.vehicle, nil
        return start(plan, token)
    end

    function entry.poll(token)
        local ok, state, detail = pcall(poll, token)
        if ok and state == "driving" then return state, detail end
        if ok and state == "ended" then
            auto.deadline = auto.deadline or auto.now + 3
            if auto.now < auto.deadline - EPSILON then return "driving" end
        end
        flush(auto, auto.shell)
        if ok then return state, detail end
        error(state, 0)
    end

    function entry.stop(token)
        local stopped, detail = stop(token)
        if stopped == true then auto.vehicle = nil end
        return stopped, detail
    end
    return entry
end

--- Reopen saved claims and register drivers in offer order. The optional logger also receives check refusals.
function AutoShell.new(board, drivers, options)
    local restored, why = Handover.restore(board)
    if not restored then return nil, why end
    local handover, problem = Handover.new(board, options)
    if not handover then return nil, problem end
    if type(drivers) ~= "table" or #drivers == 0 then return nil, AUTO .. "driver" end
    local auto = { board = board, handover = handover, now = 0, names = {}, log = options and options.log }
    for i = 1, #drivers do -- bound: supplied driver count
        local entry = wrap(auto, drivers[i])
        local registered, reason = Handover.register(handover, entry)
        if not registered then return nil, reason end
        auto.names[i] = entry.name
    end
    return auto
end

--- A flush can finish the job before a handoff or stop. Suppress the resulting refusal on the display.
local function notice(auto, reason, job)
    auto.reason, auto.expires = reason, auto.now + 10
    if job and job.state == "finished" then auto.reason = nil end
    return nil, reason
end

--- Only a successful takeover returns a player epoch. Poll exits already carry a reason.
local function exited(auto, epoch, reason)
    notice(auto, reason or AUTO .. "manual", auto.job)
    auto.job, auto.claimant = nil, nil
    if epoch then return true end
    return nil, reason
end

--- Finished jobs keep their claimant and epoch even though the claim can no longer transfer.
local function held(job, trip)
    return job and job.claimant == trip.claimant and job.claimEpoch == trip.epoch
        and (job.state == "claimed" or job.state == "active")
end

--- Take over a running trip, or offer the player's guided job after closing the last sampled transfer.
function AutoShell.toggle(auto, shell, claimant, vehicle)
    if auto.job then
        flush(auto, shell)
        return exited(auto, Handover.takeOver(auto.handover, claimant))
    end
    if auto.vehicle then return notice(auto, AUTO .. "busy") end
    local trip, pending = DriveShell.plan(shell)
    if not claimant or (trip and trip.claimant or pending) ~= claimant then return notice(auto, AUTO .. "job") end
    if not vehicle then return notice(auto, AUTO .. "vehicle") end
    if not trip or trip.capacity <= 0 then return notice(auto, AUTO .. "check") end
    flush(auto, shell)
    local job = Board.get(auto.board, trip.job)
    if not held(job, trip) then
        return notice(auto, AUTO .. "job", job)
    end
    local plan = { vehicle = vehicle, source = trip.source, destination = trip.destination, cargo = trip.cargo,
        trips = math.max(1, math.ceil((job.quantity - job.delivered) / trip.capacity)) }
    for i, name in ipairs(auto.names) do -- bound: registered driver count
        auto.refused, auto.detail = false, nil
        local token, reason, returned = Handover.begin(auto.handover, job.id, claimant, trip.epoch, name, plan)
        if token then
            auto.job, auto.claimant, auto.name, auto.reason = job, token.claimant, name, nil
            return true
        end
        if i == #auto.names then return notice(auto, reason, job) end
        if auto.refused and auto.log then
            pcall(auto.log, "FAE: " .. name .. " refused: " .. (auto.detail or reason), name, vehicle)
        end
        local retry = auto.refused and returned == nil and auto.handover.state == "idle"
            and Board.get(auto.board, job.id) == job and held(job, trip)
        if not retry then return notice(auto, reason, job) end
    end
end

--- Observe before polling. Always advance stop retries and propagate any guidance error afterwards.
function AutoShell.tick(auto, shell, claimant, seconds)
    auto.now = auto.now + seconds
    local ok, problem = true
    if shell then
        ok, problem = pcall(DriveShell.tick, shell, auto.board, auto.claimant or claimant, seconds)
    end
    auto.shell = shell
    local state, reason = Handover.tick(auto.handover)
    auto.shell = nil
    if auto.job and state ~= "driving" then exited(auto, nil, reason) end
    if not ok then error(problem, 0) end
end

--- Use the helper's vehicle for position and cargo until the driver confirms its stop.
function AutoShell.vehicle(auto)
    return auto.vehicle
end

--- Return the driving key or the latest refusal or exit key for ten seconds of tick time.
function AutoShell.line(auto)
    if auto.job then
        local key = AUTO .. "driving"
        return auto.name == "native" and key or key .. "_" .. auto.name
    end
    if auto.reason and auto.now < auto.expires - EPSILON then return auto.reason end
    return nil
end

FaeAutoShell = AutoShell
return AutoShell

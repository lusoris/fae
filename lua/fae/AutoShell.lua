-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Follow the guided job across manual and helper claims. Load JobBoard, DriveShell and Handover first.
-- Keep sampling for up to three seconds after the helper ends so a final transfer can settle.
-- Added text keys: fae_auto_job, fae_auto_vehicle, fae_auto_driving.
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
    local entry = { name = rawget(driver, "name"), check = rawget(driver, "check") }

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

--- Reopen saved helper claims before registering the driver. Pass the optional logger to Handover.
function AutoShell.new(board, driver, options)
    local restored, why = Handover.restore(board)
    if not restored then return nil, why end
    local handover, problem = Handover.new(board, options)
    if not handover then return nil, problem end
    local auto = { board = board, handover = handover, now = 0 }
    local entry = wrap(auto, driver)
    local registered, reason = Handover.register(handover, entry)
    if not registered then return nil, reason end
    auto.name = entry.name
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
    if not job or job.state == "finished" or job.claimant ~= claimant or job.claimEpoch ~= trip.epoch then
        return notice(auto, AUTO .. "job", job)
    end
    local plan = { vehicle = vehicle, source = trip.source, destination = trip.destination, cargo = trip.cargo,
        trips = math.max(1, math.ceil((job.quantity - job.delivered) / trip.capacity)) }
    local token, reason = Handover.begin(auto.handover, job.id, claimant, job.claimEpoch, auto.name, plan)
    if not token then return notice(auto, reason) end
    auto.job, auto.claimant, auto.reason = job, token.claimant, nil
    return true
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
    if auto.job then return AUTO .. "driving" end
    if auto.reason and auto.now < auto.expires - EPSILON then return auto.reason end
    return nil
end

FaeAutoShell = AutoShell
return AutoShell

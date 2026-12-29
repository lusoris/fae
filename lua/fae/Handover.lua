-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Pass one held job between a player and a named driver (issues 150, 153, 156 and 160).
-- Only the board grants rights. Transfers preserve custody. Haul handles receipts and job completion.
-- Load JobBoard first. source() defines FaeHandover and dofile also returns it.
-- Player keys: fae_auto_board, fae_auto_driver, fae_auto_busy, fae_auto_check, fae_auto_start,
-- fae_auto_idle, fae_auto_stale, fae_auto_manual, fae_auto_returned, fae_auto_ended, fae_auto_blocked,
-- fae_auto_gone, fae_auto_poll. A driver may supply its own fae_auto_<word> refusal or exit key.

local Board = FaeJobBoard
local Handover = {}
local AUTO = "fae_auto_"
local HELPER = "helper:"

local function reason(detail, fallback)
    if type(detail) == "string" and detail:match("^fae_auto_[a-z]+$") then
        return detail
    end
    return AUTO .. fallback
end

--- Start idle, including on a restored board. Protect the optional one-line logger.
function Handover.new(board, options)
    if not Board.list(board) then return nil, AUTO .. "board" end
    return { board = board, drivers = {}, state = "idle", log = options and options.log or print }
end

--- Register a named set of four functions once. Keep the bindings even if the caller edits its table.
function Handover.register(h, driver)
    local name = type(driver) == "table" and rawget(driver, "name")
    if type(name) ~= "string" or name == "" or h.drivers[name] then return nil, AUTO .. "driver" end
    local entry = {}
    for _, method in ipairs({ "check", "start", "poll", "stop" }) do -- bound: four driver functions
        entry[method] = rawget(driver, method)
        if type(entry[method]) ~= "function" then return nil, AUTO .. "driver" end
    end
    h.drivers[name] = entry
    return true
end

local function copy(token)
    return { job = token.job, claimant = token.claimant, epoch = token.epoch }
end

local function held(h)
    local t = h.token
    local job = Board.get(h.board, t.job)
    return job and job.claimant == t.claimant and job.claimEpoch == t.epoch
        and (job.state == "claimed" or job.state == "active")
end

--- A refused handoff (including epoch exhaustion) still revokes the helper's claim.
local function release(h, claimant)
    local t = h.token
    if claimant then
        local epoch = Board.handOff(h.board, t.job, t.claimant, t.epoch, claimant)
        if epoch then return epoch end
    end
    local released = Board.handBack(h.board, t.job, t.claimant, t.epoch)
    if not released or claimant then return nil, AUTO .. "board" end
    return true
end

--- Only a failed start needs rollback after the stop attempt. All other exits revoke rights first.
local function stop(h, why, rollback)
    local ok, stopped = pcall(h.driver.stop, copy(h.token))
    local epoch
    if rollback and held(h) then epoch = release(h, rollback) end
    h.reason = why
    if ok and stopped == true then
        h.driver, h.token, h.state = nil, nil, "idle"
    elseif h.state ~= "stopping" then
        h.state = "stopping"
        pcall(h.log, "FAE: helper stop failed, retrying")
    end
    return epoch
end

--- Check before transferring, then start with a private token copy. Stop if the claim lapsed during start.
-- Return a separate token copy or nil and a reason. A failed start that returns the job to the
-- caller also returns the caller's NEW epoch as the third result.
function Handover.begin(h, jobId, claimant, epoch, driverName, plan)
    if h.state ~= "idle" then return nil, AUTO .. "busy" end
    local driver = h.drivers[driverName]
    if not driver then return nil, AUTO .. "driver" end
    local ok, accepted, detail = pcall(driver.check, plan)
    if not ok or accepted ~= true then return nil, reason(detail, "check") end
    local helper = HELPER .. driverName
    local nextEpoch = Board.handOff(h.board, jobId, claimant, epoch, helper)
    if not nextEpoch then return nil, AUTO .. "board" end
    h.token = { job = jobId, claimant = helper, epoch = nextEpoch }
    h.driver, h.state, h.reason = driver, "driving", nil
    ok, accepted, detail = pcall(driver.start, plan, copy(h.token))
    if not ok or accepted ~= true then
        local why = reason(detail, "start")
        local returned = stop(h, why, claimant)
        return nil, why, returned
    end
    if held(h) then return copy(h.token) end
    stop(h, AUTO .. "stale")
    return nil, h.reason
end

--- Stop stale trips without writing. Otherwise transfer to the player or reopen before stopping.
local function exit(h, claimant, why)
    if h.state ~= "driving" then return nil, AUTO .. (h.state == "idle" and "idle" or "busy") end
    if not held(h) then
        stop(h, AUTO .. "stale")
        return nil, h.reason
    end
    local result, problem = release(h, claimant)
    stop(h, problem or why)
    return result, problem
end

--- Return the player's new epoch. If the player cannot take the claim, reopen it and stop anyway.
function Handover.takeOver(h, claimant)
    return exit(h, claimant or "", AUTO .. "manual")
end

--- Return true once handed back, even if the driver still needs stop retries.
function Handover.giveBack(h)
    return exit(h, nil, AUTO .. "returned")
end

--- Return idle, driving or stopping and the last exit reason. Manual input takes priority over polling.
function Handover.tick(h, seen)
    if h.state == "stopping" then
        stop(h, h.reason)
    elseif h.state == "driving" then
        if not held(h) then
            stop(h, AUTO .. "stale")
        elseif seen and seen.manual == true then
            Handover.takeOver(h, seen.claimant)
        else
            local ok, state, detail = pcall(h.driver.poll, copy(h.token))
            if not ok or state ~= "driving" or not held(h) then
                local known = ok and (state == "ended" or state == "blocked" or state == "gone")
                exit(h, nil, reason(detail, known and state or "poll"))
            end
        end
    end
    return h.state, h.reason
end

--- Release each distinct helper on load. Return the number of jobs reopened, or nil and a board error key.
function Handover.restore(board)
    local jobs = Board.list(board)
    if not jobs then return nil, AUTO .. "board" end
    local count, seen = 0, {}
    for _, job in ipairs(jobs) do -- bound: Board.MAX_JOBS
        local name = job.claimant
        if name and name:sub(1, #HELPER) == HELPER and not seen[name] then
            local released = Board.releaseClaimant(board, name)
            if not released then return nil, AUTO .. "board" end
            seen[name], count = true, count + released
        end
    end
    return count
end

FaeHandover = Handover
return Handover

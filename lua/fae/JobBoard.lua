-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Job board for the fae mod (work package P05, slice 2).
--
-- The board holds up to MAX_JOBS jobs, each under its own id, and keeps them in
-- the order they were added: `list`, `toRecords` and a board rebuilt by
-- `fromRecords` all keep that order, and `removeFinished` keeps the order of the
-- jobs it leaves. The server owns the board, players claim from it, and the
-- savegame stores it as `toRecords` and restores it with `fromRecords`.
--
-- Each job follows lua/fae/JobLifecycle.lua. `claim`, `start`, `finish`,
-- `cancel`, `handBack` and `handOff` look the job up by id and pass the call on,
-- so the lifecycle's rules hold on the board unchanged: one claimant at a time, a
-- claim epoch on every holder call, a release that records why, and a handoff
-- that makes the previous holder's epoch stale first. Two claims on one
-- id in a row give the job to the first; the second is refused and changes
-- nothing (the claim race). `releaseClaimant` hands back every job one claimant
-- still holds, for a player who leaves or a takeover; their old epochs are then
-- stale, so nothing resumes on its own (fresh handback). `recordCustody` and
-- `custody` pass on the same way: only the holder records where the cargo is,
-- and no board call moves or resets it, so a cancelled or handed-back job
-- shows the next claimant the cargo where it was last seen.
--
-- Every function returns a result or `nil` plus a reason; none raises, also
-- when it is handed something that is not a board. A board is a table made by
-- `new` or `fromRecords`; its fields are this module's own. The module touches no
-- game API, UI or vehicle, so it runs under Lua 5.1 and LuaJIT outside the game.
-- Load lua/fae/JobLifecycle.lua first: with the game's `source()` that defines
-- the global this module reads. Loaded with `source()` this module defines the
-- global `FaeJobBoard`; loaded with `dofile` it also returns the table.

local JobLifecycle = FaeJobLifecycle or error("load lua/fae/JobLifecycle.lua before lua/fae/JobBoard.lua")

local JobBoard = {}

--- Most jobs one board holds; `add` and `fromRecords` refuse more.
JobBoard.MAX_JOBS = 256

--- Private key that marks a table as a board made by this module.
local BOARD = {}
local STATES = {
    [JobLifecycle.OPEN] = true,
    [JobLifecycle.CLAIMED] = true,
    [JobLifecycle.ACTIVE] = true,
    [JobLifecycle.FINISHED] = true,
}
--- States in which a claimant still holds the job and can hand it back.
local HELD = { [JobLifecycle.CLAIMED] = true, [JobLifecycle.ACTIVE] = true }

--- Return an empty board.
local function emptyBoard()
    return { [BOARD] = true, order = {}, byId = {} }
end

--- Check that a value is a board this module made; return nil when it is, else a reason.
local function boardProblem(board)
    if type(board) ~= "table" or board[BOARD] ~= true then
        return "board must be a table made by JobBoard.new or JobBoard.fromRecords"
    end
    return nil
end

--- Return a new, empty board.
function JobBoard.new()
    return emptyBoard()
end

--- Add an open job made by JobLifecycle.new from `spec` (id, source, destination, cargo, quantity).
-- Refuses invalid fields, an id already on the board, and a board that holds MAX_JOBS jobs.
-- Returns the job, or nil and the reason.
function JobBoard.add(board, spec)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    local job, invalid = JobLifecycle.new(spec)
    if job == nil then
        return nil, invalid
    end
    if board.byId[job.id] ~= nil then
        return nil, "job " .. job.id .. " is already on the board"
    end
    if #board.order >= JobBoard.MAX_JOBS then
        return nil, "the board is full: it holds " .. JobBoard.MAX_JOBS .. " jobs"
    end
    board.order[#board.order + 1] = job
    board.byId[job.id] = job
    return job
end

--- Return the job with this id, or nil and the reason (no such job, or not a board).
function JobBoard.get(board, id)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    local job = board.byId[id]
    if job == nil then
        return nil, "no job " .. tostring(id) .. " on the board"
    end
    return job
end

--- Return the board's jobs in the order they were added: all of them when `state` is nil, else those in `state`.
-- Returns a new array, or nil and the reason (unknown state, or not a board).
function JobBoard.list(board, state)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    if state ~= nil and not STATES[state] then
        return nil, "job state " .. tostring(state) .. " is unknown"
    end
    local jobs = {}
    for _, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        if state == nil or job.state == state then
            jobs[#jobs + 1] = job
        end
    end
    return jobs
end

--- Claim the job with this id for one claimant.
-- Returns the new claim epoch, or nil and the reason (unknown id, or the lifecycle's refusal).
function JobBoard.claim(board, id, claimant)
    local job, problem = JobBoard.get(board, id)
    if job == nil then
        return nil, problem
    end
    return JobLifecycle.claim(job, claimant)
end

--- Return a board call that looks the job up by id and runs one JobLifecycle call on it with the other arguments.
local function holderCall(name)
    return function(board, id, ...)
        local job, problem = JobBoard.get(board, id)
        if job == nil then
            return nil, problem
        end
        return JobLifecycle[name](job, ...)
    end
end

--- Start driving a claimed job: JobLifecycle.start on the job with this id. Returns true, or nil and the reason.
JobBoard.start = holderCall("start")
--- Finish an active job: JobLifecycle.finish on the job with this id. Returns true, or nil and the reason.
JobBoard.finish = holderCall("finish")
--- Cancel the caller's claim: JobLifecycle.cancel on the job with this id. Returns true, or nil and the reason.
JobBoard.cancel = holderCall("cancel")
--- Hand the job back after a takeover: JobLifecycle.handBack on the job with this id. Returns true, or nil and reason.
JobBoard.handBack = holderCall("handBack")
--- Pass a held job to the next claimant: JobLifecycle.handOff on the job with this id (board, id, claimant, epoch,
-- nextClaimant). Returns the next claimant's claim epoch, or nil and the reason.
JobBoard.handOff = holderCall("handOff")
--- Record the custody the holder observed: JobLifecycle.recordCustody on the job with this id (board, id, claimant,
-- epoch, observation). Returns true, or nil and the reason.
JobBoard.recordCustody = holderCall("recordCustody")
--- Report where the cargo of the job with this id was last seen: JobLifecycle.custody, which needs no claim.
-- Returns the custody table, or nil and the reason.
JobBoard.custody = holderCall("custody")

--- Hand back every claimed or active job `claimant` holds, each with its own current epoch.
-- Jobs of other claimants and finished jobs stay as they are. Returns the number released, or nil and the reason.
function JobBoard.releaseClaimant(board, claimant)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    if type(claimant) ~= "string" or claimant == "" then
        return nil, "claimant must be a non-empty string"
    end
    local released = 0
    for _, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        if HELD[job.state] and job.claimant == claimant then
            local ok, refused = JobLifecycle.handBack(job, claimant, job.claimEpoch)
            if not ok then
                return nil, refused
            end
            released = released + 1
        end
    end
    return released
end

--- Remove every finished job and keep the order of the others. Returns the number removed, or nil and the reason.
function JobBoard.removeFinished(board)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    local kept = {}
    for _, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        if job.state == JobLifecycle.FINISHED then
            board.byId[job.id] = nil
        else
            kept[#kept + 1] = job
        end
    end
    local removed = #board.order - #kept
    board.order = kept
    return removed
end

--- Return the board as an array of JobLifecycle.toRecord copies, in board order, or nil and the reason.
function JobBoard.toRecords(board)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    local records = {}
    for index, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        records[index] = JobLifecycle.toRecord(job)
    end
    return records
end

--- Check that `records` is an array 1..n of at most MAX_JOBS entries; return its length, or nil and the reason.
local function arrayLength(records)
    if type(records) ~= "table" then
        return nil, "records must be a table"
    end
    local count = 0
    for key in pairs(records) do -- bound: stops after MAX_JOBS + 1 keys
        count = count + 1
        if count > JobBoard.MAX_JOBS then
            return nil, "records hold more than " .. JobBoard.MAX_JOBS .. " jobs"
        end
        if type(key) ~= "number" or key < 1 or math.floor(key) ~= key then
            return nil, "records must be an array indexed 1 to n, found key " .. tostring(key)
        end
    end
    for index = 1, count do -- bound: count <= MAX_JOBS
        if records[index] == nil then
            return nil, "records must be an array indexed 1 to n, entry " .. index .. " is missing"
        end
    end
    return count
end

--- Rebuild a board from saved records, in their order.
-- Refuses a non-table, a table that is not an array 1..n, more than MAX_JOBS records, a record
-- JobLifecycle.fromRecord refuses (the reason names its 1-based index) and a repeated id (the reason names the id).
-- Returns the board, or nil and the reason.
function JobBoard.fromRecords(records)
    local count, problem = arrayLength(records)
    if count == nil then
        return nil, problem
    end
    local board = emptyBoard()
    for index = 1, count do -- bound: count <= MAX_JOBS
        local job, invalid = JobLifecycle.fromRecord(records[index])
        if job == nil then
            return nil, "record " .. index .. ": " .. invalid
        end
        if board.byId[job.id] ~= nil then
            return nil, "record " .. index .. " repeats job id " .. job.id
        end
        board.order[index] = job
        board.byId[job.id] = job
    end
    return board
end

FaeJobBoard = JobBoard
return JobBoard

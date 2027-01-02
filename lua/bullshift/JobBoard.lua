-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Job board for the bullshift mod (work package P05, slice 2).
--
-- The board holds up to MAX_JOBS jobs, each under its own id, and keeps them in
-- the order they were added: `list`, `toRecords` and a board rebuilt by
-- `fromRecords` all keep that order, and `removeFinished` keeps the order of the
-- jobs it leaves. The server owns the board, players claim from it, and the
-- savegame stores it as `toRecords` and restores it with `fromRecords`.
--
-- Job ids are unique for the life of a board: the caller never reuses one. The
-- board holds to that itself. `removeFinished` retires the ids it removes, `add`
-- refuses a retired id, and the retired ids are saved and restored with the
-- jobs, so a claim token of a removed job can never act on a later job.
-- A numbered id is "job-<n>", n a decimal from 1 to MAX_NUMBER without a leading
-- zero. A retired numbered id also retires every lower numbered id that is not on
-- the board, so the board keeps only the highest one and numbered ids cost one
-- entry however many jobs are removed. A lower numbered job still on the board
-- stays valid. Ids of other forms are kept one by one.
--
-- Each job follows lua/bullshift/JobLifecycle.lua. `claim`, `start`, `finish`,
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
-- JobLifecycle takes caller quantities, custody amounts and epochs as floats.
-- The board passes these through and counts its own jobs and retired ids separately.
--
-- Every function returns a result or `nil` plus a reason; none raises, also
-- when it is handed something that is not a board, a table with a metatable or
-- a value whose metamethods raise: a refusal shows a caller's id or state only
-- when it is a string and a record key only when it is a number, else its type.
-- A board is a plain table made by `new` or `fromRecords`; its fields are this
-- module's own. The module touches no
-- game API, UI or vehicle, so it runs under Lua 5.1 and LuaJIT outside the game.
-- Load lua/bullshift/JobLifecycle.lua first: with the game's `source()` that defines
-- the global this module reads. Loaded with `source()` this module defines the
-- global `BullShiftJobBoard`; loaded with `dofile` it also returns the table.

local JobLifecycle = BullShiftJobLifecycle or error("load lua/bullshift/JobLifecycle.lua before lua/bullshift/JobBoard.lua")

local JobBoard = {}

--- Most jobs one board holds; `add` and `fromRecords` refuse more.
JobBoard.MAX_JOBS = 256
--- Most retired ids one board keeps; `removeFinished` and `fromRecords` refuse more.
JobBoard.MAX_RETIRED = 4096
--- Largest number of a numbered id (2^53 - 1); a higher "job-<n>" is an id of another form.
JobBoard.MAX_NUMBER = 9007199254740991
local MAX_DIGITS = string.format("%.0f", JobBoard.MAX_NUMBER)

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
    return { [BOARD] = true, order = {}, byId = {}, retired = {}, retiredIds = {} }
end

--- Check for the board marker and the absence of a metatable. Return nil on success, else a reason.
local function boardProblem(board)
    if type(board) ~= "table" or rawget(board, BOARD) ~= true then
        return "board must be a table made by JobBoard.new or JobBoard.fromRecords"
    end
    if getmetatable(board) ~= nil then
        return "board must be a plain table without a metatable"
    end
    return nil
end

--- Return the number of a numbered id, else nil. The limit is compared as text, so no digit is rounded away.
local function numberOf(id)
    local digits = type(id) == "string" and string.match(id, "^job%-([1-9]%d*)$") or nil
    if digits == nil or #digits > #MAX_DIGITS or (#digits == #MAX_DIGITS and digits > MAX_DIGITS) then
        return nil
    end
    return tonumber(digits)
end

--- The number of a numbered id, else nil for any other value: the one rule for what counts as a job number.
JobBoard.numberOf = numberOf

--- Return the numbered id with the highest number among `ids` and that number, or nil and 0.
local function highestNumbered(ids)
    local top, highest = nil, 0
    for _, id in ipairs(ids) do -- bound: MAX_RETIRED + MAX_JOBS ids
        local number = numberOf(id)
        if number ~= nil and number > highest then
            top, highest = id, number
        end
    end
    return top, highest
end

--- Report whether `id` is retired: a numbered id up to the highest retired number, any other id by itself.
local function wasRemoved(board, id)
    local number = numberOf(id)
    if number == nil then
        return board.retired[id] == true
    end
    local _, highest = highestNumbered(board.retiredIds)
    return number <= highest
end

--- Return `ids` without the numbered ids below the highest one, the order otherwise kept.
local function compacted(ids)
    local top = highestNumbered(ids)
    local result = {}
    for _, id in ipairs(ids) do -- bound: MAX_RETIRED + MAX_JOBS ids
        if id == top or numberOf(id) == nil then
            result[#result + 1] = id
        end
    end
    return result
end

--- Return a new, empty board.
function JobBoard.new()
    return emptyBoard()
end

--- Add an open job made by JobLifecycle.new from `spec` (id, source, destination, cargo, quantity).
-- JobLifecycle takes the supplied quantity as a float.
-- Refuses invalid fields, an id already on the board, a retired id (also a numbered id at or below the highest
-- retired number), and a board that holds MAX_JOBS jobs.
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
    if wasRemoved(board, job.id) then
        return nil, "job " .. job.id .. " was removed from this board or is numbered below a removed job, " ..
            "and such an id is never added again"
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
    if type(id) ~= "string" then
        return nil, "job id must be a string, not a " .. type(id)
    end
    local job = board.byId[id]
    if job == nil then
        return nil, "no job " .. id .. " on the board"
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
    if state ~= nil and type(state) ~= "string" then
        return nil, "job state must be a string, not a " .. type(state)
    end
    if state ~= nil and not STATES[state] then
        return nil, "job state " .. state .. " is unknown"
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
-- JobLifecycle takes caller epochs and observed amounts as floats.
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
-- epoch, observation). JobLifecycle takes the epoch and amounts as floats. Returns true, or nil and the reason.
JobBoard.recordCustody = holderCall("recordCustody")
--- Report where the cargo of the job with this id was last seen: JobLifecycle.custody, which needs no claim.
-- Returns the custody table, or nil and the reason.
JobBoard.custody = holderCall("custody")

--- Rehearse the handback of one held job on a copy (JobLifecycle.toRecord); nil when it would pass, else the reason.
local function handBackProblem(job, claimant)
    local copy, problem = JobLifecycle.toRecord(job)
    if copy == nil then
        return problem
    end
    local ok, refused = JobLifecycle.handBack(copy, claimant, copy.claimEpoch)
    if not ok then
        return refused
    end
    return nil
end

--- Hand back every claimed or active job `claimant` holds, each with its own current epoch.
-- Jobs of other claimants and finished jobs stay as they are. Every handback is rehearsed on a copy of its job
-- first, so a refusal leaves every job as it was. Returns the number released, or nil and the reason.
function JobBoard.releaseClaimant(board, claimant)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    if type(claimant) ~= "string" or claimant == "" then
        return nil, "claimant must be a non-empty string"
    end
    local held = {}
    for _, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        if HELD[job.state] and job.claimant == claimant then
            local refused = handBackProblem(job, claimant)
            if refused ~= nil then
                return nil, refused
            end
            held[#held + 1] = job
        end
    end
    for _, job in ipairs(held) do -- bound: MAX_JOBS jobs
        -- rehearsed above on an equal copy, so it passes
        JobLifecycle.handBack(job, claimant, job.claimEpoch)
    end
    return #held
end

--- Remove every finished job, retire its id, and keep the order of the others. Of the retired numbered ids only
-- the highest is kept. Refuses, and changes nothing, when the retired ids kept would then pass MAX_RETIRED.
-- Returns the number removed, or nil and the reason.
function JobBoard.removeFinished(board)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    local retired = {}
    for index, id in ipairs(board.retiredIds) do -- bound: MAX_RETIRED ids
        retired[index] = id
    end
    local kept, byId = {}, {}
    for _, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        if job.state == JobLifecycle.FINISHED then
            retired[#retired + 1] = job.id
        else
            kept[#kept + 1] = job
            byId[job.id] = job
        end
    end
    local removed = #board.order - #kept
    local ids = compacted(retired)
    if #ids > JobBoard.MAX_RETIRED then
        return nil, "removing " .. removed .. " finished jobs would retire more than " .. JobBoard.MAX_RETIRED ..
            " ids"
    end
    local gone = {}
    for _, id in ipairs(ids) do -- bound: MAX_RETIRED ids
        gone[id] = true
    end
    board.order, board.byId = kept, byId
    board.retired, board.retiredIds = gone, ids
    return removed
end

--- Return the board's two saved fields: an array of JobLifecycle.toRecord copies in board order, and a new array of
-- the retired ids in the order they were retired. Returns both, or nil and the reason. A job changed by hand so
-- that JobLifecycle.toRecord refuses it is refused with its place on the board and that reason, so a save never
-- has a hole.
function JobBoard.toRecords(board)
    local problem = boardProblem(board)
    if problem ~= nil then
        return nil, problem
    end
    local records = {}
    for index, job in ipairs(board.order) do -- bound: MAX_JOBS jobs
        local record, refused = JobLifecycle.toRecord(job)
        if record == nil then
            return nil, "job " .. index .. " on the board cannot be saved: " .. refused
        end
        records[index] = record
    end
    local retired = {}
    for index, id in ipairs(board.retiredIds) do -- bound: MAX_RETIRED ids
        retired[index] = id
    end
    return records, retired
end

--- Check that `array` (named `what` in reasons) is a plain array 1..n of at most `limit` entries, each one `unit`.
-- Returns its length, or nil and the reason.
local function arrayLength(array, what, limit, unit)
    if type(array) ~= "table" then
        return nil, what .. " must be a table"
    end
    if getmetatable(array) ~= nil then
        return nil, what .. " must be a plain table without a metatable"
    end
    local count = 0
    for key in pairs(array) do -- bound: stops after limit + 1 keys
        count = count + 1
        if count > limit then
            return nil, what .. " hold more than " .. limit .. " " .. unit
        end
        if type(key) ~= "number" then
            return nil, what .. " must be an array indexed 1 to n, found a key of type " .. type(key)
        end
        if key < 1 or math.floor(key) ~= key then
            return nil, what .. " must be an array indexed 1 to n, found key " .. key
        end
    end
    for index = 1, count do -- bound: count <= limit
        if array[index] == nil then
            return nil, what .. " must be an array indexed 1 to n, entry " .. index .. " is missing"
        end
    end
    return count
end

--- Read the saved retired ids: nil (a board that never retired an id) or an array of distinct non-empty strings.
-- Returns the set and the array of ids, or nil and the reason.
local function retiredIds(retired)
    local set, ids = {}, {}
    if retired == nil then
        return set, ids
    end
    local count, problem = arrayLength(retired, "retired ids", JobBoard.MAX_RETIRED, "ids")
    if count == nil then
        return nil, problem
    end
    for index = 1, count do -- bound: count <= MAX_RETIRED
        local id = retired[index]
        if type(id) ~= "string" or id == "" then
            return nil, "retired id " .. index .. " must be a non-empty string, not a " .. type(id)
        end
        if set[id] then
            return nil, "retired id " .. id .. " repeats"
        end
        set[id] = true
        ids[index] = id
    end
    return set, ids
end

--- Rebuild a board from the two saved fields of toRecords: the records, in their order, and the retired ids.
-- JobLifecycle reads the saved amounts and epochs as floats.
-- Refuses a non-table, a table that is not an array 1..n, more than MAX_JOBS records, a record
-- JobLifecycle.fromRecord refuses (the reason names its 1-based index), a repeated id (the reason names the id),
-- a malformed retired field (nil stands for none; else at most MAX_RETIRED distinct non-empty strings) and a
-- record whose id is retired. Returns the board, or nil and the reason.
function JobBoard.fromRecords(records, retired)
    local count, problem = arrayLength(records, "records", JobBoard.MAX_JOBS, "jobs")
    if count == nil then
        return nil, problem
    end
    local set, ids = retiredIds(retired)
    if set == nil then
        return nil, ids
    end
    local board = emptyBoard()
    board.retired, board.retiredIds = set, ids
    for index = 1, count do -- bound: count <= MAX_JOBS
        local job, invalid = JobLifecycle.fromRecord(records[index])
        if job == nil then
            return nil, "record " .. index .. ": " .. invalid
        end
        if board.byId[job.id] ~= nil then
            return nil, "record " .. index .. " repeats job id " .. job.id
        end
        if set[job.id] then
            return nil, "record " .. index .. ": job " .. job.id .. " was removed from this board"
        end
        board.order[index] = job
        board.byId[job.id] = job
    end
    return board
end

BullShiftJobBoard = JobBoard
return JobBoard

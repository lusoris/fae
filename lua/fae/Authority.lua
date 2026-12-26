-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Write authority for the fae mod (work package P04, issue 145, acceptance cases VS06 and VS08).
--
-- One holder per machine chain at a time, fenced by an epoch
-- (handoff/evidence/recovered-early/20-operation-and-authority-contract.md,
-- "One authority per channel, not merely per vehicle"):
--
--   grant     gives a free chain to one holder until a monotonic deadline and
--             raises the chain's epoch; a chain whose lease still runs is
--             refused, so no chain has two owners at once, and a chain at
--             MAX_EPOCH is refused by grant in this registry and every
--             registry loaded from its saves
--   revoke    ends the holder's authority at once and raises the epoch (or
--             keeps it at MAX_EPOCH once reached, clearing the holder there
--             too), as a local override must before anyone else writes (VS06)
--   accept    takes one command; it must name the chain's holder and current
--             epoch, carry a sequence number above the last accepted one and a
--             deadline not yet reached, so a stale, replayed or conflicting
--             command is refused (VS08)
--   actuate   checks the last accepted command again right before it acts,
--             same sequence, operation and deadline, because "validation at
--             acceptance is insufficient"; another deadline needs a higher
--             sequence through accept
--
-- Deadlines are monotonic stamps of FaeClocks, so a game pause or time
-- acceleration cannot end a lease early or keep it alive. A lease whose segment
-- is not the one of `now` counts as ended, so a caller must pass the current
-- stamp: a kept `now` from another segment, an earlier one too, would free a
-- chain whose lease still runs. The registry keeps copies of the
-- lease and command deadlines, so a caller changing its stamp table afterwards
-- moves neither. A lease expiry or a revoke ends
-- write authority only: it does not release physical occupancy or cancel other
-- actors, which the caller reconciles from observation.
--
-- Saving keeps each chain's epoch and nothing else. Loading restores no holder
-- ("On server restart, no lease is restored from save"). It raises each saved
-- epoch below MAX_EPOCH by one and keeps MAX_EPOCH without a holder, so every
-- list made by `toRecords` loads cleanly and every command from before that
-- save is refused after loading it. A chain at MAX_EPOCH stays refused by
-- `grant` in this registry and in every registry loaded from its saves. Epochs
-- never repeat along one registry and saves taken from its latest state.
-- Loading an older save can give a later epoch out again, two loads of one
-- save give the same epochs, and a chain absent from the loaded list starts at
-- epoch 1. Save-session checking in issue 146 closes that gap across loads. A
-- damaged saved list (a gap, a named key, an invalid or duplicate record) is
-- refused whole: a chain dropped in silence would start again at epoch 1 and
-- let an old command match.
--
-- This slice fences commands on chain, holder, epoch, sequence, operation and
-- deadline. The save session, entity generation and expected world revision
-- fields of the contract belong to observed-world reconciliation (issue 146)
-- and are not checked here. Not known until a P01 game probe: which channels a
-- machine has (drive, implement motion, PTO, discharge and others) and which of
-- them conflict, so a grant covers the full chain, as the contract requires
-- until independent channels are verified.
--
-- Every function returns a result or `nil` plus a reason and never raises, also
-- when a registry, stamp, command, saved list or saved record has a metatable:
-- those are refused before any field is read. A registry is a plain table made
-- by `new` or `fromRecords`; its fields are this module's own. The module
-- touches no game API, so it runs under Lua 5.1 and LuaJIT outside the game.
-- Load lua/fae/Clocks.lua first. Loaded with `source()` it defines the global
-- `FaeAuthority`; loaded with `dofile` it also returns the table.

local Clocks = FaeClocks or error("load lua/fae/Clocks.lua before lua/fae/Authority.lua")

local Authority = {}

--- Largest epoch and sequence number: above 2^53 - 1 a double cannot represent n + 1.
Authority.MAX_EPOCH = 9007199254740991
Authority.MAX_SEQUENCE = 9007199254740991

--- Private key that marks a registry made by Authority.new.
local REGISTRY = {}

local function isText(value)
    return type(value) == "string" and value ~= ""
end

--- Report whether a value is a whole number from 1 to `max`.
local function isCount(value, max)
    return type(value) == "number" and value >= 1 and value <= max and math.floor(value) == value
end

--- Format a checked whole number from 0 to 2^53 - 1 without scientific notation or a ".0" suffix.
local function wholeText(value)
    return string.format("%.0f", value)
end

--- Refuse a table with a metatable, whose field reads could raise or hide entries; nil for a plain table and for any
-- other type, which the caller checks itself. Reads no field of the value.
local function metatableProblem(value, what)
    if type(value) == "table" and getmetatable(value) ~= nil then
        return what .. " must be a plain table without a metatable"
    end
    return nil
end

--- Return the length of a plain table indexed 1 to n without gaps, or nil and the reason: `ipairs` would stop at the
-- first gap and skip every other key without a word. With as many entries present from 1 up as there are keys, no other
-- key is left, so counting is enough.
local function listLength(list, what)
    local count = 0
    for _ in pairs(list) do -- bound: one step per key of the list
        count = count + 1
    end
    for index = 1, count do -- bound: one step per key counted above
        if list[index] == nil then
            return nil, what .. " must be a list indexed 1 to n, entry " .. index .. " is missing"
        end
    end
    return count
end

--- Make an empty registry: no chain is held and every epoch is 0.
function Authority.new()
    return { [REGISTRY] = true, chains = {} }
end

--- Check that a value is a plain monotonic stamp; nil when it is, else the reason.
local function monotonicProblem(stamp, what)
    local protected = metatableProblem(stamp, what)
    if protected ~= nil then
        return protected
    end
    if type(stamp) ~= "table" or stamp.domain ~= Clocks.MONOTONIC then
        return what .. " must be a monotonic stamp, so a game pause or time acceleration cannot move it"
    end
    local _, problem = Clocks.stamp(stamp.domain, stamp.segment, stamp.seconds)
    return problem
end

--- Return a copy of a validated monotonic stamp: a lease or accepted deadline must not follow later changes to the
-- caller's table. Its numbers are kept as floats: Lua 5.4 also has integers, and a large integer never equals the
-- float nearest to it.
local function copyStamp(stamp)
    return { domain = stamp.domain, segment = stamp.segment + 0.0, seconds = stamp.seconds + 0.0 }
end

--- Report whether a stamp names the same instant of the same segment as `kept`, a copy made by copyStamp; false when
-- `kept` is nil.
local function sameStamp(stamp, kept)
    return kept ~= nil and stamp.segment + 0.0 == kept.segment and stamp.seconds + 0.0 == kept.seconds
end

--- Check that a value is a plain registry made by Authority.new; nil when it is, else the reason.
local function registryProblem(registry)
    local protected = metatableProblem(registry, "registry")
    if protected ~= nil then
        return protected
    end
    if type(registry) ~= "table" or registry[REGISTRY] ~= true then
        return "not an authority registry: make one with FaeAuthority.new"
    end
    return nil
end

--- Return the state of `chain` (epoch 0 and no holder when it was never granted), or nil and the reason.
local function lookup(registry, chain)
    local problem = registryProblem(registry)
    if problem ~= nil then
        return nil, problem
    end
    if not isText(chain) then
        return nil, "chain must be a non-empty string"
    end
    return registry.chains[chain] or { epoch = 0 }
end

--- Return `state.epoch + 1` for a grant on `chain`, or nil and the reason when `state.epoch` has reached MAX_EPOCH.
local function nextEpoch(state, chain)
    if state.epoch >= Authority.MAX_EPOCH then
        return nil, "epochs of chain " .. chain .. " are used up; a grant would reuse an old epoch"
    end
    return state.epoch + 1
end

--- Return the holder whose lease still runs at `now`, or nil. A lease that cannot be compared with `now`, such as
-- one from another monotonic segment (earlier or later), counts as ended.
local function activeHolder(state, now)
    if state.holder == nil or Clocks.leaseExpired(state.deadline, now) ~= false then
        return nil
    end
    return state.holder
end

--- Give `chain` to `holder` until `deadline`, raise its epoch by 1 and clear any accepted command (sequence 0). Both
-- `deadline` and `now` must be plain monotonic stamps of one segment with `deadline` after `now`, and the registry
-- stores a float copy of `deadline`. An ended lease (at or past its deadline, or from another segment than `now`) is
-- replaced, so `now` must be the current stamp. A chain at MAX_EPOCH is refused here and in every registry loaded
-- from saves of this registry. Epochs do not repeat along one registry and saves of its latest state. Loading an
-- older save, loading one save twice, or omitting `chain` from a save (so it starts at epoch 1) can issue an epoch
-- again until save-session checks land (issue 146). Returns `{ chain = chain, holder = holder, epoch = epoch }`. On
-- refusal, leaves the registry unchanged and returns nil and the reason: `registry` not a plain table from `new` or
-- `fromRecords`, `chain` or `holder` not a non-empty string, `now` or `deadline` not a plain valid monotonic stamp,
-- stamps from two segments, `deadline` not after `now`, an active lease on `chain` (the same `holder` included;
-- revoke first), or `chain` at MAX_EPOCH.
function Authority.grant(registry, chain, holder, deadline, now)
    local state, problem = lookup(registry, chain)
    if state ~= nil and not isText(holder) then
        problem = "holder must be a non-empty string"
    end
    problem = problem or monotonicProblem(now, "now") or monotonicProblem(deadline, "deadline")
    if problem ~= nil then
        return nil, problem
    end
    local ended, span = Clocks.leaseExpired(deadline, now)
    if ended == nil then
        return nil, span
    end
    if ended then
        return nil, "deadline must lie after now"
    end
    local current = activeHolder(state, now)
    if current ~= nil then
        return nil, "chain " .. chain .. " is held by " .. current .. " until its lease ends; revoke it first"
    end
    local epoch, used = nextEpoch(state, chain)
    if epoch == nil then
        return nil, used
    end
    registry.chains[chain] = { epoch = epoch, holder = holder, deadline = copyStamp(deadline), sequence = 0 }
    return { chain = chain, holder = holder, epoch = epoch }
end

--- End the authority of `chain`'s holder at once: clear any holder, lease deadline, sequence, operation and accepted
-- command, and raise `chain`'s epoch by 1 when below MAX_EPOCH or keep it at MAX_EPOCH once reached, as a local
-- override must before another write (VS06). A free chain is updated too (from 0 to 1 on first touch, and staying at
-- MAX_EPOCH at the bound), so `holder` answers false and `accept` and `actuate` refuse any old token at once while
-- `grant` stays refused at MAX_EPOCH. Returns the resulting epoch (up to MAX_EPOCH), or nil and the reason for a
-- registry not made by `new` or `fromRecords` (or with a metatable) or a `chain` that is not a non-empty string.
function Authority.revoke(registry, chain)
    local state, problem = lookup(registry, chain)
    if state == nil then
        return nil, problem
    end
    local epoch = state.epoch < Authority.MAX_EPOCH and state.epoch + 1 or Authority.MAX_EPOCH
    registry.chains[chain] = { epoch = epoch }
    return epoch
end

--- Return the holder of `chain` whose lease runs at the monotonic stamp `now`, false when none does, or nil and the
-- reason.
function Authority.holder(registry, chain, now)
    local state, problem = lookup(registry, chain)
    problem = problem or monotonicProblem(now, "now")
    if problem ~= nil then
        return nil, problem
    end
    return activeHolder(state, now) or false
end

--- Check a command's fields; nil when they fit, else the reason.
local function commandProblem(command)
    local protected = metatableProblem(command, "command")
    if protected ~= nil then
        return protected
    end
    if type(command) ~= "table" then
        return "command must be a table"
    end
    if not isText(command.holder) then
        return "command holder must be a non-empty string"
    end
    if not isCount(command.epoch, Authority.MAX_EPOCH) then
        return "command epoch must be a whole number from 1"
    end
    if not isCount(command.sequence, Authority.MAX_SEQUENCE) then
        return "command sequence must be a whole number from 1"
    end
    if not isText(command.operation) then
        return "command operation must be a non-empty string"
    end
    return monotonicProblem(command.deadline, "command deadline")
end

--- Fence a command against its chain's grant at `now`; returns the chain state, or nil and the reason.
local function fence(registry, command, now)
    local problem = commandProblem(command) or monotonicProblem(now, "now")
    if problem ~= nil then
        return nil, problem
    end
    local state, missing = lookup(registry, command.chain)
    if state == nil then
        return nil, missing
    end
    if command.epoch ~= state.epoch then
        return nil, "stale epoch " .. wholeText(command.epoch) .. ": chain " .. command.chain ..
            " is at epoch " .. wholeText(state.epoch)
    end
    local holder = activeHolder(state, now)
    if holder == nil then
        return nil, "chain " .. command.chain .. " has no holder whose lease still runs"
    end
    if command.holder ~= holder then
        return nil, command.holder .. " does not hold chain " .. command.chain .. "; " .. holder .. " does"
    end
    if Clocks.leaseExpired(command.deadline, now) ~= false then
        return nil, "command " .. command.operation .. " is past its deadline"
    end
    return state
end

--- Take one command for its chain at the monotonic stamp `now` (VS08). `command` is a plain table naming `chain`,
-- `holder`, `epoch` (1 to MAX_EPOCH), `sequence` (1 to MAX_SEQUENCE), `operation` and a plain monotonic `deadline`.
-- On success, stores `sequence`, `operation` and a float copy of `deadline` for `actuate`, and returns true. On
-- refusal, leaves the registry unchanged and returns nil and the reason: `registry` not a plain table from `new` or
-- `fromRecords`, `now` not a plain valid monotonic stamp, a malformed `command` or `command.deadline`, an unknown
-- `chain` (at epoch 0) or an `epoch` other than `chain`'s current one, no active lease on `chain` at `now`, `holder`
-- not holding `chain`, `command.deadline` not after `now` in `now`'s segment, `sequence` equal to the last accepted
-- one with another `operation` (conflicting payload), or `sequence` at or below the last accepted one.
function Authority.accept(registry, command, now)
    local state, problem = fence(registry, command, now)
    if state == nil then
        return nil, problem
    end
    if command.sequence <= state.sequence then
        if command.sequence == state.sequence and command.operation ~= state.operation then
            return nil, "conflicting payload: sequence " .. wholeText(command.sequence) .. " of chain " ..
                command.chain .. " was accepted for operation " .. state.operation
        end
        return nil, "stale sequence " .. wholeText(command.sequence) .. ": chain " .. command.chain ..
            " accepted sequence " .. wholeText(state.sequence)
    end
    state.sequence = command.sequence
    state.operation = command.operation
    state.accepted = copyStamp(command.deadline)
    return true
end

--- Check a command again right before it acts at `now`. Validates `registry`, `now` and `command`, then checks
-- `chain`, `holder`, `epoch`, active lease and `command.deadline` against `now` just as `accept` does. Unlike
-- `accept`, which requires a higher `sequence`, `actuate` requires `sequence`, `operation` and `command.deadline`
-- (compared as floats) to equal the chain's last accepted command (so a grant with no accepted command refuses too).
-- Another deadline is refused: a replacement deadline needs a higher `sequence` through `accept`. Returns true, or
-- nil and the reason without changing the registry.
function Authority.actuate(registry, command, now)
    local state, problem = fence(registry, command, now)
    if state == nil then
        return nil, problem
    end
    if command.sequence ~= state.sequence or command.operation ~= state.operation then
        return nil, "only the last accepted command of chain " .. command.chain .. " may act"
    end
    if not sameStamp(command.deadline, state.accepted) then
        return nil, "command " .. command.operation .. " carries a deadline other than the accepted one; a new " ..
            "deadline needs a higher sequence through accept"
    end
    return true
end

--- Return the epochs to save, `{ { chain = c, epoch = e }, ... }` sorted ascending by `chain` for every chain granted,
-- revoked or loaded (chains at MAX_EPOCH included; holders, leases, sequences and accepted commands are not saved, and
-- every list returned here is accepted by `fromRecords`), or nil and the reason when `registry` is not a plain
-- registry made by `new` or `fromRecords`.
function Authority.toRecords(registry)
    local problem = registryProblem(registry)
    if problem ~= nil then
        return nil, problem
    end
    local records = {}
    for chain, state in pairs(registry.chains) do -- bound: one entry per chain granted, revoked or loaded
        records[#records + 1] = { chain = chain, epoch = state.epoch }
    end
    table.sort(records, function(a, b)
        return a.chain < b.chain
    end)
    return records
end

--- Check one saved record at `index` against the `chains` loaded so far: it must be a plain table without a metatable,
-- name a non-empty string `chain` not yet in `chains`, and carry a whole-number `epoch` from 1 to MAX_EPOCH
-- (fractions, 0, negatives, NaN, infinities, numbers above MAX_EPOCH and non-numbers are refused). Return nil when it
-- fits, else the reason.
local function recordProblem(record, index, chains)
    local protected = metatableProblem(record, "record " .. index)
    if protected ~= nil then
        return protected
    end
    if type(record) ~= "table" or not isText(record.chain) then
        return "record " .. index .. ": chain must be a non-empty string"
    end
    if chains[record.chain] ~= nil then
        return "record " .. index .. ": chain " .. record.chain .. " is saved twice"
    end
    if not isCount(record.epoch, Authority.MAX_EPOCH) then
        return "record " .. index .. ": epoch must be a whole number from 1"
    end
    return nil
end

--- Make a registry from saved `{ chain, epoch }` records, accepting every list made by `toRecords` (`{}` included).
-- Restores no holder or lease, stores whole-number float epochs as integers on Lua 5.4, raises each `epoch` below
-- MAX_EPOCH by 1, and keeps MAX_EPOCH at MAX_EPOCH without a holder. Every command from before that save is refused
-- after loading it. On a used-up chain (at MAX_EPOCH after load, from MAX_EPOCH - 1 or MAX_EPOCH), `grant` refuses it
-- here and in every registry loaded from later saves, `accept` and `actuate` refuse commands below MAX_EPOCH as stale
-- and commands at MAX_EPOCH for lack of a holder, and later saves and loads keep MAX_EPOCH. Epochs do not repeat
-- along one registry and saves of its latest state. Loading an older save can give a later epoch out again, two loads
-- of one save give the same epochs, and a chain missing from `records` starts at epoch 1. Save-session checks (issue
-- 146) close this across loads. Returns the registry, or nil and the reason (refusing the whole list): `records` or a
-- record with a metatable, `records` not a plain list indexed 1 to n without gaps or extra keys, a record not a table
-- or with `chain` not a non-empty string, a `chain` saved twice, or `epoch` outside whole numbers 1 to MAX_EPOCH.
function Authority.fromRecords(records)
    local protected = metatableProblem(records, "records")
    if protected ~= nil then
        return nil, protected
    end
    if type(records) ~= "table" then
        return nil, "records must be a list"
    end
    local count, damaged = listLength(records, "records")
    if count == nil then
        return nil, damaged
    end
    local registry = Authority.new()
    for index = 1, count do -- bound: one entry per saved chain
        local record = records[index]
        local problem = recordProblem(record, index, registry.chains)
        if problem ~= nil then
            return nil, problem
        end
        -- Keep a float whole number as an integer on Lua 5.4, so exported and granted epochs have no ".0".
        local saved = math.floor(record.epoch)
        local epoch = saved < Authority.MAX_EPOCH and saved + 1 or Authority.MAX_EPOCH
        registry.chains[record.chain] = { epoch = epoch }
    end
    return registry
end

FaeAuthority = Authority
return Authority

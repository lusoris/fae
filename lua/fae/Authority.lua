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
--             refused, so no chain has two owners at once
--   revoke    ends the holder's authority at once and raises the epoch, as a
--             local override must before anyone else writes (VS06)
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
-- Saving keeps each chain's epoch and nothing else. Loading raises every epoch
-- by one and restores no holder ("On server restart, no lease is restored from
-- save"), so a command issued before the save is stale afterwards. A damaged
-- saved list (a gap, a named key) is refused whole: a chain dropped in silence
-- would start again at epoch 1 and let an old command match.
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

--- Return the next epoch of a chain, or nil and the reason when the epochs are used up.
local function nextEpoch(state, chain, what)
    if state.epoch >= Authority.MAX_EPOCH then
        return nil, "epochs of chain " .. chain .. " are used up; " .. what .. " would reuse an old epoch"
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

--- Give `chain` to `holder` until `deadline` and raise its epoch; `deadline` and `now` are monotonic stamps of one
-- segment, the deadline after `now`; the registry keeps a copy of `deadline`. A lease held in another segment than
-- the one of `now` counts as ended and is replaced, so `now` must be the current stamp. Returns the token
-- `{ chain, holder, epoch }`, or nil and the reason: a registry not made by `new`, a chain or holder that is not a
-- non-empty string, `now` or `deadline` not a monotonic stamp, stamps from two segments, a deadline not after `now`,
-- a holder whose lease still runs (revoke it first), or epochs used up.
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
    local epoch, used = nextEpoch(state, chain, "a grant")
    if epoch == nil then
        return nil, used
    end
    registry.chains[chain] = { epoch = epoch, holder = holder, deadline = copyStamp(deadline), sequence = 0 }
    return { chain = chain, holder = holder, epoch = epoch }
end

--- End the authority of `chain`'s holder at once and raise its epoch, as a local override must before another write
-- (VS06). A free chain's epoch rises too: the caller need not ask first, and an override leaves the same trace either
-- way. Returns the new epoch, or nil and the reason.
function Authority.revoke(registry, chain)
    local state, problem = lookup(registry, chain)
    if state == nil then
        return nil, problem
    end
    local epoch, used = nextEpoch(state, chain, "a revoke")
    if epoch == nil then
        return nil, used
    end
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
        return nil, "stale epoch " .. command.epoch .. ": chain " .. command.chain .. " is at epoch " .. state.epoch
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

--- Take one command for its chain at the monotonic stamp `now` (VS08). The command names `chain`, `holder`, `epoch`,
-- `sequence`, `operation` and a monotonic `deadline`, of which the registry keeps a copy for `actuate`. Returns true,
-- or nil and the reason: a malformed command, a stale epoch, a holder other than the chain's, an ended lease, a
-- reached deadline, a sequence at or below the last accepted one, or the last accepted sequence with another
-- operation (a conflicting payload).
function Authority.accept(registry, command, now)
    local state, problem = fence(registry, command, now)
    if state == nil then
        return nil, problem
    end
    if command.sequence <= state.sequence then
        if command.sequence == state.sequence and command.operation ~= state.operation then
            return nil, "conflicting payload: sequence " .. command.sequence .. " of chain " .. command.chain ..
                " was accepted for operation " .. state.operation
        end
        return nil, "stale sequence " .. command.sequence .. ": chain " .. command.chain .. " accepted sequence " ..
            state.sequence
    end
    state.sequence = command.sequence
    state.operation = command.operation
    state.accepted = copyStamp(command.deadline)
    return true
end

--- Check a command again right before it acts at `now`: everything `accept` checks still holds and the command is
-- the chain's last accepted one, with its sequence, operation and deadline. Another deadline is refused: a
-- replacement command takes a higher sequence through `accept`. Returns true, or nil and the reason.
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

--- Return the epochs to save, `{ { chain = c, epoch = e }, ... }` sorted by chain; holders and leases are not saved.
function Authority.toRecords(registry)
    local problem = registryProblem(registry)
    if problem ~= nil then
        return nil, problem
    end
    local records = {}
    for chain, state in pairs(registry.chains) do -- bound: one entry per chain granted or revoked
        records[#records + 1] = { chain = chain, epoch = state.epoch }
    end
    table.sort(records, function(a, b)
        return a.chain < b.chain
    end)
    return records
end

--- Check one saved record against the chains loaded so far; nil when it fits, else the reason.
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
    if record.epoch >= Authority.MAX_EPOCH then
        return "record " .. index .. ": epochs of chain " .. record.chain .. " are used up; loading would reuse " ..
            "an old epoch"
    end
    return nil
end

--- Make a registry from saved epochs: each chain comes back one epoch higher with no holder, so no lease is restored
-- and every command from before the save is stale. Returns the registry, or nil and the reason: a list or record with
-- a metatable, a list not indexed 1 to n (a gap or any other key), a malformed record, a chain saved twice, or epochs
-- used up.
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
        -- A saved float epoch becomes a whole number again, so a reason reads "epoch 5" and not "epoch 5.0".
        registry.chains[record.chain] = { epoch = math.floor(record.epoch) + 1 }
    end
    return registry
end

FaeAuthority = Authority
return Authority

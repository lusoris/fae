-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Clock conventions for the bullshift mod (work package P04, issue 144, acceptance case VS11).
--
-- Three clock domains are kept apart (handoff/controller/ACCEPTANCE.md, VS11;
-- handoff/evidence/recovered-early/35-player-studio-contract.md, "Clock domains"):
--
--   game         simulation time; it stops while the game is paused and runs
--                faster under time acceleration
--   monotonic    host time for lease deadlines; it never stops or speeds up
--   observation  the time an observation of the world was taken
--
-- A stamp is `{ domain = <name>, segment = <n>, seconds = <s> }`. A segment is a
-- stretch in which a clock only moves forward; the caller starts a new one where
-- the clock can jump, such as a game reload or a host restart. No arithmetic
-- crosses domains or segments ("No arithmetic across domains without explicit
-- mapping"), so `elapsed` refuses such a pair instead of guessing.
-- Validated caller numbers are taken as floats, including fields of stamps
-- supplied directly. Large integer times may round to the same instant.
-- Each operation checks its stamps at use and refuses unreadable tables or
-- tables with `__metatable = false`. Only stored stamp fields count.
--
-- From this follows VS11: a lease deadline is a monotonic stamp, so a game
-- pause or time acceleration cannot expire it early or keep it alive, and a
-- lease from an earlier monotonic segment is refused rather than restored (no
-- lease is restored from a save, handoff/evidence/recovered-early/
-- 20-operation-and-authority-contract.md). A recurring effect counts its due runs
-- on the game clock within one segment and returns the stamp of its last due run,
-- so a repeat call with the same time finds nothing due and a reload never
-- replays runs: across segments the count is refused and the caller reconciles
-- the effect from observed state.
--
-- Not known until a P01 game probe: which game functions report game and
-- calendar time, their units (convert with BullShiftUnits.convert once known), how a
-- pause, an acceleration or a reload shows in them, and the host's monotonic
-- source inside the game.
--
-- Every function returns a result or `nil` plus a reason and never raises. The
-- module touches no game API, so it runs under Lua 5.1 and LuaJIT outside the
-- game. Loaded with `source()` it defines the global `BullShiftClocks`; loaded with
-- `dofile` it also returns the table.

local Clocks = {}

Clocks.GAME = "game"
Clocks.MONOTONIC = "monotonic"
Clocks.OBSERVATION = "observation"

local DOMAINS = { game = true, monotonic = true, observation = true }
--- Largest segment number: above 2^53 - 1 a double cannot represent segment + 1.
Clocks.MAX_SEGMENT = 9007199254740991
--- Most runs one `dueRuns` call counts: above 2^53 - 1 a double cannot count them exactly.
Clocks.MAX_DUE_RUNS = 9007199254740991

--- Report whether a value is a finite number.
local function isFinite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

--- Keep plain stamps as-is. Refuse __metatable = false and bypass __index on other stamps.
local function readStamp(value)
    if type(value) ~= "table" then
        return nil
    end
    local mt = getmetatable(value)
    if mt == nil then
        return value
    end
    if mt == false then
        return nil
    end
    return {
        domain = rawget(value, "domain"),
        segment = rawget(value, "segment"),
        seconds = rawget(value, "seconds"),
    }
end

--- Check the fields of a stamp. Return nil when they fit, else the reason.
local function stampProblem(stamp)
    if type(stamp) ~= "table" then
        return "stamp must be a table"
    end
    if not DOMAINS[stamp.domain] then
        if type(stamp.domain) == "table" and getmetatable(stamp.domain) ~= nil then
            return "stamp domain must be game, monotonic or observation"
        end
        return "stamp domain " .. tostring(stamp.domain) .. " is not game, monotonic or observation"
    end
    local segment = stamp.segment
    if not isFinite(segment) or segment < 1 or segment > Clocks.MAX_SEGMENT or math.floor(segment) ~= segment then
        return "stamp segment must be a whole number from 1 to " .. Clocks.MAX_SEGMENT
    end
    if not isFinite(stamp.seconds) or stamp.seconds < 0 then
        return "stamp seconds must be a finite number of at least zero"
    end
    return nil
end

--- Read the segment and seconds of a validated stamp as floats without changing the caller's table.
local function stampNumbers(stamp)
    return stamp.segment * 1.0, stamp.seconds * 1.0
end

--- Make a stamp of one clock domain with segment and seconds stored as floats.
-- Returns the stamp, or nil and the reason the fields are invalid.
function Clocks.stamp(domain, segment, seconds)
    local stamp = { domain = domain, segment = segment, seconds = seconds }
    local problem = stampProblem(stamp)
    if problem ~= nil then
        return nil, problem
    end
    stamp.segment, stamp.seconds = stampNumbers(stamp)
    return stamp
end

--- Return both times and the common segment as floats, or nil and the reason the stamps cannot be compared.
local function span(from, to)
    local problem = stampProblem(from) or stampProblem(to)
    if problem ~= nil then
        return nil, problem
    end
    if from.domain ~= to.domain then
        return nil, "no arithmetic across clock domains: " .. from.domain .. " and " .. to.domain
    end
    local segment, start = stampNumbers(from)
    local other, finish = stampNumbers(to)
    if segment ~= other then
        return nil, "stamps from " .. from.domain .. " segments " .. math.floor(segment) .. " and " ..
            math.floor(other) .. " cannot be compared; the clock may have jumped between them"
    end
    if finish < start then
        return nil, "the later stamp is before the earlier one within one " .. from.domain .. " segment"
    end
    return start, finish, segment
end

--- Return the seconds from `from` to `to`: two stamps of one domain and segment, `to` not before `from`.
-- Compare and subtract stamp values as floats. Returns the seconds, or nil and the reason.
function Clocks.elapsed(from, to)
    local start, finish = span(readStamp(from), readStamp(to))
    if start == nil then
        return nil, finish
    end
    return finish - start
end

--- Report whether a lease deadline has passed at `now`; both must be monotonic stamps of one segment.
-- Compare the stamps' numeric fields as floats.
-- Returns true or false, or nil and the reason: a deadline on another clock, or a deadline from another segment
-- (a lease from before a restart is not restored).
function Clocks.leaseExpired(deadline, now)
    deadline, now = readStamp(deadline), readStamp(now)
    local problem = stampProblem(deadline) or stampProblem(now)
    if problem ~= nil then
        return nil, problem
    end
    if deadline.domain ~= Clocks.MONOTONIC or now.domain ~= Clocks.MONOTONIC then
        return nil, "a lease deadline and its check run on the monotonic clock, so a game pause or time " ..
            "acceleration cannot move them"
    end
    local segment, expiry = stampNumbers(deadline)
    local other, current = stampNumbers(now)
    if segment ~= other then
        return nil, "a lease from monotonic segment " .. math.floor(segment) .. " is not restored in segment " ..
            math.floor(other)
    end
    return current >= expiry
end

--- Clamp rounding past the end of the span so a repeat call cannot see time running back.
-- The float interval keeps the product floating even when math.floor returns an integer count.
local function dueSeconds(start, finish, interval, due)
    return math.min(start + due * interval, finish)
end

--- Count the runs of a recurring effect due at `now` since its last run, both game stamps of one segment.
-- Take the stamp fields and period as floats for comparisons and arithmetic.
-- `period` is the game seconds between runs, finite and above zero. Returns the number of whole periods due and the
-- stamp of the last due run, at most `now` (store it as the new last run, so a repeat call finds nothing due), or
-- nil and the reason: stamps not on the game clock, from two segments (reconcile from observed state after a
-- reload), `now` before the last run, more than MAX_DUE_RUNS runs due (a period too short for the span), or a
-- period shorter than the spacing of doubles near `now` (no stored stamp would leave the repeat call nothing due).
function Clocks.dueRuns(lastRun, now, period)
    if not isFinite(period) or period <= 0 then
        return nil, "period must be a finite number of seconds above zero"
    end
    local interval = period * 1.0
    lastRun, now = readStamp(lastRun), readStamp(now)
    local start, finish, segment = span(lastRun, now)
    if start == nil then
        return nil, finish
    end
    if lastRun.domain ~= Clocks.GAME then
        return nil, "recurring effects count on the game clock, not " .. lastRun.domain
    end
    local due = math.floor((finish - start) / interval)
    local seconds = dueSeconds(start, finish, interval, due)
    if (finish - seconds) / interval >= 1 then
        -- the quotient rounded down below a boundary that `now` reached, as 0.3 / 0.1 does: count that run too,
        -- so the repeat call, which measures from the returned stamp, finds nothing due
        due = due + 1
        seconds = dueSeconds(start, finish, interval, due)
    end
    if due > Clocks.MAX_DUE_RUNS then
        return nil, "more than " .. Clocks.MAX_DUE_RUNS .. " runs of period " .. period .. " are due between game " ..
            "seconds " .. lastRun.seconds .. " and " .. now.seconds .. "; a double cannot count them exactly"
    end
    if (finish - seconds) / interval >= 1 then
        -- near 7e19 adjacent doubles lie 16384 s apart: a shorter period cannot be stored within one period of `now`
        return nil, "period " .. period .. " is shorter than the spacing of game seconds near " .. now.seconds ..
            ", so the last due run cannot be stored within one period"
    end
    return due, { domain = Clocks.GAME, segment = segment, seconds = seconds }
end

BullShiftClocks = Clocks
return Clocks

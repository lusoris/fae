-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Clock conventions for the fae mod (work package P04, issue 144, acceptance case VS11).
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
-- calendar time, their units (convert with FaeUnits.convert once known), how a
-- pause, an acceleration or a reload shows in them, and the host's monotonic
-- source inside the game.
--
-- Every function returns a result or `nil` plus a reason and never raises. The
-- module touches no game API, so it runs under Lua 5.1 and LuaJIT outside the
-- game. Loaded with `source()` it defines the global `FaeClocks`; loaded with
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

--- Check the fields of a stamp; nil when they fit, else the reason.
local function stampProblem(stamp)
    if type(stamp) ~= "table" then
        return "stamp must be a table"
    end
    if not DOMAINS[stamp.domain] then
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

--- Make a stamp of one clock domain. Returns the stamp, or nil and the reason the fields are invalid.
function Clocks.stamp(domain, segment, seconds)
    local stamp = { domain = domain, segment = segment, seconds = seconds }
    local problem = stampProblem(stamp)
    if problem ~= nil then
        return nil, problem
    end
    return stamp
end

--- Check that two stamps are valid and comparable: same domain, same segment, `to` not before `from`.
local function spanProblem(from, to)
    local problem = stampProblem(from) or stampProblem(to)
    if problem ~= nil then
        return problem
    end
    if from.domain ~= to.domain then
        return "no arithmetic across clock domains: " .. from.domain .. " and " .. to.domain
    end
    if from.segment ~= to.segment then
        return "stamps from " .. from.domain .. " segments " .. from.segment .. " and " .. to.segment ..
            " cannot be compared; the clock may have jumped between them"
    end
    if to.seconds < from.seconds then
        return "the later stamp is before the earlier one within one " .. from.domain .. " segment"
    end
    return nil
end

--- Return the seconds from `from` to `to`: two stamps of one domain and segment, `to` not before `from`.
-- Returns the seconds, or nil and the reason.
function Clocks.elapsed(from, to)
    local problem = spanProblem(from, to)
    if problem ~= nil then
        return nil, problem
    end
    return to.seconds - from.seconds
end

--- Report whether a lease deadline has passed at `now`; both must be monotonic stamps of one segment.
-- Returns true or false, or nil and the reason: a deadline on another clock, or a deadline from another segment
-- (a lease from before a restart is not restored).
function Clocks.leaseExpired(deadline, now)
    local problem = stampProblem(deadline) or stampProblem(now)
    if problem ~= nil then
        return nil, problem
    end
    if deadline.domain ~= Clocks.MONOTONIC or now.domain ~= Clocks.MONOTONIC then
        return nil, "a lease deadline and its check run on the monotonic clock, so a game pause or time " ..
            "acceleration cannot move them"
    end
    if deadline.segment ~= now.segment then
        return nil, "a lease from monotonic segment " .. deadline.segment .. " is not restored in segment " ..
            now.segment
    end
    return now.seconds >= deadline.seconds
end

--- Return the game seconds of run `due` after `lastRun`, never past `now`: rounding can put the product a hair after
-- `now`, and a stamp after `now` would make the repeat call refuse time running back. `due + 0.0` keeps the product a
-- float: on Lua 5.4 an integer `due` times an integer `period` would wrap past 2^63.
local function dueSeconds(lastRun, now, period, due)
    return math.min(lastRun.seconds + (due + 0.0) * period, now.seconds)
end

--- Count the runs of a recurring effect due at `now` since its last run, both game stamps of one segment.
-- `period` is the game seconds between runs, finite and above zero. Returns the number of whole periods due and the
-- stamp of the last due run, at most `now` (store it as the new last run, so a repeat call finds nothing due), or
-- nil and the reason: stamps not on the game clock, from two segments (reconcile from observed state after a
-- reload), `now` before the last run, more than MAX_DUE_RUNS runs due (a period too short for the span), or a
-- period shorter than the spacing of doubles near `now` (no stored stamp would leave the repeat call nothing due).
function Clocks.dueRuns(lastRun, now, period)
    if not isFinite(period) or period <= 0 then
        return nil, "period must be a finite number of seconds above zero"
    end
    local problem = spanProblem(lastRun, now)
    if problem ~= nil then
        return nil, problem
    end
    if lastRun.domain ~= Clocks.GAME then
        return nil, "recurring effects count on the game clock, not " .. lastRun.domain
    end
    local due = math.floor((now.seconds - lastRun.seconds) / period)
    local seconds = dueSeconds(lastRun, now, period, due)
    if (now.seconds - seconds) / period >= 1 then
        -- the quotient rounded down below a boundary that `now` reached, as 0.3 / 0.1 does: count that run too,
        -- so the repeat call, which measures from the returned stamp, finds nothing due
        due = due + 1
        seconds = dueSeconds(lastRun, now, period, due)
    end
    if due > Clocks.MAX_DUE_RUNS then
        return nil, "more than " .. Clocks.MAX_DUE_RUNS .. " runs of period " .. period .. " are due between game " ..
            "seconds " .. lastRun.seconds .. " and " .. now.seconds .. "; a double cannot count them exactly"
    end
    if (now.seconds - seconds) / period >= 1 then
        -- near 7e19 adjacent doubles lie 16384 s apart: a shorter period cannot be stored within one period of `now`
        return nil, "period " .. period .. " is shorter than the spacing of game seconds near " .. now.seconds ..
            ", so the last due run cannot be stored within one period"
    end
    return due, { domain = Clocks.GAME, segment = lastRun.segment, seconds = seconds }
end

FaeClocks = Clocks
return Clocks

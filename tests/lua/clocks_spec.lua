-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/Clocks.lua, run outside the game.
-- usage: lua5.1 clocks_spec.lua <path to Clocks.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused
local Clocks = dofile(arg[1])

local function game(seconds, segment)
    return assert(Clocks.stamp(Clocks.GAME, segment or 1, seconds))
end

local function mono(seconds, segment)
    return assert(Clocks.stamp(Clocks.MONOTONIC, segment or 1, seconds))
end

case("Clocks refuses unreadable tables", function()
    local start, finish, deadline, now = game(0), game(2), mono(1), mono(2)
    local hidden = { __metatable = false }
    Spec.expectTableRefusals(Clocks, {
        stamp = { tables = {}, Clocks.GAME, 1, 0 },
        elapsed = { tables = { 1, 2 }, start, finish },
        leaseExpired = { tables = { 1, 2 }, deadline, now },
        dueRuns = { tables = { 1, 2 }, start, finish, 1 },
    }, {
        [start] = setmetatable(game(0), hidden),
        [finish] = setmetatable(game(2), hidden),
        [deadline] = setmetatable(mono(1), hidden),
        [now] = setmetatable(mono(2), hidden),
    })
    local bad = setmetatable({}, { __tostring = function() error("domain") end })
    expectRefused("domain", Clocks.stamp(bad, 1, 0))
    expectRefused("domain", Clocks.elapsed({ domain = bad }, finish))
    expectEqual(Clocks.elapsed(setmetatable(start, {}), finish), 2, "readable stamp")
end)

case("Clocks integer limits match float inputs", function()
    local fields = { { 1, "segment" }, { 1, "seconds" }, { 2, "segment" }, { 2, "seconds" } }
    local start, finish = game(0), game(1.8e19)
    Spec.expectIntegerLimits(Clocks, {
        stamp = { args = { Clocks.GAME, 1, 0 }, numbers = { 2, 3 }, result = "table" },
        elapsed = { args = { start, finish }, numbers = fields },
        leaseExpired = { args = { mono(2 ^ 63), mono(0) }, numbers = fields, result = "boolean" },
        dueRuns = { args = { start, finish, 2000 }, second = "table",
            numbers = { fields[1], fields[2], fields[3], fields[4], 3 } },
    })
    if math.type then
        expectEqual(math.type(game(0).segment), "float", "accepted segment")
    end
end)

case("stamp keeps domain, segment and seconds for each domain", function()
    for _, domain in ipairs({ Clocks.GAME, Clocks.MONOTONIC, Clocks.OBSERVATION }) do -- bound: three domains
        local stamp = assert(Clocks.stamp(domain, 3, 12.5))
        expectEqual(stamp.domain, domain, "domain")
        expectEqual(stamp.segment, 3, "segment")
        expectEqual(stamp.seconds, 12.5, "seconds")
    end
end)

case("stamp refuses an unknown domain, a bad segment and bad seconds", function()
    expectRefused("domain wall is not game, monotonic or observation", Clocks.stamp("wall", 1, 0))
    for _, bad in ipairs({ 0, -1, 1.5, 0 / 0, math.huge, "1", Clocks.MAX_SEGMENT + 2 }) do -- bound: seven values
        expectRefused("segment must be a whole number from 1", Clocks.stamp(Clocks.GAME, bad, 0))
    end
    for _, bad in ipairs({ -0.001, 0 / 0, math.huge, "5" }) do -- bound: four values
        expectRefused("seconds must be a finite number of at least zero", Clocks.stamp(Clocks.GAME, 1, bad))
    end
end)

case("stamp accepts segment 1 and MAX_SEGMENT and zero seconds", function()
    expectEqual(assert(Clocks.stamp(Clocks.GAME, 1, 0)).seconds, 0, "zero seconds")
    expectEqual(assert(Clocks.stamp(Clocks.GAME, Clocks.MAX_SEGMENT, 1)).segment, Clocks.MAX_SEGMENT, "max segment")
end)

case("elapsed counts seconds within one domain and segment", function()
    expectEqual(Clocks.elapsed(game(100), game(160)), 60, "game")
    expectEqual(Clocks.elapsed(mono(5, 2), mono(5, 2)), 0, "same instant")
end)

case("elapsed refuses two domains: no arithmetic across clocks", function()
    expectRefused("no arithmetic across clock domains: game and monotonic", Clocks.elapsed(game(1), mono(2)))
    local seen = assert(Clocks.stamp(Clocks.OBSERVATION, 1, 3))
    expectRefused("no arithmetic across clock domains: observation and game", Clocks.elapsed(seen, game(4)))
end)

case("elapsed refuses stamps from two segments, after a reload or restart", function()
    expectRefused("segments 1 and 2 cannot be compared", Clocks.elapsed(game(500, 1), game(10, 2)))
    expectRefused("segments 2 and 1 cannot be compared", Clocks.elapsed(mono(10, 2), mono(500, 1)))
end)

case("elapsed refuses a later stamp before the earlier one", function()
    expectRefused("the later stamp is before the earlier one", Clocks.elapsed(game(160), game(100)))
end)

case("a lease expires exactly at its monotonic deadline, not before", function()
    local deadline = mono(130)
    expectEqual(Clocks.leaseExpired(deadline, mono(129.999)), false, "before the deadline")
    expectEqual(Clocks.leaseExpired(deadline, mono(130)), true, "at the deadline")
    expectEqual(Clocks.leaseExpired(deadline, mono(500)), true, "after the deadline")
end)

case("a lease deadline or check on the game or observation clock is refused", function()
    local reason = "run on the monotonic clock, so a game pause or time acceleration cannot move them"
    expectRefused(reason, Clocks.leaseExpired(game(130), mono(10)))
    expectRefused(reason, Clocks.leaseExpired(mono(130), game(1000)))
    expectRefused(reason, Clocks.leaseExpired(assert(Clocks.stamp(Clocks.OBSERVATION, 1, 1)), mono(10)))
end)

case("a lease from before a restart is not restored", function()
    expectRefused("a lease from monotonic segment 1 is not restored in segment 2",
        Clocks.leaseExpired(mono(10000, 1), mono(5, 2)))
end)

case("due runs count whole game periods since the last run", function()
    local due, last = Clocks.dueRuns(game(100), game(345), 60)
    expectEqual(due, 4, "due")
    expectEqual(last.seconds, 340, "last due run")
    expectEqual(last.domain, Clocks.GAME, "domain")
    expectEqual(last.segment, 1, "segment")
end)

case("a repeat call with the same time finds nothing due, so no run repeats", function()
    local due, last = Clocks.dueRuns(game(0), game(185), 60)
    expectEqual(due, 3, "first call")
    local again, still = Clocks.dueRuns(last, game(185), 60)
    expectEqual(again, 0, "repeat call")
    expectEqual(still.seconds, 180, "last run kept")
end)

case("a paused game has nothing due and acceleration counts in game seconds", function()
    local due = Clocks.dueRuns(game(600), game(600), 60)
    expectEqual(due, 0, "paused: game time did not move")
    local fast = Clocks.dueRuns(game(600), game(600 + 3600), 60)
    expectEqual(fast, 60, "an accelerated hour of game time")
end)

case("due runs at the period boundary: one just before is 0, at it is 1", function()
    expectEqual((Clocks.dueRuns(game(0), game(59.999), 60)), 0, "before")
    expectEqual((Clocks.dueRuns(game(0), game(60), 60)), 1, "at")
end)

case("a reload starts a new game segment and due runs across it are refused", function()
    expectRefused("game segments 1 and 2 cannot be compared", Clocks.dueRuns(game(900, 1), game(300, 2), 60))
end)

case("due runs refuse a non-game clock, a bad period and time running back", function()
    expectRefused("recurring effects count on the game clock, not monotonic", Clocks.dueRuns(mono(0), mono(120), 60))
    for _, bad in ipairs({ 0, -60, 0 / 0, math.huge, "60" }) do -- bound: five values
        expectRefused("period must be a finite number of seconds above zero", Clocks.dueRuns(game(0), game(120), bad))
    end
    expectRefused("the later stamp is before the earlier one", Clocks.dueRuns(game(120), game(0), 60))
end)

case("a fractional period counts the run at a boundary the quotient rounds below, then nothing repeats", function()
    -- (0.318 - 0.018) / 0.1 rounds to 2.9999999999999996, yet 0.318 is the third boundary
    local due, last = Clocks.dueRuns(game(0.018), game(0.318), 0.1)
    expectEqual(due, 3, "boundary run counted")
    expectEqual(last.seconds <= 0.318, true, "last run not after now")
    local again, still = Clocks.dueRuns(last, game(0.318), 0.1)
    expectEqual(again, 0, "repeat call")
    expectEqual(still.seconds, last.seconds, "last run kept")
end)

case("the last due run is never after now, so the repeat call is not refused", function()
    -- 0.008 + 1 * 0.1 rounds to 0.10800000000000001, past now
    local due, last = Clocks.dueRuns(game(0.008), game(0.108), 0.1)
    expectEqual(due, 1, "one run")
    expectEqual(last.seconds <= 0.108, true, "last run not after now")
    local again = Clocks.dueRuns(last, game(0.108), 0.1)
    expectEqual(again, 0, "repeat call")
end)

case("more due runs than a double counts exactly are refused; the bound itself is counted", function()
    local due, last = Clocks.dueRuns(game(0), game(Clocks.MAX_DUE_RUNS), 1)
    expectEqual(due, Clocks.MAX_DUE_RUNS, "at the bound")
    expectEqual(last.seconds, Clocks.MAX_DUE_RUNS, "last run at the bound")
    expectRefused("runs of period 1 are due", Clocks.dueRuns(game(0), game(Clocks.MAX_DUE_RUNS + 1), 1))
    expectRefused("a double cannot count them exactly", Clocks.dueRuns(game(0), game(1e308), 1e-308))
end)

case("a period shorter than the spacing of game seconds near now is refused, not counted again", function()
    -- near 7e19 adjacent doubles lie 16384 s apart; one correction leaves the stamp one spacing short of now
    expectRefused("is shorter than the spacing of game seconds near",
        Clocks.dueRuns(game(2.910302906216781e19), game(6.944056024904466e19), 5000))
end)

case("whole-number stamps and periods do not wrap the due product on Lua 5.4", function()
    local due, last = Clocks.dueRuns(game(0), game(1.8e19), 2000)
    expectEqual(due, 9e15, "due")
    expectEqual(last.seconds, 1.8e19, "last due run at now")
end)

case("no function raises on bad input", function()
    for _, call in ipairs({
        function() return Clocks.stamp({}, {}, {}) end,
        function() return Clocks.elapsed(nil, 42) end,
        function() return Clocks.elapsed({ domain = "game" }, { domain = "game", segment = 1 }) end,
        function() return Clocks.leaseExpired("soon", nil) end,
        function() return Clocks.dueRuns(nil, nil, 60) end,
        function() return Clocks.dueRuns({}, {}, nil) end,
    }) do -- bound: six calls
        local ok, message = pcall(call)
        expectEqual(ok, true, "pcall " .. tostring(message))
    end
end)

case("loading defines the global the game's source() relies on", function()
    expectEqual(BullShiftClocks, Clocks, "global")
end)

Spec.run()

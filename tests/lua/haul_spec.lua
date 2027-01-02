-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Replay cargo samples against the real board and receipt ledger, without the game.
dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
local Haul = dofile(arg[4])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal = Spec.case, Spec.expectEqual

--- Create a claimed job with the requested quantity and sampling options.
local function fixture(options, quantity)
    local w = { board = Board.new(), ledger = assert(Receipts.new("test")), logs = {}, chain = "a|b" }
    w.job = assert(Board.add(w.board, { id = "j", source = "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = quantity or 8000 }))
    w.epoch = assert(Board.claim(w.board, "j", "driver"))
    options = options or {}
    options.log = function(line) w.logs[#w.logs + 1] = line end
    w.haul = Haul.new(w.ledger, options)
    return w
end

local function sample(w, litres, source, destination, ground, seconds)
    local function station(name, stock)
        if stock ~= nil then return { name = name, stock = tonumber(stock) } end
    end
    Haul.observe(w.haul, w.board, w.job, {
        carrier = w.carrier or "a", chain = w.chain, litres = litres, ground = ground,
        source = station("Farm", source), destination = station("Mill", destination),
    }, seconds or 0.5)
end

local function flush(w)
    Haul.flush(w.haul, w.board, w.job)
end

local function entries(w)
    return assert(Receipts.list(w.ledger, "j"))
end

local function check(w, state, loaded, delivered)
    local custody = assert(Board.custody(w.board, "j"))
    equal(w.job.state, state, "job")
    equal(custody.loaded, loaded, "loaded")
    equal(custody.delivered, delivered, "delivered")
    equal(custody.carrier, loaded > 0 and "a" or nil, "carrier")
end

local function load(w, amount)
    sample(w, 0, 20000)
    sample(w, amount, 20000 - amount)
    sample(w, amount)
end

local function unload(w, amount, stock)
    sample(w, amount, nil, stock)
    sample(w, 0, nil, stock + amount)
    sample(w, 0, nil, stock + amount, false, 2)
end

case("a full drive records both changes and finishes", function()
    local w = fixture()
    equal(BullShiftHaul, Haul, "source global")
    load(w, 8000)
    check(w, "active", 8000, 0)
    equal(Haul.carried(w.haul, w.job, 7500), 7500, "limited by reading")
    unload(w, 8000, 1000)
    check(w, "finished", 0, 8000)
    local rows = entries(w)
    equal(#rows, 2, "one per leg")
    for i, row in ipairs(rows) do -- bound: two receipts
        equal(row.id, "j/" .. i, "id")
        equal(row.epoch, w.epoch, "epoch")
        equal(row.claimant, "driver", "holder")
        equal(row.kind, i == 1 and "load" or "unload", "direction")
        equal(row.place, i == 1 and "Farm" or "Mill", "place")
        equal(row.cargo, "WHEAT", "cargo")
        equal(row.unit, "l", "unit")
        equal(row.carrier, "a", "carrier")
        equal(row.state, "verified", "state")
        equal(row.quantity, math.abs(row.placeAfter - row.placeBefore), "stock change")
        equal(row.quantity, math.abs(row.carrierAfter - row.carrierBefore), "carrier change")
    end
    equal(rows[1].quantity + rows[2].quantity, 16000, "sum")
end)

local function reclaim(w)
    assert(Board.handBack(w.board, "j", "driver", w.job.claimEpoch))
    w.epoch = assert(Board.claim(w.board, "j", "driver"))
    equal(w.job.state, "claimed", "claimed again")
end

case("unload completing a claimed job starts and finishes it", function()
    local w = fixture()
    load(w, 8000)
    reclaim(w)
    unload(w, 8000, 1000)
    check(w, "finished", 0, 8000)
end)

case("partial unload on a claimed job leaves it active", function()
    local w = fixture()
    load(w, 8000)
    reclaim(w)
    sample(w, 8000, nil, 0)
    sample(w, 5000, nil, 3000)
    sample(w, 5000, nil, 3000, false, 2)
    check(w, "active", 5000, 3000)
end)

case("helper delivery after a reclaim with a loaded trailer finishes and never reopens", function()
    local w = fixture()
    load(w, 8000)
    reclaim(w)
    assert(Board.handOff(w.board, "j", "driver", w.epoch, "helper:native"))
    unload(w, 8000, 1000)
    check(w, "finished", 0, 8000)
    equal(Board.handBack(w.board, "j", "helper:native", w.job.claimEpoch), nil, "no reopen")
    equal(w.job.state, "finished", "kept")
end)

case("giveBack on a claimed job leaves it claimed", function()
    local w = fixture()
    load(w, 8000)
    reclaim(w)
    sample(w, 8000, 0)
    sample(w, 5000, 3000)
    sample(w, 5000, 3000, nil, false, 2)
    equal(entries(w)[2].kind, "giveBack", "returned")
    check(w, "claimed", 5000, 0)
end)

case("readings retain their values when the caller reuses tables", function()
    local w = fixture()
    local seen = { chain = "a", carrier = "a", litres = 0, source = { name = "Farm", stock = 9000 } }
    Haul.observe(w.haul, w.board, w.job, seen, 0)
    seen.litres, seen.source.stock = 4000, 5000
    Haul.observe(w.haul, w.board, w.job, seen, 0.5)
    seen.litres, seen.source.stock = 5000, 4000
    flush(w)
    local row = entries(w)[1]
    equal(row.placeBefore, 9000, "initial stock")
    equal(row.placeAfter, 5000, "last stock")
    equal(row.quantity, 4000, "last observed change")
end)

case("finishing allows half a litre of rounding", function()
    local w = fixture()
    load(w, 8000)
    sample(w, 8000, nil, 0)
    sample(w, 0.5, nil, 7999.5)
    flush(w)
    check(w, "finished", 0.5, 7999.5)
end)

--- An overfilled trailer can leave a rounded remainder just above the strict custody cap.
case("fractional unloads preserve custody after overfill", function()
    for _, amount in ipairs({ 1281.04, 1281.05 }) do -- bound: two adjacent centilitre readings
        local w = fixture(nil, 15249.56)
        load(w, 16000)
        sample(w, 16000, nil, 0)
        sample(w, 16000 - amount, nil, amount)
        flush(w)
        local custody = assert(Board.custody(w.board, "j"))
        equal(custody.delivered, entries(w)[2].quantity, "delivery accepted for " .. amount)
        assert(custody.loaded + custody.delivered <= w.job.quantity, "strict sum")
        assert(math.abs(custody.loaded - (w.job.quantity - amount)) < 1e-9, "capped remainder")
    end
end)

case("a partial unload leaves the rest aboard", function()
    local w = fixture()
    load(w, 8000)
    sample(w, 8000, nil, 0)
    sample(w, 5000, nil, 3000)
    sample(w, 5000, nil, 3000, false, 1.99)
    equal(#entries(w), 1, "still settling")
    sample(w, 5000, nil, 3000, false, 0.01)
    check(w, "active", 5000, 3000)
    unload(w, 5000, 3000)
    check(w, "finished", 0, 8000)
    equal(entries(w)[3].quantity, 5000, "rest")
end)

case("two trips accumulate deliveries", function()
    local w = fixture()
    load(w, 3500)
    unload(w, 3500, 100)
    check(w, "active", 0, 3500)
    load(w, 4500)
    check(w, "active", 4500, 3500)
    unload(w, 4500, 3600)
    check(w, "finished", 0, 8000)
    equal(#entries(w), 4, "two trips")
end)

case("overfill caps custody only", function()
    local w = fixture()
    load(w, 10000)
    check(w, "active", 8000, 0)
    unload(w, 10000, 0)
    check(w, "finished", 0, 8000)
    equal(entries(w)[1].carrierAfter, 10000, "full load")
    equal(entries(w)[2].quantity, 10000, "full delivery")
end)

case("turning immediately returns cargo to the source", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 7000, 2000)
    sample(w, 5000, 4000)
    check(w, "active", 7000, 0)
    flush(w)
    check(w, "active", 5000, 0)
    equal(entries(w)[2].kind, "giveBack", "return")
    equal(entries(w)[2].placeBefore, 2000, "turning stock")
end)

case("slow steps accumulate against the settled base", function()
    local w = fixture()
    for i = 0, 15 do -- bound: sixteen samples, each 0.4 litres apart
        sample(w, i * 0.4, 10 - i * 0.4)
    end
    equal(#entries(w), 0, "no pause")
    sample(w, 6, 4, nil, false, 2)
    equal(entries(w)[1].quantity, 6, "all steps")
    equal(entries(w)[1].placeBefore, 10, "initial stock")
end)

case("tolerance and settling options include their boundaries", function()
    local w = fixture({ tolerance = 2, settle = 1 })
    sample(w, 0, 10)
    sample(w, 2, 8)
    flush(w)
    equal(#entries(w), 0, "exact tolerance")
    sample(w, 3, 7)
    sample(w, 3, 7, nil, false, 1)
    equal(entries(w)[1].tolerance, 2, "custom tolerance")
    equal(entries(w)[1].quantity, 3, "custom settle")
end)

case("hitching and unhitching never transfer cargo", function()
    local w = fixture()
    w.chain = "a"
    sample(w, 0, 8000)
    w.chain = "a|b"
    sample(w, 8000, 0)
    flush(w)
    equal(#entries(w), 0, "full trailer hitched")
    sample(w, 0)
    load(w, 8000)
    sample(w, 8000, nil, 0)
    w.chain = "a"
    sample(w, 0, nil, 8000)
    flush(w)
    equal(#entries(w), 1, "unhitched")
    check(w, "active", 8000, 0)
end)

case("chain switch closes at the old endpoint", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 3000, 6000)
    w.chain = "a|c"
    sample(w, 6000, 3000)
    equal(entries(w)[1].carrierAfter, 3000, "old chain")
    w.carrier = "c"
    sample(w, 0, 9000)
    flush(w)
    equal(#entries(w), 1, "carrier change")
end)

case("ground in any downward step blocks the whole receipt", function()
    local w = fixture()
    load(w, 8000)
    sample(w, 8000, nil, 0)
    sample(w, 7999.6, nil, "unknown", true)
    sample(w, 7000, nil, "unknown", false)
    sample(w, 6000, nil, "unknown", true)
    sample(w, 5000, nil, "unknown", false)
    flush(w)
    equal(#entries(w), 1, "no ground receipt")
    equal(Haul.notice(w.haul), "bullshift_haul_ground", "ground")
    sample(w, 4000, nil, "unknown")
    flush(w)
    equal(entries(w)[2].quantity, 1000, "new base")
    equal(Haul.notice(w.haul), nil, "cleared")
end)

case("ground at the start of a short tip blocks delivery", function()
    local w = fixture()
    load(w, 8000)
    sample(w, 8000, nil, "unknown", true)
    sample(w, 0, nil, "unknown", false)
    flush(w)
    equal(#entries(w), 1, "no spurious sale")
    equal(Haul.notice(w.haul), "bullshift_haul_ground", "initial discharge state")
    check(w, "active", 8000, 0)
end)

case("stock disagreement stays disputed", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 2000, 8000)
    flush(w)
    equal(entries(w)[1].state, "mismatch", "dispute retained")
    equal(Haul.notice(w.haul), "bullshift_haul_disputed", "dispute notice")
    check(w, "claimed", 0, 0)
    sample(w, 3000, 7000)
    flush(w)
    equal(Haul.notice(w.haul), nil, "counted receipt clears dispute")
    check(w, "active", 1000, 0)
end)

case("either missing stock makes the receipt observed", function()
    local w = fixture()
    sample(w, 0, "unknown")
    sample(w, 8000, 0)
    flush(w)
    sample(w, 8000, nil, 100)
    sample(w, 0, nil, "unknown")
    flush(w)
    check(w, "finished", 0, 8000)
    for _, row in ipairs(entries(w)) do -- bound: two receipts
        equal(row.state, "observed", "unreadable stock")
        equal(row.placeBefore, nil, "no before")
        equal(row.placeAfter, nil, "no after")
    end
end)

case("direction selects the station when both are in reach", function()
    local w = fixture()
    sample(w, 0, 8000, 50)
    sample(w, 8000, 0, 50)
    sample(w, 0, 0, 8050)
    flush(w)
    check(w, "finished", 0, 8000)
    equal(entries(w)[2].place, "Mill", "destination priority")
end)

case("flush splits a continuous load without duplication", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 2000, 7000)
    flush(w)
    flush(w)
    equal(#entries(w), 1, "one save receipt")
    sample(w, 8000, 1000)
    flush(w)
    local rows = entries(w)
    equal(#rows, 2, "split")
    equal(rows[1].quantity + rows[2].quantity, 8000, "sum")
    equal(rows[2].carrierBefore, 2000, "continued base")
end)

--- Pass the live job to the other driver without an intervening release.
local function handOff(w)
    local holder = w.job.claimant
    local nextHolder = holder == "driver" and "helper:native" or "driver"
    w.epoch = assert(Board.handOff(w.board, "j", holder, w.epoch, nextHolder))
end

--- Check both sides of the split, including the stock and the holder of each receipt.
local function checkSplit(w, first, kind, before, after)
    local rows = entries(w)
    equal(#rows, first + 1, "one receipt per holder")
    local old, new = rows[first], rows[first + 1]
    equal(old.kind, kind, "old direction")
    equal(new.kind, kind, "new direction")
    equal(old.epoch, w.epoch - 1, "old epoch")
    equal(new.epoch, w.epoch, "new epoch")
    equal(old.claimant, w.job.claimant == "driver" and "helper:native" or "driver", "old holder")
    equal(new.claimant, w.job.claimant, "new holder")
    equal(old.carrierBefore, before, "initial litres")
    equal(new.carrierAfter, after, "final litres")
    equal(new.carrierBefore, old.carrierAfter, "continuous carrier litres")
    equal(new.placeBefore, old.placeAfter, "continuous station stock")
    equal(new.state, "verified", "station confirms the change")
    equal(old.quantity + new.quantity, math.abs(after - before), "whole transfer")
end

--- Reproduce the missed 19.49 litres in both directions with exactly the job quantity aboard.
case("a direct handover delivers all 6000 litres", function()
    for _, helper in ipairs({ true, false }) do -- bound: two initial holders
        local w = fixture(nil, 6000)
        if helper then handOff(w) end
        load(w, 6000)
        sample(w, 6000, nil, 0)
        sample(w, 4067.39, nil, 6000 - 4067.39)
        flush(w)
        handOff(w)
        sample(w, 4047.90, nil, 6000 - 4047.90, false, 1.5)
        sample(w, 0, nil, 6000)
        flush(w)
        checkSplit(w, 2, "unload", 6000, 0)
        check(w, "finished", 0, 6000)
    end
end)

--- A load can also continue through either change of holder.
case("a direct handover counts the whole load", function()
    for _, helper in ipairs({ false, true }) do -- bound: two initial holders
        local w = fixture()
        if helper then handOff(w) end
        sample(w, 0, 8000)
        sample(w, 2000, 6000)
        flush(w)
        handOff(w)
        sample(w, 2050, 5950)
        sample(w, 5000, 3000)
        flush(w)
        checkSplit(w, 1, "load", 0, 5000)
        check(w, "active", 5000, 0)
    end
end)

--- Retain the closing baseline until the new holder's movement exceeds tolerance.
case("small unload steps after handover count once", function()
    local w = fixture()
    load(w, 8000)
    sample(w, 8000, nil, 0)
    sample(w, 6000, nil, 2000)
    flush(w)
    handOff(w)
    sample(w, 5999.5, nil, 2000.5)
    flush(w)
    equal(#entries(w), 2, "below tolerance")
    sample(w, 5990, nil, 2010)
    flush(w)
    flush(w)
    checkSplit(w, 2, "unload", 8000, 5990)
    equal(entries(w)[3].quantity, 10, "including first half litre")
end)

--- An open job breaks continuity even when the next observation misses the release.
case("reclaim by another holder discards the closing reading", function()
    local w = fixture()
    sample(w, 0, 8000)
    sample(w, 2000, 6000)
    flush(w)
    assert(Board.handBack(w.board, "j", "driver", w.epoch))
    w.epoch = assert(Board.claim(w.board, "j", "helper:native"))
    sample(w, 2100, 5900)
    sample(w, 2300, 5700)
    flush(w)
    equal(entries(w)[2].quantity, 200, "only movement after reclaim")
end)

--- Neither a new rig nor a long interval can establish cargo movement at a handover.
case("handover requires the same trailer carrier and timely reading", function()
    for _, change in ipairs({ "trailer", "carrier", "late" }) do -- bound: three discontinuities
        local w = fixture({ gap = 0.75 })
        sample(w, 0, 8000)
        sample(w, 2000, 6000)
        flush(w)
        handOff(w)
        if change == "trailer" then w.chain = "a|c" end
        if change == "carrier" then w.carrier = "c" end
        sample(w, 2100, 5900, nil, false, change == "late" and 0.751 or 0.5)
        flush(w)
        equal(#entries(w), 1, change)
    end
end)

--- Keep both station endpoints and the closing ground flag when ownership changes.
case("handover needs the same station at the same end and no ground tipping", function()
    for _, change in ipairs({ "away", "end", "name", "ground" }) do -- bound: four excluded transfers
        local w = fixture()
        load(w, 8000)
        local seen = { carrier = "a", chain = w.chain, litres = 8000, ground = change == "ground" }
        if change == "end" then seen.source = { name = "Mill" } end
        if change == "name" then seen.destination = { name = "Other" } end
        if change == "ground" then seen.destination = { name = "Mill" } end
        Haul.observe(w.haul, w.board, w.job, seen, 0.5)
        flush(w)
        handOff(w)
        sample(w, 7000, nil, 1000)
        flush(w)
        equal(#entries(w), 1, change)
    end
end)

--- A stationary handover must not create a receipt or pass on an earlier fractional change.
case("handover without movement creates no receipt", function()
    local w = fixture()
    sample(w, 0, 8000)
    sample(w, 0.75, 7999.25)
    flush(w)
    handOff(w)
    sample(w, 0.75, 7999.25)
    flush(w)
    equal(#entries(w), 0, "stationary")
    sample(w, 10, 7990)
    flush(w)
    equal(entries(w)[1].quantity, 9.25, "only the new holder's load")
end)

case("cargo before claim and remote changes never count as loads", function()
    local w = fixture()
    sample(w, 3000, 7000)
    equal(Haul.carried(w.haul, w.job, 3000), 0, "before claim")
    sample(w, 4000)
    sample(w, 5000, nil, 10)
    sample(w, 5000, 6000)
    sample(w, 6000, 5000)
    flush(w)
    equal(#entries(w), 1, "source only")
    equal(Haul.carried(w.haul, w.job, 6000), 1000, "origin")
    check(w, "active", 1000, 0)
end)

--- Closing the Farm load does not establish a baseline at the Mill.
case("a gap after an open load requires a destination baseline", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 7000, 2000)
    sample(w, 5000, nil, 2000, false, 2)
    flush(w)
    equal(#entries(w), 1, "only the Farm load")
    equal(entries(w)[1].kind, "load", "load retained")
    check(w, "active", 7000, 0)
    equal(#w.logs, 2, "one receipt and one gap")
    equal(w.logs[2], "BullShift: cargo changed between readings, not counted: -2000 l", "gap log")
    sample(w, 4500, nil, 2500)
    flush(w)
    equal(entries(w)[2].quantity, 500, "next unload uses the Mill baseline")
end)

--- The same station can confirm a reversal even after a long interval.
case("an open load can reverse at the same source after a gap", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 7000, 2000)
    sample(w, 5000, 4000, nil, false, 2)
    flush(w)
    equal(entries(w)[2].kind, "giveBack", "confirmed reversal")
    check(w, "active", 5000, 0)
end)

case("a gap without a matching baseline skips the change and rebases once", function()
    local w = fixture()
    sample(w, 10)
    sample(w, 110, 900, nil, false, 1.51)
    flush(w)
    equal(#entries(w), 0, "unseen load")
    equal(#w.logs, 1, "one log")
    equal(w.logs[1], "BullShift: cargo changed between readings, not counted: +100 l", "load log")
    sample(w, 150, 860)
    flush(w)
    equal(entries(w)[1].quantity, 40, "only new movement counts")
    equal(entries(w)[1].state, "verified", "new stock baseline")
    for _, kind in ipairs({ "unload", "giveBack" }) do -- bound: both outbound directions
        sample(w, 150)
        local before = #w.logs
        sample(w, 130, kind == "giveBack" and 880 or nil, kind == "unload" and 20 or nil, false, 2)
        flush(w)
        equal(#entries(w), 1, kind)
        equal(#w.logs, before + 1, "one log per gap")
        equal(w.logs[#w.logs], "BullShift: cargo changed between readings, not counted: -20 l", "outbound log")
    end
    sample(w, 120, 890, nil, false, 2)
    flush(w)
    equal(entries(w)[2].kind, "giveBack", "same source after a gap")
    sample(w, 120, nil, 20)
    sample(w, 110, nil, 30, false, 2)
    flush(w)
    equal(entries(w)[3].kind, "unload", "same destination after a gap")
    check(w, "active", 20, 10)
end)

case("gap checks the station name and end and preserves an existing notice", function()
    local w = fixture({ gap = 0.75 })
    sample(w, 10, nil, 0)
    sample(w, 0, nil, 10)
    flush(w)
    equal(Haul.notice(w.haul), "bullshift_haul_refused", "notice set")
    local seen = { chain = w.chain, carrier = "a", litres = 10, source = { name = "Mill" } }
    Haul.observe(w.haul, w.board, w.job, seen, 1)
    sample(w, 20, 900, nil, false, 1)
    flush(w)
    equal(#entries(w), 0, "same name at other end and other name at same end")
    equal(#w.logs, 3, "refusal and two gaps")
    equal(Haul.notice(w.haul), "bullshift_haul_refused", "notice kept")
    sample(w, 20)
    sample(w, 21, 800, nil, false, 1)
    equal(#w.logs, 3, "quiet at tolerance")
    sample(w, 31, 790, nil, false, 1)
    flush(w)
    equal(entries(w)[1].quantity, 10, "quiet gap also rebases")
    equal(entries(w)[1].state, "verified", "same station after gap")
end)

case("a gap skips a new load but preserves the exact limit and an open transfer", function()
    local w = fixture()
    sample(w, 0)
    sample(w, 10, 990, nil, false, 1.5)
    sample(w, 20, 980, nil, false, 3)
    sample(w, 20, nil, nil, false, 3)
    equal(entries(w)[1].quantity, 20, "partial load on departure")
    sample(w, 30, 970, nil, false, 1.501)
    flush(w)
    equal(#entries(w), 1, "strict gap limit")
end)

case("refused unload logs once and rebases", function()
    local w = fixture()
    sample(w, 5000, nil, "unknown")
    sample(w, 0, nil, "unknown")
    flush(w)
    flush(w)
    equal(Haul.notice(w.haul), "bullshift_haul_refused", "refused")
    equal(#w.logs, 1, "one refusal")
    assert(w.logs[1]:find("exceeds the amount", 1, true))
    equal(#entries(w), 0, "ledger")
    sample(w, 3000, 2000)
    flush(w)
    equal(entries(w)[1].carrierBefore, 0, "new base")
    equal(Haul.notice(w.haul), nil, "counted")
end)

case("fresh claim resets pending measurements and refreshes custody before start", function()
    local w = fixture()
    assert(Board.recordCustody(w.board, "j", "driver", w.epoch, { loaded = 0, delivered = 100 }))
    sample(w, 0, 9000)
    sample(w, 2000, 7000)
    assert(Board.handBack(w.board, "j", "driver", w.epoch))
    local epoch = assert(Board.claim(w.board, "j", "driver"))
    sample(w, 4000, 5000)
    flush(w)
    equal(#entries(w), 0, "no cross-epoch change")
    sample(w, 5000, 4000)
    flush(w)
    check(w, "active", 1000, 100)
    equal(entries(w)[1].epoch, epoch, "new claim")
end)

case("board refusal retains the ledger and logs the reason", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 1000, 8000)
    Haul.flush(w.haul, Board.new(), w.job)
    equal(entries(w)[1].quantity, 1000, "ledger retained")
    check(w, "claimed", 0, 0)
    equal(#w.logs, 2, "receipt and refusal")
    assert(w.logs[2]:find("board refused", 1, true) and w.logs[2]:find("j", 1, true))
end)

case("a refused custody write leaves the other claim alone", function()
    local w, other = fixture(), fixture()
    assert(Board.handOff(other.board, "j", "driver", other.epoch, "another"))
    sample(w, 0, 9000)
    sample(w, 1000, 8000)
    Haul.flush(w.haul, other.board, w.job)
    equal(entries(w)[1].quantity, 1000, "ledger retained")
    check(other, "claimed", 0, 0)
    equal(#w.logs, 2, "receipt and refusal")
    assert(w.logs[2]:find("board refused", 1, true))
end)

case("save replay resumes with a new base and next id", function()
    local w = fixture()
    sample(w, 0, 9000)
    sample(w, 3000, 6000)
    flush(w)
    w.ledger = assert(Receipts.fromRecords(assert(Receipts.toRecords(w.ledger)), "test"))
    w.haul = Haul.new(w.ledger, { log = function() end })
    sample(w, 3000, 6000)
    sample(w, 8000, 1000)
    sample(w, 8000)
    unload(w, 8000, 0)
    check(w, "finished", 0, 8000)
    equal(entries(w)[3].id, "j/3", "next id")
    equal(Receipts.totals(w.ledger, "j").loaded, 8000, "no duplicate")
end)

--- Use a pair of neighbouring decimal readings at the strict custody limit.
case("fractional unloads keep custody inside the contract", function()
    for _, amount in ipairs({ 1281.04, 1281.05 }) do -- bound: two rounding cases
        local w = fixture(nil, 15249.56)
        load(w, 16000)
        sample(w, 16000, nil, 0)
        sample(w, 16000 - amount, nil, amount)
        flush(w)
        local expected = math.min(amount, 16000 - (16000 - amount))
        equal(w.job.delivered, expected, "fractional delivery " .. amount)
        assert(w.job.loaded + expected <= w.job.quantity, "strict custody limit")
        assert(w.job.loaded > w.job.quantity - expected - 1e-9, "no lost cargo")
    end
end)

--- Pass a snapshot of named trailers through the same public path as DriveShell.
local function fleet(w, chain, holds, place)
    local litres = 0
    for _, amount in pairs(holds) do -- bound: two fixture trailers
        litres = litres + amount
    end
    local reading = { carrier = w.carrier or "a", chain = chain, holds = holds, litres = litres }
    if place then reading[place] = { name = place == "source" and "Farm" or "Mill" } end
    Haul.observe(w.haul, w.board, w.job, reading, 0.5)
    flush(w)
    return Haul.carried(w.haul, w.job, litres)
end

--- Compare a full unload with each trailer's share, including the configured tolerance.
case("direct delivery needs coverage for every trailer", function()
    local w = fixture({ tolerance = 0.5 })
    equal(type(Haul.canUnload), "function", "full unload check")
    equal(Haul.canUnload(w.haul, w.job), false, "no sample")
    fleet(w, "a|b", { b = 10 })
    equal(Haul.canUnload(w.haul, w.job), false, "no share")
    fleet(w, "a|b", { b = 50 }, "source")
    equal(Haul.canUnload(w.haul, w.job), false, "ten uncounted litres")
    fleet(w, "a|b", { b = 40 })
    equal(Haul.canUnload(w.haul, w.job), true, "equal share")
    fleet(w, "a|b", { b = 40.5 })
    equal(Haul.canUnload(w.haul, w.job), true, "at tolerance")
    fleet(w, "a|b", { b = 40.501 })
    equal(Haul.canUnload(w.haul, w.job), false, "just over tolerance")
    fleet(w, "a|b|c", { b = 40, c = 0 })
    fleet(w, "a|b|c", { b = 40, c = 20 }, "source")
    equal(Haul.canUnload(w.haul, w.job), true, "both covered")
    fleet(w, "a|b|c", { b = 39, c = 21 })
    equal(Haul.canUnload(w.haul, w.job), false, "same total but one trailer over")
    Haul.reset(w.haul)
    equal(Haul.canUnload(w.haul, w.job), false, "shares without a sample")
end)

--- Two trailers get 100 counted litres each on top of the same uncounted remainder.
local function remainders(extra)
    local w = fixture({ tolerance = 1 })
    fleet(w, "a|b|c", { b = extra, c = extra })
    fleet(w, "a|b|c", { b = 100 + extra, c = 100 + extra }, "source")
    equal(Receipts.totals(w.ledger, "j").loaded, 200, "counted load")
    return w
end

--- The ledger allows its tolerance once per unload, so small remainders in several trailers add up.
case("direct delivery allows one tolerance for the whole unload", function()
    local w = remainders(0.75)
    equal(Haul.canUnload(w.haul, w.job), false, "sum over tolerance")
    fleet(w, "a|b|c", { b = 0, c = 0 }, "destination")
    equal(#entries(w), 1, "joint unload refused")
    equal(Haul.notice(w.haul), "bullshift_haul_refused", "refusal notice")
    w = remainders(0.5)
    equal(Haul.canUnload(w.haul, w.job), true, "sum at tolerance")
    fleet(w, "a|b|c", { b = 0, c = 0 }, "destination")
    equal(#entries(w), 2, "joint unload counted")
    equal(Haul.notice(w.haul), nil, "no refusal")
end)

--- Start with one counted trailer, then disconnect it.
local function detached()
    local w = fixture()
    fleet(w, "a|b", { b = 0 }, "source")
    fleet(w, "a|b", { b = 4000 }, "source")
    fleet(w, "a", {})
    return w
end

--- An equal load of the same crop in a different trailer has no receipt.
case("replacement trailer cannot spend the original load", function()
    local w = detached()
    equal(fleet(w, "a|c", { c = 4000 }), 0, "replacement cargo")
    fleet(w, "a|c", { c = 0 }, "destination")
    equal(#entries(w), 1, "replacement unload refused")
    equal(Haul.notice(w.haul), "bullshift_haul_refused", "notice")
    check(w, "active", 4000, 0)
    equal(fleet(w, "a|b", { b = 4000 }), 4000, "original reattached")
    fleet(w, "a|b", { b = 0 }, "destination")
    check(w, "active", 0, 4000)
end)

--- A loss must be covered by the very trailer that lost it.
case("each trailer covers its own unload and return", function()
    local w = detached()
    fleet(w, "a|b|c", { b = 4000, c = 4000 })
    fleet(w, "a|b|c", { b = 4000, c = 3000 }, "destination")
    equal(#entries(w), 1, "other trailer unload")
    equal(Haul.notice(w.haul), "bullshift_haul_refused", "unattributed loss")
    fleet(w, "a|b|c", { b = 4000, c = 2000 }, "source")
    equal(#entries(w), 1, "other trailer return")
    fleet(w, "a|b|c", { b = 4500, c = 2500 }, "source")
    fleet(w, "a|b|c", { b = 5000, c = 3000 }, "source")
    equal(fleet(w, "a|c", { c = 3000 }), 1000, "two gains")
    equal(fleet(w, "a|c", { c = 2500 }, "source"), 500, "return debited")
    fleet(w, "a|b|c", { b = 5000, c = 2500 })
    fleet(w, "a|b|c", { b = 0, c = 2000 }, "destination")
    check(w, "active", 0, 5500)
end)

--- Two gains can add up to slightly less than the litres that leave in one unload.
case("two uneven loads unload in one go despite rounding", function()
    local w = fixture()
    fleet(w, "a|b", { b = 0.0 }, "source")
    fleet(w, "a|b", { b = 1620.73 }, "source")
    fleet(w, "a|b", { b = 5740.2 }, "source")
    assert(1620.73 + (5740.2 - 1620.73) < 5740.2, "the readings must round down")
    fleet(w, "a|b", { b = 0 }, "destination")
    equal(Haul.notice(w.haul), nil, "no refusal")
    equal(#entries(w), 3, "unload counted")
end)

--- Changes in driver and tractor leave trailer balances alone.
case("attribution survives reclaim and helper takeover with another tractor", function()
    local w = detached()
    Haul.reset(w.haul)
    reclaim(w)
    equal(fleet(w, "a|c", { c = 4000 }), 0, "reclaim keeps identity")
    local helper = assert(Board.handOff(w.board, "j", "driver", w.epoch, "helper:native"))
    equal(fleet(w, "a|c", { c = 4000 }), 0, "helper keeps identity")
    assert(Board.handOff(w.board, "j", "helper:native", helper, "driver"))
    w.carrier = "d"
    equal(fleet(w, "b|d", { b = 4000 }), 4000, "new tractor")
    fleet(w, "b|d", { b = 0 }, "destination")
    check(w, "active", 0, 4000)
end)

--- Rebuild at most once, even if the first nonempty chain cannot cover the full balance.
case("save recovery waits for cargo and assigns once in id order", function()
    local w = detached()
    w.haul = Haul.new(w.ledger)
    equal(fleet(w, "a", {}), 0, "empty chain")
    equal(fleet(w, "a|b|c", { c = 3000, b = 2500 }), 4000, "balance cap")
    equal(fleet(w, "a|c", { c = 3000 }), 1500, "second id gets remainder")
    w.haul = Haul.new(w.ledger)
    equal(fleet(w, "a|b", { b = 1000 }), 1000, "partial recovery")
    equal(fleet(w, "a|c", { c = 3000 }), 0, "no second recovery")
end)

--- Manual finish and removal must release even a partially loaded trailer.
case("closed jobs lose vehicle attribution", function()
    for _, remove in ipairs({ false, true }) do -- bound: finished and removed jobs
        local w = detached()
        assert(Board.finish(w.board, "j", "driver", w.epoch))
        if remove then assert(Board.removeFinished(w.board)) end
        Haul.prune(w.haul, w.board)
        equal(next(w.haul.assigned), nil, "released attribution")
    end
end)

Spec.run()

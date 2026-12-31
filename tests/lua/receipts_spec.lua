-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/Receipts.lua, run outside the game.
-- usage: lua5.1 receipts_spec.lua <path to Receipts.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused
local Receipts = dofile(arg[1])
local SCOPE, JOB = "save-3", "job-7"

local function fresh()
    return assert(Receipts.new(SCOPE))
end

--- Start with 8000 litres loaded from the silo and replace the named fields.
local function transfer(changes)
    local given = { id = "job-7/1", job = JOB, epoch = 1, claimant = "player", kind = "load", place = "silo",
        cargo = "WHEAT", unit = "l", tolerance = 2, carrier = "trailer", carrierBefore = 0, carrierAfter = 8000,
        placeBefore = 10000, placeAfter = 2000 }
    for key, value in pairs(changes or {}) do -- bound: fields of one fixture
        given[key] = value
    end
    return given
end

local function unload(before, after)
    return transfer({ id = "job-7/2", kind = "unload", place = "mill", carrierBefore = before, carrierAfter = after,
        placeBefore = 2000, placeAfter = 2000 + before - after })
end

local function equalFields(actual, expected)
    for key, value in pairs(expected) do -- bound: fields of one receipt or totals table
        expectEqual(actual[key], value, key)
    end
    for key in pairs(actual) do -- bound: fields of one receipt or totals table
        expectEqual(actual[key], expected[key], key)
    end
end

local function equalRecords(actual, expected)
    expectEqual(actual.scope, expected.scope, "scope")
    expectEqual(#actual.entries, #expected.entries, "receipt count")
    for index, row in ipairs(expected.entries) do -- bound: 10000 receipts
        equalFields(actual.entries[index], row)
    end
end

local function totals(ledger, loaded, delivered, onCarrier, disputed, job)
    equalFields(assert(Receipts.totals(ledger, job or JOB)),
        { loaded = loaded, delivered = delivered, onCarrier = onCarrier, disputed = disputed })
end

local function record(ledger, given, state, quantity, status)
    local row, result = Receipts.record(ledger, given)
    expectEqual(result, status or "new", "record result")
    local expected = { state = state, quantity = quantity }
    for key, value in pairs(given) do -- bound: 14 transfer fields
        expected[key] = value
    end
    equalFields(row, expected)
    return row
end

local function loadedLedger()
    local ledger = fresh()
    record(ledger, transfer(), "verified", 8000)
    return ledger
end

--- Check both the saved data and the job indexes after a refusal.
local function refuse(ledger, given, reason)
    local before = assert(Receipts.toRecords(ledger))
    local amounts = assert(Receipts.totals(ledger, JOB))
    local nextId = assert(Receipts.nextId(ledger, JOB))
    expectRefused(reason, Receipts.record(ledger, given))
    equalRecords(assert(Receipts.toRecords(ledger)), before)
    equalFields(assert(Receipts.totals(ledger, JOB)), amounts)
    expectEqual(Receipts.nextId(ledger, JOB), nextId, "next id after refusal")
end

case("a ledger belongs to one save and starts empty", function()
    expectEqual(BullShiftReceipts, Receipts, "source global")
    expectRefused("scope", Receipts.new(nil))
    expectRefused("scope", Receipts.new(""))
    expectRefused("scope", Receipts.new(3))
    local ledger = fresh()
    totals(ledger, 0, 0, 0, 0)
    expectEqual(Receipts.nextId(ledger, JOB), "job-7/1", "first id")
    equalRecords(assert(Receipts.toRecords(ledger)), { scope = SCOPE, entries = {} })
    totals(assert(Receipts.fromRecords({ scope = SCOPE, entries = {} }, SCOPE)), 0, 0, 0, 0)
    expectRefused("job", Receipts.totals(ledger, nil))
    expectRefused("job", Receipts.nextId(ledger, ""))
    expectRefused("job", Receipts.list(ledger, false))
    expectRefused("not a ledger", Receipts.record({}, transfer()))
    expectRefused("not a ledger", Receipts.toRecords({}))
end)

case("full delivery credits only the measured cargo", function()
    local ledger = loadedLedger()
    totals(ledger, 8000, 0, 8000, 0)
    record(ledger, unload(8000, 0), "verified", 8000)
    totals(ledger, 8000, 8000, 0, 0)
    totals(ledger, 0, 0, 0, 0, "other")
end)

case("saved short loads allow a full unload without changing credited totals", function()
    local saved = { scope = SCOPE, entries = {} }
    for i = 1, 2 do -- bound: two loads, each one litre short at the station
        saved.entries[i] = transfer({ id = JOB .. "/" .. i, tolerance = 1, carrierBefore = 100 * (i - 1),
            carrierAfter = 100 * i, placeBefore = 1000 - 99 * (i - 1), placeAfter = 1000 - 99 * i,
            state = "verified", quantity = 99 })
    end
    refuse(fresh(), unload(200, 0), "exceeds")
    local ledger = assert(Receipts.fromRecords(saved, SCOPE))
    equalRecords(Receipts.toRecords(ledger), saved)
    totals(ledger, 198, 0, 198, 0)
    local out = unload(202, 0)
    out.id, out.tolerance = JOB .. "/3", 1
    refuse(ledger, out, "exceeds")
    out.carrierBefore, out.placeAfter = 200, 2200
    record(ledger, out, "verified", 200)
    local replay = assert(Receipts.fromRecords(Receipts.toRecords(ledger), SCOPE))
    totals(replay, 198, 200, 0, 0)
    local extra = unload(3, 0)
    extra.id = JOB .. "/4"
    refuse(replay, extra, "exceeds")
    local back = assert(Receipts.fromRecords(saved, SCOPE))
    out.kind, out.place = "giveBack", "silo"
    record(back, out, "verified", 200)
    refuse(back, extra, "exceeds")
    totals(back, -2, 0, 0, 0)
end)

--- Short station credits cannot leave spendable litres on an empty trailer, even after replay.
case("unloads and returns spend the full carrier loss", function()
    for _, kind in ipairs({ "unload", "giveBack" }) do -- bound: both outbound kinds
        local ledger = fresh()
        record(ledger, transfer({ carrierAfter = 300, placeAfter = 9700, tolerance = 1 }), "verified", 300)
        for i = 1, 3 do -- bound: three 100 litre movements
            local out = unload(400 - 100 * i, 300 - 100 * i)
            out.id, out.kind, out.tolerance = JOB .. "/" .. (i + 1), kind, 1
            out.place = kind == "giveBack" and "silo" or "mill"
            out.placeBefore = (kind == "giveBack" and 9700 or 2000) + 99 * (i - 1)
            out.placeAfter = out.placeBefore + 99
            record(ledger, out, "verified", 99)
        end
        local replay = assert(Receipts.fromRecords(Receipts.toRecords(ledger), SCOPE))
        local extra = unload(3, 0)
        extra.id, extra.tolerance = JOB .. "/5", 1
        for _, current in ipairs({ ledger, replay }) do -- bound: live ledger and saved replay
            totals(current, kind == "giveBack" and 3 or 300, kind == "unload" and 297 or 0, 3, 0)
            refuse(current, extra, "exceeds")
        end
    end
end)

case("a full destination accepts 3000 and the remaining 5000 arrive later", function()
    local ledger = loadedLedger()
    record(ledger, unload(8000, 5000), "verified", 3000)
    totals(ledger, 8000, 3000, 5000, 0)
    local later = unload(5000, 0)
    later.id, later.epoch, later.claimant = assert(Receipts.nextId(ledger, JOB)), 2, "other"
    expectEqual(later.id, "job-7/3", "second unload id")
    record(ledger, later, "verified", 5000)
    totals(ledger, 8000, 8000, 0, 0)
end)

case("a giveBack reduces net loads and leaves deliveries intact", function()
    local ledger = loadedLedger()
    record(ledger, unload(8000, 5000), "verified", 3000)
    local back = unload(5000, 0)
    back.kind, back.place, back.id = "giveBack", "silo", "job-7/3"
    record(ledger, back, "verified", 5000)
    totals(ledger, 3000, 3000, 0, 0)
end)

case("a selling point without stock gives an observed receipt", function()
    local ledger = loadedLedger()
    local sale = unload(8000, 125.5)
    sale.placeBefore, sale.placeAfter = nil, nil
    record(ledger, sale, "observed", 7874.5)
    totals(ledger, 8000, 7874.5, 125.5, 0)
    record(ledger, sale, "observed", 7874.5, "duplicate")
    refuse(ledger, unload(8000, 125.5), "conflict")
end)

case("the smaller change wins at both tolerance boundaries without rewriting evidence", function()
    local ledger = fresh()
    record(ledger, transfer({ placeAfter = 2002 }), "verified", 7998)
    local out = unload(8000, 5000)
    out.placeAfter = 5002
    record(ledger, out, "verified", 3000)
    totals(ledger, 7998, 3000, 4998, 0)
    expectEqual(Receipts.list(ledger)[2].carrierAfter, 5000, "actual remainder")
end)

case("mismatches are disputes only, including a place moving the wrong way", function()
    local ledger = fresh()
    local bad = transfer({ placeAfter = 2003 })
    record(ledger, bad, "mismatch", 0)
    record(ledger, bad, "mismatch", 0, "duplicate")
    totals(ledger, 0, 0, 0, 1)
    refuse(ledger, unload(8000, 0), "exceeds")
    local out = unload(8000, 0)
    out.placeAfter = 1000
    record(ledger, out, "mismatch", 0)
    totals(ledger, 0, 0, 0, 2)
    expectEqual(Receipts.nextId(ledger, JOB), "job-7/3", "dispute consumes id")
end)

case("no effect, tolerance-sized movement and wrong direction leave no receipt", function()
    local ledger = fresh()
    for _, after in ipairs({ 5, 6, 7, 0 }) do -- bound: four carrier readings
        refuse(ledger, transfer({ carrierBefore = 5, carrierAfter = after }), "no carrier effect")
    end
    refuse(ledger, unload(0, 100), "no carrier effect")
    record(ledger, transfer({ tolerance = 0, carrierAfter = 0.5, placeAfter = 9999.5 }), "verified", 0.5)
end)

case("duplicates and returned copies cannot change the stored receipt", function()
    local ledger = fresh()
    local given = transfer()
    local row = record(ledger, given, "verified", 8000)
    given.carrierAfter, row.state = 44, "mismatch"
    record(ledger, transfer(), "verified", 8000, "duplicate").quantity = 0
    Receipts.list(ledger, JOB)[1].place = "elsewhere"
    Receipts.toRecords(ledger).entries[1].carrierAfter = 0
    Receipts.totals(ledger, JOB).loaded = 0
    local expected = transfer({ state = "verified", quantity = 8000 })
    equalRecords(Receipts.toRecords(ledger), { scope = SCOPE, entries = { expected } })
    totals(ledger, 8000, 0, 8000, 0)
end)

case("the same id conflicts on each other caller field and on missing readings", function()
    local ledger = loadedLedger()
    local changed = { job = "new", epoch = 2, claimant = "other", kind = "unload", place = "east", cargo = "OATS",
        unit = "kg", tolerance = 1, carrier = "truck", carrierBefore = 5, carrierAfter = 12,
        placeBefore = 1, placeAfter = 0 }
    for key in pairs(transfer()) do -- bound: all 14 caller fields
        if key ~= "id" then
            refuse(ledger, transfer({ [key] = assert(changed[key]) }), "conflict")
            local missing = transfer()
            missing[key] = nil
            refuse(ledger, missing, "conflict")
        end
    end
    local without = transfer()
    without.placeBefore, without.placeAfter = nil, nil
    refuse(ledger, without, "conflict")
    record(ledger, transfer({ id = "job-7/2" }), "verified", 8000)
    totals(ledger, 16000, 0, 16000, 0)
end)

case("over-unload and excess giveBack are refused beyond tolerance and clamped at the boundary", function()
    for _, kind in ipairs({ "unload", "giveBack" }) do -- bound: two outbound kinds
        local ledger = loadedLedger()
        local excess = unload(8003, 0)
        excess.kind = kind
        refuse(ledger, excess, "exceeds")
        local edge = unload(8002, 0)
        edge.kind = kind
        record(ledger, edge, "verified", 8002)
        if kind == "unload" then
            totals(ledger, 8000, 8002, 0, 0)
        else
            totals(ledger, -2, 0, 0, 0)
        end
    end
end)

case("one cargo and unit per job also bind disputed transfers", function()
    local ledger = loadedLedger()
    refuse(ledger, transfer({ id = "other", unit = "kg" }), "unit and cargo")
    refuse(ledger, transfer({ id = "other", cargo = "OATS", placeAfter = 0 }), "unit and cargo")
    record(ledger, transfer({ id = "other", job = "b", unit = "kg", cargo = "OATS" }), "verified", 8000)
    totals(ledger, 8000, 0, 8000, 0, "b")
    refuse(ledger, transfer({ id = "bad", job = "b", cargo = "OATS" }), "unit and cargo")
end)

case("record order and decimal job numbers survive gaps, custom ids and reload", function()
    local ledger = fresh()
    local job = "a%./b"
    for _, id in ipairs({ "a%./b/19", "job-7/5", "a%./b/11", "other/77", "a%./b/20x" }) do -- bound: five ids
        record(ledger, transfer({ id = id, job = id == "job-7/5" and JOB or job }), "verified", 8000)
    end
    ledger = assert(Receipts.fromRecords(Receipts.toRecords(ledger), SCOPE))
    expectEqual(Receipts.nextId(ledger, job), "a%./b/20", "literal job prefix and carry")
    expectEqual(Receipts.nextId(ledger, JOB), "job-7/6", "independent sequence")
    expectEqual(#Receipts.list(ledger, "absent"), 0, "empty list")
    expectEqual(Receipts.list(ledger)[2].id, "job-7/5", "all in order")
    local filtered = Receipts.list(ledger, job)
    expectEqual(#filtered, 4, "filtered count")
    expectEqual(filtered[1].id, "a%./b/19", "first")
    expectEqual(filtered[2].id, "a%./b/11", "second")
    record(ledger, transfer({ id = "job-7/99999999999999999" }), "verified", 8000)
    expectEqual(Receipts.nextId(ledger, JOB), "job-7/100000000000000000", "exact suffix")
end)

case("reload preserves every state and replay after delivery is a duplicate", function()
    local ledger = loadedLedger()
    record(ledger, transfer({ id = "dispute", placeAfter = 0 }), "mismatch", 0)
    local sale = unload(8000, 0)
    sale.placeBefore, sale.placeAfter = nil, nil
    record(ledger, sale, "observed", 8000)
    local saved = assert(Receipts.toRecords(ledger))
    local loaded = assert(Receipts.fromRecords(saved, SCOPE))
    record(loaded, sale, "observed", 8000, "duplicate")
    record(loaded, transfer(), "verified", 8000, "duplicate")
    equalRecords(Receipts.toRecords(loaded), saved)
    saved.entries[1].carrierAfter = 0
    equalRecords(Receipts.toRecords(loaded), Receipts.toRecords(ledger))
    totals(loaded, 8000, 8000, 0, 1)
end)

local function saved()
    local ledger = loadedLedger()
    record(ledger, unload(8000, 0), "verified", 8000)
    return assert(Receipts.toRecords(ledger))
end

case("strict load refuses bad scope, shape, keys, gaps, duplicate ids and malformed rows", function()
    expectRefused("scope", Receipts.fromRecords(saved(), "other"))
    expectRefused("scope", Receipts.fromRecords(saved(), ""))
    expectRefused("plain table", Receipts.fromRecords(false, SCOPE))
    expectRefused("plain table", Receipts.fromRecords({ scope = SCOPE }, SCOPE))
    local records = saved()
    records.extra = true
    expectRefused("unknown records field", Receipts.fromRecords(records, SCOPE))
    records = saved()
    records.scope = nil
    expectRefused("scope", Receipts.fromRecords(records, SCOPE))
    for _, key in ipairs({ 0, 1.5, 4, "name" }) do -- bound: four non-list positions
        records = saved()
        records.entries[key] = records.entries[1]
        expectRefused("without gaps", Receipts.fromRecords(records, SCOPE))
    end
    records = saved()
    records.entries[1] = nil
    expectRefused("without gaps", Receipts.fromRecords(records, SCOPE))
    records = saved()
    records.entries[2] = records.entries[1]
    expectRefused("duplicate saved id", Receipts.fromRecords(records, SCOPE))
    records.entries[2] = false
    expectRefused("record 2: transfer", Receipts.fromRecords(records, SCOPE))
    records = saved()
    records.entries[2].extra = "unknown"
    expectRefused("unknown receipt field", Receipts.fromRecords(records, SCOPE))
    for key in pairs(saved().entries[1]) do -- bound: 16 saved fields
        records = saved()
        records.entries[1][key] = nil
        expectRefused("record 1", Receipts.fromRecords(records, SCOPE))
    end
end)

case("reload recomputes both derived fields and enforces custody in order", function()
    for key, value in pairs({ state = "observed", quantity = 7999 }) do -- bound: two derived fields
        local records = saved()
        records.entries[2][key] = value
        expectRefused("record 2: saved state or quantity", Receipts.fromRecords(records, SCOPE))
        expectEqual(records.entries[2][key], value, "input unchanged")
    end
    local records = saved()
    records.entries[1].carrierAfter = 8003
    expectRefused("saved state or quantity", Receipts.fromRecords(records, SCOPE))
    records = saved()
    records.entries[1], records.entries[2] = records.entries[2], records.entries[1]
    expectRefused("record 1: transfer exceeds", Receipts.fromRecords(records, SCOPE))
    records = saved()
    records.entries[2].unit = "kg"
    expectRefused("record 2: unit and cargo", Receipts.fromRecords(records, SCOPE))
end)

case("invalid numbers, text, kind, unknown fields and incomplete readings are refused", function()
    local ledger = fresh()
    local numbers = { "epoch", "carrierBefore", "carrierAfter", "placeBefore", "placeAfter", "tolerance" }
    for _, key in ipairs(numbers) do -- bound: six numeric fields
        for _, bad in ipairs({ 0 / 0, math.huge, -math.huge, -1, "1", false }) do -- bound: six invalid values
            refuse(ledger, transfer({ [key] = bad }), key .. " must be a finite")
        end
    end
    for _, epoch in ipairs({ 0, 1.5 }) do -- bound: two invalid epochs
        refuse(ledger, transfer({ epoch = epoch }), "positive whole")
    end
    for key, value in pairs(transfer()) do -- bound: 14 fields
        local missing = transfer()
        missing[key] = nil
        local optional = key == "placeBefore" or key == "placeAfter"
        refuse(ledger, missing, optional and "together" or key)
        if type(value) == "string" then
            refuse(ledger, transfer({ [key] = "" }), key)
            refuse(ledger, transfer({ [key] = 3 }), key)
        end
    end
    refuse(ledger, transfer({ kind = "sell" }), "kind")
    refuse(ledger, transfer({ quantity = 8000 }), "unknown receipt field")
    refuse(ledger, transfer({ state = "verified" }), "unknown receipt field")
    refuse(ledger, nil, "plain table")
    refuse(ledger, false, "plain table")
end)

case("arithmetic uses floats and refuses overflowing totals", function()
    local ledger = fresh()
    local large = transfer({ carrierAfter = 1e308, placeBefore = 1e308, placeAfter = 0 })
    record(ledger, large, "verified", 1e308)
    large.id = "job-7/2"
    refuse(ledger, large, "finite")
    totals(ledger, 1e308, 0, 1e308, 0)
    -- Each credited giveBack fits the tolerance, but their sum must not make net loads infinite.
    local back = transfer({ kind = "giveBack", carrierBefore = 1.5e308, carrierAfter = 0,
        placeBefore = 0, placeAfter = 1e308, tolerance = 1e308 })
    for index = 2, 3 do -- bound: two finite adjustments
        back.id = JOB .. "/" .. index
        record(ledger, back, "verified", 1e308)
    end
    back.id = "job-7/4"
    refuse(ledger, back, "finite")
    totals(ledger, -1e308, 0, 0, 0)
    if math.type then
        local most = math.maxinteger
        local given = transfer({ carrierAfter = most, placeBefore = most, placeAfter = 512, epoch = most })
        local other = fresh()
        local row = record(other, given, "verified", most + 0.0)
        expectEqual(math.type(row.quantity), "float", "quantity type")
        given.epoch = most - 1
        refuse(other, given, "conflict")
        given.epoch, given.carrierAfter = most, most - 1
        refuse(other, given, "conflict")
    end
end)

case("metatables are refused before reading ledger, transfer, save, list or row", function()
    local ledger = fresh()
    Spec.expectTableRefusals(Receipts, {
        new = { SCOPE, tables = { 1 } },
        nextId = { ledger, JOB, tables = { 1, 2 } },
        record = { ledger, transfer(), tables = { 1, 2 } },
        totals = { ledger, JOB, tables = { 1, 2 } },
        list = { ledger, JOB, tables = { 1, 2 } },
        toRecords = { ledger, tables = { 1 } },
        fromRecords = { saved(), SCOPE, tables = { 1, 2 } },
    })
    local function raise() error("metamethod ran") end
    local meta = { __index = raise, __pairs = raise, __tostring = raise, __metatable = false }
    local hidden = setmetatable({}, meta)
    refuse(ledger, setmetatable(transfer(), meta), "metatable")
    refuse(ledger, transfer({ [hidden] = true }), "unknown receipt field")
    refuse(ledger, transfer({ id = hidden }), "id")
    local records = saved()
    setmetatable(records.entries, meta)
    expectRefused("records entries must be a plain", Receipts.fromRecords(records, SCOPE))
    records = saved()
    setmetatable(records.entries[2], meta)
    expectRefused("record 2: transfer must be a plain", Receipts.fromRecords(records, SCOPE))
    expectRefused("records must be a plain", Receipts.fromRecords(setmetatable(saved(), meta), SCOPE))
end)

case("receipt 10000 fits, duplicates still work and receipt 10001 is refused", function()
    local ledger = fresh()
    local given = transfer()
    for index = 1, 10000 do -- bound: ledger capacity
        given.id = JOB .. "/" .. index
        local row, result = Receipts.record(ledger, given)
        expectEqual(result, "new", "receipt " .. index)
        expectEqual(row.quantity, 8000, "quantity")
    end
    record(ledger, given, "verified", 8000, "duplicate")
    given.id = assert(Receipts.nextId(ledger, JOB))
    expectEqual(given.id, "job-7/10001", "next after capacity")
    refuse(ledger, given, "limit of 10000")
    totals(ledger, 80000000, 0, 80000000, 0)
    local records = assert(Receipts.toRecords(ledger))
    local loaded = assert(Receipts.fromRecords(records, SCOPE))
    totals(loaded, 80000000, 0, 80000000, 0)
    records.entries[10001] = transfer({ id = given.id, quantity = 8000, state = "verified" })
    expectRefused("too many saved receipts", Receipts.fromRecords(records, SCOPE))
end)

Spec.run()

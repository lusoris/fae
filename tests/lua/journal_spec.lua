-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/fae/Journal.lua, run outside the game.
-- usage: lua5.1 journal_spec.lua <path to Journal.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused
local Journal = dofile(arg[1])

local SCOPE = "save-3"

--- Return a request for 18000 l of wheat from the north silo, with any field replaced by `changes`.
local function request(id, changes)
    local entry = { id = id or "op-1", operation = "unload", payload = { source = "silo-north", fill = "WHEAT" },
        expect = { quantity = 18000, unit = "l", tolerance = 5 } }
    for key, value in pairs(changes or {}) do -- bound: fields of one change set
        entry[key] = value
    end
    return entry
end

--- Return a journal of SCOPE holding request "op-1" in the given state ("requested", "accepted" or "rejected").
local function journalWith(state)
    local journal = assert(Journal.new(SCOPE))
    assert(Journal.request(journal, request()))
    if state == "accepted" then
        assert(Journal.accept(journal, "op-1"))
    elseif state == "rejected" then
        assert(Journal.reject(journal, "op-1"))
    end
    return journal
end

local function observe(journal, change, coherent, concurrent)
    return Journal.observe(journal, "op-1",
        { change = change, unit = "l", coherent = coherent, concurrent = concurrent })
end

case("new needs the save or session scope", function()
    expectRefused("scope must name the save or session", Journal.new(""))
    expectRefused("scope must name the save or session", Journal.new(nil))
    expectEqual(assert(Journal.new(SCOPE)).scope, SCOPE, "scope")
end)

case("request records a new entry as requested", function()
    local journal = assert(Journal.new(SCOPE))
    expectEqual(Journal.request(journal, request()), "requested", "new entry")
    expectEqual(Journal.state(journal, "op-1"), "requested", "stored state")
end)

case("the same id with the same request is an idempotent duplicate (VS07)", function()
    local journal = journalWith("accepted")
    expectEqual(Journal.request(journal, request()), "accepted", "duplicate returns the stored state")
    expectEqual(Journal.state(journal, "op-1"), "accepted", "state kept")
    expectEqual(#assert(Journal.toRecords(journal)).entries, 1, "one entry")
end)

case("the same id with another payload, operation or expected effect is a conflict (VS07)", function()
    local journal = journalWith("accepted")
    local others = {
        { payload = { source = "silo-south", fill = "WHEAT" } },
        { payload = { source = "silo-north", fill = "WHEAT", extra = true } },
        { payload = { source = "silo-north" } },
        { operation = "load" },
        { expect = { quantity = 17000, unit = "l", tolerance = 5 } },
        { expect = { quantity = 18000, unit = "kg", tolerance = 5 } },
        { expect = { quantity = 18000, unit = "l", tolerance = 6 } },
    }
    for _, changes in ipairs(others) do -- bound: seven changed requests
        expectRefused("conflict: id op-1 was requested with another payload",
            Journal.request(journal, request(nil, changes)))
    end
    expectEqual(Journal.state(journal, "op-1"), "accepted", "the first request stays")
end)

case("request refuses a malformed entry or journal", function()
    local journal = assert(Journal.new(SCOPE))
    local wide = {}
    for index = 1, 33 do -- bound: 33 fields
        wide["f" .. index] = index
    end
    local malformed = {
        { { id = "" }, "entry id must be a non-empty string" },
        { { operation = "" }, "entry operation must be a non-empty string" },
        { { payload = "silo" }, "payload must be a table" },
        { { payload = { source = print } }, "payload field source must be a named text, finite number or boolean" },
        { { payload = { [1] = "silo" } }, "payload field 1 must be a named text" },
        { { payload = { amount = 0 / 0 } }, "payload field amount must be" },
        { { payload = wide }, "payload has more than 32 fields" },
        { { expect = { quantity = 0, unit = "l", tolerance = 0 } },
            "expected quantity must be a finite number above zero" },
        { { expect = { quantity = math.huge, unit = "l", tolerance = 0 } }, "expected quantity must be" },
        { { expect = { quantity = 10, unit = "", tolerance = 0 } }, "expected unit must be a non-empty string" },
        { { expect = { quantity = 10, unit = "l", tolerance = -1 } }, "tolerance must be a finite number from zero" },
        { { expect = { quantity = 10, unit = "l", tolerance = 10 } }, "to below the expected quantity" },
    }
    for _, entry in ipairs(malformed) do -- bound: twelve malformed requests
        expectRefused(entry[2], Journal.request(journal, request(nil, entry[1])))
    end
    expectRefused("entry id must be a non-empty string", Journal.request(journal, "op-1"))
    expectRefused("not a journal", Journal.request({}, request()))
end)

case("request takes tolerance zero, tolerance just below the quantity and 32 payload fields", function()
    local journal = assert(Journal.new(SCOPE))
    local full = {}
    for index = 1, 32 do -- bound: 32 fields
        full["f" .. index] = index
    end
    expectEqual(Journal.request(journal, request("a", { expect = { quantity = 10, unit = "l", tolerance = 0 } })),
        "requested", "tolerance zero")
    expectEqual(Journal.request(journal, request("b", { expect = { quantity = 10, unit = "l", tolerance = 9.99 } })),
        "requested", "tolerance just below")
    expectEqual(Journal.request(journal, request("c", { payload = full })), "requested", "32 fields")
end)

case("accept and reject answer a requested entry only", function()
    local journal = journalWith("accepted")
    expectEqual(Journal.state(journal, "op-1"), "accepted", "accepted")
    expectRefused("entry op-1 is accepted, not requested", Journal.accept(journal, "op-1"))
    expectRefused("entry op-1 is accepted, not requested", Journal.reject(journal, "op-1"))
    expectEqual(Journal.state(journalWith("rejected"), "op-1"), "rejected", "rejected")
end)

case("an accepted command is not an effect: it may not be repeated", function()
    local repeatable, reason = Journal.mayRepeat(journalWith("accepted"), "op-1")
    expectEqual(repeatable, false, "repeat")
    expectEqual(reason, "entry op-1 is accepted: reconcile it from observation; an uncertain commit is never repeated",
        "reason")
end)

case("no observed change leaves the entry as it was: a lost acknowledgement is not a failure", function()
    local journal = journalWith("requested")
    expectEqual(observe(journal, 0, true), "requested", "no change")
    expectEqual(observe(journal, 5, true), "requested", "a change within the tolerance")
    expectEqual(observe(journal, -5, true), "requested", "a negative change within the tolerance")
    expectEqual(Journal.mayRepeat(journal, "op-1"), false, "no repeat")
end)

case("the expected change in a coherent capture verifies the entry", function()
    local journal = journalWith("accepted")
    expectEqual(observe(journal, 18003, true), "verified", "verified")
    local repeatable, reason = Journal.mayRepeat(journal, "op-1")
    expectEqual(repeatable, false, "repeat")
    expectEqual(reason, "entry op-1 already took effect", "reason")
end)

case("the expected change without a coherent capture is only effect_observed until a coherent one", function()
    local journal = journalWith("accepted")
    expectEqual(observe(journal, 18000, false), "effect_observed", "not coherent")
    expectEqual(Journal.mayRepeat(journal, "op-1"), false, "no repeat")
    expectEqual(observe(journal, 18000, true), "verified", "coherent")
end)

case("a smaller change is partial and a later full observation completes it", function()
    local journal = journalWith("accepted")
    expectEqual(observe(journal, 9000, true), "partial", "partial")
    expectEqual(Journal.mayRepeat(journal, "op-1"), false, "no repeat of a partial")
    expectEqual(observe(journal, 18000, true), "verified", "completed")
end)

case("a concurrent change, the wrong direction or more than expected make the entry ambiguous", function()
    for _, observation in ipairs({ { 18000, true }, { -6 }, { 18006 } }) do -- bound: three observations
        local journal = journalWith("accepted")
        expectEqual(observe(journal, observation[1], true, observation[2]), "ambiguous", "change " .. observation[1])
        local repeatable, reason = Journal.mayRepeat(journal, "op-1")
        expectEqual(repeatable, false, "repeat")
        expectEqual(reason, "entry op-1 is ambiguous: reconcile it from observation; an uncertain commit is never " ..
            "repeated", "reason")
    end
end)

case("a concurrent change makes the entry ambiguous even when the quantity did not move", function()
    expectEqual(observe(journalWith("accepted"), 0, true, true), "ambiguous", "no net change")
end)

case("a later observation replaces an earlier one until the entry is verified", function()
    local journal = journalWith("accepted")
    expectEqual(observe(journal, 18000, false), "effect_observed", "full, not coherent")
    expectEqual(observe(journal, 9000, true), "partial", "a coherent capture shows less")
    expectEqual(observe(journal, 18000, true, true), "ambiguous", "another actor")
    expectEqual(observe(journal, 18000, true), "verified", "a clean capture")
end)

case("observe refuses a coherent or concurrent flag that is not a boolean", function()
    local journal = journalWith("accepted")
    for _, bad in ipairs({ "false", 0 }) do -- bound: two values
        expectRefused("observed coherent and concurrent must be true, false or absent", observe(journal, 18000, bad))
        expectRefused("observed coherent and concurrent must be true, false or absent",
            observe(journal, 18000, true, bad))
    end
    expectEqual(Journal.state(journal, "op-1"), "accepted", "state kept")
    expectEqual(observe(journal, 18000), "effect_observed", "both absent")
end)

case("the journal keeps and saves copies of a payload", function()
    local journal = assert(Journal.new(SCOPE))
    local entry = request()
    assert(Journal.request(journal, entry))
    entry.payload.fill = "BARLEY"
    expectEqual(Journal.request(journal, request()), "requested", "the caller's table is not the stored one")
    assert(Journal.toRecords(journal)).entries[1].payload.fill = "BARLEY"
    expectEqual(Journal.request(journal, request()), "requested", "the saved table is not the stored one")
end)

case("tolerance boundaries: quantity less tolerance is the full effect, the tolerance itself is no effect", function()
    expectEqual(observe(journalWith("accepted"), 17995, true), "verified", "quantity less tolerance")
    expectEqual(observe(journalWith("accepted"), 17994.9, true), "partial", "just below")
    expectEqual(observe(journalWith("accepted"), 18005, true), "verified", "quantity plus tolerance")
    expectEqual(observe(journalWith("accepted"), 5.1, true), "partial", "just above the tolerance")
end)

case("an observation in another unit is refused: volume and mass are not equated", function()
    local journal = journalWith("accepted")
    expectRefused("observed unit kg is not the expected unit l; litres of different materials, volume and mass",
        Journal.observe(journal, "op-1", { change = 18000, unit = "kg", coherent = true }))
    expectEqual(Journal.state(journal, "op-1"), "accepted", "state kept")
end)

case("observe refuses a malformed observation and a verified entry", function()
    local journal = journalWith("accepted")
    for _, bad in ipairs({ 0 / 0, math.huge, "18000" }) do -- bound: three values
        expectRefused("observed change must be a finite number", observe(journal, bad, true))
    end
    expectRefused("observed change must be a finite number", Journal.observe(journal, "op-1", nil))
    expectEqual(observe(journal, 18000, true), "verified", "verified")
    expectRefused("entry op-1 is verified and takes no more observations", observe(journal, 18000, true))
end)

case("a rejected command may be repeated under a new id, unless its effect shows up after all", function()
    local journal = journalWith("rejected")
    expectEqual(Journal.mayRepeat(journal, "op-1"), true, "rejected")
    expectEqual(observe(journal, 0, true), "rejected", "no effect keeps the rejection")
    expectEqual(observe(journal, 18000, true), "verified", "an effect after the refusal")
    expectEqual(Journal.mayRepeat(journal, "op-1"), false, "no repeat once it took effect")
end)

case("state, accept, reject, observe and mayRepeat refuse an unknown id or a bad journal", function()
    local journal = journalWith("requested")
    expectRefused("no entry op-9", Journal.state(journal, "op-9"))
    expectRefused("no entry op-9", Journal.accept(journal, "op-9"))
    expectRefused("no entry op-9", Journal.reject(journal, "op-9"))
    expectRefused("no entry op-9", Journal.observe(journal, "op-9", { change = 1, unit = "l" }))
    expectRefused("no entry op-9", Journal.mayRepeat(journal, "op-9"))
    expectRefused("not a journal", Journal.state(nil, "op-1"))
    expectRefused("not a journal", Journal.toRecords({ entries = {} }))
end)

case("toRecords saves every entry sorted by id with its request and state", function()
    local journal = journalWith("accepted")
    assert(Journal.request(journal, request("op-0", { operation = "load" })))
    local records = assert(Journal.toRecords(journal))
    expectEqual(records.scope, SCOPE, "scope")
    expectEqual(#records.entries, 2, "entries")
    expectEqual(records.entries[1].id .. " " .. records.entries[1].state, "op-0 requested", "first entry")
    local saved = records.entries[2]
    expectEqual(saved.id .. " " .. saved.state .. " " .. saved.operation, "op-1 accepted unload", "second entry")
    expectEqual(saved.payload.source .. " " .. saved.payload.fill, "silo-north WHEAT", "payload")
    expectEqual(string.format("%g %s %g", saved.expect.quantity, saved.expect.unit, saved.expect.tolerance),
        "18000 l 5", "expect")
    local many = assert(Journal.new(SCOPE))
    for index = 40, 11, -1 do -- bound: thirty requests
        assert(Journal.request(many, request("op-" .. index)))
    end
    for index, entry in ipairs(assert(Journal.toRecords(many)).entries) do -- bound: thirty entries
        expectEqual(entry.id, "op-" .. (index + 10), "sorted id")
    end
end)

case("fromRecords loads requested and accepted entries as ambiguous, so nothing resumes after a reload", function()
    local journal = journalWith("accepted")
    assert(Journal.request(journal, request("op-0")))
    assert(Journal.request(journal, request("op-2")))
    assert(Journal.reject(journal, "op-2"))
    assert(Journal.request(journal, request("op-3")))
    assert(Journal.observe(journal, "op-3", { change = 18000, unit = "l", coherent = true }))
    local loaded = assert(Journal.fromRecords(assert(Journal.toRecords(journal)), SCOPE))
    local expected = { ["op-0"] = "ambiguous", ["op-1"] = "ambiguous", ["op-2"] = "rejected", ["op-3"] = "verified" }
    for id, state in pairs(expected) do -- bound: four entries
        expectEqual(Journal.state(loaded, id), state, id)
    end
    expectEqual(Journal.mayRepeat(loaded, "op-1"), false, "no repeat after the reload")
end)

case("effect_observed, partial and ambiguous entries keep their state over a reload", function()
    local journal = assert(Journal.new(SCOPE))
    local observations = {
        effect_observed = { change = 18000, unit = "l" },
        partial = { change = 9000, unit = "l", coherent = true },
        ambiguous = { change = 18000, unit = "l", concurrent = true },
    }
    for state, observed in pairs(observations) do -- bound: three states
        assert(Journal.request(journal, request(state)))
        expectEqual(Journal.observe(journal, state, observed), state, "before the save")
    end
    local loaded = assert(Journal.fromRecords(assert(Journal.toRecords(journal)), SCOPE))
    for state in pairs(observations) do -- bound: three states
        expectEqual(Journal.state(loaded, state), state, "after the reload")
        expectEqual(Journal.mayRepeat(loaded, state), false, state .. " repeat")
    end
end)

case("fromRecords refuses a damaged entries list instead of dropping its entries", function()
    local first, second = request("op-1"), request("op-2")
    first.state, second.state = "accepted", "accepted"
    local damaged = {
        ["an entry outside a list"] = first,
        ["a named key"] = { op = first },
        ["index 0"] = { [0] = first },
        ["index 2 only"] = { [2] = first },
        ["a gap"] = { first, nil, second },
        ["an extra named key"] = { first, op = second },
        ["a broken index"] = { first, [1.5] = second },
    }
    for name, entries in pairs(damaged) do -- bound: seven lists
        local journal, reason = Journal.fromRecords({ scope = SCOPE, entries = entries }, SCOPE)
        expectEqual(journal, nil, name)
        expectEqual(string.find(reason, "records entries must be a list indexed 1 to n, entry ", 1, true), 1, name)
    end
end)

case("a reloaded journal still treats a repeated id as a duplicate or a conflict", function()
    local loaded = assert(Journal.fromRecords(assert(Journal.toRecords(journalWith("accepted"))), SCOPE))
    expectEqual(Journal.request(loaded, request()), "ambiguous", "duplicate")
    expectRefused("conflict: id op-1", Journal.request(loaded, request(nil, { operation = "load" })))
end)

case("fromRecords refuses another scope, a bad state, a malformed or twice-saved entry", function()
    local records = assert(Journal.toRecords(journalWith("accepted")))
    expectRefused("records belong to scope save-3, not save-4; a journal is never carried into another save",
        Journal.fromRecords(records, "save-4"))
    expectRefused("scope must name the save or session", Journal.fromRecords(records, ""))
    expectRefused("records must be a table with an entries list", Journal.fromRecords({ scope = SCOPE }, SCOPE))
    local saved = records.entries[1]
    local function load(entries)
        return Journal.fromRecords({ scope = SCOPE, entries = entries }, SCOPE)
    end
    expectRefused("record 2: id op-1 is saved twice", load({ saved, saved }))
    local unknown = request()
    unknown.state = "finished"
    expectRefused("record 1: state must be one of the journal states", load({ unknown }))
    local malformed = request(nil, { operation = "" })
    malformed.state = "accepted"
    expectRefused("record 1: entry operation must be a non-empty string", load({ malformed }))
end)

--- Return two tables whose field reads, tostring and concatenation raise; the second also hides its metatable.
local function hostileTables()
    local function raise() error("field read") end
    return {
        setmetatable({}, { __index = raise, __tostring = raise, __concat = raise }),
        setmetatable({}, { __index = raise, __tostring = raise, __concat = raise, __metatable = false }),
    }
end

case("every journal function refuses metatables on each table argument", function()
    local journal = journalWith("accepted")
    local rows = {
        new = { tables = { 1 }, SCOPE },
        request = { tables = { 1, 2 }, journal, request() },
        state = { tables = { 1, 2 }, journal, "op-1" },
        accept = { tables = { 1, 2 }, journal, "op-1" },
        reject = { tables = { 1, 2 }, journal, "op-1" },
        observe = { tables = { 1, 2, 3 }, journal, "op-1", { change = 18000, unit = "l", coherent = true } },
        mayRepeat = { tables = { 1, 2 }, journal, "op-1" },
        toRecords = { tables = { 1 }, journal },
        fromRecords = { tables = { 1, 2 }, { scope = SCOPE, entries = {} }, SCOPE },
    }
    -- A real journal still has the private marker after a caller adds a metatable.
    local marked = setmetatable(journalWith("accepted"), {
        __index = function() error("field read") end, __metatable = false,
    })
    Spec.expectTableRefusals(Journal, rows, { [journal] = marked })
    expectEqual(Journal.state(journal, "op-1"), "accepted", "state kept")
end)

case("a nested table with a metatable is refused without reading it", function()
    for _, hostile in ipairs(hostileTables()) do -- bound: two tables
        local journal = assert(Journal.new(SCOPE))
        expectRefused("entry expect must be a plain table without a metatable",
            Journal.request(journal, request(nil, { expect = hostile })))
        expectRefused("payload must be a plain table without a metatable",
            Journal.request(journal, request(nil, { payload = hostile })))
        expectRefused("record 1 must be a plain table without a metatable",
            Journal.fromRecords({ scope = SCOPE, entries = { hostile } }, SCOPE))
    end
end)

case("a table used as an id, payload key, unit or scope is named by its type", function()
    for _, hostile in ipairs(hostileTables()) do -- bound: two tables
        local journal = journalWith("accepted")
        expectRefused("no entry a table", Journal.state(journal, hostile))
        expectRefused("payload field a table must be a named text",
            Journal.request(journal, request("op-2", { payload = { [hostile] = 1 } })))
        expectRefused("observed unit a table is not the expected unit l",
            Journal.observe(journal, "op-1", { change = 18000, unit = hostile }))
        expectRefused("records belong to scope a table, not save-3",
            Journal.fromRecords({ scope = hostile, entries = {} }, SCOPE))
        expectRefused("records entries must be a list indexed 1 to n, entry 1 is missing",
            Journal.fromRecords({ scope = SCOPE, entries = { [hostile] = {} } }, SCOPE))
    end
end)

case("a saved entries list with a metatable is refused, never loaded as an empty journal", function()
    local records = assert(Journal.toRecords(journalWith("accepted")))
    records.entries = setmetatable({}, { __index = records.entries })
    expectRefused("records entries must be a plain table without a metatable", Journal.fromRecords(records, SCOPE))
end)

case("Journal integer limits match float inputs", function()
    local function expected(quantity, tolerance)
        return request(nil, { expect = { quantity = quantity, unit = "l", tolerance = tolerance } })
    end
    local function observing(call, quantity, tolerance, change)
        local journal = assert(Journal.new(SCOPE))
        local state, reason = Journal.request(journal, expected(quantity, tolerance))
        if state == nil then
            return nil, reason
        end
        return call(journal, "op-1", { change = change, unit = "l", coherent = true })
    end
    local function loading(call, quantity, tolerance)
        local record = expected(quantity, tolerance)
        record.state = "accepted"
        local loaded, reason = call({ scope = SCOPE, entries = { record } }, SCOPE)
        if loaded == nil then
            return nil, reason
        end
        return Journal.state(loaded, "op-1")
    end
    local journal = journalWith("requested")
    Spec.expectIntegerLimits(Journal, {
        new = { args = { SCOPE }, numbers = {} },
        request = { args = { 18000, 5, 1 }, numbers = { 1, 2, 3 }, result = "string",
            invoke = function(call, quantity, tolerance, amount)
                local entry = expected(quantity, tolerance)
                entry.payload.amount = amount
                return call(assert(Journal.new(SCOPE)), entry)
            end },
        state = { args = { journal, "op-1" }, numbers = {} },
        accept = { args = { journal, "op-1" }, numbers = {} },
        reject = { args = { journal, "op-1" }, numbers = {} },
        observe = { args = { 18000, 5, 18000 }, numbers = { 1, 2, 3 }, result = "string", invoke = observing },
        mayRepeat = { args = { journal, "op-1" }, numbers = {} },
        toRecords = { args = { journal }, numbers = {} },
        fromRecords = { args = { 18000, 5 }, numbers = { 1, 2 }, result = "string", invoke = loading },
    })
end)

case("quantity, tolerance and change at the integer limits do not wrap", function()
    if not math.type then
        return -- Lua 5.1 and LuaJIT have no integer subtype.
    end
    local journal = assert(Journal.new(SCOPE))
    local large = { quantity = math.maxinteger, unit = "l", tolerance = 1 }
    expectEqual(Journal.request(journal, request(nil, { expect = large })), "requested", "largest quantity")
    local asFloat = { quantity = math.maxinteger + 0.0, unit = "l", tolerance = 1.0 }
    expectEqual(Journal.request(journal, request(nil, { expect = asFloat })), "requested", "duplicate with floats")
    expectEqual(observe(journal, 5, true), "partial", "a small part of the largest quantity")
    expectEqual(observe(journalWith("accepted"), math.mininteger, true), "ambiguous", "largest negative change")
    local rounded = { quantity = math.maxinteger, unit = "l", tolerance = math.maxinteger - 1 }
    expectRefused("to below the expected quantity", Journal.request(journal, request("op-2", { expect = rounded })))
end)

Spec.run()

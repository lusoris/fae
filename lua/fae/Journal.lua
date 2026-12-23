-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Operation journal for the fae mod (work package P04, issue 146, acceptance case VS07).
--
-- The journal mirrors what the game actually did with each operation fae asked
-- for; it is never an inventory of its own
-- (handoff/evidence/recovered-early/20-operation-and-authority-contract.md,
-- "Physical material custody"). Each entry has one of the contract's states:
--
--   requested        fae asked for the operation
--   accepted         the game took the command; an accepted command is not an
--                    effect
--   rejected         the game refused the command, so it took no effect
--   effect_observed  the expected effect was seen, but not in a coherent
--                    before-and-after capture
--   verified         the expected effect was seen in a coherent capture
--   partial          less than the expected effect was seen
--   ambiguous        the effect cannot be attributed: other actors changed the
--                    same quantity, it moved the wrong way or by more than
--                    expected, or the entry was in flight at a save
--
-- VS07 follows: a request repeated with the same id and payload is the same
-- entry (an idempotent duplicate); the same id with another payload is a
-- conflict. A lost acknowledgement is not proof of failure, so an observation
-- with no effect leaves the entry as it was, unless other actors changed the
-- same quantity meanwhile: then nothing can be told and the entry is ambiguous.
-- Repeating an effect under a new id is right only after the game rejected the
-- first request: an uncertain commit is reconciled from observation, never
-- blindly repeated. `mayRepeat` answers that question; `request` cannot tell
-- that a new id means the same effect, so the caller must ask first. The
-- journal never corrects stock and never invents an event.
--
-- An expected effect is a quantity in one unit with a tolerance. An observed
-- change in another unit is refused: litres of different materials, volume and
-- mass are not equated. Not known until a P01 game probe: the units the game
-- reports for each quantity, their quantisation and so the tolerance to use,
-- and the save generation the scope should name.
--
-- Entries are deduplicated within one scope, the save or session they belong
-- to. Loading refuses records of another scope and turns every entry that was
-- requested or accepted at the save into an ambiguous one: no operation is
-- resumed after a reload. A damaged saved list (a gap, a named key) is refused
-- whole, since a dropped entry could be repeated. The journal drops no entry by
-- itself and sets no limit on their number, so it grows with every request of
-- the scope.
--
-- Every function returns a result or `nil` plus a reason and never raises. A
-- table argument, or a table inside one, that has a metatable is refused before
-- a field is read, since reading it could run code. Quantities, tolerances and
-- changes are compared as floats, so Lua 5.4 integers do not wrap. Payload
-- numbers are kept and compared as given; Lua takes 1 and 1.0 as equal. A
-- journal is a plain table made by `new` or `fromRecords`; its fields are this
-- module's own.
--
-- The module touches no game API, so it runs under Lua 5.1, LuaJIT and Lua 5.4
-- outside the game. Loaded with `source()` it defines the global `FaeJournal`;
-- loaded with `dofile` it also returns the table.

local Journal = {}

--- Private key that marks a journal made by Journal.new.
local JOURNAL = {}
--- States an observation may move an entry out of. A rejected entry is one of them: an effect seen after a refusal
-- makes the entry ambiguous or better, so it is not repeated.
local OBSERVABLE = { requested = true, accepted = true, rejected = true, effect_observed = true, partial = true,
    ambiguous = true }
--- States a saved entry may have; in-flight ones load as ambiguous.
local SAVED_STATES = { requested = "ambiguous", accepted = "ambiguous", rejected = "rejected",
    effect_observed = "effect_observed", verified = "verified", partial = "partial", ambiguous = "ambiguous" }
--- Largest number of payload fields one entry carries.
local MAX_PAYLOAD_FIELDS = 32

local function isText(value)
    return type(value) == "string" and value ~= ""
end

local function isFinite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

--- Return a finite number as a float, or nil for anything else.
local function finite(value)
    if not isFinite(value) then
        return nil
    end
    return value + 0.0
end

--- Refuse a table with a metatable without reading a field; nil for any other value.
local function metatableProblem(value, what)
    if type(value) == "table" and getmetatable(value) ~= nil then
        return what .. " must be a plain table without a metatable"
    end
    return nil
end

--- Return a caller's value as text for a reason; a table or userdata only by its type, as tostring could raise.
local function shown(value)
    local kind = type(value)
    if kind == "table" or kind == "userdata" then
        return "a " .. kind
    end
    return tostring(value)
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

--- Make an empty journal for one save or session `scope`, or return nil and the reason.
function Journal.new(scope)
    if not isText(scope) then
        return nil, "scope must name the save or session as a non-empty string"
    end
    return { [JOURNAL] = true, scope = scope, entries = {} }
end

local function journalProblem(journal)
    local problem = metatableProblem(journal, "journal")
    if problem ~= nil then
        return problem
    end
    if type(journal) ~= "table" or journal[JOURNAL] ~= true then
        return "not a journal: make one with FaeJournal.new"
    end
    return nil
end

--- Copy a flat payload of text, number and boolean fields; return the copy, or nil and the reason.
local function copyPayload(payload)
    local problem = metatableProblem(payload, "payload")
    if problem ~= nil then
        return nil, problem
    end
    if type(payload) ~= "table" then
        return nil, "payload must be a table"
    end
    local copy, count = {}, 0
    for key, value in pairs(payload) do -- bound: MAX_PAYLOAD_FIELDS fields, checked below
        count = count + 1
        if count > MAX_PAYLOAD_FIELDS then
            return nil, "payload has more than " .. MAX_PAYLOAD_FIELDS .. " fields"
        end
        local kind = type(value)
        if type(key) ~= "string" or (kind ~= "string" and kind ~= "boolean" and not isFinite(value)) then
            return nil, "payload field " .. shown(key) .. " must be a named text, finite number or boolean"
        end
        copy[key] = value
    end
    return copy
end

--- Check an entry's id and operation; nil when they fit, else the reason.
local function entryProblem(entry)
    local problem = metatableProblem(entry, "entry")
    if problem ~= nil then
        return problem
    end
    if type(entry) ~= "table" or not isText(entry.id) then
        return "entry id must be a non-empty string"
    end
    if not isText(entry.operation) then
        return "entry operation must be a non-empty string"
    end
    return nil
end

--- Copy an expected effect `{ quantity, unit, tolerance }` with both numbers as floats; return the copy, or nil and
-- the reason.
local function copyExpect(given)
    local problem = metatableProblem(given, "entry expect")
    if problem ~= nil then
        return nil, problem
    end
    if type(given) ~= "table" then
        return nil, "expected quantity must be a finite number above zero"
    end
    local expect = { quantity = finite(given.quantity), unit = given.unit, tolerance = finite(given.tolerance) }
    if expect.quantity == nil or expect.quantity <= 0 then
        return nil, "expected quantity must be a finite number above zero"
    end
    if not isText(expect.unit) then
        return nil, "expected unit must be a non-empty string"
    end
    if expect.tolerance == nil or expect.tolerance < 0 or expect.tolerance >= expect.quantity then
        return nil, "tolerance must be a finite number from zero to below the expected quantity"
    end
    return expect
end

--- Report whether two stored requests carry the same operation, payload and expected effect.
local function samePayload(a, b)
    if a.operation ~= b.operation or a.unit ~= b.unit or a.quantity ~= b.quantity or a.tolerance ~= b.tolerance then
        return false
    end
    for key, value in pairs(a.payload) do -- bound: MAX_PAYLOAD_FIELDS fields
        if b.payload[key] ~= value then
            return false
        end
    end
    for key in pairs(b.payload) do -- bound: MAX_PAYLOAD_FIELDS fields
        if a.payload[key] == nil then
            return false
        end
    end
    return true
end

--- Record a request `{ id, operation, payload, expect = { quantity, unit, tolerance } }`. Returns the entry's state:
-- "requested" for a new id, the stored state for the same id with the same request (an idempotent duplicate), or nil
-- and the reason, including the same id with another request (a conflict).
function Journal.request(journal, entry)
    local problem = journalProblem(journal) or entryProblem(entry)
    if problem ~= nil then
        return nil, problem
    end
    local expect, expectProblem = copyExpect(entry.expect)
    if expect == nil then
        return nil, expectProblem
    end
    local payload, payloadProblem = copyPayload(entry.payload)
    if payload == nil then
        return nil, payloadProblem
    end
    local stored = { id = entry.id, operation = entry.operation, payload = payload, quantity = expect.quantity,
        unit = expect.unit, tolerance = expect.tolerance, state = "requested" }
    local earlier = journal.entries[entry.id]
    if earlier ~= nil then
        if not samePayload(earlier, stored) then
            return nil, "conflict: id " .. entry.id .. " was requested with another payload"
        end
        return earlier.state
    end
    journal.entries[entry.id] = stored
    return stored.state
end

--- Return the entry with `id`, or nil and the reason.
local function find(journal, id)
    local problem = journalProblem(journal)
    if problem ~= nil then
        return nil, problem
    end
    local entry = journal.entries[id]
    if entry == nil then
        return nil, "no entry " .. shown(id)
    end
    return entry
end

--- Return the state of entry `id`, or nil and the reason.
function Journal.state(journal, id)
    local entry, problem = find(journal, id)
    if entry == nil then
        return nil, problem
    end
    return entry.state
end

--- Move a requested entry to `state` ("accepted" or "rejected"); returns the state, or nil and the reason.
local function answer(journal, id, state)
    local entry, problem = find(journal, id)
    if entry == nil then
        return nil, problem
    end
    if entry.state ~= "requested" then
        return nil, "entry " .. id .. " is " .. entry.state .. ", not requested"
    end
    entry.state = state
    return state
end

--- Record that the game took the command of entry `id`; an accepted command is not an effect.
function Journal.accept(journal, id)
    return answer(journal, id, "accepted")
end

--- Record that the game refused the command of entry `id`, so it took no effect.
function Journal.reject(journal, id)
    return answer(journal, id, "rejected")
end

--- Check an observation's fields against its entry; nil when they fit, else the reason.
local function observationProblem(entry, observed)
    local problem = metatableProblem(observed, "observed")
    if problem ~= nil then
        return problem
    end
    if type(observed) ~= "table" or not isFinite(observed.change) then
        return "observed change must be a finite number"
    end
    for _, flag in pairs({ observed.coherent, observed.concurrent }) do -- bound: two flags
        if type(flag) ~= "boolean" then
            return "observed coherent and concurrent must be true, false or absent"
        end
    end
    if observed.unit ~= entry.unit then
        return "observed unit " .. shown(observed.unit) .. " is not the expected unit " .. entry.unit ..
            "; litres of different materials, volume and mass are not equated"
    end
    if not OBSERVABLE[entry.state] then
        return "entry " .. entry.id .. " is " .. entry.state .. " and takes no more observations"
    end
    return nil
end

--- Return the state an observed change gives an entry, or nil when no effect was seen.
local function classify(entry, observed)
    local change, quantity, tolerance = finite(observed.change), entry.quantity, entry.tolerance
    if observed.concurrent then
        return "ambiguous"
    end
    if math.abs(change) <= tolerance then
        return nil
    end
    if change < 0 or change > quantity + tolerance then
        return "ambiguous"
    end
    if change < quantity - tolerance then
        return "partial"
    end
    return observed.coherent and "verified" or "effect_observed"
end

--- Reconcile entry `id` with an observation `{ change, unit, coherent, concurrent }`: `change` is the observed
-- change of the expected quantity since the request, not since the last observation; `coherent` that it comes from one
-- before-and-after capture, `concurrent` that other actors changed the same quantity meanwhile; both flags are true,
-- false or absent. A later observation replaces an earlier one until the entry is verified. Returns the entry's state,
-- unchanged when no effect was seen and nothing else changed the quantity (a lost acknowledgement is not a failure),
-- or nil and the reason.
function Journal.observe(journal, id, observed)
    local entry, problem = find(journal, id)
    if entry == nil then
        return nil, problem
    end
    problem = observationProblem(entry, observed)
    if problem ~= nil then
        return nil, problem
    end
    entry.state = classify(entry, observed) or entry.state
    return entry.state
end

--- Report whether the effect of entry `id` may be requested again under a new id: true only after the game rejected
-- the command. Otherwise returns false and the reason: an uncertain commit is reconciled from observation, never
-- blindly repeated (VS07). Returns nil and the reason for a bad journal or id.
function Journal.mayRepeat(journal, id)
    local entry, problem = find(journal, id)
    if entry == nil then
        return nil, problem
    end
    if entry.state == "rejected" then
        return true
    end
    if entry.state == "verified" or entry.state == "effect_observed" then
        return false, "entry " .. id .. " already took effect"
    end
    return false, "entry " .. id .. " is " .. entry.state .. ": reconcile it from observation; an uncertain " ..
        "commit is never repeated"
end

--- Return the journal to save: `{ scope, entries = { ... } }` with entries sorted by id.
function Journal.toRecords(journal)
    local problem = journalProblem(journal)
    if problem ~= nil then
        return nil, problem
    end
    local entries = {}
    for _, entry in pairs(journal.entries) do -- bound: one entry per request
        entries[#entries + 1] = { id = entry.id, operation = entry.operation, payload = copyPayload(entry.payload),
            expect = { quantity = entry.quantity, unit = entry.unit, tolerance = entry.tolerance },
            state = entry.state }
    end
    table.sort(entries, function(a, b)
        return a.id < b.id
    end)
    return { scope = journal.scope, entries = entries }
end

--- Load one saved entry into `journal`; nil when it fits, else the reason.
local function loadEntry(journal, record, index)
    local metatable = metatableProblem(record, "record " .. index)
    if metatable ~= nil then
        return metatable
    end
    local state = type(record) == "table" and SAVED_STATES[record.state]
    if not state then
        return "record " .. index .. ": state must be one of the journal states"
    end
    local result, problem = Journal.request(journal, record)
    if result == nil then
        return "record " .. index .. ": " .. problem
    end
    if result ~= "requested" then
        return "record " .. index .. ": id " .. record.id .. " is saved twice"
    end
    journal.entries[record.id].state = state
    return nil
end

--- Make a journal from saved records for the save or session `scope`. Records of another scope are refused, and an
-- entry requested or accepted at the save loads as ambiguous, so no operation resumes after a reload. An entries list
-- not indexed 1 to n (a gap or any other key) is refused. Returns the journal, or nil and the reason.
function Journal.fromRecords(records, scope)
    local journal, problem = Journal.new(scope)
    if journal == nil then
        return nil, problem
    end
    problem = metatableProblem(records, "records")
    if problem ~= nil then
        return nil, problem
    end
    if type(records) ~= "table" or type(records.entries) ~= "table" then
        return nil, "records must be a table with an entries list"
    end
    problem = metatableProblem(records.entries, "records entries")
    if problem ~= nil then
        return nil, problem
    end
    if records.scope ~= scope then
        return nil, "records belong to scope " .. shown(records.scope) .. ", not " .. scope ..
            "; a journal is never carried into another save"
    end
    local count, damaged = listLength(records.entries, "records entries")
    if count == nil then
        return nil, damaged
    end
    for index = 1, count do -- bound: one entry per saved request
        problem = loadEntry(journal, records.entries[index], index)
        if problem ~= nil then
            return nil, problem
        end
    end
    return journal
end

FaeJournal = Journal
return Journal

-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Operation journal for the bullshift mod (work package P04, issue 146, acceptance case VS07).
--
-- The journal mirrors what the game actually did with each operation bullshift asked
-- for; it is never an inventory of its own
-- (handoff/evidence/recovered-early/20-operation-and-authority-contract.md,
-- "Physical material custody"). Each entry has one of the contract's states,
-- without `external`, which names an effect bullshift did not ask for and so has no
-- entry here:
--
--   requested        bullshift asked for the operation
--   accepted         the game took the command; an accepted command is not an
--                    effect
--   rejected         the game refused the command, so it took no effect
--   effect_observed  the expected effect was seen, but not in a coherent
--                    before-and-after capture
--   verified         the expected effect was seen in a coherent capture
--   partial          less than the expected effect was seen
--   ambiguous        the effect cannot be attributed: other actors or another
--                    operation of this journal changed the same quantity, it
--                    moved the wrong way or by more than expected, or the
--                    entry was in flight at a save
--
-- VS07 follows: a request repeated with the same id, request and `repeats` link
-- is the same entry (an idempotent duplicate, even after the repeated entry was
-- linked or changed state); the same id with another request or `repeats` link
-- is a conflict. A lost acknowledgement is not proof of failure, so an
-- observation with no effect leaves the entry as it was, unless other actors or
-- another operation of this same journal could have changed the same quantity
-- meanwhile (`concurrent = true`): then nothing can be told and the entry is
-- ambiguous. One observed change passed to two open entries without
-- `concurrent = true` verifies both, as the journal tracks each entry on its
-- own and cannot tell they share a quantity.
--
-- Repeating an effect under a new id is right only after the game rejected
-- every earlier attempt in the chain, and at most once per rejected entry: an
-- uncertain commit is reconciled from observation, never blindly repeated.
-- `request` takes `repeats = <rejected id>` to record that a new id retries an
-- earlier rejected entry of this journal with the same operation, payload and
-- expected effect, provided every earlier attempt linked through `repeats` is
-- still `rejected`. Once recorded, `mayRepeat` on the earlier id returns false
-- (naming the retry id, whatever the retry's state), while `mayRepeat` on the
-- retry id checks that the retry has not been repeated, is itself `rejected`,
-- and has no earlier attempt in its `repeats` chain that left `rejected`; a
-- chain of retries must therefore name the latest rejected attempt, and stops
-- as soon as any earlier attempt is observed out of `rejected`. Without
-- `repeats`, `request` still cannot tell that a new id means the same effect,
-- so the caller must pass `repeats` (or check `mayRepeat`) instead of sending
-- an unlinked request. An observation on a repeated entry stays allowed. The
-- journal never corrects stock and never invents an event.
--
-- An expected effect is a positive finite quantity in one unit with a finite
-- tolerance from zero to below half the quantity, so that no observed change
-- counts both as no effect and as the full effect: otherwise a rejected
-- request could be repeated after its effect. Without `concurrent = true`, an
-- observed change with `|change| <= tolerance` counts as no effect; above
-- `tolerance`, a change from `quantity - tolerance` to `quantity + tolerance`
-- is the full effect (`verified` when `coherent`, else `effect_observed`), a
-- positive change below `quantity - tolerance` is `partial`, and a negative
-- change below `-tolerance` or a change above `quantity + tolerance` is
-- `ambiguous`. An observed change in another unit is refused: litres
-- of different materials, volume and mass are not equated. Not known until a
-- P01 game probe: the units the game reports for each quantity, their
-- quantisation and so the tolerance to use, and the save generation the scope
-- should name.
--
-- Entries are deduplicated within one scope, the save or session they belong
-- to. `toRecords` saves each entry's `repeats` link when present, and
-- `fromRecords` restores the links in a second pass after loading all entries
-- (since sorted ids can place a retry before the entry it repeats, and a late
-- observation may have moved a repeated entry to `effect_observed`, `verified`,
-- `partial` or `ambiguous`). Loading refuses records of another scope and turns
-- every entry that was requested or accepted at the save into an ambiguous one:
-- no operation is resumed after a reload. Because a repeated entry had to be
-- `rejected` and no call moves it back to `requested` or `accepted`, a saved
-- `repeats` link whose target was saved as `requested` or `accepted` is
-- refused before the target's loaded `ambiguous` state could hide it. A damaged
-- saved list (a gap, a named key, a duplicate id, or a broken, impossible or
-- looping `repeats` link) is refused whole, since a dropped entry or link could
-- let an effect be repeated. The journal drops no entry by itself and sets no
-- limit on their number, so it grows with every request of the scope.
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
-- outside the game. Loaded with `source()` it defines the global `BullShiftJournal`;
-- loaded with `dofile` it also returns the table.

local Journal = {}

--- Private key that marks a journal made by Journal.new.
local JOURNAL = {}
--- States an observation may move an entry out of. A rejected entry is one of them: an observation after a refusal
-- can move it to ambiguous, partial, effect_observed or verified, closing retries on both the entry itself and any
-- later rejected retry linked to it through `repeats`.
local OBSERVABLE = { requested = true, accepted = true, rejected = true, effect_observed = true, partial = true,
    ambiguous = true }
--- States a saved entry may have; in-flight ones load as ambiguous.
local SAVED_STATES = { requested = "ambiguous", accepted = "ambiguous", rejected = "rejected",
    effect_observed = "effect_observed", verified = "verified", partial = "partial", ambiguous = "ambiguous" }
--- In-flight states at save time; never valid as the saved state of a `repeats` target, since a repeated entry had to
-- be rejected first and no call moves it back to requested or accepted.
local IN_FLIGHT = { requested = true, accepted = true }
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
        return "not a journal: make one with BullShiftJournal.new"
    end
    return nil
end

--- Copy a flat payload of named text, finite-number and boolean fields; return the copy, or nil and the reason.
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
        if not isText(key) or (kind ~= "string" and kind ~= "boolean" and not isFinite(value)) then
            return nil, "payload field " .. shown(key) .. " must be a named text, finite number or boolean"
        end
        copy[key] = value
    end
    return copy
end

--- Check an optional `repeats` link on `id`; nil when absent or a distinct non-empty string, else the reason.
local function repeatsProblem(id, repeats)
    if repeats == nil then
        return nil
    end
    if not isText(repeats) then
        return "entry repeats (" .. shown(repeats) .. ") must be a non-empty string"
    end
    if repeats == id then
        return "entry " .. id .. " cannot repeat itself"
    end
    return nil
end

--- Check an entry's id, operation and optional `repeats` field; nil when they fit, else the reason.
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
    return repeatsProblem(entry.id, entry.repeats)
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
    -- The same subtraction as in classify, so the two bands stay apart after rounding too.
    if expect.tolerance == nil or expect.tolerance < 0 or expect.tolerance >= expect.quantity - expect.tolerance then
        return nil, "tolerance must be a finite number from zero to below half the expected quantity"
    end
    return expect
end

--- Validate and copy an entry into internal form; returns the stored table, or nil and the reason.
local function parseEntry(entry)
    local problem = entryProblem(entry)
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
    return { id = entry.id, operation = entry.operation, payload = payload, quantity = expect.quantity,
        unit = expect.unit, tolerance = expect.tolerance, repeats = entry.repeats, state = "requested" }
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

--- Walk `repeats` links from `entry` back to the first attempt; returns the first earlier entry whose state is not
-- `"rejected"`, or nil when every earlier attempt is still `"rejected"`. Never refuses.
local function unrejectedPrior(journal, entry)
    local cursor = entry.repeats
    for _ in pairs(journal.entries) do -- bound: one step per entry of the journal
        if cursor == nil then
            return nil
        end
        local prior = journal.entries[cursor]
        if prior == nil then
            return nil
        end
        if prior.state ~= "rejected" then
            return prior
        end
        cursor = prior.repeats
    end
    return nil
end

--- Check whether any earlier attempt in `entry`'s `repeats` chain left `"rejected"`; returns nil when every earlier
-- attempt is still `"rejected"`, or refuses with a reason naming the first non-`"rejected"` earlier entry and its
-- state.
local function repeatChainProblem(journal, entry)
    local earlier = unrejectedPrior(journal, entry)
    if earlier == nil then
        return nil
    end
    return "earlier attempt " .. earlier.id .. " is " .. earlier.state .. ", not rejected"
end

--- Link `entry` as the single retry of `journal.entries[entry.repeats]`; returns nil when it fits, or refuses with
-- the reason when the target is missing, already repeated, carries another request, or (when `requireRejected` is
-- true) either the target or an earlier attempt in its `repeats` chain is not `"rejected"`.
local function linkRepeat(journal, entry, requireRejected)
    local prior = journal.entries[entry.repeats]
    if prior == nil then
        return "no entry " .. entry.repeats .. " to repeat"
    end
    if requireRejected and prior.state ~= "rejected" then
        return "entry " .. prior.id .. " is " .. prior.state .. ", not rejected"
    end
    if prior.repeatedBy ~= nil then
        return "entry " .. prior.id .. " is already repeated by " .. prior.repeatedBy
    end
    if requireRejected then
        local chainProblem = repeatChainProblem(journal, prior)
        if chainProblem ~= nil then
            return chainProblem
        end
    end
    if not samePayload(prior, entry) then
        return "retry " .. entry.id .. " must carry the same request as " .. prior.id
    end
    prior.repeatedBy = entry.id
    return nil
end

--- Record a request `{ id, operation, payload, expect = { quantity, unit, tolerance }, repeats }`. `payload` is a
-- plain table of up to 32 non-empty string keys mapped to string, boolean or finite-number values; `expect` carries a
-- finite `quantity > 0`, a non-empty string `unit` and a finite `tolerance` from zero to below half the quantity.
-- Optional `repeats` names an earlier `"rejected"` entry of `journal` not yet repeated, carrying the same `operation`,
-- `payload` and `expect`, with every earlier attempt in its `repeats` chain also still `"rejected"`. Returns
-- `"requested"` for a new id, or the stored state for an idempotent duplicate (same id, request and `repeats`, even
-- after the repeated entry or an earlier attempt in its chain was linked or changed state). On refusal, leaves
-- `journal` unchanged and returns nil and the reason, including when an earlier attempt in the `repeats` chain left
-- `"rejected"` or on a conflict when `id` already exists with another request or another (or missing) `repeats`.
function Journal.request(journal, entry)
    local problem = journalProblem(journal)
    if problem ~= nil then
        return nil, problem
    end
    local stored, entryError = parseEntry(entry)
    if stored == nil then
        return nil, entryError
    end
    local earlier = journal.entries[entry.id]
    if earlier ~= nil then
        if not samePayload(earlier, stored) or earlier.repeats ~= stored.repeats then
            return nil, "conflict: id " .. entry.id .. " was requested with another payload or repeats link"
        end
        return earlier.state
    end
    if stored.repeats ~= nil then
        local repeatError = linkRepeat(journal, stored, true)
        if repeatError ~= nil then
            return nil, repeatError
        end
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

--- Record that the game took the command of entry `id`; an accepted command is not an effect. Returns `"accepted"`,
-- or nil and the reason when `journal` is not a plain journal, `id` is unknown or the entry is not `"requested"`.
function Journal.accept(journal, id)
    return answer(journal, id, "accepted")
end

--- Record that the game refused the command of entry `id`, so it took no effect. Returns `"rejected"`, or nil and the
-- reason when `journal` is not a plain journal, `id` is unknown or the entry is not `"requested"`.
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

--- Reconcile entry `id` with an observation `{ change, unit, coherent, concurrent }`: `change` is the finite observed
-- change of the expected quantity since the request, not since the last observation; `coherent` that it comes from one
-- before-and-after capture; `concurrent` that other actors or another operation of this same journal could have changed
-- the same quantity meanwhile (passing one observed change to two open entries without `concurrent = true` verifies
-- both, as the journal cannot tell); both flags are true, false or absent. Without `concurrent = true`,
-- `|change| <= tolerance` counts as no effect. A later observation with an effect or a concurrent
-- change replaces an earlier one until the entry is `"verified"` (an observation on a repeated entry stays allowed and
-- closes later rejected retries in its chain when it moves the entry out of `"rejected"`).
-- Returns the entry's state, unchanged when no effect was seen and `concurrent` is not true (a lost acknowledgement is
-- not a failure), or nil and the reason (bad journal, unknown id, metatable or non-table `observed`, non-finite
-- `change`, non-boolean flag, unit mismatch, or an already `"verified"` entry).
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

--- Report whether the effect of entry `id` may be requested again under a new id: true only when `id` has not been
-- repeated yet, `id` itself is `"rejected"`, and every earlier attempt linked from `id` through `repeats` is also
-- still `"rejected"`. Checks in order: once a retry with `repeats = id` was recorded, returns false and a reason
-- naming the retry id, whatever the retry's state or `id`'s later state; next, when `id` itself is not `"rejected"`,
-- returns false and the reason for `id`'s own state (an uncertain commit is reconciled from observation, never
-- blindly repeated, VS07); finally, when an earlier attempt in `id`'s `repeats` chain left `"rejected"`, returns
-- false and the same reason `request` gives, naming that earlier entry and its state. Returns nil and the reason for
-- a bad journal or unknown id.
function Journal.mayRepeat(journal, id)
    local entry, problem = find(journal, id)
    if entry == nil then
        return nil, problem
    end
    if entry.repeatedBy ~= nil then
        return false, "entry " .. id .. " is already repeated by " .. entry.repeatedBy
    end
    if entry.state == "rejected" then
        problem = repeatChainProblem(journal, entry)
        if problem ~= nil then
            return false, problem
        end
        return true
    end
    if entry.state == "verified" or entry.state == "effect_observed" then
        return false, "entry " .. id .. " already took effect"
    end
    return false, "entry " .. id .. " is " .. entry.state .. ": reconcile it from observation; an uncertain " ..
        "commit is never repeated"
end

--- Return the journal to save: `{ scope, entries = { ... } }` with entries sorted ascending by `id`, fresh copies of
-- each `payload` and `expect`, and `repeats` included when present; or nil and the reason for a bad journal.
function Journal.toRecords(journal)
    local problem = journalProblem(journal)
    if problem ~= nil then
        return nil, problem
    end
    local entries = {}
    for _, entry in pairs(journal.entries) do -- bound: one entry per request
        entries[#entries + 1] = { id = entry.id, operation = entry.operation, payload = copyPayload(entry.payload),
            expect = { quantity = entry.quantity, unit = entry.unit, tolerance = entry.tolerance },
            repeats = entry.repeats, state = entry.state }
    end
    table.sort(entries, function(a, b)
        return a.id < b.id
    end)
    return { scope = journal.scope, entries = entries }
end

--- Load one saved entry into `journal`, `loaded[index]` and `savedStates[id]`; returns nil when it fits, or refuses
-- with the reason for a metatable, unknown state, malformed entry or duplicate id.
local function loadEntry(journal, record, index, loaded, savedStates)
    local metatable = metatableProblem(record, "record " .. index)
    if metatable ~= nil then
        return metatable
    end
    local savedState = type(record) == "table" and record.state
    local state = savedState and SAVED_STATES[savedState]
    if not state then
        return "record " .. index .. ": state must be one of the journal states"
    end
    local stored, problem = parseEntry(record)
    if stored == nil then
        return "record " .. index .. ": " .. problem
    end
    if journal.entries[stored.id] ~= nil then
        return "record " .. index .. ": id " .. stored.id .. " is saved twice"
    end
    stored.state = state
    journal.entries[stored.id] = stored
    loaded[index] = stored
    savedStates[stored.id] = savedState
    return nil
end

--- Report whether following `repeats` from `entry` loops instead of terminating within `count` steps.
local function hasRepeatLoop(entries, entry, count)
    local cursor = entry.repeats
    for _ = 1, count do -- bound: one step per loaded entry
        if cursor == nil then
            return false
        end
        if cursor == entry.id then
            return true
        end
        local prior = entries[cursor]
        cursor = prior and prior.repeats or nil
    end
    return cursor ~= nil
end

--- Restore and verify saved `repeats` links after all `count` entries are loaded; returns nil when valid, or refuses
-- with the reason when a link target is missing, was saved in flight (`"requested"` or `"accepted"`), is repeated
-- twice, differs in request, or forms a loop.
local function loadLinks(journal, loaded, savedStates, count)
    for index = 1, count do -- bound: one entry per saved request
        local entry = loaded[index]
        if entry.repeats ~= nil then
            local targetState = savedStates[entry.repeats]
            if IN_FLIGHT[targetState] then
                return "record " .. index .. ": entry " .. entry.repeats .. " was saved as " .. targetState ..
                    " and was never rejected"
            end
            local problem = linkRepeat(journal, entry, false)
            if problem ~= nil then
                return "record " .. index .. ": " .. problem
            end
        end
    end
    for index = 1, count do -- bound: one entry per saved request
        local entry = loaded[index]
        if hasRepeatLoop(journal.entries, entry, count) then
            return "record " .. index .. ": entry " .. entry.id .. " is in a repeat loop"
        end
    end
    return nil
end

--- Make a journal from saved records for the save or session `scope`. Records of another scope are refused, and an
-- entry requested or accepted at the save loads as ambiguous, so no operation resumes after a reload. Saved `repeats`
-- links are restored in a second pass after all entries are loaded: a retry whose id sorts before the entry it
-- repeats loads cleanly, a target saved as `"rejected"`, `"effect_observed"`, `"verified"`, `"partial"` or
-- `"ambiguous"` loads as valid history (and any non-`"rejected"` earlier attempt in a loaded chain continues to block
-- `mayRepeat` and `request` on later rejected retries), while a link whose target was saved as `"requested"` or
-- `"accepted"` is refused against the saved state before that target's loaded `"ambiguous"` state could hide it.
-- Refuses the whole journal (nil and the reason) for a bad `scope`, a metatable on `records`, `records.entries`, a
-- record or its nested tables, a non-table `records` or `records.entries`, an entries list not indexed 1 to n without
-- gaps or extra keys, or any record (named by `record <index>`) with an unknown state, malformed fields, a duplicate
-- id, or a `repeats` link that is not a non-empty string, names its own or an unknown id, targets an entry saved as
-- `"requested"` or `"accepted"`, repeats an entry another record already repeats, differs in request from the repeated
-- entry, or forms a loop of links.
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
    local loaded, savedStates = {}, {}
    for index = 1, count do -- bound: one entry per saved request
        problem = loadEntry(journal, records.entries[index], index, loaded, savedStates)
        if problem ~= nil then
            return nil, problem
        end
    end
    problem = loadLinks(journal, loaded, savedStates, count)
    if problem ~= nil then
        return nil, problem
    end
    return journal
end

BullShiftJournal = Journal
return Journal

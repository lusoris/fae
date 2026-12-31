-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Delivery receipts from before and after measurements in one save (issues 158 and 161).
--
-- A load moves cargo from a place to a carrier. An unload takes it to a destination and a giveBack
-- returns it to the source. The amount on the carrier must change by more than the caller's tolerance
-- in that direction. Counted loads add the full carrier gain to a separate outbound balance. Counted
-- unloads and returns subtract the full carrier loss from the balance, down to zero. A receipt quantity
-- above the balance by more than the tolerance is refused.
-- Replay rebuilds this balance from the readings. Accumulated shortfalls have not been tried in the game.
-- With no place stock readings the carrier change alone is observed. When the two changes agree within
-- tolerance the smaller change is verified. A mismatch counts only as a dispute. The original readings,
-- including the amount left on the carrier, are evidence and never adjusted to match the totals.
--
-- The game uses litres. Keep the unit as supplied, never equate volume and mass, and keep one cargo
-- and unit per job. The 8000 l load and unload receipts matched within the default tolerance in
-- FS25 1.26.0.0 run 5. Exact game quantisation remains unmeasured.
-- Arithmetic uses floats to avoid integer wrap. Caller fields stay as given for exact duplicate checks.
-- The caller supplies the claim and measurements. This module neither authorises claims nor changes stock.
--
-- A ledger holds up to 10000 receipts. An id identifies one transfer across the save. An exact replay
-- returns the earlier receipt even at capacity. A changed caller field conflicts, including an omitted
-- reading. Ledger fields belong to this module. Public calls return a result or nil and a reason.
-- Refusals leave the ledger unchanged. Save records replay in order, including disputes, with both
-- derived fields checked. A duplicate id in a save invalidates the whole list.
-- No game API is needed. source() defines BullShiftReceipts and dofile also returns it on Lua 5.1, LuaJIT and 5.4.

local Receipts = {}
local LEDGER = {}
local MAX_RECEIPTS = 10000
local FIELDS = {
    id = "text", job = "text", epoch = "epoch", claimant = "text", kind = "text", place = "text",
    cargo = "text", unit = "text", carrier = "text", tolerance = "amount", carrierBefore = "amount",
    carrierAfter = "amount", placeBefore = "optional", placeAfter = "optional",
}

local function isText(value)
    return type(value) == "string" and value ~= ""
end

local function plainProblem(value, what)
    if type(value) ~= "table" or getmetatable(value) ~= nil then
        return what .. " must be a plain table without a metatable"
    end
    return nil
end

local function ledgerProblem(ledger)
    local problem = plainProblem(ledger, "ledger")
    if problem ~= nil then
        return problem
    end
    if ledger[LEDGER] ~= true then
        return "not a ledger: make one with BullShiftReceipts.new"
    end
    return nil
end

local function jobProblem(job)
    if not isText(job) then
        return "job must be a non-empty string"
    end
    return nil
end

--- Make an empty ledger for one save.
function Receipts.new(scope)
    if not isText(scope) then
        return nil, "scope must be a non-empty string"
    end
    return { [LEDGER] = true, scope = scope, entries = {}, byId = {}, jobs = {} }
end

--- Compare decimal suffixes as text so even ids beyond the exact integer range survive a reload.
local function highestNumber(previous, entry)
    local prefix = entry.job .. "/"
    if string.sub(entry.id, 1, #prefix) == prefix then
        local digits = string.match(string.sub(entry.id, #prefix + 1), "^0*([1-9]%d*)$")
        if digits and (#digits > #previous or (#digits == #previous and digits > previous)) then
            return digits
        end
    end
    return previous
end

--- Return one above the highest job/n suffix recorded for this job, starting at 1, without reserving it.
function Receipts.nextId(ledger, job)
    local problem = ledgerProblem(ledger) or jobProblem(job)
    if problem ~= nil then
        return nil, problem
    end
    local digits = ledger.jobs[job] and ledger.jobs[job].highest or "0"
    local head, digit, nines = string.match(digits, "^(.*)([0-8])(9*)$")
    if not head then
        return job .. "/1" .. string.rep("0", #digits)
    end
    return job .. "/" .. head .. (tonumber(digit) + 1) .. string.rep("0", #nines)
end

local function fieldProblem(key, kind, value)
    if kind == "text" then
        if not isText(value) then
            return key .. " must be a non-empty string"
        end
    elseif kind ~= "optional" or value ~= nil then
        if type(value) ~= "number" or value ~= value or value < 0 or value == math.huge then
            return key .. " must be a finite non-negative number"
        end
        if kind == "epoch" and (value < 1 or value ~= math.floor(value)) then
            return "epoch must be a positive whole number"
        end
    end
    return nil
end

--- Validate and copy only the caller fields of a new receipt.
local function parseTransfer(given)
    local entry = {}
    for key, kind in pairs(FIELDS) do -- bound: 14 caller fields
        local problem = fieldProblem(key, kind, given[key])
        if problem ~= nil then
            return nil, problem
        end
        entry[key] = given[key]
    end
    if entry.kind ~= "load" and entry.kind ~= "unload" and entry.kind ~= "giveBack" then
        return nil, "kind must be load, unload or giveBack"
    end
    if (entry.placeBefore == nil) ~= (entry.placeAfter == nil) then
        return nil, "place readings must be supplied together"
    end
    return entry
end

--- Measure both sides in the transfer direction. The caller's readings stay intact.
local function measure(entry)
    local direction = entry.kind == "load" and 1.0 or -1.0
    local moved = direction * ((entry.carrierAfter + 0.0) - entry.carrierBefore)
    if moved <= entry.tolerance then
        return nil, "no carrier effect above tolerance in the transfer direction"
    end
    if entry.placeBefore == nil then
        entry.state, entry.quantity = "observed", moved
    else
        local change = direction * ((entry.placeBefore + 0.0) - entry.placeAfter)
        if math.abs(change - moved) > entry.tolerance then
            entry.state, entry.quantity = "mismatch", 0.0
        else
            entry.state, entry.quantity = "verified", math.min(moved, change)
        end
    end
    return moved
end

--- Compute the next job totals without changing the current ones.
local function updatedJob(job, entry, moved)
    if job.unit ~= entry.unit or job.cargo ~= entry.cargo then
        return nil, "unit and cargo must stay the same for a job"
    end
    local loaded, delivered, disputed = job.loaded, job.delivered, job.disputed
    local aboard = job.aboard
    if entry.state == "mismatch" then
        disputed = disputed + 1
    elseif entry.kind == "load" then
        loaded = loaded + entry.quantity
        aboard = aboard + moved
    elseif entry.quantity - job.aboard > entry.tolerance then
        return nil, "transfer exceeds the amount on the carrier"
    else
        aboard = math.max(0.0, aboard - moved)
        if entry.kind == "giveBack" then
            loaded = loaded - entry.quantity
        else
            delivered = delivered + entry.quantity
        end
    end
    if math.abs(loaded) == math.huge or delivered == math.huge then
        return nil, "job totals must stay finite"
    end
    return { unit = entry.unit, cargo = entry.cargo, loaded = loaded, delivered = delivered,
        onCarrier = math.max(0.0, loaded - delivered), disputed = disputed,
        aboard = aboard, highest = highestNumber(job.highest, entry) }
end

local function copyReceipt(entry)
    local copy = {}
    for key, value in pairs(entry) do -- bound: 14 caller fields and two derived fields
        copy[key] = value
    end
    return copy
end

--- Check identity before measuring again, even if a changed reading would now show no effect.
local function replay(earlier, given)
    for key in pairs(FIELDS) do -- bound: 14 caller fields, including absent place readings
        if earlier[key] ~= given[key] then
            return nil, "conflict: id " .. earlier.id .. " has another transfer"
        end
    end
    return earlier, "duplicate"
end

--- Share validation and accounting between live transfers and strict save replay.
local function append(ledger, given, saved)
    local problem = plainProblem(given, "transfer")
    if problem ~= nil then
        return nil, problem
    end
    for key in pairs(given) do -- bound: 16 allowed fields and the first unknown key
        if not FIELDS[key] and not (saved and (key == "state" or key == "quantity")) then
            return nil, "unknown receipt field"
        end
    end
    local earlier = ledger.byId[given.id]
    if earlier ~= nil then
        if saved then
            return nil, "duplicate saved id"
        end
        return replay(earlier, given)
    end
    if #ledger.entries >= MAX_RECEIPTS then
        return nil, "ledger limit of " .. MAX_RECEIPTS .. " receipts reached"
    end
    local entry, invalid = parseTransfer(given)
    if entry == nil then
        return nil, invalid
    end
    local moved, issue = measure(entry)
    if not moved then
        return nil, issue
    end
    if saved and (given.state ~= entry.state or given.quantity ~= entry.quantity) then
        return nil, "saved state or quantity disagrees with measurements"
    end
    local job = ledger.jobs[entry.job] or { unit = entry.unit, cargo = entry.cargo, loaded = 0.0,
        delivered = 0.0, onCarrier = 0.0, aboard = 0.0, disputed = 0, highest = "0" }
    local updated, reason = updatedJob(job, entry, moved)
    if updated == nil then
        return nil, reason
    end
    ledger.jobs[entry.job] = updated
    ledger.entries[#ledger.entries + 1] = entry
    ledger.byId[entry.id] = entry
    return entry, "new"
end

--- Record one transfer. Return a receipt copy and "new" or "duplicate", or nil and the refusal reason.
function Receipts.record(ledger, transfer)
    local problem = ledgerProblem(ledger)
    if problem ~= nil then
        return nil, problem
    end
    local entry, result = append(ledger, transfer, false)
    if entry == nil then
        return nil, result
    end
    return copyReceipt(entry), result
end

--- Return net loads, deliveries, their difference floored at zero, and the number of disputed receipts.
function Receipts.totals(ledger, job)
    local problem = ledgerProblem(ledger) or jobProblem(job)
    if problem ~= nil then
        return nil, problem
    end
    local totals = ledger.jobs[job]
    if not totals then
        return { loaded = 0.0, delivered = 0.0, onCarrier = 0.0, disputed = 0 }
    end
    return { loaded = totals.loaded, delivered = totals.delivered, onCarrier = totals.onCarrier,
        disputed = totals.disputed }
end

--- Return receipt copies in record order, for all jobs when job is nil.
function Receipts.list(ledger, job)
    local problem = ledgerProblem(ledger) or (job ~= nil and jobProblem(job))
    if problem then
        return nil, problem
    end
    local entries = {}
    for _, entry in ipairs(ledger.entries) do -- bound: MAX_RECEIPTS
        if job == nil or job == entry.job then
            entries[#entries + 1] = copyReceipt(entry)
        end
    end
    return entries
end

--- Save the scope and ordered receipts, without the ledger marker or indexes.
function Receipts.toRecords(ledger)
    local entries, problem = Receipts.list(ledger)
    if entries == nil then
        return nil, problem
    end
    return { scope = ledger.scope, entries = entries }
end

local function recordCount(records, scope)
    local problem = plainProblem(records, "records") or plainProblem(records.entries, "records entries")
    if problem ~= nil then
        return nil, problem
    end
    if records.scope ~= scope then
        return nil, "records belong to another scope"
    end
    for key in pairs(records) do -- bound: two allowed keys and the first unknown key
        if key ~= "scope" and key ~= "entries" then
            return nil, "unknown records field"
        end
    end
    local count = 0
    for _ in pairs(records.entries) do -- bound: MAX_RECEIPTS plus the first excess key
        count = count + 1
        if count > MAX_RECEIPTS then
            return nil, "too many saved receipts"
        end
    end
    return count
end

--- Refuse the whole save on a scope, shape, duplicate, measurement or custody error.
function Receipts.fromRecords(records, scope)
    local ledger, problem = Receipts.new(scope)
    if ledger == nil then
        return nil, problem
    end
    local count, damaged = recordCount(records, scope)
    if count == nil then
        return nil, damaged
    end
    for index = 1, count do -- bound: MAX_RECEIPTS counted keys, all of which must occupy positions 1 to count
        local row = records.entries[index]
        if row == nil then
            return nil, "records entries must be indexed 1 to n without gaps or extra keys"
        end
        local entry, reason = append(ledger, row, true)
        if entry == nil then
            return nil, "record " .. index .. ": " .. reason
        end
    end
    return ledger
end

BullShiftReceipts = Receipts
return Receipts

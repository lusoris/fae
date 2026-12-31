-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Version 2 saves a job board and its delivery receipts together.
--
-- `write(board, xml, ledger, rejected)` requires `board` and `ledger` and takes an optional `rejected` checksum.
-- `read(xml, root)` returns the board, ledger, stored checksum and any `rejected` checksum, or nil and a reason.
-- The root defaults to bullshiftJobBoard. Only faeJobBoard is also accepted, for reads of the original files.
-- Its "fae" ledger moves to "bullshift" after validation. The returned checksum still identifies the original file.
-- Version 1 (0.1.0) uses its original checksum and loads with an empty ledger. The next save writes
-- version 2. `otherFormat` identifies unsupported versions before a caller attempts recovery.
--
-- The caller supplies four functions called without self: setString(path, value), setInt(path, value),
-- getString(path) and getInt(path). Getters return nil for absent paths. The adapter handles escaping and
-- its errors reach the caller. Write into a fresh document. The format version goes last.
--
-- bullshiftJobBoard holds formatVersion, jobCount, retiredCount, receiptCount, checksum and optional rejected as integers
-- and receiptScope as text. Jobs and receipts use zero-based jobs.job(i)#field and receipts.receipt(i)#field.
-- Retired ids use retired.id(i)#value. Nil fields are absent. Numbers in records use "%.17g" text.
-- One checksum covers ordered jobs, retired ids, scope and ordered receipts; `rejected` stays outside it and leaves
-- `FORMAT_VERSION` unchanged so a reader without `rejected` support still loads version 1 and version 2 files.
-- JobBoard.fromRecords and Receipts.fromRecords validate the records independently, including receipts for
-- jobs no longer on the board. A refusal, including a `rejected` value outside whole numbers 0..2147483646,
-- invalidates the entire save.
--
-- `matches(board, stored, ledger, storedLedger)` compares all saved values in order. Both it and `write`
-- return true or nil and a reason. Load JobLifecycle, JobBoard and Receipts first. source() defines
-- BullShiftBoardSave and dofile also returns it.

local JobBoard = BullShiftJobBoard or error("load lua/bullshift/JobBoard.lua before lua/bullshift/BoardSave.lua")
local Receipts = BullShiftReceipts or error("load lua/bullshift/Receipts.lua before lua/bullshift/BoardSave.lua")

local BoardSave = {}

--- Root element of the saved board.
BoardSave.ROOT = "bullshiftJobBoard"
--- The original root is read-only.
BoardSave.OLD_ROOT = "faeJobBoard"
--- New writes always use this version.
BoardSave.FORMAT_VERSION = 2
--- Mirrors the private MAX_RECEIPTS in lua/bullshift/Receipts.lua.
local MAX_RECEIPTS = 10000

local VERSION_PATH = "#formatVersion"
local JOB_COUNT_PATH = "#jobCount"
local RETIRED_COUNT_PATH = "#retiredCount"
local RECEIPT_COUNT_PATH = "#receiptCount"
local SCOPE_PATH = "#receiptScope"
local CHECKSUM_PATH = "#checksum"
local REJECTED_PATH = "#rejected"
--- The checksum stays below this, so it fits a signed 32 bit integer; every step of it is exact in a double.
local CHECKSUM_MODULUS = 2147483647

--- The fields of a job record and their types. JobLifecycle does not export its list, so this table repeats it;
-- `write` refuses a record field that is missing here instead of dropping it.
local FIELDS = {
    { "id", "string" },
    { "source", "string" },
    { "destination", "string" },
    { "cargo", "string" },
    { "quantity", "number" },
    { "state", "string" },
    { "claimant", "string" },
    { "claimEpoch", "number" },
    { "releaseReason", "string" },
    { "loaded", "number" },
    { "delivered", "number" },
    { "carrier", "string" },
    { "custodyEpoch", "number" },
}
--- Fourteen caller fields followed by the two values checked on replay by Receipts.fromRecords.
local RECEIPT_FIELDS = {
    { "id", "string" },
    { "job", "string" },
    { "epoch", "number" },
    { "claimant", "string" },
    { "kind", "string" },
    { "place", "string" },
    { "cargo", "string" },
    { "unit", "string" },
    { "carrier", "string" },
    { "tolerance", "number" },
    { "carrierBefore", "number" },
    { "carrierAfter", "number" },
    { "placeBefore", "number" },
    { "placeAfter", "number" },
    { "state", "string" },
    { "quantity", "number" },
}

--- Store paths relative to the document root so the two formats share one field layout.
local function layout(name, fields)
    local known = {}
    for _, field in ipairs(fields) do -- bound: thirteen job or sixteen receipt fields
        known[field[1]] = true
    end
    return { name = name, fields = fields, known = known, prefix = "." .. name .. "s." .. name }
end

local JOB = layout("job", FIELDS)
local RECEIPT = layout("receipt", RECEIPT_FIELDS)

local function fieldPath(row, index, name)
    return row.prefix .. "(" .. (index - 1) .. ")#" .. name
end

--- Return the path of the retired id at this 1-based index.
local function retiredPath(index)
    return ".retired.id(" .. (index - 1) .. ")#value"
end

--- Refuse fields absent from the layout before writing any part of the save.
local function unknownFieldProblem(records, row)
    for index, record in ipairs(records) do -- bound: MAX_JOBS or MAX_RECEIPTS
        for name in pairs(record) do -- bound: up to sixteen fields and the first unknown key
            if not row.known[name] then
                return row.name .. " " .. index .. " has a field this save format does not store: " .. tostring(name)
            end
        end
    end
    return nil
end

--- Return the text a field value is stored as: a number with 17 significant digits, anything else unchanged.
local function storedText(kind, value)
    if value ~= nil and kind == "number" then
        return string.format("%.17g", value)
    end
    return value
end

--- Add one stored value to `sum`. Its length goes first, so text cannot move between neighbours; "-" stands for
-- nil, which so differs from empty text.
local function addToSum(sum, text)
    local piece = "-"
    if text ~= nil then
        piece = #text .. ":" .. text
    end
    for position = 1, #piece do -- bound: bytes of one stored value and its length
        sum = (sum * 257 + string.byte(piece, position) + 1) % CHECKSUM_MODULUS
    end
    return sum
end

local function addRecords(sum, records, row)
    sum = addToSum(sum, tostring(#records))
    for _, record in ipairs(records) do -- bound: MAX_JOBS or MAX_RECEIPTS
        for _, field in ipairs(row.fields) do -- bound: at most sixteen fields
            sum = addToSum(sum, storedText(field[2], record[field[1]]))
        end
    end
    return sum
end

--- Version 1 ends at the retired ids. Version 2 also covers the scope, count and every receipt field.
local function checksum(records, retired, receipts)
    local sum = addRecords(0, records, JOB)
    sum = addToSum(sum, tostring(#retired))
    for _, id in ipairs(retired) do -- bound: MAX_RETIRED ids
        sum = addToSum(sum, id)
    end
    if receipts then
        sum = addToSum(sum, receipts.scope)
        sum = addRecords(sum, receipts.entries, RECEIPT)
    end
    return sum
end

--- Write the fields of one record that are not nil, numbers as text with 17 significant digits.
local function writeRecord(xml, index, record, row)
    for _, field in ipairs(row.fields) do -- bound: at most sixteen fields
        local name, kind = field[1], field[2]
        local value = storedText(kind, record[name])
        if value ~= nil then
            xml.setString(fieldPath(row, index, name), value)
        end
    end
end

--- Check an optional rejected-board checksum: nil, or a whole number from 0 to CHECKSUM_MODULUS - 1.
local function rejectedProblem(rejected)
    if rejected == nil then
        return nil
    end
    if type(rejected) ~= "number" or rejected < 0 or rejected >= CHECKSUM_MODULUS or rejected % 1 ~= 0 then
        return "the rejected checksum must be a whole number from 0 to " .. (CHECKSUM_MODULUS - 1)
    end
    return nil
end

--- Bind the relative layout to one document. Only the writer selects the current root unconditionally.
local function document(xml, root)
    return {
        root = root,
        --- Read a root attribute.
        getInt = function(path) return xml.getInt(root .. path) end,
        --- Read a record field or scope.
        getString = function(path) return xml.getString(root .. path) end,
        --- Write a root attribute.
        setInt = function(path, value) xml.setInt(root .. path, value) end,
        --- Write a record field or scope.
        setString = function(path, value) xml.setString(root .. path, value) end,
    }
end

--- Save the board and ledger together, with an optional rejected checksum. Returns true, or nil and the reason;
-- a refusal writes nothing.
function BoardSave.write(board, xml, ledger, rejected)
    local records, retired = JobBoard.toRecords(board)
    if records == nil then
        return nil, retired
    end
    local receipts, reason = Receipts.toRecords(ledger)
    if not receipts then
        return nil, reason
    end
    if #receipts.entries > MAX_RECEIPTS then
        return nil, "the receipt count is above the limit " .. MAX_RECEIPTS
    end
    local problem = unknownFieldProblem(records, JOB) or unknownFieldProblem(receipts.entries, RECEIPT)
        or rejectedProblem(rejected)
    if problem ~= nil then
        return nil, problem
    end
    xml = document(xml, BoardSave.ROOT)
    xml.setInt(JOB_COUNT_PATH, #records)
    xml.setInt(RETIRED_COUNT_PATH, #retired)
    xml.setInt(RECEIPT_COUNT_PATH, #receipts.entries)
    xml.setString(SCOPE_PATH, receipts.scope)
    for index, record in ipairs(records) do -- bound: MAX_JOBS records
        writeRecord(xml, index, record, JOB)
    end
    for index, id in ipairs(retired) do -- bound: MAX_RETIRED ids
        xml.setString(retiredPath(index), id)
    end
    for index, record in ipairs(receipts.entries) do -- bound: MAX_RECEIPTS
        writeRecord(xml, index, record, RECEIPT)
    end
    if rejected ~= nil then
        xml.setInt(REJECTED_PATH, rejected == 0 and 0 or rejected)
    end
    xml.setInt(CHECKSUM_PATH, checksum(records, retired, receipts))
    xml.setInt(VERSION_PATH, BoardSave.FORMAT_VERSION)
    return true
end

--- Return nil for either supported version, otherwise a reason.
local function versionProblem(version)
    if version == nil then
        return "the save has no format version"
    end
    if version ~= 1 and version ~= BoardSave.FORMAT_VERSION then
        return "the save has format version " .. tostring(version) .. ", the supported versions are 1 and " ..
            BoardSave.FORMAT_VERSION
    end
    return nil
end

--- Default only an omitted root. Never pass an arbitrary path prefix to the XML adapter.
local function readDocument(xml, root)
    if root == nil then root = BoardSave.ROOT end
    if root ~= BoardSave.ROOT and root ~= BoardSave.OLD_ROOT then
        return nil, "unknown board root"
    end
    return document(xml, root)
end

--- Only an explicit unsupported version under the selected root prevents recovery.
function BoardSave.otherFormat(xml, root)
    local source = readDocument(xml, root)
    local version = source and source.getInt(VERSION_PATH)
    return version ~= nil and version ~= 1 and version ~= BoardSave.FORMAT_VERSION
end

--- Read a saved count: a whole number from 0 to `maximum`. Returns it, or nil and the reason.
local function readCount(xml, path, maximum)
    local count = xml.getInt(path)
    path = xml.root .. path
    if type(count) ~= "number" then
        return nil, "the save has no count " .. path
    end
    if count < 0 then
        return nil, "the save count " .. path .. " is negative: " .. count
    end
    if count > maximum then
        return nil, "the save count " .. path .. " is " .. count .. ", above the limit " .. maximum
    end
    -- count ~= count is true only for NaN
    if count ~= count or count % 1 ~= 0 then
        return nil, "the save count " .. path .. " is not a whole number: " .. count
    end
    return count
end

--- Read one saved record. An absent path leaves its field nil for the record validator.
-- Returns the record, or nil and the reason a number field holds no finite number.
local function readRecord(xml, index, row)
    local record = {}
    for _, field in ipairs(row.fields) do -- bound: at most sixteen fields
        local name, kind = field[1], field[2]
        local value = xml.getString(fieldPath(row, index, name))
        if value ~= nil and kind == "number" then
            local number = tonumber(value)
            if number == nil or number ~= number or number == math.huge or number == -math.huge then
                return nil, row.name .. " " .. index .. " field " .. name ..
                    " is no finite number: " .. tostring(value)
            end
            value = number
        end
        record[name] = value
    end
    return record
end

--- Read `count` saved records. Returns the array, or nil and the reason.
local function readRecords(xml, count, row)
    local records = {}
    for index = 1, count do -- bound: count <= MAX_JOBS or MAX_RECEIPTS
        local record, problem = readRecord(xml, index, row)
        if record == nil then
            return nil, problem
        end
        records[index] = record
    end
    return records
end

--- Read `count` retired ids. A missing one is refused here: a gap at the end would otherwise shorten the array
-- unnoticed. Returns the array, or nil and the reason.
local function readRetired(xml, count)
    local retired = {}
    for index = 1, count do -- bound: count <= MAX_RETIRED
        local id = xml.getString(retiredPath(index))
        if id == nil then
            return nil, "retired id " .. index .. " is missing from the save"
        end
        retired[index] = id
    end
    return retired
end

--- Check canonical board fields and, for version 2, the receipt records validated by replay; return nil and the
-- stored checksum, or a reason.
local function checksumProblem(xml, board, receipts)
    local stored = xml.getInt(CHECKSUM_PATH)
    if stored == nil then
        return "the save has no checksum"
    end
    local records, retired = JobBoard.toRecords(board)
    if records == nil then
        return retired
    end
    if stored ~= checksum(records, retired, receipts) then
        return "the checksum of the save differs"
    end
    return nil, stored
end

local function readLedger(xml, version)
    if version == 1 then
        return Receipts.new("bullshift")
    end
    local count, reason = readCount(xml, RECEIPT_COUNT_PATH, MAX_RECEIPTS)
    if count == nil then
        return nil, reason
    end
    local entries, problem = readRecords(xml, count, RECEIPT)
    if not entries then
        return nil, problem
    end
    local records = { scope = xml.getString(SCOPE_PATH), entries = entries }
    local ledger, refused = Receipts.fromRecords(records, records.scope)
    if not ledger then
        return nil, refused
    end
    return ledger, records
end

--- Rebuild the board and ledger together and return them with the stored checksum and any rejected checksum.
-- On failure only nil and a reason reach the caller.
function BoardSave.read(xml, root)
    local source, invalid = readDocument(xml, root)
    if not source then return nil, invalid end
    xml = source
    local version = xml.getInt(VERSION_PATH)
    local problem = versionProblem(version)
    if problem ~= nil then
        return nil, problem
    end
    local jobCount, jobRefused = readCount(xml, JOB_COUNT_PATH, JobBoard.MAX_JOBS)
    if jobCount == nil then
        return nil, jobRefused
    end
    local retiredCount, retiredRefused = readCount(xml, RETIRED_COUNT_PATH, JobBoard.MAX_RETIRED)
    if retiredCount == nil then
        return nil, retiredRefused
    end
    local records, badRecord = readRecords(xml, jobCount, JOB)
    if records == nil then
        return nil, badRecord
    end
    local retired, badId = readRetired(xml, retiredCount)
    if retired == nil then
        return nil, badId
    end
    local board, refused = JobBoard.fromRecords(records, retired)
    if board == nil then
        return nil, refused
    end
    local ledger, receipts = readLedger(xml, version)
    if not ledger then
        return nil, receipts
    end
    local rejected = xml.getInt(REJECTED_PATH)
    local badRejected = rejectedProblem(rejected)
    if badRejected ~= nil then
        return nil, badRejected
    end
    local mismatch, stored = checksumProblem(xml, board, receipts)
    if mismatch ~= nil then
        return nil, mismatch
    end
    if root == BoardSave.OLD_ROOT and receipts and receipts.scope == "fae" then
        receipts.scope = "bullshift"
        local migrated, reason = Receipts.fromRecords(receipts, "bullshift")
        if not migrated then return nil, reason end
        ledger = migrated
    end
    return board, ledger, stored, rejected == 0 and 0 or rejected
end

--- Return the name of the first record field that differs between two records, or nil.
local function differingField(record, other, row)
    for _, field in ipairs(row.fields) do -- bound: at most sixteen fields
        if record[field[1]] ~= other[field[1]] then
            return field[1]
        end
    end
    return nil
end

local function compareRecords(wanted, others, row)
    if #wanted ~= #others then
        return nil, "the number of " .. row.name .. "s differs: " .. #others .. " instead of " .. #wanted
    end
    for index, record in ipairs(wanted) do -- bound: MAX_JOBS or MAX_RECEIPTS
        local name = differingField(record, others[index], row)
        if name ~= nil then
            return nil, row.name .. " " .. index .. " field " .. name .. " differs"
        end
    end
    return true
end

--- Compare all jobs, retired ids and receipts in order. Return true, or nil and the first difference.
function BoardSave.matches(board, stored, ledger, storedLedger)
    local wanted, wantedRetired = JobBoard.toRecords(board)
    if wanted == nil then
        return nil, wantedRetired
    end
    local others, otherRetired = JobBoard.toRecords(stored)
    if others == nil then
        return nil, otherRetired
    end
    local same, problem = compareRecords(wanted, others, JOB)
    if not same then
        return nil, problem
    end
    if #wantedRetired ~= #otherRetired then
        return nil, "the number of retired ids differs: " .. #otherRetired .. " instead of " .. #wantedRetired
    end
    for index, id in ipairs(wantedRetired) do -- bound: MAX_RETIRED ids
        if otherRetired[index] ~= id then
            return nil, "retired id " .. index .. " differs"
        end
    end
    local receipts, reason = Receipts.toRecords(ledger)
    if not receipts then
        return nil, reason
    end
    local saved, refused = Receipts.toRecords(storedLedger)
    if not saved then
        return nil, refused
    end
    if receipts.scope ~= saved.scope then
        return nil, "the receipt scope differs"
    end
    return compareRecords(receipts.entries, saved.entries, RECEIPT)
end

BullShiftBoardSave = BoardSave
return BoardSave

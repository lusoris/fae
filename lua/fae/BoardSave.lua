-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Versioned save of a fae job board.
--
-- `write` stores a board made by lua/fae/JobBoard.lua and `read` rebuilds it. The module calls no game API: the
-- caller passes `xml`, a table of four functions that take a path and are called without `self`:
-- `setString(path, value)`, `setInt(path, value)`, `getString(path)` (a string, or nil when the path is absent) and
-- `getInt(path)` (an integer, or nil). Escaping text is the adapter's work, and an error an adapter function raises
-- reaches the caller.
--
-- Layout, indexes from 0:
--
--   faeJobBoard#formatVersion, faeJobBoard#jobCount, faeJobBoard#retiredCount, faeJobBoard#checksum   integers
--   faeJobBoard.jobs.job(i)#<field>   one string for every record field that is not nil
--   faeJobBoard.retired.id(i)#value   one string for every retired id
--
-- Numbers of a record are written as "%.17g" text, so a double reads back unchanged. `write` writes the format
-- version last, so an interrupted write into an empty document has no version. It removes nothing, so the caller
-- passes a document that holds no earlier board. `read` checks the version before it reads any other path, and
-- leaves the checks of the jobs and retired ids to JobBoard.fromRecords.
--
-- The checksum covers what `write` stores of the jobs and retired ids. `read` computes it again from the board it
-- rebuilt and refuses a save without it or with another one. It guards against damage, not against a player who
-- edits the file and the checksum on purpose.
--
-- `otherFormat` tells a save of another format version from a damaged one without reading a reason.
--
-- `matches` compares two boards by what `write` would store of each, so a caller can check a file it read back.
--
-- `write` and `matches` return true and `read` returns a board, or each returns `nil` plus a reason. A reason counts
-- jobs and retired ids from 1, as JobBoard does. Load lua/fae/JobLifecycle.lua and lua/fae/JobBoard.lua first: with
-- the game's `source()` that defines the global this module reads. Loaded with `source()` this module defines the
-- global `FaeBoardSave`; loaded with `dofile` it also returns the table.

local JobBoard = FaeJobBoard or error("load lua/fae/JobBoard.lua before lua/fae/BoardSave.lua")

local BoardSave = {}

--- Root element of the saved board.
BoardSave.ROOT = "faeJobBoard"
--- The one format version `write` writes and `read` accepts.
BoardSave.FORMAT_VERSION = 1

local VERSION_PATH = BoardSave.ROOT .. "#formatVersion"
local JOB_COUNT_PATH = BoardSave.ROOT .. "#jobCount"
local RETIRED_COUNT_PATH = BoardSave.ROOT .. "#retiredCount"
local CHECKSUM_PATH = BoardSave.ROOT .. "#checksum"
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
local KNOWN = {}
for _, field in ipairs(FIELDS) do -- bound: thirteen record fields
    KNOWN[field[1]] = true
end

--- Return the path of one field of the job at this 1-based index.
local function jobPath(index, name)
    return BoardSave.ROOT .. ".jobs.job(" .. (index - 1) .. ")#" .. name
end

--- Return the path of the retired id at this 1-based index.
local function retiredPath(index)
    return BoardSave.ROOT .. ".retired.id(" .. (index - 1) .. ")#value"
end

--- Return nil when FIELDS covers every field of every record, else a reason naming the job and the field.
local function unknownFieldProblem(records)
    for index, record in ipairs(records) do -- bound: MAX_JOBS records
        for name in pairs(record) do -- bound: fields of one record
            if not KNOWN[name] then
                return "job " .. index .. " has a field this save format does not store: " .. tostring(name)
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

--- Return the checksum of the two results of JobBoard.toRecords, from 0 to CHECKSUM_MODULUS - 1.
local function checksum(records, retired)
    local sum = addToSum(0, tostring(#records))
    for _, record in ipairs(records) do -- bound: MAX_JOBS records
        for _, field in ipairs(FIELDS) do -- bound: thirteen record fields
            sum = addToSum(sum, storedText(field[2], record[field[1]]))
        end
    end
    sum = addToSum(sum, tostring(#retired))
    for _, id in ipairs(retired) do -- bound: MAX_RETIRED ids
        sum = addToSum(sum, id)
    end
    return sum
end

--- Write the fields of one record that are not nil, numbers as text with 17 significant digits.
local function writeRecord(xml, index, record)
    for _, field in ipairs(FIELDS) do -- bound: thirteen record fields
        local name, kind = field[1], field[2]
        local value = storedText(kind, record[name])
        if value ~= nil then
            xml.setString(jobPath(index, name), value)
        end
    end
end

--- Save `board` through `xml`. Returns true, or nil and the reason; a refusal writes nothing.
function BoardSave.write(board, xml)
    local records, retired = JobBoard.toRecords(board)
    if records == nil then
        return nil, retired
    end
    local problem = unknownFieldProblem(records)
    if problem ~= nil then
        return nil, problem
    end
    xml.setInt(JOB_COUNT_PATH, #records)
    xml.setInt(RETIRED_COUNT_PATH, #retired)
    for index, record in ipairs(records) do -- bound: MAX_JOBS records
        writeRecord(xml, index, record)
    end
    for index, id in ipairs(retired) do -- bound: MAX_RETIRED ids
        xml.setString(retiredPath(index), id)
    end
    xml.setInt(CHECKSUM_PATH, checksum(records, retired))
    xml.setInt(VERSION_PATH, BoardSave.FORMAT_VERSION)
    return true
end

--- Return nil when the save has the supported format version, else a reason.
local function versionProblem(xml)
    local version = xml.getInt(VERSION_PATH)
    if version == nil then
        return "the save has no format version"
    end
    if version ~= BoardSave.FORMAT_VERSION then
        return "the save has format version " .. tostring(version) .. ", the supported version is " ..
            BoardSave.FORMAT_VERSION
    end
    return nil
end

--- Report whether the save holds a format version other than the one `read` accepts. A save without a version is
-- damaged, not of another format.
function BoardSave.otherFormat(xml)
    local version = xml.getInt(VERSION_PATH)
    return version ~= nil and version ~= BoardSave.FORMAT_VERSION
end

--- Read a saved count: a whole number from 0 to `maximum`. Returns it, or nil and the reason.
local function readCount(xml, path, maximum)
    local count = xml.getInt(path)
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

--- Read one saved record. An absent path leaves its field nil for JobBoard.fromRecords to judge.
-- Returns the record, or nil and the reason a number field holds no finite number.
local function readRecord(xml, index)
    local record = {}
    for _, field in ipairs(FIELDS) do -- bound: thirteen record fields
        local name, kind = field[1], field[2]
        local value = xml.getString(jobPath(index, name))
        if value ~= nil and kind == "number" then
            local number = tonumber(value)
            if number == nil or number ~= number or number == math.huge or number == -math.huge then
                return nil, "job " .. index .. " field " .. name .. " is no finite number: " .. tostring(value)
            end
            value = number
        end
        record[name] = value
    end
    return record
end

--- Read `count` saved records. Returns the array, or nil and the reason.
local function readRecords(xml, count)
    local records = {}
    for index = 1, count do -- bound: count <= MAX_JOBS
        local record, problem = readRecord(xml, index)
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

--- Return nil when the save holds the checksum of `board`, the board rebuilt from it, else a reason.
local function checksumProblem(xml, board)
    local stored = xml.getInt(CHECKSUM_PATH)
    if stored == nil then
        return "the save has no checksum"
    end
    local records, retired = JobBoard.toRecords(board)
    if records == nil then
        return retired
    end
    if stored ~= checksum(records, retired) then
        return "the checksum of the save differs"
    end
    return nil
end

--- Rebuild the board saved through `xml`. Returns the board, or nil and the reason.
function BoardSave.read(xml)
    local problem = versionProblem(xml)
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
    local records, badRecord = readRecords(xml, jobCount)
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
    local mismatch = checksumProblem(xml, board)
    if mismatch ~= nil then
        return nil, mismatch
    end
    return board
end

--- Return the name of the first record field that differs between two records, or nil.
local function differingField(record, other)
    for _, field in ipairs(FIELDS) do -- bound: thirteen record fields
        if record[field[1]] ~= other[field[1]] then
            return field[1]
        end
    end
    return nil
end

--- Compare what `board` and `stored` save: every field of every job and every retired id, in their order.
-- Returns true, or nil and the reason, which names what `stored` holds differently.
function BoardSave.matches(board, stored)
    local wanted, wantedRetired = JobBoard.toRecords(board)
    if wanted == nil then
        return nil, wantedRetired
    end
    local others, otherRetired = JobBoard.toRecords(stored)
    if others == nil then
        return nil, otherRetired
    end
    if #wanted ~= #others then
        return nil, "the number of jobs differs: " .. #others .. " instead of " .. #wanted
    end
    for index, record in ipairs(wanted) do -- bound: MAX_JOBS records
        local name = differingField(record, others[index])
        if name ~= nil then
            return nil, "job " .. index .. " field " .. name .. " differs"
        end
    end
    if #wantedRetired ~= #otherRetired then
        return nil, "the number of retired ids differs: " .. #otherRetired .. " instead of " .. #wantedRetired
    end
    for index, id in ipairs(wantedRetired) do -- bound: MAX_RETIRED ids
        if otherRetired[index] ~= id then
            return nil, "retired id " .. index .. " differs"
        end
    end
    return true
end

FaeBoardSave = BoardSave
return BoardSave

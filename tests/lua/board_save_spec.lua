-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/BoardSave.lua, run outside the game.
-- usage: lua5.1 board_save_spec.lua <JobLifecycle.lua> <JobBoard.lua> <Receipts.lua> <BoardSave.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

local Jobs = dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
local Save = dofile(arg[4])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

local VERSION = "bullshiftJobBoard#formatVersion"
local JOB_COUNT = "bullshiftJobBoard#jobCount"
local RETIRED_COUNT = "bullshiftJobBoard#retiredCount"
local CHECKSUM = "bullshiftJobBoard#checksum"
local REJECTED = "bullshiftJobBoard#rejected"
local DIFFERS = "the checksum of the save differs"
--- The checksum of one open job from spec("job-1"); a change of the algorithm or of its input changes it.
local LEGACY_PINNED, FAE_PINNED, PINNED = 1185093805, 91344316, 11925673
local RECEIPT_COUNT = "bullshiftJobBoard#receiptCount"
local SCOPE = "bullshiftJobBoard#receiptScope"
local FIRST = "bullshiftJobBoard.receipts.receipt(0)#"
local SECOND = "bullshiftJobBoard.receipts.receipt(1)#"
local EMPTY = assert(Receipts.new("bullshift"))

--- Return an in-memory adapter that keeps strings and integers apart and logs every write and read path.
local function memory()
    local xml = { strings = {}, ints = {}, writes = {}, reads = {} }
    xml.setString = function(path, value)
        assert(type(value) == "string", "setString needs a string at " .. path)
        xml.strings[path] = value
        xml.writes[#xml.writes + 1] = path
    end
    xml.setInt = function(path, value)
        assert(type(value) == "number" and value % 1 == 0, "setInt needs an integer at " .. path)
        xml.ints[path] = value
        xml.writes[#xml.writes + 1] = path
    end
    xml.getString = function(path)
        xml.reads[#xml.reads + 1] = path
        return xml.strings[path]
    end
    xml.getInt = function(path)
        xml.reads[#xml.reads + 1] = path
        return xml.ints[path]
    end
    return xml
end

local function spec(id)
    return { id = id, source = "silo-north", destination = "mill-east", cargo = "WHEAT", quantity = 18000 }
end

--- Return a board holding one open job per id, added in the order given.
local function boardWith(ids)
    local board = Board.new()
    for _, id in ipairs(ids) do -- bound: ids given
        assert(Board.add(board, spec(id)))
    end
    return board
end

--- Write the board with the supplied ledger or an empty one into a fresh adapter.
local function saved(board, ledger)
    local xml = memory()
    expectEqual(assert(Save.write(board, xml, ledger or EMPTY)), true, "write result")
    return xml
end

--- Require two record or id arrays to hold the same entries with the same fields.
local function expectSame(actual, expected, what)
    expectEqual(#actual, #expected, what .. " length")
    for index, entry in ipairs(expected) do -- bound: entries of the array
        if type(entry) == "table" then
            for name, value in pairs(entry) do -- bound: record fields
                expectEqual(actual[index][name], value, what .. " " .. index .. " " .. name)
            end
            for name in pairs(actual[index]) do -- bound: record fields
                assert(entry[name] ~= nil, what .. " " .. index .. " has an extra field " .. name)
            end
        else
            expectEqual(actual[index], entry, what .. " " .. index)
        end
    end
end

--- Save the board, read it back and require the same records and retired ids. Returns the read board.
local function expectRoundTrip(board)
    local records, retired = Board.toRecords(board)
    local restored = assert(Save.read(saved(board)))
    local again, retiredAgain = Board.toRecords(restored)
    expectSame(again, records, "record")
    expectSame(retiredAgain, retired, "retired id")
    return restored
end

--- Return a board with a job in every state, two released jobs, custody of 0.1 and 1/3, and one retired id.
local function mixedBoard()
    local board = boardWith({ "gone", "open", "cancelled", "handed-back", "claimed", "active", "finished" })
    local epochs = {}
    for _, id in ipairs({ "gone", "cancelled", "handed-back", "claimed", "active", "finished" }) do -- bound: six
        epochs[id] = assert(Board.claim(board, id, "player-1"))
    end
    assert(Board.cancel(board, "cancelled", "player-1", epochs.cancelled))
    assert(Board.handBack(board, "handed-back", "player-1", epochs["handed-back"]))
    for _, id in ipairs({ "gone", "active", "finished" }) do -- bound: three ids
        assert(Board.start(board, id, "player-1", epochs[id]))
    end
    assert(Board.recordCustody(board, "active", "player-1", epochs.active,
        { loaded = 0.1, delivered = 1 / 3, carrier = "trailer-7" }))
    assert(Board.finish(board, "gone", "player-1", epochs.gone))
    expectEqual(assert(Board.removeFinished(board)), 1, "removed")
    assert(Board.finish(board, "finished", "player-1", epochs.finished))
    return board
end

--- Require `read` to refuse the save of a one-job board after `change` damaged it.
local function expectDamaged(fragment, change)
    local xml = saved(boardWith({ "job-1" }))
    change(xml)
    expectRefused(fragment, Save.read(xml))
end

case("the constants name the root and version 2", function()
    expectEqual(Save.ROOT, "bullshiftJobBoard", "root")
    expectEqual(Save.FORMAT_VERSION, 2, "version")
    expectEqual(BullShiftBoardSave, Save, "global")
end)

case("an empty board writes and reads back as an empty board", function()
    local xml = saved(Board.new())
    expectEqual(xml.ints[VERSION], 2, "version")
    expectEqual(xml.ints[JOB_COUNT], 0, "jobs")
    expectEqual(xml.ints[RETIRED_COUNT], 0, "retired ids")
    local board = assert(Save.read(xml))
    expectEqual(#assert(Board.list(board)), 0, "restored jobs")
    assert(Board.add(board, spec("job-1")))
end)

case("the layout indexes jobs and retired ids from 0 and leaves nil fields out", function()
    local xml = saved(mixedBoard())
    expectEqual(xml.strings["bullshiftJobBoard.jobs.job(0)#id"], "open", "first job")
    expectEqual(xml.strings["bullshiftJobBoard.jobs.job(5)#id"], "finished", "last job")
    expectEqual(xml.strings["bullshiftJobBoard.jobs.job(6)#id"], nil, "past the last job")
    expectEqual(xml.strings["bullshiftJobBoard.jobs.job(0)#claimant"], nil, "nil field")
    expectEqual(xml.strings["bullshiftJobBoard.retired.id(0)#value"], "gone", "retired id")
end)

case("a job in every state and the retired ids survive the round trip", function()
    local board = expectRoundTrip(mixedBoard())
    expectRefused("removed from this board", Board.add(board, spec("gone")))
    local states = { open = "open", cancelled = "open", claimed = "claimed", active = "active", finished = "finished" }
    for id, state in pairs(states) do -- bound: five ids
        expectEqual(assert(Board.get(board, id)).state, state, id)
    end
end)

case("custody amounts and numbers keep every digit", function()
    local board = mixedBoard()
    assert(Board.add(board, { id = "third", source = "a", destination = "b", cargo = "c", quantity = 2 / 3 }))
    local restored = expectRoundTrip(board)
    local custody = assert(Board.custody(restored, "active"))
    expectEqual(custody.loaded, 0.1, "loaded")
    expectEqual(custody.delivered, 1 / 3, "delivered")
    expectEqual(assert(Board.get(restored, "third")).quantity, 2 / 3, "quantity")
    local xml = saved(board)
    expectEqual(xml.strings["bullshiftJobBoard.jobs.job(4)#loaded"], "0.10000000000000001", "number text")
end)

case("text with quotes, markup characters and non-ASCII letters passes through unchanged", function()
    local id = "a\"b'c&d<e>f \195\164\195\182\195\188\195\159"
    local board = boardWith({ id })
    assert(Board.claim(board, id, id))
    local xml = saved(board)
    expectEqual(xml.strings["bullshiftJobBoard.jobs.job(0)#claimant"], id, "written text")
    expectEqual(assert(Board.get(assert(Save.read(xml)), id)).claimant, id, "read text")
end)

case("a board of MAX_JOBS jobs survives the round trip", function()
    local board = Board.new()
    for index = 1, Board.MAX_JOBS do -- bound: MAX_JOBS
        assert(Board.add(board, spec("job-" .. index)))
    end
    expectEqual(#assert(Board.list(expectRoundTrip(board))), 256, "jobs")
end)

case("MAX_RETIRED retired ids survive the round trip", function()
    local ids = {}
    for index = 1, Board.MAX_RETIRED do -- bound: MAX_RETIRED
        ids[index] = "old-" .. index
    end
    expectRoundTrip(assert(Board.fromRecords({}, ids)))
end)

case("write puts the format version last", function()
    local xml = saved(mixedBoard())
    expectEqual(xml.writes[#xml.writes], VERSION, "last write")
    for index = 1, #xml.writes - 1 do -- bound: writes made
        assert(xml.writes[index] ~= VERSION, "the version was written early")
    end
end)

case("write writes nothing when toRecords refuses", function()
    local board = boardWith({ "job-1" })
    assert(Board.get(board, "job-1")).quantity = -1
    local xml = memory()
    expectRefused("job 1 on the board cannot be saved", Save.write(board, xml, EMPTY))
    expectEqual(#xml.writes, 0, "writes")
    expectRefused("board must be a table", Save.write(nil, xml, EMPTY))
    expectEqual(#xml.writes, 0, "writes")
end)

case("write refuses a record field the format does not store", function()
    local original = Board.toRecords
    Board.toRecords = function(board)
        local records, retired = original(board)
        records[1].priority = 1
        return records, retired
    end
    local xml = memory()
    local result, reason = Save.write(boardWith({ "job-1" }), xml, EMPTY)
    Board.toRecords = original
    expectRefused("does not store: priority", result, reason)
    expectEqual(#xml.writes, 0, "writes")
end)

case("read refuses a save without a format version", function()
    expectRefused("has no format version", Save.read(memory()))
    expectDamaged("has no format version", function(xml) xml.ints[VERSION] = nil end)
end)

case("read checks the version first and names the found and the supported version", function()
    for _, version in ipairs({ 0, 3 }) do -- bound: two versions
        local xml = saved(boardWith({ "job-1" }))
        xml.ints[VERSION] = version
        expectRefused("format version " .. version .. ", the supported versions are 1 and 2", Save.read(xml))
        expectEqual(table.concat(xml.reads, ","), VERSION, "paths read")
    end
end)

case("otherFormat tells another version from a damaged save", function()
    local xml = saved(boardWith({ "job-1" }))
    expectEqual(Save.otherFormat(xml), false, "the supported version")
    expectEqual(Save.otherFormat(memory()), false, "no version")
    for _, version in ipairs({ 0, 3 }) do -- bound: two versions
        xml.ints[VERSION] = version
        expectEqual(Save.otherFormat(xml), true, "version " .. version)
    end
end)

case("read refuses a bad job count", function()
    expectDamaged("no count " .. JOB_COUNT, function(xml) xml.ints[JOB_COUNT] = nil end)
    expectDamaged(JOB_COUNT .. " is negative", function(xml) xml.ints[JOB_COUNT] = -1 end)
    expectDamaged(JOB_COUNT .. " is not a whole number", function(xml) xml.ints[JOB_COUNT] = 0.5 end)
    expectDamaged(JOB_COUNT .. " is 257, above the limit 256", function(xml) xml.ints[JOB_COUNT] = 257 end)
end)

case("read refuses a bad retired count", function()
    expectDamaged("no count " .. RETIRED_COUNT, function(xml) xml.ints[RETIRED_COUNT] = nil end)
    expectDamaged(RETIRED_COUNT .. " is negative", function(xml) xml.ints[RETIRED_COUNT] = -1 end)
    expectDamaged(RETIRED_COUNT .. " is not a whole number", function(xml) xml.ints[RETIRED_COUNT] = 1.5 end)
    expectDamaged(RETIRED_COUNT .. " is 4097, above the limit 4096", function(xml) xml.ints[RETIRED_COUNT] = 4097 end)
end)

case("read refuses a number text that is no finite number and names job and field", function()
    for _, text in ipairs({ "", "abc", "1,5", "inf", "-inf", "nan", "1e999" }) do -- bound: seven texts
        expectDamaged("job 1 field quantity is no finite number", function(xml)
            xml.strings["bullshiftJobBoard.jobs.job(0)#quantity"] = text
        end)
    end
    expectDamaged("job 1 field custodyEpoch is no finite number", function(xml)
        xml.strings["bullshiftJobBoard.jobs.job(0)#custodyEpoch"] = "x"
    end)
end)

case("read refuses a missing retired id", function()
    expectDamaged("retired id 1 is missing", function(xml) xml.ints[RETIRED_COUNT] = 1 end)
end)

case("read passes on what JobBoard.fromRecords refuses", function()
    expectDamaged("record 1: job field id", function(xml) xml.strings["bullshiftJobBoard.jobs.job(0)#id"] = nil end)
    expectDamaged("record 2: job field id", function(xml) xml.ints[JOB_COUNT] = 2 end)
    expectDamaged("record 1: job state lost is unknown", function(xml)
        xml.strings["bullshiftJobBoard.jobs.job(0)#state"] = "lost"
    end)
    expectDamaged("record 1: job job-1 was removed", function(xml)
        xml.ints[RETIRED_COUNT] = 1
        xml.strings["bullshiftJobBoard.retired.id(0)#value"] = "job-1"
    end)
    expectDamaged("retired id old repeats", function(xml)
        xml.ints[RETIRED_COUNT] = 2
        xml.strings["bullshiftJobBoard.retired.id(0)#value"] = "old"
        xml.strings["bullshiftJobBoard.retired.id(1)#value"] = "old"
    end)
    local xml = saved(boardWith({ "job-1", "job-2" }))
    xml.strings["bullshiftJobBoard.jobs.job(1)#id"] = "job-1"
    expectRefused("record 2 repeats job id job-1", Save.read(xml))
end)

--- Return the saved fields of the mixed board after `change`, rebuilt as a board.
local function changedBoard(change)
    local records, retired = Board.toRecords(mixedBoard())
    change(records, retired)
    return assert(Board.fromRecords(records, retired))
end

--- Require `value` to be a checksum: a whole number that fits a signed 32 bit integer and is not negative.
local function expectChecksum(value)
    expectEqual(type(value), "number", "checksum type")
    expectEqual(value % 1, 0, "whole number")
    expectEqual(value >= 0 and value <= 2147483646, true, "range of " .. value)
end

case("write stores the checksum of the board before the version", function()
    local xml = saved(boardWith({ "job-1" }))
    expectEqual(xml.ints[CHECKSUM], PINNED, "checksum of one open job")
    expectEqual(xml.writes[#xml.writes - 1], CHECKSUM, "written before the version")
    expectRoundTrip(boardWith({ "job-1" }))
    expectChecksum(saved(Board.new()).ints[CHECKSUM])
end)

case("read refuses a save without a checksum", function()
    expectDamaged("the save has no checksum", function(xml) xml.ints[CHECKSUM] = nil end)
    local empty = saved(Board.new())
    empty.ints[CHECKSUM] = nil
    expectRefused("the save has no checksum", Save.read(empty))
end)

case("read refuses another checksum", function()
    for _, step in ipairs({ -1, 1 }) do -- bound: two neighbours
        expectDamaged(DIFFERS, function(xml) xml.ints[CHECKSUM] = xml.ints[CHECKSUM] + step end)
    end
end)

--- Changes of a saved mixed board that JobBoard still accepts: name and change.
local CHANGED = {
    { "string field", function(xml) xml.strings["bullshiftJobBoard.jobs.job(0)#cargo"] = "BARLEY" end },
    { "number field", function(xml) xml.strings["bullshiftJobBoard.jobs.job(0)#quantity"] = "18000.000000000004" end },
    { "carrier", function(xml) xml.strings["bullshiftJobBoard.jobs.job(4)#carrier"] = "trailer-9" end },
    { "dropped optional field", function(xml)
        xml.strings["bullshiftJobBoard.jobs.job(2)#releaseReason"] = nil
        xml.strings["bullshiftJobBoard.jobs.job(2)#claimEpoch"] = "0"
    end },
    { "one job less", function(xml) xml.ints[JOB_COUNT] = 5 end },
    { "no jobs", function(xml) xml.ints[JOB_COUNT] = 0 end },
    { "one retired id less", function(xml) xml.ints[RETIRED_COUNT] = 0 end },
    { "changed retired id", function(xml) xml.strings["bullshiftJobBoard.retired.id(0)#value"] = "went" end },
}

case("read refuses a saved board with a changed or a dropped value", function()
    for _, entry in ipairs(CHANGED) do -- bound: eight changes
        local xml = saved(mixedBoard())
        entry[2](xml)
        local board, reason = Save.read(xml)
        expectEqual(board, nil, entry[1] .. " board")
        expectEqual(reason, DIFFERS, entry[1])
    end
end)

case("read refuses a save that lost one optional field", function()
    local xml = saved(mixedBoard())
    xml.strings["bullshiftJobBoard.jobs.job(4)#carrier"] = nil
    expectRefused("record 5: job carrier must be a non-empty string", Save.read(xml))
end)

case("read refuses a character moved between neighbouring fields", function()
    expectDamaged(DIFFERS, function(xml)
        xml.strings["bullshiftJobBoard.jobs.job(0)#source"] = "silo-nort"
        xml.strings["bullshiftJobBoard.jobs.job(0)#destination"] = "hmill-east"
    end)
end)

case("the checksum of a long board is a whole number in range", function()
    local records = Board.toRecords(boardWith({ "job-1" }))
    local ids = {}
    for index = 1, Board.MAX_RETIRED do -- bound: MAX_RETIRED
        ids[index] = "old-" .. index .. string.rep("\255", 32)
    end
    local board = assert(Board.fromRecords(records, ids))
    expectChecksum(saved(board).ints[CHECKSUM])
    expectRoundTrip(board)
end)

case("matches accepts a board read back and two empty boards", function()
    local board = mixedBoard()
    local stored, ledger = Save.read(saved(board))
    expectEqual(Save.matches(board, stored, EMPTY, ledger), true, "read back")
    expectEqual(Save.matches(Board.new(), Board.new(), EMPTY, EMPTY), true, "empty")
end)

case("matches refuses a missing or an extra job", function()
    local short = changedBoard(function(records) records[#records] = nil end)
    expectRefused("the number of jobs differs: 5 instead of 6", Save.matches(mixedBoard(), short, EMPTY, EMPTY))
    expectRefused("the number of jobs differs: 6 instead of 5", Save.matches(short, mixedBoard(), EMPTY, EMPTY))
end)

case("matches names the first job field that differs", function()
    local cargo = changedBoard(function(records) records[1].cargo = "BARLEY" end)
    expectRefused("job 1 field cargo differs", Save.matches(mixedBoard(), cargo, EMPTY, EMPTY))
    local last = changedBoard(function(records) records[5].carrier = "trailer-9" end)
    expectRefused("job 5 field carrier differs", Save.matches(mixedBoard(), last, EMPTY, EMPTY))
    local digit = changedBoard(function(records) records[6].quantity = 18000.000000000004 end)
    expectRefused("job 6 field quantity differs", Save.matches(mixedBoard(), digit, EMPTY, EMPTY))
end)

case("matches refuses a missing, an extra or a changed retired id", function()
    local none = changedBoard(function(_, retired) retired[1] = nil end)
    expectRefused("the number of retired ids differs: 0 instead of 1", Save.matches(mixedBoard(), none, EMPTY, EMPTY))
    expectRefused("the number of retired ids differs: 1 instead of 0", Save.matches(none, mixedBoard(), EMPTY, EMPTY))
    local other = changedBoard(function(_, retired) retired[1] = "went" end)
    expectRefused("retired id 1 differs", Save.matches(mixedBoard(), other, EMPTY, EMPTY))
end)

case("matches refuses a value that is not a board on either side", function()
    expectRefused("board must", Save.matches(nil, Board.new(), EMPTY, EMPTY))
    expectRefused("board must", Save.matches(Board.new(), nil, EMPTY, EMPTY))
end)

--- Return the set calls Save.write makes for `board`, in order.
local function setCalls(board)
    local calls = {}
    local function recorder(setter)
        return function(path, value) calls[#calls + 1] = { setter = setter, path = path, value = value } end
    end
    local xml = { setString = recorder("setString"), setInt = recorder("setInt") }
    expectEqual(assert(Save.write(board, xml, EMPTY)), true, "write result")
    return calls
end

--- Make the first `last` of `calls` on `xml`, leaving out the one at `skipped`, and return `xml`.
local function applyCalls(xml, calls, last, skipped)
    for position = 1, last do -- bound: calls of one write
        local call = calls[position]
        if position ~= skipped then
            xml[call.setter](call.path, call.value)
        end
    end
    return xml
end

--- Return a board with the one job "job-1", claimed, and its custody epoch.
local function claimedBoard()
    local board = boardWith({ "job-1" })
    return board, assert(Board.claim(board, "job-1", "player-1"))
end

--- Return the pairs of an old and a new board: more jobs and a retired id, then one other field, state or quantity.
local function boardPairs()
    local grown = boardWith({ "gone", "job-1", "job-2" })
    local epoch = assert(Board.claim(grown, "gone", "player-1"))
    assert(Board.start(grown, "gone", "player-1", epoch))
    assert(Board.finish(grown, "gone", "player-1", epoch))
    expectEqual(assert(Board.removeFinished(grown)), 1, "removed")
    local started, startEpoch = claimedBoard()
    assert(Board.start(started, "job-1", "player-1", startEpoch))
    local records, retired = Board.toRecords(boardWith({ "job-1" }))
    records[1].quantity = 9000
    return {
        { name = "more jobs", old = boardWith({ "job-1" }), new = grown },
        { name = "state", old = claimedBoard(), new = started },
        { name = "quantity", old = boardWith({ "job-1" }), new = assert(Board.fromRecords(records, retired)) },
    }
end

--- Require `read` to refuse `xml`, or to give a board that matches one of `boards`.
local function expectRefusedOrOneOf(xml, boards, where)
    local board, ledger = Save.read(xml)
    if board == nil then
        return
    end
    for _, wanted in ipairs(boards) do -- bound: two boards
        if Save.matches(wanted, board, EMPTY, ledger) then
            return
        end
    end
    error(where .. ": read gave a board that is not one of those saved", 0)
end

case("a write that stopped early in an empty document is refused", function()
    for _, pair in ipairs(boardPairs()) do -- bound: three pairs
        local calls = setCalls(pair.new)
        for last = 0, #calls - 1 do -- bound: calls of one write
            local board = Save.read(applyCalls(memory(), calls, last))
            expectEqual(board, nil, pair.name .. " after " .. last .. " calls")
        end
    end
end)

case("a write that left one call out is refused or reads as the new board", function()
    for _, pair in ipairs(boardPairs()) do -- bound: three pairs
        local calls = setCalls(pair.new)
        for skipped = 1, #calls do -- bound: calls of one write
            local xml = applyCalls(memory(), calls, #calls, skipped)
            expectRefusedOrOneOf(xml, { pair.new }, pair.name .. " without call " .. skipped)
        end
    end
end)

case("a write that stopped early over an old document reads as the old board, the new one or not at all", function()
    for _, pair in ipairs(boardPairs()) do -- bound: three pairs
        local forward = setCalls(pair.new)
        local backward = {}
        for position = #forward, 1, -1 do -- bound: calls of one write
            backward[#backward + 1] = forward[position]
        end
        for order, calls in pairs({ forward = forward, backward = backward }) do -- bound: two orders
            for last = 0, #calls do -- bound: calls of one write
                local xml = applyCalls(saved(pair.old), calls, last)
                local where = pair.name .. " " .. order .. " after " .. last .. " calls"
                expectRefusedOrOneOf(xml, { pair.old, pair.new }, where)
            end
        end
    end
end)

--- Include a job absent from both board lists and measurements that require full precision.
local function mixedLedger(scope, claimant)
    local ledger = assert(Receipts.new(scope or "farm"))
    local function record(kind, before, after, stock, left)
        assert(Receipts.record(ledger, {
            id = assert(Receipts.nextId(ledger, "removed")), job = "removed", epoch = 7,
            claimant = claimant or "driver", kind = kind, place = kind == "unload" and "mill" or "silo",
            cargo = "Wheat", unit = "l", carrier = "tractor", tolerance = 0.1,
            carrierBefore = before, carrierAfter = after, placeBefore = stock, placeAfter = left,
        }))
    end
    record("load", 0, 20 + 1 / 3, 50, 30 - 1 / 3)
    record("unload", 20 + 1 / 3, 10)
    record("giveBack", 10, 5, 0, 2)
    return ledger
end

--- Move the paths of a complete document to another root without recomputing the checksum.
local function underRoot(xml, root)
    local other = memory()
    for path, value in pairs(xml.ints) do -- bound: integer attributes of one board
        other.ints[root .. path:sub(#Save.ROOT + 1)] = value
    end
    for path, value in pairs(xml.strings) do -- bound: string attributes of one board
        other.strings[root .. path:sub(#Save.ROOT + 1)] = value
    end
    return other
end

--- Only the named root may supply attributes, even when the document holds a valid board elsewhere.
case("read accepts only the two board roots and defaults to BullShift", function()
    local xml = saved(mixedBoard())
    local old = underRoot(xml, "faeJobBoard")
    assert(Save.read(old, "faeJobBoard"))
    assert(Save.read(xml, "bullshiftJobBoard"))
    expectRefused("no format version", Save.read(old))
    expectRefused("no format version", Save.read(xml, "faeJobBoard"))
    for _, root in ipairs({ "otherBoard", "", false, 1, {} }) do -- bound: five invalid roots
        local wrong = underRoot(xml, tostring(root))
        expectRefused("root", Save.read(wrong, root))
        expectEqual(#wrong.reads, 0, "unknown root lookups")
    end
    old.ints["faeJobBoard#formatVersion"] = 3
    expectEqual(Save.otherFormat(old, "faeJobBoard"), true, "old format 3")
    expectEqual(Save.otherFormat(old), false, "absent new version")
    expectRefused("format version 3", Save.read(old, "faeJobBoard"))
end)

--- Replay the original receipts and compare both the old checksum and the independently saved new scope.
case("old scope upgrades only after validating the original board and receipts", function()
    local board, ledger = mixedBoard(), mixedLedger("fae")
    local original = saved(board, ledger)
    original.ints[REJECTED] = 0
    local xml = underRoot(original, "faeJobBoard")
    local restored, imported, checksum, rejected = Save.read(xml, "faeJobBoard")
    assert(restored, imported)
    expectEqual(checksum, original.ints[CHECKSUM], "original checksum")
    expectEqual(rejected, 0, "old mark")
    local current = mixedLedger("bullshift")
    assert(Save.matches(board, restored, current, imported))
    local written = saved(restored, imported)
    expectEqual(written.strings[SCOPE], "bullshift", "new scope")
    expectEqual(written.ints[CHECKSUM], saved(board, current).ints[CHECKSUM], "new checksum")
    local again, replay = Save.read(written)
    assert(Save.matches(board, again, current, replay))
    local same, unchanged = Save.read(original)
    assert(Save.matches(board, same, ledger, unchanged))
    local farm, other = Save.read(underRoot(saved(board, mixedLedger()), "faeJobBoard"), "faeJobBoard")
    assert(Save.matches(board, farm, mixedLedger(), other))
    xml.strings["faeJobBoard#receiptScope"] = "bullshift"
    expectRefused(DIFFERS, Save.read(xml, "faeJobBoard"))
    xml.strings["faeJobBoard#receiptScope"] = "fae"
    xml.strings["faeJobBoard.receipts.receipt(0)#quantity"] = "1"
    expectRefused("disagrees", Save.read(xml, "faeJobBoard"))
end)

--- Force just the second replay to fail so an unavailable migrated ledger cannot look like success.
case("a failed scope change refuses the whole import", function()
    local old = underRoot(saved(mixedBoard(), mixedLedger("fae")), "faeJobBoard")
    local replay = Receipts.fromRecords
    --- Allow the original ledger to validate, then refuse the new scope.
    Receipts.fromRecords = function(records, scope)
        if scope == "bullshift" then return nil, "new ledger refused" end
        return replay(records, scope)
    end
    local ok, board, reason = pcall(Save.read, old, "faeJobBoard")
    Receipts.fromRecords = replay
    assert(ok, board)
    expectRefused("new ledger refused", board, reason)
end)

case("version 2 preserves ordered receipt measurements and derived fields", function()
    local ledger = mixedLedger()
    local xml = saved(Board.new(), ledger)
    expectEqual(xml.ints[VERSION], 2, "format")
    expectEqual(xml.writes[#xml.writes], VERSION, "last")
    expectEqual(xml.ints[RECEIPT_COUNT], 3, "count")
    expectEqual(xml.strings[SCOPE], "farm", "scope")
    expectEqual(xml.strings[FIRST .. "tolerance"], "0.10000000000000001", "full precision")
    expectEqual(xml.strings[FIRST .. "state"], "verified", "load")
    expectEqual(xml.strings[SECOND .. "state"], "observed", "unload")
    expectEqual(xml.strings[SECOND .. "placeBefore"], nil, "optional reading")
    expectEqual(xml.strings["bullshiftJobBoard.receipts.receipt(2)#state"], "mismatch", "giveBack")
    local board, restored = Save.read(xml)
    assert(board, restored)
    expectEqual(assert(Receipts.toRecords(restored)).scope, "farm", "read scope")
    expectSame(assert(Receipts.list(restored)), assert(Receipts.list(ledger)), "receipt")
    expectEqual(Receipts.nextId(restored, "removed"), "removed/4", "next id")
    expectEqual(Save.matches(board, board, ledger, restored), true, "equal receipts")
end)

case("write requires a ledger and refuses unknown receipt fields before writing", function()
    local xml = memory()
    expectRefused("ledger", Save.write(Board.new(), xml))
    expectRefused("not a ledger", Save.write(Board.new(), xml, {}))
    local original = Receipts.toRecords
    Receipts.toRecords = function(ledger)
        local records = assert(original(ledger))
        records.entries[1].extra = "unsupported"
        return records
    end
    local result, reason = Save.write(Board.new(), xml, mixedLedger())
    Receipts.toRecords = original
    expectRefused("does not store: extra", result, reason)
    expectEqual(#xml.writes, 0, "writes")
end)

case("write refuses an oversized receipt list before touching the document", function()
    local original = Receipts.toRecords
    Receipts.toRecords = function()
        local entries = {}
        for i = 1, 10001 do -- bound: one above the receipt limit
            entries[i] = {}
        end
        return { scope = "bullshift", entries = entries }
    end
    local xml = memory()
    local result, reason = Save.write(Board.new(), xml, EMPTY)
    Receipts.toRecords = original
    expectRefused("above the limit 10000", result, reason)
    expectEqual(#xml.writes, 0, "writes")
end)

case("read bounds the receipt count and requires the scope", function()
    expectDamaged("no count " .. RECEIPT_COUNT, function(xml) xml.ints[RECEIPT_COUNT] = nil end)
    expectDamaged("negative", function(xml) xml.ints[RECEIPT_COUNT] = -1 end)
    expectDamaged("whole number", function(xml) xml.ints[RECEIPT_COUNT] = 0.5 end)
    expectDamaged("above the limit 10000", function(xml) xml.ints[RECEIPT_COUNT] = 10001 end)
    expectDamaged("receipt 1 field epoch", function(xml)
        xml.ints[RECEIPT_COUNT] = 10000
        xml.strings[FIRST .. "epoch"] = "bad"
    end)
    expectDamaged("scope", function(xml) xml.strings[SCOPE] = nil end)
    expectDamaged("scope", function(xml) xml.strings[SCOPE] = "" end)
end)

case("read refuses the entire board on damaged receipt evidence", function()
    local changes = {
        { FIRST .. "id", nil, "id must" },
        { SECOND .. "id", "removed/1", "duplicate saved id" },
        { FIRST .. "epoch", "1.5", "positive whole number" },
        { FIRST .. "kind", "move", "kind must" },
        { FIRST .. "placeAfter", nil, "supplied together" },
        { FIRST .. "carrierBefore", "1e999", "receipt 1 field carrierBefore" },
        { FIRST .. "carrierAfter", "bad", "receipt 1 field carrierAfter" },
        { FIRST .. "carrierAfter", "0", "no carrier effect" },
        { FIRST .. "state", nil, "disagrees" },
        { SECOND .. "state", "verified", "disagrees" },
        { FIRST .. "quantity", "1", "disagrees" },
        { SECOND .. "quantity", nil, "disagrees" },
        { SECOND .. "unit", "kg", "unit and cargo" },
        { SECOND .. "job", "another", "exceeds" },
    }
    for _, change in ipairs(changes) do -- bound: fourteen damaged fields
        local xml = saved(mixedBoard(), mixedLedger())
        xml.strings[change[1]] = change[2]
        expectRefused(change[3], Save.read(xml))
    end
end)

case("checksum covers a changed receipt digit, scope and count", function()
    local xml = saved(Board.new(), mixedLedger())
    xml.strings[FIRST .. "epoch"] = "8"
    expectRefused(DIFFERS, Save.read(xml))
    xml.strings[FIRST .. "epoch"], xml.strings[SCOPE] = "7", "other"
    expectRefused(DIFFERS, Save.read(xml))
    xml.strings[SCOPE], xml.ints[RECEIPT_COUNT] = "farm", 2
    expectRefused(DIFFERS, Save.read(xml))
end)

case("each receipt scope retains its own version 2 checksum", function()
    local board = boardWith({ "job-1" })
    local old = saved(board, assert(Receipts.new("fae")))
    expectEqual(old.ints[CHECKSUM], FAE_PINNED, "original FAE receipt scope")
    local current = saved(board)
    expectEqual(current.ints[CHECKSUM], PINNED, "BullShift receipt scope")
    current.strings[SCOPE] = "fae"
    expectRefused(DIFFERS, Save.read(current))
end)

case("version 1 checks its original checksum and supplies an empty ledger", function()
    local xml = saved(boardWith({ "job-1" }))
    xml.ints[VERSION], xml.ints[CHECKSUM] = 1, LEGACY_PINNED
    xml.ints[RECEIPT_COUNT], xml.strings[SCOPE] = nil, nil
    expectEqual(Save.otherFormat(xml), false, "supported")
    local board, ledger = Save.read(xml)
    assert(board, ledger)
    expectEqual(Board.get(board, "job-1").quantity, 18000, "legacy job")
    expectEqual(#assert(Receipts.list(ledger)), 0, "empty")
    expectEqual(saved(board, ledger).ints[CHECKSUM], PINNED, "upgraded")
    xml.ints[CHECKSUM] = LEGACY_PINNED + 1
    expectRefused(DIFFERS, Save.read(xml))
end)

case("matches compares receipt scope, count and fields", function()
    local board, ledger = Board.new(), mixedLedger()
    expectRefused("receipt scope", Save.matches(board, board, ledger, mixedLedger("other")))
    expectRefused("number of receipts", Save.matches(board, board, ledger, assert(Receipts.new("farm"))))
    expectRefused("receipt 1 field claimant", Save.matches(board, board, ledger, mixedLedger("farm", "other")))
    expectRefused("ledger", Save.matches(board, board, nil, ledger))
    expectRefused("ledger", Save.matches(board, board, ledger, nil))
end)

case("a rejected mark round trips outside the checksum", function()
    local plain = saved(boardWith({ "job-1" }), mixedLedger())
    for _, mark in ipairs({ -0.0, 0, PINNED, 2147483646 }) do -- bound: four valid marks
        local expected = mark == 0 and 0 or mark
        local xml = memory()
        expectEqual(assert(Save.write(boardWith({ "job-1" }), xml, mixedLedger(), mark)), true, "write")
        expectEqual(xml.ints[REJECTED], expected, "stored mark")
        expectEqual(xml.ints[CHECKSUM], plain.ints[CHECKSUM], "checksum excludes mark")
        expectEqual(xml.writes[#xml.writes - 1], CHECKSUM, "checksum before version")
        expectEqual(xml.writes[#xml.writes], VERSION, "version last")
        local board, ledger, sum, rejected = Save.read(xml)
        assert(board and ledger)
        expectEqual(sum, plain.ints[CHECKSUM], "returned checksum")
        expectEqual(rejected, expected, "returned mark")
        expectEqual(Save.matches(boardWith({ "job-1" }), board, mixedLedger(), ledger), true, "records match")
    end
end)

case("a save without a rejected mark writes none and reads nil", function()
    local xml = saved(boardWith({ "job-1" }))
    expectEqual(xml.ints[REJECTED], nil, "no mark attribute")
    for _, path in ipairs(xml.writes) do -- bound: writes of one save
        assert(path ~= REJECTED, "unexpected rejected write")
    end
    local board, ledger, sum, rejected = Save.read(xml)
    assert(board and ledger)
    expectEqual(sum, PINNED, "returned checksum")
    expectEqual(rejected, nil, "nil mark")
end)

case("write and read refuse a rejected mark that is no checksum whole number", function()
    local invalid = { 0.5, -0.5, 0 / 0, math.huge, -math.huge, -1, 2147483647, "0", false, {} }
    for _, bad in ipairs(invalid) do -- bound: ten invalid marks
        local xml = memory()
        expectRefused("whole number from 0 to 2147483646", Save.write(boardWith({ "job-1" }), xml, EMPTY, bad))
        expectEqual(#xml.writes, 0, "writes on refused mark")
        local stored = saved(boardWith({ "job-1" }))
        stored.ints[REJECTED] = bad
        expectRefused("whole number from 0 to 2147483646", Save.read(stored))
    end
end)

case("format versions 1 and 2 with a rejected mark still read", function()
    local v1 = saved(boardWith({ "job-1" }))
    v1.ints[VERSION], v1.ints[CHECKSUM], v1.ints[REJECTED] = 1, LEGACY_PINNED, PINNED
    v1.ints[RECEIPT_COUNT], v1.strings[SCOPE] = nil, nil
    expectEqual(Save.otherFormat(v1), false, "v1 supported")
    local b1, l1, sum1, mark1 = Save.read(v1)
    assert(b1 and l1)
    expectEqual(Board.get(b1, "job-1").quantity, 18000, "v1 job")
    expectEqual(#assert(Receipts.list(l1)), 0, "v1 empty ledger")
    expectEqual(sum1, LEGACY_PINNED, "v1 checksum")
    expectEqual(mark1, PINNED, "v1 mark")
    local v2 = memory()
    expectEqual(assert(Save.write(boardWith({ "job-1" }), v2, mixedLedger(), LEGACY_PINNED)), true, "v2 write")
    expectEqual(Save.otherFormat(v2), false, "v2 supported")
    local b2, l2, sum2, mark2 = Save.read(v2)
    assert(b2 and l2)
    expectEqual(#assert(Receipts.list(l2)), 3, "v2 receipts")
    expectEqual(sum2, v2.ints[CHECKSUM], "v2 checksum")
    expectEqual(mark2, LEGACY_PINNED, "v2 mark")
end)

Spec.run()

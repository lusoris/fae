-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/JobBoard.lua, run outside the game.
-- usage: lua5.1 job_board_spec.lua <path to JobLifecycle.lua> <path to JobBoard.lua>
-- The board needs the lifecycle loaded first. Output and exit status come from tests/lua/spec_harness.lua.

local Jobs = dofile(arg[1])
local Board = dofile(arg[2])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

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

--- Return the ids of a job array, joined with commas.
local function idsOf(jobs)
    local ids = {}
    for index, job in ipairs(jobs) do -- bound: jobs given
        ids[index] = job.id
    end
    return table.concat(ids, ",")
end

--- Return a board with an open, a claimed, an active and a finished job (claimant player-1), and their epochs.
local function mixedBoard()
    local board = boardWith({ "open-1", "claimed-1", "active-1", "finished-1" })
    local epochs = {}
    for _, id in ipairs({ "claimed-1", "active-1", "finished-1" }) do -- bound: three ids
        epochs[id] = assert(Board.claim(board, id, "player-1"))
    end
    assert(Board.start(board, "active-1", "player-1", epochs["active-1"]))
    assert(Board.start(board, "finished-1", "player-1", epochs["finished-1"]))
    assert(Board.finish(board, "finished-1", "player-1", epochs["finished-1"]))
    return board, epochs
end

--- Return `count` saved records of open jobs with ids job-1 .. job-<count>.
local function openRecords(count)
    local records = {}
    for index = 1, count do -- bound: count
        records[index] = Jobs.toRecord(assert(Jobs.new(spec("job-" .. index))))
    end
    return records
end

case("a new board is empty", function()
    local board = Board.new()
    expectEqual(#assert(Board.list(board)), 0, "jobs")
    expectEqual(#assert(Board.toRecords(board)), 0, "records")
end)

case("add creates open jobs and list keeps the order they were added", function()
    local board = boardWith({ "job-b", "job-a", "job-c" })
    expectEqual(idsOf(assert(Board.list(board))), "job-b,job-a,job-c", "order")
    expectEqual(assert(Board.get(board, "job-a")).state, Jobs.OPEN, "state")
end)

case("add refuses invalid fields and leaves the board unchanged", function()
    local board = boardWith({ "job-1" })
    expectRefused("job field id", Board.add(board, spec("")))
    expectRefused("job fields must be a table", Board.add(board, nil))
    expectEqual(idsOf(assert(Board.list(board))), "job-1", "jobs")
end)

case("add refuses an id already on the board and keeps the first job", function()
    local board = boardWith({ "job-1" })
    local second = spec("job-1")
    second.cargo = "BARLEY"
    expectRefused("job job-1 is already on the board", Board.add(board, second))
    expectEqual(assert(Board.get(board, "job-1")).cargo, "WHEAT", "cargo")
    expectEqual(#assert(Board.list(board)), 1, "jobs")
end)

case("add accepts MAX_JOBS jobs and refuses one more", function()
    local board = Board.new()
    for index = 1, Board.MAX_JOBS do -- bound: MAX_JOBS
        assert(Board.add(board, spec("job-" .. index)))
    end
    expectRefused("the board is full", Board.add(board, spec("job-extra")))
    expectEqual(#assert(Board.list(board)), Board.MAX_JOBS, "jobs")
    expectRefused("no job job-extra", Board.get(board, "job-extra"))
end)

case("get returns the job by id and refuses an unknown id by name", function()
    local board = boardWith({ "job-1" })
    expectEqual(assert(Board.get(board, "job-1")).id, "job-1", "id")
    expectRefused("no job job-2 on the board", Board.get(board, "job-2"))
    expectRefused("job id must be a string, not a nil", Board.get(board, nil))
end)

case("list filters by state and keeps board order", function()
    local board = mixedBoard()
    assert(Board.claim(board, "open-1", "player-2"))
    expectEqual(idsOf(assert(Board.list(board, Jobs.CLAIMED))), "open-1,claimed-1", "claimed")
    expectEqual(idsOf(assert(Board.list(board, Jobs.ACTIVE))), "active-1", "active")
    expectEqual(idsOf(assert(Board.list(board, Jobs.OPEN))), "", "open")
end)

case("list refuses an unknown state and returns a new array", function()
    local board = boardWith({ "job-1" })
    expectRefused("job state paused is unknown", Board.list(board, "paused"))
    local jobs = assert(Board.list(board))
    jobs[1] = nil
    expectEqual(#assert(Board.list(board)), 1, "board jobs")
end)

case("claim race: the second claim on one id is refused and the first claimant keeps the job", function()
    local board = boardWith({ "job-1" })
    expectEqual(Board.claim(board, "job-1", "player-1"), 1, "first epoch")
    expectRefused("so claim is not allowed", Board.claim(board, "job-1", "player-2"))
    local job = assert(Board.get(board, "job-1"))
    expectEqual(job.claimant, "player-1", "claimant")
    expectEqual(job.claimEpoch, 1, "epoch")
end)

case("claim refuses an unknown id by name and an empty claimant", function()
    local board = boardWith({ "job-1" })
    expectRefused("no job job-9 on the board", Board.claim(board, "job-9", "player-1"))
    expectRefused("claimant must be a non-empty string", Board.claim(board, "job-1", ""))
end)

case("start and finish run through the board for the holder", function()
    local board = boardWith({ "job-1" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    expectEqual(Board.start(board, "job-1", "player-1", epoch), true, "start")
    expectEqual(Board.finish(board, "job-1", "player-1", epoch), true, "finish")
    expectEqual(assert(Board.get(board, "job-1")).state, Jobs.FINISHED, "state")
end)

case("board start reports custody from an earlier claim", function()
    local board = boardWith({ "job-2" })
    local old = assert(Board.claim(board, "job-2", "player-1"))
    assert(Board.recordCustody(board, "job-2", "player-1", old, { loaded = 0, delivered = 1000 }))
    assert(Board.handBack(board, "job-2", "player-1", old))
    local fresh = assert(Board.claim(board, "job-2", "auto-1"))
    expectRefused("job job-2 cannot start because custody was recorded under an earlier claim",
        Board.start(board, "job-2", "auto-1", fresh))
    expectEqual(assert(Board.get(board, "job-2")).state, Jobs.CLAIMED, "state")
end)

case("cancel and hand back run through the board and record why", function()
    local board = boardWith({ "job-1", "job-2" })
    local first = assert(Board.claim(board, "job-1", "player-1"))
    local second = assert(Board.claim(board, "job-2", "player-1"))
    expectEqual(Board.cancel(board, "job-1", "player-1", first), true, "cancel")
    expectEqual(Board.handBack(board, "job-2", "player-1", second), true, "hand back")
    expectEqual(assert(Board.get(board, "job-1")).releaseReason, "cancel", "job-1 reason")
    expectEqual(assert(Board.get(board, "job-2")).releaseReason, "handBack", "job-2 reason")
end)

case("holder calls refuse an unknown id, another claimant and a stale epoch", function()
    local board = boardWith({ "job-1" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    for _, call in ipairs({ Board.start, Board.finish, Board.cancel, Board.handBack }) do -- bound: four calls
        expectRefused("no job job-9", call(board, "job-9", "player-1", epoch))
    end
    expectRefused("no job job-9", Board.handOff(board, "job-9", "player-1", epoch, "auto-1"))
    expectRefused("is held by player-1", Board.start(board, "job-1", "player-2", epoch))
    expectRefused("is stale", Board.start(board, "job-1", "player-1", epoch + 1))
end)

case("hand off runs through the board: the next claimant holds the job with a new epoch", function()
    local board = boardWith({ "job-1", "job-2" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    assert(Board.start(board, "job-1", "player-1", epoch))
    expectEqual(Board.handOff(board, "job-1", "player-1", epoch, "auto-1"), epoch + 1, "returned epoch")
    local job = assert(Board.get(board, "job-1"))
    expectEqual(job.state, Jobs.ACTIVE, "state")
    expectEqual(job.claimant, "auto-1", "claimant")
    expectRefused("held by auto-1", Board.finish(board, "job-1", "player-1", epoch))
    expectEqual(assert(Board.get(board, "job-2")).state, Jobs.OPEN, "other job untouched")
    expectEqual(Board.finish(board, "job-1", "auto-1", epoch + 1), true, "next holder finishes")
end)

case("after a hand off releaseClaimant of the previous holder leaves the job and of the next hands it back", function()
    local board = boardWith({ "job-1" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    local next = assert(Board.handOff(board, "job-1", "player-1", epoch, "auto-1"))
    expectEqual(Board.releaseClaimant(board, "player-1"), 0, "previous holder holds nothing")
    expectEqual(assert(Board.get(board, "job-1")).claimant, "auto-1", "still handed off")
    expectEqual(Board.releaseClaimant(board, "auto-1"), 1, "next holder released")
    local job = assert(Board.get(board, "job-1"))
    expectEqual(job.state, Jobs.OPEN, "state")
    expectEqual(job.releaseReason, "handBack", "reason")
    expectRefused("is open", Board.start(board, "job-1", "auto-1", next))
end)

case("a handed-off job keeps the next holder's claim through toRecords and fromRecords", function()
    local board = boardWith({ "job-1" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    local next = assert(Board.handOff(board, "job-1", "player-1", epoch, "auto-1"))
    local loaded = assert(Board.fromRecords(assert(Board.toRecords(board))))
    expectRefused("held by auto-1", Board.start(loaded, "job-1", "player-1", epoch))
    expectEqual(Board.start(loaded, "job-1", "auto-1", next), true, "next holder starts after load")
end)

case("releaseClaimant hands back only the claimed and active jobs of that claimant", function()
    local board = mixedBoard()
    assert(Board.claim(board, "open-1", "player-2"))
    expectEqual(Board.releaseClaimant(board, "player-1"), 2, "released")
    for _, id in ipairs({ "claimed-1", "active-1" }) do -- bound: two ids
        local job = assert(Board.get(board, id))
        expectEqual(job.state, Jobs.OPEN, id .. " state")
        expectEqual(job.releaseReason, "handBack", id .. " reason")
    end
    expectEqual(assert(Board.get(board, "finished-1")).claimant, "player-1", "finished claimant")
    expectEqual(assert(Board.get(board, "open-1")).claimant, "player-2", "other claimant")
end)

case("fresh handback: after releaseClaimant the old epoch is stale and nothing resumes", function()
    local board = boardWith({ "job-1" })
    local old = assert(Board.claim(board, "job-1", "player-1"))
    expectEqual(Board.releaseClaimant(board, "player-1"), 1, "released")
    expectEqual(assert(Board.get(board, "job-1")).state, Jobs.OPEN, "open after release")
    local new = assert(Board.claim(board, "job-1", "player-2"))
    expectRefused("is held by player-2", Board.start(board, "job-1", "player-1", old))
    expectRefused("is stale", Board.start(board, "job-1", "player-2", old))
    expectEqual(Board.start(board, "job-1", "player-2", new), true, "new holder starts")
end)

case("releaseClaimant returns zero when the claimant holds nothing and refuses an empty claimant", function()
    local board = mixedBoard()
    expectEqual(Board.releaseClaimant(board, "player-9"), 0, "released")
    expectRefused("claimant must be a non-empty string", Board.releaseClaimant(board, ""))
    expectRefused("claimant must be a non-empty string", Board.releaseClaimant(board, nil))
end)

case("a refused releaseClaimant hands back none of the claimant's jobs", function()
    local board = boardWith({ "job-1", "job-2" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    assert(Board.claim(board, "job-2", "player-1"))
    -- Break the second job behind the board's back: its fields are the module's own, so only a caller that breaks
    -- that rule gets here, and the release must still change nothing.
    assert(Board.get(board, "job-2")).quantity = 0
    expectRefused("quantity must be a finite number above zero", Board.releaseClaimant(board, "player-1"))
    expectEqual(assert(Board.get(board, "job-1")).state, Jobs.CLAIMED, "first job still claimed")
    expectEqual(Board.start(board, "job-1", "player-1", epoch), true, "its holder still holds it")
end)

case("removeFinished drops finished jobs and keeps the others in order", function()
    local board = mixedBoard()
    assert(Board.add(board, spec("open-2")))
    expectEqual(Board.removeFinished(board), 1, "removed")
    expectEqual(idsOf(assert(Board.list(board))), "open-1,claimed-1,active-1,open-2", "kept")
    expectRefused("no job finished-1", Board.get(board, "finished-1"))
    expectEqual(Board.removeFinished(board), 0, "second pass")
    expectRefused("job finished-1 was removed from this board", Board.add(board, spec("finished-1")))
end)

case("toRecords and fromRecords keep every field and the order", function()
    local board = mixedBoard()
    assert(Board.cancel(board, "claimed-1", "player-1", 1))
    local loaded = assert(Board.fromRecords(assert(Board.toRecords(board))))
    expectEqual(idsOf(assert(Board.list(loaded))), "open-1,claimed-1,active-1,finished-1", "order")
    for _, job in ipairs(assert(Board.list(board))) do -- bound: four jobs
        local copy = assert(Board.get(loaded, job.id))
        for _, name in ipairs({ "id", "source", "destination", "cargo", "quantity", "state", "claimant",
            "claimEpoch", "releaseReason" }) do -- bound: nine fields
            expectEqual(copy[name], job[name], job.id .. " " .. name)
        end
    end
end)

case("toRecords returns copies and fromRecords keeps none of the records", function()
    local board = boardWith({ "job-1" })
    local records = assert(Board.toRecords(board))
    records[1].state = Jobs.FINISHED
    expectEqual(assert(Board.get(board, "job-1")).state, Jobs.OPEN, "board after record change")
    local saved = assert(Board.toRecords(board))
    local loaded = assert(Board.fromRecords(saved))
    saved[1].cargo = "BARLEY"
    expectEqual(assert(Board.get(loaded, "job-1")).cargo, "WHEAT", "loaded after record change")
end)

case("toRecords refuses a job changed by hand and names its place instead of saving a hole", function()
    local board = boardWith({ "job-1", "job-2" })
    assert(Board.get(board, "job-2")).state = "lost"
    expectRefused("job 2 on the board cannot be saved: job must be a valid job: job state lost is unknown",
        Board.toRecords(board))
end)

case("fromRecords accepts MAX_JOBS records and an empty array, and refuses one record more", function()
    expectEqual(#assert(Board.list(assert(Board.fromRecords(openRecords(Board.MAX_JOBS))))), Board.MAX_JOBS, "full")
    expectEqual(#assert(Board.list(assert(Board.fromRecords({})))), 0, "empty")
    expectRefused("more than " .. Board.MAX_JOBS .. " jobs", Board.fromRecords(openRecords(Board.MAX_JOBS + 1)))
end)

case("fromRecords refuses a non-table and a table that is not an array 1..n", function()
    local record = openRecords(1)[1]
    expectRefused("records must be a table", Board.fromRecords(nil))
    expectRefused("records must be a table", Board.fromRecords("job-1"))
    expectRefused("found key 1.5", Board.fromRecords({ record, [1.5] = record }))
    expectRefused("found a key of type string", Board.fromRecords({ record, name = record }))
    expectRefused("found key 0", Board.fromRecords({ [0] = record }))
    expectRefused("entry 1 is missing", Board.fromRecords({ [2] = record }))
end)

case("fromRecords names the index of a refused record and the id it repeats", function()
    local records = openRecords(3)
    records[2].state = "paused"
    expectRefused("record 2: job state paused is unknown", Board.fromRecords(records))
    records = openRecords(3)
    records[3].id = "job-1"
    expectRefused("record 3 repeats job id job-1", Board.fromRecords(records))
end)

--- Return a board whose job-1 is active for player-1 with 9000 loaded on trailer-7, and the claim epoch.
local function loadedBoard()
    local board = boardWith({ "job-1", "job-2" })
    local epoch = assert(Board.claim(board, "job-1", "player-1"))
    assert(Board.start(board, "job-1", "player-1", epoch))
    expectEqual(Board.recordCustody(board, "job-1", "player-1", epoch, { loaded = 9000, carrier = "trailer-7",
        delivered = 0 }), true, "record custody")
    return board, epoch
end

case("custody runs through the board: the holder records it and a cancel keeps it on the board", function()
    local board, epoch = loadedBoard()
    local custody = assert(Board.custody(board, "job-1"))
    expectEqual(custody.loaded, 9000, "kept load")
    expectEqual(custody.carrier, "trailer-7", "kept carrier")
    expectEqual(custody.current, true, "current before cancel")
    assert(Board.cancel(board, "job-1", "player-1", epoch))
    custody = assert(Board.custody(board, "job-1"))
    expectEqual(custody.loaded, 9000, "load after cancel")
    expectEqual(custody.carrier, "trailer-7", "carrier after cancel")
    expectEqual(custody.current, false, "stale after cancel")
    expectEqual(idsOf(assert(Board.list(board, Jobs.OPEN))), "job-1,job-2", "job back on the board")
    expectRefused("not allowed", Board.recordCustody(board, "job-1", "player-1", epoch, { loaded = 0, delivered = 0 }))
end)

case("board custody calls refuse an unknown id and another claimant", function()
    local board, epoch = loadedBoard()
    expectRefused("no job job-9", Board.custody(board, "job-9"))
    expectRefused("no job job-9", Board.recordCustody(board, "job-9", "player-1", epoch, { loaded = 0, delivered = 0 }))
    expectRefused("is held by", Board.recordCustody(board, "job-1", "player-2", epoch, { loaded = 0, delivered = 0 }))
    expectEqual(assert(Board.custody(board, "job-1")).loaded, 9000, "unchanged")
end)

case("releaseClaimant and a saved board keep the custody", function()
    local board = loadedBoard()
    expectEqual(Board.releaseClaimant(board, "player-1"), 1, "released")
    local restored = assert(Board.fromRecords(assert(Board.toRecords(board))))
    local custody = assert(Board.custody(restored, "job-1"))
    expectEqual(custody.loaded, 9000, "restored load")
    expectEqual(custody.carrier, "trailer-7", "restored carrier")
    expectEqual(custody.atSource, 9000, "restored amount at source")
    expectEqual(assert(Board.get(restored, "job-1")).releaseReason, "handBack", "reason")
end)

--- Expect every board operation taking a board to refuse a value that is not one.
local function expectNotABoard(bad)
    expectRefused("board must", Board.add(bad, spec("job-1")))
    expectRefused("board must", Board.get(bad, "job-1"))
    expectRefused("board must", Board.list(bad))
    expectRefused("board must", Board.claim(bad, "job-1", "player-1"))
    for _, call in ipairs({ Board.start, Board.finish, Board.cancel, Board.handBack }) do -- bound: four calls
        expectRefused("board must", call(bad, "job-1", "player-1", 1))
    end
    expectRefused("board must", Board.handOff(bad, "job-1", "player-1", 1, "auto-1"))
    expectRefused("board must", Board.recordCustody(bad, "job-1", "player-1", 1, { loaded = 0, delivered = 0 }))
    expectRefused("board must", Board.custody(bad, "job-1"))
    expectRefused("board must", Board.releaseClaimant(bad, "player-1"))
    expectRefused("board must", Board.removeFinished(bad))
    expectRefused("board must", Board.toRecords(bad))
end

case("no function raises when handed nil instead of a board", function()
    expectNotABoard(nil) -- outside the list below: ipairs stops at a nil element
end)

case("no function raises when handed something that is not a board", function()
    for _, bad in ipairs({ 42, "board", {}, { order = {}, byId = {} } }) do -- bound: four values
        expectNotABoard(bad)
    end
end)

case("no function raises on a table with a metatable or a value whose metamethods raise", function()
    local raising = setmetatable({}, { __index = function() error("field read") end })
    local shown = setmetatable({}, { __tostring = function() error("shown") end })
    expectNotABoard(raising)
    local board = boardWith({ "job-1" })
    expectRefused("job id must be a string, not a table", Board.get(board, shown))
    expectRefused("job id must be a string, not a table", Board.claim(board, shown, "player-1"))
    expectRefused("job id must be a string, not a table", Board.cancel(board, shown, "player-1", 1))
    expectRefused("job state must be a string, not a table", Board.list(board, shown))
    expectRefused("found a key of type table", Board.fromRecords({ [shown] = 1 }))
    local hidden = setmetatable({ [2] = openRecords(1)[1] }, { __index = function() error("read") end })
    expectRefused("plain table without a metatable", Board.fromRecords(hidden))
    expectRefused("plain table without a metatable", Board.fromRecords(setmetatable(openRecords(1), {})))
end)

--- Return a board whose job `id` was claimed, started, finished and removed by player-1, and that old epoch.
local function boardWithRemoved(id)
    local board = boardWith({ id, "job-2" })
    local epoch = assert(Board.claim(board, id, "player-1"))
    assert(Board.start(board, id, "player-1", epoch))
    assert(Board.finish(board, id, "player-1", epoch))
    expectEqual(assert(Board.removeFinished(board)), 1, "removed")
    return board, epoch
end

--- Return an array of `count` distinct retired ids.
local function manyIds(count)
    local ids = {}
    for index = 1, count do -- bound: count
        ids[index] = "retired-" .. index
    end
    return ids
end

case("a removed id is never added again, so its old claim token cannot act on a later job", function()
    local board, epoch = boardWithRemoved("job-1")
    expectRefused("job job-1 was removed from this board", Board.add(board, spec("job-1")))
    expectRefused("no job job-1 on the board", Board.cancel(board, "job-1", "player-1", epoch))
    assert(Board.add(board, spec("job-3")))
end)

case("toRecords saves the retired ids and fromRecords keeps refusing them", function()
    local board = boardWithRemoved("job-1")
    local records, retired = Board.toRecords(board)
    expectEqual(idsOf(records), "job-2", "saved jobs")
    expectEqual(table.concat(retired, ","), "job-1", "saved retired ids")
    retired[2] = "changed"
    expectEqual(#select(2, Board.toRecords(board)), 1, "toRecords returns a copy of the retired ids")
    retired[2] = nil
    local loaded = assert(Board.fromRecords(records, retired))
    expectRefused("job job-1 was removed from this board", Board.add(loaded, spec("job-1")))
    expectEqual(table.concat(select(2, Board.toRecords(loaded)), ","), "job-1", "retired ids after a round trip")
    assert(Board.add(loaded, spec("job-3")))
end)

case("fromRecords refuses a malformed retired field and a record whose id is retired", function()
    local records = openRecords(2)
    expectRefused("retired ids must be a table", Board.fromRecords(records, "job-1"))
    expectRefused("retired ids must be a plain table without a metatable",
        Board.fromRecords(records, setmetatable({}, {})))
    expectRefused("retired ids must be an array indexed 1 to n, found a key of type string",
        Board.fromRecords(records, { name = "x" }))
    expectRefused("retired id 1 must be a non-empty string, not a number", Board.fromRecords(records, { 7 }))
    expectRefused("retired id 1 must be a non-empty string, not a string", Board.fromRecords(records, { "" }))
    expectRefused("retired id x repeats", Board.fromRecords(records, { "x", "x" }))
    expectRefused("record 2: job job-2 was removed from this board", Board.fromRecords(records, { "job-2" }))
    expectEqual(#assert(Board.list(assert(Board.fromRecords(records, {})))), 2, "empty retired field")
end)

case("the retired ids stop at MAX_RETIRED: fromRecords and removeFinished refuse one more", function()
    local loaded = assert(Board.fromRecords({}, manyIds(Board.MAX_RETIRED)))
    expectEqual(#select(2, Board.toRecords(loaded)), Board.MAX_RETIRED, "a full set loads")
    expectRefused("retired ids hold more than " .. Board.MAX_RETIRED .. " ids",
        Board.fromRecords({}, manyIds(Board.MAX_RETIRED + 1)))
    local finished = boardWith({ "job-1" })
    local epoch = assert(Board.claim(finished, "job-1", "player-1"))
    assert(Board.start(finished, "job-1", "player-1", epoch))
    assert(Board.finish(finished, "job-1", "player-1", epoch))
    local saved = assert(Board.toRecords(finished))
    local full = assert(Board.fromRecords(saved, manyIds(Board.MAX_RETIRED)))
    expectRefused("would retire more than " .. Board.MAX_RETIRED .. " ids", Board.removeFinished(full))
    expectEqual(#assert(Board.list(full)), 1, "a refused removeFinished keeps the job")
    local room = assert(Board.fromRecords(saved, manyIds(Board.MAX_RETIRED - 1)))
    expectEqual(assert(Board.removeFinished(room)), 1, "the last free slot is used")
end)

--- Claim, start, finish and remove the job `id`, adding it first when the board has none.
local function clearJobs(board, ids)
    for _, id in ipairs(ids) do -- bound: ids given
        if Board.get(board, id) == nil then
            assert(Board.add(board, spec(id)))
        end
        local epoch = assert(Board.claim(board, id, "player-1"))
        assert(Board.start(board, id, "player-1", epoch))
        assert(Board.finish(board, id, "player-1", epoch))
    end
    return Board.removeFinished(board)
end

--- Return the retired ids of a board joined with commas.
local function retiredOf(board)
    return table.concat(select(2, Board.toRecords(board)), ",")
end

case("a removed number also retires every lower number that is not on the board", function()
    local board = Board.new()
    expectEqual(clearJobs(board, { "job-5" }), 1, "removed")
    expectRefused("job job-5 was removed from this board", Board.add(board, spec("job-5")))
    expectRefused("job job-4 was removed from this board or is numbered below", Board.add(board, spec("job-4")))
    expectRefused("job job-1 was removed", Board.add(board, spec("job-1")))
    assert(Board.add(board, spec("job-6")))
end)

case("removeFinished keeps one numbered id, the highest, and every other id", function()
    local board = boardWith({ "job-2" })
    expectEqual(clearJobs(board, { "job-7", "cargo-a", "job-3", "cargo-b" }), 4, "removed")
    expectEqual(retiredOf(board), "job-7,cargo-a,cargo-b", "retired")
    expectRefused("job cargo-a was removed", Board.add(board, spec("cargo-a")))
    expectRefused("job cargo-b was removed", Board.add(board, spec("cargo-b")))
    assert(Board.add(board, spec("cargo-c")))
    expectEqual(clearJobs(board, { "job-10" }), 1, "removed again")
    expectEqual(retiredOf(board), "cargo-a,cargo-b,job-10", "one number")
end)

case("a lower numbered job still on the board stays valid through claim, finish, save and load", function()
    local board = boardWith({ "job-2", "job-3" })
    expectEqual(clearJobs(board, { "job-9" }), 1, "removed")
    local loaded = assert(Board.fromRecords(assert(Board.toRecords(board))))
    expectEqual(idsOf(assert(Board.list(loaded))), "job-2,job-3", "loaded")
    local _, retired = Board.toRecords(board)
    loaded = assert(Board.fromRecords(assert(Board.toRecords(board)), retired))
    expectRefused("job job-2 is already on the board", Board.add(loaded, spec("job-2")))
    expectEqual(clearJobs(loaded, { "job-2" }), 1, "finished and removed")
    expectEqual(retiredOf(loaded), "job-9", "still one entry")
    expectRefused("job job-2 was removed", Board.add(loaded, spec("job-2")))
    expectEqual(assert(Board.get(loaded, "job-3")).state, Jobs.OPEN, "kept job")
end)

case("fromRecords accepts several numbered retired ids and add uses the highest", function()
    local board = assert(Board.fromRecords(openRecords(1), { "job-4", "job-9", "job-6" }))
    expectRefused("job job-8 was removed", Board.add(board, spec("job-8")))
    expectRefused("job job-9 was removed", Board.add(board, spec("job-9")))
    assert(Board.add(board, spec("job-10")))
    expectEqual(Board.removeFinished(board), 0, "nothing finished")
    expectEqual(retiredOf(board), "job-9", "compacted")
end)

case("an id that is not a numbered id retires only itself", function()
    local others = { "job-007", "job-0", "job-9007199254740992", "job-10000000000000000", "job-8x", "Job-8" }
    local board = Board.new()
    expectEqual(clearJobs(board, others), #others, "removed")
    expectEqual(#select(2, Board.toRecords(board)), #others, "kept one by one")
    assert(Board.add(board, spec("job-1")))
    for _, id in ipairs(others) do -- bound: ids above
        expectRefused("was removed", Board.add(board, spec(id)))
    end
    local largest = Board.new()
    expectEqual(clearJobs(largest, { "job-9007199254740991" }), 1, "largest number")
    expectRefused("job job-9007199254740990 was removed", Board.add(largest, spec("job-9007199254740990")))
end)

case("the refusal of removeFinished counts the retired ids after compaction", function()
    local ids = manyIds(Board.MAX_RETIRED - 1)
    ids[#ids + 1] = "job-1"
    local full = assert(Board.fromRecords({}, ids))
    expectEqual(clearJobs(full, { "job-2", "job-3" }), 2, "numbers replace the one entry")
    expectEqual(#select(2, Board.toRecords(full)), Board.MAX_RETIRED, "still full")
    assert(Board.add(full, spec("plain")))
    expectRefused("would retire more than", clearJobs(full, { "plain", "job-4" }))
    expectEqual(#assert(Board.list(full)), 2, "a refusal keeps the jobs")
    expectRefused("job job-3 was removed", Board.add(full, spec("job-3")))
    expectRefused("job job-4 is already on the board", Board.add(full, spec("job-4")))
    expectEqual(select(2, Board.toRecords(full))[Board.MAX_RETIRED], "job-3", "retired ids unchanged")
end)

case("numberOf reads a numbered id up to the largest number and nothing else", function()
    expectEqual(Board.numberOf("job-12"), 12, "numbered")
    expectEqual(Board.numberOf("job-9007199254740991"), Board.MAX_NUMBER, "largest")
    for _, id in ipairs({ "job-9007199254740992", "job-012", "custom", 12 }) do -- bound: four ids
        expectEqual(Board.numberOf(id), nil, tostring(id))
    end
    expectEqual(Board.numberOf(nil), nil, "no id")
end)

case("every board function refuses metatables on each table argument", function()
    local board, epochs = mixedBoard()
    local epoch = epochs["claimed-1"]
    local observation = { loaded = 1, delivered = 0, carrier = "trailer-7" }
    local rows = {
        new = { tables = {} },
        numberOf = { tables = {} },
        add = { tables = { 1, 2 }, board, spec("job-2") },
        get = { tables = { 1 }, board, "open-1" },
        list = { tables = { 1 }, board, Jobs.OPEN },
        claim = { tables = { 1 }, board, "open-1", "player-1" },
        start = { tables = { 1 }, board, "claimed-1", "player-1", epoch },
        finish = { tables = { 1 }, board, "active-1", "player-1", epochs["active-1"] },
        cancel = { tables = { 1 }, board, "claimed-1", "player-1", epoch },
        handBack = { tables = { 1 }, board, "claimed-1", "player-1", epoch },
        handOff = { tables = { 1 }, board, "claimed-1", "player-1", epoch, "auto-1" },
        recordCustody = { tables = { 1, 5 }, board, "claimed-1", "player-1", epoch, observation },
        custody = { tables = { 1 }, board, "claimed-1" },
        releaseClaimant = { tables = { 1 }, board, "player-1" },
        removeFinished = { tables = { 1 }, board },
        toRecords = { tables = { 1 }, board },
        fromRecords = { tables = { 1, 2 }, openRecords(1), { "retired-1" } },
    }
    -- A real board still has the private marker after a caller adds a metatable.
    local marked = setmetatable(mixedBoard(), {
        __index = function() error("field read") end, __metatable = false,
    })
    Spec.expectTableRefusals(Board, rows, { [board] = marked })
end)

case("JobBoard integer limits match float inputs", function()
    local board, epochs = mixedBoard()
    local epoch = epochs["claimed-1"]
    local observation = { loaded = 1, delivered = 1, carrier = "trailer-7" }
    local function onFreshBoard(call, _, ...)
        return call(mixedBoard(), ...)
    end
    local function holder(id, extra, result, slots)
        return { args = { board, id, "player-1", epochs[id], extra }, numbers = slots or { 4 },
            result = result, invoke = onFreshBoard }
    end
    local function restore(call, job)
        local restored, reason = call({ job }, {})
        if not restored then
            return nil, reason
        end
        return Board.get(restored, job.id)
    end
    local saved = assert(Jobs.toRecord(assert(Board.get(board, "claimed-1"))))
    saved.loaded, saved.delivered, saved.carrier, saved.custodyEpoch = 1, 1, "trailer-7", epoch
    Spec.expectIntegerLimits(Board, {
        new = { args = {}, numbers = {} },
        numberOf = { args = { "job-1" }, numbers = {} },
        add = { args = { board, spec("job-2") }, numbers = { { 2, "quantity" } }, result = "table",
            invoke = onFreshBoard },
        get = { args = { board, "open-1" }, numbers = {} },
        list = { args = { board, Jobs.OPEN }, numbers = {} },
        claim = { args = { board, "open-1", "player-1" }, numbers = {} },
        start = holder("claimed-1", nil, "boolean"),
        finish = holder("active-1", nil, "boolean"),
        cancel = holder("claimed-1", nil, "boolean"),
        handBack = holder("claimed-1", nil, "boolean"),
        handOff = holder("claimed-1", "auto-1", "number"),
        recordCustody = holder("claimed-1", observation, "boolean", { 4, { 5, "loaded" }, { 5, "delivered" } }),
        custody = { args = { board, "claimed-1" }, numbers = {} },
        releaseClaimant = { args = { board, "player-1" }, numbers = {} },
        removeFinished = { args = { board }, numbers = {} },
        toRecords = { args = { board }, numbers = {} },
        fromRecords = { args = { saved }, invoke = restore, result = "table",
            numbers = { { 1, "quantity" }, { 1, "loaded" }, { 1, "delivered" },
                { 1, "claimEpoch" }, { 1, "custodyEpoch" } } },
    })
end)

case("loading defines the global the game's source() relies on", function()
    expectEqual(BullShiftJobBoard, Board, "global")
end)

Spec.run()

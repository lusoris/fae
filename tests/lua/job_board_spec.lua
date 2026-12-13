-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/fae/JobBoard.lua, run outside the game.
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
    expectRefused("no job nil on the board", Board.get(board, nil))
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

case("removeFinished drops finished jobs and keeps the others in order", function()
    local board = mixedBoard()
    assert(Board.add(board, spec("open-2")))
    expectEqual(Board.removeFinished(board), 1, "removed")
    expectEqual(idsOf(assert(Board.list(board))), "open-1,claimed-1,active-1,open-2", "kept")
    expectRefused("no job finished-1", Board.get(board, "finished-1"))
    expectEqual(Board.removeFinished(board), 0, "second pass")
    assert(Board.add(board, spec("finished-1")))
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
    expectRefused("found key name", Board.fromRecords({ record, name = record }))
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

--- Expect every board function to refuse a value that is not a board.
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
    expectEqual(custody.loaded .. " " .. custody.carrier .. " " .. tostring(custody.current), "9000 trailer-7 true", "kept")
    assert(Board.cancel(board, "job-1", "player-1", epoch))
    custody = assert(Board.custody(board, "job-1"))
    expectEqual(custody.loaded .. " " .. custody.carrier .. " " .. tostring(custody.current), "9000 trailer-7 false",
        "after cancel")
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
    expectEqual(custody.loaded .. " " .. custody.carrier .. " " .. custody.atSource, "9000 trailer-7 9000", "restored")
    expectEqual(assert(Board.get(restored, "job-1")).releaseReason, "handBack", "reason")
end)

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

case("loading defines the global the game's source() relies on", function()
    expectEqual(FaeJobBoard, Board, "global")
end)

Spec.run()

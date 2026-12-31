-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/Authority.lua, run outside the game.
-- usage: lua5.1 authority_spec.lua <path to Clocks.lua> <path to Authority.lua>
-- The authority module needs the clocks loaded first. Output and exit status come from tests/lua/spec_harness.lua.

local Clocks = dofile(arg[1])
local Authority = dofile(arg[2])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

local CHAIN = "tractor-7"

local function mono(seconds, segment)
    return assert(Clocks.stamp(Clocks.MONOTONIC, segment or 1, seconds))
end

local function gameStamp(seconds)
    return assert(Clocks.stamp(Clocks.GAME, 1, seconds))
end

--- Return a registry whose chain CHAIN is granted to `holder` from second 0 until `untilSeconds`, and the token.
local function held(holder, untilSeconds)
    local registry = Authority.new()
    local token = assert(Authority.grant(registry, CHAIN, holder or "bullshift", mono(untilSeconds or 100), mono(0)))
    return registry, token
end

local function command(token, sequence, operation, deadline)
    return { chain = token.chain, holder = token.holder, epoch = token.epoch, sequence = sequence,
        operation = operation or "drive", deadline = deadline or mono(1000) }
end

local function accept(registry, token, sequence, now, operation)
    return Authority.accept(registry, command(token, sequence, operation), now or mono(1))
end

case("grant gives a free chain to one holder at epoch 1", function()
    local registry, token = held("bullshift")
    expectEqual(token.chain, CHAIN, "chain")
    expectEqual(token.holder, "bullshift", "holder")
    expectEqual(token.epoch, 1, "epoch")
    expectEqual(Authority.holder(registry, CHAIN, mono(10)), "bullshift", "holder at 10 s")
    expectEqual(Authority.holder(registry, "tractor-8", mono(10)), false, "a chain never granted")
end)

case("grant refuses a second owner while the lease runs, the same holder included (VS08)", function()
    local registry = held("bullshift")
    for _, other in ipairs({ "courseplay", "bullshift" }) do -- bound: two holders
        expectRefused("is held by bullshift until its lease ends; revoke it first",
            Authority.grant(registry, CHAIN, other, mono(200), mono(99.5)))
    end
    expectEqual(Authority.holder(registry, CHAIN, mono(99.5)), "bullshift", "holder kept")
end)

case("a lease ends exactly at its deadline and the chain goes to the next holder at the next epoch", function()
    local registry = held("bullshift", 100)
    expectEqual(Authority.holder(registry, CHAIN, mono(99.999)), "bullshift", "just before the deadline")
    expectEqual(Authority.holder(registry, CHAIN, mono(100)), false, "at the deadline")
    expectEqual(assert(Authority.grant(registry, CHAIN, "autodrive", mono(300), mono(100))).epoch, 2, "next epoch")
end)

case("grant refuses a deadline not after now, off the monotonic clock or from another segment", function()
    local registry = Authority.new()
    expectRefused("deadline must lie after now", Authority.grant(registry, CHAIN, "bullshift", mono(5), mono(5)))
    expectRefused("deadline must be a monotonic stamp", Authority.grant(registry, CHAIN, "bullshift", gameStamp(50), mono(5)))
    expectRefused("now must be a monotonic stamp", Authority.grant(registry, CHAIN, "bullshift", mono(50), gameStamp(5)))
    expectRefused("is not restored in segment 2", Authority.grant(registry, CHAIN, "bullshift", mono(50, 1), mono(5, 2)))
    expectRefused("segment must be a whole number from 1",
        Authority.grant(registry, CHAIN, "bullshift", { domain = Clocks.MONOTONIC, segment = 0, seconds = 50 }, mono(5)))
    expectEqual(Authority.holder(registry, CHAIN, mono(5)), false, "the chain stays free")
end)

case("grant refuses a bad registry, chain or holder", function()
    expectRefused("not an authority registry", Authority.grant({ chains = {} }, CHAIN, "bullshift", mono(50), mono(0)))
    for _, bad in ipairs({ "", 7 }) do -- bound: two values
        expectRefused("chain must be a non-empty string",
            Authority.grant(Authority.new(), bad, "bullshift", mono(50), mono(0)))
        expectRefused("holder must be a non-empty string",
            Authority.grant(Authority.new(), CHAIN, bad, mono(50), mono(0)))
    end
end)

case("a lease from before a monotonic restart is not restored: the chain is free in the new segment", function()
    local registry = held("bullshift", 100)
    expectEqual(Authority.holder(registry, CHAIN, mono(1, 2)), false, "holder after the restart")
    expectEqual(assert(Authority.grant(registry, CHAIN, "courseplay", mono(50, 2), mono(1, 2))).epoch, 2, "epoch")
end)

case("grant refuses at MAX_EPOCH while revoke still clears the holder at MAX_EPOCH", function()
    local below = assert(Authority.fromRecords({ { chain = CHAIN, epoch = Authority.MAX_EPOCH - 2 } }))
    local token = assert(Authority.grant(below, CHAIN, "bullshift", mono(50), mono(0)))
    expectEqual(token.epoch, Authority.MAX_EPOCH, "last grant")
    expectEqual(accept(below, token, 1, mono(1)), true, "accepted before revoke")
    expectEqual(Authority.actuate(below, command(token, 1), mono(1)), true, "acts before revoke")
    expectEqual(Authority.revoke(below, CHAIN), Authority.MAX_EPOCH, "revoke with holder at MAX_EPOCH")
    expectEqual(Authority.holder(below, CHAIN, mono(2)), false, "holder cleared")
    expectRefused("chain tractor-7 has no holder whose lease still runs", accept(below, token, 2, mono(2)))
    expectRefused("chain tractor-7 has no holder whose lease still runs",
        Authority.actuate(below, command(token, 1), mono(2)))
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(below, CHAIN, "bullshift", mono(80), mono(2)))
    expectEqual(Authority.revoke(below, CHAIN), Authority.MAX_EPOCH, "revoke without holder at MAX_EPOCH")
    local full = assert(Authority.fromRecords({ { chain = CHAIN, epoch = Authority.MAX_EPOCH - 1 } }))
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(full, CHAIN, "bullshift", mono(50), mono(0)))
    expectEqual(Authority.revoke(full, CHAIN), Authority.MAX_EPOCH, "revoke loaded MAX_EPOCH without holder")
    expectEqual(Authority.holder(full, CHAIN, mono(1)), false, "still free")
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(full, CHAIN, "courseplay", mono(50), mono(1)))
end)

case("revoke ends the holder's authority at once and the old token cannot write (VS06)", function()
    local registry, token = held("bullshift")
    expectEqual(accept(registry, token, 1), true, "before the revoke")
    expectEqual(Authority.revoke(registry, CHAIN), 2, "new epoch")
    expectEqual(Authority.holder(registry, CHAIN, mono(2)), false, "no holder")
    expectRefused("stale epoch 1: chain tractor-7 is at epoch 2", accept(registry, token, 2, mono(2)))
    expectRefused("stale epoch 1", Authority.actuate(registry, command(token, 1), mono(2)))
end)

case("after a revoke the next holder gets the chain at a fresh epoch and the old token stays out", function()
    local registry, token = held("bullshift")
    expectEqual(Authority.revoke(registry, CHAIN), 2, "revoked")
    local player = assert(Authority.grant(registry, CHAIN, "player-assist", mono(80), mono(3)))
    expectEqual(player.epoch, 3, "epoch")
    expectRefused("stale epoch 1", accept(registry, token, 1, mono(4)))
    expectEqual(accept(registry, player, 1, mono(4)), true, "the new holder writes")
end)

case("revoke of a free chain still raises its epoch and refuses a bad registry or chain", function()
    local registry = Authority.new()
    expectEqual(Authority.revoke(registry, CHAIN), 1, "first")
    expectEqual(Authority.revoke(registry, CHAIN), 2, "second")
    expectEqual(assert(Authority.grant(registry, CHAIN, "bullshift", mono(50), mono(0))).epoch, 3, "grant after")
    expectRefused("not an authority registry", Authority.revoke(nil, CHAIN))
    expectRefused("chain must be a non-empty string", Authority.revoke(registry, ""))
end)

case("accept takes rising sequences from the holder, gaps included", function()
    local registry, token = held("bullshift")
    for _, sequence in ipairs({ 1, 2, 5 }) do -- bound: three commands
        expectEqual(accept(registry, token, sequence), true, "sequence " .. sequence)
    end
end)

case("accept refuses a writer that does not hold the chain (VS08)", function()
    local registry, token = held("bullshift")
    local intruder = { chain = CHAIN, holder = "courseplay", epoch = token.epoch }
    expectRefused("courseplay does not hold chain tractor-7; bullshift does", accept(registry, intruder, 1))
end)

case("accept refuses once the lease ended, exactly at its deadline", function()
    local registry, token = held("bullshift", 100)
    expectEqual(accept(registry, token, 1, mono(99.999)), true, "just before the deadline")
    expectRefused("chain tractor-7 has no holder whose lease still runs", accept(registry, token, 2, mono(100)))
end)

case("accept and actuate refuse a command at or past its own deadline", function()
    local registry, token = held("bullshift")
    local late = command(token, 1, "drive", mono(10))
    expectRefused("command drive is past its deadline", Authority.accept(registry, late, mono(10)))
    expectEqual(Authority.accept(registry, late, mono(9.5)), true, "accepted before its deadline")
    expectRefused("command drive is past its deadline", Authority.actuate(registry, late, mono(10)))
    expectEqual(Authority.actuate(registry, late, mono(9.9)), true, "acts before its deadline")
    expectRefused("command drive is past its deadline",
        Authority.accept(registry, command(token, 2, "drive", mono(50, 2)), mono(11)))
end)

case("accept refuses a replay and an older sequence", function()
    local registry, token = held("bullshift")
    expectEqual(accept(registry, token, 3), true, "first")
    expectRefused("stale sequence 3: chain tractor-7 accepted sequence 3", accept(registry, token, 3))
    expectRefused("stale sequence 2: chain tractor-7 accepted sequence 3", accept(registry, token, 2))
end)

case("accept refuses the last sequence with another operation as a conflicting payload", function()
    local registry, token = held("bullshift")
    expectEqual(accept(registry, token, 4, nil, "drive"), true, "first")
    expectRefused("conflicting payload: sequence 4 of chain tractor-7 was accepted for operation drive",
        accept(registry, token, 4, nil, "discharge"))
    expectEqual(Authority.actuate(registry, command(token, 4, "drive"), mono(2)), true, "the accepted one still acts")
end)

case("accept and actuate refuse a malformed command, now or registry", function()
    local registry, token = held("bullshift")
    expectRefused("command must be a table", Authority.accept(registry, "drive", mono(1)))
    local epochRange = "command epoch must be a whole number from 1 to 9007199254740991"
    local sequenceRange = "command sequence must be a whole number from 1 to 9007199254740991"
    local malformed = {
        { "holder", "", "command holder must be a non-empty string" },
        { "epoch", 0, epochRange },
        { "epoch", 1.5, epochRange },
        { "epoch", Authority.MAX_EPOCH + 1, epochRange },
        { "sequence", 0, sequenceRange },
        { "sequence", Authority.MAX_SEQUENCE + 1, sequenceRange },
        { "operation", "", "command operation must be a non-empty string" },
        { "deadline", gameStamp(50),
            "command deadline must be a monotonic stamp, so a game pause or time acceleration cannot move it" },
        { "chain", "", "chain must be a non-empty string" },
    }
    for _, entry in ipairs(malformed) do -- bound: nine malformed fields
        local bad = command(token, 1)
        bad[entry[1]] = entry[2]
        local ok, reason = Authority.accept(registry, bad, mono(1))
        expectEqual(ok, nil, "accept " .. entry[1])
        expectEqual(reason, entry[3], "accept " .. entry[1] .. " reason")
        ok, reason = Authority.actuate(registry, bad, mono(1))
        expectEqual(ok, nil, "actuate " .. entry[1])
        expectEqual(reason, entry[3], "actuate " .. entry[1] .. " reason")
    end
    expectRefused("now must be a monotonic stamp", Authority.accept(registry, command(token, 1), gameStamp(1)))
    expectRefused("not an authority registry", Authority.accept({}, command(token, 1), mono(1)))
end)

case("accept refuses a chain that was never granted", function()
    local token = { chain = CHAIN, holder = "bullshift", epoch = 1 }
    expectRefused("stale epoch 1: chain tractor-7 is at epoch 0", accept(Authority.new(), token, 1))
end)

case("actuate passes for the last accepted command only", function()
    local registry, token = held("bullshift")
    expectRefused("only the last accepted command of chain tractor-7 may act",
        Authority.actuate(registry, command(token, 1), mono(1)))
    expectEqual(accept(registry, token, 1), true, "first")
    expectEqual(accept(registry, token, 2), true, "second")
    expectEqual(Authority.actuate(registry, command(token, 2), mono(2)), true, "the last one acts")
    expectRefused("only the last accepted command", Authority.actuate(registry, command(token, 1), mono(2)))
    expectRefused("only the last accepted command", Authority.actuate(registry, command(token, 2, "lift"), mono(2)))
end)

case("actuate checks again: an ended lease or a revoke after accept stops the command", function()
    local registry, token = held("bullshift", 100)
    expectEqual(accept(registry, token, 1), true, "accepted")
    expectRefused("has no holder whose lease still runs", Authority.actuate(registry, command(token, 1), mono(100)))
    expectEqual(Authority.actuate(registry, command(token, 1), mono(99)), true, "acts while the lease runs")
    expectEqual(Authority.revoke(registry, CHAIN), 2, "revoked")
    expectRefused("stale epoch 1", Authority.actuate(registry, command(token, 1), mono(50)))
end)

case("a caller changing its deadline table after grant does not move the lease", function()
    local registry = Authority.new()
    local deadline = mono(10)
    local token = assert(Authority.grant(registry, CHAIN, "bullshift", deadline, mono(0)))
    deadline.seconds = 100
    expectEqual(Authority.holder(registry, CHAIN, mono(9.5)), "bullshift", "held before the granted deadline")
    expectEqual(Authority.holder(registry, CHAIN, mono(11)), false, "lease ended at the granted deadline")
    expectRefused("has no holder whose lease still runs", Authority.accept(registry, command(token, 1), mono(11)))
end)

case("actuate needs the accepted deadline; another one takes a higher sequence through accept", function()
    local registry, token = held("bullshift", 1000)
    local first = command(token, 1, "drive", mono(10))
    expectEqual(Authority.accept(registry, first, mono(1)), true, "accepted until 10")
    expectRefused("carries a deadline other than the accepted one",
        Authority.actuate(registry, command(token, 1, "drive", mono(100)), mono(5)))
    expectRefused("carries a deadline other than the accepted one",
        Authority.actuate(registry, command(token, 1, "drive", mono(9)), mono(5)))
    expectRefused("command drive is past its deadline", Authority.actuate(registry, first, mono(11)))
    first.deadline.seconds = 100
    expectRefused("carries a deadline other than the accepted one", Authority.actuate(registry, first, mono(11)))
    expectEqual(Authority.actuate(registry, command(token, 1, "drive", mono(10)), mono(9.9)), true, "same deadline")
    expectEqual(Authority.accept(registry, command(token, 2, "drive", mono(100)), mono(11)), true, "replacement")
    expectEqual(Authority.actuate(registry, command(token, 2, "drive", mono(100)), mono(11)), true, "replacement acts")
end)

case("toRecords saves only epochs, sorted by chain", function()
    local registry = Authority.new()
    assert(Authority.grant(registry, "tractor-9", "bullshift", mono(50), mono(0)))
    assert(Authority.revoke(registry, "harvester-2"))
    assert(Authority.revoke(registry, "harvester-2"))
    local records = assert(Authority.toRecords(registry))
    expectEqual(#records, 2, "records")
    expectEqual(records[1].chain .. " " .. records[1].epoch, "harvester-2 2", "first record")
    expectEqual(records[2].chain .. " " .. records[2].epoch, "tractor-9 1", "second record")
    for _, record in ipairs(records) do -- bound: two records
        for key in pairs(record) do -- bound: fields of one record
            expectEqual(key == "chain" or key == "epoch", true, "saved field " .. tostring(key))
        end
    end
    expectRefused("not an authority registry", Authority.toRecords({}))
end)

case("fromRecords restores no holder and raises each epoch, so a command from before the save is stale", function()
    local registry, token = held("bullshift")
    expectEqual(accept(registry, token, 1), true, "before the save")
    local loaded = assert(Authority.fromRecords(assert(Authority.toRecords(registry))))
    expectEqual(Authority.holder(loaded, CHAIN, mono(2)), false, "no holder restored")
    expectRefused("stale epoch 1: chain tractor-7 is at epoch 2", accept(loaded, token, 2, mono(2)))
    expectEqual(assert(Authority.toRecords(loaded))[1].epoch, 2, "saved epoch raised")
    expectEqual(assert(Authority.grant(loaded, CHAIN, "bullshift", mono(50), mono(2))).epoch, 3, "next grant")
end)

case("loading an older saved list gives a later epoch out again until save-session checks land", function()
    local registry, beforeSave = held("bullshift")
    local olderSave = assert(Authority.toRecords(registry))
    expectEqual(Authority.revoke(registry, CHAIN), 2, "revoked after the save")
    local afterSave = assert(Authority.grant(registry, CHAIN, "bullshift", mono(100), mono(1)))
    expectEqual(afterSave.epoch, 3, "epoch 3 issued after the save")
    expectEqual(assert(Authority.grant(registry, "tractor-8", "bullshift", mono(100), mono(1))).epoch, 1,
        "tractor-8 granted after the save")
    local loaded = assert(Authority.fromRecords(olderSave))
    expectRefused("stale epoch 1: chain tractor-7 is at epoch 2", accept(loaded, beforeSave, 1, mono(2)))
    local reissued = assert(Authority.grant(loaded, CHAIN, "bullshift", mono(100), mono(2)))
    expectEqual(reissued.epoch, 3, "epoch 3 issued again from the older save")
    expectEqual(accept(loaded, afterSave, 1, mono(2)), true, "post-save command passes without save-session check")
    local secondLoad = assert(Authority.fromRecords(olderSave))
    expectEqual(assert(Authority.grant(secondLoad, CHAIN, "bullshift", mono(100), mono(2))).epoch, 3, "second load matches")
    expectEqual(assert(Authority.grant(loaded, "tractor-8", "bullshift", mono(100), mono(2))).epoch, 1,
        "tractor-8 missing from older save repeats epoch 1")
end)

case("loading an older save reopens a chain that later reached MAX_EPOCH", function()
    -- Loading an older save reissues epochs on a chain that had reached MAX_EPOCH until issue 146 lands.
    local registry = assert(Authority.fromRecords({ { chain = CHAIN, epoch = Authority.MAX_EPOCH - 4 } }))
    local olderSave = assert(Authority.toRecords(registry))
    expectEqual(olderSave[1].epoch, Authority.MAX_EPOCH - 3, "saved at MAX_EPOCH - 3")
    expectEqual(Authority.revoke(registry, CHAIN), Authority.MAX_EPOCH - 2, "raised to MAX_EPOCH - 2")
    expectEqual(Authority.revoke(registry, CHAIN), Authority.MAX_EPOCH - 1, "raised to MAX_EPOCH - 1")
    expectEqual(assert(Authority.grant(registry, CHAIN, "bullshift", mono(10), mono(0))).epoch, Authority.MAX_EPOCH,
        "reached MAX_EPOCH")
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(registry, CHAIN, "bullshift", mono(20), mono(10)))
    local fromOlder = assert(Authority.fromRecords(olderSave))
    expectEqual(assert(Authority.grant(fromOlder, CHAIN, "bullshift", mono(20), mono(10))).epoch, Authority.MAX_EPOCH - 1,
        "older save grants again")
    local latestSave = assert(Authority.toRecords(registry))
    expectEqual(latestSave[1].epoch, Authority.MAX_EPOCH, "saved at MAX_EPOCH")
    local fromLatest = assert(Authority.fromRecords(latestSave))
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(fromLatest, CHAIN, "bullshift", mono(20), mono(10)))
end)

case("fromRecords refuses malformed, duplicate and out-of-range records and keeps MAX_EPOCH stable", function()
    expectRefused("records must be a list", Authority.fromRecords("tractor-7"))
    expectRefused("record 1: chain must be a non-empty string", Authority.fromRecords({ { chain = "", epoch = 1 } }))
    expectRefused("record 2: chain tractor-7 is saved twice",
        Authority.fromRecords({ { chain = CHAIN, epoch = 1 }, { chain = CHAIN, epoch = 3 } }))
    local badEpochs = { Authority.MAX_EPOCH + 1, 0, -1, 1.5, 0 / 0, math.huge, "2" }
    local recordRange = "record 1: epoch must be a whole number from 1 to 9007199254740991"
    for index = 1, 7 do -- bound: seven invalid epochs
        local ok, reason = Authority.fromRecords({ { chain = CHAIN, epoch = badEpochs[index] } })
        expectEqual(ok, nil, "bad epoch " .. index)
        expectEqual(reason, recordRange, "bad epoch reason " .. index)
    end
    local used = assert(Authority.fromRecords({ { chain = CHAIN, epoch = Authority.MAX_EPOCH } }))
    expectEqual(Authority.holder(used, CHAIN, mono(1)), false, "used-up chain has no holder")
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(used, CHAIN, "bullshift", mono(50), mono(1)))
    expectRefused("chain tractor-7 has no holder whose lease still runs",
        accept(used, { chain = CHAIN, holder = "bullshift", epoch = Authority.MAX_EPOCH }, 1, mono(1)))
    local firstSave = assert(Authority.toRecords(used))
    expectEqual(firstSave[1].epoch, Authority.MAX_EPOCH, "first save at MAX_EPOCH")
    local secondSave = assert(Authority.toRecords(assert(Authority.fromRecords(firstSave))))
    expectEqual(secondSave[1].epoch, Authority.MAX_EPOCH, "second save at MAX_EPOCH")
    local secondLoad = assert(Authority.fromRecords(secondSave))
    expectEqual(Authority.holder(secondLoad, CHAIN, mono(2)), false, "second load has no holder")
    expectRefused("epochs of chain tractor-7 are used up; a grant would reuse an old epoch",
        Authority.grant(secondLoad, CHAIN, "bullshift", mono(50), mono(2)))
    expectEqual(#assert(Authority.toRecords(assert(Authority.fromRecords({})))), 0, "no records")
end)

case("every list made by toRecords is accepted by fromRecords, MAX_EPOCH chains included", function()
    local registry = assert(Authority.fromRecords({
        { chain = "chain-max-free", epoch = Authority.MAX_EPOCH - 1 },
        { chain = "chain-max-held", epoch = Authority.MAX_EPOCH - 2 },
    }))
    local heldMax = assert(Authority.grant(registry, "chain-max-held", "bullshift", mono(50), mono(0)))
    expectEqual(heldMax.epoch, Authority.MAX_EPOCH, "held chain at MAX_EPOCH")
    local fresh = assert(Authority.grant(registry, "chain-fresh", "bullshift", mono(50), mono(0)))
    expectEqual(fresh.epoch, 1, "fresh chain")
    assert(Authority.grant(registry, "chain-revoked", "bullshift", mono(50), mono(0)))
    expectEqual(Authority.revoke(registry, "chain-revoked"), 2, "revoked chain")
    local saved = assert(Authority.toRecords(registry))
    expectEqual(#saved, 4, "four chains exported")
    local loaded = assert(Authority.fromRecords(saved))
    local names = { "chain-fresh", "chain-max-free", "chain-max-held", "chain-revoked" }
    for _, name in ipairs(names) do -- bound: four chains
        expectEqual(Authority.holder(loaded, name, mono(1)), false, "no holder on " .. name)
    end
    local reloaded = assert(Authority.toRecords(loaded))
    expectEqual(reloaded[1].chain .. " " .. reloaded[1].epoch, "chain-fresh 2", "fresh raised")
    expectEqual(reloaded[2].chain, "chain-max-free", "free MAX_EPOCH chain")
    expectEqual(reloaded[2].epoch, Authority.MAX_EPOCH, "free MAX_EPOCH kept")
    expectEqual(reloaded[3].chain, "chain-max-held", "held MAX_EPOCH chain")
    expectEqual(reloaded[3].epoch, Authority.MAX_EPOCH, "held MAX_EPOCH kept")
    expectEqual(reloaded[4].chain .. " " .. reloaded[4].epoch, "chain-revoked 3", "revoked raised")
    expectRefused("chain chain-max-held has no holder whose lease still runs", accept(loaded, heldMax, 1, mono(1)))
    expectRefused("epochs of chain chain-max-held are used up; a grant would reuse an old epoch",
        Authority.grant(loaded, "chain-max-held", "bullshift", mono(50), mono(1)))
    expectRefused("epochs of chain chain-max-free are used up; a grant would reuse an old epoch",
        Authority.grant(loaded, "chain-max-free", "bullshift", mono(50), mono(1)))
    expectEqual(assert(Authority.grant(loaded, "chain-fresh", "bullshift", mono(50), mono(1))).epoch, 3, "fresh grants")
    expectEqual(assert(Authority.grant(loaded, "chain-revoked", "bullshift", mono(50), mono(1))).epoch, 4, "revoked grants")
end)

case("fromRecords refuses a damaged list instead of dropping its chains", function()
    local record = { chain = CHAIN, epoch = 4 }
    local damaged = {
        ["a record outside a list"] = record,
        ["a named key"] = { tractor = record },
        ["index 0"] = { [0] = record },
        ["index 2 only"] = { [2] = record },
        ["a gap"] = { { chain = "tractor-8", epoch = 1 }, nil, record },
        ["an extra named key"] = { record, tractor = { chain = "tractor-8", epoch = 1 } },
        ["a broken index"] = { record, [1.5] = { chain = "tractor-8", epoch = 1 } },
    }
    for name, records in pairs(damaged) do -- bound: seven lists
        local registry, reason = Authority.fromRecords(records)
        expectEqual(registry, nil, name)
        expectEqual(string.find(reason, "records must be a list indexed 1 to n, entry ", 1, true), 1, name)
    end
    local function raise() error("key read") end
    local hostile = setmetatable({}, { __tostring = raise, __concat = raise })
    expectRefused("records must be a list indexed 1 to n, entry 1 is missing",
        Authority.fromRecords({ [hostile] = record }))
end)

case("a refused grant or accept changes nothing: the holder and its last command go on", function()
    local registry, token = held("bullshift")
    expectEqual(accept(registry, token, 4, nil, "drive"), true, "accepted")
    expectRefused("is held by bullshift", Authority.grant(registry, CHAIN, "courseplay", mono(200), mono(1)))
    expectRefused("stale sequence 3", accept(registry, token, 3, nil, "lift"))
    expectRefused("conflicting payload", accept(registry, token, 4, nil, "lift"))
    expectRefused("is past its deadline", Authority.accept(registry, command(token, 5, "lift", mono(1)), mono(1)))
    expectEqual(Authority.actuate(registry, command(token, 4, "drive"), mono(2)), true, "the accepted one still acts")
    expectEqual(accept(registry, token, 5), true, "the token still writes")
end)

case("a new grant starts its sequences again at 1", function()
    local registry, token = held("bullshift", 100)
    expectEqual(accept(registry, token, 7), true, "first holder")
    local after = assert(Authority.grant(registry, CHAIN, "courseplay", mono(300), mono(100)))
    expectEqual(accept(registry, after, 1, mono(101)), true, "sequence 1 of the next holder")
end)

case("actuate takes the accepted deadline as an integer or a float", function()
    if not math.type then
        return -- Lua 5.1 and LuaJIT have no integer subtype.
    end
    local registry, token = held("bullshift")
    local function due(seconds)
        return command(token, 1, "drive", { domain = Clocks.MONOTONIC, segment = 1, seconds = seconds })
    end
    expectEqual(Authority.accept(registry, due(math.tointeger(2 ^ 53) + 1), mono(1)), true, "integer deadline")
    expectEqual(Authority.actuate(registry, due(2 ^ 53), mono(1)), true, "the same deadline as a float")
end)

case("a saved epoch given as a float is stored and printed as a whole number", function()
    local registry = assert(Authority.fromRecords({ { chain = CHAIN, epoch = 2 ^ 2 } }))
    expectEqual(tostring(assert(Authority.toRecords(registry))[1].epoch), "5", "exported epoch")
    local token = { chain = CHAIN, holder = "bullshift", epoch = 1 }
    local _, reason = accept(registry, token, 1)
    expectEqual(reason, "stale epoch 1: chain tractor-7 is at epoch 5", "reason")
end)

case("refusal reasons print large epochs and sequences as whole numbers", function()
    local registry = assert(Authority.fromRecords({ { chain = CHAIN, epoch = Authority.MAX_EPOCH - 3 } }))
    local token = assert(Authority.grant(registry, CHAIN, "bullshift", mono(50), mono(0)))
    expectEqual(token.epoch, Authority.MAX_EPOCH - 1, "chain at MAX_EPOCH - 1")
    local stale = command({ chain = CHAIN, holder = "bullshift", epoch = Authority.MAX_EPOCH - 2 }, 1)
    local epochReason = "stale epoch 9007199254740989: chain tractor-7 is at epoch 9007199254740990"
    local ok, reason = Authority.accept(registry, stale, mono(1))
    expectEqual(ok, nil, "accept refuses stale epoch")
    expectEqual(reason, epochReason, "accept epoch digits")
    ok, reason = Authority.actuate(registry, stale, mono(1))
    expectEqual(ok, nil, "actuate refuses stale epoch")
    expectEqual(reason, epochReason, "actuate epoch digits")
    expectEqual(accept(registry, token, Authority.MAX_SEQUENCE - 1, mono(1), "drive"), true, "high sequence")
    ok, reason = accept(registry, token, Authority.MAX_SEQUENCE - 2, mono(1), "drive")
    expectEqual(ok, nil, "stale sequence refused")
    expectEqual(reason, "stale sequence 9007199254740989: chain tractor-7 accepted sequence 9007199254740990",
        "stale sequence digits")
    ok, reason = accept(registry, token, Authority.MAX_SEQUENCE - 1, mono(1), "discharge")
    expectEqual(ok, nil, "conflicting payload refused")
    expectEqual(reason,
        "conflicting payload: sequence 9007199254740990 of chain tractor-7 was accepted for operation drive",
        "conflicting sequence digits")
end)

case("two chains are held independently", function()
    local registry = Authority.new()
    expectEqual(assert(Authority.grant(registry, "tractor-1", "bullshift", mono(50), mono(0))).epoch, 1, "first chain")
    local other = assert(Authority.grant(registry, "tractor-2", "courseplay", mono(50), mono(0)))
    expectEqual(other.epoch, 1, "second chain")
    expectEqual(Authority.revoke(registry, "tractor-1"), 2, "first chain revoked")
    expectEqual(Authority.holder(registry, "tractor-2", mono(1)), "courseplay", "second chain kept")
    expectEqual(accept(registry, other, 1), true, "second chain writes")
end)

case("holder refuses a bad registry, chain or now", function()
    expectRefused("not an authority registry", Authority.holder(nil, CHAIN, mono(1)))
    expectRefused("chain must be a non-empty string", Authority.holder(Authority.new(), "", mono(1)))
    expectRefused("now must be a monotonic stamp", Authority.holder(Authority.new(), CHAIN, gameStamp(1)))
end)

case("every authority function refuses metatables on each table argument", function()
    local registry, token = held("bullshift")
    local sent = command(token, 1)
    assert(Authority.accept(registry, sent, mono(1)))
    local rows = {
        new = { tables = {} },
        grant = { tables = { 1, 4, 5 }, registry, "tractor-8", "bullshift", mono(50), mono(0) },
        revoke = { tables = { 1 }, registry, CHAIN },
        holder = { tables = { 1, 3 }, registry, CHAIN, mono(1) },
        accept = { tables = { 1, 2, 3 }, registry, command(token, 2), mono(1) },
        actuate = { tables = { 1, 2, 3 }, registry, sent, mono(1) },
        toRecords = { tables = { 1 }, registry },
        fromRecords = { tables = { 1 }, { { chain = CHAIN, epoch = 1 } } },
    }
    -- A real registry still has the private marker after a caller adds a metatable.
    local marked = setmetatable(held("bullshift"), {
        __index = function() error("field read") end, __metatable = false,
    })
    Spec.expectTableRefusals(Authority, rows, { [registry] = marked })
end)

case("a nested deadline, chain or record with a metatable is refused without reading it", function()
    local registry, token = held("bullshift")
    local function raise() error("field read") end
    local hostiles = {
        setmetatable({}, { __index = raise, __tostring = raise, __concat = raise }),
        setmetatable({}, { __index = raise, __tostring = raise, __concat = raise, __metatable = false }),
    }
    for _, hostile in ipairs(hostiles) do -- bound: two tables
        for _, name in ipairs({ "accept", "actuate" }) do -- bound: two functions
            local sent = command(token, 1)
            sent.deadline = hostile
            expectRefused("command deadline must be a plain table without a metatable",
                Authority[name](registry, sent, mono(1)))
            sent = command(token, 1)
            sent.chain = hostile
            expectRefused("chain must be a non-empty string", Authority[name](registry, sent, mono(1)))
        end
        expectRefused("record 2 must be a plain table without a metatable",
            Authority.fromRecords({ { chain = CHAIN, epoch = 1 }, hostile }))
        expectRefused("record 1: chain must be a non-empty string",
            Authority.fromRecords({ { chain = hostile, epoch = 1 } }))
    end
end)

case("a saved list with a metatable is refused, never loaded as an empty registry", function()
    local saved = { { chain = CHAIN, epoch = 4 } }
    expectRefused("records must be a plain table without a metatable",
        Authority.fromRecords(setmetatable({}, { __index = saved })))
end)

case("Authority integer limits match float inputs", function()
    local function onHeldChain(call, _, ...)
        return call(held("bullshift"), ...)
    end
    local function onFreeChain(call, _, ...)
        return call(Authority.new(), ...)
    end
    -- Build the command from its numbers on a fresh registry; actuate gets it after accept saw the same command.
    local function send(call, epoch, sequence, deadline, now)
        local registry = held("bullshift")
        local sent = { chain = CHAIN, holder = "bullshift", epoch = epoch, sequence = sequence, operation = "drive",
            deadline = deadline }
        if call == Authority.actuate then
            Authority.accept(registry, sent, mono(1))
        end
        return call(registry, sent, now)
    end
    local function sending()
        return { args = { 1, 1, mono(50), mono(1) }, result = "boolean", invoke = send,
            numbers = { 1, 2, { 3, "segment" }, { 3, "seconds" }, { 4, "segment" }, { 4, "seconds" } } }
    end
    Spec.expectIntegerLimits(Authority, {
        new = { args = {}, numbers = {} },
        grant = { args = { false, CHAIN, "bullshift", mono(50), mono(0) }, result = "table", invoke = onFreeChain,
            numbers = { { 4, "segment" }, { 4, "seconds" }, { 5, "segment" }, { 5, "seconds" } } },
        revoke = { args = { Authority.new(), CHAIN }, numbers = {} },
        holder = { args = { false, CHAIN, mono(1) }, result = "boolean", invoke = onHeldChain,
            numbers = { { 3, "segment" }, { 3, "seconds" } } },
        accept = sending(),
        actuate = sending(),
        toRecords = { args = { Authority.new() }, numbers = {} },
        fromRecords = { args = { { chain = CHAIN, epoch = 1 } }, numbers = { { 1, "epoch" } }, result = "table",
            invoke = function(call, record) return call({ record }) end },
    })
end)

Spec.run()

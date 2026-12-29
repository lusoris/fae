-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Replay driver calls with the real board, including a delivery recorded by Haul.
local Lifecycle = dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
local Haul = dofile(arg[4])
local H = dofile(arg[5])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused
local load = { loaded = 100, delivered = 0, carrier = "truck" }

local function add(board, id, claimant)
    local job = assert(Board.add(board, { id = id, source = "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = 100 }))
    local epoch = assert(Board.claim(board, id, claimant))
    assert(Board.recordCustody(board, id, claimant, epoch, load))
    assert(Board.start(board, id, claimant, epoch))
    return job
end

local function fixture()
    local w = { board = Board.new(), plan = {}, calls = {}, stops = 0, logs = {}, status = "driving" }
    w.job = add(w.board, "j", "player")
    w.h = assert(H.new(w.board, { log = function(line)
        w.logs[#w.logs + 1] = line
        error("logger offline")
    end }))
    local function record(name, token)
        local job = w.job
        local entry = { name = name, epoch = job.claimEpoch, holder = job.claimant, state = job.state }
        w.calls[#w.calls + 1] = entry
        if token then
            entry.job, entry.claimant, entry.tokenEpoch = token.job, token.claimant, token.epoch
            token.job, token.claimant, token.epoch = "changed", "bad", 0
        end
        if w.raise == name then error({}) end
        if w.refuse == name then return false, w.detail end
        return true
    end
    w.driver = {
        name = "test",
        check = function(plan)
            equal(plan, w.plan, "check plan")
            return record("check")
        end,
        start = function(plan, token)
            equal(plan, w.plan, "start plan")
            if w.cancelOnStart then assert(Board.cancel(w.board, token.job, token.claimant, token.epoch)) end
            return record("start", token)
        end,
        poll = function(token)
            record("poll", token)
            return w.status, w.detail
        end,
        stop = function(token)
            w.stops = w.stops + 1
            return record("stop", token)
        end,
    }
    assert(H.register(w.h, w.driver))
    return w
end

local function begin(w, epoch)
    return H.begin(w.h, "j", "player", epoch or 1, "test", w.plan)
end

local function loaded(w, state, claimant, epoch)
    local job = assert(Board.get(w.board, "j"))
    equal(job, w.job, "same job")
    equal(job.id, "j", "id")
    equal(job.state, state, "state")
    equal(job.claimant, claimant, "claimant")
    equal(job.claimEpoch, epoch, "epoch")
    local cargo = assert(Board.custody(w.board, job.id))
    equal(cargo.loaded, 100, "still loaded")
    equal(cargo.delivered, 0, "delivered")
    equal(cargo.carrier, "truck", "carrier")
    equal(cargo.observedEpoch, 1, "original observation")
end

local function unchanged(board, before, retired)
    local after, ids = Board.toRecords(board)
    equal(#after, #before, "record count")
    equal(#ids, #retired, "retired count")
    for i, record in ipairs(before) do -- bound: fixture jobs
        for key, value in pairs(record) do -- bound: thirteen record fields
            equal(after[i][key], value, key)
        end
        for key, value in pairs(after[i]) do -- bound: thirteen record fields
            equal(record[key], value, key)
        end
    end
    for i, id in ipairs(retired) do -- bound: fixture retired ids
        equal(ids[i], id, "retired id")
    end
end

case("idle never starts and registration requires a unique complete driver", function()
    equal(FaeHandover, H, "global")
    refused("fae_auto_board", H.new({}))
    local h = assert(H.new(Board.new()))
    equal(H.tick(h, { manual = true }), "idle", "empty")
    refused("fae_auto_idle", H.takeOver(h, "player"))
    refused("fae_auto_idle", H.giveBack(h))
    local w = fixture()
    refused("fae_auto_driver", H.register(h, false))
    for _, field in ipairs({ "name", "check", "start", "poll", "stop" }) do -- bound: five fields
        local valid = w.driver[field]
        w.driver[field] = ""
        refused("fae_auto_driver", H.register(h, w.driver))
        w.driver[field] = valid
    end
    assert(H.register(h, w.driver))
    refused("fae_auto_driver", H.register(h, w.driver))
    equal(H.tick(w.h), "idle", "idle after registration")
    equal(#w.calls, 0, "no automatic start")
end)

case("VS06 transfers precede start and stop and each call owns its token", function()
    local w = fixture()
    local original, order = Board.handOff, {}
    local function handOff(...)
        order[#order + 1] = #w.calls
        return original(...)
    end
    Board.handOff = handOff
    local t = begin(w)
    Board.handOff = original
    equal(order[1], 1, "handoff after check and before start")
    assert(t)
    equal(w.calls[1].name, "check", "check first")
    equal(w.calls[1].holder, "player", "original holder")
    equal(w.calls[1].epoch, 1, "before handoff")
    equal(w.calls[2].name, "start", "start next")
    equal(w.calls[2].holder, "helper:test", "new holder at start")
    equal(w.calls[2].epoch, 2, "raised before start")
    loaded(w, "active", "helper:test", 2)
    refused("held by", Board.recordCustody(w.board, "j", "player", 1, load))
    equal(t.job, "j", "returned id")
    equal(t.claimant, "helper:test", "returned claimant")
    equal(t.epoch, 2, "returned epoch")
    t.job, t.claimant, t.epoch = "bad", "bad", -1
    equal(H.tick(w.h), "driving", "poll")
    Board.handOff = handOff
    local epoch = H.takeOver(w.h, "player")
    Board.handOff = original
    equal(order[2], 3, "handoff after poll and before stop")
    equal(epoch, 3, "new epoch")
    equal(w.calls[3].name, "poll", "polled")
    equal(w.calls[4].name, "stop", "stopped")
    equal(w.calls[4].holder, "player", "new holder at stop")
    equal(w.calls[4].epoch, 3, "raised before stop")
    for i = 2, 4 do -- bound: start, poll, stop
        equal(w.calls[i].job, "j", "token job")
        equal(w.calls[i].claimant, "helper:test", "token claimant")
        equal(w.calls[i].tokenEpoch, 2, "token epoch")
    end
    loaded(w, "active", "player", 3)
    refused("held by", Board.recordCustody(w.board, "j", "helper:test", 2, load))
    refused("stale", Board.recordCustody(w.board, "j", "player", 1, load))
end)

case("claim lost inside start stops immediately without reassigning the job", function()
    local w = fixture()
    w.cancelOnStart = true
    refused("fae_auto_stale", begin(w))
    equal(w.stops, 1, "stopped before returning")
    equal(w.job.releaseReason, "cancel", "external release preserved")
    loaded(w, "open", nil, 2)
    equal(H.tick(w.h), "idle", "no driving")
end)

case("wrong driver and every refusal before start leave records equal", function()
    local w = fixture()
    local records, retired = Board.toRecords(w.board)
    refused("fae_auto_driver", H.begin(w.h, "j", "player", 1, "other", w.plan))
    equal(#w.calls, 0, "no fallback")
    unchanged(w.board, records, retired)
    w.refuse = "check"
    refused("fae_auto_check", begin(w))
    unchanged(w.board, records, retired)
    w.refuse, w.raise = nil, "check"
    refused("fae_auto_check", begin(w))
    unchanged(w.board, records, retired)
    w.raise = nil
    refused("fae_auto_board", begin(w, 0))
    unchanged(w.board, records, retired)
    refused("fae_auto_board", H.begin(w.h, "missing", "player", 1, "test", w.plan))
    unchanged(w.board, records, retired)
    equal(#w.calls, 4, "only checks")
    for _, call in ipairs(w.calls) do -- bound: four checks
        equal(call.name, "check", "no start")
    end
end)

case("failed start stops before returning a fresh player epoch", function()
    for _, mode in ipairs({ "refuse", "raise" }) do -- bound: two start failures
        local w = fixture()
        w[mode] = "start"
        local token, reason, epoch = begin(w)
        refused("fae_auto_start", token, reason)
        equal(epoch, 3, "rollback epoch")
        equal(w.calls[3].name, "stop", "cleanup")
        equal(w.calls[3].holder, "helper:test", "stop before rollback")
        equal(w.calls[3].tokenEpoch, 2, "failed token")
        loaded(w, "active", "player", epoch)
        equal(H.tick(w.h), "idle", "no resume")
        equal(w.stops, 1, "one cleanup")
    end
end)

case("manual wins over ended even on a claimed job", function()
    local w = fixture()
    assert(Board.handBack(w.board, "j", "player", 1))
    local epoch = assert(Board.claim(w.board, "j", "player"))
    assert(begin(w, epoch))
    w.status = "ended"
    local state, why = H.tick(w.h, { manual = true, claimant = "second" })
    equal(state, "idle", "manual")
    equal(why, "fae_auto_manual", "reason")
    equal(w.calls[3].name, "stop", "no poll")
    loaded(w, "claimed", "second", 4)
end)

case("giveBack revokes rights before stop and never reclaims", function()
    local w = fixture()
    assert(begin(w))
    local records, retired = Board.toRecords(w.board)
    refused("fae_auto_busy", begin(w))
    unchanged(w.board, records, retired)
    assert(H.giveBack(w.h))
    equal(w.calls[3].state, "open", "open at stop")
    equal(w.job.releaseReason, "handBack", "release")
    refused("not allowed", Board.recordCustody(w.board, "j", "helper:test", 2, load))
    equal(H.tick(w.h), "idle", "no restart")
    loaded(w, "open", nil, 2)
end)

case("every non-driving poll gives back and preserves the last reason", function()
    local rows = { { "ended", "ended" }, { "blocked", "blocked" }, { "gone", "gone" },
        { "unknown", "poll" }, { nil, "poll" }, { {}, "poll" }, { "driving", "poll", "poll" } }
    for _, row in ipairs(rows) do -- bound: seven poll outcomes
        local w = fixture()
        assert(begin(w))
        w.status, w.raise = row[1], row[3]
        local state, why = H.tick(w.h)
        equal(state, "idle", "stopped")
        equal(why, "fae_auto_" .. row[2], "exit reason")
        local _, last = H.tick(w.h)
        equal(last, why, "retained")
        equal(w.stops, 1, "one stop")
        loaded(w, "open", nil, 2)
    end
    local w = fixture()
    assert(begin(w))
    w.status, w.detail = "blocked", "fae_auto_limit"
    local _, detail = H.tick(w.h)
    equal(detail, w.detail, "driver reason")
end)

case("stop retries exclude new trips and log once despite logger failure", function()
    local w = fixture()
    assert(begin(w))
    w.refuse = "stop"
    equal(H.takeOver(w.h, "player"), 3, "player epoch")
    loaded(w, "active", "player", 3)
    refused("fae_auto_busy", begin(w, 3))
    w.refuse, w.raise = nil, "stop"
    local state, why = H.tick(w.h, { manual = true, claimant = "other" })
    equal(state, "stopping", "retry failed")
    equal(why, "fae_auto_manual", "cause kept")
    refused("fae_auto_busy", begin(w, 3))
    equal(w.stops, 2, "two failures")
    w.raise = nil
    equal(H.tick(w.h), "idle", "retry succeeded")
    equal(w.stops, 3, "third stop")
    equal(#w.logs, 1, "one warning")
    assert(type(w.logs[1]) == "string" and not w.logs[1]:find("[\r\n]"))
    loaded(w, "active", "player", 3)
    assert(begin(w, 3))
    w.raise = "stop"
    assert(H.giveBack(w.h))
    equal(#w.logs, 2, "one more for next trip")
end)

case("cancel handoff removal and newer helper epoch stop without board writes", function()
    for _, change in ipairs({ "cancel", "handoff", "removed", "renew" }) do -- bound: four stale paths
        local w = fixture()
        local t = assert(begin(w))
        if change == "cancel" then
            assert(Board.cancel(w.board, "j", t.claimant, 2))
        elseif change == "removed" then
            assert(Board.finish(w.board, "j", t.claimant, 2))
            equal(Board.removeFinished(w.board), 1, "removed")
        else
            local epoch = assert(Board.handOff(w.board, "j", t.claimant, 2, "other"))
            if change == "renew" then assert(Board.handOff(w.board, "j", "other", epoch, t.claimant)) end
        end
        local records, retired = Board.toRecords(w.board)
        local back, pass, writes = Board.handBack, Board.handOff, 0
        local function write() writes = writes + 1 end
        Board.handBack, Board.handOff = write, write
        local state, why = H.tick(w.h, { manual = true, claimant = "player" })
        Board.handBack, Board.handOff = back, pass
        equal(writes, 0, "no board call")
        equal(state, "idle", "idle")
        equal(why, "fae_auto_stale", "stale")
        equal(w.calls[3].name, "stop", "no poll")
        equal(w.stops, 1, "one stop")
        unchanged(w.board, records, retired)
    end
end)

case("Haul finishes while driving and no tick reopens it", function()
    local w = fixture()
    local ledger = assert(Receipts.new("test"))
    local haul = Haul.new(ledger, { log = function() end })
    local function observe(litres, station, name, stock)
        local reading = { litres = litres, carrier = "truck", chain = "truck" }
        reading[station] = { name = name, stock = stock }
        Haul.observe(haul, w.board, w.job, reading, 1)
    end
    w.board = Board.new()
    w.job = assert(Board.add(w.board, { id = "j", source = "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = 100 }))
    w.h = assert(H.new(w.board))
    assert(H.register(w.h, w.driver))
    assert(Board.claim(w.board, "j", "player"))
    assert(begin(w))
    observe(0, "source", "Farm", 100)
    observe(100, "source", "Farm", 0)
    observe(100, "destination", "Mill", 0)
    equal(H.tick(w.h), "driving", "loaded")
    observe(0, "destination", "Mill", 100)
    Haul.flush(haul, w.board, w.job)
    equal(w.job.state, "finished", "receipt finished")
    equal(w.job.delivered, 100, "delivered")
    local records, retired = Board.toRecords(w.board)
    equal(H.tick(w.h), "idle", "finished")
    equal(H.tick(w.h), "idle", "still finished")
    equal(w.stops, 1, "one stop")
    equal(w.calls[4].name, "stop", "no more polling")
    unchanged(w.board, records, retired)
end)

case("epoch exhaustion refuses begin and reopens on takeover or rollback", function()
    local max = Lifecycle.MAX_EPOCH
    local w = fixture()
    w.job.claimEpoch = max
    local records, retired = Board.toRecords(w.board)
    refused("fae_auto_board", begin(w, max))
    equal(#w.calls, 1, "only checked")
    unchanged(w.board, records, retired)
    w.job.claimEpoch = max - 1
    equal(assert(begin(w, max - 1)).epoch, max, "last epoch")
    refused("fae_auto_board", H.takeOver(w.h, "player"))
    equal(w.stops, 1, "stop at bound")
    equal(w.calls[4].state, "open", "reopened before stop")
    loaded(w, "open", nil, max)
    w = fixture()
    w.job.claimEpoch, w.refuse = max - 1, "start"
    local token, why, epoch = begin(w, max - 1)
    refused("fae_auto_start", token, why)
    equal(epoch, nil, "no player epoch")
    loaded(w, "open", nil, max)
end)

case("restore releases distinct helpers once and keeps players and finished jobs", function()
    refused("fae_auto_board", H.restore({}))
    local board = Board.new()
    equal(H.restore(board), 0, "empty")
    add(board, "a", "helper:first")
    add(board, "b", "helper:second")
    add(board, "c", "player:helper:first")
    add(board, "d", "helper:first")
    assert(Board.finish(board, "d", "helper:first", 1))
    board = assert(Board.fromRecords(Board.toRecords(board)))
    local original, calls = Board.releaseClaimant, 0
    Board.releaseClaimant = function(b, name)
        calls = calls + 1
        return original(b, name)
    end
    local result = H.restore(board)
    Board.releaseClaimant = original
    equal(result, 2, "jobs released")
    equal(calls, 2, "one per distinct helper")
    for _, id in ipairs({ "a", "b" }) do -- bound: two helper jobs
        local job = assert(Board.get(board, id))
        equal(job.state, "open", id)
        equal(job.loaded, 100, "cargo")
        equal(job.carrier, "truck", "carrier")
    end
    equal(Board.get(board, "c").claimant, "player:helper:first", "player")
    equal(Board.get(board, "d").state, "finished", "finished")
    equal(H.restore(board), 0, "idempotent")
    equal(H.tick(assert(H.new(board))), "idle", "no resume")
end)

Spec.run()

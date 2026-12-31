-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Replay server decisions and client snapshots with the real board, save format and receipt ledger.
local Lifecycle = dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
local Save = dofile(arg[4])
local Shared = dofile(arg[5])
local Haul = dofile(arg[6])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused
local empty = assert(Receipts.new("bullshift"))
local bad, taken, changed = "bullshift_shared_bad", "bullshift_shared_taken", "bullshift_shared_changed"

local function spec(id)
    return { id = id, cargo = "WHEAT", quantity = 100, source = "Farm", destination = "Mill" }
end

local function fixture(count)
    local board = Board.new()
    for i = 1, count or 1 do -- bound: Board.MAX_JOBS
        assert(Board.add(board, spec("job-" .. i)))
    end
    return assert(Shared.new(board)), Board.get(board, "job-1")
end

local function apply(s, who, job, action)
    equal(assert(Shared.apply(s, who, assert(Shared.request(job, action)))), true, action)
end

local function denied(s, who, request, why)
    local before = assert(Board.fromRecords(Board.toRecords(s.board)))
    local revision = s.revision
    local result, reason = Shared.apply(s, who, request)
    equal(result, nil, "refused")
    equal(reason, why, "reason")
    equal(s.revision, revision, "refused revision")
    assert(Save.matches(before, s.board, empty, empty))
end

case("refresh remembers ordered job fields and touches once per changed board", function()
    local s, job = fixture()
    local function check(expected, label)
        equal(assert(Shared.refresh(s)), expected, label)
        equal(s.revision, expected, label .. " revision")
        equal(assert(Shared.refresh(s)), expected, label .. " unchanged")
    end
    check(1, "first")
    assert(Board.claim(s.board, job.id, "player"))
    check(2, "three fields")
    assert(Board.start(s.board, job.id, "player", job.claimEpoch))
    check(3, "state")
    job.claimant = "helper:native"
    check(4, "claimant")
    job.claimEpoch = job.claimEpoch + 1
    check(5, "epoch")
    assert(Board.finish(s.board, job.id, job.claimant, job.claimEpoch))
    check(6, "finished")
    assert(Board.removeFinished(s.board))
    check(7, "removed")
    assert(Board.add(s.board, spec("job-2")))
    check(8, "added")
    assert(Board.add(s.board, spec("job-3")))
    check(9, "second")
    local order = s.board.order
    order[1], order[2] = order[2], order[1]
    check(10, "order of equal states")
end)

--- Change just one custody field between snapshots.
local function progress(field, value)
    local s, job = fixture()
    local epoch = assert(Board.claim(s.board, job.id, "player"))
    assert(Board.recordCustody(s.board, job.id, "player", epoch, { loaded = 5, carrier = "a", delivered = 1 }))
    equal(Shared.refresh(s), 1, "initial custody")
    job[field] = value
    equal(Shared.refresh(s), 2, field .. " revision")
    equal(Shared.refresh(s), 2, field .. " unchanged")
end

--- A partial load changes the revision without a state transition.
case("refresh publishes loaded litres", function() progress("loaded", 6) end)

--- Delivered litres can change under the same claim.
case("refresh publishes delivered litres", function() progress("delivered", 2) end)

--- A new tractor can carry the same quantity.
case("refresh publishes the carrier", function() progress("carrier", "b") end)

case("refresh checks the last job and refuses a change past the last revision", function()
    local s = fixture(Board.MAX_JOBS)
    refused(bad, Shared.refresh({}))
    equal(Shared.refresh(s), 1, "first full board")
    assert(Board.claim(s.board, "job-" .. Board.MAX_JOBS, "player"))
    equal(Shared.refresh(s), 2, "last job")
    s.revision = Board.MAX_NUMBER
    assert(Board.claim(s.board, "job-1", "player"))
    refused(bad, Shared.refresh(s))
    refused(bad, Shared.refresh(s))
end)

case("VS08 first of two claimants wins in either order", function()
    equal(BullShiftSharedBoard, Shared, "global")
    for _, order in ipairs({ "AB", "BA" }) do -- bound: two orders
        local s, job = fixture()
        equal(s.revision, 1, "initial revision")
        local first, second = assert(Shared.request(job, "claim")), assert(Shared.request(job, "claim"))
        equal(table.concat(first, "|"), "claim|job-1|open|0", "no claimant")
        equal(Shared.apply(s, order:sub(1, 1), first), true, "won")
        equal(job.claimant, order:sub(1, 1), "connection claimant")
        equal(s.revision, 2, "one change")
        denied(s, order:sub(2), second, taken)
    end
end)

case("all six orders of three claims give one holder and two denials", function()
    for _, order in ipairs({ "ABC", "ACB", "BAC", "BCA", "CAB", "CBA" }) do -- bound: six permutations
        local s, job = fixture()
        local requests = {}
        for _, name in ipairs({ "A", "B", "C" }) do -- bound: three observers
            requests[name] = assert(Shared.request(job, "claim"))
        end
        local first = order:sub(1, 1)
        assert(Shared.apply(s, first, requests[first]))
        for i = 2, 3 do -- bound: two losing players
            local name = order:sub(i, i)
            denied(s, name, requests[name], taken)
        end
        equal(job.claimant, first, order)
        equal(job.claimEpoch, 1, "one epoch")
        equal(s.revision, 2, "one grant")
    end
end)

case("handback makes an open job stale even in the same state", function()
    local s, job = fixture()
    local old = assert(Shared.request(job, "claim"))
    apply(s, "A", job, "claim")
    apply(s, "A", job, "handBack")
    equal(job.state, "open", "returned")
    equal(s.revision, 3, "two actions")
    denied(s, "B", old, changed)
end)

local function sample(haul, board, job, litres, station)
    Haul.observe(haul, board, job, {
        carrier = "truck", chain = "truck", litres = litres,
        source = station == job.source and { name = station } or nil,
        destination = station == job.destination and { name = station } or nil,
    }, 0.5)
end

local function reclaim(loaded, delivered, holder)
    local s, job = fixture()
    local haul = Haul.new(assert(Receipts.new("bullshift")), { log = function() end })
    apply(s, "A", job, "claim")
    sample(haul, s.board, job, 0, job.source)
    sample(haul, s.board, job, loaded, job.source)
    Haul.flush(haul, s.board, job)
    if delivered > 0 then
        sample(haul, s.board, job, loaded - delivered, job.destination)
        Haul.flush(haul, s.board, job)
    end
    equal(job.state, "active", "counted load")
    equal(job.delivered, delivered, "counted delivery")
    apply(s, "A", job, "handBack")
    apply(s, holder, job, "claim")
    equal(job.custodyEpoch, 1, "previous observation")
    equal(job.claimEpoch, 2, "new claim")
    return s, job, haul
end

local function reload(board, ledger)
    local values = {}
    local function set(path, value) values[path] = value end
    local function get(path) return values[path] end
    assert(Save.write(board, { setInt = set, setString = set }, ledger))
    local stored, receipts = Save.read({ getInt = get, getString = get })
    assert(stored, receipts)
    assert(Save.matches(board, stored, ledger, receipts))
    return stored, receipts
end

case("start keeps counted cargo across claims and reload until unload finishes", function()
    local s, job, haul = reclaim(100, 0, "B")
    apply(s, "B", job, "start")
    equal(job.state, "active", "started")
    local seen = assert(Board.custody(s.board, job.id))
    equal(seen.loaded, 100, "still aboard")
    equal(seen.delivered, 0, "nothing delivered")
    equal(seen.carrier, "truck", "same carrier")
    equal(seen.current, true, "current custody")
    equal(seen.observedEpoch, 2, "new observation")
    local board, ledger = reload(s.board, haul.ledger)
    job = assert(Board.get(board, job.id))
    haul = Haul.new(ledger, { log = function() end })
    sample(haul, board, job, 100, job.destination)
    sample(haul, board, job, 0, job.destination)
    Haul.flush(haul, board, job)
    equal(job.state, "finished", "counted unload")
    equal(job.delivered, 100, "delivery")
    equal(job.loaded, 0, "empty")
    local rows = assert(Receipts.list(ledger))
    equal(#rows, 2, "only load and unload")
    equal(rows[1].epoch, 1, "original load")
    equal(rows[2].epoch, 2, "new unload")
    local totals = assert(Receipts.totals(ledger, job.id))
    equal(totals.loaded, 100, "loaded once")
    equal(totals.delivered, 100, "delivered once")
    equal(totals.onCarrier, 0, "balance")
    reload(board, ledger)
end)

case("start preserves partial delivery with no carrier through manual finish", function()
    local s, job, haul = reclaim(40, 40, "B")
    apply(s, "B", job, "start")
    equal(job.state, "active", "started")
    equal(job.loaded, 0, "empty")
    equal(job.carrier, nil, "no carrier")
    equal(job.custodyEpoch, 2, "current observation")
    apply(s, "B", job, "finish")
    equal(job.state, "finished", "manual finish")
    equal(job.delivered, 40, "delivery retained")
    equal(#Receipts.list(haul.ledger), 2, "no new receipt")
end)

case("start and finish work without either station after reclaim", function()
    local s, job, haul = reclaim(80, 20, "A")
    sample(haul, s.board, job, 60)
    apply(s, "A", job, "start")
    sample(haul, s.board, job, 0)
    Haul.flush(haul, s.board, job)
    apply(s, "A", job, "finish")
    equal(job.state, "finished", "manual finish")
    equal(job.loaded, 60, "last counted load")
    equal(job.delivered, 20, "last counted delivery")
    equal(#Receipts.list(haul.ledger), 2, "unresolved transfer not counted")
end)

local function withCustodyRefused(check, ...)
    local record = Board.recordCustody
    Board.recordCustody = function() return nil, "custody refused" end
    local ok, reason = pcall(check, ...)
    Board.recordCustody = record
    assert(ok, reason)
end

case("refused starts leave old custody and revision untouched", function()
    local s, job = reclaim(100, 0, "B")
    local request = assert(Shared.request(job, "start"))
    denied(s, "A", request, taken)
    denied(s, "B", { "start", job.id, "claimed", "1" }, changed)
    denied(s, "B", { "start", job.id, "active", "2" }, changed)
    withCustodyRefused(denied, s, "B", request, "custody refused")
end)

case("start skips recording current custody", function()
    local s, job = fixture()
    apply(s, "A", job, "claim")
    assert(Board.recordCustody(s.board, job.id, "A", 1, { loaded = 0, delivered = 20 }))
    withCustodyRefused(apply, s, "A", job, "start")
    equal(job.state, "active", "started")
    equal(job.delivered, 20, "delivery retained")
end)

case("start on an active handoff cannot change custody", function()
    local s, job = fixture()
    apply(s, "A", job, "claim")
    apply(s, "A", job, "start")
    assert(Board.recordCustody(s.board, job.id, "A", 1, { loaded = 10, delivered = 0, carrier = "truck" }))
    assert(Board.handOff(s.board, job.id, "A", 1, "B"))
    local _, reason = Board.start(s.board, job.id, "B", 2)
    denied(s, "B", Shared.request(job, "start"), reason)
end)

case("start leaves unrecorded custody at epoch zero", function()
    local s, job = fixture()
    apply(s, "A", job, "claim")
    apply(s, "A", job, "start")
    equal(job.custodyEpoch, 0, "never observed")
end)

case("double click uses one epoch", function()
    local s, job = fixture()
    local click = assert(Shared.request(job, "claim"))
    assert(Shared.apply(s, "A", click))
    denied(s, "A", click, changed)
    equal(job.claimEpoch, 1, "epoch")
end)

case("same epoch with a stale state cannot finish", function()
    local s, job = fixture()
    apply(s, "A", job, "claim")
    local early = assert(Shared.request(job, "finish"))
    local _, reason = Board.finish(s.board, job.id, "A", job.claimEpoch)
    assert(reason:find("not allowed", 1, true))
    denied(s, "A", early, reason)
    apply(s, "A", job, "start")
    denied(s, "A", early, changed)
end)

case("foreign holder takes precedence even with the current epoch", function()
    local s, job = fixture()
    apply(s, "A", job, "claim")
    for _, action in ipairs({ "start", "finish", "handBack" }) do -- bound: three holder actions
        if action == "finish" then apply(s, "A", job, "start") end
        local request = assert(Shared.request(job, action))
        denied(s, "B", request, taken)
        request[4] = "0"
        denied(s, "B", request, taken)
    end
    apply(s, "A", job, "finish")
    denied(s, "B", { "claim", job.id, "open", "0" }, changed)
end)

case("untrusted requests leave records and revision unchanged", function()
    local s, job = fixture()
    local long = string.rep("a", 257)
    local function raise() error("metamethod ran") end
    local meta = { __index = raise, __len = raise, __pairs = raise, __tostring = raise, __metatable = false }
    local hidden = setmetatable(assert(Shared.request(job, "claim")), meta)
    local invalid = {
        false, 1, "claim", {}, { "clear", "A" }, { "claim", job.id, "open", "0", "A" },
        { "claim", job.id, "open", "0", claimant = "A" }, { "clear", [1000] = "A" },
        { "add", "WHEAT", "1", "Farm", "Mill", "job-2" }, { "start", nil, "open", "0" },
        { "claim", job.id, "open", 0 }, { "claim", job.id, "unknown", "0" }, { "cancel", job.id, "open", "0" },
        { "claim", job.id, "open" }, { "claim", "", "open", "0" }, { "claim", long, "open", "0" },
        { "claim", job.id .. "\000", "open", "0" }, { "add", "WHEAT", "1", "Farm\n", "Mill" },
        { "add", "WHEAT", "1", "Farm", long }, { "add", "WHEAT", 1, "Farm", "Mill" },
        { "add", hidden, "1", "Farm", "Mill" }, { "clear", [0] = "A" }, hidden,
    }
    for _, request in ipairs(invalid) do -- bound: invalid fixtures above
        denied(s, "A", request, bad)
    end
    for _, number in ipairs({ "nan", "-inf", "inf", "1e999", "-1", long, "0x1", "1\000" }) do -- bound: eight
        denied(s, "A", { "claim", job.id, "open", number }, bad)
        denied(s, "A", { "add", "WHEAT", number, "Farm", "Mill" }, bad)
    end
    for _, epoch in ipairs({ "0.5", "9007199254740992", "1e-999", "0.00000000000000001" }) do -- bound: four
        denied(s, "A", { "claim", job.id, "open", epoch }, bad)
    end
    denied(s, "A", { "add", "WHEAT", "0", "Farm", "Mill" }, bad)
    denied(s, "", Shared.clearRequest(), bad)
    refused(bad, Shared.request(job, "clear"))
    refused(bad, Shared.addRequest({ cargo = long, source = "Farm", destination = "Mill", quantity = 1 }))
    for _, number in ipairs({ 0, -1, 0 / 0, math.huge, "1" }) do -- bound: five invalid quantities
        local fields = spec()
        fields.quantity = number
        refused(bad, Shared.addRequest(fields))
    end
    for _, epoch in ipairs({ -1, 0.1, 0 / 0, math.huge, Lifecycle.MAX_EPOCH + 1, "0" }) do -- bound: six
        refused(bad, Shared.request({ id = job.id, state = "open", claimEpoch = epoch }, "claim"))
    end
end)

case("public calls refuse metatables and unmarked objects", function()
    local s, job = fixture()
    local mirror, part = Shared.mirror(), assert(Shared.parts(s))[1]
    Spec.expectTableRefusals(Shared, {
        new = { s.board, tables = { 1 } }, request = { job, "claim", tables = { 1, 2 } },
        addRequest = { spec(), tables = { 1 } }, clearRequest = { tables = {} },
        apply = { s, "A", Shared.request(job, "claim"), tables = { 1, 2, 3 } },
        leave = { s, "A", tables = { 1, 2 } }, reopen = { s, "player:", tables = { 1, 2 } },
        touch = { s, tables = { 1 } }, parts = { s, tables = { 1 } }, mirror = { tables = {} },
        receive = { mirror, part, tables = { 1, 2 } }, refresh = { s, tables = { 1 } },
    })
    refused(bad, Shared.touch({ board = s.board, revision = 1 }))
    refused(bad, Shared.receive({ revision = 0 }, part))
    s.revision, mirror.revision = {}, {}
    refused(bad, Shared.parts(s))
    refused(bad, Shared.receive(mirror, part))
    s.revision, mirror.revision = 1, 0
    refused(bad, Shared.parts(setmetatable(s, { __metatable = false })))
    refused(bad, Shared.receive(setmetatable(mirror, {}), part))
end)

case("a refused board record never becomes a partial snapshot or a new id", function()
    local s, job = fixture(2)
    job.quantity = -1
    local records, reason = Board.toRecords(s.board)
    refused("cannot be saved", records, reason)
    refused(reason, Shared.parts(s))
    refused(reason, Shared.apply(s, "A", Shared.addRequest(spec())))
    refused(reason, Shared.reopen(s, "player:"))
    equal(s.revision, 1, "no change")
    equal(#Board.list(s.board), 2, "no addition")
end)

case("server numbers concurrent adds and never reuses cleared ids", function()
    local s = fixture(0)
    local fields = spec("job-999")
    fields.cargo, fields.quantity = string.rep("W", 256), 1.2345678901234567
    local a, b = assert(Shared.addRequest(fields)), assert(Shared.addRequest(spec()))
    equal(#a, 5, "no id")
    assert(Shared.apply(s, "A", a))
    assert(Shared.apply(s, "B", b))
    local first, second = Board.get(s.board, "job-1"), Board.get(s.board, "job-2")
    equal(first.cargo, fields.cargo, "text boundary")
    equal(first.quantity, fields.quantity, "quantity precision")
    equal(first.source, fields.source, "source")
    equal(first.destination, fields.destination, "destination")
    equal(#Board.list(s.board), 2, "both added")
    for _, action in ipairs({ "claim", "start", "finish" }) do -- bound: three transitions
        apply(s, "B", second, action)
    end
    local old = assert(Shared.request(second, "claim"))
    assert(Shared.apply(s, "A", Shared.clearRequest()))
    denied(s, "B", old, "bullshift_shared_gone")
    assert(Shared.apply(s, "B", b))
    assert(Board.get(s.board, "job-3"))
    equal(s.revision, 8, "all seven successes")
    denied(fixture(Board.MAX_JOBS), "A", a, "bullshift_reason_full")
    local exhausted = assert(Board.fromRecords({}, { "job-9007199254740991" }))
    denied(assert(Shared.new(exhausted)), "A", b, "bullshift_reason_ids_used_up")
end)

case("last exact epoch and last revision never wrap", function()
    local s, job = fixture()
    job.claimEpoch, job.releaseReason = Lifecycle.MAX_EPOCH - 1, "handBack"
    apply(s, "A", job, "claim")
    local back = assert(Shared.request(job, "handBack"))
    equal(back[4], "9007199254740991", "epoch digits")
    assert(Shared.apply(s, "A", back))
    local _, reason = Board.claim(s.board, job.id, "A")
    denied(s, "A", Shared.request(job, "claim"), reason)
    s.revision = Board.MAX_NUMBER - 1
    equal(Shared.touch(s), Board.MAX_NUMBER, "last revision")
    equal(Shared.parts(s)[1][1], "9007199254740991", "revision digits")
    refused(bad, Shared.touch(s))
    denied(s, "A", Shared.addRequest(spec()), bad)
end)

case("leave preserves cargo and other holders and invalidates pending requests", function()
    local s, job = fixture(3)
    local second, third = Board.get(s.board, "job-2"), Board.get(s.board, "job-3")
    apply(s, "A", job, "claim")
    apply(s, "A", job, "start")
    apply(s, "A", second, "claim")
    apply(s, "B", third, "claim")
    local old = assert(Shared.request(job, "finish"))
    assert(Board.recordCustody(s.board, job.id, "A", 1, { loaded = 70, carrier = "truck", delivered = 20 }))
    equal(Shared.touch(s), 6, "external change")
    equal(Shared.leave(s, "A"), 2, "released")
    equal(s.revision, 7, "one revision for both")
    equal(job.state, "open", "active released")
    equal(second.state, "open", "claim released")
    equal(third.claimant, "B", "other holder")
    equal(job.carrier, "truck", "carrier")
    equal(job.loaded, 70, "loaded")
    equal(job.delivered, 20, "delivered")
    denied(s, "A", old, changed)
    equal(Shared.leave(s, "A"), 0, "again")
    equal(s.revision, 7, "no change")
end)

case("reopen releases only the loaded player prefix", function()
    local s = fixture(6)
    local names = { "player:A", "player:B", "player:A", "player", "helper:player:A", "player:C" }
    for i, name in ipairs(names) do -- bound: six claimants including repeats
        assert(Board.claim(s.board, "job-" .. i, name))
    end
    assert(Board.start(s.board, "job-6", "player:C", 1))
    assert(Board.finish(s.board, "job-6", "player:C", 1))
    s = assert(Shared.new(assert(Board.fromRecords(Board.toRecords(s.board)))))
    equal(Shared.reopen(s, "player:"), 3, "jobs released")
    equal(Shared.reopen(s, "player:"), 0, "no second release")
    equal(s.revision, 2, "one batch")
    for i = 1, 3 do -- bound: three released jobs
        equal(Board.get(s.board, "job-" .. i).state, "open", "released")
    end
    equal(Board.get(s.board, "job-4").claimant, "player", "exact player")
    equal(Board.get(s.board, "job-5").claimant, "helper:player:A", "substring")
    equal(Board.get(s.board, "job-6").state, "finished", "finished")
end)

local function roundTrip(s)
    local mirror, parts = Shared.mirror(), assert(Shared.parts(s))
    assert(#parts >= 1 and #parts <= 117, "part bound")
    local board
    for i = #parts, 1, -1 do -- bound: 117 parts
        local part = parts[i]
        equal(part[1], "1", "revision")
        equal(part[2], tostring(i), "index")
        equal(part[3], tostring(#parts), "count")
        assert(#part >= 6 and #part <= 195 and #part % 3 == 0, "one to 64 triples")
        for j = 1, #part do -- bound: 195 strings
            equal(type(part[j]), "string", "wire type")
        end
        board = Shared.receive(mirror, part)
        if i > 1 then
            equal(board, false, "incomplete")
            equal(Shared.receive(mirror, part), false, "repeat")
            equal(mirror.board, nil, "no early publication")
        end
    end
    assert(board and board ~= s.board)
    equal(mirror.board, board, "published")
    equal(mirror.revision, 1, "complete")
    assert(Save.matches(s.board, board, empty, empty))
    equal(Shared.receive(mirror, parts[1]), false, "already received")
    return board
end

case("empty and single job mirrors use BoardSave write order", function()
    roundTrip(fixture(0))
    local s, job = fixture()
    local part = assert(Shared.parts(s))[1]
    local index = 4
    local function expect(path, kind, value)
        equal(part[index], path, "path")
        equal(part[index + 1], kind, "kind")
        equal(part[index + 2], tostring(value), "value")
        index = index + 3
    end
    assert(Save.write(s.board, {
        setString = function(path, value) expect(path, "string", value) end,
        setInt = function(path, value) expect(path, "int", value) end,
    }, empty))
    equal(index, #part + 1, "all entries")
    local copy = roundTrip(s)
    apply(s, "A", job, "claim")
    equal(Board.get(copy, job.id).state, "open", "independent copy")
end)

case("maximum board and retired ids round trip reversed with repeated parts", function()
    local retired = {}
    for i = 1, Board.MAX_RETIRED do -- bound: Board.MAX_RETIRED
        retired[i] = "old-" .. i
    end
    local board = assert(Board.fromRecords({}, retired))
    for i = 1, Board.MAX_JOBS do -- bound: Board.MAX_JOBS
        local job = assert(Board.add(board, spec("job-" .. i)))
        assert(Board.claim(board, job.id, "A"))
        assert(Board.recordCustody(board, job.id, "A", 1, { loaded = 50, delivered = 1, carrier = "truck" }))
    end
    roundTrip(assert(Shared.new(board)))
end)

case("a missing part keeps the last board until a newer revision completes", function()
    local s, job = fixture(8)
    local mirror = Shared.mirror()
    local first = assert(Shared.parts(s))
    equal(#first, 2, "two parts")
    equal(Shared.receive(mirror, first[1]), false, "first")
    local old = assert(Shared.receive(mirror, first[2]))
    apply(s, "A", job, "claim")
    local second = assert(Shared.parts(s))
    equal(Shared.receive(mirror, second[1]), false, "missing last")
    equal(Shared.receive(mirror, second[1]), false, "duplicate")
    equal(mirror.board, old, "last complete")
    equal(mirror.revision, 1, "unchanged revision")
    apply(s, "A", job, "start")
    local third = assert(Shared.parts(s))
    equal(Shared.receive(mirror, third[2]), false, "newer interrupts")
    equal(Shared.receive(mirror, second[2]), false, "unfinished older ignored")
    equal(mirror.board, old, "still showing first")
    third[2][6] = "reused input buffer"
    local latest = assert(Shared.receive(mirror, third[1]))
    equal(mirror.revision, 3, "newer complete")
    assert(Save.matches(s.board, latest, empty, empty))
    equal(Board.get(old, job.id).state, "open", "original unchanged")
end)

case("a complete older revision arriving late cannot replace the mirror", function()
    local s, job = fixture()
    local old, mirror = assert(Shared.parts(s))[1], Shared.mirror()
    apply(s, "A", job, "claim")
    local current = assert(Shared.receive(mirror, assert(Shared.parts(s))[1]))
    equal(Shared.receive(mirror, old), false, "late")
    equal(mirror.board, current, "no replacement")
    equal(mirror.revision, 2, "no regression")
end)

case("checksum damage preserves the last board and a later state repairs it", function()
    local s, job = fixture()
    local mirror = Shared.mirror()
    local original = assert(Shared.receive(mirror, Shared.parts(s)[1]))
    apply(s, "A", job, "claim")
    local broken = assert(Shared.parts(s))[1]
    local changedValue = false
    for i = 4, #broken, 3 do -- bound: 64 entries
        if broken[i]:find("#cargo", 1, true) then
            broken[i + 2], changedValue = "OATS", true
        end
    end
    assert(changedValue)
    refused("checksum", Shared.receive(mirror, broken))
    equal(mirror.board, original, "last good board")
    equal(mirror.revision, 1, "last good revision")
    equal(Board.get(original, job.id).cargo, "WHEAT", "unchanged")
    apply(s, "A", job, "start")
    local good = assert(Shared.receive(mirror, Shared.parts(s)[1]))
    equal(mirror.revision, 3, "recovered")
    assert(Save.matches(s.board, good, empty, empty))
end)

case("malformed parts and contradictory counts do not corrupt pending state", function()
    local s, mirror = fixture(8), Shared.mirror()
    local parts = assert(Shared.parts(s))
    equal(Shared.receive(mirror, parts[1]), false, "started")
    local invalid = {
        {}, { "1", "1", "2" }, { "1", "1", "2", "path", "int" },
        { "1", "1", "2", "path", "int", "-1" }, { "1", "1", "2", "path", "float", "1" },
        { "1", "1", "2", "path", "string", 1 }, { "1", "1", "2", "path", "int", "1", x = "2" },
        setmetatable(parts[2], { __index = error, __metatable = false }),
    }
    for _, part in ipairs(invalid) do -- bound: eight invalid shapes
        refused(bad, Shared.receive(mirror, part))
    end
    local headers = { { "1", "2", "3" }, { "2", "1", "118" }, { "2", "0", "2" }, { "2", "3", "2" },
        { "0", "1", "2" }, { "2", "1.5", "2" }, { "2", "1", "1.5" },
        { "2", "1", "0" }, { "1.5", "1", "2" }, { "9007199254740992", "1", "2" } }
    for _, header in ipairs(headers) do -- bound: ten headers
        header[4], header[5], header[6] = "x", "int", "1"
        refused(bad, Shared.receive(mirror, header))
    end
    local large = assert(Shared.parts(s))[1]
    large[196], large[197], large[198] = "x", "int", "1"
    refused(bad, Shared.receive(mirror, large))
    local board = assert(Shared.receive(mirror, Shared.parts(s)[2]))
    assert(Save.matches(s.board, board, empty, empty))
    local single = fixture()
    assert(Shared.touch(single))
    for _, path in ipairs({ "unknown", Save.ROOT .. "#jobCount" }) do -- bound: unknown and duplicate
        local part = Shared.parts(single)[1]
        part[#part + 1], part[#part + 2], part[#part + 3] = path, "int", "1"
        refused(bad, Shared.receive(mirror, part))
        equal(mirror.board, board, "good board preserved")
    end
    assert(Shared.receive(mirror, Shared.parts(single)[1]))
end)

case("delivered cargo travels without server receipts", function()
    local s, job = fixture()
    apply(s, "A", job, "claim")
    apply(s, "A", job, "start")
    local ledger = assert(Receipts.new("private-save"))
    for i, kind in ipairs({ "load", "unload" }) do -- bound: two measured transfers
        assert(Receipts.record(ledger, {
            id = job.id .. "/" .. i, job = job.id, epoch = 1, claimant = "A", cargo = job.cargo,
            kind = kind, place = i == 1 and job.source or job.destination, unit = "litres", carrier = "truck",
            tolerance = 0, carrierBefore = i == 1 and 0 or 100, carrierAfter = i == 1 and 100 or 0,
            placeBefore = i == 1 and 100 or 0, placeAfter = i == 1 and 0 or 100,
        }))
    end
    local totals = assert(Receipts.totals(ledger, job.id))
    equal(totals.delivered, 100, "real delivery")
    assert(Board.recordCustody(s.board, job.id, "A", 1, { loaded = 0, delivered = totals.delivered }))
    apply(s, "A", job, "finish")
    s.ledger = ledger -- Decoy server state. Even if present, only the empty ledger may be written.
    local mirror = Shared.mirror()
    for _, part in ipairs(assert(Shared.parts(s))) do -- bound: 117 parts
        for i = 4, #part, 3 do -- bound: 64 entries
            assert(not part[i]:find(".receipts.", 1, true), "receipt field")
            if part[i] == Save.ROOT .. "#receiptCount" then equal(part[i + 2], "0", "no receipts") end
            if part[i] == Save.ROOT .. "#receiptScope" then equal(part[i + 2], "bullshift", "no private scope") end
        end
        assert(Shared.receive(mirror, part))
    end
    assert(Save.matches(s.board, mirror.board, empty, empty))
    equal(#Receipts.list(ledger), 2, "server ledger retained")
end)

Spec.run()

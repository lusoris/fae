-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- DriveShell with a real board, cargo reader, road import and guidance. Only engine calls are fixtures.
for i = 1, 10 do -- bound: ten prerequisite modules in test_lua_drive_shell.py
    dofile(arg[i])
end
local Shell = dofile(arg[11])
local Board = BullShiftJobBoard
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal = Spec.case, Spec.expectEqual

local function translate(key)
    if key == "bullshift_drive_to_source" or key == "bullshift_drive_to_destination" then
        return key .. " %s %s %s"
    end
    return key == "bullshift_drive_direct" and "direct %d" or key
end

local function station(name, z)
    local item = { supportedFillTypes = { true }, z = z }
    function item:getName() return name end
    function item:getAITargetPositionAndDirection() return 10, self.z end
    return item
end

local function rig(w, width, height)
    width, height = width or 3, height or 4
    return {
        size = { width = width, height = height },
        getAIAgentSize = function()
            w.sizeReads = (w.sizeReads or 0) + 1
            return width, 12, 1, 2, height
        end,
        getUniqueId = function() return "tractor" end,
        getChildVehicles = function(self) return { self, self.trailer } end,
        getFillUnits = function() return { {} } end,
        getFillUnitFillType = function() return w.litres > 0 and 1 or 0 end,
        getFillUnitSupportsFillType = function(_, _, index) return index == 1 end,
        getFillUnitFillLevel = function()
            w.reads = w.reads + 1
            if w.failed then error("lost trailer") end
            return w.litres
        end,
        getFillUnitFreeCapacity = function() return 100 - w.litres end,
    }
end

local function roads(w)
    w.builds = w.builds + 1
    if w.broken then error("splines unavailable") end
    local adapter = {
        getSplineLength = function(id) return id == 3 and 0 or 200 end,
        getSplinePosition = function(id, t) return 10, 0, -200 * (id - 1 + t) end,
        getIsSplineClosed = function() return false end,
        getUserAttribute = function() return nil end,
    }
    return adapter, { 1, 2, 3 }, { width = 6, height = 10, step = 5 }
end

local function add(w, id, source)
    return assert(Board.add(w.board, { id = id, source = source or "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = 100 }))
end

local function fixture(options)
    local w = { board = Board.new(), builds = 0, scans = 0, reads = 0, logs = {}, litres = 0,
        position = { x = 10, z = -20, dirX = 0, dirZ = -1 }, farm = station("Farm", -200) }
    w.vehicle = rig(w)
    w.game = {
        unknownFillType = 0, fillTypeManager = { getFillTypeByIndex = function() return { name = "WHEAT" } end,
            getFillTypeIndexByName = function(_, name) return name == "WHEAT" and 1 or 0 end },
        storageSystem = {
            getLoadingStations = function()
                w.scans = w.scans + 1
                return { w.farm, station("Silo", -100) }
            end,
            getUnloadingStations = function() return { station("Mill", -400) } end,
        },
    }
    w.engine = {
        splines = function() return roads(w) end,
        place = function() return w.position end,
        vehicle = function() return w.vehicle end,
        cargo = function() return w.game end,
        log = function(line) w.logs[#w.logs + 1] = line end,
    }
    w.shell = Shell.new(w.engine, options)
    add(w, "a")
    w.epoch = assert(Board.claim(w.board, "a", "player"))
    return w
end

local function tick(w, seconds)
    Shell.tick(w.shell, w.board, "player", seconds or 0)
    return Shell.target(w.shell)
end

--- Give the guidance fixtures a recorded load so they can isolate timing and read failures.
local function priorLoad(w, amount)
    assert(BullShiftReceipts.record(Shell.ledger(w.shell), {
        id = "a/1", job = "a", epoch = w.epoch, claimant = "player", cargo = "WHEAT", unit = "l",
        carrier = "tractor", kind = "load", place = "Farm", tolerance = 1, carrierBefore = 0, carrierAfter = amount,
    }))
end

local function lines(w)
    local result = Shell.lines(w.shell, translate)
    assert(#result <= 3)
    return result
end

case("idle and foreign claims make no engine calls", function()
    local calls = 0
    local function count() calls = calls + 1 end
    local engine = { place = count, vehicle = count, cargo = count, splines = count, log = count }
    local shell, board = Shell.new(engine), Board.new()
    Shell.tick(shell, board, "player", 1)
    add({ board = board }, "b")
    Shell.tick(shell, board, "player", 1)
    assert(Board.claim(board, "b", "someone"))
    Shell.tick(shell, board, "player", 1)
    equal(calls, 0, "calls")
    equal(#Shell.lines(shell, translate), 0, "lines")
    equal(Shell.target(shell), nil, "target")
end)

local function unchanged(before, after)
    equal(#after, #before, "record count")
    for i, record in ipairs(before) do -- bound: two fixture jobs
        for key, value in pairs(record) do -- bound: thirteen record fields
            equal(after[i][key], value, key)
        end
        for key, value in pairs(after[i]) do -- bound: thirteen record fields
            equal(record[key], value, key)
        end
    end
end

case("a thousand ticks reuse roads and leave both board records untouched", function()
    local w = fixture()
    add(w, "b", "Silo")
    assert(Board.claim(w.board, "b", "player"))
    local records, retired = Board.toRecords(w.board)
    local first = tick(w)
    equal(first.x, 10, "east")
    equal(first.z, -200, "game z")
    equal(first.name, "Farm", "board order")
    for _ = 1, 1000 do -- bound: 1000 frames of 1/64 s
        equal(tick(w, 1 / 64), first, "stable target")
    end
    equal(w.builds, 2, "initial import plus one ten second fingerprint check")
    equal(w.scans, 2, "station scans")
    equal(w.reads, 32, "cargo samples")
    equal(w.logs[1], "BullShift: roads 2, nodes 3, edges 4, components 1, skipped 1, gaps 0", "road counts")
    equal(#w.logs, 2, "one phase line")
    equal(lines(w)[2], "bullshift_drive_straight", "road guidance")
    local after, ids = Board.toRecords(w.board)
    unchanged(records, after)
    equal(#ids, #retired, "retired ids")
    assert(Board.start(w.board, "a", "player", w.epoch))
    assert(Board.finish(w.board, "a", "player", w.epoch))
    equal(tick(w).name, "Silo", "second held job")
    equal(w.builds, 2, "same map")
end)

case("release and clear drop guidance but keep the map", function()
    local w = fixture()
    assert(tick(w))
    assert(Board.handBack(w.board, "a", "player", w.epoch))
    equal(tick(w, 1), nil, "released")
    equal(#lines(w), 0, "released lines")
    assert(Board.claim(w.board, "a", "player"))
    assert(tick(w))
    equal(w.builds, 2, "checked fingerprint after idle without rebuilding")
    equal(#w.logs, 3, "no second road import log")
    Shell.clear(w.shell)
    equal(Shell.target(w.shell), nil, "cleared")
    equal(#lines(w), 0, "cleared lines")
end)

case("an active claim stays selected until finished then the next is taken", function()
    local w = fixture()
    add(w, "b", "Silo")
    local epoch = assert(Board.claim(w.board, "b", "player"))
    assert(Board.start(w.board, "b", "player", epoch))
    assert(Board.cancel(w.board, "a", "player", w.epoch))
    equal(tick(w).name, "Silo", "active")
    assert(Board.claim(w.board, "a", "player"))
    equal(tick(w).name, "Silo", "still held")
    assert(Board.finish(w.board, "b", "player", epoch))
    equal(tick(w).name, "Farm", "next claim")
    equal(w.scans, 2, "new claim reads stations")
    w.board = Board.new()
    equal(tick(w), nil, "job gone")
end)

case("half second samples move the target and walking preserves cargo", function()
    local w = fixture()
    priorLoad(w, 80)
    local first = tick(w)
    w.litres = 80
    equal(tick(w, 0.499), first, "too early")
    local mill = tick(w, 0.001)
    equal(mill.name, "Mill", "delivery")
    equal(mill.z, -400, "destination")
    w.vehicle = nil
    equal(tick(w, 1), mill, "on foot")
    equal(lines(w)[1], "bullshift_drive_to_destination Mill 380 m 80", "cargo retained")
    equal(w.reads, 2, "no read on foot")
    assert(Board.cancel(w.board, "a", "player", w.epoch))
    assert(Board.claim(w.board, "a", "player"))
    equal(tick(w).name, "Farm", "new epoch clears carried")
end)

case("failed cargo reads keep the last load and warn once", function()
    local w = fixture()
    priorLoad(w, 60)
    w.litres = 60
    equal(tick(w).name, "Mill", "loaded")
    w.failed = true
    for _ = 1, 3 do -- bound: three failed reads
        equal(tick(w, 0.5).name, "Mill", "still loaded")
    end
    equal(#w.logs, 3, "road, phase and one warning")
    assert(w.logs[3]:find("cargo read failed", 1, true))
    w.failed, w.litres = false, 0
    equal(tick(w, 0.5).name, "Farm", "recovered")
end)

case("delivered follows custody without waiting for another sample", function()
    local w = fixture()
    tick(w)
    assert(Board.recordCustody(w.board, "a", "player", w.epoch, { loaded = 0, delivered = 100 }))
    tick(w, 0.1)
    equal(lines(w)[1], "bullshift_drive_done", "done")
    equal(#lines(w), 1, "completion only")
end)

case("a failed road read gives a direct bearing and no repeat import", function()
    local w = fixture()
    w.broken = true
    equal(tick(w).name, "Farm", "station")
    equal(lines(w)[2], "direct 0", "north")
    tick(w, 10)
    equal(w.builds, 2, "retried at ten seconds")
    equal(#w.logs, 2, "one failure and one phase")
    assert(w.logs[1]:find("splines unavailable", 1, true))
end)

case("unknown station retries every five seconds with ten second scans", function()
    local w = fixture()
    local farm = w.farm
    w.farm = station("Other", -200)
    local attempts, place = 0, BullShiftJobDrive.place
    BullShiftJobDrive.place = function(list, name, cargo)
        if name == "Farm" then attempts = attempts + 1 end
        return place(list, name, cargo)
    end
    local ok, problem = pcall(function()
        equal(tick(w), nil, "unknown")
        equal(lines(w)[1], "Farm: bullshift_drive_no_place", "reason")
        equal(#lines(w), 1, "only reason")
        w.farm = farm
        tick(w, 4.99)
        equal(attempts, 1, "no early retry")
        equal(tick(w, 0.01), nil, "cached stations")
        equal(attempts, 2, "retry")
        equal(w.scans, 1, "no early scan")
        equal(tick(w, 5).name, "Farm", "fresh station")
        equal(w.scans, 2, "scans")
    end)
    BullShiftJobDrive.place = place
    assert(ok, problem)
end)

case("station refresh moves the same named place and rejects wrong cargo", function()
    local w = fixture()
    local first = tick(w)
    w.farm.z = -150
    equal(tick(w, 9.99), first, "before refresh")
    equal(tick(w, 0.01).z, -150, "updated position")
    w.farm.supportedFillTypes = {}
    equal(tick(w, 10), nil, "lost cargo support")
    equal(lines(w)[1], "Farm: bullshift_drive_wrong_cargo", "reason")
end)

case("frame rounding never postpones a due station retry", function()
    local w = fixture()
    local farm = w.farm
    w.farm = station("Other", -200)
    equal(tick(w), nil, "unknown")
    w.farm = farm
    for _ = 1, 99 do -- bound: 99 frames of one tenth of a second
        equal(tick(w, 0.1), nil, "still waiting")
    end
    equal(tick(w, 0.1).name, "Farm", "ten seconds")
end)

case("missing raising and nil engine callbacks never escape", function()
    local function fail() error("unavailable") end
    for _, fn in ipairs({ false, fail, function() return nil end }) do -- bound: three failure forms
        local w = fixture()
        w.engine.log, w.engine.splines, w.engine.vehicle = fn or nil, fn or nil, fn or nil
        w.engine.place = fn or nil
        equal(tick(w), nil, "no position")
        equal(lines(w)[1], "bullshift_drive_no_position", "position reason")
        w.engine.place = function() return w.position end
        equal(tick(w, 5).name, "Farm", "position restored")
        w.engine.cargo = fn or nil
        equal(tick(w, 5), nil, "no stations")
        equal(lines(w)[1], "Farm: bullshift_drive_no_place", "station reason")
    end
end)

case("vehicle dimensions select a passable route", function()
    local w = fixture({ vehicle = { width = 7, height = 4 } })
    tick(w)
    equal(lines(w)[3], "bullshift_drive_no_route", "too wide")
end)

local function stocked(item, amount)
    item.stock = amount
    item.owningPlaceable = { getUniqueId = function() return item:getName() .. "-id" end }
    item.sourceStorages = { { getFillLevel = function(_, index)
        assert(index == 1)
        return item.stock
    end } }
    return item
end

case("plan needs a current claim two station ids and a cargo reading", function()
    local w = fixture()
    local mill = station("Mill", -400)
    w.game.storageSystem.getUnloadingStations = function() return { mill } end
    equal(Shell.plan(w.shell), nil, "idle")
    tick(w)
    equal(Shell.plan(w.shell), nil, "names alone")
    stocked(w.farm, 325)
    tick(w, 10)
    equal(Shell.plan(w.shell), nil, "missing destination id")
    stocked(mill, 13)
    Shell.clear(w.shell)
    w.failed = true
    tick(w)
    equal(Shell.plan(w.shell), nil, "no reading")
    w.failed, w.litres = false, 40
    tick(w, 0.5)
    local plan = assert(Shell.plan(w.shell))
    equal(plan.job, "a", "job")
    equal(plan.claimant, "player", "holder")
    equal(plan.epoch, w.epoch, "epoch")
    equal(plan.source, "Farm-id", "source")
    equal(plan.destination, "Mill-id", "destination")
    equal(plan.cargo, "WHEAT", "cargo")
    equal(plan.capacity, 100, "raw litres plus free")
    plan.source, plan.capacity = "other", 0
    local fresh = assert(Shell.plan(w.shell))
    equal(fresh.source, "Farm-id", "private station")
    equal(fresh.capacity, 100, "fresh capacity")
    equal(w.reads, 4, "no extra sampling")
    assert(Board.handBack(w.board, "a", "player", w.epoch))
    assert(Board.claim(w.board, "a", "player"))
    equal(Shell.plan(w.shell), nil, "new epoch needs its own reading")
end)

case("an empty trailer of unknown type plans its free capacity", function()
    local w = fixture()
    local mill = stocked(station("Mill", -400), 13)
    stocked(w.farm, 325)
    w.game.storageSystem.getUnloadingStations = function() return { mill } end
    tick(w)
    equal(assert(Shell.plan(w.shell)).capacity, 100, "empty trailer space")
end)

local function frames(w, count)
    for _ = 1, count do -- bound: at most 120 fixture frames
        tick(w, 1 / 60)
    end
end

local function logCount(w, line)
    local count = 0
    for _, text in ipairs(w.logs) do -- bound: fixture frames and their log events
        if text == line then count = count + 1 end
    end
    return count
end

case("sixty frame ticks finish one job against live station stock", function()
    local ledger = assert(BullShiftReceipts.new("test"))
    local w = fixture({ ledger = ledger })
    equal(Shell.ledger(w.shell), ledger, "supplied ledger")
    local mill = stocked(station("Mill", -400), 13)
    stocked(w.farm, 325)
    w.game.storageSystem.getUnloadingStations = function() return { mill } end
    w.game.fillTypeManager.getFillTypeIndexByName = function(_, name) assert(name == "WHEAT") return 1 end
    w.position.z = -140
    equal(tick(w).name, "Farm", "60 m boundary")
    w.litres, w.farm.stock = 100, 225
    frames(w, 30)
    frames(w, 119)
    equal(Board.get(w.board, "a").state, "claimed", "before settle")
    frames(w, 1)
    equal(Board.get(w.board, "a").state, "active", "load started job")
    equal(Shell.target(w.shell).name, "Mill", "next leg")
    w.position.z = -300
    frames(w, 30)
    w.position.z = -400
    frames(w, 30)
    w.litres, mill.stock = 0, 113
    frames(w, 30)
    frames(w, 120)
    equal(Board.get(w.board, "a").state, "finished", "finished this tick")
    equal(Shell.target(w.shell), nil, "marker gone")
    equal(#lines(w), 0, "guidance gone")
    local rows = assert(BullShiftReceipts.list(ledger))
    equal(#rows, 2, "receipts")
    equal(rows[1].placeBefore, 325, "source before")
    equal(rows[1].placeAfter, w.farm.stock, "source after")
    equal(rows[2].placeBefore, 13, "destination before")
    equal(rows[2].placeAfter, mill.stock, "destination after")
    equal(Board.custody(w.board, "a").delivered, mill.stock - 13, "delivery")
    frames(w, 30)
    equal(logCount(w, "BullShift: receipt a/1 load 100 l at Farm, verified"), 1, "load log")
    equal(logCount(w, "BullShift: receipt a/2 unload 100 l at Mill, verified"), 1, "unload log")
    equal(logCount(w, "BullShift: job a delivered, 100 l"), 1, "finish log")
end)

case("preclaim cargo stays at source and a failed sample never closes a load", function()
    local w = fixture()
    w.litres = 40
    equal(tick(w).name, "Farm", "unrelated cargo")
    w.position.z = -200
    tick(w, 0.5)
    w.litres = 90
    tick(w, 0.5)
    w.failed = true
    tick(w, 3)
    equal(#BullShiftReceipts.list(Shell.ledger(w.shell)), 0, "no synthetic observation")
    Shell.flush(w.shell, w.board)
    equal(Board.custody(w.board, "a").loaded, 50, "flush only the change")
    w.failed, w.litres = false, 100
    tick(w, 0.5)
    Shell.flush(w.shell, w.board)
    equal(Board.custody(w.board, "a").loaded, 60, "continues after save")
    tick(w, 0.5)
    equal(Shell.target(w.shell).name, "Mill", "free capacity exhausted")
end)

case("save flush updates guidance before another cargo sample", function()
    local w = fixture()
    w.position.z = -200
    tick(w)
    w.litres = 100
    tick(w, 0.5)
    Shell.flush(w.shell, w.board)
    w.vehicle = nil
    equal(tick(w, 1 / 60).name, "Mill", "saved load")
    equal(w.reads, 3, "one fresh sample at the flush, none after")
end)

--- Open a load at the Farm with 40 l and leave the trailer filling to 70 l before the next sample.
local function flowing(w)
    w.position.z = -200
    tick(w)
    w.litres = 40
    tick(w, 0.5)
    w.litres = 70
end

--- A failed handover sample cannot reuse coverage from an earlier flush.
case("flush reports coverage only for a fresh reading", function()
    local w = fixture()
    flowing(w)
    local aboard, covered = Shell.flush(w.shell, w.board)
    equal(aboard, 70, "fresh load")
    equal(covered, true, "fresh share covers the load")
    w.failed = true
    aboard, covered = Shell.flush(w.shell, w.board)
    equal(aboard, nil, "no fresh amount")
    equal(covered, false, "no stale coverage")
end)

case("save during a flowing load closes at the fresh litres", function()
    local w = fixture()
    flowing(w)
    Shell.flush(w.shell, w.board)
    local rows = BullShiftReceipts.list(Shell.ledger(w.shell))
    equal(#rows, 1, "closed")
    equal(rows[1].carrierAfter, 70, "fresh reading")
    equal(Board.custody(w.board, "a").loaded, 70, "custody")
end)

--- Use the fresh closing sample in both directions, including a delivery with no spare cargo.
case("a flowing load and unload span direct handovers", function()
    local w = fixture()
    flowing(w)
    equal(Shell.flush(w.shell, w.board), 70, "player load")
    local helper = "helper:native"
    local epoch = assert(Board.handOff(w.board, "a", "player", w.epoch, helper))
    w.litres = 75
    Shell.tick(w.shell, w.board, helper, 0.1)
    w.litres = 100
    equal(Shell.flush(w.shell, w.board), 100, "helper continues at 70 litres")
    w.position.z = -400
    Shell.tick(w.shell, w.board, helper, 0.5)
    w.litres = 60
    equal(Shell.flush(w.shell, w.board), 60, "helper unload")
    w.epoch = assert(Board.handOff(w.board, "a", helper, epoch, "player"))
    w.litres = 55
    tick(w, 0.1)
    w.litres = 0
    Shell.flush(w.shell, w.board)
    local rows = BullShiftReceipts.list(Shell.ledger(w.shell))
    equal(#rows, 4, "two loads and two unloads")
    equal(rows[2].carrierBefore, rows[1].carrierAfter, "load boundary")
    equal(rows[4].carrierBefore, rows[3].carrierAfter, "unload boundary")
    equal(rows[4].claimant, "player", "new claimant")
    equal(Board.get(w.board, "a").state, "finished", "full delivery")
end)

--- The first frame belongs to the interval even if the first successful sample comes later.
case("handover measures the entire gap through a failed first sample", function()
    local w = fixture()
    flowing(w)
    Shell.flush(w.shell, w.board)
    local helper = "helper:native"
    assert(Board.handOff(w.board, "a", "player", w.epoch, helper))
    w.failed = true
    Shell.tick(w.shell, w.board, helper, 1.1)
    w.failed, w.litres = false, 80
    Shell.tick(w.shell, w.board, helper, 0.5)
    w.litres = 90
    Shell.flush(w.shell, w.board)
    equal(BullShiftReceipts.list(Shell.ledger(w.shell))[2].quantity, 10, "skip the gap at the same station")
end)

--- Neither an open tick nor a missing fresh closing sample can bridge two claims.
case("only a fresh uninterrupted handover carries a sample", function()
    for _, stop in ipairs({ "open", "clear", "failed", "missing", "unflushed" }) do -- bound: five interruptions
        local w = fixture()
        flowing(w)
        local helper = "helper:native"
        local vehicle = w.vehicle
        if stop == "failed" then w.failed = true end
        if stop == "missing" then w.vehicle = nil end
        if stop ~= "unflushed" then Shell.flush(w.shell, w.board) end
        w.vehicle, w.failed = vehicle, false
        if stop == "clear" then Shell.clear(w.shell) end
        if stop == "open" then
            assert(Board.handBack(w.board, "a", "player", w.epoch))
            tick(w, 0.1)
            assert(Board.claim(w.board, "a", helper))
        else
            assert(Board.handOff(w.board, "a", "player", w.epoch, helper))
        end
        w.litres = 80
        Shell.tick(w.shell, w.board, helper, 0.1)
        w.litres = 90
        Shell.flush(w.shell, w.board)
        local rows = BullShiftReceipts.list(Shell.ledger(w.shell))
        equal(rows[#rows].carrierBefore, 80, stop)
        equal(rows[#rows].quantity, 10, stop)
    end
end)

case("read fails at save: old reading, no raise", function()
    local w = fixture()
    flowing(w)
    w.failed = true
    Shell.flush(w.shell, w.board)
    equal(BullShiftReceipts.list(Shell.ledger(w.shell))[1].carrierAfter, 40, "last reading")
    equal(Board.custody(w.board, "a").loaded, 40, "custody")
end)

case("reload then unload is counted", function()
    local w = fixture()
    flowing(w)
    Shell.flush(w.shell, w.board)
    local records = assert(BullShiftReceipts.toRecords(Shell.ledger(w.shell)))
    w.shell = Shell.new(w.engine, { ledger = assert(BullShiftReceipts.fromRecords(records, "bullshift")) })
    w.position.z = -400
    tick(w)
    w.litres = 0
    tick(w, 0.5)
    tick(w, 2)
    local rows = BullShiftReceipts.list(Shell.ledger(w.shell))
    equal(#rows, 2, "unload counted")
    equal(rows[2].kind, "unload", "kind")
    equal(Board.custody(w.board, "a").delivered, 70, "delivered")
end)

case("a ground notice follows all three guidance lines", function()
    local w = fixture({ vehicle = { width = 7, height = 4 } })
    w.litres, w.position.z, w.game.groundDischarge = 50, -140, 7
    w.vehicle.getDischargeState = function() return 7 end
    tick(w)
    w.litres = 10
    tick(w, 0.5)
    Shell.flush(w.shell, w.board)
    local result = Shell.lines(w.shell, translate)
    equal(#result, 4, "four lines")
    equal(result[3], "bullshift_drive_no_route", "route reason")
    equal(result[4], "bullshift_haul_ground", "last line")
    Shell.clear(w.shell)
    tick(w)
    equal(#lines(w), 3, "new trip")
    equal(#BullShiftReceipts.list(Shell.ledger(w.shell)), 0, "no receipt")
end)

case("outside reach never counts and flush retires a delivered job", function()
    local w = fixture()
    w.position.z = -139.9
    tick(w)
    w.litres = 100
    tick(w, 0.5)
    Shell.flush(w.shell, w.board)
    equal(#BullShiftReceipts.list(Shell.ledger(w.shell)), 0, "beyond reach")
    w.litres, w.position.z = 0, -100
    tick(w, 0.5)
    w.position.z = -200
    tick(w, 0.5)
    w.litres = 100
    tick(w, 0.5)
    w.position.z = -400
    tick(w, 0.5)
    w.litres = 0
    tick(w, 0.5)
    Shell.flush(w.shell, w.board)
    Shell.flush(w.shell, w.board)
    equal(Shell.target(w.shell), nil, "retired")
    equal(logCount(w, "BullShift: job a delivered, 100 l"), 1, "once")
end)

--- Replace the fixture's claimed job (Farm to Mill, 100 l of WHEAT) by one with `fields` changed.
local function replaceJob(w, fields)
    local spec = { id = "a", source = "Farm", destination = "Mill", cargo = "WHEAT", quantity = 100 }
    for key, value in pairs(fields) do -- bound: five job fields
        spec[key] = value
    end
    w.board = Board.new()
    assert(Board.add(w.board, spec))
    w.epoch = assert(Board.claim(w.board, "a", "player"))
end

--- Let the fill type manager list WHEAT with the title the game shows, Wheat.
local function listWheat(w)
    w.game.fillTypeManager.getFillTypes = function() return { { name = "WHEAT", title = "Wheat" } } end
end

case("a job typed Wheat runs from claim to delivered on the engine name", function()
    local w = fixture()
    listWheat(w)
    replaceJob(w, { cargo = "Wheat" })
    local mill = stocked(station("Mill", -400), 13)
    stocked(w.farm, 325)
    w.game.storageSystem.getUnloadingStations = function() return { mill } end
    w.position.z = -140
    equal(tick(w).name, "Farm", "source matched")
    w.litres, w.farm.stock = 100, 225
    tick(w, 0.5)
    equal(assert(Shell.plan(w.shell)).cargo, "WHEAT", "plan cargo")
    frames(w, 150)
    equal(Board.get(w.board, "a").state, "active", "load counted")
    w.position.z = -300
    frames(w, 30)
    w.position.z = -400
    frames(w, 30)
    w.litres, mill.stock = 0, 113
    frames(w, 150)
    equal(Board.get(w.board, "a").state, "finished", "delivered")
    local rows = assert(BullShiftReceipts.list(Shell.ledger(w.shell)))
    equal(#rows, 2, "receipts")
    equal(rows[1].cargo, "WHEAT", "load receipt cargo")
    equal(rows[2].cargo, "WHEAT", "unload receipt cargo")
    equal(Board.get(w.board, "a").cargo, "Wheat", "board keeps the typed text")
end)

case("reload of a half done job counts an older receipt with the typed or engine name", function()
    for _, old in ipairs({ "Wheat", "WHEAT" }) do -- bound: typed and engine name
        local w = fixture()
        listWheat(w)
        replaceJob(w, { cargo = "Wheat" })
        local ledger = assert(BullShiftReceipts.new("bullshift"))
        assert(BullShiftReceipts.record(ledger, {
            id = "a/1", job = "a", epoch = w.epoch, claimant = "player", cargo = old, unit = "l", carrier = "tractor",
            kind = "load", place = "Farm", tolerance = 1, carrierBefore = 0, carrierAfter = 100,
        }))
        assert(Board.recordCustody(w.board, "a", "player", w.epoch,
            { loaded = 100, delivered = 0, carrier = "tractor" }))
        assert(Board.start(w.board, "a", "player", w.epoch))
        local records = assert(BullShiftReceipts.toRecords(ledger))
        w.shell = Shell.new(w.engine, { ledger = assert(BullShiftReceipts.fromRecords(records, "bullshift")) })
        w.litres, w.position.z = 100, -400
        equal(tick(w).name, "Mill", old .. ": older load counts")
        w.litres = 0
        tick(w, 0.5)
        tick(w, 2)
        local rows = BullShiftReceipts.list(Shell.ledger(w.shell))
        equal(#rows, 2, old .. ": unload counted")
        equal(rows[2].cargo, old, old .. ": one cargo name per job")
        equal(Board.get(w.board, "a").state, "finished", old .. ": delivered")
    end
end)

case("a refusal names the typed source station", function()
    local w = fixture()
    w.farm = station("Other", -200)
    equal(tick(w), nil, "unknown source")
    equal(lines(w)[1], "Farm: bullshift_drive_no_place", "source named")
    equal(#lines(w), 1, "only the reason")
end)

case("a refusal names the typed destination station", function()
    local w = fixture()
    local mill = station("Mill", -400)
    mill.supportedFillTypes = {}
    w.game.storageSystem.getUnloadingStations = function() return { mill } end
    equal(tick(w), nil, "wrong cargo")
    equal(lines(w)[1], "Mill: bullshift_drive_wrong_cargo", "destination named")
    w.game.storageSystem.getUnloadingStations = function() return { station("Mill", -400), station("Mill", -300) } end
    equal(tick(w, 10), nil, "two stations")
    equal(lines(w)[1], "Mill: bullshift_drive_place_twice", "destination named twice")
end)

case("a refusal for both stations names the source first", function()
    local w = fixture()
    w.farm = station("Other", -200)
    w.game.storageSystem.getUnloadingStations = function() return { station("Other", -400) } end
    equal(tick(w), nil, "both unknown")
    equal(lines(w)[1], "Farm: bullshift_drive_no_place", "source first")
end)

case("a long typed station name stays whole as on the board", function()
    local w = fixture()
    local long = string.rep("Long farm name ", 7) .. "end"
    replaceJob(w, { source = long })
    equal(tick(w), nil, "unknown")
    equal(lines(w)[1], long .. ": bullshift_drive_no_place", "whole name")
end)

--- Build an editable spline engine fixture over `{ [id] = { from, to, closed, width, height } }`.
local function editableFixture(initial)
    local w = fixture()
    w.catalog, w.order = initial, {}
    for id in pairs(initial) do -- bound: fixture spline catalog
        w.order[#w.order + 1] = id
    end
    table.sort(w.order)
    w.engine.splines = function()
        w.builds = w.builds + 1
        if w.broken then error(w.broken) end
        local adapter = {
            getSplineLength = function(id)
                local s = w.catalog[id]
                if not s then return 0 end
                if s.length then return s.length end
                local dx, dz = s.to.x - s.from.x, s.to.z - s.from.z
                return math.sqrt(dx * dx + dz * dz)
            end,
            getSplinePosition = function(id, t)
                if w.badGetter then error(w.badGetter) end
                local s = w.catalog[id]
                if s.at then return s.at(t) end
                return s.from.x + (s.to.x - s.from.x) * t, 0, s.from.z + (s.to.z - s.from.z) * t
            end,
            getIsSplineClosed = function(id) return w.catalog[id] and w.catalog[id].closed == true or false end,
            getUserAttribute = function(id, name)
                local s = w.catalog[id]
                return s and s[name] or nil
            end,
        }
        return adapter, w.customSplines or w.order, { width = 6, height = 10, step = 5 }
    end
    return w
end

local function fork(width)
    local w = editableFixture({
        { from = { x = 10, z = 0 }, to = { x = 10, z = -100 } },
        { from = { x = 10, z = -100 }, to = { x = 10, z = -300 }, maxWidth = 4, maxHeight = 4 },
        { from = { x = 10, z = -300 }, to = { x = 10, z = -400 } },
        { from = { x = 10, z = -100 }, to = { x = 90, z = -100 } },
        { from = { x = 90, z = -100 }, to = { x = 90, z = -300 } },
        { from = { x = 90, z = -300 }, to = { x = 10, z = -300 } },
    })
    priorLoad(w, 60)
    w.litres, w.vehicle = 60, rig(w, width, 3.9)
    return w
end

case("live clearance takes the wider detour only above the road limit", function()
    local exact, wide = fork(4), fork(4.01)
    tick(exact)
    tick(wide)
    equal(exact.shell.trip.report.metres, 380, "exact width fits")
    equal(wide.shell.trip.report.metres, 540, "one centimetre wider takes detour")
    equal(wide.shell.trip.drive.guidance.route.height, 3.9, "height from fifth return")
    local tall = fork(3)
    tall.vehicle = rig(tall, 3, 4.01)
    tick(tall)
    equal(tall.shell.trip.report.metres, 540, "low bridge avoided")
    local scaled = assert(BullShiftGameCargo.vehicleSize(wide.vehicle, 2))
    equal(scaled.width, 8.02, "width in map metres")
    equal(scaled.height, 7.8, "height in map metres")
end)

case("a trailer changes the plan once and the road edit uses its size", function()
    local w, calls, original = fork(4), 0, BullShiftGuidance.start
    assert(Board.recordCustody(w.board, "a", "player", w.epoch, { loaded = 0, delivered = 20 }))
    tick(w)
    local drive = w.shell.trip.drive
    BullShiftGuidance.start = function(...)
        calls = calls + 1
        return original(...)
    end
    local ok, err = pcall(function()
        w.vehicle.trailer = { size = { width = 4.049, height = 3 }, getUniqueId = function() return "trailer" end }
        tick(w, 0.5)
        equal(calls, 0, "below threshold")
        w.vehicle.trailer.size.width = 4.05
        tick(w, 0.499)
        equal(calls, 0, "before sample")
        tick(w, 0.001)
        equal(calls, 2, "trailer replans both endpoints")
        equal(w.shell.trip.report.metres, 540, "trailer detour")
        equal(w.shell.trip.drive, drive, "same drive")
        equal(drive.phase, "to_destination", "phase kept")
        equal(drive.job.id, "a", "job kept")
        equal(drive.seen.carried, 60, "carried kept")
        equal(drive.seen.delivered, 20, "delivered kept")
        tick(w, 0.5)
        equal(calls, 2, "unchanged size")
        Shell.flush(w.shell, w.board)
        equal(w.sizeReads, 4, "only scheduled samples")
        w.order = { 1, 2, 3 }
        tick(w, 8.5)
        equal(lines(w)[3], "bullshift_drive_no_route", "edited road still too narrow")
        equal(drive.leg.replans, 1, "failed search after the road edit does not count")
        w.vehicle.trailer = nil
        tick(w, 0.5)
        equal(drive.vehicle.width, 4, "tractor width restored")
        equal(w.shell.trip.report.metres, 380, "shortcut restored")
        equal(drive.leg.replans, 2, "one replan each for attaching and detaching")
        tick(w, 0.5)
        equal(drive.leg.replans, 2, "no repeat after detaching")
    end)
    BullShiftGuidance.start = original
    assert(ok, err)
end)

local fallbackLine = "BullShift: vehicle size unavailable, using 3 m wide and 4 m high"

case("a failed reading keeps the last size and route until the vehicle changes", function()
    local w = fork(5)
    tick(w)
    local drive = w.shell.trip.drive
    local route = drive.guidance.route
    w.vehicle.getAIAgentSize = function() error("failed read") end
    tick(w, 0.5)
    tick(w, 0.5)
    equal(drive.vehicle.width, 5, "last width retained")
    equal(drive.vehicle.height, 3.9, "last height retained")
    equal(drive.guidance.route, route, "same route")
    equal(drive.leg.replans, 0, "no replan")
    equal(logCount(w, "BullShift: vehicle size unavailable, keeping the last size"), 1, "one warning")
    equal(logCount(w, fallbackLine), 0, "no fallback")
    Shell.clear(w.shell)
    tick(w)
    drive = w.shell.trip.drive
    equal(drive.vehicle.width, 3, "new trip fallback width")
    equal(drive.vehicle.height, 4, "new trip fallback height")
    equal(logCount(w, fallbackLine), 0, "same vehicle already warned")
    w.vehicle.getAIAgentSize = nil
    tick(w, 0.5)
    equal(drive.vehicle.width, 5, "chain alone restores the size")
    w.vehicle = rig(w, 5, 6)
    w.vehicle.size.height = 0 / 0
    tick(w, 0.5)
    equal(drive.vehicle.width, 3, "new vehicle fallback width")
    equal(drive.vehicle.height, 4, "new vehicle fallback height")
    equal(logCount(w, fallbackLine), 1, "new vehicle warning")
end)

case("invalid agent sizes fall back once per vehicle", function()
    local w = fixture()
    local readers = {
        false, function() error("no agent") end, function() return nil, nil, nil, nil, nil end,
        function() return 0 / 0, 1, 2, 3, 4 end, function() return 3, 1, 2, 3, 0 end,
        function() return -1, 1, 2, 3, 4 end, function() return 3, 1, 2, 3, math.huge end,
    }
    for i, reader in ipairs(readers) do -- bound: seven invalid agent readings
        w.vehicle = rig(w)
        w.vehicle.size = nil
        w.vehicle.getAIAgentSize = reader or nil
        tick(w, 0.5)
        tick(w, 0.5)
        equal(logCount(w, fallbackLine), i, "one warning per vehicle")
        equal(w.shell.trip.drive.vehicle.width, 3, "fallback width")
        equal(w.shell.trip.drive.vehicle.height, 4, "fallback height")
    end
end)

case("a gap preserves clearance and no route logs once per size and trip", function()
    local w = fixture()
    local vehicle = rig(w, 6.36, 3.9)
    w.vehicle = vehicle
    tick(w)
    local line = "BullShift: no road route found (vehicle 6.4 m wide and 3.9 m high)"
    equal(lines(w)[3], "bullshift_drive_no_route", "too wide")
    equal(lines(w)[2], "direct 0", "bearing retained")
    equal(w.shell.trip.report.metres, 180, "distance retained")
    w.vehicle = nil
    tick(w, 0.5)
    w.vehicle = vehicle
    local read, size = vehicle.getAIAgentSize, vehicle.size
    vehicle.size = nil
    vehicle.getAIAgentSize = function() return nil, nil, nil, nil, nil end
    tick(w, 5)
    equal(logCount(w, fallbackLine), 0, "gap after valid read")
    equal(lines(w)[3], "bullshift_drive_no_route", "last size retained")
    vehicle.getAIAgentSize, vehicle.size, size.width = read, size, 6.6
    tick(w, 0.5)
    equal(logCount(w, "BullShift: no road route found (vehicle 6.6 m wide and 3.9 m high)"), 1, "new size")
    size.width = 6.36
    tick(w, 0.5)
    equal(logCount(w, line), 1, "same size suppressed")
    size.width = 6.44
    tick(w, 0.5)
    equal(logCount(w, line), 2, "distinct sizes can round to the same text")
    Shell.clear(w.shell)
    tick(w)
    equal(logCount(w, line), 3, "new trip")
    w.vehicle = rig(w)
    w.vehicle.size = nil
    w.vehicle.getAIAgentSize = nil
    tick(w, 0.5)
    equal(lines(w)[2], "bullshift_drive_straight", "new vehicle uses fallback")
end)

case("the helper claimant logs one arrival with both distances", function()
    local w = fixture()
    local helper = "helper:native"
    assert(Board.handOff(w.board, "a", "player", w.epoch, helper))
    for _, z in ipairs({ -20, -70, -120, -160, -170 }) do -- bound: five helper observations
        w.position.z = z
        Shell.tick(w.shell, w.board, helper, 0.5)
    end
    equal(logCount(w, "BullShift: leg to Farm: planned 180 m, driven 140 m"), 1, "helper arrival")
end)

case("no spline reads run while idle or before ten seconds and resuming checks before planning", function()
    local w = editableFixture({
        [1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } },
        [2] = { from = { x = 10, z = -200 }, to = { x = 10, z = -400 } },
    })
    local graphBuilds, realBuild = 0, BullShiftRoadImport.build
    BullShiftRoadImport.build = function(...)
        graphBuilds = graphBuilds + 1
        return realBuild(...)
    end
    local ok, err = pcall(function()
        tick(w)
        equal(w.builds, 1, "initial read")
        equal(graphBuilds, 1, "initial build")
        tick(w, 9.99)
        equal(w.builds, 1, "no check before 10 s")
        w.customSplines = { 2, 1 }
        tick(w, 0.01)
        equal(w.builds, 2, "checked at 10 s")
        equal(graphBuilds, 1, "reordered list does not rebuild")
        w.customSplines = { [1] = true, [2] = true }
        tick(w, 10)
        equal(graphBuilds, 1, "set order does not rebuild")
        assert(Board.handBack(w.board, "a", "player", w.epoch))
        tick(w, 30)
        equal(w.builds, 3, "no spline reads while idle")
        w.catalog, w.customSplines = {}, {}
        w.epoch = assert(Board.claim(w.board, "a", "player"))
        tick(w)
        equal(graphBuilds, 2, "idle resume checked before planning")
        equal(lines(w)[2], "direct 0", "planned against updated empty roads")
    end)
    BullShiftRoadImport.build = realBuild
    assert(ok, err)
end)

case("road removal on the route replans on the check tick while off-route edits stay steady", function()
    local w = editableFixture({
        [1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } },
        [2] = { from = { x = 10, z = -20 }, to = { x = 90, z = -20 } },
        [3] = { from = { x = 90, z = -20 }, to = { x = 90, z = -200 } },
        [4] = { from = { x = 90, z = -200 }, to = { x = 10, z = -200 } },
        [5] = { from = { x = 10, z = -200 }, to = { x = 90, z = -300 } },
        [6] = { from = { x = 90, z = -300 }, to = { x = 10, z = -400 } },
    })
    local weak = setmetatable({}, { __mode = "v" })
    tick(w)
    weak.first = w.shell.world.graph
    local beforeLine = lines(w)[1]
    local beforeRoute = w.shell.trip.drive.guidance.route
    -- Off-route edit 1 + edit 2 in one leg: direct Farm->Mill road added; current leg stays steady.
    w.catalog[7], w.order = { from = { x = 10, z = -200 }, to = { x = 50, z = -300 } }, { 1, 2, 3, 4, 5, 6, 7 }
    tick(w, 10)
    equal(lines(w)[1], beforeLine, "same distance after off-route edit")
    equal(w.shell.trip.drive.guidance.route, beforeRoute, "same route kept")
    w.catalog[8] = { from = { x = 10, z = -200 }, to = { x = 10, z = -400 } }
    w.order = { 1, 2, 3, 4, 5, 6, 8 }
    tick(w, 10)
    equal(lines(w)[1], beforeLine, "steady across second off-route edit")
    -- Switch leg with a counted load: newest network (straight Farm->Mill) is used and first graph releases.
    w.position.z = -210
    tick(w, 0.5)
    w.litres, w.farm.stock = 100, 225
    for _ = 1, 5 do tick(w, 0.5) end -- bound: one change and two seconds to settle
    equal(lines(w)[2], "bullshift_drive_straight", "next leg uses newest straight shortcut")
    beforeRoute = nil
    collectgarbage("collect")
    collectgarbage("collect")
    equal(weak.first, nil, "previous network collected once drive moved on")

    -- Removing the active Farm->Mill shortcut replans over 5->6 on the same check tick and names the edge.
    local activeGraph = w.shell.world.graph
    local activeRoute = w.shell.trip.drive.guidance.route
    w.catalog[8], w.order = nil, { 1, 2, 3, 4, 5, 6 }
    tick(w, 10)
    local ok, reason = BullShiftRoadGraph.checkRoute(activeGraph, activeRoute)
    equal(ok, nil, "old route invalidated")
    assert(reason:find(activeRoute.edges[1], 1, true))
    assert(lines(w)[2] ~= "bullshift_drive_straight", "replanned over turning detour on check tick")
end)

case("moved closed narrowed and split route roads trigger replans and roadless trips recover", function()
    local w = editableFixture({
        [1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } },
        [2] = { from = { x = 10, z = -200 }, to = { x = 10, z = -400 } },
    })
    tick(w)
    local g1, r1 = w.shell.world.graph, w.shell.trip.drive.guidance.route
    -- Move by 1 m.
    w.catalog[1] = { from = { x = 11, z = 0 }, to = { x = 11, z = -200 } }
    tick(w, 10)
    equal(BullShiftRoadGraph.checkRoute(g1, r1), nil, "1 m move invalidates old route")
    equal(lines(w)[2], "bullshift_drive_straight", "replanned on moved road")
    -- New road joins in the middle of the route edge (T split at z = -100).
    local g2, r2 = w.shell.world.graph, w.shell.trip.drive.guidance.route
    w.catalog[3], w.order = { from = { x = 60, z = -100 }, to = { x = 11.5, z = -100 } }, { 1, 2, 3 }
    tick(w, 10)
    equal(BullShiftRoadGraph.checkRoute(g2, r2), nil, "mid-edge split invalidates unsplit edge")
    equal(lines(w)[2], "bullshift_drive_straight", "replanned across split edge")
    -- Closed flag set on loop spline.
    local g3, r3 = w.shell.world.graph, w.shell.trip.drive.guidance.route
    w.catalog[3], w.order = nil, { 1, 2 }
    w.catalog[1] = { closed = true, length = 460, at = function(t)
        local angle = 2 * math.pi * t
        return 10 + 20 * math.sin(angle), 0, -100 + 100 * math.cos(angle)
    end }
    tick(w, 10)
    equal(BullShiftRoadGraph.checkRoute(g3, r3), nil, "closed attribute invalidates old route")
    -- Width reduced under vehicle (2 m < 3 m) via replaced spline id.
    w.catalog[1], w.catalog[9] = nil, { from = { x = 10, z = 0 }, to = { x = 10, z = -200 }, maxWidth = 2 }
    w.order = { 2, 9 }
    tick(w, 10)
    equal(lines(w)[3], "bullshift_drive_no_route", "narrowed under vehicle width")
    -- Only road removed -> direct, job & phase kept; road comes back -> planned again.
    w.catalog, w.order = {}, {}
    tick(w, 10)
    equal(lines(w)[2], "direct 0", "only road removed gives direct")
    equal(Board.get(w.board, "a").state, "claimed", "job state untouched")
    w.catalog = { [10] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } } }
    w.order = { 10 }
    tick(w, 10)
    equal(lines(w)[2], "bullshift_drive_straight", "road restored plans again")
end)

case("edits off road and during loading or unloading preserve state and use the new network", function()
    local w = editableFixture({
        [1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } },
        [2] = { from = { x = 10, z = -200 }, to = { x = 90, z = -300 } },
        [3] = { from = { x = 90, z = -300 }, to = { x = 10, z = -400 } },
    })
    tick(w)
    -- Off-road edit: move into field, replace route road at x = 20 joining Farm at (10, -200), drive onto new road.
    w.position.x = 120
    tick(w, 1)
    equal(lines(w)[2]:sub(1, 6), "direct", "off road")
    w.catalog[1] = { from = { x = 20, z = 0 }, to = { x = 10, z = -200 } }
    tick(w, 10)
    w.position.x = 19
    tick(w, 5)
    equal(lines(w)[2], "bullshift_drive_straight", "recovered onto edited road")

    -- Loading edit: enter loading at Farm, load 50 l, add straight Farm->Mill road during loading.
    w.position = { x = 10, z = -180, dirX = 0, dirZ = -1 }
    tick(w, 0.5)
    w.litres = 50
    tick(w, 0.5)
    tick(w, 2.5)
    equal(w.shell.trip.phase, "loading", "in loading")
    equal(Board.custody(w.board, "a").loaded, 50, "settled before road edit")
    w.catalog[4], w.order = { from = { x = 10, z = -200 }, to = { x = 10, z = -400 } }, { 1, 2, 3, 4 }
    tick(w, 10)
    equal(w.shell.trip.phase, "loading", "loading phase kept")
    equal(Board.custody(w.board, "a").loaded, 50, "loaded litres kept")
    w.position.z = -270
    tick(w, 0.5)
    equal(w.shell.trip.phase, "to_destination", "left loading")
    equal(lines(w)[2], "bullshift_drive_straight", "delivery uses new straight road")

    -- Unloading edit: arrive at Mill with 50 l of 100 l, unload while replacing return road.
    w.position.z = -380
    tick(w, 0.5)
    equal(w.shell.trip.phase, "unloading", "in unloading")
    w.catalog[1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } }
    tick(w, 10)
    equal(w.shell.trip.phase, "unloading", "unloading phase kept")
    w.litres = 0
    w.position = { x = 10, z = -400, dirX = 0, dirZ = 1 }
    tick(w, 0.5)
    tick(w, 2.5)
    equal(Board.custody(w.board, "a").delivered, 50, "delivered litres kept")
    equal(w.shell.trip.phase, "to_source", "return leg started")
    equal(lines(w)[2], "bullshift_drive_straight", "return leg uses new network")
end)

case("failed road refreshes keep the network log once per reason and recover next interval", function()
    local w = editableFixture({
        [1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } },
    })
    w.broken = "boot unavailable"
    tick(w)
    equal(lines(w)[2], "direct 0", "direct at failed start")
    w.broken = nil
    tick(w, 9.99)
    equal(lines(w)[2], "direct 0", "still direct before 10 s")
    tick(w, 0.01)
    equal(lines(w)[2], "bullshift_drive_straight", "route appears once import succeeds")

    local beforeLogs = #w.logs
    w.customSplines = "unreadable"
    tick(w, 10)
    equal(lines(w)[2], "bullshift_drive_straight", "unreadable list keeps network")
    equal(#w.logs, beforeLogs + 1, "logged unreadable list once")
    tick(w, 10)
    equal(#w.logs, beforeLogs + 1, "duplicate reason suppressed")

    w.customSplines, w.badGetter = nil, "getter fault"
    tick(w, 10)
    equal(lines(w)[2], "bullshift_drive_straight", "getter error keeps network")
    equal(#w.logs, beforeLogs + 2, "distinct getter reason logged once")

    w.badGetter = nil
    w.catalog[2] = { length = 30000, at = function(t) return 10 + 0.2 * t, 0, 50 end }
    w.order = { 1, 2 }
    tick(w, 10)
    equal(lines(w)[2], "bullshift_drive_straight", "import error keeps network")
    equal(#w.logs, beforeLogs + 3, "distinct import error logged once")

    w.catalog, w.order = {}, {}
    tick(w, 10)
    equal(lines(w)[2], "direct 0", "next interval works cleanly")
end)

case("import failure with an unchanged fingerprint reads once, with a changed fingerprint again", function()
    local w = editableFixture({ [1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } } })
    local reads, realRead, realBuild = 0, BullShiftRoadImport.read, BullShiftRoadImport.build
    BullShiftRoadImport.read = function(...)
        reads = reads + 1
        return realRead(...)
    end
    BullShiftRoadImport.build = function() return nil, "broken build" end
    local ok, err = pcall(function()
        tick(w)
        equal(reads, 1, "initial import read")
        equal(lines(w)[2], "direct 0", "direct after failed import")
        tick(w, 10)
        tick(w, 10)
        equal(w.builds, 3, "fingerprint checked every ten seconds")
        equal(reads, 1, "unchanged fingerprint not read again")
        w.catalog[1] = { from = { x = 11, z = 0 }, to = { x = 11, z = -200 } }
        tick(w, 10)
        equal(reads, 2, "changed fingerprint read again")
        BullShiftRoadImport.build = realBuild
        tick(w, 10)
        equal(reads, 2, "still the failed fingerprint")
        w.catalog[1] = { from = { x = 10, z = 0 }, to = { x = 10, z = -200 } }
        tick(w, 10)
        equal(reads, 3, "next change imports")
        equal(lines(w)[2], "bullshift_drive_straight", "roads after the change")
    end)
    BullShiftRoadImport.read, BullShiftRoadImport.build = realRead, realBuild
    assert(ok, err)
end)

Spec.run()

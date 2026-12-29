-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- DriveShell with a real board, cargo reader, road import and guidance. Only engine calls are fixtures.
for i = 1, 10 do -- bound: ten prerequisite modules in test_lua_drive_shell.py
    dofile(arg[i])
end
local Shell = dofile(arg[11])
local Board = FaeJobBoard
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal = Spec.case, Spec.expectEqual

local function translate(key)
    if key == "fae_drive_to_source" or key == "fae_drive_to_destination" then
        return key .. " %s %s %s"
    end
    return key == "fae_drive_direct" and "direct %d" or key
end

local function station(name, z)
    local item = { supportedFillTypes = { true }, z = z }
    function item:getName() return name end
    function item:getAITargetPositionAndDirection() return 10, self.z end
    return item
end

local function rig(w)
    return {
        getUniqueId = function() return "tractor" end,
        getChildVehicles = function(self) return { self } end,
        getFillUnits = function() return { {} } end,
        getFillUnitFillType = function() return 1 end,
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
        unknownFillType = 0, fillTypeManager = { getFillTypeByIndex = function() return { name = "WHEAT" } end },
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
    assert(FaeReceipts.record(Shell.ledger(w.shell), {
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
    equal(w.builds, 1, "imports")
    equal(w.scans, 2, "station scans")
    equal(w.reads, 32, "cargo samples")
    equal(w.logs[1], "FAE: roads 2, nodes 3, edges 4, components 1, skipped 1, gaps 0", "road counts")
    equal(#w.logs, 2, "one phase line")
    equal(lines(w)[2], "fae_drive_straight", "road guidance")
    local after, ids = Board.toRecords(w.board)
    unchanged(records, after)
    equal(#ids, #retired, "retired ids")
    assert(Board.start(w.board, "a", "player", w.epoch))
    assert(Board.finish(w.board, "a", "player", w.epoch))
    equal(tick(w).name, "Silo", "second held job")
    equal(w.builds, 1, "same map")
end)

case("release and clear drop guidance but keep the map", function()
    local w = fixture()
    assert(tick(w))
    assert(Board.handBack(w.board, "a", "player", w.epoch))
    equal(tick(w, 1), nil, "released")
    equal(#lines(w), 0, "released lines")
    assert(Board.claim(w.board, "a", "player"))
    assert(tick(w))
    equal(w.builds, 1, "imports")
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
    equal(lines(w)[1], "fae_drive_to_destination Mill 380 m 20", "cargo retained")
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
    equal(lines(w)[1], "fae_drive_done", "done")
    equal(#lines(w), 1, "completion only")
end)

case("a failed road read gives a direct bearing and no repeat import", function()
    local w = fixture()
    w.broken = true
    equal(tick(w).name, "Farm", "station")
    equal(lines(w)[2], "direct 0", "north")
    tick(w, 10)
    equal(w.builds, 1, "one try")
    equal(#w.logs, 2, "one failure and one phase")
    assert(w.logs[1]:find("splines unavailable", 1, true))
end)

case("unknown station retries every five seconds with ten second scans", function()
    local w = fixture()
    local farm = w.farm
    w.farm = station("Other", -200)
    local attempts, place = 0, FaeJobDrive.place
    FaeJobDrive.place = function(list, name, cargo)
        if name == "Farm" then attempts = attempts + 1 end
        return place(list, name, cargo)
    end
    local ok, problem = pcall(function()
        equal(tick(w), nil, "unknown")
        equal(lines(w)[1], "fae_drive_no_place", "reason")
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
    FaeJobDrive.place = place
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
    equal(lines(w)[1], "fae_drive_wrong_cargo", "reason")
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
        equal(lines(w)[1], "fae_drive_no_position", "position reason")
        w.engine.place = function() return w.position end
        equal(tick(w, 5).name, "Farm", "position restored")
        w.engine.cargo = fn or nil
        equal(tick(w, 5), nil, "no stations")
        equal(lines(w)[1], "fae_drive_no_place", "station reason")
    end
end)

case("vehicle dimensions select a passable route", function()
    local w = fixture({ vehicle = { width = 7, height = 4 } })
    tick(w)
    equal(lines(w)[3], "fae_drive_no_route", "too wide")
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
    local ledger = assert(FaeReceipts.new("test"))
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
    local rows = assert(FaeReceipts.list(ledger))
    equal(#rows, 2, "receipts")
    equal(rows[1].placeBefore, 325, "source before")
    equal(rows[1].placeAfter, w.farm.stock, "source after")
    equal(rows[2].placeBefore, 13, "destination before")
    equal(rows[2].placeAfter, mill.stock, "destination after")
    equal(Board.custody(w.board, "a").delivered, mill.stock - 13, "delivery")
    frames(w, 30)
    equal(logCount(w, "FAE: receipt a/1 load 100 l at Farm, verified"), 1, "load log")
    equal(logCount(w, "FAE: receipt a/2 unload 100 l at Mill, verified"), 1, "unload log")
    equal(logCount(w, "FAE: job a delivered, 100 l"), 1, "finish log")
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
    equal(#FaeReceipts.list(Shell.ledger(w.shell)), 0, "no synthetic observation")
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
    equal(w.reads, 2, "no additional sample")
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
    equal(result[3], "fae_drive_no_route", "route reason")
    equal(result[4], "fae_haul_ground", "last line")
    Shell.clear(w.shell)
    tick(w)
    equal(#lines(w), 3, "new trip")
    equal(#FaeReceipts.list(Shell.ledger(w.shell)), 0, "no receipt")
end)

case("outside reach never counts and flush retires a delivered job", function()
    local w = fixture()
    w.position.z = -139.9
    tick(w)
    w.litres = 100
    tick(w, 0.5)
    Shell.flush(w.shell, w.board)
    equal(#FaeReceipts.list(Shell.ledger(w.shell)), 0, "beyond reach")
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
    equal(logCount(w, "FAE: job a delivered, 100 l"), 1, "once")
end)

Spec.run()

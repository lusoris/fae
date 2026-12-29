-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- DriveShell with a real board, cargo reader, road import and guidance. Only engine calls are fixtures.
for i = 1, 8 do -- bound: eight prerequisite modules in test_lua_drive_shell.py
    dofile(arg[i])
end
local Shell = dofile(arg[9])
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

Spec.run()

-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Replay guided transfers with the real board, ledger and handover. Delivery also uses the native adapter.
for i = 1, 12 do -- bound: twelve prerequisites in test_lua_auto_shell.py
    dofile(arg[i])
end
local Auto = dofile(arg[13])
local Helper = dofile(arg[14])
local Board, Shell, Receipts = BullShiftJobBoard, BullShiftDriveShell, BullShiftReceipts
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused

local function station(name, z, stock)
    local item = { supportedFillTypes = { true }, stock = stock }
    function item:getName() return name end
    function item:getAITargetPositionAndDirection() return 10, z end
    item.owningPlaceable = { getUniqueId = function() return name .. "-id" end }
    item.sourceStorages = { { getFillLevel = function() return item.stock end } }
    return item
end

--- Supply the vehicle and its only discharge node.
local function engine(w)
    w.rig = {
        getUniqueId = function() return "tractor" end,
        getChildVehicles = function(self) return { self } end,
        -- One discharge node names the rig's only fill unit.
        getDischargeNodeByIndex = function(_, i) if i == 1 then return { fillUnitIndex = 1 } end end,
        getFillUnits = function() return { {} } end,
        getFillUnitFillType = function() return w.litres > 0 and 1 or 0 end,
        getFillUnitSupportsFillType = function(_, _, index) return index == 1 end,
        getFillUnitFillLevel = function() return w.litres end,
        getFillUnitFreeCapacity = function() return w.capacity - w.litres end,
        position = { x = 10, z = -200 },
    }
    w.player = w.rig
    local game = {
        unknownFillType = 0,
        fillTypeManager = {
            getFillTypeByIndex = function() return { name = "WHEAT" } end,
            getFillTypeIndexByName = function() return 1 end,
        },
        storageSystem = {
            getLoadingStations = function() return { w.farm } end,
            getUnloadingStations = function() return { w.mill } end,
        },
    }
    local function vehicle() return Auto.vehicle(w.auto) or w.player end
    return {
        vehicle = vehicle,
        place = function() return vehicle().position end,
        cargo = function() return game end,
        splines = function() error("no roads") end,
        log = function() end,
    }
end

local function fixture(quantity)
    local w = { board = Board.new(), status = "driving", checks = 0, starts = 0, stops = 0, polls = 0,
        farm = station("Farm", -200, 500), mill = station("Mill", -400, 10), litres = 0, capacity = 100, logs = 0 }
    w.driver = {
        name = "native",
        check = function(plan)
            w.checks, w.checked = w.checks + 1, plan
            return not w.reject, w.reject, w.message
        end,
        start = function(plan, token)
            w.starts, w.plan, w.token = w.starts + 1, plan, token
            return not w.failStart
        end,
        poll = function(token)
            w.polls, w.polled = w.polls + 1, token
            if w.raise then error("lost driver") end
            return w.status, w.detail
        end,
        stop = function(token)
            w.stops, w.stopped = w.stops + 1, token
            return not w.failStop
        end,
    }
    w.job = assert(Board.add(w.board, { id = "j", source = "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = quantity or 100 }))
    w.epoch = assert(Board.claim(w.board, "j", "player"))
    w.auto = assert(Auto.new(w.board, { w.driver }, { log = function() w.logs = w.logs + 1 end }))
    w.shell = Shell.new(engine(w))
    return w
end

local function tick(w, seconds)
    Auto.tick(w.auto, w.shell, "player", seconds or 0.5)
end

local function toggle(w)
    return Auto.toggle(w.auto, w.shell, "player", w.player)
end

local function begin(w)
    tick(w, 0)
    equal(toggle(w), true, "started")
    equal(Auto.line(w.auto), "bullshift_auto_driving", "driving")
    equal(Auto.vehicle(w.auto), w.rig, "helper vehicle")
    equal(w.job.claimant, "helper:native", "handoff")
    equal(w.job.claimEpoch, w.epoch + 1, "new epoch")
    w.player = nil
    tick(w, 0)
end

local function load(w, amount)
    w.litres, w.farm.stock = amount, w.farm.stock - amount
    tick(w)
end

local function unload(w, seconds)
    w.rig.position.z = -400
    tick(w)
    w.litres, w.mill.stock = 0, w.mill.stock + w.litres
    w.status = seconds and "ended" or "driving"
    tick(w, seconds)
end

local function finished(w)
    equal(w.job.state, "finished", "job")
    equal(Board.custody(w.board, "j").delivered, 100, "delivered")
    local rows = assert(Receipts.list(Shell.ledger(w.shell)))
    equal(#rows, 2, "one load and one unload")
    for i, kind in ipairs({ "load", "unload" }) do -- bound: two transfers
        equal(rows[i].kind, kind, "direction")
        equal(rows[i].state, "verified", "station stock")
        equal(rows[i].quantity, 100, "litres")
        equal(rows[i].claimant, "helper:native", "receipt holder")
        equal(rows[i].epoch, w.token.epoch, "receipt epoch")
    end
    equal(w.stops, 1, "one stop")
    equal(w.stopped.epoch, w.token.epoch, "stopped trip")
    equal(Auto.vehicle(w.auto), nil, "released vehicle")
    equal(Auto.line(w.auto), nil, "no stale notice")
end

--- Let the native helper inspect the real fixture chain at validation.
local function native(w)
    local function yes() return true end
    local function no() return false end
    local types, system = {}, { activeJobs = {} }
    function types:getJobTypeIndexByName(name) return name end
    function types:createJob(name)
        local job = { name = name, getIsAvailableForVehicle = yes, applyCurrentState = yes, setValues = yes,
            vehicleParameter = { setVehicle = yes }, unloadingStationParameter = { setUnloadingStation = yes } }
        if name == "LOAD_AND_DELIVER" then
            job.loadingStationParameter, job.fillTypeParameter = { setLoadingStation = yes }, { setFillTypeIndex = yes }
            job.loopingParameter = { setIsLooping = yes }
        end
        function job:validate()
            return self.name == "DELIVER" or w.farm.stock > 0, "Loading station is empty!"
        end
        return job
    end
    function system:startJob(job)
        self.activeJobs, w.started = { job }, job.name
    end
    w.rig.getCanStartAIVehicle = yes
    w.rig.getIsAIActive = function() return #system.activeJobs > 0 end
    local driver = Helper.new({
        canDeliver = BullShiftGameCargo.canDeliver,
        types = types, system = system, isServer = true, limitReached = no, farmId = function() return 7 end,
        now = function() return w.auto.now end, fillType = function() return 1 end,
        station = function(kind) return kind == "loading" and w.farm or w.mill end,
        log = function() w.logs = w.logs + 1 end,
    })
    w.auto = assert(Auto.new(w.board, { driver }))
    return system
end

case("native delivery after a player load adds only an unload and settles before release", function()
    for _, quantity in ipairs({ 100, 150 }) do -- bound: finished and partial deliveries
        local w = fixture(quantity)
        local system = native(w)
        w.farm.stock = 100
        tick(w, 0)
        load(w, 100)
        equal(w.job.loaded, 0, "still settling before handover")
        equal(toggle(w), true, "empty source with cargo aboard")
        equal(w.started, "DELIVER", "one delivery")
        equal(w.logs, 1, "one delivery log")
        local epoch = w.job.claimEpoch
        tick(w, 0)
        w.rig.position.z = -400
        tick(w)
        system.activeJobs = {}
        tick(w, 0.1)
        equal(Auto.vehicle(w.auto), w.rig, "waiting for final reading")
        w.litres, w.mill.stock = 0, 110
        tick(w, 0.4)
        tick(w, 2)
        tick(w, 0.6)
        local rows = assert(Receipts.list(Shell.ledger(w.shell)))
        equal(#rows, 2, "one prior receipt and one helper receipt")
        equal(rows[1].claimant, "player", "prior load")
        equal(rows[1].kind, "load", "player loaded")
        equal(rows[2].claimant, "helper:native", "helper only unloaded")
        equal(rows[2].epoch, epoch, "helper epoch")
        equal(rows[2].kind, "unload", "delivery")
        equal(rows[2].state, "verified", "station stock")
        equal(rows[2].quantity, 100, "unloaded")
        equal(w.job.delivered, 100, "recorded")
        equal(w.job.loaded, 0, "empty")
        equal(w.job.state, quantity == 100 and "finished" or "open", "settled")
        equal(Auto.vehicle(w.auto), nil, "released")
    end
end)

--- A successful flush supplies only the remaining counted cargo.
case("the handover uses freshly measured job cargo only", function()
    local w = fixture()
    w.litres = 40
    tick(w)
    assert(toggle(w))
    equal(w.plan.aboard, 0, "uncounted cargo")
    w = fixture()
    tick(w)
    load(w, 40)
    tick(w, 2)
    w.rig.position.z, w.litres = -300, 10
    assert(toggle(w))
    equal(w.plan.aboard, 10, "less aboard than recorded")
end)

--- The same fresh handover reading supplies both the counted amount and full unload coverage.
case("the plan distinguishes a counted load from a partial share", function()
    for _, prior in ipairs({ 10, 0 }) do -- bound: uncounted wheat or an empty trailer
        local w = fixture()
        w.litres = prior
        tick(w)
        w.litres, w.farm.stock = prior + 40, w.farm.stock - 40
        assert(toggle(w))
        equal(w.plan.aboard, 40, "only the fresh gain counts")
        equal(w.plan.covered, prior == 0, "coverage after flush")
    end
end)

--- A stale positive capacity must never reach a driver.
case("failed handoff reading refuses the old capacity", function()
    local w = fixture()
    tick(w)
    load(w, 40)
    tick(w, 2)
    -- Lose the cargo reading only after the last scheduled sample.
    w.rig.getFillUnits = function() error("unknown cargo") end
    refused("bullshift_auto_check", toggle(w))
    equal(w.job.claimant, "player", "claim unchanged")
    equal(w.job.claimEpoch, w.epoch, "epoch unchanged")
    equal(w.checks + w.starts, 0, "no driver calls")
end)

case("helper delivers while the player walks away", function()
    local w = fixture()
    refused("bullshift_auto_job", toggle(w))
    begin(w)
    load(w, 100)
    tick(w, 2)
    equal(w.job.state, "active", "helper load")
    equal(Shell.target(w.shell).name, "Mill", "next leg")
    unload(w)
    tick(w, 2)
    finished(w)
    tick(w)
    equal(w.stops, 1, "still stopped")
end)

case("helper toggle accepts an empty trailer end to end", function()
    local w = fixture()
    tick(w, 0)
    equal(w.litres, 0, "empty trailer")
    equal(assert(Shell.plan(w.shell)).capacity, 100, "free space of the empty trailer")
    equal(toggle(w), true, "helper accepted")
    equal(w.checked.trips, 1, "one trip for 100 l")
    equal(w.job.claimant, "helper:native", "handoff")
end)

case("ended before the last sample still delivers", function()
    local w = fixture()
    begin(w)
    load(w, 100)
    unload(w, 0.1)
    equal(w.job.loaded, 100, "unload not sampled yet")
    equal(w.stops, 0, "wait for final sample")
    tick(w, 0.4)
    tick(w, 2)
    finished(w)
end)

case("ended flushes at three seconds and VS06 keeps the loaded job open", function()
    local w = fixture()
    begin(w)
    w.status = "ended"
    tick(w, 0)
    tick(w, 2.49)
    load(w, 50)
    equal(w.job.loaded, 0, "unsettled")
    equal(w.stops, 0, "still waiting")
    tick(w, 0.01)
    equal(w.stops, 1, "deadline")
    equal(Auto.line(w.auto), "bullshift_auto_ended", "exit")
    tick(w, 9.99)
    equal(Auto.line(w.auto), "bullshift_auto_ended", "visible")
    tick(w, 0.01)
    equal(Auto.line(w.auto), nil, "expired")
    for _ = 1, 120 do -- bound: sixty seconds at two ticks per second
        tick(w)
    end
    equal(w.starts, 1, "no resume")
    equal(w.job.state, "open", "handback")
    equal(w.job.loaded, 50, "custody")
    equal(w.job.carrier, "tractor", "carrier")
end)

case("takeover flushes before the epoch rises", function()
    local w = fixture()
    begin(w)
    load(w, 45)
    equal(w.job.loaded, 0, "open transfer")
    equal(toggle(w), true, "manual takeover on foot")
    equal(w.job.state, "active", "started by flush")
    equal(w.job.claimant, "player", "holder")
    equal(w.job.claimEpoch, w.token.epoch + 1, "new epoch")
    equal(w.job.loaded, 45, "loaded")
    equal(w.job.custodyEpoch, w.token.epoch, "old observation")
    local row = assert(Receipts.list(Shell.ledger(w.shell)))[1]
    equal(row.claimant, w.token.claimant, "previous holder")
    equal(row.epoch, w.token.epoch, "previous epoch")
    refused("held by", Board.recordCustody(w.board, "j", w.token.claimant, w.token.epoch,
        { loaded = 0, delivered = 0 }))
    equal(Auto.line(w.auto), "bullshift_auto_manual", "exit")
    equal(Auto.vehicle(w.auto), nil, "manual")
end)

case("blocked gone and failed polls close transfers immediately", function()
    for _, status in ipairs({ "blocked", "gone", "unknown", "raise" }) do -- bound: four poll failures
        local w = fixture()
        begin(w)
        w.status, w.raise = status, status == "raise"
        if status == "blocked" then w.detail = "bullshift_auto_limit" end
        load(w, 30)
        equal(w.job.state, "open", status)
        equal(w.job.loaded, 30, "flush")
        equal(w.stops, 1, "immediate")
        equal(Auto.line(w.auto), w.detail or (status == "gone" and "bullshift_auto_gone" or "bullshift_auto_poll"), status)
    end
end)

case("a flush that delivers leaves no stale exit reason", function()
    local w = fixture()
    begin(w)
    load(w, 100)
    unload(w)
    w.status = "blocked"
    tick(w, 0.1)
    finished(w)
end)

case("a helper can exit without a guidance shell", function()
    local w = fixture()
    begin(w)
    w.status = "gone"
    Auto.tick(w.auto, nil, "player", 0)
    equal(w.stops, 1, "stopped")
    equal(w.job.state, "open", "released")
    equal(Auto.line(w.auto), "bullshift_auto_gone", "reason")
end)

local function refusal(w, key, shell, claimant, vehicle)
    local before, retired = Board.toRecords(w.board)
    local starts = w.starts
    local ok, reason = Auto.toggle(w.auto, shell, claimant, vehicle)
    equal(ok, nil, "refused")
    equal(reason, key, "reason")
    equal(Auto.line(w.auto), key, "display")
    equal(w.starts, starts, "no start")
    local after, ids = Board.toRecords(w.board)
    equal(#after, #before, "jobs")
    equal(#ids, #retired, "retired ids")
    for i, record in ipairs(before) do -- bound: one fixture job
        for keyName, value in pairs(record) do -- bound: thirteen job fields
            equal(after[i][keyName], value, keyName)
        end
        for keyName, value in pairs(after[i]) do -- bound: thirteen job fields
            equal(record[keyName], value, keyName)
        end
    end
end

case("idle refusals respect job vehicle and check order without writes", function()
    local w = fixture()
    refusal(w, "bullshift_auto_job", nil, "player", nil)
    refusal(w, "bullshift_auto_job", w.shell, "player", nil)
    w.farm = nil
    tick(w)
    refusal(w, "bullshift_auto_job", w.shell, "other", nil)
    refusal(w, "bullshift_auto_vehicle", w.shell, "player", nil)
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    w.farm, w.capacity = station("Farm", -200, 500), 0
    tick(w, 10)
    equal(assert(Shell.plan(w.shell)).capacity, 0, "no cargo space")
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    w.capacity = 100
    -- A plan already showing zero capacity must refuse before another flush can change the reading.
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    equal(assert(Shell.plan(w.shell)).capacity, 0, "no flush on an invalid plan")
    tick(w)
    refusal(w, "bullshift_auto_job", w.shell, "other", w.rig)
    equal(w.checks, 0, "before driver check")
    w.reject = "bullshift_auto_limit"
    refusal(w, w.reject, w.shell, "player", w.rig)
    equal(w.checks, 1, "checked once")
    equal(w.starts, 0, "never started")
    tick(w, 10)
    equal(Auto.line(w.auto), nil, "refusal expired")
end)

case("handoff counts trips with the capacity read during flush", function()
    local w = fixture(101)
    tick(w)
    w.capacity = 50
    assert(toggle(w))
    equal(w.checked.trips, 3, "fresh capacity")
    equal(w.plan.trips, 3, "driver received fresh count")
end)

case("a trailer losing all capacity during flush cannot start", function()
    local w = fixture()
    tick(w)
    w.capacity = 0
    refused("bullshift_auto_check", toggle(w))
    equal(w.checks, 0, "no check with zero capacity")
    equal(w.job.claimEpoch, w.epoch, "no handoff")
end)

case("handoff refuses a guided claim that changed during flush", function()
    for _, field in ipairs({ "claimant", "epoch" }) do -- bound: two claim fields
        local w = fixture()
        tick(w)
        w.shell.engine.place = function()
            w.shell.trip[field] = field == "epoch" and w.epoch + 1 or "other"
            return w.rig.position
        end
        refused("bullshift_auto_job", toggle(w))
        equal(w.checks, 0, field .. " changed")
        equal(w.job.claimant, "player", "original holder")
    end
end)

case("trip count includes cargo aboard once at the capacity boundary", function()
    for _, quantity in ipairs({ 100, 101 }) do -- bound: exact capacity and one extra litre
        local w = fixture(quantity)
        tick(w)
        load(w, 40)
        assert(toggle(w))
        equal(w.job.loaded, 40, "player flush")
        equal(w.job.custodyEpoch, w.epoch, "player observation")
        equal(w.plan, w.checked, "same plan")
        equal(w.plan.vehicle, w.rig, "vehicle")
        equal(w.plan.source, "Farm-id", "source id")
        equal(w.plan.destination, "Mill-id", "destination id")
        equal(w.plan.cargo, "WHEAT", "cargo")
        equal(w.plan.trips, quantity == 100 and 1 or 2, "trips")
    end
end)

case("a claim with all litres recorded still requests at least one trip", function()
    local w = fixture()
    assert(Board.recordCustody(w.board, "j", "player", w.epoch, { loaded = 0, delivered = 100 }))
    tick(w)
    assert(toggle(w))
    equal(w.plan.trips, 1, "minimum")
end)

case("player unload changes remaining trips or finishes before begin", function()
    for _, quantity in ipairs({ 100, 200 }) do -- bound: complete delivery or one trip left
        local w = fixture(quantity)
        tick(w)
        load(w, 100)
        unload(w)
        equal(w.job.delivered, 0, "pending unload")
        if quantity == 100 then
            refused("bullshift_auto_job", toggle(w))
            equal(w.job.state, "finished", "finished before begin")
            equal(Auto.line(w.auto), nil, "no notice after completion")
            equal(w.checks, 0, "no driver check")
            equal(w.starts, 0, "no driver start")
        else
            assert(toggle(w))
            equal(w.plan.trips, 1, "subtract flushed delivery")
        end
        equal(w.job.delivered, 100, "player delivery")
    end
end)

case("stop failures keep the vehicle and retry only on ticks", function()
    local w = fixture()
    begin(w)
    w.failStop = true
    assert(toggle(w))
    equal(w.job.claimant, "player", "manual")
    equal(w.stops, 1, "first failure")
    equal(Auto.vehicle(w.auto), w.rig, "vehicle while stopping")
    refusal(w, "bullshift_auto_busy", nil, "player", nil)
    equal(w.stops, 1, "toggle cannot retry")
    Auto.tick(w.auto, nil, "player", 1)
    equal(w.stops, 2, "retry without guidance")
    equal(Auto.vehicle(w.auto), w.rig, "still stopping")
    w.failStop = false
    tick(w)
    equal(w.stops, 3, "retry succeeded")
    equal(w.logs, 1, "one warning")
    equal(Auto.vehicle(w.auto), nil, "released")
    equal(Auto.line(w.auto), "bullshift_auto_busy", "last refusal retained")
    tick(w)
    equal(w.stops, 3, "done")
end)

case("failed start keeps the vehicle until rollback cleanup succeeds", function()
    local w = fixture()
    tick(w)
    w.failStart, w.failStop = true, true
    refused("bullshift_auto_start", toggle(w))
    equal(w.job.claimant, "player", "rollback")
    equal(w.job.claimEpoch, w.epoch + 2, "fresh player claim")
    equal(Auto.vehicle(w.auto), w.rig, "cleanup")
    refusal(w, "bullshift_auto_busy", w.shell, "player", w.rig)
    w.failStop = false
    tick(w)
    equal(Auto.vehicle(w.auto), nil, "cleanup complete")
    equal(w.starts, 1, "no retry of start")
end)

case("restore reopens a saved helper claim without driver calls", function()
    local w = fixture()
    assert(Board.recordCustody(w.board, "j", "player", w.epoch, { loaded = 50, delivered = 0, carrier = "rig" }))
    assert(Board.handOff(w.board, "j", "player", w.epoch, "helper:native"))
    local board = assert(Board.fromRecords(Board.toRecords(w.board)))
    local auto = assert(Auto.new(board, { w.driver }))
    Auto.tick(auto, w.shell, "player", 60)
    local job = assert(Board.get(board, "j"))
    equal(job.state, "open", "released")
    equal(job.loaded, 50, "custody")
    equal(job.carrier, "rig", "carrier")
    equal(Auto.vehicle(auto), nil, "idle")
    equal(Auto.line(auto), nil, "no reason")
    equal(w.checks + w.starts + w.stops + w.polls, 0, "no calls")
end)

case("bad boards and incomplete drivers refuse construction", function()
    equal(Auto, BullShiftAutoShell, "global")
    refused("bullshift_auto_board", Auto.new({}, nil))
    refused("bullshift_auto_driver", Auto.new(Board.new(), nil))
    for _, field in ipairs({ "name", "check", "start", "poll", "stop" }) do -- bound: five driver fields
        local w = fixture()
        w.driver[field] = nil
        refused("bullshift_auto_driver", Auto.new(w.board, { w.driver }))
    end
end)

case("guidance failure reaches the caller after polling", function()
    local w = fixture()
    begin(w)
    local failure = {}
    setmetatable(w.rig.position, { __index = function() error(failure, 0) end })
    w.status = "gone"
    local ok, problem = pcall(tick, w)
    equal(ok, false, "raised")
    equal(problem, failure, "same error")
    equal(w.stops, 1, "stopped")
    equal(w.job.state, "open", "handed back")
    equal(Auto.line(w.auto), "bullshift_auto_gone", "exit observed")
end)

case("each helper trip gets a fresh wait and reason", function()
    local w = fixture()
    begin(w)
    w.status = "ended"
    tick(w, 0)
    tick(w, 3)
    equal(Auto.line(w.auto), "bullshift_auto_ended", "first reason")
    w.player, w.epoch = w.rig, assert(Board.claim(w.board, "j", "player"))
    begin(w)
    tick(w, 2.99)
    equal(w.stops, 1, "second wait")
    equal(Auto.line(w.auto), "bullshift_auto_driving", "new trip")
    w.detail = "bullshift_auto_limit"
    tick(w, 0.01)
    equal(w.stops, 2, "second deadline")
    equal(Auto.line(w.auto), w.detail, "new reason")
end)

--- Offer two distinct drivers in order and capture every refusal.
local function pair()
    local w, other = fixture(), fixture()
    other.driver.name = "second"
    -- Keep the most recent log line and count all calls.
    w.auto = assert(Auto.new(w.board, { w.driver, other.driver }, { log = function(line)
        w.logs, w.warning = w.logs + 1, line
    end }))
    tick(w)
    return w, other
end

--- Identify the second driver by its claim while sharing the driving text.
case("check refusal offers the same plan to the next driver and names it", function()
    local w, other = pair()
    w.reject = "bullshift_auto_limit"
    assert(toggle(w))
    equal(w.logs, 1, "one refusal")
    assert(w.warning:find("native", 1, true) and w.warning:find(w.reject, 1, true))
    equal(w.starts, 0, "first refused")
    equal(other.checked, w.checked, "same plan")
    equal(other.starts, 1, "second started")
    equal(w.job.claimant, "helper:second", "second claim")
    equal(w.job.claimEpoch, w.epoch + 1, "one handoff")
    equal(Auto.line(w.auto), "bullshift_auto_driving", "second driver")
    assert(toggle(w))
    equal(other.stops, 1, "stopped second")
end)

case("failed start never offers the job to another driver", function()
    local w, other = pair()
    w.failStart = true
    refused("bullshift_auto_start", toggle(w))
    equal(w.job.claimEpoch, w.epoch + 2, "rolled back")
    equal(other.checks, 0, "no second check")
    equal(w.logs, 0, "no check refusal")
    equal(Auto.line(w.auto), "bullshift_auto_start", "start reason")
end)

--- Each refusal identifies its driver in the log.
case("all refuse once per toggle and only the last reason shows", function()
    local w, other = pair()
    w.reject, other.reject = "bullshift_auto_limit", "bullshift_auto_vehicle"
    for i = 1, 2 do -- bound: two toggles
        refusal(w, other.reject, w.shell, "player", w.rig)
        equal(w.logs, 2 * i, "one warning per driver per toggle")
        equal(w.warning, "BullShift: second refused: " .. other.reject, "last detail")
        equal(other.checks, i, "last driver checked")
    end
end)

case("native refusal keeps the key and bounds the engine message to one line", function()
    local w = fixture()
    tick(w)
    local prefix = string.rep("ä", 79)
    w.reject, w.message = "diagnostic", "\0\r\n\t" .. prefix .. "\127\194\133\226\128\168üX"
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    equal(w.logs, 1, "sole driver logged once")
    local key, message = Auto.line(w.auto)
    equal(key, "bullshift_auto_check", "generic key")
    equal(message, prefix .. "ü", "80 whole characters")
    refusal(w, "bullshift_auto_vehicle", w.shell, "player", nil)
    equal(select(2, Auto.line(w.auto)), nil, "no stale text")
    w.message = "\r\n"
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    equal(select(2, Auto.line(w.auto)), nil, "nothing printable")
    w.message = "incomplete \226\128"
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    equal(select(2, Auto.line(w.auto)), nil, "no truncated character")
    w.reject, w.message = "bullshift_auto_manual", "bullshift_auto_manual"
    refusal(w, "bullshift_auto_check", w.shell, "player", w.rig)
    equal(select(2, Auto.line(w.auto)), w.message, "engine text is never a key")
end)

case("a changed claim on refusal prevents fallback", function()
    local w, other = pair()
    w.driver.check = function()
        assert(Board.handOff(w.board, "j", "player", w.epoch, "other"))
        return false
    end
    w.auto = assert(Auto.new(w.board, { w.driver, other.driver }))
    refused("bullshift_auto_check", toggle(w))
    equal(other.checks, 0, "claim lost")
end)

case("a finished job retaining its claimant and epoch gets no second check", function()
    local w, other = pair()
    w.driver.check = function()
        assert(Board.start(w.board, "j", "player", w.epoch))
        assert(Board.finish(w.board, "j", "player", w.epoch))
        return false
    end
    w.auto = assert(Auto.new(w.board, { w.driver, other.driver }))
    refused("bullshift_auto_check", toggle(w))
    equal(other.checks, 0, "finished during check")
    equal(Auto.line(w.auto), nil, "no stale refusal")
end)

case("board refusal after a successful check never falls back", function()
    local w, other = pair()
    w.job.claimEpoch = BullShiftJobLifecycle.MAX_EPOCH
    tick(w)
    refused("bullshift_auto_board", toggle(w))
    equal(w.checks, 1, "check succeeded")
    equal(other.checks, 0, "board refusal")
    equal(w.logs, 0, "no check refused")
end)

case("empty lists single objects and duplicate or incomplete entries refuse", function()
    local w = fixture()
    refused("bullshift_auto_driver", Auto.new(w.board, {}))
    refused("bullshift_auto_driver", Auto.new(w.board, w.driver))
    refused("bullshift_auto_driver", Auto.new(w.board, { w.driver, fixture().driver }))
    refused("bullshift_auto_driver", Auto.new(w.board, { w.driver, { name = "other" } }))
end)

Spec.run()

-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Real board, Handover and AutoShell. Supply a sampled plan and stub only guidance and game objects.
dofile(arg[1])
local Board = dofile(arg[2])
dofile(arg[3])
--- Simulate a successful handover sample of an empty rig.
FaeDriveShell = { plan = function(shell) return shell end, flush = function() return 0 end }
local Auto = dofile(arg[4])
local Driver = dofile(arg[5])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused

local function token()
    return { job = "j", claimant = "helper:autodrive", epoch = 2 }
end

local function event(w, name)
    w.calls[#w.calls + 1] = name
    if w.fault == name then error({}) end
end

--- Model both active type setters and the additive selection setter.
local function selection(state, w)
    state.SelectedFillTypes = { state.FillType }
    -- Search only the current fake selection.
    local function position(id)
        for i, value in ipairs(state.SelectedFillTypes) do -- bound: fixture selection length
            if value == id then return i end
        end
    end
    -- Return the original array so removing while iterating skips an id.
    function state:getSelectedFillTypes() return self.SelectedFillTypes end
    -- Automatic loading replaces the list even when the new active type is already selected.
    function state:setFillType(id)
        event(w, "setFillType")
        if w.ignoreFill then return end
        if id ~= self.FillType and (w.autoLoad or not position(id)) then self.SelectedFillTypes = { id } end
        self.FillType = id
    end
    -- Add missing types in order.
    function state:setSelectedFillTypes(ids)
        event(w, "setSelectedFillTypes")
        if w.ignoreFill then return end
        for _, id in ipairs(ids) do -- bound: ids supplied by the adapter
            if not position(id) then table.insert(self.SelectedFillTypes, id) end
        end
    end
    -- A failed removal leaves the live array unchanged.
    function state:toggleFillTypeSelection(id)
        if w.stuckFill or w.ignoreFill then return end
        table.remove(self.SelectedFillTypes, assert(position(id)))
        if self.FillType == id then self.FillType = self.SelectedFillTypes[1] or id end
    end
end

--- Record every state write and expose the selection methods separately.
local function stateModule(w)
    local state = { Mode = 2, FillType = 3, LoopCounter = 9, StartHelper = true, LoopsDone = 8,
        AutomaticPickupTarget = true, AutomaticUnloadTarget = true }
    function state:isActive() event(w, "active") return w.active end
    local reads = { "Mode", "FillType", "LoopCounter", "StartHelper", "FirstMarkerId", "SecondMarkerId" }
    for _, key in ipairs(reads) do -- bound: six getters
        state["get" .. key] = function(self)
            equal(self, state, key)
            event(w, "get" .. key)
            return self[key]
        end
    end
    selection(state, w)
    local writes = { "Mode", "LoopCounter", "StartHelper", "LoopsDone",
        "AutomaticPickupTarget", "AutomaticUnloadTarget" }
    for _, key in ipairs(writes) do -- bound: six setters
        -- Preserve the mode change side effect.
        state["set" .. key] = function(self, value)
            equal(self, state, key)
            event(w, "set" .. key)
            if key == "Mode" and value ~= self.Mode then
                self.AutomaticPickupTarget, self.AutomaticUnloadTarget = false, false
            end
            self[key] = value
        end
    end
    return state
end

local function fixture()
    local w = { calls = {}, starts = 0, stops = 0, active = false, fill = 11, destination = 200 }
    w.markers = { [8] = { x = 0, y = 500, z = 0, id = 8 }, [70] = { x = 0, z = 200, id = 70 } }
    w.spec = { MODE_PICKUPANDDELIVER = 4 }
    w.state = stateModule(w)
    w.vehicle = { spec_autodrive = w.spec, ad = { stateModule = w.state } }
    function w.vehicle:getIsAIActive() event(w, "ai") return w.active or w.ai == true end
    function w.vehicle:stopAutoDrive()
        equal(self, w.vehicle, "stop vehicle")
        equal(w.state.StartHelper, false, "no handoff")
        w.ownerAtStop = w.job and w.job.claimant
        w.stops = w.stops + 1
        event(w, "stop")
        w.active = w.stuck == true
    end
    function w.spec:GetAvailableDestinations()
        equal(self, w.spec, "destination receiver")
        event(w, "markers")
        return w.markers
    end
    function w.spec:StartDriving(vehicle, first, second, ...)
        equal(self, w.spec, "start receiver")
        equal(vehicle, w.vehicle, "start vehicle")
        equal(select("#", ...), 3, "callback arguments")
        for i = 1, 3 do equal(select(i, ...), nil, "no callback") end -- bound: three nil arguments
        equal(w.state.StartHelper, false, "start helper disabled")
        w.starts = w.starts + 1
        w.ownerAtStart = w.job and w.job.claimant
        if not w.noStart and not w.active then
            w.active = true
            w.state.FirstMarkerId, w.state.SecondMarkerId = first, second
            if w.change then w.state[w.change] = 77 end
        end
        event(w, "start")
    end
    w.engine = { isServer = true, fillType = function(name)
        equal(name, "WHEAT", "cargo")
        return w.fill
    end, place = function(kind, id)
        if kind == "loading" and id == "a" then return 0, 0 end
        if kind == "unloading" and id == "b" then return 0, w.destination end
    end }
    w.plan = { vehicle = w.vehicle, source = "a", destination = "b", cargo = "WHEAT", trips = 2 }
    w.driver = Driver.new(w.engine)
    return w
end

local function start(w)
    assert(w.driver.check(w.plan))
    assert(w.driver.start(w.plan, token()))
end

local function begin(w)
    w.board = Board.new()
    w.job = assert(Board.add(w.board, { id = "j", source = "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = 150 }))
    local epoch = assert(Board.claim(w.board, "j", "player"))
    w.auto = assert(Auto.new(w.board, { w.driver }, { log = function(line) w.warning = line end }))
    local plan = { job = "j", claimant = "player", epoch = epoch, source = "a", destination = "b",
        cargo = "WHEAT", capacity = 100 }
    assert(Auto.toggle(w.auto, plan, "player", w.vehicle))
    equal(w.ownerAtStart, "helper:autodrive", "claim before movement")
    equal(Auto.line(w.auto), "fae_auto_driving_autodrive", "named driver")
end

local function restored(w)
    equal(w.state.Mode, 2, "mode restored")
    equal(w.state.FillType, 3, "fill restored")
    equal(w.state.LoopCounter, 9, "loops restored")
    equal(w.state.StartHelper, true, "helper restored")
end

--- A previously selected crop must become the only selection before the drive starts.
case("only the requested crop stays selected until stop", function()
    local w = fixture()
    w.state.SelectedFillTypes = { 3, 11 }
    start(w)
    equal(table.concat(w.state.SelectedFillTypes, ","), "11", "exclusive selection")
    assert(w.driver.stop(token()))
    equal(table.concat(w.state.SelectedFillTypes, ","), "3,11", "selection restored")
    restored(w)
    w = fixture()
    w.state.SelectedFillTypes = { 3, 5, 11 }
    start(w)
    equal(#w.state.SelectedFillTypes, 1, "adjacent removals")
    assert(w.driver.stop(token()))
    equal(table.concat(w.state.SelectedFillTypes, ","), "3,5,11", "live list copied")
end)

--- Rebuild the saved order even when changing the active type replaces the whole list.
case("stop and refused start restore crop order and active type", function()
    for _, autoLoad in ipairs({ false, true }) do -- bound: two active type setters
        for _, noStart in ipairs({ false, true }) do -- bound: stop or refused start
            for _, ids in ipairs({ { 3, 11 }, { 3, 5, 11 } }) do -- bound: two saved selections
                local w = fixture()
                w.autoLoad, w.noStart = autoLoad, noStart
                local expected = table.concat(ids, ",")
                local active = ids[2]
                w.state.SelectedFillTypes, w.state.FillType = ids, active
                if noStart then
                    assert(w.driver.check(w.plan))
                    refused("order", w.driver.start(w.plan, token()))
                else
                    start(w)
                    assert(w.driver.stop(token()))
                end
                equal(table.concat(w.state.SelectedFillTypes, ","), expected, "restored crop order")
                equal(w.state.FillType, active, "restored active crop")
            end
        end
    end
end)

--- A later selection belongs to the player even when the active type still matches the order.
case("stop keeps a crop added by the player", function()
    local w = fixture()
    start(w)
    w.state:setSelectedFillTypes({ 5 })
    assert(w.driver.stop(token()))
    equal(table.concat(w.state.SelectedFillTypes, ","), "11,5", "player selection")
    equal(w.state.FillType, 11, "player active crop")
end)

--- Refuse an ignored removal before publication and restore the old settings.
case("a stuck second crop prevents any start", function()
    local w = fixture()
    w.state.SelectedFillTypes, w.stuckFill = { 3, 11 }, true
    assert(w.driver.check(w.plan))
    refused("selection", w.driver.start(w.plan, token()))
    equal(w.starts + w.stops, 0, "no movement")
    restored(w)
    equal(table.concat(w.state.SelectedFillTypes, ","), "3,11", "original list")
end)

--- Verify the selection checks alongside the existing order checks.
case("whole trip sets a finite order and ends with the job open", function()
    local w = fixture()
    equal(Driver, FaeAutoDriveDriver, "global")
    equal(w.driver.name, "autodrive", "driver")
    begin(w)
    equal(table.concat(w.calls, ","), "active,ai,markers,active,ai,getMode,getFillType,getLoopCounter," ..
        "getStartHelper,setStartHelper,setMode,setAutomaticPickupTarget,setAutomaticUnloadTarget,setFillType," ..
        "setSelectedFillTypes,getFillType,setLoopCounter,setLoopsDone,start,active,getMode," ..
        "getFirstMarkerId,getSecondMarkerId," ..
        "getFillType", "exact start sequence")
    equal(w.state.Mode, 4, "pickup and deliver")
    equal(w.state.FirstMarkerId, 8, "source")
    equal(w.state.SecondMarkerId, 70, "destination across hole")
    equal(w.state.FillType, 11, "fill")
    equal(#w.state.SelectedFillTypes, 1, "selected count")
    equal(w.state.SelectedFillTypes[1], 11, "selected fill")
    equal(w.state.LoopCounter, 2, "finite trips")
    equal(w.state.LoopsDone, 0, "fresh counter")
    equal(w.driver.poll(token()), "driving", "poll")
    w.active = false
    equal(w.driver.poll(token()), "ended", "inactive")
    Auto.tick(w.auto, nil, "player", 0)
    Auto.tick(w.auto, nil, "player", 3)
    equal(w.job.state, "open", "handed back")
    equal(w.stops, 0, "already inactive")
    restored(w)
end)

case("same mode still clears both automatic targets", function()
    local w = fixture()
    w.state.Mode = 4
    start(w)
    equal(w.state.AutomaticPickupTarget, false, "pickup")
    equal(w.state.AutomaticUnloadTarget, false, "unload")
end)

--- Verify the selection checks alongside the existing order checks.
case("missing fields and methods refuse without writes", function()
    local fields = {
        vehicle = { "spec_autodrive", "ad", "getIsAIActive", "stopAutoDrive" },
        spec = { "StartDriving", "GetAvailableDestinations", "MODE_PICKUPANDDELIVER" },
        state = { "isActive", "getMode", "setMode", "getFirstMarkerId", "getSecondMarkerId",
            "getFillType", "setFillType", "setSelectedFillTypes", "getLoopCounter", "setLoopCounter",
            "setLoopsDone", "setAutomaticPickupTarget", "setAutomaticUnloadTarget",
            "getStartHelper", "setStartHelper", "getSelectedFillTypes", "toggleFillTypeSelection" },
        engine = { "isServer", "fillType", "place" }, ad = { "stateModule" },
    }
    for object, names in pairs(fields) do -- bound: five fixture objects
        for _, name in ipairs(names) do -- bound: at most seventeen members per object
            local w = fixture()
            assert(w.driver.check(w.plan))
            w.ad = w.vehicle.ad
            w[object][name] = nil
            refused("", w.driver.check(w.plan))
            refused("check", w.driver.start(w.plan, token()))
            restored(w)
            assert(not table.concat(w.calls):find("set", 1, true), name)
            equal(w.starts + w.stops, 0, name)
        end
    end
end)

case("active vehicle AI and client refuse at check and again at start", function()
    for _, key in ipairs({ "active", "ai", "client" }) do -- bound: three availability changes
        local w = fixture()
        assert(w.driver.check(w.plan))
        if key == "client" then w.engine.isServer = false else w[key] = true end
        local why = key == "client" and "server" or "busy"
        refused(why, w.driver.start(w.plan, token()))
        assert(w.driver.stop(token()))
        refused(why, w.driver.check(w.plan))
        equal(w.starts + w.stops, 0, key)
        restored(w)
    end
end)

case("invalid trips cargo changed plans and missing claims cannot start", function()
    local w = fixture()
    for _, value in ipairs({ 0, -1, 1.5, math.huge, "1" }) do -- bound: five invalid counts and indices
        w.plan.trips = value
        refused("trip count", w.driver.check(w.plan))
        w.plan.trips, w.fill = 1, value
        refused("cargo", w.driver.check(w.plan))
    end
    w.fill = 11
    for _, key in ipairs({ "vehicle", "source", "destination", "cargo", "trips" }) do -- bound: five plan fields
        local old = w.plan[key]
        assert(w.driver.check(w.plan))
        w.plan[key] = nil
        refused("check", w.driver.start(w.plan, token()))
        w.plan[key] = old
        refused("check", w.driver.start(w.plan, token()))
    end
    assert(w.driver.check(w.plan))
    refused("token", w.driver.start(w.plan, {}))
    equal(w.starts, 0, "no start")
    restored(w)
end)

case("nearest markers include forty metres and break ties by lowest id", function()
    local w = fixture()
    w.markers[8].x = 40
    w.markers[4] = { id = 4, x = -24, z = 32, y = 1000 }
    w.markers[2] = { id = 2, x = 0, z = 210 }
    start(w)
    equal(w.state.FirstMarkerId, 4, "tie on level distance")
    equal(w.state.SecondMarkerId, 70, "nearest before id")
end)

case("missing distant or identical markers refuse", function()
    local w = fixture()
    w.markers[8].x = 40.01
    refused("loading marker", w.driver.check(w.plan))
    w.markers[8].x, w.markers[70] = 0, nil
    refused("unloading marker", w.driver.check(w.plan))
    w.destination = 10
    refused("same marker", w.driver.check(w.plan))
    w.destination = nil
    refused("position", w.driver.check(w.plan))
    restored(w)
end)

--- Verify the selection checks alongside the existing order checks.
case("ignored fill and every changed order refuse and stop immediately", function()
    for _, field in ipairs({ "ignore", "Mode", "FirstMarkerId", "SecondMarkerId", "FillType" }) do -- bound: five
        local w = fixture()
        if field == "ignore" then w.ignoreFill = true else w.change = field end
        assert(w.driver.check(w.plan))
        refused("order", w.driver.start(w.plan, token()))
        equal(w.active, false, field)
        local stops = w.ignoreFill and 0 or 1
        equal(w.stops, stops, "immediate stop")
        if w.ignoreFill then
            equal(w.starts, 0, "ignored fill must prevent start")
            restored(w)
        end
        assert(w.driver.stop(token()))
        equal(w.stops, stops, "no second stop")
    end
end)

case("no activation restores settings without stopping", function()
    local w = fixture()
    w.noStart = true
    assert(w.driver.check(w.plan))
    refused("order", w.driver.start(w.plan, token()))
    equal(w.stops, 0, "no active trip")
    restored(w)
end)

case("partial writes and publication errors remain recoverable by token", function()
    for _, name in ipairs({ "setLoopsDone", "start" }) do -- bound: before and after publication
        local w = fixture()
        assert(w.driver.check(w.plan))
        w.fault = name
        refused("AutoDrive call failed", w.driver.start(w.plan, token()))
        equal(w.active, name == "start", "published")
        assert(w.driver.stop(token()))
        equal(w.active, false, "cleaned up")
        restored(w)
    end
end)

case("foreign tokens cannot poll or stop and a check is single use", function()
    local w, t = fixture(), token()
    assert(w.driver.check(w.plan))
    assert(w.driver.start(w.plan, t))
    t.job, t.claimant, t.epoch = "other", "other", -1
    refused("running", w.driver.check(w.plan))
    refused("check", w.driver.start(w.plan, token()))
    local count = #w.calls
    for _, key in ipairs({ "job", "claimant", "epoch" }) do -- bound: three token fields
        local other = token()
        other[key] = "different"
        equal(w.driver.poll(other), "gone", key)
        equal(w.driver.stop(other), false, key)
    end
    equal(#w.calls, count, "no calls")
    assert(w.driver.stop(token()))
    equal(w.driver.poll(token()), "gone", "forgotten")
end)

case("a later player run survives settling and sixty seconds of ticks", function()
    local w = fixture()
    begin(w)
    w.active = false
    Auto.tick(w.auto, nil, "player", 0)
    local count = #w.calls
    w.active, w.state.Mode = true, 6
    equal(w.driver.poll(token()), "ended", "terminal observation")
    for _ = 1, 60 do -- bound: sixty one-second ticks
        Auto.tick(w.auto, nil, "player", 1)
    end
    equal(w.job.state, "open", "claim released")
    assert(w.driver.stop(token()))
    equal(#w.calls, count, "later run untouched")
    equal(w.starts, 1, "no restart")
    equal(w.stops, 0, "never stopped player")
    equal(w.active, true, "player driving")
end)

case("changed active order blocks and stops with the job open", function()
    for _, field in ipairs({ "Mode", "FirstMarkerId", "SecondMarkerId", "FillType" }) do -- bound: four order fields
        local w = fixture()
        begin(w)
        w.state[field] = 73
        equal(w.driver.poll(token()), "blocked", field)
        Auto.tick(w.auto, nil, "player", 0)
        equal(w.job.state, "open", "released")
        equal(w.stops, 1, "stopped")
        equal(w.state[field], 73, "player edit")
        equal(Auto.line(w.auto), "fae_auto_blocked", "reason")
    end
end)

case("takeover transfers first and clears start helper immediately before one stop", function()
    local w = fixture()
    begin(w)
    assert(Auto.toggle(w.auto, nil, "player", nil))
    equal(w.ownerAtStop, "player", "board first")
    assert(table.concat(w.calls, ","):find("setStartHelper,stop,active", 1, true), "guard before stop")
    equal(w.stops, 1, "single stop")
    restored(w)
end)

case("player loop counter and start helper changes survive stop", function()
    local w = fixture()
    w.state.StartHelper = false
    start(w)
    w.state.LoopCounter, w.state.StartHelper = 42, true
    assert(w.driver.stop(token()))
    equal(w.state.LoopCounter, 42, "player loops")
    equal(w.state.StartHelper, true, "player helper setting")
end)

case("failed stop retries until inactive and restoration faults are isolated", function()
    local w = fixture()
    begin(w)
    w.stuck = true
    assert(Auto.toggle(w.auto, nil, "player", nil))
    equal(Auto.vehicle(w.auto), w.vehicle, "retry pending")
    equal(w.warning, "FAE: helper stop failed, retrying", "warning")
    w.stuck, w.fault = false, "setMode"
    Auto.tick(w.auto, nil, "player", 1)
    equal(w.stops, 2, "retried")
    equal(w.state.LoopCounter, 9, "remaining fields restored")
    equal(Auto.vehicle(w.auto), nil, "released")
end)

case("unknown activity cannot authorize a stop", function()
    local w = fixture()
    start(w)
    w.active = nil
    equal(w.driver.poll(token()), "blocked", "unreadable activity")
    equal(w.driver.stop(token()), false, "cannot confirm")
    equal(w.stops, 0, "no blind stop")
    w.active = true
    assert(w.driver.stop(token()))
end)

case("opaque check poll and stop errors stay guarded", function()
    local w = fixture()
    w.fault = "markers"
    refused("AutoDrive call failed", w.driver.check(w.plan))
    w.fault = nil
    start(w)
    w.fault = "active"
    equal(w.driver.poll(token()), "blocked", "failed read")
    equal(w.driver.stop(token()), false, "failed stop read")
    w.fault = "stop"
    equal(w.driver.stop(token()), false, "failed stop")
    w.fault = nil
    assert(w.driver.stop(token()))
end)

Spec.run()

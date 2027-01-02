-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Strict game objects expose only the documented helper calls and fields.
dofile(arg[1])
local Board = dofile(arg[2])
local H = dofile(arg[3])
local Cargo = dofile(arg[5])
local Helper = dofile(arg[4])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused

local function strict(fields)
    return setmetatable(fields, { __index = function(_, key) error("unknown field " .. key) end })
end

local function token()
    return { job = "j", claimant = "helper:native", epoch = 2 }
end

local function event(w, name)
    w.calls[#w.calls + 1] = name
    if w.fault == name then error(w.problem) end
end

local function parameter(w, name)
    local object = strict({})
    object[name] = function(self, value)
        equal(self, object, name .. " self")
        event(w, name)
        w.values[name] = value
    end
    return object
end

local function makeJob(w)
    local job = strict({
        vehicleParameter = parameter(w, "setVehicle"),
        loadingStationParameter = parameter(w, "setLoadingStation"),
        unloadingStationParameter = parameter(w, "setUnloadingStation"),
        fillTypeParameter = parameter(w, "setFillTypeIndex"),
        loopingParameter = parameter(w, "setIsLooping"),
    })
    function job:getIsAvailableForVehicle(vehicle)
        equal(self, job, "available self")
        equal(vehicle, w.vehicle, "available vehicle")
        event(w, "available")
        return w.available
    end
    function job:applyCurrentState(vehicle, mission, farm, direct)
        equal(self, job, "apply self")
        equal(vehicle, w.vehicle, "vehicle")
        equal(mission, w.mission, "mission")
        equal(farm, 7, "farm")
        equal(direct, false, "direct")
        event(w, "apply")
    end
    function job:setValues()
        equal(self, job, "values self")
        event(w, "values")
    end
    function job:validate(farm)
        equal(self, job, "validate self")
        equal(farm, 7, "validate farm")
        event(w, "validate")
        return w.valid, w.message
    end
    return job
end

local function makeSystem(w)
    local system = strict({ activeJobs = {} })
    function system:startJob(job, farm)
        equal(self, system, "start self")
        equal(job, w.expectedJob or w.job, "start job")
        equal(farm, 7, "start farm")
        w.starts = w.starts + 1
        if not w.delay then
            self.activeJobs = { strict({}), job }
            w.active = true
        end
        event(w, "start")
        return w.startResult
    end
    function system:stopJob(job, message)
        equal(self, system, "stop self")
        equal(job, w.expectedJob or w.job, "stop job")
        equal(message, w.stopMessage, "stop message")
        event(w, "stop")
        w.stops = w.stops + 1
        -- Removal happens on a later update. A second stop must still do nothing.
    end
    return system
end

local function makeTypes(w)
    local types = strict({})
    function types:getJobTypeIndexByName(name)
        equal(self, types, "types self")
        if name == "DELIVER" and w.deliver then
            event(w, "deliverType")
            return w.deliverIndex
        end
        equal(name, "LOAD_AND_DELIVER", "type name")
        event(w, "type")
        return w.index
    end
    function types:createJob(index)
        equal(self, types, "create self")
        event(w, "create")
        if index == 3 then return w.job end
        if index == 4 and not w.noJob then return w.deliver end
    end
    return types
end

local function fixture()
    local w = { calls = {}, values = {}, available = true, valid = true, index = 3, cargo = 11, time = 20,
        active = false, canStart = true, limit = false, starts = 0, stops = 0, farm = 7, mission = strict({}),
        loading = strict({}), unloading = strict({}), stopMessage = strict({}), message = "no route" }
    w.problem = setmetatable({}, { __tostring = function() w.converted = true error("unsafe conversion") end })
    w.vehicle = strict({
        getIsAIActive = function(self)
            equal(self, w.vehicle, "active self")
            event(w, "active")
            return w.active
        end,
        getCanStartAIVehicle = function(self)
            equal(self, w.vehicle, "can start self")
            event(w, "canStart")
            return w.canStart
        end,
    })
    w.job = makeJob(w)
    w.engine = strict({
        system = makeSystem(w), types = makeTypes(w), mission = w.mission, isServer = true,
        farmId = function() event(w, "farm") return w.farm end,
        stopMessage = function() event(w, "message") return w.stopMessage end,
        fillType = function(name)
            equal(name, "WHEAT", "cargo name")
            event(w, "cargo")
            return w.cargo
        end,
        station = function(kind, id)
            equal(id, kind == "loading" and "a" or "b", "station id")
            event(w, kind)
            return w[kind]
        end,
        limitReached = function() event(w, "limit") return w.limit end,
        now = function() event(w, "now") return w.time end,
    })
    w.plan = { vehicle = w.vehicle, source = "a", destination = "b", cargo = "WHEAT", trips = 1 }
    w.driver = Helper.new(w.engine)
    return w
end

--- A trailer has one unloadable unit. Its contents can change between checks.
local function trailer(level, index)
    return {
        getDischargeNodeByIndex = function(_, i) if i == 1 then return { fillUnitIndex = 1 } end end,
        getFillUnitFillLevel = function() return level end,
        getFillUnitFillType = function() return index end,
    }
end

--- Supply a fully counted load and let the native adapter check the current chain through GameCargo.
local function loaded()
    local w = fixture()
    w.trailers = { trailer(25, 11) }
    w.engine.canDeliver = Cargo.canDeliver
    -- Return a fresh chain on every check.
    function w.vehicle:getChildVehicles() return w.trailers end
    -- This tractor has no discharge nodes.
    function w.vehicle:getDischargeNodeByIndex() return nil end
    w.plan.aboard, w.plan.trips, w.plan.covered = 25, 3, true
    w.valid, w.message = false, "Loading station is empty!"
    w.deliverIndex, w.deliver = 4, makeJob(w)
    w.deliver.loadingStationParameter, w.deliver.fillTypeParameter = nil, nil
    function w.deliver:validate(farm)
        equal(self, w.deliver, "deliver self")
        equal(farm, 7, "deliver farm")
        event(w, "deliverValidate")
        return not w.rejectDeliver, "destination refused"
    end
    w.logs = {}
    w.engine.log = function(line) w.logs[#w.logs + 1] = line end
    return w
end

local function start(w)
    assert(w.driver.check(w.plan))
    assert(w.driver.start(w.plan, token()))
end

--- A partial share cannot authorise emptying the trailer, even when all of it is wheat.
case("uncounted wheat keeps the loading refusal and prevents delivery", function()
    local w = loaded()
    w.trailers[1] = trailer(50, 11)
    w.plan.aboard, w.plan.covered = 40, false
    local ok, detail, message = w.driver.check(w.plan)
    refused(w.message, ok, detail)
    equal(message, w.message, "original player message")
    equal(w.calls[#w.calls], "validate", "no delivery job created")
    w.plan.covered = nil
    refused(w.message, w.driver.check(w.plan))
    equal(w.calls[#w.calls], "validate", "no delivery without coverage")
    w.plan.covered, w.valid = false, true
    start(w)
    equal(w.starts, 1, "ordinary loading still starts")
    equal(w.values.setIsLooping, true, "ordinary loading still loops")
end)

--- Do not reuse the previous successful check when a trailer has changed.
case("delivery refuses an empty second trailer", function()
    local w = loaded()
    assert(w.driver.check(w.plan))
    w.trailers[2] = trailer(0, 11)
    refused(w.message, w.driver.check(w.plan))
    equal(w.calls[#w.calls], "validate", "no delivery for empty unit")
    refused("check", w.driver.start(w.plan, token()))
end)

--- A second crop cannot be sent to the job destination.
case("delivery refuses a second crop", function()
    local w = loaded()
    w.trailers[2] = trailer(12, 12)
    refused(w.message, w.driver.check(w.plan))
    equal(w.calls[#w.calls], "validate", "no delivery for mixed chain")
end)

--- A missing or unreadable node cannot authorise fallback.
case("delivery needs a complete reading", function()
    local w = loaded()
    -- Simulate a game read failure after a good first trailer.
    w.trailers[2] = { getDischargeNodeByIndex = function() error("unavailable") end }
    local ok, detail, message = w.driver.check(w.plan)
    refused(w.message, ok, detail)
    equal(message, w.message, "original refusal")
    w.trailers = {}
    refused(w.message, w.driver.check(w.plan))
    w.engine.canDeliver = nil
    refused(w.message, w.driver.check(w.plan))
end)

--- A fuel tank does not discharge through a trailer node.
case("delivery ignores tractor fuel", function()
    local w = loaded()
    w.trailers[2] = w.vehicle
    -- Fuel reads must be unnecessary.
    function w.vehicle:getFillUnitFillType() return 99 end
    -- A full fuel tank is not a second crop.
    function w.vehicle:getFillUnitFillLevel() return 100 end
    equal(w.driver.check(w.plan), true, "delivery with fuel")
    equal(w.calls[#w.calls], "deliverValidate", "one delivery validated")
end)

case("only a refused load with cargo aboard starts a single delivery", function()
    local w = loaded()
    w.expectedJob = w.deliver
    equal(w.driver.check(w.plan), true, "delivery accepted")
    equal(table.concat(w.calls, ",", 18), "validate,deliverType,create,available,apply,setVehicle," ..
        "setUnloadingStation,setIsLooping,values,deliverValidate", "load first then delivery once")
    equal(w.values.setVehicle, w.vehicle, "delivery vehicle")
    equal(w.values.setUnloadingStation, w.unloading, "delivery destination")
    equal(w.values.setIsLooping, false, "one trip despite remaining work")
    equal(#w.logs, 0, "no log before start")
    assert(w.driver.start(w.plan, token()))
    equal(w.driver.poll(token()), "driving", "delivery active")
    assert(w.driver.stop(token()))
    equal(w.starts, 1, "one start")
    equal(w.stops, 1, "one stop")
    equal(#w.logs, 1, "logged once")
    equal(w.logs[1], "BullShift: native helper delivers the cargo aboard, loading was refused: " .. w.message, "reason")
    w = loaded()
    w.expectedJob = w.deliver
    assert(w.driver.check(w.plan))
    w.plan.aboard = 0
    refused("plan needs a check", w.driver.start(w.plan, token()))
    equal(w.starts, 0, "changed cargo needs another check")
    equal(#w.logs, 0, "no log for changed plan")
end)

case("delivery works without a looping parameter", function()
    local w = loaded()
    setmetatable(w.deliver, nil)
    w.deliver.loopingParameter, w.expectedJob = nil, w.deliver
    w.plan.aboard = 0.1
    equal(w.driver.check(w.plan), true, "positive fraction")
    assert(w.driver.start(w.plan, token()))
    equal(w.starts, 1, "one delivery")
end)

case("zero or unknown cargo cannot trigger delivery", function()
    for _, amount in ipairs({ 0, false, -1, "25", 0 / 0, math.huge }) do -- bound: six invalid or empty loads
        local w = loaded()
        w.plan.aboard = amount or nil
        refused(w.message, w.driver.check(w.plan))
        equal(w.calls[#w.calls], "validate", "no second job")
    end
end)

case("accepted loading and failed preparation never try delivery", function()
    local w = loaded()
    w.valid = true
    assert(w.driver.check(w.plan))
    equal(w.calls[#w.calls], "validate", "accepted loading")
    equal(w.values.setIsLooping, true, "load still loops")
    w.fault = "validate"
    refused("helper call failed", w.driver.check(w.plan))
    equal(w.calls[#w.calls], "validate", "raised instead of refusing")
    w.loading = nil
    refused("missing loading station", w.driver.check(w.plan))
    equal(w.calls[#w.calls], "loading", "no validation")
end)

case("failed delivery checks preserve the loading refusal", function()
    local rows = {
        { "rejectDeliver", true, "deliverValidate" }, { "deliverIndex", nil, "deliverType" },
        { "noJob", true, "create" }, { "fault", "deliverValidate", "deliverValidate" },
    }
    for _, row in ipairs(rows) do -- bound: four fallback failures
        local w = loaded()
        w[row[1]] = row[2]
        local ok, detail, message = w.driver.check(w.plan)
        refused(w.message, ok, detail)
        equal(message, w.message, "original player message")
        equal(w.calls[#w.calls], row[3], "delivery attempted")
        equal(w.converted, nil, "opaque error stayed private")
        refused("check", w.driver.start(w.plan, token()))
        equal(#w.logs, 0, "no success log")
    end
end)

case("native prepares validates and starts in order with the requested values", function()
    equal(BullShiftHelperDriver, Helper, "global")
    local w = fixture()
    equal(w.driver.name, "native", "driver")
    equal(#w.calls, 0, "construction does not read the engine")
    equal(w.driver.poll(token()), "gone", "before start")
    assert(w.driver.stop(token()))
    refused("check", w.driver.start(w.plan, token()))
    assert(w.driver.check(w.plan))
    equal(w.starts, 0, "check only")
    equal(table.concat(w.calls, ","), "limit,active,canStart,type,create,available,farm,apply,loading,unloading," ..
        "cargo,setVehicle,setLoadingStation,setUnloadingStation,setFillTypeIndex,setIsLooping,values,validate",
        "preparation order")
    equal(w.values.setVehicle, w.vehicle, "vehicle")
    equal(w.values.setLoadingStation, w.loading, "loading")
    equal(w.values.setUnloadingStation, w.unloading, "unloading")
    equal(w.values.setFillTypeIndex, 11, "fill index")
    equal(w.values.setIsLooping, false, "single trip")
    assert(w.driver.start(w.plan, token()))
    equal(w.calls[#w.calls], "start", "start last")
    equal(w.starts, 1, "started once")
    refused("running", w.driver.check(w.plan))
    refused("check", w.driver.start(w.plan, token()))
    equal(w.starts, 1, "cannot start twice")
    equal(w.driver.poll(token()), "driving", "running")
end)

case("only repeat trips loop", function()
    local w = fixture()
    w.plan.trips = 0
    refused("trip count", w.driver.check(w.plan))
    w.plan.trips = 1.5
    refused("trip count", w.driver.check(w.plan))
    w.plan.trips = 2
    start(w)
    equal(w.values.setIsLooping, true, "second trip required")
end)

case("preflight refusals cannot start even after an earlier valid check", function()
    local rows = {
        { "index", nil, "missing job type" }, { "index", 99, "unknown job type" },
        { "loading", nil, "missing loading station" }, { "unloading", nil, "missing unloading station" },
        { "cargo", nil, "unknown cargo" }, { "cargo", 0, "unknown cargo" },
        { "valid", false, "no route" }, { "available", false, "unavailable" },
        { "limit", true, "limit reached" }, { "active", true, "busy" },
        { "canStart", false, "cannot start" }, { "farm", nil, "missing farm" },
    }
    for _, row in ipairs(rows) do -- bound: twelve refusal fixtures
        local w = fixture()
        assert(w.driver.check(w.plan))
        w[row[1]] = row[2]
        refused(row[3], w.driver.check(w.plan))
        refused("check", w.driver.start(w.plan, token()))
        equal(w.starts, 0, row[1])
    end
    local w = fixture()
    w.valid, w.message = false, w.problem
    refused("invalid helper job", w.driver.check(w.plan))
    equal(w.converted, nil, "no message conversion")
end)

case("only validation text is a player message", function()
    local w = fixture()
    w.valid, w.message = false, "No route"
    local ok, detail, message = w.driver.check(w.plan)
    refused("No route", ok, detail)
    equal(message, "No route", "engine message")
    w.message = w.problem
    equal(select(3, w.driver.check(w.plan)), nil, "opaque message")
    w.limit = true
    equal(select(3, w.driver.check(w.plan)), nil, "internal diagnostic")
end)

case("client cannot check or start even if server status changed", function()
    local w = fixture()
    w.engine.isServer = false
    refused("server", w.driver.check(w.plan))
    equal(#w.calls, 0, "no client calls")
    w.engine.isServer = true
    assert(w.driver.check(w.plan))
    w.engine.isServer = false
    refused("server", w.driver.start(w.plan, token()))
    equal(w.starts, 0, "no client start")
end)

case("start refuses changed plan vehicle eligibility farm or missing token", function()
    local rows = {
        { function(w) w.plan.trips = 2 end, "check" },
        { function(w) w.active = true end, "busy" },
        { function(w) w.limit = true end, "limit" },
        { function(w) w.canStart = false end, "cannot start" },
        { function(w) w.farm = 8 end, "farm changed" },
        { function(_, t) t.epoch = nil end, "token" },
    }
    for _, row in ipairs(rows) do -- bound: six changes after validation
        local w, t = fixture(), token()
        assert(w.driver.check(w.plan))
        row[1](w, t)
        refused(row[2], w.driver.start(w.plan, t))
        equal(w.starts, 0, "start refused")
        assert(w.driver.stop(t))
    end
end)

case("each preparation call can raise an opaque error without escaping", function()
    local calls = { "limit", "active", "canStart", "type", "create", "available", "farm", "apply",
        "loading", "unloading", "cargo", "setVehicle", "setLoadingStation", "setUnloadingStation",
        "setFillTypeIndex", "setIsLooping", "values", "validate" }
    for _, name in ipairs(calls) do -- bound: eighteen preparation calls
        local w = fixture()
        w.fault = name
        refused("helper call failed", w.driver.check(w.plan))
        equal(w.calls[#w.calls], name, "raised where expected")
        equal(w.starts, 0, "no start")
        equal(w.converted, nil, "no conversion")
    end
    local w = fixture()
    w.job.fillTypeParameter = nil
    refused("unknown field fillTypeParameter", w.driver.check(w.plan))
    refused("", Helper.new(nil).check(w.plan))
end)

case("failed start remains stoppable if already published", function()
    local faults = { "limit", "active", "canStart", "farm", "now", "start", "refusal" }
    for _, name in ipairs(faults) do -- bound: six start calls and one explicit refusal
        local w = fixture()
        assert(w.driver.check(w.plan))
        w.fault = name
        if name == "refusal" then w.startResult = false end
        refused(name == "refusal" and "start refused" or "helper call failed", w.driver.start(w.plan, token()))
        equal(w.converted, nil, "no conversion")
        assert(w.driver.stop(token()))
        equal(w.stops, (name == "start" or name == "refusal") and 1 or 0, "stop published job only")
    end
end)

case("rollback restores the player while a published native job needs a retry", function()
    local w, board = fixture(), Board.new()
    local job = assert(Board.add(board, { id = "j", source = "Farm", destination = "Mill",
        cargo = "WHEAT", quantity = 100 }))
    local epoch = assert(Board.claim(board, job.id, "player"))
    local warnings = 0
    local h = assert(H.new(board, { log = function() warnings = warnings + 1 end }))
    assert(H.register(h, w.driver))
    w.startResult, w.fault = false, "stop"
    local result, why, returned = H.begin(h, job.id, "player", epoch, "native", w.plan)
    refused("bullshift_auto_start", result, why)
    equal(returned, 3, "new epoch")
    equal(job.claimant, "player", "rights restored despite failed stop")
    equal(job.claimEpoch, returned, "returned epoch")
    equal(H.tick(h), "stopping", "cleanup pending")
    equal(warnings, 1, "one warning")
    refused("bullshift_auto_busy", H.begin(h, job.id, "player", returned, "native", w.plan))
    w.fault = nil
    equal(H.tick(h), "idle", "cleaned up")
    equal(w.stops, 1, "stopped once")
    equal(w.starts, 1, "never restarted")
end)

case("a malformed active list cannot acknowledge a stop", function()
    local w = fixture()
    start(w)
    local jobs = w.engine.system.activeJobs
    w.engine.system.activeJobs = ""
    equal(w.driver.stop(token()), false, "invalid list")
    w.engine.system.activeJobs = jobs
    assert(w.driver.stop(token()))
    equal(w.stops, 1, "retry retained the job")
end)

case("the initial window expires at two seconds and closes on activation", function()
    local w = fixture()
    w.delay = true
    start(w)
    w.time = 21.999
    equal(w.driver.poll(token()), "driving", "waiting for publication")
    w.time = 22
    equal(w.driver.poll(token()), "ended", "publication timeout")
    assert(w.driver.stop(token()))
    equal(w.stops, 0, "nothing active")
    w = fixture()
    start(w)
    w.active = false
    equal(w.driver.poll(token()), "driving", "waiting for vehicle")
    w.active = true
    equal(w.driver.poll(token()), "driving", "activated")
    w.active = false
    equal(w.driver.poll(token()), "ended", "immediate loss after activation")
    assert(w.driver.stop(token()))
    equal(w.stops, 1, "still listed")
end)

case("both exact active job and active vehicle are required", function()
    local w = fixture()
    start(w)
    w.time = 23
    equal(w.driver.poll(token()), "driving", "listed and active")
    w.active = false
    equal(w.driver.poll(token()), "ended", "inactive vehicle")
    w.active = true
    w.engine.system.activeJobs = { strict({}) }
    equal(w.driver.poll(token()), "ended", "other helper only")
    assert(w.driver.stop(token()))
    equal(w.stops, 0, "other job untouched")
end)

case("copied token checks all fields and foreign calls change nothing", function()
    local w, t = fixture(), token()
    assert(w.driver.check(w.plan))
    assert(w.driver.start(w.plan, t))
    t.job, t.claimant, t.epoch = "changed", "bad", 0
    local count = #w.calls
    for _, key in ipairs({ "job", "claimant", "epoch" }) do -- bound: three token fields
        local other = token()
        other[key] = "other"
        equal(w.driver.poll(other), "gone", key)
        equal(w.driver.stop(other), false, key)
        equal(w.stops, 0, "no stop")
        equal(#w.calls, count, "no engine calls")
    end
    equal(w.driver.poll(token()), "driving", "original still live")
    assert(w.driver.stop(token()))
    assert(w.driver.stop(token()))
    equal(w.stops, 1, "idempotent before removal")
    equal(w.driver.poll(token()), "gone", "forgotten")
end)

case("failed poll and stop reads keep the job available for cleanup", function()
    local w = fixture()
    start(w)
    w.active = false
    for _, name in ipairs({ "active", "now" }) do -- bound: two poll calls
        w.fault = name
        local state, why = w.driver.poll(token())
        equal(state, "blocked", name)
        equal(why, "helper call failed", "safe reason")
    end
    local jobs = w.engine.system.activeJobs
    w.engine.system.activeJobs = nil
    equal(w.driver.poll(token()), "blocked", "field access")
    equal(w.driver.stop(token()), false, "active list unavailable")
    w.engine.system.activeJobs = jobs
    for _, name in ipairs({ "message", "stop" }) do -- bound: two stop calls
        w.fault = name
        local stopped, why = w.driver.stop(token())
        equal(stopped, false, name)
        equal(why, "helper call failed", "safe reason")
    end
    equal(w.converted, nil, "no conversion")
    w.fault = nil
    assert(w.driver.stop(token()))
    equal(w.stops, 1, "cleanup succeeded")
end)

Spec.run()

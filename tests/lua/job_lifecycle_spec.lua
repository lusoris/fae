-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/fae/JobLifecycle.lua, run outside the game.
-- usage: lua5.1 job_lifecycle_spec.lua <path to JobLifecycle.lua>
-- Prints one line per failed case and a final "ok <n>" or "failed <k> of <n>"; exits 1 on any failure.

local modulePath = arg[1]
local Jobs = dofile(modulePath)

local cases = {}
local function case(name, body)
    cases[#cases + 1] = { name = name, body = body }
end

local function expectEqual(actual, expected, what)
    if actual ~= expected then
        error(what .. ": expected " .. tostring(expected) .. ", got " .. tostring(actual), 2)
    end
end

--- Expect a refusal: nil result plus a reason containing the given text.
local function expectRefused(fragment, result, reason)
    if result ~= nil then
        error("expected a refusal, got " .. tostring(result), 2)
    end
    if type(reason) ~= "string" or not string.find(reason, fragment, 1, true) then
        error("refusal reason " .. tostring(reason) .. " lacks " .. fragment, 2)
    end
end

local function spec(overrides)
    local fields = { id = "job-1", source = "silo-north", destination = "mill-east", cargo = "WHEAT", quantity = 18000 }
    for key, value in pairs(overrides or {}) do -- bound: override keys
        fields[key] = value
    end
    return fields
end

local function newJob(overrides)
    local job = assert(Jobs.new(spec(overrides)))
    return job
end

local function claimedJob(claimant)
    local job = newJob()
    local epoch = assert(Jobs.claim(job, claimant or "player-1"))
    return job, epoch
end

local function activeJob()
    local job, epoch = claimedJob()
    assert(Jobs.start(job, "player-1", epoch))
    return job, epoch
end

case("new job is open, unclaimed, epoch zero", function()
    local job = newJob()
    expectEqual(job.state, Jobs.OPEN, "state")
    expectEqual(job.claimant, nil, "claimant")
    expectEqual(job.claimEpoch, 0, "epoch")
    expectEqual(job.quantity, 18000, "quantity")
end)

case("new refuses a non-table and nil", function()
    expectRefused("must be a table", Jobs.new("job-1"))
    expectRefused("must be a table", Jobs.new(nil))
end)

case("new refuses each text field left out", function()
    for _, name in ipairs({ "id", "source", "destination", "cargo" }) do -- bound: four fields
        local fields = spec()
        fields[name] = nil
        expectRefused("job field " .. name, Jobs.new(fields))
    end
end)

case("new refuses each missing or empty text field", function()
    for _, name in ipairs({ "id", "source", "destination", "cargo" }) do -- bound: four fields
        expectRefused("job field " .. name, Jobs.new(spec({ [name] = "" })))
        expectRefused("job field " .. name, Jobs.new(spec({ [name] = 7 })))
    end
end)

case("new refuses zero, negative, NaN, infinite and text quantities", function()
    for _, bad in ipairs({ 0, -1, 0 / 0, math.huge, -math.huge, "18000" }) do -- bound: six values
        expectRefused("quantity", Jobs.new(spec({ quantity = bad })))
    end
end)

case("new accepts the smallest positive and a fractional quantity", function()
    expectEqual(newJob({ quantity = 1e-9 }).quantity, 1e-9, "tiny quantity")
    expectEqual(newJob({ quantity = 0.5 }).quantity, 0.5, "fractional quantity")
end)

case("claim binds one claimant and returns epoch one", function()
    local job, epoch = claimedJob("player-1")
    expectEqual(epoch, 1, "epoch")
    expectEqual(job.state, Jobs.CLAIMED, "state")
    expectEqual(job.claimant, "player-1", "claimant")
end)

case("claim race: a second claimant is denied and the first keeps the job", function()
    local job = claimedJob("player-1")
    expectRefused("is claimed", Jobs.claim(job, "player-2"))
    expectEqual(job.claimant, "player-1", "claimant")
    expectEqual(job.claimEpoch, 1, "epoch")
end)

case("claim refuses an empty or missing claimant", function()
    local job = newJob()
    expectRefused("claimant must be", Jobs.claim(job, ""))
    expectRefused("claimant must be", Jobs.claim(job, nil))
    expectEqual(job.state, Jobs.OPEN, "state")
end)

case("start, then finish, by the holder", function()
    local job, epoch = claimedJob()
    expectEqual(Jobs.start(job, "player-1", epoch), true, "start")
    expectEqual(job.state, Jobs.ACTIVE, "state after start")
    expectEqual(Jobs.finish(job, "player-1", epoch), true, "finish")
    expectEqual(job.state, Jobs.FINISHED, "state after finish")
end)

case("another claimant cannot start, finish, cancel or hand back", function()
    local job, epoch = claimedJob("player-1")
    expectRefused("not player-2", Jobs.start(job, "player-2", epoch))
    expectRefused("not player-2", Jobs.cancel(job, "player-2", epoch))
    expectRefused("not player-2", Jobs.handBack(job, "player-2", epoch))
    assert(Jobs.start(job, "player-1", epoch))
    expectRefused("not player-2", Jobs.finish(job, "player-2", epoch))
    expectEqual(job.state, Jobs.ACTIVE, "state")
end)

case("finish needs an active job", function()
    local job, epoch = claimedJob()
    expectRefused("finish is not allowed", Jobs.finish(job, "player-1", epoch))
    expectEqual(job.state, Jobs.CLAIMED, "state")
end)

case("start needs a claimed job", function()
    local job = newJob()
    expectRefused("start is not allowed", Jobs.start(job, "player-1", 0))
    local active, epoch = activeJob()
    expectRefused("start is not allowed", Jobs.start(active, "player-1", epoch))
end)

case("cancel returns a claimed job to the board and records why", function()
    local job, epoch = claimedJob()
    expectEqual(Jobs.cancel(job, "player-1", epoch), true, "cancel")
    expectEqual(job.state, Jobs.OPEN, "state")
    expectEqual(job.claimant, nil, "claimant")
    expectEqual(job.releaseReason, "cancel", "release reason")
end)

case("hand back returns an active job to the board and records why", function()
    local job, epoch = activeJob()
    expectEqual(Jobs.handBack(job, "player-1", epoch), true, "hand back")
    expectEqual(job.state, Jobs.OPEN, "state")
    expectEqual(job.claimant, nil, "claimant")
    expectEqual(job.releaseReason, "handBack", "release reason")
end)

case("cancel works from active and hand back from claimed", function()
    local active, activeEpoch = activeJob()
    expectEqual(Jobs.cancel(active, "player-1", activeEpoch), true, "cancel active")
    expectEqual(active.releaseReason, "cancel", "cancel reason")
    local claimed, claimedEpoch = claimedJob()
    expectEqual(Jobs.handBack(claimed, "player-1", claimedEpoch), true, "hand back claimed")
    expectEqual(claimed.claimant, nil, "claimant")
    expectEqual(claimed.releaseReason, "handBack", "hand back reason")
end)

case("cancel and hand back are refused on open and finished jobs", function()
    local open = newJob()
    expectRefused("cancel is not allowed", Jobs.cancel(open, nil, 0))
    expectRefused("handBack is not allowed", Jobs.handBack(open, nil, 0))
    local finished, epoch = activeJob()
    assert(Jobs.finish(finished, "player-1", epoch))
    expectRefused("cancel is not allowed", Jobs.cancel(finished, "player-1", epoch))
    expectRefused("handBack is not allowed", Jobs.handBack(finished, "player-1", epoch))
    expectRefused("claim is not allowed", Jobs.claim(finished, "player-2"))
end)

case("fresh handback: the old holder's epoch is stale after a new claim, so nothing resumes", function()
    local job, oldEpoch = activeJob()
    assert(Jobs.handBack(job, "player-1", oldEpoch))
    local newEpoch = assert(Jobs.claim(job, "player-1"))
    expectEqual(newEpoch, oldEpoch + 1, "new epoch")
    expectRefused("is stale", Jobs.start(job, "player-1", oldEpoch))
    expectEqual(job.state, Jobs.CLAIMED, "state")
    expectEqual(Jobs.start(job, "player-1", newEpoch), true, "start with the new epoch")
end)

case("a new claim clears the previous release reason", function()
    local job, epoch = claimedJob()
    assert(Jobs.cancel(job, "player-1", epoch))
    assert(Jobs.claim(job, "player-2"))
    expectEqual(job.releaseReason, nil, "release reason")
end)

case("identity, route, cargo and quantity survive every transition", function()
    local job, epoch = activeJob()
    assert(Jobs.handBack(job, "player-1", epoch))
    epoch = assert(Jobs.claim(job, "automation-1"))
    assert(Jobs.start(job, "automation-1", epoch))
    assert(Jobs.finish(job, "automation-1", epoch))
    expectEqual(job.id, "job-1", "id")
    expectEqual(job.source, "silo-north", "source")
    expectEqual(job.destination, "mill-east", "destination")
    expectEqual(job.cargo, "WHEAT", "cargo")
    expectEqual(job.quantity, 18000, "quantity")
end)

case("no function raises on bad input", function()
    local job = newJob()
    for _, call in ipairs({
        function() return Jobs.claim(job, {}) end,
        function() return Jobs.start(job, nil, nil) end,
        function() return Jobs.fromRecord(nil) end,
        function() return Jobs.fromRecord({}) end,
    }) do -- bound: four calls
        local ok, message = pcall(call)
        expectEqual(ok, true, "pcall " .. tostring(message))
    end
end)

--- Expect every job function to refuse a value that is not a job.
local function expectNotAJob(bad)
    expectRefused("job must", Jobs.claim(bad, "player-1"))
    expectRefused("job must", Jobs.start(bad, "player-1", 1))
    expectRefused("job must", Jobs.finish(bad, "player-1", 1))
    expectRefused("job must", Jobs.cancel(bad, "player-1", 1))
    expectRefused("job must", Jobs.handBack(bad, "player-1", 1))
    expectRefused("job must", Jobs.toRecord(bad))
end

case("no function raises when handed nil instead of a job", function()
    expectNotAJob(nil) -- outside the list below: ipairs stops at a nil element
end)

case("no function raises when handed something that is not a job", function()
    for _, bad in ipairs({ 42, "job-1", {}, { id = "j", state = "paused", claimEpoch = 0 },
        { id = "j", state = "open", claimEpoch = -1 } }) do -- bound: five values
        expectNotAJob(bad)
    end
end)

case("a claim at MAX_EPOCH is refused and changes nothing", function()
    local job = newJob()
    job.claimEpoch, job.releaseReason = Jobs.MAX_EPOCH, "cancel"
    expectRefused("used up", Jobs.claim(job, "player-1"))
    expectEqual(job.state, Jobs.OPEN, "state")
    expectEqual(job.claimant, nil, "claimant")
    expectEqual(job.claimEpoch, Jobs.MAX_EPOCH, "epoch")
end)

case("the last epoch below the bound can still be claimed and differs from the one before", function()
    local job = newJob()
    job.claimEpoch, job.releaseReason = Jobs.MAX_EPOCH - 1, "handBack"
    local epoch = assert(Jobs.claim(job, "player-1"))
    expectEqual(epoch, Jobs.MAX_EPOCH, "epoch")
    expectEqual(epoch ~= Jobs.MAX_EPOCH - 1, true, "new epoch")
end)

case("save and load round trip for every state", function()
    local open = newJob()
    local claimed = claimedJob()
    local active = activeJob()
    local finished, epoch = activeJob()
    assert(Jobs.finish(finished, "player-1", epoch))
    for _, job in ipairs({ open, claimed, active, finished }) do -- bound: four jobs
        local loaded = assert(Jobs.fromRecord(Jobs.toRecord(job)))
        for _, name in ipairs({ "id", "source", "destination", "cargo", "quantity", "state", "claimant",
            "claimEpoch", "releaseReason" }) do -- bound: nine fields
            expectEqual(loaded[name], job[name], job.state .. " " .. name)
        end
    end
end)

case("a loaded job keeps its claim: the holder resumes only with the saved epoch", function()
    local job, epoch = claimedJob("player-1")
    local loaded = assert(Jobs.fromRecord(Jobs.toRecord(job)))
    expectRefused("is stale", Jobs.start(loaded, "player-1", epoch - 1))
    expectEqual(Jobs.start(loaded, "player-1", epoch), true, "start after load")
end)

case("fromRecord copies the record", function()
    local record = Jobs.toRecord(newJob())
    local loaded = assert(Jobs.fromRecord(record))
    record.state = Jobs.FINISHED
    expectEqual(loaded.state, Jobs.OPEN, "state")
end)

case("fromRecord refuses records that break the lifecycle", function()
    local base = Jobs.toRecord(claimedJob())
    local NONE = {} -- removes the field: a nil in a table constructor sets nothing
    local function broken(changes)
        local record = {}
        for key, value in pairs(base) do -- bound: record fields
            record[key] = value
        end
        for key, value in pairs(changes) do -- bound: change keys
            if value == NONE then
                record[key] = nil
            else
                record[key] = value
            end
        end
        return Jobs.fromRecord(record)
    end
    expectRefused("is unknown", broken({ state = "paused" }))
    expectRefused("claimant must be set", broken({ claimant = false }))
    expectRefused("claimant must be set", broken({ claimant = NONE }))
    expectRefused("claim epoch above zero", broken({ claimEpoch = 0 }))
    expectRefused("whole number", broken({ claimEpoch = -1 }))
    expectRefused("whole number", broken({ claimEpoch = 1.5 }))
    expectRefused("whole number", broken({ claimEpoch = 0 / 0 }))
    expectRefused("releaseReason", broken({ releaseReason = "cancel" }))
    expectRefused("claimant must be set", broken({ state = Jobs.OPEN }))
    expectRefused("claimant must be set", broken({ state = Jobs.FINISHED, claimant = false }))
    expectRefused("releaseReason", broken({ state = Jobs.OPEN, claimant = NONE, releaseReason = "timeout" }))
    for _, bad in ipairs({ false, "", 1 }) do -- bound: three values
        expectRefused("claimant must be set", broken({ state = Jobs.OPEN, claimant = bad, releaseReason = "cancel" }))
    end
    local unclaimedRelease = { state = Jobs.OPEN, claimant = NONE, claimEpoch = 0, releaseReason = "cancel" }
    expectRefused("claimed before", broken(unclaimedRelease))
    expectRefused("claimed before", broken({ state = Jobs.OPEN, claimant = NONE, claimEpoch = 3 }))
    expectRefused("quantity", broken({ quantity = 0 }))
    expectRefused("must not exceed", broken({ claimEpoch = 9007199254740992 }))
    expectRefused("must not exceed", broken({ state = Jobs.OPEN, claimant = NONE, claimEpoch = 2 ^ 60 }))
end)

case("fromRecord accepts an open job released by cancel", function()
    local job, epoch = claimedJob()
    assert(Jobs.cancel(job, "player-1", epoch))
    local loaded = assert(Jobs.fromRecord(Jobs.toRecord(job)))
    expectEqual(loaded.releaseReason, "cancel", "release reason")
    expectEqual(loaded.claimEpoch, 1, "epoch")
end)

case("fromRecord accepts an open job released by hand back", function()
    local job, epoch = activeJob()
    assert(Jobs.handBack(job, "player-1", epoch))
    local loaded = assert(Jobs.fromRecord(Jobs.toRecord(job)))
    expectEqual(loaded.releaseReason, "handBack", "release reason")
    expectEqual(loaded.claimant, nil, "claimant")
end)

case("toRecord returns a copy", function()
    local job = newJob()
    local record = assert(Jobs.toRecord(job))
    record.cargo = "BARLEY"
    expectEqual(job.cargo, "WHEAT", "job cargo")
end)

case("a table with a job's id, state and epoch but not its other fields is refused, not moved", function()
    local fake = { id = "j", state = Jobs.CLAIMED, claimEpoch = 0 }
    expectRefused("job must be a valid job", Jobs.start(fake, nil, 0))
    expectEqual(fake.state, Jobs.CLAIMED, "state")
    expectRefused("job must be a valid job", Jobs.toRecord({ id = "j", state = Jobs.OPEN, claimEpoch = 0 }))
end)

case("a table with a metatable or a value that raises when shown is refused, not raised", function()
    local raising = setmetatable({}, { __index = function() error("field read") end })
    local shown = setmetatable({}, { __tostring = function() error("shown") end })
    expectRefused("plain table", Jobs.new(raising))
    expectRefused("plain table", Jobs.fromRecord(raising))
    expectRefused("plain table", Jobs.new(setmetatable(spec(), {})))
    local record = assert(Jobs.toRecord(newJob()))
    record.state = shown
    expectRefused("job state a table is unknown", Jobs.fromRecord(record))
    local job, epoch = claimedJob()
    expectRefused("not a table", Jobs.start(job, shown, epoch))
    expectRefused("claim epoch a table of job", Jobs.start(job, "player-1", shown))
    expectEqual(job.state, Jobs.CLAIMED, "state")
    expectRefused("plain table", Jobs.start(setmetatable(assert(Jobs.toRecord(job)), {}), "player-1", epoch))
end)

case("loading defines the global the game's source() relies on", function()
    expectEqual(FaeJobLifecycle, Jobs, "global")
end)

local failed = 0
for _, entry in ipairs(cases) do -- bound: number of cases
    local ok, message = pcall(entry.body)
    if not ok then
        failed = failed + 1
        print("FAIL " .. entry.name .. ": " .. tostring(message))
    end
end
if failed > 0 then
    print("failed " .. failed .. " of " .. #cases)
    os.exit(1)
end
print("ok " .. #cases)

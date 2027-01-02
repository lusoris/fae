-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/JobLifecycle.lua, run outside the game.
-- usage: lua5.1 job_lifecycle_spec.lua <path to JobLifecycle.lua>
-- Uses tests/lua/spec_harness.lua beside it: one FAIL line per failed case, then "ok <n>" or
-- "failed <k> of <n>"; exit 1 on any failure.

local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused
local Jobs = dofile(arg[1])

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
    expectRefused("job must", Jobs.handOff(bad, "player-1", 1, "auto-1"))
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

--- Expect the job to be exactly as it was: state, claimant, epoch and release reason.
local function expectUnchanged(job, state, claimant, epoch)
    expectEqual(job.state, state, "state")
    expectEqual(job.claimant, claimant, "claimant")
    expectEqual(job.claimEpoch, epoch, "epoch")
    expectEqual(job.releaseReason, nil, "releaseReason")
end

case("hand off passes a claimed job to the next claimant with a new epoch", function()
    local job, epoch = claimedJob()
    local next = Jobs.handOff(job, "player-1", epoch, "auto-1")
    expectEqual(next, epoch + 1, "returned epoch")
    expectUnchanged(job, Jobs.CLAIMED, "auto-1", epoch + 1)
end)

case("hand off keeps an active job active, with its identity, route, cargo and quantity", function()
    local job, epoch = activeJob()
    assert(Jobs.handOff(job, "player-1", epoch, "auto-1"))
    expectUnchanged(job, Jobs.ACTIVE, "auto-1", epoch + 1)
    for name, value in pairs(spec()) do -- bound: five fields
        expectEqual(job[name], value, name)
    end
end)

case("after a hand off the previous holder's epoch is stale and only the next holder's works", function()
    local job, epoch = claimedJob()
    local next = assert(Jobs.handOff(job, "player-1", epoch, "auto-1"))
    expectRefused("held by auto-1", Jobs.start(job, "player-1", epoch))
    expectRefused("held by auto-1", Jobs.handOff(job, "player-1", epoch, "player-1"))
    expectRefused("is stale", Jobs.start(job, "auto-1", epoch))
    expectUnchanged(job, Jobs.CLAIMED, "auto-1", next)
    expectEqual(Jobs.start(job, "auto-1", next), true, "next holder starts")
end)

case("taking a job back from automation gives the player a fresh epoch and leaves automation stale", function()
    local job, epoch = activeJob()
    local auto = assert(Jobs.handOff(job, "player-1", epoch, "auto-1"))
    local back = Jobs.handOff(job, "auto-1", auto, "player-1")
    expectEqual(back, epoch + 2, "player's new epoch")
    expectUnchanged(job, Jobs.ACTIVE, "player-1", epoch + 2)
    expectRefused("held by player-1", Jobs.finish(job, "auto-1", auto))
    expectRefused("is stale", Jobs.finish(job, "player-1", epoch))
    expectEqual(Jobs.finish(job, "player-1", back), true, "player finishes")
end)

case("hand off refuses a caller without the current claim and changes nothing", function()
    local job, epoch = claimedJob()
    expectRefused("held by player-1", Jobs.handOff(job, "player-2", epoch, "auto-1"))
    expectRefused("is stale", Jobs.handOff(job, "player-1", epoch + 1, "auto-1"))
    expectRefused("is stale", Jobs.handOff(job, "player-1", nil, "auto-1"))
    expectUnchanged(job, Jobs.CLAIMED, "player-1", epoch)
end)

case("hand off refuses an empty, missing or non-text next claimant, and the current holder", function()
    local job, epoch = claimedJob()
    expectRefused("next claimant must", Jobs.handOff(job, "player-1", epoch, ""))
    expectRefused("next claimant must", Jobs.handOff(job, "player-1", epoch, nil))
    expectRefused("next claimant must", Jobs.handOff(job, "player-1", epoch, 42))
    expectRefused("already held by player-1", Jobs.handOff(job, "player-1", epoch, "player-1"))
    expectUnchanged(job, Jobs.CLAIMED, "player-1", epoch)
end)

case("hand off is refused on open and finished jobs", function()
    local open = newJob()
    expectRefused("is open, so handOff is not allowed", Jobs.handOff(open, nil, 0, "auto-1"))
    expectUnchanged(open, Jobs.OPEN, nil, 0)
    local job, epoch = activeJob()
    assert(Jobs.finish(job, "player-1", epoch))
    expectRefused("is finished, so handOff is not allowed", Jobs.handOff(job, "player-1", epoch, "auto-1"))
    expectUnchanged(job, Jobs.FINISHED, "player-1", epoch)
end)

case("a hand off at MAX_EPOCH is refused and changes nothing", function()
    local job = newJob()
    job.state, job.claimant, job.claimEpoch = Jobs.ACTIVE, "player-1", Jobs.MAX_EPOCH
    expectRefused("used up", Jobs.handOff(job, "player-1", Jobs.MAX_EPOCH, "auto-1"))
    expectUnchanged(job, Jobs.ACTIVE, "player-1", Jobs.MAX_EPOCH)
end)

case("a hand off just below MAX_EPOCH gives the next claimant the last epoch", function()
    local job = newJob()
    job.state, job.claimant, job.claimEpoch = Jobs.CLAIMED, "player-1", Jobs.MAX_EPOCH - 1
    expectEqual(Jobs.handOff(job, "player-1", Jobs.MAX_EPOCH - 1, "auto-1"), Jobs.MAX_EPOCH, "epoch")
    expectUnchanged(job, Jobs.CLAIMED, "auto-1", Jobs.MAX_EPOCH)
end)

case("a handed-off job survives save and load with the next holder's claim", function()
    local job, epoch = activeJob()
    local next = assert(Jobs.handOff(job, "player-1", epoch, "auto-1"))
    local loaded = assert(Jobs.fromRecord(assert(Jobs.toRecord(job))))
    expectUnchanged(loaded, Jobs.ACTIVE, "auto-1", next)
    expectRefused("is stale", Jobs.finish(loaded, "auto-1", epoch))
    expectEqual(Jobs.finish(loaded, "auto-1", next), true, "next holder finishes after load")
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

--- Fail the calling case unless the job's custody has these loaded, carrier, delivered, epoch and current values.
local function expectCustody(job, loaded, carrier, delivered, observedEpoch, current)
    local custody = assert(Jobs.custody(job))
    expectEqual(custody.loaded, loaded, "loaded")
    expectEqual(custody.carrier, carrier, "carrier")
    expectEqual(custody.delivered, delivered, "delivered")
    expectEqual(custody.atSource, job.quantity - (loaded + delivered), "at source")
    expectEqual(custody.observedEpoch, observedEpoch, "observed epoch")
    expectEqual(custody.current, current, "current")
end

--- Return an active job of `claimant` with 9000 of its 18000 loaded on trailer-7, and the claim epoch.
local function loadedJob(claimant)
    local job, epoch = claimedJob(claimant)
    assert(Jobs.start(job, claimant or "player-1", epoch))
    assert(Jobs.recordCustody(job, claimant or "player-1", epoch, { loaded = 9000, carrier = "trailer-7", delivered = 0 }))
    return job, epoch
end

case("a new job has all its cargo at the source and no current custody", function()
    expectCustody(newJob(), 0, nil, 0, 0, false)
end)

case("the holder records custody and sees it as current", function()
    local job, epoch = loadedJob()
    expectCustody(job, 9000, "trailer-7", 0, epoch, true)
end)

case("start accepts a fresh claim when custody was never recorded", function()
    local job, epoch = claimedJob()
    expectEqual(job.custodyEpoch, 0, "unrecorded custody")
    expectEqual(Jobs.start(job, "player-1", epoch), true, "start")
    expectEqual(job.state, Jobs.ACTIVE, "state")
end)

case("start requires fresh custody after cancel and reclaim", function()
    local job, old = loadedJob()
    assert(Jobs.cancel(job, "player-1", old))
    local fresh = assert(Jobs.claim(job, "player-2"))
    expectRefused("job job-1 cannot start because custody was recorded under an earlier claim. Record custody first",
        Jobs.start(job, "player-2", fresh))
    expectUnchanged(job, Jobs.CLAIMED, "player-2", fresh)
    expectCustody(job, 9000, "trailer-7", 0, old, false)
    assert(Jobs.recordCustody(job, "player-2", fresh, { loaded = 6000, carrier = "trailer-7", delivered = 3000 }))
    expectEqual(Jobs.start(job, "player-2", fresh), true, "start after observation")
    expectEqual(job.state, Jobs.ACTIVE, "state")
    expectCustody(job, 6000, "trailer-7", 3000, fresh, true)
end)

case("start accepts current custody after a claimed job changes hands", function()
    local job, old = claimedJob()
    local observation = { loaded = 0, delivered = 0 }
    assert(Jobs.recordCustody(job, "player-1", old, observation))
    local fresh = assert(Jobs.handOff(job, "player-1", old, "auto-1"))
    expectRefused("custody was recorded under an earlier claim", Jobs.start(job, "auto-1", fresh))
    expectUnchanged(job, Jobs.CLAIMED, "auto-1", fresh)
    expectCustody(job, 0, nil, 0, old, false)
    assert(Jobs.recordCustody(job, "auto-1", fresh, observation))
    expectEqual(Jobs.start(job, "auto-1", fresh), true, "start after observation")
    expectEqual(job.state, Jobs.ACTIVE, "state")
end)

case("start checks state, claimant and epoch before custody", function()
    local job, old = loadedJob()
    local auto = assert(Jobs.handOff(job, "player-1", old, "auto-1"))
    expectRefused("is active, so start is not allowed", Jobs.start(job, "auto-1", auto))
    assert(Jobs.handBack(job, "auto-1", auto))
    local fresh = assert(Jobs.claim(job, "player-1"))
    expectRefused("is stale, current is", Jobs.start(job, "player-1", old))
    expectRefused("is held by player-1", Jobs.start(job, "player-2", fresh))
    expectUnchanged(job, Jobs.CLAIMED, "player-1", fresh)
    expectCustody(job, 9000, "trailer-7", 0, old, false)
end)

case("atSource subtracts the sum of loaded and delivered", function()
    local job = newJob({ quantity = 0.9 })
    local epoch = assert(Jobs.claim(job, "player-1"))
    local loaded, delivered = 1 / 7, 0.9 - 1 / 7
    assert(Jobs.recordCustody(job, "player-1", epoch,
        { loaded = loaded, delivered = delivered, carrier = "trailer-7" }))
    expectEqual(assert(Jobs.custody(job)).atSource, 0.9 - (loaded + delivered), "atSource")
end)

case("recordCustody refuses a raising observation without changing custody", function()
    local job, epoch = activeJob()
    assert(Jobs.recordCustody(job, "player-1", epoch, { loaded = 4000, delivered = 5000, carrier = "trailer-7" }))
    local nextEpoch = assert(Jobs.handOff(job, "player-1", epoch, "auto-1"))
    local raising = setmetatable({}, { __index = function() error("field read") end })
    expectRefused("custody observation must be a plain table without a metatable",
        Jobs.recordCustody(job, "auto-1", nextEpoch, raising))
    expectCustody(job, 4000, "trailer-7", 5000, epoch, false)
end)

case("loaded plus delivered may reach the quantity exactly but not pass it", function()
    local job, epoch = loadedJob()
    expectEqual(Jobs.recordCustody(job, "player-1", epoch, { loaded = 6000, carrier = "trailer-7", delivered = 12000 }),
        true, "exactly the quantity")
    expectCustody(job, 6000, "trailer-7", 12000, epoch, true)
    expectRefused("must not exceed", Jobs.recordCustody(job, "player-1", epoch,
        { loaded = 6000.5, carrier = "trailer-7", delivered = 12000 }))
    expectCustody(job, 6000, "trailer-7", 12000, epoch, true)
end)

case("cancel keeps the cargo where it was last seen and the canceller cannot resume or write it (issue 151)", function()
    local job, epoch = loadedJob()
    assert(Jobs.cancel(job, "player-1", epoch))
    expectEqual(job.state, Jobs.OPEN, "state")
    expectCustody(job, 9000, "trailer-7", 0, epoch, false)
    expectRefused("not allowed", Jobs.recordCustody(job, "player-1", epoch, { loaded = 0, delivered = 0 }))
    expectRefused("not allowed", Jobs.start(job, "player-1", epoch))
    expectCustody(job, 9000, "trailer-7", 0, epoch, false)
end)

case("fresh handback after a takeover returns the job with its custody and the next claim starts from it (153)",
    function()
        local job, automation = loadedJob("automation-1")
        local player = assert(Jobs.handOff(job, "automation-1", automation, "player-1"))
        expectRefused("is held by", Jobs.recordCustody(job, "automation-1", automation, { loaded = 0, delivered = 0 }))
        assert(Jobs.recordCustody(job, "player-1", player, { loaded = 12000, carrier = "trailer-9", delivered = 3000 }))
        assert(Jobs.handBack(job, "player-1", player))
        expectCustody(job, 12000, "trailer-9", 3000, player, false)
        local fresh = assert(Jobs.claim(job, "automation-1"))
        expectEqual(fresh > player, true, "fresh epoch above the player's")
        expectCustody(job, 12000, "trailer-9", 3000, player, false)
        expectEqual(job.id, "job-1", "identity")
        assert(Jobs.recordCustody(job, "automation-1", fresh, { loaded = 12000, carrier = "trailer-9", delivered = 3000 }))
        expectCustody(job, 12000, "trailer-9", 3000, fresh, true)
    end)

case("a handoff keeps the custody but the next holder does not see it as current", function()
    local job, epoch = loadedJob()
    local nextEpoch = assert(Jobs.handOff(job, "player-1", epoch, "automation-1"))
    expectCustody(job, 9000, "trailer-7", 0, epoch, false)
    expectEqual(nextEpoch, epoch + 1, "next epoch")
end)

case("recordCustody refuses an open and a finished job", function()
    local observation = { loaded = 1, carrier = "trailer-7", delivered = 0 }
    expectRefused("open, so recordCustody is not allowed", Jobs.recordCustody(newJob(), "player-1", 0, observation))
    local job, epoch = activeJob()
    assert(Jobs.finish(job, "player-1", epoch))
    expectRefused("finished, so recordCustody", Jobs.recordCustody(job, "player-1", epoch, observation))
    expectCustody(job, 0, nil, 0, 0, false)
end)

case("recordCustody refuses observations it cannot hold and changes nothing", function()
    local job, epoch = loadedJob()
    local bad = {
        { "must be a table", "9000" },
        { "at least zero", { loaded = -1, delivered = 0 } },
        { "at least zero", { loaded = 0, delivered = -0.5 } },
        { "at least zero", { loaded = 0 / 0, carrier = "trailer-7", delivered = 0 } },
        { "at least zero", { loaded = math.huge, carrier = "trailer-7", delivered = 0 } },
        { "at least zero", { loaded = "9000", carrier = "trailer-7", delivered = 0 } },
        { "at least zero", { loaded = 0 } },
        { "carrier must be", { loaded = 10, delivered = 0 } },
        { "carrier must be", { loaded = 10, carrier = "", delivered = 0 } },
        { "carrier must be", { loaded = 10, carrier = 7, delivered = 0 } },
        { "carrier must be", { loaded = 0, carrier = "trailer-7", delivered = 0 } },
    }
    for _, item in ipairs(bad) do -- bound: eleven observations
        expectRefused(item[1], Jobs.recordCustody(job, "player-1", epoch, item[2]))
    end
    expectCustody(job, 9000, "trailer-7", 0, epoch, true)
end)

case("a delivery is never taken back; the same amount again is accepted", function()
    local job, epoch = loadedJob()
    assert(Jobs.recordCustody(job, "player-1", epoch, { loaded = 4000, carrier = "trailer-7", delivered = 5000 }))
    expectRefused("never taken back", Jobs.recordCustody(job, "player-1", epoch,
        { loaded = 4000, carrier = "trailer-7", delivered = 4999 }))
    expectEqual(Jobs.recordCustody(job, "player-1", epoch, { loaded = 0, delivered = 5000 }), true, "same delivered")
    expectCustody(job, 0, nil, 5000, epoch, true)
end)

case("custody survives toRecord and fromRecord and the holder carries on", function()
    local job, epoch = loadedJob()
    local loaded = assert(Jobs.fromRecord(Jobs.toRecord(job)))
    expectCustody(loaded, 9000, "trailer-7", 0, epoch, true)
    expectEqual(Jobs.recordCustody(loaded, "player-1", epoch, { loaded = 0, delivered = 9000 }), true, "carry on")
end)

case("fromRecord refuses custody that recordCustody cannot produce", function()
    local job = loadedJob()
    local NONE = {}
    local function broken(changes)
        local record = assert(Jobs.toRecord(job))
        for key, value in pairs(changes) do -- bound: change keys
            record[key] = value ~= NONE and value or nil
        end
        return Jobs.fromRecord(record)
    end
    expectRefused("at least zero", broken({ loaded = -1 }))
    expectRefused("at least zero", broken({ delivered = 0 / 0 }))
    expectRefused("at least zero", broken({ delivered = NONE }))
    expectRefused("at least zero", broken({ loaded = "9000" }))
    expectRefused("must not exceed", broken({ delivered = 9000.5 }))
    expectRefused("carrier must be", broken({ carrier = NONE }))
    expectRefused("carrier must be", broken({ loaded = 0 }))
    expectRefused("custodyEpoch must be", broken({ custodyEpoch = 2 }))
    expectRefused("custodyEpoch must be", broken({ custodyEpoch = 0.5 }))
    expectRefused("custodyEpoch must be", broken({ custodyEpoch = NONE }))
    expectRefused("stays at the source", broken({ custodyEpoch = 0 }))
    expectRefused("stays at the source", broken({ loaded = 0, carrier = NONE, delivered = 1, custodyEpoch = 0 }))
    expectEqual(type(broken({ loaded = 0, carrier = NONE, delivered = 9000 })), "table", "valid change accepted")
end)

case("a job whose custody was broken in memory is refused by every call", function()
    local job, epoch = loadedJob()
    job.loaded = 20000
    expectRefused("job must be a valid job", Jobs.custody(job))
    expectRefused("job must be a valid job", Jobs.cancel(job, "player-1", epoch))
    expectRefused("job must be a valid job", Jobs.recordCustody(job, "player-1", epoch, { loaded = 0, delivered = 0 }))
    expectEqual(job.state, Jobs.ACTIVE, "state")
    expectRefused("job must be", Jobs.custody(42))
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

case("every lifecycle function refuses metatables on each table argument", function()
    local job, epoch = claimedJob()
    local active, activeEpoch = activeJob()
    local observation = { loaded = 1, delivered = 0, carrier = "trailer-7" }
    local rows = {
        new = { tables = { 1 }, spec() },
        claim = { tables = { 1 }, newJob(), "player-1" },
        start = { tables = { 1 }, job, "player-1", epoch },
        finish = { tables = { 1 }, active, "player-1", activeEpoch },
        cancel = { tables = { 1 }, job, "player-1", epoch },
        handBack = { tables = { 1 }, job, "player-1", epoch },
        handOff = { tables = { 1 }, job, "player-1", epoch, "auto-1" },
        recordCustody = { tables = { 1, 4 }, job, "player-1", epoch, observation },
        custody = { tables = { 1 }, job },
        toRecord = { tables = { 1 }, job },
        fromRecord = { tables = { 1 }, assert(Jobs.toRecord(job)) },
    }
    Spec.expectTableRefusals(Jobs, rows)
end)

--- Run each transition on its own copy, including deliberately invalid fields the module must check.
local function onCopy(call, job, ...)
    local copy = {}
    for key, value in pairs(job) do -- bound: fields of one job fixture
        copy[key] = value
    end
    return call(copy, ...)
end

case("JobLifecycle integer limits match float inputs", function()
    local job, epoch = claimedJob()
    job.loaded, job.delivered, job.carrier, job.custodyEpoch = 1, 1, "trailer-7", epoch
    local active = activeJob()
    local observation = { loaded = 1, delivered = 1, carrier = "trailer-7" }
    local fields = { { 1, "quantity" }, { 1, "loaded" }, { 1, "delivered" },
        { 1, "claimEpoch" }, { 1, "custodyEpoch" } }
    local function holder(target, extra, result, slots)
        slots = slots or { 3 }
        for _, field in ipairs(fields) do -- bound: five job numbers
            slots[#slots + 1] = field
        end
        return { args = { target, "player-1", epoch, extra }, numbers = slots, invoke = onCopy, result = result }
    end
    Spec.expectIntegerLimits(Jobs, {
        new = { args = { spec() }, numbers = { { 1, "quantity" } }, result = "table" },
        claim = { args = { newJob(), "player-1" }, numbers = fields, invoke = onCopy },
        start = holder(job, nil, "boolean"),
        finish = holder(active, nil, "boolean"),
        cancel = holder(job, nil, "boolean"),
        handBack = holder(job, nil, "boolean"),
        handOff = holder(job, "auto-1", "number"),
        recordCustody = holder(job, observation, "boolean", { 3, { 4, "loaded" }, { 4, "delivered" } }),
        custody = { args = { job }, numbers = fields, result = "table" },
        toRecord = { args = { job }, numbers = fields, result = "table" },
        fromRecord = { args = { job }, numbers = fields, result = "table" },
    })
end)

case("custody reads caller amounts and stamps as floats", function()
    if not math.type then
        return
    end
    local job = claimedJob()
    job.claimEpoch, job.quantity = 1, math.maxinteger
    local big = math.maxinteger + 0.0
    assert(Jobs.recordCustody(job, "player-1", 1, { loaded = big, delivered = 0, carrier = "trailer-7" }))
    expectEqual(math.type(job.custodyEpoch), "float", "recorded claim epoch")
    job.loaded, job.delivered, job.custodyEpoch = 1, 2, 1
    local current = assert(Jobs.custody(job))
    expectEqual(math.type(current.loaded), "float", "loaded")
    expectEqual(math.type(current.delivered), "float", "delivered")
    expectEqual(math.type(current.observedEpoch), "float", "observed epoch")
    local restored = assert(Jobs.fromRecord(job))
    for _, key in ipairs({ "quantity", "loaded", "delivered", "claimEpoch", "custodyEpoch" }) do -- bound: five fields
        expectEqual(math.type(restored[key]), "float", "restored " .. key)
    end
    expectEqual(math.type(job.loaded), "integer", "read leaves job unchanged")
end)

case("whole epochs stay exact as floats through the last claim", function()
    if not math.type then
        return
    end
    local job = newJob()
    job.claimEpoch, job.releaseReason = Jobs.MAX_EPOCH - 1, "cancel"
    local epoch = assert(Jobs.claim(job, "player-1"))
    expectEqual(math.type(epoch), "float", "issued epoch")
    expectEqual(epoch, Jobs.MAX_EPOCH, "last epoch")
    local result, reason = Jobs.start(job, "player-1", math.maxinteger)
    expectRefused("is stale", result, reason)
    local other, floatReason = Jobs.start(job, "player-1", math.maxinteger + 0.0)
    expectRefused("is stale", other, floatReason)
    expectEqual(reason, floatReason, "caller epoch in refusal")
    assert(Jobs.start(job, "player-1", Jobs.MAX_EPOCH))
end)

case("recordCustody refuses two maximum integers without changing the job", function()
    local job = newJob({ quantity = 100 })
    local epoch = assert(Jobs.claim(job, "player-1"))
    local before = assert(Jobs.toRecord(job))
    local big = 9223372036854775807
    local observation = { loaded = big, delivered = big, carrier = "trailer-7" }
    expectRefused("must not exceed", Jobs.recordCustody(job, "player-1", epoch, observation))
    for key, value in pairs(before) do -- bound: fields in the saved job
        expectEqual(job[key], value, key)
    end
    for key, value in pairs(job) do -- bound: fields in the job after refusal
        expectEqual(value, before[key], key)
    end
    expectCustody(job, 0, nil, 0, 0, false)
    before.loaded, before.delivered, before.carrier, before.custodyEpoch = big, big, observation.carrier, epoch
    expectRefused("must not exceed", Jobs.fromRecord(before))
    expectRefused("must not exceed", Jobs.custody(before))
end)

case("loading defines the global the game's source() relies on", function()
    expectEqual(BullShiftJobLifecycle, Jobs, "global")
end)

Spec.run()

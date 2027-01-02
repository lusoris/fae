-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Job lifecycle for the bullshift job board (work package P05, slice 1).
--
-- A job moves through four states:
--
--   open --claim--> claimed --start--> active --finish--> finished
--   claimed or active --cancel or handBack--> open
--   claimed or active --handOff--> the same state, held by the next claimant
--
-- `claim` binds the job to one claimant and returns a new claim epoch. Every
-- later call by that claimant names the claimant and the epoch, so a caller
-- holding an older claim is refused once the job was released and claimed
-- again. `cancel` and `handBack` release the claim and return the job to the
-- board; the job records why it was released and nothing resumes on its own.
-- `handOff` passes a held job from its holder to the next claimant (a player
-- to automation, or back): it raises the claim epoch before the next claimant
-- is bound, so the previous holder's epoch is stale before the next one can
-- write, and it keeps the job's state, so an active job stays active and its
-- custody is not reset. A finished job keeps the claimant who finished it.
-- The job's identity, source, destination, cargo and quantity never change.
--
-- Custody says where the cargo is: `loaded` on the carrier named `carrier`,
-- `delivered` at the destination, and the rest of the quantity still at the
-- source. Only the current holder records it (`recordCustody`, with its
-- claimant and epoch), so a holder whose claim was handed off, cancelled or
-- handed back cannot write it any more (VS06). No transition moves or resets
-- custody: a cancel or a hand back returns the job to the board with the cargo
-- where it was last seen (issues 151 and 153), and the next claimant takes the
-- job over from there. `custody` reports whether the observation is current.
-- If a release or handoff leaves custody from an earlier claim, `start` refuses
-- the job until the holder records a fresh observation with `recordCustody`.
-- Pressing Start on the board confirms an earlier claim's observation.
-- In that case SharedBoard records the same amounts and carrier under the
-- present claim before calling `start`.
-- A claimed job can start if custody was never recorded or was recorded under
-- the present claim. How the game reports loaded and delivered amounts, and
-- in which unit, waits for the P01 probe.
-- Caller quantities, loaded and delivered amounts and epochs are taken as
-- floats for arithmetic, including numbers read back from plain records.
-- Large cargo amounts may round. Whole epochs through MAX_EPOCH stay exact.
--
-- Every function returns a result or `nil` plus a reason; none raises, also
-- when it is handed something that is not a job. Claim epochs stop at
-- MAX_EPOCH (2^53 - 1, the last whole number a Lua 5.1 double can step past
-- exactly): a claim at the bound is refused, never wrapped, so an old epoch is
-- never handed out again. The
-- module touches no game API, UI or vehicle, so it runs under Lua 5.1 and
-- LuaJIT outside the game. Loaded with `source()` it defines the global
-- `BullShiftJobLifecycle`; loaded with `dofile` it also returns the table.

local JobLifecycle = {}

JobLifecycle.OPEN = "open"
JobLifecycle.CLAIMED = "claimed"
JobLifecycle.ACTIVE = "active"
JobLifecycle.FINISHED = "finished"

--- Allowed source states and the target state of each transition.
local TRANSITIONS = {
    claim = { from = { open = true }, to = JobLifecycle.CLAIMED },
    start = { from = { claimed = true }, to = JobLifecycle.ACTIVE },
    finish = { from = { active = true }, to = JobLifecycle.FINISHED },
    cancel = { from = { claimed = true, active = true }, to = JobLifecycle.OPEN },
    handBack = { from = { claimed = true, active = true }, to = JobLifecycle.OPEN },
    handOff = { from = { claimed = true, active = true } },
    recordCustody = { from = { claimed = true, active = true } },
}

local STATES = { open = true, claimed = true, active = true, finished = true }
--- States that carry a claimant: every state but open (a finished job keeps who finished it).
local HAS_CLAIMANT = { open = false, claimed = true, active = true, finished = true }
local RELEASE_REASONS = { cancel = true, handBack = true }
local TEXT_FIELDS = { "id", "source", "destination", "cargo" }
--- Largest claim epoch: above 2^53 - 1 a double cannot represent epoch + 1, so a new claim would reuse an old epoch.
JobLifecycle.MAX_EPOCH = 9007199254740991
local RECORD_FIELDS = { "id", "source", "destination", "cargo", "quantity", "state", "claimant", "claimEpoch",
    "releaseReason", "loaded", "delivered", "carrier", "custodyEpoch" }

--- Report whether a value is a non-empty string.
local function isText(value)
    return type(value) == "string" and value ~= ""
end

--- Describe a caller's value in a refusal without running its metamethods: text, numbers, booleans and nil as
-- written, any other value by its type.
local function describe(value)
    local kind = type(value)
    if kind == "string" or kind == "number" or kind == "boolean" or kind == "nil" then
        return tostring(value)
    end
    return "a " .. kind
end

--- Report whether a value is a finite number.
local function isFinite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

--- Take a finite caller number as a float. Leave invalid fields intact for the usual refusal.
local function asFloat(value)
    if isFinite(value) then
        return value * 1.0
    end
    return value
end

--- Report whether a value is a whole number of at least zero.
local function isCount(value)
    return isFinite(value) and value >= 0 and math.floor(value) == value
end

--- Check the fields every job carries; return nil when valid, else a reason.
local function fieldProblem(spec)
    if type(spec) ~= "table" then
        return "job fields must be a table"
    end
    if getmetatable(spec) ~= nil then
        return "job fields must be a plain table without a metatable"
    end
    for _, name in ipairs(TEXT_FIELDS) do -- bound: four text fields
        if not isText(spec[name]) then
            return "job field " .. name .. " must be a non-empty string"
        end
    end
    if not isFinite(spec.quantity) or spec.quantity <= 0 then
        return "job field quantity must be a finite number above zero"
    end
    return nil
end

--- Create an open job from its id, source, destination, cargo and quantity, storing the quantity as a float.
-- Returns the job, or nil and the reason the fields are invalid.
function JobLifecycle.new(spec)
    local problem = fieldProblem(spec)
    if problem ~= nil then
        return nil, problem
    end
    return {
        id = spec.id,
        source = spec.source,
        destination = spec.destination,
        cargo = spec.cargo,
        quantity = asFloat(spec.quantity),
        state = JobLifecycle.OPEN,
        claimant = nil,
        claimEpoch = 0.0,
        releaseReason = nil,
        loaded = 0.0,
        delivered = 0.0,
        carrier = nil,
        custodyEpoch = 0.0,
    }
end

--- Check the state, claim and release fields of a job or saved record; return nil when they fit, else a reason.
local function stateProblem(record)
    if not STATES[record.state] then
        return "job state " .. describe(record.state) .. " is unknown"
    end
    if not isCount(record.claimEpoch) then
        return "job claimEpoch must be a whole number of at least zero"
    end
    if record.claimEpoch > JobLifecycle.MAX_EPOCH then
        return "job claimEpoch must not exceed " .. JobLifecycle.MAX_EPOCH
    end
    local held = HAS_CLAIMANT[record.state]
    if (held and not isText(record.claimant)) or (not held and record.claimant ~= nil) then
        return "job claimant must be set exactly when the job is not open, as a non-empty string"
    end
    if held and record.claimEpoch == 0 then
        return "a claimed, active or finished job needs a claim epoch above zero"
    end
    local released = record.releaseReason ~= nil
    if released and (record.state ~= JobLifecycle.OPEN or not RELEASE_REASONS[record.releaseReason]) then
        return "job releaseReason must be cancel or handBack on an open job"
    end
    if record.state == JobLifecycle.OPEN and released ~= (record.claimEpoch > 0) then
        return "an open job has a releaseReason exactly when it was claimed before (claimEpoch above zero)"
    end
    return nil
end

--- Read custody amounts and epochs as floats without writing into a caller's job or observation.
-- An observation uses the current claim. A job alone keeps its original custody stamp.
local function custodyFields(job, observation)
    local amounts = observation or job
    local claimEpoch = asFloat(job.claimEpoch)
    return {
        quantity = asFloat(job.quantity),
        claimEpoch = claimEpoch,
        custodyEpoch = observation and claimEpoch or asFloat(job.custodyEpoch),
        loaded = asFloat(amounts.loaded),
        delivered = asFloat(amounts.delivered),
        carrier = amounts.carrier,
    }
end

--- Check a job's custody or a new observation under the current claim. Return nil and the float fields
-- when valid, else a reason. Loaded plus delivered may reach the quantity exactly. No tolerance is applied.
local function custodyProblem(job, observation)
    local record = custodyFields(job, observation)
    if not isFinite(record.loaded) or record.loaded < 0 or not isFinite(record.delivered) or record.delivered < 0 then
        return "job loaded and delivered must be finite numbers of at least zero"
    end
    if record.loaded + record.delivered > record.quantity then
        return "job loaded plus delivered must not exceed the quantity " .. record.quantity
    end
    if (record.loaded > 0 and not isText(record.carrier)) or (record.loaded == 0 and record.carrier ~= nil) then
        return "job carrier must be a non-empty string exactly when cargo is loaded"
    end
    if not isCount(record.custodyEpoch) or record.custodyEpoch > record.claimEpoch then
        return "job custodyEpoch must be a whole number from 0 to the claim epoch"
    end
    if record.custodyEpoch == 0 and (record.loaded > 0 or record.delivered > 0) then
        return "job custody stays at the source until a holder records it (custodyEpoch above zero)"
    end
    return nil, record
end

--- Check that a value is a job this module can act on (every field fromRecord checks); nil when it is, else a reason.
local function jobProblem(job)
    if type(job) ~= "table" then
        return "job must be a table"
    end
    local problem = fieldProblem(job) or stateProblem(job) or custodyProblem(job)
    if problem ~= nil then
        return "job must be a valid job: " .. problem
    end
    return nil
end

--- Check that a transition may run from the job's current state.
local function transitionProblem(job, name)
    local rule = TRANSITIONS[name]
    if not rule.from[job.state] then
        return "job " .. job.id .. " is " .. job.state .. ", so " .. name .. " is not allowed"
    end
    return nil
end

--- Check the claimant and take the caller's epoch as a float before comparing it with the current claim.
local function holderProblem(job, claimant, epoch)
    if claimant ~= job.claimant then
        return "job " .. job.id .. " is held by " .. tostring(job.claimant) .. ", not " .. describe(claimant)
    end
    epoch = asFloat(epoch)
    if epoch ~= job.claimEpoch then
        return "claim epoch " .. describe(epoch) .. " of job " .. job.id .. " is stale, current is " ..
            tostring(job.claimEpoch)
    end
    return nil
end

--- Raise the validated whole epoch as a float and bind the claimant for a claim or handoff (`what` names which).
-- Returns the new epoch, or nil and the reason when the epochs are used up (MAX_EPOCH); a refusal changes nothing.
local function issueEpoch(job, claimant, what)
    if job.claimEpoch >= JobLifecycle.MAX_EPOCH then
        return nil, "claim epochs of job " .. job.id .. " are used up; a new " .. what .. " would reuse an old epoch"
    end
    job.claimEpoch = asFloat(job.claimEpoch)
    -- Only a direct handoff links two epochs. This link stays out of saved records.
    job.handoffFrom = what == "handoff" and job.claimEpoch or nil
    job.claimEpoch = job.claimEpoch + 1
    job.claimant = claimant
    return job.claimEpoch
end

--- Claim an open job for one claimant, incrementing the epoch as a float.
-- Returns the new claim epoch, or nil and the reason the claim is refused.
function JobLifecycle.claim(job, claimant)
    if not isText(claimant) then
        return nil, "claimant must be a non-empty string"
    end
    local problem = jobProblem(job) or transitionProblem(job, "claim")
    if problem ~= nil then
        return nil, problem
    end
    local epoch, reason = issueEpoch(job, claimant, "claim")
    if epoch == nil then
        return nil, reason
    end
    job.releaseReason = nil
    job.state = TRANSITIONS.claim.to
    return epoch
end

--- Only start checks whether the last custody observation belongs to an earlier claim.
local function startCustodyProblem(job, name)
    if name == "start" and job.custodyEpoch > 0 and job.custodyEpoch < job.claimEpoch then
        return "job " .. job.id .. " cannot start because custody was recorded under an earlier claim. " ..
            "Record custody first."
    end
    return nil
end

--- Run a transition for the current claim holder.
local function holderTransition(job, name, claimant, epoch)
    local problem = jobProblem(job) or transitionProblem(job, name) or
        holderProblem(job, claimant, epoch) or startCustodyProblem(job, name)
    if problem ~= nil then
        return nil, problem
    end
    job.state = TRANSITIONS[name].to
    if RELEASE_REASONS[name] then
        job.claimant = nil
        job.releaseReason = name
    end
    return true
end

--- Start driving a claimed job using the caller's epoch as a float. Returns true, or nil and the reason.
-- The holder can start if custody was never recorded or was recorded under the present claim.
-- Custody from an earlier claim blocks start until the holder records a fresh observation with `recordCustody`.
function JobLifecycle.start(job, claimant, epoch)
    return holderTransition(job, "start", claimant, epoch)
end

--- Finish an active job using the caller's epoch as a float. Returns true, or nil and the reason.
function JobLifecycle.finish(job, claimant, epoch)
    return holderTransition(job, "finish", claimant, epoch)
end

--- Cancel the claim using the caller's epoch as a float and return the job to the board.
-- Returns true, or nil and the reason.
function JobLifecycle.cancel(job, claimant, epoch)
    return holderTransition(job, "cancel", claimant, epoch)
end

--- Hand the job back after a takeover using the caller's epoch as a float. Returns true, or nil and the reason.
function JobLifecycle.handBack(job, claimant, epoch)
    return holderTransition(job, "handBack", claimant, epoch)
end

--- Pass a claimed or active job from its holder to `nextClaimant`, keeping its state.
-- Take the caller's epoch and increment the job's epoch as floats.
-- The caller names the current claimant and epoch, as for every holder call. The claim epoch rises first, so the
-- previous holder's epoch is stale before `nextClaimant` holds the job. The live job remembers that epoch
-- in handoffFrom until another claim or handoff. The state and custody stay unchanged.
-- Refused: a `nextClaimant` that is not a non-empty string or already holds the job, a job that is open or
-- finished, a caller that does not hold the current claim, and a job whose epochs are used up (MAX_EPOCH).
-- Returns the new claim epoch for `nextClaimant`, or nil and the reason; a refusal changes nothing.
function JobLifecycle.handOff(job, claimant, epoch, nextClaimant)
    if not isText(nextClaimant) then
        return nil, "next claimant must be a non-empty string"
    end
    local problem = jobProblem(job) or transitionProblem(job, "handOff") or holderProblem(job, claimant, epoch)
    if problem ~= nil then
        return nil, problem
    end
    if nextClaimant == job.claimant then
        return nil, "job " .. job.id .. " is already held by " .. nextClaimant
    end
    return issueEpoch(job, nextClaimant, "handoff")
end

--- Record the custody the holder of a claimed or active job observed. The plain table `observation` gives `loaded`
-- (the amount on the carrier), `delivered` (the amount at the destination) and `carrier` (a non-empty string id
-- exactly when loaded is above zero). The caller names the current claimant and epoch, as for every holder call.
-- Take the amounts, quantity and caller's epoch as floats.
-- Refused: an open or finished job, a caller that does not hold the current claim (a handed-off, cancelled or
-- handed-back holder), a non-table observation or one with a metatable, loaded or delivered that is not a finite
-- number of at least zero, loaded plus delivered above the quantity, a missing or invalid carrier id while cargo is
-- loaded or a carrier set while none is loaded, and delivered below the amount already recorded.
-- Returns true, or nil and the reason; a refusal changes nothing.
function JobLifecycle.recordCustody(job, claimant, epoch, observation)
    local problem = jobProblem(job) or transitionProblem(job, "recordCustody") or holderProblem(job, claimant, epoch)
    if problem ~= nil then
        return nil, problem
    end
    if type(observation) ~= "table" then
        return nil, "custody observation must be a table"
    end
    if getmetatable(observation) ~= nil then
        return nil, "custody observation must be a plain table without a metatable"
    end
    local invalid, seen = custodyProblem(job, observation)
    if invalid ~= nil then
        return nil, invalid
    end
    local target = job
    job = custodyFields(target)
    if seen.delivered < job.delivered then
        return nil, "job " .. target.id .. " has " .. job.delivered .. " delivered; a delivery is never taken back"
    end
    target.loaded, target.delivered, target.carrier, target.custodyEpoch =
        seen.loaded, seen.delivered, seen.carrier, job.claimEpoch
    return true
end

--- Report where cargo was last seen, reading amounts and epochs as floats.
-- The table gives `atSource` (the quantity minus the sum of loaded and delivered),
-- `loaded`, `carrier`, `delivered`, `observedEpoch` (the claim epoch it was recorded under, 0 when never) and
-- `current` (true only while the job is claimed or active and the custody was recorded under the present claim).
-- Returns the table, or nil and the reason the value is not a job.
function JobLifecycle.custody(job)
    local problem = jobProblem(job)
    if problem ~= nil then
        return nil, problem
    end
    local held = TRANSITIONS.recordCustody.from[job.state] == true
    job = custodyFields(job)
    return {
        atSource = job.quantity - (job.loaded + job.delivered),
        loaded = job.loaded,
        carrier = job.carrier,
        delivered = job.delivered,
        observedEpoch = job.custodyEpoch,
        current = held and job.custodyEpoch == job.claimEpoch,
    }
end

--- Copy a job into a plain record, taking its numeric fields as floats.
-- Returns the record, or nil and the reason the value is not a job.
function JobLifecycle.toRecord(job)
    local problem = jobProblem(job)
    if problem ~= nil then
        return nil, problem
    end
    local record = {}
    for _, name in ipairs(RECORD_FIELDS) do -- bound: thirteen record fields
        record[name] = asFloat(job[name])
    end
    return record
end

--- Rebuild a job from a saved record, refusing any record the lifecycle cannot produce.
-- Read quantity, loaded, delivered and both epochs as floats in the returned copy.
-- Refused: invalid id, source, destination, cargo or quantity (as `new` refuses them); an unknown state; a claim
-- epoch that is not a whole number from 0 to MAX_EPOCH; a claimant on an open job, or a missing or non-text one on
-- a claimed, active or finished job; epoch 0 on a claimed, active or finished job; a releaseReason other than
-- cancel or handBack, or one on a job that is not open; and an open job whose releaseReason and epoch disagree
-- (released means claimed before, so epoch above zero); custody that recordCustody cannot produce (loaded or
-- delivered below zero or not finite, together above the quantity, a carrier missing while cargo is loaded or set while
-- none is, a custodyEpoch that is not a whole number from 0 to the claim epoch, and cargo away from the source with custodyEpoch
-- 0). Returns a copy of the job, or nil and the reason.
function JobLifecycle.fromRecord(record)
    local problem = fieldProblem(record) or stateProblem(record) or custodyProblem(record)
    if problem ~= nil then
        return nil, problem
    end
    return JobLifecycle.toRecord(record)
end

BullShiftJobLifecycle = JobLifecycle
return JobLifecycle

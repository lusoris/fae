-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Measure one claimed job's loads, returns and deliveries without game calls (issues 158, 159 and 161).
-- Keep the settled reading through small steps. Close a transfer on settling, departure, reversal,
-- chain change or flush. A direct handover keeps only the closing reading for the new holder.
-- Both readings must cover the same job, carrier, chain and station at the same end within the gap.
-- A release breaks continuity even if no sample sees the open job.
-- Ground tipping leaves no receipt. Disputes stay in the ledger without changing custody. Counted
-- receipts retain full readings even if custody is capped or the board refuses an update. A counted
-- load or unload starts a claimed job; a giveBack does not.
-- Counted gains and losses stay with each vehicle id across claims and changes of tractor. An unload or
-- return cannot spend another vehicle's load. These balances are not saved. After reload, assign the open
-- balance once in vehicle id order, capped by each holding, on the first nonempty reading. A different
-- trailer can therefore inherit cargo on reload. Vehicle attribution has not been tried in the game yet.
-- After a gap longer than 1.5 seconds, a new transfer needs the same station at the same end in the
-- baseline, even when the new reading closes the previous transfer. Otherwise rebase without
-- counting the new change and log changes above tolerance. The gap rule and the rounding correction
-- for capped custody have not been tried in the game. The default tolerance is one litre and the
-- settling time is two seconds.
-- In FS25 1.26.0.0 run 5, the 8000 l load and unload
-- matched within the default tolerance. Exact game quantisation remains unmeasured.
-- Load JobBoard and Receipts first. source() defines BullShiftHaul and dofile also returns it.

local Board, Receipts = BullShiftJobBoard, BullShiftReceipts
local Haul = {}

--- Use the save's ledger. The optional log receives complete lines, including the BullShift prefix.
function Haul.new(ledger, options)
    options = options or {}
    return { ledger = ledger, assigned = {}, tolerance = options.tolerance or 1.0, settle = options.settle or 2.0,
        gap = options.gap or 1.5, log = options.log or print }
end

--- Forget readings and notices on leaving a trip, even if the same claim is selected again.
function Haul.reset(haul)
    haul.closing = nil
    haul.job, haul.epoch, haul.base, haul.last = nil, nil, nil, nil
    haul.kind, haul.ground, haul.notice = nil, nil, nil
end

--- Drop closed jobs when guidance leaves a claim or starts another one.
function Haul.prune(haul, board)
    for id in pairs(haul.assigned) do -- bound: Board.MAX_JOBS
        local job = Board.get(board, id)
        if not job or job.state == "finished" then haul.assigned[id] = nil end
    end
end

--- Snapshot all present vehicles, including empty ones, before the next game read.
local function snapshot(reading)
    local holds, ids = {}, {}
    local current = reading.holds or { [reading.carrier] = reading.litres }
    for id, held in pairs(current) do -- bound: GameCargo's 200 vehicles per reading
        holds[id], ids[#ids + 1] = held, id
    end
    table.sort(ids)
    return holds, ids
end

--- Only a new session lacks the vehicle ids behind a positive receipt balance.
local function recover(haul, job, seen)
    if haul.assigned[job.id] or job.state == "finished" then return end
    local left = assert(Receipts.totals(haul.ledger, job.id)).onCarrier
    if left > 0 and seen.litres == 0 then return end
    local assigned = {}
    for _, id in ipairs(seen.ids) do -- bound: GameCargo's 200 vehicle ids
        if left <= 0 then break end
        local amount = math.min(left, seen.holds[id])
        if amount > 0 then assigned[id] = amount end
        left = left - amount
    end
    haul.assigned[job.id] = assigned
end

--- Limit each present vehicle to its own job cargo and the total to the ledger balance.
function Haul.carried(haul, job, litres)
    local totals = assert(Receipts.totals(haul.ledger, job.id))
    local assigned, seen = haul.assigned[job.id], haul.last
    if not assigned or not seen or haul.job ~= job.id then return 0 end
    local aboard = 0
    for _, id in ipairs(seen.ids) do -- bound: GameCargo's 200 vehicle ids
        local held = seen.holds[id]
        aboard = aboard + math.min(assigned[id] or 0, held)
    end
    return math.min(totals.onCarrier, litres, aboard)
end

--- Would emptying every vehicle stay within the shares of the job crop? The ledger allows its tolerance
-- once per unload, so the excess of all vehicles adds up. A vehicle below its share offsets nothing.
function Haul.canUnload(haul, job)
    local assigned, seen = haul.assigned[job.id], haul.last
    if not assigned or not seen or haul.job ~= job.id then return false end
    local excess = 0
    for id, held in pairs(seen.holds) do -- bound: GameCargo's 200 vehicles per reading
        local share = assigned[id] or 0
        excess = excess + math.max(0, held - share)
    end
    return excess <= haul.tolerance
end

--- Return the last uncounted transfer's translation key until a counted receipt or trip reset.
function Haul.notice(haul)
    return haul.notice
end

--- Step down by one relative floating-point increment without relaxing the strict sum check.
local function normalise(loaded, delivered, quantity)
    for _ = 1, 2 do -- bound: two corrections at double precision
        if loaded + delivered <= quantity then break end
        loaded = loaded * (1 - 2 ^ -52)
    end
    return loaded
end

--- Cap custody at the job quantity without changing the receipt or reducing delivered litres.
local function custody(haul, board, job, entry)
    local prior, reason = Board.custody(board, job.id)
    if not prior then
        return nil, reason
    end
    local totals = assert(Receipts.totals(haul.ledger, job.id))
    local delivered = math.max(prior.delivered, math.min(totals.delivered, job.quantity))
    local loaded = math.min(totals.onCarrier, entry.carrierAfter, job.quantity - delivered)
    loaded = normalise(loaded, delivered, job.quantity)
    local ok, problem = Board.recordCustody(board, job.id, entry.claimant, entry.epoch, {
        loaded = loaded, delivered = delivered, carrier = loaded > 0 and entry.carrier or nil,
    })
    if ok and job.state == "claimed" and entry.kind ~= "giveBack" then
        ok, problem = Board.start(board, job.id, entry.claimant, entry.epoch)
    end
    if ok and delivered >= job.quantity - 0.5 then
        return Board.finish(board, job.id, entry.claimant, entry.epoch)
    end
    return ok, problem
end

local function place(reading, kind)
    if kind == "unload" then
        return reading.destination
    end
    return reading.source
end

--- Check every loss before recording anything. Never debit a different trailer. Fill levels add up with
-- rounding, so a loss may exceed the share by the ledger's own tolerance.
local function covered(haul, assigned)
    for id, held in pairs(haul.base.holds) do -- bound: GameCargo's 200 vehicles
        local loss = held - (haul.last.holds[id] or 0)
        if loss > (assigned[id] or 0) + haul.tolerance then return false end
    end
    return true
end

--- Track physical gains and losses only for counted receipts. Forget depleted vehicles.
-- At most 200 ids per counted load (10,000 receipts per ledger) plus the one recovery chain per job.
local function attribute(haul, assigned)
    local loading = haul.kind == "load"
    local from, to = haul.base.holds, haul.last.holds
    for id in pairs(loading and to or from) do -- bound: GameCargo's 200 vehicles per receipt
        local change = (to[id] or 0) - (from[id] or 0)
        if (loading and change > 0) or (not loading and change < 0) then
            local amount = (assigned[id] or 0) + change
            assigned[id] = amount > 0 and amount or nil
        end
    end
end

--- Refuse uncovered transfers before writing to the append-only ledger.
local function record(haul, job)
    if haul.kind ~= "load" and not covered(haul, haul.assigned[job.id] or {}) then
        return nil, "transfer exceeds the amount on the carrier"
    end
    local id, reason = Receipts.nextId(haul.ledger, job.id)
    if not id then
        return nil, reason
    end
    local before, after = place(haul.base, haul.kind), place(haul.last, haul.kind)
    local transfer = {
        id = id, job = job.id, epoch = haul.epoch, claimant = job.claimant, kind = haul.kind,
        place = after.name, cargo = job.cargo, unit = "l", carrier = haul.last.carrier,
        tolerance = haul.tolerance, carrierBefore = haul.base.litres, carrierAfter = haul.last.litres,
    }
    if before and before.name == after.name and before.stock ~= nil and after.stock ~= nil then
        transfer.placeBefore, transfer.placeAfter = before.stock, after.stock
    end
    return Receipts.record(haul.ledger, transfer)
end

--- Update attribution only after the ledger has accepted a counted transfer.
local function count(haul, board, job)
    if haul.kind ~= "load" and haul.ground then
        haul.notice = "bullshift_haul_ground"
        return
    end
    local entry, reason = record(haul, job)
    if not entry then
        haul.notice = "bullshift_haul_refused"
        pcall(haul.log, "BullShift: receipt refused: " .. reason)
    elseif entry.state == "mismatch" then
        haul.notice = "bullshift_haul_disputed"
    else
        haul.notice = nil
        attribute(haul, haul.assigned[job.id])
        pcall(haul.log, string.format("BullShift: receipt %s %s %g l at %s, %s",
            entry.id, entry.kind, entry.quantity, entry.place, entry.state))
        local ok, problem = custody(haul, board, job, entry)
        if job.state == "finished" then haul.assigned[job.id] = nil end
        if not ok then
            pcall(haul.log, "BullShift: board refused " .. entry.id .. ": " .. problem)
        end
    end
end

local function rebase(haul, seen)
    haul.closing = nil
    haul.base, haul.last = seen, seen
    haul.kind, haul.ground, haul.still = nil, false, 0
end

--- Close once at the last reading. Never attribute a previous holder's transfer to a new claim.
local function close(haul, board, job)
    if haul.kind and haul.job == job.id and haul.epoch == job.claimEpoch then
        count(haul, board, job)
        rebase(haul, haul.last)
    end
end

--- Keep only the endpoint, even if the previous holder moved less than the tolerance.
function Haul.flush(haul, board, job)
    close(haul, board, job)
    if haul.job == job.id and haul.epoch == job.claimEpoch and job.state ~= "finished" then
        haul.closing = { job = Board.get(board, job.id), epoch = haul.epoch, reading = haul.last }
    end
end

local function direction(seen, change)
    if change > 0 then
        if seen.source then return "load" end
    elseif change < 0 then
        if seen.destination then return "unload" end
        if seen.source then return "giveBack" end
    end
end

--- End at the old endpoint before measuring any movement in the opposite direction.
local function extend(haul, board, job, seen, seconds)
    local current = place(seen, haul.kind)
    local step = seen.litres - haul.last.litres
    local reversed = haul.kind == "load" and step < 0 or haul.kind ~= "load" and step > 0
    if not current or current.name ~= place(haul.last, haul.kind).name or reversed then
        close(haul, board, job)
        return false
    end
    haul.last = seen
    haul.ground = haul.ground or seen.ground
    haul.still = step == 0 and haul.still + seconds or 0
    if step == 0 and haul.still >= haul.settle - 1e-9 then
        close(haul, board, job)
    end
    return true
end

--- A new claim may measure only the movement since its immediate predecessor's closing sample.
local function handover(closing, board, job, seen, seconds, gap)
    if not closing or closing.epoch ~= job.handoffFrom or closing.job ~= Board.get(board, job.id)
        or seconds > gap then return nil end
    local prior = closing.reading
    local kind = direction(seen, seen.litres - prior.litres)
    local before = kind and place(prior, kind)
    if before and before.name == place(seen, kind).name then return prior end
end

local function station(item)
    if item then return { name = item.name, stock = item.stock } end
end

--- Copy carrier, chain, vehicle holdings, litres, ground and each reachable place (name, optional stock).
-- Seconds measure elapsed time since the preceding sample. On a chain switch close against the old chain only.
function Haul.observe(haul, board, job, reading, seconds)
    local seen = { carrier = reading.carrier, chain = reading.chain, litres = reading.litres + 0.0,
        ground = reading.ground, source = station(reading.source), destination = station(reading.destination) }
    seen.holds, seen.ids = snapshot(reading)
    local changed = haul.job ~= job.id or haul.epoch ~= job.claimEpoch
    local closing = haul.closing
    haul.closing = nil
    if changed then Haul.prune(haul, board) end
    recover(haul, job, seen)
    if changed then
        Haul.reset(haul)
        haul.job, haul.epoch = job.id, job.claimEpoch
        local prior = handover(closing, board, job, seen, seconds, haul.gap)
        rebase(haul, prior or seen)
        if not prior then return end
    end
    if seen.chain ~= haul.last.chain or seen.carrier ~= haul.last.carrier then
        Haul.flush(haul, board, job)
        rebase(haul, seen)
        return
    end
    local wasOpen = haul.kind ~= nil
    if wasOpen and extend(haul, board, job, seen, seconds) then
        return
    end
    local change = seen.litres - haul.base.litres
    local kind = direction(seen, change)
    if not kind or job.state == "finished" then
        rebase(haul, seen)
        return
    end
    local above = math.abs(change) > haul.tolerance
    if seconds > haul.gap then
        local before = place(haul.base, kind)
        if not before or before.name ~= place(seen, kind).name then
            if above then
                pcall(haul.log, string.format("BullShift: cargo changed between readings, not counted: %+g l", change))
            end
            rebase(haul, seen)
            return
        end
    end
    haul.last = seen
    -- A short tip can end between samples, leaving only the initial discharge state as evidence.
    haul.ground = change < 0 and (haul.base.ground or haul.ground or seen.ground)
    if above then
        haul.kind = kind
    end
end

BullShiftHaul = Haul
return Haul

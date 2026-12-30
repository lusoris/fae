-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Measure one claimed job's loads, returns and deliveries without game calls (issues 158, 159 and 161).
-- Keep the settled reading through small steps. Close a transfer on settling, departure, reversal,
-- chain change or flush. A new trip or claim discards pending observations, never the ledger.
-- Ground tipping leaves no receipt. Disputes stay in the ledger without changing custody. Counted
-- receipts retain full readings even if custody is capped or the board refuses an update. A counted
-- load or unload starts a claimed job; a giveBack does not.
-- After a gap longer than 1.5 seconds, a new transfer needs the same station at the same end in the
-- baseline, even when the new reading closes the previous transfer. Otherwise rebase without
-- counting the new change and log changes above tolerance. The gap rule and the rounding correction
-- for capped custody have not been tried in the game. The default tolerance is one litre and the
-- settling time is two seconds.
-- In FS25 1.26.0.0 run 5, the 8000 l load and unload
-- matched within the default tolerance. Exact game quantisation remains unmeasured.
-- Load JobBoard and Receipts first. source() defines FaeHaul and dofile also returns it.

local Board, Receipts = FaeJobBoard, FaeReceipts
local Haul = {}

--- Use the save's ledger. The optional log receives complete lines, including the FAE prefix.
function Haul.new(ledger, options)
    options = options or {}
    return { ledger = ledger, tolerance = options.tolerance or 1.0, settle = options.settle or 2.0,
        gap = options.gap or 1.5, log = options.log or print }
end

--- Forget readings and notices on leaving a trip, even if the same claim is selected again.
function Haul.reset(haul)
    haul.job, haul.epoch, haul.base, haul.last = nil, nil, nil, nil
    haul.kind, haul.ground, haul.notice = nil, nil, nil
end

--- Guidance can use at most the recorded balance and the litres actually aboard.
function Haul.carried(haul, job, litres)
    local totals = assert(Receipts.totals(haul.ledger, job.id))
    return math.min(totals.onCarrier, litres)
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

local function record(haul, job)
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

local function count(haul, board, job)
    if haul.kind ~= "load" and haul.ground then
        haul.notice = "fae_haul_ground"
        return
    end
    local entry, reason = record(haul, job)
    if not entry then
        haul.notice = "fae_haul_refused"
        pcall(haul.log, "FAE: receipt refused: " .. reason)
    elseif entry.state == "mismatch" then
        haul.notice = "fae_haul_disputed"
    else
        haul.notice = nil
        pcall(haul.log, string.format("FAE: receipt %s %s %g l at %s, %s",
            entry.id, entry.kind, entry.quantity, entry.place, entry.state))
        local ok, problem = custody(haul, board, job, entry)
        if not ok then
            pcall(haul.log, "FAE: board refused " .. entry.id .. ": " .. problem)
        end
    end
end

local function rebase(haul, seen)
    haul.base, haul.last = seen, seen
    haul.kind, haul.ground, haul.still = nil, false, 0
end

--- Close once at the last reading. Never attribute a previous holder's transfer to a new claim.
function Haul.flush(haul, board, job)
    if haul.kind and haul.job == job.id and haul.epoch == job.claimEpoch then
        count(haul, board, job)
        rebase(haul, haul.last)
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
        Haul.flush(haul, board, job)
        return false
    end
    haul.last = seen
    haul.ground = haul.ground or seen.ground
    haul.still = step == 0 and haul.still + seconds or 0
    if step == 0 and haul.still >= haul.settle - 1e-9 then
        Haul.flush(haul, board, job)
    end
    return true
end

local function station(item)
    if item then return { name = item.name, stock = item.stock } end
end

--- Copy carrier, chain, litres, ground and each reachable place (name, optional stock).
-- Seconds measure elapsed time since the preceding sample. On a chain switch close against the old chain only.
function Haul.observe(haul, board, job, reading, seconds)
    local seen = { carrier = reading.carrier, chain = reading.chain, litres = reading.litres + 0.0,
        ground = reading.ground, source = station(reading.source), destination = station(reading.destination) }
    if haul.job ~= job.id or haul.epoch ~= job.claimEpoch then
        Haul.reset(haul)
        haul.job, haul.epoch = job.id, job.claimEpoch
        rebase(haul, seen)
        return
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
                pcall(haul.log, string.format("FAE: cargo changed between readings, not counted: %+g l", change))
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

FaeHaul = Haul
return Haul

-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Serialise board actions on the server for remote, local and single players (issue 152, VS08).
-- The server supplies the connection's claimant, applies each request once in arrival order and sends
-- parts after changes and on join. Refresh tracks ordered job ids, states, claimants, epochs, loaded and
-- delivered litres and carrier ids. Progress updates have not been tried in the game yet.
-- Use touch for other changes, leave on disconnect and reopen for player prefixes on load.
-- On Start, the holder confirms the amounts and carrier recorded under an earlier claim. Record them
-- under the present claim without a receipt. Leave current or never recorded custody untouched.
-- Clients may request actions and display complete mirrors.
-- They must never apply actions to their own copy. No game network, farm rights or client receipts here.
-- Requests carry at most five strings of up to 256 bytes each. BoardSave writes the board with an
-- empty ledger. A mirror keeps the last complete board and buffers at most one newer revision.
-- Load JobLifecycle, JobBoard, Receipts and BoardSave first. source() defines BullShiftSharedBoard.
-- dofile also returns it. Public calls return a result or nil and a reason.

local Lifecycle, Board, Receipts, Save = BullShiftJobLifecycle, BullShiftJobBoard, BullShiftReceipts, BullShiftBoardSave
local SharedBoard = {}
local SHARED, MIRROR = {}, {}
local BAD = "bullshift_shared_bad"
local ACTIONS = { claim = true, start = true, finish = true, handBack = true }
local STATES = { [Lifecycle.OPEN] = true, [Lifecycle.CLAIMED] = true,
    [Lifecycle.ACTIVE] = true, [Lifecycle.FINISHED] = true }
local ENTRIES = 64
-- Six BoardSave metadata entries, at most thirteen fields per job, one per retired id. At most 117 parts.
local MAX_PARTS = math.ceil((6 + 13 * Board.MAX_JOBS + Board.MAX_RETIRED) / ENTRIES)

local function plain(value)
    return type(value) == "table" and getmetatable(value) == nil
end

local function text(value)
    return type(value) == "string" and #value > 0 and #value <= 256 and not value:find("%c")
end

-- Count all keys, including named and sparse ones. Every key must occupy one of the counted slots.
local function stringCount(array, limit)
    if not plain(array) then return nil end
    local n = #array
    if n > limit then return nil end
    local count = 0
    for key, value in pairs(array) do -- bound: limit valid slots and the first invalid key
        if type(key) ~= "number" or key < 1 or key > n or key % 1 ~= 0 or type(value) ~= "string" then
            return nil
        end
        count = count + 1
    end
    if count == n then return n end
end

-- Decimal integers only. Do not let a fractional epoch round to the current one.
local function unsigned(value, maximum)
    if #value > 16 or not value:match("^%d+$") then return nil end
    local number = tonumber(value)
    if number <= maximum then return number end
end

local function quantity(value)
    return type(value) == "number" and value > 0 and value < math.huge
end

--- Validate the wire form both when making a request and on arrival, before any board lookup.
local function checked(request)
    local n = stringCount(request, 5)
    if not n then return nil, BAD end
    for i = 1, n do -- bound: five request strings
        if not text(request[i]) then return nil, BAD end
    end
    local action = request[1]
    if action == "clear" and n == 1 then return request end
    if action == "add" and n == 5 and request[3]:match("^[%d.eE+-]+$") and quantity(tonumber(request[3])) then
        return request
    end
    if ACTIONS[action] and n == 4 and STATES[request[3]] and unsigned(request[4], Lifecycle.MAX_EPOCH) then
        return request
    end
    return nil, BAD
end

function SharedBoard.new(board)
    local jobs, reason = Board.list(board)
    if not jobs then return nil, reason end
    return { [SHARED] = true, board = board, revision = 1 }
end

function SharedBoard.request(job, action)
    if not plain(job) or not ACTIONS[action] or type(job.claimEpoch) ~= "number"
        or not (job.claimEpoch >= 0 and job.claimEpoch <= Lifecycle.MAX_EPOCH and job.claimEpoch % 1 == 0) then
        return nil, BAD
    end
    return checked({ action, job.id, job.state, string.format("%.0f", job.claimEpoch) })
end

function SharedBoard.addRequest(spec)
    if not plain(spec) or not quantity(spec.quantity) then return nil, BAD end
    return checked({ "add", spec.cargo, string.format("%.17g", spec.quantity), spec.source, spec.destination })
end

function SharedBoard.clearRequest()
    return { "clear" }
end

local function valid(shared)
    return plain(shared) and shared[SHARED] == true and type(shared.revision) == "number"
        and shared.revision >= 1 and shared.revision <= Board.MAX_NUMBER and shared.revision % 1 == 0
end

local function writable(shared)
    return valid(shared) and shared.revision < Board.MAX_NUMBER
end

function SharedBoard.touch(shared)
    if not writable(shared) then return nil, BAD end
    shared.revision = shared.revision + 1
    return shared.revision
end

--- Remember values, since the host mutates jobs in place. Return the revision, advancing at most once.
function SharedBoard.refresh(shared)
    if not valid(shared) then return nil, BAD end
    local jobs, reason = Board.list(shared.board)
    if not jobs then return nil, reason end
    if #jobs > Board.MAX_JOBS then return nil, BAD end
    local previous = shared.observed
    if previous then
        local changed = #previous ~= #jobs
        for i, job in ipairs(jobs) do -- bound: Board.MAX_JOBS
            if changed then break end
            local old = previous[i]
            changed = old.id ~= job.id or old.state ~= job.state or old.claimant ~= job.claimant
                or old.claimEpoch ~= job.claimEpoch or old.loaded ~= job.loaded
                or old.delivered ~= job.delivered or old.carrier ~= job.carrier
        end
        if not changed then return shared.revision end
        local revision, problem = SharedBoard.touch(shared)
        if not revision then return nil, problem end
    end
    local observed = {}
    for i, job in ipairs(jobs) do -- bound: Board.MAX_JOBS
        observed[i] = { id = job.id, state = job.state, claimant = job.claimant, claimEpoch = job.claimEpoch,
            loaded = job.loaded, delivered = job.delivered, carrier = job.carrier }
    end
    shared.observed = observed
    return shared.revision
end

-- Follow BoardView.nextId, including the high water mark for retired numbered jobs.
local function add(board, request)
    local records, retired = Board.toRecords(board)
    if not records then return nil, retired end
    if #records >= Board.MAX_JOBS then return nil, "bullshift_reason_full" end
    local highest = 0
    for _, record in ipairs(records) do -- bound: Board.MAX_JOBS
        highest = math.max(highest, Board.numberOf(record.id) or 0)
    end
    for _, id in ipairs(retired) do -- bound: Board.MAX_RETIRED
        highest = math.max(highest, Board.numberOf(id) or 0)
    end
    if highest >= Board.MAX_NUMBER then return nil, "bullshift_reason_ids_used_up" end
    return Board.add(board, { id = "job-" .. string.format("%.0f", highest + 1),
        cargo = request[2], quantity = tonumber(request[3]), source = request[4], destination = request[5] })
end

local function act(board, claimant, request)
    local action, id = request[1], request[2]
    if action == "add" then return add(board, request) end
    if action == "clear" then return Board.removeFinished(board) end
    local job = Board.get(board, id)
    if not job then return nil, "bullshift_shared_gone" end
    if not plain(job) then return nil, BAD end
    local held = job.state == Lifecycle.CLAIMED or job.state == Lifecycle.ACTIVE
    if held and job.claimant ~= claimant then return nil, "bullshift_shared_taken" end
    local epoch = tonumber(request[4])
    if job.state ~= request[3] or job.claimEpoch ~= epoch then return nil, "bullshift_shared_changed" end
    if action == "claim" then return Board.claim(board, id, claimant) end
    if action == "start" and job.state == Lifecycle.CLAIMED then
        local custody, reason = Board.custody(board, id)
        if not custody then return nil, reason end
        if custody.observedEpoch > 0 and not custody.current then
            local ok, problem = Board.recordCustody(board, id, claimant, epoch, custody)
            if not ok then return nil, problem end
        end
    end
    return Board[action](board, id, claimant, epoch)
end

function SharedBoard.apply(shared, claimant, request)
    if not writable(shared) or not text(claimant) or not checked(request) then return nil, BAD end
    local result, reason = act(shared.board, claimant, request)
    if not result then return nil, reason end
    SharedBoard.touch(shared)
    return true
end

function SharedBoard.leave(shared, claimant)
    if not writable(shared) or not text(claimant) then return nil, BAD end
    local count, reason = Board.releaseClaimant(shared.board, claimant)
    if not count then return nil, reason end
    if count > 0 then SharedBoard.touch(shared) end
    return count
end

function SharedBoard.reopen(shared, prefix)
    if not writable(shared) or not text(prefix) then return nil, BAD end
    local records, reason = Board.toRecords(shared.board)
    if not records then return nil, reason end
    local claimants = {}
    for _, job in ipairs(records) do -- bound: Board.MAX_JOBS
        local name = job.claimant
        if name and name:sub(1, #prefix) == prefix then claimants[name] = true end
    end
    local count = 0
    for name in pairs(claimants) do -- bound: Board.MAX_JOBS distinct claimants
        local released, problem = Board.releaseClaimant(shared.board, name)
        if not released then return nil, problem end
        count = count + released
    end
    if count > 0 then SharedBoard.touch(shared) end
    return count
end

--- Append triples in BoardSave write order. Fill in the total only after the final entry.
function SharedBoard.parts(shared)
    if not valid(shared) then return nil, BAD end
    local revision = string.format("%.0f", shared.revision)
    local parts, part = {}, nil
    local function append(path, kind, value)
        if not part or #part == 3 + 3 * ENTRIES then
            part = { revision, tostring(#parts + 1), "" }
            parts[#parts + 1] = part
        end
        part[#part + 1], part[#part + 2], part[#part + 3] = path, kind, value
    end
    local xml = {
        setInt = function(path, value) append(path, "int", tostring(value)) end,
        setString = function(path, value) append(path, "string", value) end,
    }
    local ok, reason = Save.write(shared.board, xml, Receipts.new("bullshift"))
    if not ok then return nil, reason end
    if #parts > MAX_PARTS then return nil, BAD end
    for _, row in ipairs(parts) do -- bound: MAX_PARTS
        row[3] = tostring(#parts)
    end
    return parts
end

function SharedBoard.mirror()
    return { [MIRROR] = true, revision = 0 }
end

local function header(part)
    local n = stringCount(part, 3 + 3 * ENTRIES)
    if not n or n < 6 or n % 3 ~= 0 then return nil end
    local revision = unsigned(part[1], Board.MAX_NUMBER)
    local index, count = unsigned(part[2], MAX_PARTS), unsigned(part[3], MAX_PARTS)
    if not revision or revision < 1 or not index or index < 1 or not count or index > count then
        return nil
    end
    return revision, index, count, n
end

-- Copy each part before buffering it. The event reader may reuse its array for the next part.
local function entries(part, n)
    local copy = {}
    for i = 4, n, 3 do -- bound: ENTRIES triples
        local path, kind, value = part[i], part[i + 1], part[i + 2]
        if kind == "int" then
            value = unsigned(value, 2147483647)
            if not value then return nil end
        elseif kind ~= "string" then
            return nil
        end
        copy[#copy + 1] = { path = path, value = value }
    end
    return copy
end

-- Consume each path once, so duplicates, unexpected entries and wrong kinds cannot disappear on read.
local function read(pending)
    local values = {}
    for _, part in ipairs(pending.parts) do -- bound: MAX_PARTS
        for _, entry in ipairs(part) do -- bound: ENTRIES
            if values[entry.path] ~= nil then return nil, BAD end
            values[entry.path] = entry.value
        end
    end
    if values[Save.ROOT .. "#receiptCount"] ~= 0 then return nil, BAD end
    local function take(path, kind)
        local value = values[path]
        if type(value) ~= kind then return nil end
        values[path] = nil
        return value
    end
    local board, ledgerOrReason = Save.read({
        getInt = function(path) return take(path, "number") end,
        getString = function(path) return take(path, "string") end,
    })
    if not board then return nil, ledgerOrReason end
    if next(values) then return nil, BAD end
    return board
end

--- Only publish a complete, validated revision. Late parts never displace a newer assembly.
function SharedBoard.receive(mirror, part)
    if not plain(mirror) or mirror[MIRROR] ~= true or type(mirror.revision) ~= "number" then return nil, BAD end
    local revision, index, count, n = header(part)
    if not revision then return nil, BAD end
    local pending = mirror.pending
    if revision <= mirror.revision or (pending and revision < pending.revision) then return false end
    local copy = entries(part, n)
    if not copy then return nil, BAD end
    if not pending or revision > pending.revision then
        pending = { revision = revision, count = count, parts = {}, received = 0 }
        mirror.pending = pending
    elseif pending.count ~= count then
        return nil, BAD
    end
    if pending.parts[index] then return false end
    pending.parts[index] = copy
    pending.received = pending.received + 1
    if pending.received < count then return false end
    mirror.pending = nil
    local board, reason = read(pending)
    if not board then return nil, reason end
    mirror.board, mirror.revision = board, revision
    return board
end

BullShiftSharedBoard = SharedBoard
return SharedBoard

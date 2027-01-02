-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- View of the bullshift job board for one player who works it by hand.
--
-- A view holds the board, the selected job, whether the board is shown, the add form and one message line. It gives
-- both the full table of string rows for the menu dialog (`rows`, `select`, `nextStep`, `jobCount`) and the scrolled
-- twelve-line text window (`lines`, `move`). The module calls no game API.
-- BoardView.text translates bullshift_ keys and passes other refusal text through unchanged.
-- Single players and hosts apply requests to the shared board. A joined client sets view.send to send
-- requests and calls show only for complete server boards. Submission success on a client means sent.
-- Load JobLifecycle, JobBoard and SharedBoard with their dependencies first. source() defines BullShiftBoardView.
-- dofile also returns it. Public functions return a result or nil and a reason.

local JobLifecycle = BullShiftJobLifecycle or error("load lua/bullshift/JobLifecycle.lua before lua/bullshift/BoardView.lua")
local JobBoard = BullShiftJobBoard or error("load lua/bullshift/JobBoard.lua before lua/bullshift/BoardView.lua")
local SharedBoard = BullShiftSharedBoard or error("load lua/bullshift/SharedBoard.lua before lua/bullshift/BoardView.lua")
local BoardView = {}

--- Most job lines `lines` returns at once.
BoardView.MAX_LINES = 12
--- The fields the add form asks, in this order.
BoardView.FIELDS = { "cargo", "quantity", "source", "destination" }
--- The l10n key that names each field of the add form.
BoardView.FIELD_KEYS = {
    cargo = "bullshift_field_cargo",
    quantity = "bullshift_field_quantity",
    source = "bullshift_field_source",
    destination = "bullshift_field_destination",
}
local STATE_KEYS = {
    [JobLifecycle.OPEN] = "bullshift_state_open",
    [JobLifecycle.CLAIMED] = "bullshift_state_claimed",
    [JobLifecycle.ACTIVE] = "bullshift_state_active",
    [JobLifecycle.FINISHED] = "bullshift_state_finished",
}
local STEP_KEYS = {
    [JobLifecycle.OPEN] = "bullshift_button_claim",
    [JobLifecycle.CLAIMED] = "bullshift_button_start",
    [JobLifecycle.ACTIVE] = "bullshift_button_finish",
}
--- Private key that marks a table as a view made by this module.
local VIEW = {}
local HELPER = "helper:"

--- Return nil when `view` is a view made by `new`, else the reason key.
local function viewProblem(view)
    if type(view) ~= "table" or rawget(view, VIEW) ~= true or getmetatable(view) ~= nil then
        return "bullshift_reason_view"
    end
    return nil
end

--- Keep the selection inside 1..`count`, and 1 when there is no job.
local function clamp(selected, count)
    if type(selected) ~= "number" or selected ~= selected or selected < 1 or count < 1 then
        return 1
    end
    if selected > count then
        return count
    end
    return math.floor(selected)
end

--- Return the board's jobs after correcting the selection, or nil and the reason.
local function jobsOf(view)
    local problem = viewProblem(view)
    if problem ~= nil then
        return nil, problem
    end
    local jobs, refused = JobBoard.list(view.board)
    if jobs == nil then
        return nil, refused
    end
    view.selected = clamp(view.selected, #jobs)
    return jobs
end

--- Return the selected job, or nil and the reason.
local function selectedJob(view)
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    local job = jobs[view.selected]
    if job == nil then
        return nil, "bullshift_reason_no_job"
    end
    return job
end

--- Return a closed view of `board` with the first job selected and claimant "player", or nil and the reason.
function BoardView.new(board)
    local shared, problem = SharedBoard.new(board)
    if not shared then return nil, problem end
    return { [VIEW] = true, board = board, shared = shared, open = false, selected = 1, claimant = "player" }
end

--- Install a complete client board, following the selected id or clamping its old position.
function BoardView.show(view, board)
    local old, problem = jobsOf(view)
    if not old then return nil, problem end
    local jobs, reason = JobBoard.list(board)
    if not jobs then return nil, reason end
    local selected = old[view.selected]
    view.board, view.shared.board = board, board
    view.selected = clamp(view.selected, #jobs)
    for index, job in ipairs(jobs) do -- bound: JobBoard.MAX_JOBS
        if selected and job.id == selected.id then
            view.selected = index
            break
        end
    end
    return true
end

--- Show a closed board or close a shown one. Returns whether it is open now, or nil and the reason.
function BoardView.toggle(view)
    local problem = viewProblem(view)
    if problem ~= nil then
        return nil, problem
    end
    view.open = not view.open
    return view.open
end

--- Move the selection by `step` jobs, stopping at the first and the last. Returns the selection, or nil and reason.
function BoardView.move(view, step)
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    if type(step) ~= "number" or step ~= step or step % 1 ~= 0 then
        return nil, "bullshift_reason_step"
    end
    view.selected = clamp(view.selected + step, #jobs)
    return view.selected
end

--- Set the selection to job `index` inside 1..count. Returns the selection, or nil and the reason.
function BoardView.select(view, index)
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    if type(index) ~= "number" or index ~= index or index % 1 ~= 0 then
        return nil, "bullshift_reason_step"
    end
    if #jobs == 0 then
        return nil, "bullshift_reason_no_job"
    end
    if index < 1 or index > #jobs then
        return nil, "bullshift_reason_step"
    end
    view.selected = math.floor(index)
    return view.selected
end

--- Return the l10n key of the next step for job `index` (or the selection when `index` is nil),
-- or "bullshift_button_act" when there is no job there or its state has no next step.
function BoardView.nextStep(view, index)
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    local target = index == nil and view.selected or index
    if type(target) ~= "number" or target ~= target or target % 1 ~= 0 then
        return "bullshift_button_act"
    end
    local job = jobs[target]
    return (job ~= nil and STEP_KEYS[job.state]) or "bullshift_button_act"
end

--- Only a local view applies the request. A joined client waits for a new board.
local function submit(view, request)
    if view.send then return view.send(request) end
    return SharedBoard.apply(view.shared, view.claimant, request)
end

--- Request the next step from open to claimed, active and finished. Another holder gives bullshift_shared_taken.
function BoardView.act(view)
    local job, problem = selectedJob(view)
    if job == nil then
        return nil, problem
    end
    if job.state == JobLifecycle.FINISHED then
        return nil, "bullshift_reason_finished"
    end
    local action = job.state == JobLifecycle.OPEN and "claim"
        or job.state == JobLifecycle.CLAIMED and "start" or "finish"
    local request, reason = SharedBoard.request(job, action)
    if not request then return nil, reason end
    return submit(view, request)
end

--- Hand the selected claimed or active job back. Returns true, or nil and the reason.
function BoardView.release(view)
    local job, problem = selectedJob(view)
    if job == nil then
        return nil, problem
    end
    if job.state ~= JobLifecycle.CLAIMED and job.state ~= JobLifecycle.ACTIVE then
        return nil, "bullshift_reason_not_held"
    end
    local request, reason = SharedBoard.request(job, "handBack")
    if not request then return nil, reason end
    return submit(view, request)
end

--- Clear finished jobs and clamp the selection. Return the number removed locally, zero on a client,
-- or nil and the reason on refusal.
function BoardView.clear(view)
    local before, problem = jobsOf(view)
    if not before then return nil, problem end
    local ok, refused = submit(view, SharedBoard.clearRequest())
    if not ok then return nil, refused end
    if view.send then return 0 end
    local after, reason = jobsOf(view)
    if not after then return nil, reason end
    return #before - #after
end

--- Start the add form, dropping an unfinished one. Returns the first field, or nil and the reason: a full board
-- is refused before any field is asked.
function BoardView.startAdd(view)
    local jobs, problem = jobsOf(view)
    if not jobs then return nil, problem end
    if #jobs >= JobBoard.MAX_JOBS then return nil, "bullshift_reason_full" end
    view.form = { step = 1, values = {} }
    return BoardView.FIELDS[1]
end

--- Return the field the add form asks now, or nil and the reason.
function BoardView.field(view)
    local problem = viewProblem(view)
    if problem ~= nil then
        return nil, problem
    end
    if view.form == nil then
        return nil, "bullshift_reason_not_adding"
    end
    return BoardView.FIELDS[view.form.step]
end

--- Drop the add form. Returns true, or nil and the reason when no form is open.
function BoardView.cancelAdd(view)
    local field, problem = BoardView.field(view)
    if field == nil then
        return nil, problem
    end
    view.form = nil
    return true
end

--- Read a quantity with a decimal comma or point, refusing ambiguous three-decimal groups such as 5,000 or 12.000.
-- Returns a finite number above zero, or nil.
local function quantityOf(text)
    local plain = string.gsub(text, ",", ".")
    if not (string.match(plain, "^%d+%.?%d*$") or string.match(plain, "^%.%d+$")) then
        return nil
    end
    if string.match(plain, "^0*[1-9]%d*%.%d%d%d$") then
        return nil
    end
    local number = tonumber(plain)
    if number == nil or number <= 0 or number == math.huge then
        return nil
    end
    return number
end

--- Answer the field the add form asks. Returns "next" or "added", or nil and the reason. A blank text or a bad
-- quantity leaves the form at the same field; a board that refuses the job ends the form.
function BoardView.answer(view, text)
    local field, problem = BoardView.field(view)
    if field == nil then
        return nil, problem
    end
    if type(text) ~= "string" or string.match(text, "^%s*$") then
        return nil, "bullshift_reason_blank"
    end
    local value = string.match(text, "^%s*(.-)%s*$")
    if field == "quantity" then
        value = quantityOf(value)
        if value == nil then
            return nil, "bullshift_reason_quantity"
        end
    end
    view.form.values[field] = value
    if view.form.step == #BoardView.FIELDS then
        local request, reason = SharedBoard.addRequest(view.form.values)
        view.form = nil
        if not request then return nil, reason end
        local ok, refused = submit(view, request)
        if not ok then return nil, refused end
        return "added"
    end
    view.form.step = view.form.step + 1
    return "next"
end

--- Set the message line to `reason`, or clear it with nil. Returns true, or nil and the reason.
function BoardView.say(view, reason)
    local problem = viewProblem(view)
    if problem ~= nil then
        return nil, problem
    end
    if reason ~= nil and type(reason) ~= "string" then
        return nil, "bullshift_reason_view"
    end
    view.message = reason
    return true
end

--- Return the text of a reason or key: a "bullshift_" key through `translate`, any other text as it is.
-- A `translate` that fails or returns no string leaves the key. Returns the text, or nil and the reason.
function BoardView.text(reason, translate)
    if type(reason) ~= "string" then
        return nil, "bullshift_reason_view"
    end
    if type(translate) ~= "function" then
        return nil, "bullshift_reason_translate"
    end
    if not string.match(reason, "^bullshift_") then
        return reason
    end
    local ok, result = pcall(translate, reason)
    if ok and type(result) == "string" then
        return result
    end
    return reason
end

--- Return one job's fields as strings, translating the player and any helper: claimant.
-- A joined client (view.send set) does not know its own claimant, so it shows every player claimant as stored.
local function jobRow(view, job, translate)
    local claimant = job.claimant or "-"
    if job.claimant == view.claimant and not view.send then
        claimant = BoardView.text("bullshift_claimant_player", translate)
    elseif string.sub(claimant, 1, #HELPER) == HELPER then
        claimant = BoardView.text("bullshift_claimant_helper", translate)
    end
    return {
        id = job.id,
        cargo = job.cargo,
        quantity = string.format("%.14g", job.quantity),
        source = job.source,
        destination = job.destination,
        state = BoardView.text(STATE_KEYS[job.state], translate),
        claimant = claimant,
    }
end

--- Return all jobs as an array of { id, cargo, quantity, source, destination, state, claimant } strings,
-- in board order without cutting at MAX_LINES, or nil and the reason.
function BoardView.rows(view, translate)
    if type(translate) ~= "function" then
        return nil, "bullshift_reason_translate"
    end
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    local result = {}
    for index, job in ipairs(jobs) do -- bound: MAX_JOBS jobs
        result[index] = jobRow(view, job, translate)
    end
    return result
end

--- Return one job's line built from its row: cargo, quantity, source, destination, state and claimant.
local function jobLine(row)
    return string.format("%s | %s | %s -> %s | %s | %s", row.cargo, row.quantity, row.source, row.destination,
        row.state, row.claimant)
end

--- Return the board's job count and translated unit word ("bullshift_job" for 1, else "bullshift_jobs"),
-- or nil and the reason.
function BoardView.jobCount(view, translate)
    if type(translate) ~= "function" then
        return nil, "bullshift_reason_translate"
    end
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    local key = #jobs == 1 and "bullshift_job" or "bullshift_jobs"
    return #jobs, BoardView.text(key, translate)
end

--- Return the lines to show as an array of { text, selected }: a title with the count of all jobs, at most
-- MAX_LINES jobs around the selection, the message when there is one, and a hint. Or nil and the reason.
function BoardView.lines(view, translate)
    local allRows, problem = BoardView.rows(view, translate)
    if allRows == nil then
        return nil, problem
    end
    local count, word = BoardView.jobCount(view, translate)
    local title = BoardView.text("bullshift_title", translate) .. " - " .. count .. " " .. word
    local lines = { { text = title, selected = false } }
    local last = math.max(1, #allRows - BoardView.MAX_LINES + 1)
    local first = math.min(math.max(1, view.selected - math.floor(BoardView.MAX_LINES / 2)), last)
    for index = first, math.min(#allRows, first + BoardView.MAX_LINES - 1) do -- bound: MAX_LINES jobs
        local selected = index == view.selected
        local marker = selected and "> " or "  "
        lines[#lines + 1] = { text = marker .. jobLine(allRows[index]), selected = selected }
    end
    if view.message ~= nil then
        lines[#lines + 1] = { text = BoardView.text(view.message, translate), selected = false }
    end
    lines[#lines + 1] = { text = BoardView.text("bullshift_hint", translate), selected = false }
    return lines
end

BullShiftBoardView = BoardView
return BoardView

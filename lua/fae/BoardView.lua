-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- View of the fae job board for one player who works it by hand.
--
-- A view holds the board, the selected job, whether the board is shown, the add form and one message line. It gives
-- both the full table of string rows for the menu dialog (`rows`, `select`, `nextStep`, `jobCount`) and the scrolled
-- twelve-line text window (`lines`, `move`). The module calls no game API and holds no English or German sentence:
-- every text of its own is an l10n key that the caller's `translate(key)` turns into text. A reason is such a key (it
-- starts with "fae_"), or the refusal of lua/fae/JobBoard.lua, which is passed on as it is.
--
-- Every function returns a result or `nil` plus a reason; none raises. Load lua/fae/JobLifecycle.lua and
-- lua/fae/JobBoard.lua first. Loaded with `source()` this module defines the global `FaeBoardView`; loaded with
-- `dofile` it also returns the table.

local JobLifecycle = FaeJobLifecycle or error("load lua/fae/JobLifecycle.lua before lua/fae/BoardView.lua")
local JobBoard = FaeJobBoard or error("load lua/fae/JobBoard.lua before lua/fae/BoardView.lua")

local BoardView = {}

--- Most job lines `lines` returns at once.
BoardView.MAX_LINES = 12
--- The fields the add form asks, in this order.
BoardView.FIELDS = { "cargo", "quantity", "source", "destination" }
--- The l10n key that names each field of the add form.
BoardView.FIELD_KEYS = {
    cargo = "fae_field_cargo",
    quantity = "fae_field_quantity",
    source = "fae_field_source",
    destination = "fae_field_destination",
}
local STATE_KEYS = {
    [JobLifecycle.OPEN] = "fae_state_open",
    [JobLifecycle.CLAIMED] = "fae_state_claimed",
    [JobLifecycle.ACTIVE] = "fae_state_active",
    [JobLifecycle.FINISHED] = "fae_state_finished",
}
local STEP_KEYS = {
    [JobLifecycle.OPEN] = "fae_button_claim",
    [JobLifecycle.CLAIMED] = "fae_button_start",
    [JobLifecycle.ACTIVE] = "fae_button_finish",
}
--- `answer` counts job numbers up to this one, the board's largest numbered id.
local MAX_NUMBER = JobBoard.MAX_NUMBER
--- Private key that marks a table as a view made by this module.
local VIEW = {}

--- Return nil when `view` is a view made by `new`, else the reason key.
local function viewProblem(view)
    if type(view) ~= "table" or rawget(view, VIEW) ~= true or getmetatable(view) ~= nil then
        return "fae_reason_view"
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
        return nil, "fae_reason_no_job"
    end
    return job
end

--- Return a closed view of `board` with the first job selected and claimant "player", or nil and the reason.
function BoardView.new(board)
    local jobs, problem = JobBoard.list(board)
    if jobs == nil then
        return nil, problem
    end
    return { [VIEW] = true, board = board, open = false, selected = 1, claimant = "player" }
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
        return nil, "fae_reason_step"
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
        return nil, "fae_reason_step"
    end
    if #jobs == 0 then
        return nil, "fae_reason_no_job"
    end
    if index < 1 or index > #jobs then
        return nil, "fae_reason_step"
    end
    view.selected = math.floor(index)
    return view.selected
end

--- Return the l10n key of the next step for job `index` (or the selection when `index` is nil),
-- or "fae_button_act" when there is no job there or its state has no next step.
function BoardView.nextStep(view, index)
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    local target = index == nil and view.selected or index
    if type(target) ~= "number" or target ~= target or target % 1 ~= 0 then
        return "fae_button_act"
    end
    local job = jobs[target]
    return (job ~= nil and STEP_KEYS[job.state]) or "fae_button_act"
end

--- Take the selected job one step on: open to claimed, claimed to active, active to finished.
-- Returns true, or nil and the reason: a finished job, or JobBoard's refusal (a job another claimant holds).
function BoardView.act(view)
    local job, problem = selectedJob(view)
    if job == nil then
        return nil, problem
    end
    if job.state == JobLifecycle.FINISHED then
        return nil, "fae_reason_finished"
    end
    if job.state == JobLifecycle.OPEN then
        local epoch, refused = JobBoard.claim(view.board, job.id, view.claimant)
        if epoch == nil then
            return nil, refused
        end
        return true
    end
    if job.state == JobLifecycle.CLAIMED then
        return JobBoard.start(view.board, job.id, view.claimant, job.claimEpoch)
    end
    return JobBoard.finish(view.board, job.id, view.claimant, job.claimEpoch)
end

--- Hand the selected claimed or active job back. Returns true, or nil and the reason.
function BoardView.release(view)
    local job, problem = selectedJob(view)
    if job == nil then
        return nil, problem
    end
    if job.state ~= JobLifecycle.CLAIMED and job.state ~= JobLifecycle.ACTIVE then
        return nil, "fae_reason_not_held"
    end
    return JobBoard.handBack(view.board, job.id, view.claimant, job.claimEpoch)
end

--- Return nil when the board takes one more job, else the reason.
local function roomProblem(board)
    local jobs, refused = JobBoard.list(board)
    if jobs == nil then
        return refused
    end
    if #jobs >= JobBoard.MAX_JOBS then
        return "fae_reason_full"
    end
    return nil
end

--- Remove the finished jobs and correct the selection. Returns the number removed, or nil and the reason.
function BoardView.clear(view)
    local problem = viewProblem(view)
    if problem ~= nil then
        return nil, problem
    end
    local removed, refused = JobBoard.removeFinished(view.board)
    if removed == nil then
        return nil, refused
    end
    local jobs, listProblem = jobsOf(view)
    if jobs == nil then
        return nil, listProblem
    end
    return removed
end

--- Start the add form, dropping an unfinished one. Returns the first field, or nil and the reason: a full board
-- is refused before any field is asked.
function BoardView.startAdd(view)
    local problem = viewProblem(view) or roomProblem(view.board)
    if problem ~= nil then
        return nil, problem
    end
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
        return nil, "fae_reason_not_adding"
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
    if string.match(plain, "^[1-9]%d?%d?%.%d%d%d$") then
        return nil
    end
    local number = tonumber(plain)
    if number == nil or number <= 0 or number == math.huge then
        return nil
    end
    return number
end

--- Return "job-<n>" with n one above the highest number among the board's jobs and retired ids, or nil and reason.
-- JobBoard.numberOf says which ids carry a number; one above MAX_NUMBER is of another form and does not count.
local function nextId(board)
    local records, retired = JobBoard.toRecords(board)
    if records == nil then
        return nil, retired
    end
    local used = {}
    for _, record in ipairs(records) do -- bound: MAX_JOBS records
        used[#used + 1] = record.id
    end
    for _, id in ipairs(retired) do -- bound: MAX_RETIRED ids
        used[#used + 1] = id
    end
    local highest = 0
    for _, id in ipairs(used) do -- bound: MAX_JOBS + MAX_RETIRED ids
        local number = JobBoard.numberOf(id)
        if number ~= nil and number > highest then
            highest = number
        end
    end
    if highest >= MAX_NUMBER then
        return nil, "fae_reason_ids_used_up"
    end
    return "job-" .. string.format("%.0f", highest + 1)
end

--- Add the job the filled form describes and end the form. Returns "added", or nil and the reason.
local function addJob(view)
    local values = view.form.values
    view.form = nil
    local full = roomProblem(view.board)
    if full ~= nil then
        return nil, full
    end
    local id, problem = nextId(view.board)
    if id == nil then
        return nil, problem
    end
    local job, refused = JobBoard.add(view.board, {
        id = id,
        cargo = values.cargo,
        quantity = values.quantity,
        source = values.source,
        destination = values.destination,
    })
    if job == nil then
        return nil, refused
    end
    return "added"
end

--- Answer the field the add form asks. Returns "next" or "added", or nil and the reason. A blank text or a bad
-- quantity leaves the form at the same field; a board that refuses the job ends the form.
function BoardView.answer(view, text)
    local field, problem = BoardView.field(view)
    if field == nil then
        return nil, problem
    end
    if type(text) ~= "string" or string.match(text, "^%s*$") then
        return nil, "fae_reason_blank"
    end
    local value = string.match(text, "^%s*(.-)%s*$")
    if field == "quantity" then
        value = quantityOf(value)
        if value == nil then
            return nil, "fae_reason_quantity"
        end
    end
    view.form.values[field] = value
    if view.form.step == #BoardView.FIELDS then
        return addJob(view)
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
        return nil, "fae_reason_view"
    end
    view.message = reason
    return true
end

--- Return the text of a reason or key: a "fae_" key through `translate`, any other text as it is.
-- A `translate` that fails or returns no string leaves the key. Returns the text, or nil and the reason.
function BoardView.text(reason, translate)
    if type(reason) ~= "string" then
        return nil, "fae_reason_view"
    end
    if type(translate) ~= "function" then
        return nil, "fae_reason_translate"
    end
    if not string.match(reason, "^fae_") then
        return reason
    end
    local ok, result = pcall(translate, reason)
    if ok and type(result) == "string" then
        return result
    end
    return reason
end

--- Return one job's fields as strings: cargo, quantity, source, destination, state and claimant.
local function jobRow(view, job, translate)
    local claimant = job.claimant or "-"
    if job.claimant == view.claimant then
        claimant = BoardView.text("fae_claimant_player", translate)
    end
    return {
        cargo = job.cargo,
        quantity = string.format("%.14g", job.quantity),
        source = job.source,
        destination = job.destination,
        state = BoardView.text(STATE_KEYS[job.state], translate),
        claimant = claimant,
    }
end

--- Return all jobs as an array of { cargo, quantity, source, destination, state, claimant } strings,
-- in board order without cutting at MAX_LINES, or nil and the reason.
function BoardView.rows(view, translate)
    if type(translate) ~= "function" then
        return nil, "fae_reason_translate"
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

--- Return the board's job count and translated unit word ("fae_job" for 1, else "fae_jobs"),
-- or nil and the reason.
function BoardView.jobCount(view, translate)
    if type(translate) ~= "function" then
        return nil, "fae_reason_translate"
    end
    local jobs, problem = jobsOf(view)
    if jobs == nil then
        return nil, problem
    end
    local key = #jobs == 1 and "fae_job" or "fae_jobs"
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
    local title = BoardView.text("fae_title", translate) .. " - " .. count .. " " .. word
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
    lines[#lines + 1] = { text = BoardView.text("fae_hint", translate), selected = false }
    return lines
end

FaeBoardView = BoardView
return BoardView

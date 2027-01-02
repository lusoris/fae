-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/BoardView.lua, run outside the game.
-- usage: lua5.1 board_view_spec.lua <JobLifecycle.lua> <JobBoard.lua> <Receipts.lua> <BoardSave.lua>
--        <SharedBoard.lua> <BoardView.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

local Jobs = dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
local Save = dofile(arg[4])
dofile(arg[5])
local View = dofile(arg[6])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused

--- Translate a key into a marked copy of itself.
local function tr(key)
    return "<" .. key .. ">"
end

--- Return a view of a board holding `count` open jobs job-1 .. job-<count>.
local function viewWith(count)
    local board = Board.new()
    for index = 1, count do -- bound: count given
        assert(Board.add(board, {
            id = "job-" .. index,
            cargo = "WHEAT" .. index,
            quantity = 100,
            source = "silo",
            destination = "mill",
        }))
    end
    return assert(View.new(board))
end

--- Answer the four fields of the add form and return the last result and reason.
local function fill(view, cargo, quantity)
    assert(View.startAdd(view))
    assert(View.answer(view, cargo))
    assert(View.answer(view, quantity))
    assert(View.answer(view, "silo"))
    return View.answer(view, "mill")
end

--- Return the texts of the view's lines joined with newlines.
local function textOf(view)
    local texts = {}
    for index, line in ipairs(assert(View.lines(view, tr))) do -- bound: lines given
        texts[index] = line.text
    end
    return table.concat(texts, "\n")
end

case("a new view is closed, selects the first job and claims as player", function()
    local view = viewWith(2)
    expectEqual(view.open, false, "open")
    expectEqual(view.selected, 1, "selected")
    expectEqual(view.claimant, "player", "claimant")
    expectEqual(View.toggle(view), true, "first toggle")
    expectEqual(View.toggle(view), false, "second toggle")
end)

case("the selection stays inside the job count", function()
    local view = viewWith(3)
    expectEqual(View.move(view, -1), 1, "above the first")
    expectEqual(View.move(view, 1), 2, "one down")
    expectEqual(View.move(view, 10), 3, "below the last")
    local empty = viewWith(0)
    expectEqual(View.move(empty, 1), 1, "no jobs, down")
    expectEqual(View.move(empty, -1), 1, "no jobs, up")
    expectRefused("bullshift_reason_no_job", View.act(empty))
    expectRefused("bullshift_reason_no_job", View.release(empty))
    expectRefused("bullshift_reason_step", View.move(view, 0.5))
end)

case("act takes a job one step per call and refuses a finished one", function()
    local view = viewWith(1)
    local job = assert(Board.get(view.board, "job-1"))
    for _, state in ipairs({ Jobs.CLAIMED, Jobs.ACTIVE, Jobs.FINISHED }) do -- bound: three states
        assert(View.act(view))
        expectEqual(job.state, state, "state after act")
    end
    expectEqual(job.claimant, "player", "claimant")
    expectRefused("bullshift_reason_finished", View.act(view))
end)

case("act uses the current claim epoch of a job claimed before", function()
    local view = viewWith(1)
    assert(View.act(view))
    assert(View.release(view))
    assert(View.act(view))
    assert(View.act(view))
    expectEqual(Board.get(view.board, "job-1").state, Jobs.ACTIVE, "state")
end)

case("act shows the board's refusal for a job another claimant holds", function()
    local view = viewWith(1)
    assert(Board.claim(view.board, "job-1", "other"))
    expectRefused("bullshift_shared_taken", View.act(view))
    expectRefused("bullshift_shared_taken", View.release(view))
    expectEqual(Board.get(view.board, "job-1").state, Jobs.CLAIMED, "state unchanged")
end)

case("release hands back a claimed or active job and refuses the rest", function()
    local view = viewWith(1)
    local job = Board.get(view.board, "job-1")
    expectRefused("bullshift_reason_not_held", View.release(view))
    for steps = 1, 2 do -- bound: claimed, active
        for _ = 1, steps do -- bound: two steps
            assert(View.act(view))
        end
        assert(View.release(view))
        expectEqual(job.state, Jobs.OPEN, "released after " .. steps)
    end
    for _ = 1, 3 do -- bound: three steps to finished
        assert(View.act(view))
    end
    expectRefused("bullshift_reason_not_held", View.release(view))
end)

case("clear removes finished jobs and corrects the selection", function()
    local view = viewWith(3)
    View.move(view, 2)
    for _ = 1, 3 do -- bound: three steps to finished
        assert(View.act(view))
    end
    expectEqual(View.clear(view), 1, "removed")
    expectEqual(view.selected, 2, "selected")
end)

case("the add form asks four fields in order and adds the job", function()
    local view = viewWith(0)
    expectEqual(View.startAdd(view), "cargo", "first")
    expectEqual(View.answer(view, " Wheat "), "next", "cargo")
    expectEqual(View.field(view), "quantity", "second")
    expectEqual(View.answer(view, "12,5"), "next", "quantity")
    expectEqual(View.field(view), "source", "third")
    expectEqual(View.answer(view, "North"), "next", "source")
    expectEqual(View.field(view), "destination", "fourth")
    expectEqual(View.answer(view, "South"), "added", "destination")
    local job = assert(Board.get(view.board, "job-1"))
    expectEqual(job.cargo, "Wheat", "cargo")
    expectEqual(job.quantity, 12.5, "quantity")
    expectEqual(job.source, "North", "source")
    expectEqual(job.destination, "South", "destination")
    expectRefused("bullshift_reason_not_adding", View.field(view))
    expectEqual(fill(view, "Oat", "7.25"), "added", "decimal point")
    expectEqual(Board.get(view.board, "job-2").quantity, 7.25, "point quantity")
end)

case("a bad quantity or a blank text is refused and the field asked again", function()
    local view = viewWith(0)
    assert(View.startAdd(view))
    expectRefused("bullshift_reason_blank", View.answer(view, "   "))
    expectRefused("bullshift_reason_blank", View.answer(view, nil))
    expectEqual(View.field(view), "cargo", "cargo again")
    assert(View.answer(view, "Wheat"))
    local huge = string.rep("9", 400)
    local bad = { "0", "-5", "abc", "1,2,3", "inf", "nan", "1e3", "0x10", huge, ".", "0,0" }
    for _, text in ipairs(bad) do -- bound: texts above
        expectRefused("bullshift_reason_quantity", View.answer(view, text))
        expectEqual(View.field(view), "quantity", "quantity again after " .. text)
    end
end)

case("ambiguous three-decimal groups are refused while unambiguous decimals pass", function()
    local view = viewWith(0)
    assert(View.startAdd(view))
    assert(View.answer(view, "Wheat"))
    local ambiguous = {
        "5,000", "5.000", "12,000", "12.000", "1,250", "1.250", "125,000", "125.000",
        "1000,000", "05,000", "0005.000", "5000,125", "5000.125",
    }
    for _, text in ipairs(ambiguous) do -- bound: thirteen ambiguous texts
        expectRefused("bullshift_reason_quantity", View.answer(view, text))
        expectEqual(View.field(view), "quantity", "quantity again after " .. text)
    end
    assert(View.cancelAdd(view))
    local accepted = {
        { "0,125", 0.125 }, { "0.125", 0.125 }, { ".125", 0.125 }, { "000,125", 0.125 },
        { "2,5", 2.5 }, { "2.5", 2.5 },
        { "2,50", 2.5 }, { "2.50", 2.5 },
        { "5000", 5000 },
        { "1000,5", 1000.5 }, { "1000,0000", 1000 },
        { "1,2500", 1.25 }, { "1.2500", 1.25 },
    }
    for index, pair in ipairs(accepted) do -- bound: thirteen accepted quantities
        expectEqual(fill(view, "C" .. index, pair[1]), "added", "accepted " .. pair[1])
        expectEqual(Board.get(view.board, "job-" .. index).quantity, pair[2], "value " .. pair[1])
    end
end)

case("cancel drops the form", function()
    local view = viewWith(0)
    expectRefused("bullshift_reason_not_adding", View.cancelAdd(view))
    assert(View.startAdd(view))
    assert(View.cancelAdd(view))
    expectRefused("bullshift_reason_not_adding", View.answer(view, "x"))
end)

case("a new job id is one above the highest of jobs and retired ids", function()
    local board = assert(Board.fromRecords({}, { "job-9", "custom" }))
    local view = assert(View.new(board))
    assert(fill(view, "a", "1"))
    assert(Board.get(board, "job-10"), "above the retired id")
    for _ = 1, 3 do -- bound: three steps to finished
        assert(View.act(view))
    end
    assert(View.clear(view))
    assert(fill(view, "b", "1"))
    assert(Board.get(board, "job-11"), "the removed id is not reused")
end)

--- Put an open job `id` on `board`.
local function put(board, id)
    assert(Board.add(board, { id = id, cargo = "a", quantity = 1, source = "b", destination = "c" }))
end

case("an id above the largest number does not count for the next job id", function()
    local board = assert(Board.fromRecords({}, { "job-3", "job-99999999999999999999" }))
    put(board, "job-9007199254740992")
    put(board, "job-7")
    expectEqual(fill(assert(View.new(board)), "a", "1"), "added", "added")
    assert(Board.get(board, "job-8"), "one above the highest numbered id")
end)

case("the largest number is the last job id", function()
    local board = assert(Board.fromRecords({}, { "job-9007199254740990" }))
    local view = assert(View.new(board))
    expectEqual(fill(view, "a", "1"), "added", "the last number")
    assert(Board.get(board, "job-9007199254740991"), "the largest number")
    expectRefused("bullshift_reason_ids_used_up", fill(view, "b", "1"))
end)

case("a refusal of the board ends the form", function()
    local view = viewWith(Board.MAX_JOBS - 1)
    assert(View.startAdd(view))
    assert(View.answer(view, "a"))
    assert(View.answer(view, "1"))
    assert(View.answer(view, "silo"))
    assert(Board.add(view.board, { id = "other", cargo = "a", quantity = 1, source = "b", destination = "c" }))
    expectRefused("bullshift_reason_full", View.answer(view, "mill"))
    expectRefused("bullshift_reason_not_adding", View.field(view))
    expectEqual(#assert(Board.list(view.board)), Board.MAX_JOBS, "jobs")
end)

case("a full board is refused before the first field is asked", function()
    local room = viewWith(Board.MAX_JOBS - 1)
    expectEqual(fill(room, "a", "1"), "added", "the last free place")
    local full = viewWith(Board.MAX_JOBS)
    expectRefused("bullshift_reason_full", View.startAdd(full))
    expectRefused("bullshift_reason_not_adding", View.field(full))
end)

--- Return a view of a board with `retired` cleared ids and `finished` finished jobs.
local function viewWithCleared(retired, finished)
    local ids = {}
    for index = 1, retired do -- bound: count given
        ids[index] = "old-" .. index
    end
    local view = assert(View.new(assert(Board.fromRecords({}, ids))))
    for index = 1, finished do -- bound: count given
        local id = "job-" .. index
        assert(Board.add(view.board, { id = id, cargo = "a", quantity = 1, source = "b", destination = "c" }))
        local epoch = assert(Board.claim(view.board, id, "player"))
        assert(Board.start(view.board, id, "player", epoch))
        assert(Board.finish(view.board, id, "player", epoch))
    end
    return view
end

case("clear passes a refusal of the board on as its own text", function()
    local limit = Board.MAX_RETIRED
    expectEqual(View.clear(viewWithCleared(limit - 1, 2)), 2, "the numbered jobs take the last entry")
    local view = viewWithCleared(limit, 2)
    expectRefused("removing 2 finished jobs would retire more than " .. limit .. " ids", View.clear(view))
    expectEqual(#assert(Board.list(view.board)), 2, "jobs kept")
end)

--- Add numbered jobs from `number` on until the board is full, finish all but job-1 and clear them.
local function clearRound(view, number)
    while #view.board.order < Board.MAX_JOBS do -- bound: MAX_JOBS adds
        local job = assert(Board.add(view.board,
            { id = "job-" .. number, cargo = "a", quantity = 1, source = "b", destination = "c" }))
        local epoch = assert(Board.claim(view.board, job.id, "player"))
        assert(Board.start(view.board, job.id, "player", epoch))
        assert(Board.finish(view.board, job.id, "player", epoch))
        number = number + 1
    end
    return assert(View.clear(view)), number
end

case("jobs are cleared past the retired limit and no number comes back after a load", function()
    local view = viewWith(1)
    local cleared, number = 0, 2
    for _ = 1, 17 do -- bound: seventeen rounds of 255 jobs
        local removed
        removed, number = clearRound(view, number)
        cleared = cleared + removed
    end
    expectEqual(cleared > Board.MAX_RETIRED, true, "cleared " .. cleared)
    local records, retired = Board.toRecords(view.board)
    expectEqual(#retired, 1, "retired entries")
    local loaded = assert(View.new(assert(Board.fromRecords(records, retired))))
    expectEqual(Board.get(loaded.board, "job-1").state, Jobs.OPEN, "the old open job is kept")
    expectRefused("job job-2 was removed", Board.add(loaded.board,
        { id = "job-2", cargo = "a", quantity = 1, source = "b", destination = "c" }))
    expectEqual(fill(loaded, "a", "1"), "added", "add after load")
    assert(Board.get(loaded.board, "job-" .. (cleared + 2)), "the next id is new")
end)

case("lines show a title, at most twelve jobs around the selection and a hint", function()
    local view = viewWith(30)
    local lines = assert(View.lines(view, tr))
    expectEqual(#lines, 14, "title, twelve jobs, hint")
    expectEqual(lines[1].text, "<bullshift_title> - 30 <bullshift_jobs>", "title")
    expectEqual(lines[14].text, "<bullshift_hint>", "hint")
    expectEqual(lines[2].selected, true, "first selected")
    View.move(view, 19)
    lines = assert(View.lines(view, tr))
    expectEqual(#lines, 14, "middle window")
    expectEqual(lines[8].selected, true, "selected in the middle")
    expectEqual(string.find(lines[8].text, "WHEAT20 |", 1, true) ~= nil, true, "job 20")
    View.move(view, 30)
    lines = assert(View.lines(view, tr))
    expectEqual(string.find(lines[13].text, "WHEAT30 |", 1, true) ~= nil, true, "last job shown")
    expectEqual(lines[13].selected, true, "last selected")
    expectEqual(#assert(View.lines(viewWith(0), tr)), 2, "no jobs")
end)

case("title uses singular for one job and plural for zero and two", function()
    local expected = {
        { 0, "<bullshift_jobs>" },
        { 1, "<bullshift_job>" },
        { 2, "<bullshift_jobs>" },
    }
    for _, row in ipairs(expected) do -- bound: three job counts
        local view = viewWith(row[1])
        local count, word = View.jobCount(view, tr)
        expectEqual(count, row[1], "count for " .. row[1])
        expectEqual(word, row[2], "word for " .. row[1])
        local title = assert(View.lines(view, tr))[1].text
        expectEqual(title, "<bullshift_title> - " .. row[1] .. " " .. row[2], "title for " .. row[1])
    end
    expectRefused("bullshift_reason_translate", View.jobCount(viewWith(1), nil))
    expectRefused("bullshift_reason_view", View.jobCount({}, tr))
end)

case("a job line shows cargo, quantity, places, state and claimant", function()
    local view = viewWith(1)
    local line = assert(View.lines(view, tr))[2].text
    expectEqual(line, "> WHEAT1 | 100 | silo -> mill | <bullshift_state_open> | -", "open line")
    assert(View.act(view))
    line = assert(View.lines(view, tr))[2].text
    expectEqual(line, "> WHEAT1 | 100 | silo -> mill | <bullshift_state_claimed> | <bullshift_claimant_player>", "claimed line")
end)

case("board row and text line translate a helper claimant prefix only", function()
    local view = viewWith(4)
    assert(Board.claim(view.board, "job-1", "helper:native"))
    assert(Board.claim(view.board, "job-2", "helper:other"))
    assert(Board.claim(view.board, "job-3", "helper"))
    assert(Board.claim(view.board, "job-4", "player:helper:native"))
    local rows = assert(View.rows(view, tr))
    expectEqual(rows[1].claimant, "<bullshift_claimant_helper>", "native helper row")
    expectEqual(rows[2].claimant, "<bullshift_claimant_helper>", "other helper row")
    expectEqual(rows[3].claimant, "helper", "bare helper row")
    expectEqual(rows[4].claimant, "player:helper:native", "embedded helper row")
    local lines = assert(View.lines(view, tr))
    expectEqual(lines[2].text, "> WHEAT1 | 100 | silo -> mill | <bullshift_state_claimed> | <bullshift_claimant_helper>",
        "native helper line")
    expectEqual(lines[4].text, "  WHEAT3 | 100 | silo -> mill | <bullshift_state_claimed> | helper", "bare helper line")
    expectEqual(lines[5].text, "  WHEAT4 | 100 | silo -> mill | <bullshift_state_claimed> | player:helper:native",
        "embedded helper line")
end)

case("host claim and own claim in a client view", function()
    local view = viewWith(3)
    assert(Board.claim(view.board, "job-1", "player"))
    assert(Board.claim(view.board, "job-2", "player:1"))
    assert(Board.claim(view.board, "job-3", "helper:native"))
    expectEqual(assert(View.rows(view, tr))[1].claimant, "<bullshift_claimant_player>", "local view labels its own claim")
    view.send = function() return true end
    local rows = assert(View.rows(view, tr))
    expectEqual(rows[1].claimant, "player", "host claim shown raw on a client")
    expectEqual(rows[2].claimant, "player:1", "own claim shown raw on a client")
    expectEqual(rows[3].claimant, "<bullshift_claimant_helper>", "helper still translated on a client")
end)

case("rows return all jobs in board order with six string fields", function()
    expectEqual(#assert(View.rows(viewWith(0), tr)), 0, "empty rows")
    local one = viewWith(1)
    local first = assert(View.rows(one, tr))[1]
    expectEqual(first.cargo, "WHEAT1", "cargo")
    expectEqual(first.quantity, "100", "quantity")
    expectEqual(first.source, "silo", "source")
    expectEqual(first.destination, "mill", "destination")
    expectEqual(first.state, "<bullshift_state_open>", "open state")
    expectEqual(first.claimant, "-", "open claimant")
    assert(View.act(one))
    first = assert(View.rows(one, tr))[1]
    expectEqual(first.state, "<bullshift_state_claimed>", "claimed state")
    expectEqual(first.claimant, "<bullshift_claimant_player>", "player claimant")
    local other = viewWith(1)
    assert(Board.claim(other.board, "job-1", "helper"))
    expectEqual(assert(View.rows(other, tr))[1].claimant, "helper", "other claimant")
    local forty = assert(View.rows(viewWith(40), tr))
    expectEqual(#forty, 40, "forty rows")
    expectEqual(forty[1].cargo, "WHEAT1", "first of forty")
    expectEqual(forty[40].cargo, "WHEAT40", "last of forty")
    expectRefused("bullshift_reason_translate", View.rows(one, nil))
end)

case("select sets the selection inside the job count and refuses values outside", function()
    local view = viewWith(3)
    expectEqual(View.select(view, 2), 2, "second")
    expectEqual(view.selected, 2, "stored")
    expectEqual(View.select(view, 3), 3, "last")
    expectEqual(View.select(view, 1), 1, "first")
    expectEqual(View.select(view, 2), 2, "back to second")
    local bad = { 0, 4, -1, 1.5, 0 / 0, math.huge, -math.huge, "2", false }
    for _, value in ipairs(bad) do -- bound: nine invalid indices
        expectRefused("bullshift_reason_step", View.select(view, value))
        expectEqual(view.selected, 2, "unchanged after " .. tostring(value))
    end
    expectRefused("bullshift_reason_step", View.select(view, nil))
    expectEqual(view.selected, 2, "unchanged after nil")
    local empty = viewWith(0)
    expectRefused("bullshift_reason_no_job", View.select(empty, 1))
    expectRefused("bullshift_reason_step", View.select(empty, "1"))
end)

case("nextStep names the next transition or falls back to next step", function()
    expectEqual(View.nextStep(viewWith(0), 1), "bullshift_button_act", "empty")
    local view = viewWith(2)
    expectEqual(View.nextStep(view, 1), "bullshift_button_claim", "open")
    expectEqual(View.nextStep(view), "bullshift_button_claim", "selected open")
    assert(View.select(view, 2))
    assert(View.act(view))
    expectEqual(View.nextStep(view, 2), "bullshift_button_start", "claimed")
    assert(View.act(view))
    expectEqual(View.nextStep(view, 2), "bullshift_button_finish", "active")
    assert(View.act(view))
    expectEqual(View.nextStep(view, 2), "bullshift_button_act", "finished")
    expectEqual(View.nextStep(view), "bullshift_button_act", "selected finished")
    expectEqual(View.nextStep(view, 0), "bullshift_button_act", "zero")
    expectEqual(View.nextStep(view, 9), "bullshift_button_act", "above count")
    expectEqual(View.nextStep(view, "bad"), "bullshift_button_act", "non-numeric index")
end)

case("the message line translates a key and keeps a refusal text", function()
    local view = viewWith(1)
    assert(View.say(view, "bullshift_reason_finished"))
    expectEqual(string.find(textOf(view), "\n<bullshift_reason_finished>\n", 1, true) ~= nil, true, "key")
    assert(View.say(view, "job job-1 is held by other"))
    expectEqual(string.find(textOf(view), "\njob job-1 is held by other\n", 1, true) ~= nil, true, "text")
    assert(View.say(view, nil))
    expectEqual(#assert(View.lines(view, tr)), 3, "cleared")
end)

case("every function refuses a wrong value without raising", function()
    expectRefused("board", View.new(nil))
    for name, call in pairs(View) do -- bound: module functions
        if type(call) == "function" and name ~= "new" then
            local ok, result, reason = pcall(call, {}, "x")
            expectEqual(ok, true, name .. " raised")
            expectEqual(result, nil, name .. " result")
            expectEqual(type(reason), "string", name .. " reason")
        end
    end
    local view = viewWith(1)
    expectRefused("bullshift_reason_translate", View.lines(view, nil))
    local lines = assert(View.lines(view, function() error("no") end))
    expectEqual(lines[#lines].text, "bullshift_hint", "failed translate leaves the key")
end)

case("client actions send one request each and leave the mirror unchanged", function()
    local view = viewWith(3)
    assert(Board.claim(view.board, "job-2", "player"))
    assert(View.select(view, 3))
    for _ = 1, 3 do -- bound: claim, start, finish
        assert(View.act(view))
    end
    local before = assert(Board.fromRecords(Board.toRecords(view.board)))
    local revision, sent, empty = view.shared.revision, {}, assert(Receipts.new("bullshift"))
    view.send = function(request)
        sent[#sent + 1] = table.concat(request, "|")
        return true
    end
    local function check(index, expected)
        expectEqual(#sent, index, "send count")
        expectEqual(sent[index], expected, "request")
        expectEqual(view.shared.revision, revision, "revision")
        assert(Save.matches(before, view.board, empty, empty))
    end
    assert(View.select(view, 1))
    expectEqual(View.act(view), true, "claim")
    check(1, "claim|job-1|open|0")
    assert(View.select(view, 2))
    expectEqual(View.release(view), true, "release")
    check(2, "handBack|job-2|claimed|1")
    expectEqual(View.clear(view), 0, "client clear")
    check(3, "clear")
    expectEqual(fill(view, "Oat", "2"), "added", "sent add")
    check(4, "add|Oat|2|silo|mill")
end)

case("a failed send returns its reason and a bad request never leaves the view", function()
    local view, calls = viewWith(1), 0
    view.send = function()
        calls = calls + 1
        return nil, "offline"
    end
    expectRefused("offline", View.act(view))
    assert(Board.claim(view.board, "job-1", "player"))
    expectRefused("offline", View.release(view))
    expectRefused("offline", View.clear(view))
    expectRefused("offline", fill(view, "Oat", "2"))
    expectRefused("bullshift_shared_bad", fill(view, string.rep("a", 257), "2"))
    expectEqual(calls, 4, "valid submissions")
    expectEqual(view.form, nil, "form closed")
end)

case("show follows the selected id then clamps without losing the form", function()
    local view = viewWith(3)
    expectEqual(view.shared.board, view.board, "same initial board")
    assert(View.toggle(view))
    assert(View.select(view, 2))
    assert(View.startAdd(view))
    assert(View.answer(view, "Oat"))
    assert(View.say(view, "message"))
    local form, newer = view.form, Board.new()
    put(newer, "job-3")
    put(newer, "job-4")
    put(newer, "job-2")
    expectEqual(View.show(view, newer), true, "installed")
    expectEqual(view.selected, 3, "moved id")
    expectEqual(view.board, newer, "mirror")
    expectEqual(view.shared.board, newer, "shared mirror")
    expectRefused("board", View.show(view, {}))
    expectEqual(view.board, newer, "invalid board refused")
    local smaller = Board.new()
    put(smaller, "job-6")
    put(smaller, "job-7")
    assert(View.show(view, smaller))
    expectEqual(view.selected, 2, "gone id clamps to last job")
    assert(View.show(view, viewWith(1).board))
    expectEqual(view.selected, 1, "clamped")
    expectEqual(view.shared.board, view.board, "same replacement")
    expectEqual(view.form, form, "same form")
    expectEqual(View.field(view), "quantity", "form step")
    expectEqual(view.form.values.cargo, "Oat", "answer")
    expectEqual(view.open, true, "open")
    expectEqual(view.message, "message", "message")
    assert(View.show(view, Board.new()))
    expectEqual(view.selected, 1, "empty")
end)

Spec.run()

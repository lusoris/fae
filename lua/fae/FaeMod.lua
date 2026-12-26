-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- The fae mod's shell: the only file of lua/fae that touches game globals.
--
-- It loads the job board with the savegame, saves it with the savegame, draws it and turns key actions into calls
-- on lua/fae/BoardView.lua. Engine names that are not on the public documentation pages are checked before use;
-- a missing one switches off the function that needs it and prints one line. A saved file is read back and compared
-- with the board; one that does not read back the same counts as not saved. Before the board file is written, the
-- board it still holds goes into a second file, which is loaded when the board file is missing or damaged. A save
-- that fails while the board file stays whole puts the second file's own board back into it. Every entry point the
-- game calls runs under pcall, so nothing raises into the game. A board that was not read, cannot be saved or came
-- from the second file is said in one line on screen, above the board and also while it is closed, until the toggle
-- key hides it.
--
-- Load JobLifecycle, JobBoard, BoardSave and BoardView first. Loaded with `source()` this file defines the global
-- `FaeMod` and installs its hooks once; loaded with `dofile` it also returns the table.

if not (FaeJobBoard and FaeBoardSave and FaeBoardView) then
    print("FAE: JobBoard, BoardSave or BoardView is not loaded, the job board is off")
    return nil
end

local JobBoard, BoardSave, BoardView = FaeJobBoard, FaeBoardSave, FaeBoardView

--- The listener table; a second load of this file reuses it, so the hooks stay installed once.
local Mod = FaeMod or { reported = {} }

local FILE_NAME = "faeJobBoard.xml"
--- The second file, in the same folder: the board of the save before.
local PREVIOUS_NAME = "faeJobBoardPrevious.xml"
local XML_NAME = "faeJobBoardXML"
--- What `draw` is called in a failure line; it runs every frame.
local DRAWING = "drawing the job board"
--- Most characters the text dialog takes.
local MAX_CHARACTERS = 64
--- Left edge, top, line height and size of the board text, in screen fractions from the bottom left.
local TEXT_X, TEXT_Y, TEXT_STEP, TEXT_SIZE = 0.02, 0.7, 0.022, 0.016
--- The l10n keys of the notice line: this save left the board out, this session cannot save it, it was not read.
local NOT_SAVED, SAVE_OFF, NOT_LOADED = "fae_notice_not_saved", "fae_notice_save_off", "fae_notice_not_loaded"
--- The l10n key of the notice line for a board loaded from the second file.
local FROM_PREVIOUS = "fae_notice_previous"

--- Print one log line, the only print of this file after the load guard. A reason can carry saved text, so every
-- control character becomes a backslash and its byte number: no text starts a line of its own.
local function log(line)
    print((string.gsub(line, "%c", function(byte) return string.format("\\%03d", string.byte(byte)) end)))
end

--- Print the line for a missing engine name, once per name.
local function missing(name, what)
    if not Mod.reported[name] then
        Mod.reported[name] = true
        log("FAE: " .. name .. " is missing in this game version, " .. what .. " is off")
    end
end

--- Report whether `value` is a function, printing the missing line for `name` when it is not.
local function present(value, name, what)
    if type(value) == "function" then
        return true
    end
    missing(name, what)
    return false
end

--- Run `fn` under pcall. A failure prints and returns false; a failure of drawing prints only once.
local function guarded(what, fn, ...)
    local ok, problem = pcall(fn, ...)
    if not ok and not (what == DRAWING and Mod.reported[what]) then
        Mod.reported[what] = true
        log("FAE: " .. what .. " failed: " .. tostring(problem))
    end
    return ok
end

--- Return the game's text for an l10n key, or the key when the game has no translation call.
local function translate(key)
    if g_i18n == nil or not present(g_i18n.getText, "g_i18n.getText", "translated text") then
        return key
    end
    return g_i18n:getText(key)
end

--- Return the functions BoardSave calls, bound to one open XML document.
local function adapter(id)
    return {
        setString = function(path, value) setXMLString(id, path, value) end,
        setInt = function(path, value) setXMLInt(id, path, value) end,
        getString = function(path) return getXMLString(id, path) end,
        getInt = function(path) return getXMLInt(id, path) end,
    }
end

--- Run `use(adapter)` on an open XML document and release it on every path. Returns what `use` returns, or nil
-- and the reason when the document did not open or a call raised.
local function withXml(id, use)
    if id == nil or id == 0 then
        return nil, "the XML document could not be opened"
    end
    local ok, result, reason = pcall(use, adapter(id), id)
    delete(id)
    if not ok then
        return nil, tostring(result)
    end
    return result, reason
end

--- Return the saved board at `path`, or nil, the reason and whether the file is of another format version.
local function readBoard(path)
    local otherFormat = false
    local board, reason = withXml(loadXMLFile(XML_NAME, path), function(xml)
        otherFormat = BoardSave.otherFormat(xml)
        return BoardSave.read(xml)
    end)
    return board, reason, otherFormat
end

--- Write `board` to `path` through a fresh XML document. Returns true, or nil and the reason.
local function writeBoard(board, path)
    return withXml(createXMLFile(XML_NAME, path, BoardSave.ROOT), function(xml, id)
        local written, reason = BoardSave.write(board, xml)
        if not written then
            return nil, reason
        end
        if not saveXMLFile(id) then
            return nil, "the XML document could not be saved"
        end
        return true
    end)
end

--- Read the file just written back from `path` and compare it with `board`. Returns true, or nil and the reason.
local function checkWritten(board, path)
    if not fileExists(path) then
        return nil, "the written file is not there"
    end
    local stored, reason = readBoard(path)
    if stored == nil then
        return nil, "the written file cannot be read: " .. tostring(reason)
    end
    return BoardSave.matches(board, stored)
end

--- Write `board` to `path` and check the file, both under one pcall: a raise is a failed write and its text the
-- reason. Returns true, or nil and the reason.
local function writeAndCheck(board, path)
    local written, reason
    local ran, problem = pcall(function()
        written, reason = writeBoard(board, path)
        if written then
            written, reason = checkWritten(board, path)
        end
    end)
    if not ran then
        written, reason = nil, tostring(problem)
    end
    return written, reason
end

--- Report whether the file at `path` is there and reads as `board`. A raise, or no board, is a no.
local function holds(board, path)
    local ran, same = pcall(checkWritten, board, path)
    return ran and same == true
end

--- Return the directory of the loaded savegame, or nil after printing why there is none: a new savegame may have no
-- folder yet; an absent missionInfo or a directory that is no string is a missing engine name, told by a second
-- result of true.
local function loadDirectory()
    local info = g_currentMission ~= nil and g_currentMission.missionInfo or nil
    if info ~= nil and info.savegameDirectory == nil then
        log("FAE: this savegame has no folder yet, starting an empty board")
        return nil
    end
    local directory = info ~= nil and info.savegameDirectory or nil
    if type(directory) ~= "string" then
        missing("g_currentMission.missionInfo.savegameDirectory", "loading the saved board")
        return nil, true
    end
    return directory
end

--- Keep a state for `board` and print the load line.
local function ready(board, canSave, unread)
    local view = assert(BoardView.new(board))
    Mod.state = { view = view, canSave = canSave, unread = unread, wrote = {}, marked = {} }
    if not canSave or not Mod.saveHooked then
        Mod.state.notice = SAVE_OFF
    end
    log("FAE: job board ready, " .. #assert(JobBoard.list(board)) .. " jobs")
end

--- Load the board of the save before, for a board file at `path` that is missing or damaged. Returns whether the
-- second file at `previous` was there and read, and the reason when it is there and does not read.
local function loadPrevious(path, previous, reason)
    if not fileExists(previous) then
        return false
    end
    local board, why = readBoard(previous)
    if board == nil then
        return false, why
    end
    log("FAE: " .. path .. " was not read: " .. tostring(reason)
        .. "; the board of the save before was loaded from " .. previous)
    ready(board, true, false)
    Mod.state.notice = Mod.state.notice or FROM_PREVIOUS
    return true
end

--- Load the savegame's board, or start an empty one. A board file that is missing or damaged, also one whose content
-- does not match its checksum, gives way to the second file when that one reads. A saved board that is there and
-- does not read never gives way to an empty board: a refused read, of the second file too when the board file is
-- missing, leaves no view, saving off and a notice.
local function load()
    Mod.state = {}
    local canRelease = present(delete, "delete", "loading and saving the board")
    local canLook = present(fileExists, "fileExists", "loading and saving the board")
    if not (canRelease and canLook) then
        ready(JobBoard.new(), false, true)
        return
    end
    local directory, nameMissing = loadDirectory()
    if directory == nil then
        ready(JobBoard.new(), true, true)
        if nameMissing and Mod.state.notice == nil then
            Mod.state.notice = NOT_LOADED
        end
        return
    end
    local path = directory .. "/" .. FILE_NAME
    local found = fileExists(path)
    local board, reason, otherFormat
    if found then
        board, reason, otherFormat = readBoard(path)
    end
    if board == nil and not otherFormat then
        local previous = directory .. "/" .. PREVIOUS_NAME
        local loaded, why = loadPrevious(path, previous, found and reason or "the file is not there")
        if loaded then
            return
        end
        if why ~= nil and found then
            log("FAE: " .. previous .. " was not read: " .. tostring(why))
        elseif why ~= nil then
            -- With no board file, the second file is the saved board: it is refused below.
            path, reason, found = previous, why, true
        end
    end
    if not found then
        ready(JobBoard.new(), true, false)
        return
    end
    if board == nil then
        Mod.state.notice = NOT_LOADED
        log("FAE: " .. path .. " was not read: " .. tostring(reason)
            .. "; the job board and saving are off; "
            .. "copy the file before the game saves, then leave without saving to keep it")
        return
    end
    ready(board, true, false)
end

--- Return the board of the second file at `previous`, or nil when the file is missing or does not read, a raise
-- included.
local function olderBoard(previous)
    local ran, older = pcall(function()
        if not fileExists(previous) then
            return nil
        end
        return (readBoard(previous))
    end)
    if ran then
        return older
    end
    return nil
end

--- Write the board that the file at `path` still holds into the second file at `previous` and check it. A file that
-- is missing or does not read, a damaged one of this or an earlier session included, leaves the second file as it
-- is. Save does not call this for a board file that this session marked as not passed, so a well formed wrong one is
-- not copied either. The board the second file held is read first and kept in memory, so it can be put back.
-- Returns true, or nil and the reason; after a write of the second file, passed or not, a third result holds the
-- copied `board` and the `older` board, nil when the second file was missing or did not read.
local function keepPrevious(path, previous)
    if not fileExists(path) then
        return true
    end
    local earlier = readBoard(path)
    if earlier == nil then
        return true
    end
    local copied = { board = earlier, older = olderBoard(previous) }
    local kept, why = writeAndCheck(earlier, previous)
    return kept, why, copied
end

--- Write the older board of `copied` back into the second file at `previous` and check it, only while the board file
-- at `path` reads as the copied board. A failure prints one line. Returns whether the board file reads so, and
-- whether the put-back failed.
local function putBack(copied, path, previous)
    if not holds(copied.board, path) then
        return false
    end
    if copied.older == nil then
        return true
    end
    local restored, why = writeAndCheck(copied.older, previous)
    if not restored then
        log("FAE: the older board was not put back into " .. previous .. ": " .. tostring(why))
    end
    return true, not restored
end

--- After a failed write of the board file at `path`: when the file still reads as the copied board, put the second
-- file back and end the mark, so the next save copies that board again. When the put-back failed and the second file
-- reads as neither board, the copied board is written into it once more, with no further try.
local function recover(state, copied, path, previous)
    local whole, failed = putBack(copied, path, previous)
    if not whole then
        return
    end
    state.marked[path] = nil
    if failed and not holds(copied.board, previous) and not holds(copied.older, previous) then
        writeAndCheck(copied.board, previous)
    end
end

--- Return the board file at `path` or the second file at `previous` when one is there and the save must leave both
-- alone: the board was not read and this session has not written the board file. Otherwise return nil.
local function unreadFile(state, path, previous)
    if not state.unread or state.wrote[path] then
        return nil
    end
    return fileExists(path) and path or fileExists(previous) and previous or nil
end

--- Write the live board to `path` and check the file. After each write the path is marked when a file is there and it
-- has not passed the check, whether the write returned or raised; a write that passes or leaves no file ends the
-- mark. When the question whether a file is there raises, a failed write stays marked and what is known about this
-- session's file stays as it was. Returns true, or nil and the reason.
local function writeChecked(state, path)
    local written, reason = writeAndCheck(state.view.board, path)
    state.marked[path] = not written or nil
    local ran, there = pcall(fileExists, path)
    if ran then
        state.wrote[path] = there
        state.marked[path] = there and state.marked[path] or nil
    end
    return written, reason
end

--- Write the board into the savegame being saved and check the file. The board the file held goes into the second
-- file first; when that fails the board file is not touched and the second file gets its own board back, as it does
-- when the board file write fails and leaves the board file as it was. While the board counts as not read, neither
-- file is touched when the board file or the second file is there, unless this session wrote the board file itself,
-- so a bad one can be replaced by saving again. A board file that is damaged does not read, and one this session
-- marked as not passed is not read for the copy: neither goes into the second file.
local function save(missionInfo)
    local state = Mod.state
    if state == nil then
        return
    end
    if state.view == nil then
        state.notice = NOT_LOADED
        return
    end
    if not state.canSave then
        state.notice = SAVE_OFF
        return
    end
    local directory = missionInfo ~= nil and missionInfo.savegameDirectory or nil
    if type(directory) ~= "string" then
        missing("FSCareerMissionInfo.savegameDirectory", "saving the board")
        state.notice = NOT_SAVED
        return
    end
    local path = directory .. "/" .. FILE_NAME
    local previous = directory .. "/" .. PREVIOUS_NAME
    local held = unreadFile(state, path, previous)
    if held then
        log("FAE: the board was not saved: " .. held .. " holds a board that was not read")
        state.notice = NOT_SAVED
        return
    end
    local copied
    if not state.marked[path] then
        local kept, why, tried = keepPrevious(path, previous)
        if not kept then
            log("FAE: the board was not saved: the earlier board was not kept in " .. previous .. ": "
                .. tostring(why))
            state.notice = NOT_SAVED
            putBack(tried, path, previous)
            return
        end
        copied = tried
    end
    local written, reason = writeChecked(state, path)
    if not written then
        log("FAE: the board was not saved to " .. path .. ": " .. tostring(reason))
        state.notice = NOT_SAVED
        if copied then
            recover(state, copied, path, previous)
        end
        return
    end
    state.unread = false
    state.notice = nil
end

--- Open the text dialog for the field the add form asks, with the last refusal in front of the prompt.
local function ask()
    local state = Mod.state
    local field = BoardView.field(state.view)
    if field == nil then
        return
    end
    local prompt = BoardView.text(BoardView.FIELD_KEYS[field], translate)
    if state.askReason ~= nil then
        prompt = BoardView.text(state.askReason, translate) .. " - " .. prompt
    end
    TextInputDialog.show(Mod.onText, Mod, "", prompt, prompt, MAX_CHARACTERS,
        BoardView.text("fae_confirm", translate))
end

--- Start the add form and open its first dialog. Returns the field, or nil and the reason.
local function add(view)
    if TextInputDialog == nil or not present(TextInputDialog.show, "TextInputDialog.show", "adding jobs") then
        return nil, "fae_reason_no_dialog"
    end
    local field, reason = BoardView.startAdd(view)
    if field ~= nil then
        Mod.state.askReason = nil
        ask()
    end
    return field, reason
end

--- What each input action does with the view; each returns a result, or nil and the reason.
local ACTIONS = {
    { "FAE_BOARD_TOGGLE", BoardView.toggle },
    { "FAE_BOARD_UP", function(view) return BoardView.move(view, -1) end },
    { "FAE_BOARD_DOWN", function(view) return BoardView.move(view, 1) end },
    { "FAE_BOARD_ACT", BoardView.act },
    { "FAE_BOARD_RELEASE", BoardView.release },
    { "FAE_BOARD_ADD", add },
    { "FAE_BOARD_CLEAR", BoardView.clear },
}

--- Run one input action. All but the toggle do nothing while the board is closed; the toggle also hides the notice.
local function onAction(name, run)
    if name == "FAE_BOARD_TOGGLE" and Mod.state ~= nil then
        Mod.state.notice = nil
    end
    local view = Mod.state ~= nil and Mod.state.view or nil
    if view == nil or (name ~= "FAE_BOARD_TOGGLE" and not view.open) then
        return
    end
    local result, reason = run(view)
    if result ~= nil then
        reason = nil
    end
    BoardView.say(view, reason)
end

--- Print the line for a key the game refused to register, once per action: the game registers again and again.
local function refused(name)
    local seen = "key " .. name
    if not Mod.reported[seen] then
        Mod.reported[seen] = true
        log("FAE: the key for " .. name .. " was not registered; another action may use its key")
    end
end

--- Register the board's input actions in whatever context the game has open; opening or closing one here would
-- move the game's later registrations. `component` is the target, so the game's removal of the component's events
-- takes these too.
local function registerActions(component)
    local binding = g_inputBinding
    local what = "the key controls"
    if binding == nil then
        missing("g_inputBinding", what)
        return
    end
    if not present(binding.registerActionEvent, "g_inputBinding.registerActionEvent", what) then
        return
    end
    for _, action in ipairs(ACTIONS) do -- bound: seven actions
        local name, run = action[1], action[2]
        local callback = function() guarded(name, onAction, name, run) end
        guarded("registering " .. name, function()
            local registered = binding:registerActionEvent(name, component, callback, false, true, false, true)
            -- Documented as false on a binding collision; any other value says nothing.
            if registered == false then
                refused(name)
            end
        end)
    end
end

--- Take the dialog's answer. The next dialog opens from `draw`, after this one has closed.
local function takeText(text, clickOk)
    local state = Mod.state
    if state == nil or state.view == nil then
        return
    end
    if not clickOk then
        BoardView.cancelAdd(state.view)
        BoardView.say(state.view, nil)
        return
    end
    local result, reason = BoardView.answer(state.view, text)
    if result ~= nil then
        reason = nil
    end
    BoardView.say(state.view, reason)
    if BoardView.field(state.view) ~= nil then
        state.ask, state.askReason = true, reason
    end
end

--- Add the open board's lines to `rows`, from TEXT_Y down.
local function boardRows(state, rows)
    if not state.view.open then
        return
    end
    local lines = assert(BoardView.lines(state.view, translate))
    for index, line in ipairs(lines) do -- bound: MAX_LINES jobs and three more
        rows[#rows + 1] = { y = TEXT_Y - (index - 1) * TEXT_STEP, selected = line.selected, text = line.text }
    end
end

--- Render `rows` at the left side.
local function renderRows(rows)
    setTextAlignment(RenderText.ALIGN_LEFT)
    for _, row in ipairs(rows) do -- bound: the board's lines and the notice
        setTextBold(row.selected)
        setTextColor(1, 1, row.selected and 0.4 or 1, 1)
        renderText(TEXT_X, row.y, TEXT_SIZE, row.text)
    end
end

--- Render `rows`, then put bold and colour back, also when a call raised. The first error goes on to the caller.
local function render(rows)
    local drawn, problem = pcall(renderRows, rows)
    local plain, boldProblem = pcall(setTextBold, false)
    local white, colourProblem = pcall(setTextColor, 1, 1, 1, 1)
    if not drawn then
        error(problem, 0)
    end
    if not plain then
        error(boldProblem, 0)
    end
    if not white then
        error(colourProblem, 0)
    end
end

--- Draw the notice and the open board's lines, and open a pending dialog.
local function draw()
    local state = Mod.state
    if state == nil then
        return
    end
    local rows = {}
    if state.notice ~= nil then
        local text = BoardView.text(state.notice, translate)
        rows[1] = { y = TEXT_Y + TEXT_STEP, selected = true, text = text }
    end
    if state.view ~= nil then
        if state.ask then
            state.ask = false
            ask()
        end
        boardRows(state, rows)
    end
    if #rows > 0 then
        render(rows)
    end
end

--- Mod event: the map is loading.
function Mod.loadMap()
    if not guarded("loading the job board", load) then
        Mod.state.notice = NOT_LOADED
    end
end

--- Mod event: one frame is drawn.
function Mod.draw()
    guarded(DRAWING, draw)
end

--- Mod event: the map is closing.
function Mod.deleteMap()
    Mod.state = nil
end

--- Callback of the text dialog.
function Mod.onText(_, text, clickOk)
    guarded("adding a job", takeText, text, clickOk)
end

--- Save hook, run after the game's own FSCareerMissionInfo.saveToXMLFile.
local function onSave(missionInfo)
    if not guarded("saving the job board", save, missionInfo) and Mod.state ~= nil then
        Mod.state.notice = NOT_SAVED
    end
end

--- Input hook, run after the game registers its player actions.
local function onRegisterActions(component)
    guarded("registering the key controls", registerActions, component)
end

--- Append the save hook and the input hook to the game's functions.
local function appendHooks()
    local what = "saving the board and the key controls"
    if Utils == nil or not present(Utils.appendedFunction, "Utils.appendedFunction", what) then
        missing("Utils.appendedFunction", what)
        return
    end
    if FSCareerMissionInfo ~= nil
        and present(FSCareerMissionInfo.saveToXMLFile, "FSCareerMissionInfo.saveToXMLFile", "saving the board") then
        FSCareerMissionInfo.saveToXMLFile = Utils.appendedFunction(FSCareerMissionInfo.saveToXMLFile, onSave)
        Mod.saveHooked = true
    else
        missing("FSCareerMissionInfo.saveToXMLFile", "saving the board")
    end
    local register = "PlayerInputComponent.registerGlobalPlayerActionEvents"
    if PlayerInputComponent ~= nil
        and present(PlayerInputComponent.registerGlobalPlayerActionEvents, register, "the key controls") then
        PlayerInputComponent.registerGlobalPlayerActionEvents =
            Utils.appendedFunction(PlayerInputComponent.registerGlobalPlayerActionEvents, onRegisterActions)
    else
        missing(register, "the key controls")
    end
end

--- Install the listener and the hooks, once however often this file is loaded.
local function install()
    if Mod.installed then
        return
    end
    Mod.installed = true
    if not present(addModEventListener, "addModEventListener", "the job board") then
        return
    end
    addModEventListener(Mod)
    appendHooks()
end

guarded("installing the hooks", install)

FaeMod = Mod
return Mod

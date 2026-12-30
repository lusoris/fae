-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- The fae mod's shell: the only file of lua/fae that touches game globals.
--
-- It loads the job board with the savegame, saves it with the savegame, opens it as a menu dialog through
-- lua/fae/BoardDialog.lua (mod/gui/FaeProfiles.xml and mod/gui/FaeBoardDialog.xml) when the game's GUI classes are
-- there. A false result from loadProfiles stops setup before dialog creation. A nil or true result lets it proceed.
-- If setup or opening fails (including onCreate or onOpen), one fallback line names the reason. The mod
-- uses lua/fae/BoardView.lua for the text board, closing a possibly shown menu and opening the text board immediately
-- on an opening failure. Missing engine names checked by present switch off the affected feature and log once per
-- name. A saved file is read back and compared with the board; one that does not read back the same
-- counts as not saved. At each career save the game passes a new empty folder (tempsavegame), puts it in place of
-- the savegame folder afterwards, and moves the old folder to savegameBackup. Mod.state.stored keeps a separate
-- board object for what is last known on disk (read a second time at load, from the second file too, and taken from
-- checkWritten after a passed save). When the target folder holds neither board file, state.stored goes into the
-- second file first (logging one line and still saving the board file if that fails); when the target folder holds
-- either file, the in-place path copies the board file into the second file first and puts the second file's older
-- board back if the save fails while the board file stays whole. When a saved board was refused at load (another
-- format version included), the mod tries to keep each file under modSettings/FS25_FAE/unread/<slot>/ in the user
-- profile, checking up to 1,000 names per file to avoid older copies. A save into another folder uses copyFile
-- for missing targets, taking the loaded file first and this session's copy only if the original is gone. These
-- copies are never loaded as boards. Failures are logged and no new board is written.
-- Game entry points run under pcall. With key help available, only the toggle stays visible for the menu or an
-- unloaded board. Opening failures restore the hidden keys of each component's latest registration. A board that
-- was not read, cannot be saved or came from the second file is said in one line on screen while the board is
-- closed (and above the fallback text board). Opening the menu moves the notice to the board's message line.
-- A successful save clears that notice if it is still there and refreshes an open menu under a separate guard.
-- When no board view is loaded, the toggle key toggles the unread-board notice on and off.
--
-- Load JobLifecycle, JobBoard, BoardSave, BoardView and BoardDialog first. Loaded with `source()` this file defines
-- the global `FaeMod` and installs its hooks once; loaded with `dofile` it also returns the table.

if not (FaeJobBoard and FaeBoardSave and FaeBoardView and FaeBoardDialog) then
    print("FAE: JobBoard, BoardSave, BoardView or BoardDialog is not loaded, the job board is off")
    return nil
end

local JobBoard, BoardSave, BoardView, BoardDialog = FaeJobBoard, FaeBoardSave, FaeBoardView, FaeBoardDialog

--- The listener table; a second load of this file reuses it, so the hooks stay installed once.
local Mod = FaeMod or { reported = {} }
if g_currentModDirectory ~= nil or Mod.modDirectory == nil then
    Mod.modDirectory = g_currentModDirectory
end

local FILE_NAME = "faeJobBoard.xml"
--- The second file, in the same folder: the board of the save before.
local PREVIOUS_NAME = "faeJobBoardPrevious.xml"
local XML_NAME = "faeJobBoardXML"
local DIALOG_NAME = "FaeBoardDialog"
local PROFILES_XML = "gui/FaeProfiles.xml"
local DIALOG_XML = "gui/FaeBoardDialog.xml"
local MENU_BOARD = "the menu board"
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

--- Read the file just written back from `path` and compare it with `board`. Returns true, nil and the board read
-- back, or nil and the reason.
local function checkWritten(board, path)
    if not fileExists(path) then
        return nil, "the written file is not there"
    end
    local stored, reason = readBoard(path)
    if stored == nil then
        return nil, "the written file cannot be read: " .. tostring(reason)
    end
    local same, mismatch = BoardSave.matches(board, stored)
    return same, mismatch, same and stored or nil
end

--- Write `board` to `path` and check the file, both under one pcall: a raise is a failed write and its text the
-- reason. Returns true, nil and the board read back, or nil and the reason.
local function writeAndCheck(board, path)
    local written, reason, stored
    local ran, problem = pcall(function()
        written, reason = writeBoard(board, path)
        if written then
            written, reason, stored = checkWritten(board, path)
        end
    end)
    if not ran then
        written, reason, stored = nil, tostring(problem), nil
    end
    return written, reason, stored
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

local setupDialog

--- Keep a state for `board` (and `stored`, the last board known on disk), print the load line, and load the menu
-- board dialog.
local function ready(board, canSave, unread, stored)
    local view = assert(BoardView.new(board))
    Mod.state = { view = view, stored = stored, canSave = canSave, unread = unread, wrote = {}, marked = {} }
    if not canSave or not Mod.saveHooked then
        Mod.state.notice = SAVE_OFF
    end
    log("FAE: job board ready, " .. #assert(JobBoard.list(board)) .. " jobs")
    setupDialog(Mod.state)
end

--- Load the board of the save before, for a board file at `path` that is missing or damaged, reading a second board
-- object from `previous` into `state.stored`. Returns whether `previous` was there and read, and the reason when it
-- is there and does not read.
local function loadPrevious(path, previous, reason)
    if not fileExists(previous) then
        return false
    end
    local board, why = readBoard(previous)
    local stored
    if board ~= nil then
        stored, why = readBoard(previous)
    end
    if board == nil or stored == nil then
        return false, why
    end
    log("FAE: " .. path .. " was not read: " .. tostring(reason)
        .. "; the board of the save before was loaded from " .. previous)
    ready(board, true, false, stored)
    Mod.state.notice = Mod.state.notice or FROM_PREVIOUS
    return true
end

--- Load the savegame's board, or start an empty one. When the savegame has a folder, records that folder and which of
-- the two board files are in it, so a career save into a new tempsavegame folder after a refused read (another format
-- version included) can carry them across the game's folder swap. When a board reads from the board file or from the
-- second file, reads a second board object from that file into `state.stored`; a new career with neither file starts
-- with `state.stored` nil. A missing or damaged board file, checksum mismatch included, gives way to the second file
-- when that one reads; a file of another format version or an unreadable saved board leaves `state.view` nil and the
-- `NOT_LOADED` notice.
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
    local previous = directory .. "/" .. PREVIOUS_NAME
    local found = fileExists(path)
    local carry = found and { FILE_NAME } or {}
    if fileExists(previous) then
        carry[#carry + 1] = PREVIOUS_NAME
    end
    Mod.state = { directory = directory, carry = carry }
    local board, stored, reason, otherFormat
    if found then
        board, reason, otherFormat = readBoard(path)
        if board ~= nil then
            stored, reason, otherFormat = readBoard(path)
            board = stored ~= nil and board or nil
        end
    end
    if board == nil and not otherFormat then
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
            .. "a career save carries the file over unchanged; back it up before you repair or remove it")
        return
    end
    ready(board, true, false, stored)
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

--- Write the earlier board into the second file at `previous` and check it. At a career save the game passes a new
-- empty folder (tempsavegame) before putting it in place of the savegame folder and moving the old folder to
-- savegameBackup: when neither `path` nor `previous` is in the target folder, `state.stored` is written to `previous`
-- (nothing when `state.stored` is nil; one log line and true on failure so the board file is still saved). When the
-- target folder holds either file, the in-place path runs: a `path` marked by this session, missing or unreadable
-- leaves `previous` alone; otherwise `path` is copied to `previous` after reading `previous`'s older board so it can
-- be put back, returning `kept, why, copied`.
local function keepPrevious(state, path, previous)
    if not fileExists(path) and not fileExists(previous) then
        if state.stored ~= nil then
            local storedOk, why = writeAndCheck(state.stored, previous)
            if not storedOk then
                log("FAE: the earlier board was not kept in " .. previous .. ": " .. tostring(why))
            end
        end
        return true
    end
    if state.marked[path] or not fileExists(path) then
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
    if copied == nil then
        return false
    end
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

--- Copy to an absent target. Accept a void return only if the file appeared. Return nil and a reason on failure.
local function copyUnread(source, target)
    local copied, problem = pcall(copyFile, source, target, true)
    if not (copied and fileExists(target)) then
        return nil, not copied and tostring(problem) or "the copy is missing"
    end
    if problem == false then
        return nil, "copyFile returned false"
    end
    return true
end

--- Create the unread folder for the loaded slot under the user profile. The caller guards path and folder errors.
local function unreadDirectory(directory)
    local slot = string.match(directory, "([^/\\]+)[/\\]*$")
    assert(slot and slot ~= "." and slot ~= "..", "missing savegame folder name")
    local path = getUserProfileAppPath()
    assert(type(path) == "string" and path ~= "", "missing user profile path")
    for _, level in ipairs({ "modSettings", "FS25_FAE", "unread", slot }) do -- bound: four folder levels
        path = path .. level .. "/"
        assert(createFolder(path) ~= false, "could not create " .. path)
    end
    return path
end

--- Choose an unused name so a silent copy failure cannot pass the existence check on a prior session's file.
-- Limit the search to 1,000 names per file and slot. Leave all older copies untouched.
local function unusedPath(folder, name)
    for index = 1, 1000 do -- bound: 1,000 candidate names
        local path = folder .. name .. (index == 1 and "" or "." .. index)
        if not fileExists(path) then
            return path
        end
    end
    error("no unused name for " .. folder .. name)
end

--- On a refused load, try each original once. Record only this map's successful copies, for carryUnread alone.
-- Missing functions or folder errors disable the extra copy. A file error leaves the other file independent.
local function keepUnread(state)
    local what = "keeping a copy of the unread board"
    if not present(getUserProfileAppPath, "getUserProfileAppPath", what)
        or not present(createFolder, "createFolder", what) or not present(copyFile, "copyFile", what) then
        return
    end
    local folder = unreadDirectory(state.directory)
    state.kept = {}
    for _, name in ipairs(state.carry) do -- bound: two board files
        guarded("keeping a copy of " .. name, function()
            local target = unusedPath(folder, name)
            assert(copyUnread(state.directory .. "/" .. name, target))
            state.kept[name] = target
        end)
    end
end

--- Fill a missing target from the loaded file or this session's copy. On failure name the actual source,
-- or suggest checking savegameBackup when neither source remains.
local function carryFile(state, name, target)
    local source = state.directory .. "/" .. name
    local original = fileExists(source)
    if not original then
        source = state.kept and state.kept[name]
        if source == nil or not fileExists(source) then
            log("FAE: " .. name .. " was not carried to " .. target .. "; check savegameBackup")
            return
        end
    end
    local copied, problem
    if present(copyFile, "copyFile", "carrying an unread board") then
        copied, problem = copyUnread(source, target)
    end
    if not copied then
        local why = problem and (": " .. problem) or ""
        log("FAE: " .. source .. " was not carried to " .. target .. why
            .. (original and "; savegameBackup still has it" or ""))
    end
end

--- Carry files identified at a refused load only to a different save folder, skipping existing targets.
local function carryUnread(state, missionInfo)
    local directory = missionInfo ~= nil and missionInfo.savegameDirectory or nil
    if state.carry == nil or type(directory) ~= "string" or directory == state.directory then
        return
    end
    for _, name in ipairs(state.carry) do -- bound: two board files
        local target = directory .. "/" .. name
        if not fileExists(target) then
            carryFile(state, name, target)
        end
    end
end

--- Write the live board to `path` and check the file. After each write the path is marked when a file is there and it
-- has not passed the check, whether the write returned or raised; a write that passes or leaves no file ends the
-- mark. When the question whether a file is there raises, a failed write stays marked and what is known about this
-- session's file stays as it was. Returns true, nil and the board read back, or nil and the reason.
local function writeChecked(state, path)
    local written, reason, stored = writeAndCheck(state.view.board, path)
    state.marked[path] = not written or nil
    local ran, there = pcall(fileExists, path)
    if ran then
        state.wrote[path] = there
        state.marked[path] = there and state.marked[path] or nil
    end
    return written, reason, stored
end

--- Save the board with the savegame. At each career save the game passes a new empty folder (tempsavegame), puts it
-- in place of the savegame folder afterwards, and moves the old folder to savegameBackup. When `state.view` is nil
-- after a refused load (another format version included), `carryUnread` tries to fill missing files in a different
-- folder from the originals or this session's copies. `NOT_LOADED` stays set and no new board is written. When
-- `state.canSave` is false, `SAVE_OFF` is set and nothing is written. When the target folder holds neither board file,
-- `keepPrevious` writes `state.stored` to the second file (if any, logging one line and going on if it fails) and
-- `writeChecked` writes the live board to the board file. When the target folder holds either file, the in-place path
-- runs: `unreadFile` leaves unread files alone unless this session wrote the board file, `keepPrevious` copies an
-- unmarked readable board file into the second file (stopping the save and putting the older board back if that
-- fails), and `writeChecked` writes the board file (putting the older board back through `recover` if that fails
-- while the board file stays whole). A passed write updates `state.stored` to the board `checkWritten` read back and
-- clears `state.unread`, `state.notice` and any notice still on the view from openDialog. A failed write keeps
-- `state.stored` as it was and sets `NOT_SAVED`.
local function save(missionInfo)
    local state = Mod.state
    if state == nil then
        return
    end
    if state.view == nil then
        carryUnread(state, missionInfo)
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
    local kept, why, copied = keepPrevious(state, path, previous)
    if not kept then
        log("FAE: the board was not saved: the earlier board was not kept in " .. previous .. ": "
            .. tostring(why))
        state.notice = NOT_SAVED
        putBack(copied, path, previous)
        return
    end
    local written, reason, stored = writeChecked(state, path)
    if not written then
        log("FAE: the board was not saved to " .. path .. ": " .. tostring(reason))
        state.notice = NOT_SAVED
        if copied then
            recover(state, copied, path, previous)
        end
        return
    end
    state.stored = stored
    state.unread = false
    if state.openNotice ~= nil and state.view.message == state.openNotice then
        BoardView.say(state.view, nil)
    end
    state.openNotice = nil
    state.notice = nil
end

--- Return the live view of the loaded board, or nil when no board is loaded.
local function currentView()
    return Mod.state ~= nil and Mod.state.view or nil
end

--- Report whether the menu board dialog is loaded and currently open.
local function dialogOpen(state)
    return state ~= nil and state.dialog ~= nil and state.view ~= nil and state.view.open == true
end

--- Close the open menu, also on a failed opening that may have shown it before the opened hook ran.
local function closeDialog(state, openingFailed)
    if openingFailed or dialogOpen(state) then
        if g_gui ~= nil and type(g_gui.closeDialogByName) == "function" then
            g_gui:closeDialogByName(DIALOG_NAME)
        else
            state.dialog:close()
        end
    end
end

--- Report whether an open game GUI blocks the toggle key from opening the menu board.
local function guiBlocksToggle()
    local state = Mod.state
    return state ~= nil and state.dialog ~= nil and g_gui ~= nil
        and type(g_gui.getIsGuiVisible) == "function" and g_gui:getIsGuiVisible() == true
end

--- Restore each component's last hidden keys when the binding supports it. One bad event cannot block the others.
local function restoreKeyHelp(state)
    local binding = g_inputBinding
    if state.hiddenKeys == nil or binding == nil or not present(
        binding.setActionEventTextVisibility, "g_inputBinding.setActionEventTextVisibility", "restoring key help"
    ) then
        return
    end
    for _, ids in pairs(state.hiddenKeys) do -- bound: live input components registered for this map
        for _, id in ipairs(ids) do -- bound: six non-toggle actions
            guarded("restoring key help", binding.setActionEventTextVisibility, binding, id, true)
        end
    end
end

--- Log the reason and switch to text for this map. On an opening failure, close any partial menu, open the
-- text board even if the opened hook already ran, and restore the hidden keys.
local function fallback(state, part)
    if state.dialog ~= nil then
        guarded("closing the menu board", closeDialog, state, true)
        state.dialog = nil
        state.view.open = true
        restoreKeyHelp(state)
        state.hiddenKeys = nil
    end
    log("FAE: menu board unavailable (" .. tostring(part) .. "), the text board is used")
end

--- Remember only the notice, since reopening after Add can also carry a refusal. A raise, nil result or guarded
-- onOpen failure opens text with the same message.
local function openDialog(state, notice, refusal)
    state.openNotice = notice
    BoardView.say(state.view, notice or refusal)
    local ok, shown = pcall(function() return g_gui:showDialog(DIALOG_NAME) end)
    if state.dialog.faeFailure ~= nil then
        fallback(state, state.dialog.faeFailure)
    elseif not ok then
        fallback(state, "showDialog: " .. tostring(shown))
    elseif shown == nil then
        fallback(state, DIALOG_NAME .. ": showDialog returned nil")
    end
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

--- Close the menu board dialog when in use, mark it to reopen from `draw`, and start the add form.
local function addFromBoard(view)
    local state = Mod.state
    if state ~= nil and state.dialog ~= nil then
        closeDialog(state)
        state.reopen = true
    end
    return add(view)
end

--- Select `index` on the live view and run `fn(view)`, storing any refusal on the view's message line.
local function actAt(index, fn)
    local view = currentView()
    if view == nil then
        return
    end
    local selected, problem = BoardView.select(view, index)
    if selected == nil then
        BoardView.say(view, problem)
        return
    end
    local outcome, why = fn(view)
    if outcome ~= nil then
        why = nil
    end
    BoardView.say(view, why)
end

--- Remove finished jobs after syncing a valid list `index`, storing any refusal on the view's message line.
local function clearAt(index)
    local view = currentView()
    if view == nil then
        return
    end
    if type(index) == "number" then
        BoardView.select(view, index)
    end
    local removed, why = BoardView.clear(view)
    if removed ~= nil then
        why = nil
    end
    BoardView.say(view, why)
end

--- Return the translated column titles, empty-list line and button labels for `index`.
local function dialogLabels(index)
    local view = currentView()
    local stepKey = view ~= nil and BoardView.nextStep(view, index) or nil
    return {
        cargo = BoardView.text("fae_column_cargo", translate),
        quantity = BoardView.text("fae_column_quantity", translate),
        source = BoardView.text("fae_column_source", translate),
        destination = BoardView.text("fae_column_destination", translate),
        state = BoardView.text("fae_column_state", translate),
        claimant = BoardView.text("fae_column_claimant", translate),
        empty = BoardView.text("fae_empty_board", translate),
        act = BoardView.text(stepKey or "fae_button_act", translate),
        release = BoardView.text("fae_button_release", translate),
        add = BoardView.text("fae_button_add", translate),
        clear = BoardView.text("fae_button_clear", translate),
        back = BoardView.text("fae_button_back", translate),
    }
end

--- Return the translated dialog title with the current job count and singular or plural job word.
local function dialogTitle()
    local view = currentView()
    local count, word
    if view ~= nil then
        count, word = BoardView.jobCount(view, translate)
    end
    return BoardView.text("fae_dialog_title", translate) .. " - " .. (count or 0) .. " "
        .. (word or BoardView.text("fae_jobs", translate))
end

--- Return the translated pending notice or refusal line for the dialog's message text.
local function dialogMessage()
    local state = Mod.state
    local key = state ~= nil and (state.notice or (state.view ~= nil and state.view.message or nil)) or nil
    return key ~= nil and BoardView.text(key, translate) or ""
end

--- Start the add form from the dialog's Add button, recording any immediate refusal.
local function dialogAdd()
    local view = currentView()
    if view == nil then
        return
    end
    local started, why = addFromBoard(view)
    if started ~= nil then
        why = nil
    end
    BoardView.say(view, why)
end

--- Return the ten callbacks BoardDialog.create wires to the dialog controls.
local function dialogHooks()
    return {
        title = dialogTitle,
        rows = function()
            local view = currentView()
            return view ~= nil and BoardView.rows(view, translate) or {}
        end,
        message = dialogMessage,
        labels = dialogLabels,
        act = function(index) actAt(index, BoardView.act) end,
        release = function(index) actAt(index, BoardView.release) end,
        add = dialogAdd,
        clear = clearAt,
        opened = function()
            local view = currentView()
            if view ~= nil then
                view.open = true
            end
        end,
        closed = function()
            local view = currentView()
            if view ~= nil then
                view.open = false
            end
        end,
    }
end

--- Check every engine symbol the menu board needs; return nil when all are present, else the missing name.
local function dialogPart()
    if type(Mod.modDirectory) ~= "string" or Mod.modDirectory == "" then
        missing("g_currentModDirectory", MENU_BOARD)
        return "g_currentModDirectory"
    end
    if not present(Class, "Class", MENU_BOARD) then
        return "Class"
    end
    if type(DialogElement) ~= "table" then
        missing("DialogElement", MENU_BOARD)
        return "DialogElement"
    end
    for _, method in ipairs({ "new", "close", "onClickBack" }) do -- bound: three DialogElement methods
        local full = "DialogElement." .. method
        if not present(DialogElement[method], full, MENU_BOARD) then
            return full
        end
    end
    if type(g_gui) ~= "table" then
        missing("g_gui", MENU_BOARD)
        return "g_gui"
    end
    local guiMethods = { "loadProfiles", "loadGui", "showDialog", "getIsGuiVisible", "closeDialogByName" }
    for _, method in ipairs(guiMethods) do -- bound: five g_gui methods
        local full = "g_gui." .. method
        if not present(g_gui[method], full, MENU_BOARD) then
            return full
        end
    end
    return nil
end

local DIALOG_CALLS = {
    "onCreate", "onOpen", "onClose", "populateCellForItemInSection", "onListSelectionChanged",
    "onClickAct", "onClickRelease", "onClickAdd", "onClickClear", "onClickBack",
}

--- Contain GUI errors. Save creation and opening errors for setupDialog and openDialog to report once through
-- fallback, log other failures immediately and return zero if counting items fails.
local function guardDialog(controller)
    for _, name in ipairs(DIALOG_CALLS) do -- bound: ten controller callbacks
        local method = controller[name]
        controller[name] = function(self, ...)
            if name == "onCreate" or name == "onOpen" then
                local ok, problem = pcall(method, self, ...)
                if not ok then
                    controller.faeFailure = name .. ": " .. tostring(problem)
                end
            else
                guarded("menu board " .. name, method, self, ...)
            end
        end
    end
    local countItems = controller.getNumberOfItemsInSection
    controller.getNumberOfItemsInSection = function(self, ...)
        local count = 0
        guarded("menu board getNumberOfItemsInSection", function(...)
            count = countItems(self, ...)
        end, ...)
        return count
    end
end

--- Accept a void profile result. An explicit false stops setup before dialog creation. Keep the menu only if
-- loading and onCreate succeed. Otherwise select the closed text board.
setupDialog = function(state)
    local missingPart = dialogPart()
    if missingPart ~= nil then
        fallback(state, missingPart)
        return
    end
    local dir = Mod.modDirectory
    local base = string.sub(dir, -1) == "/" and dir or (dir .. "/")
    local dialogPath = base .. DIALOG_XML
    local controller, failedPart
    local ok = guarded("loading the menu board", function()
        if g_gui:loadProfiles(base .. PROFILES_XML) == false then
            failedPart = PROFILES_XML
            return
        end
        local created, why = BoardDialog.create({ Class = Class, DialogElement = DialogElement }, dialogHooks())
        if created == nil then
            failedPart = why or DIALOG_NAME
            return
        end
        guardDialog(created)
        if g_gui:loadGui(dialogPath, DIALOG_NAME, created) == nil or created.faeFailure ~= nil then
            failedPart = created.faeFailure or dialogPath
            return
        end
        controller = created
    end)
    if not ok or controller == nil then
        fallback(state, failedPart or "loading the menu board")
        return
    end
    state.dialog = controller
    log("FAE: menu board ready")
end

--- What each input action does with the view; each returns a result, or nil and the reason.
local ACTIONS = {
    { "FAE_BOARD_TOGGLE", BoardView.toggle },
    { "FAE_BOARD_UP", function(view) return BoardView.move(view, -1) end },
    { "FAE_BOARD_DOWN", function(view) return BoardView.move(view, 1) end },
    { "FAE_BOARD_ACT", BoardView.act },
    { "FAE_BOARD_RELEASE", BoardView.release },
    { "FAE_BOARD_ADD", addFromBoard },
    { "FAE_BOARD_CLEAR", BoardView.clear },
}

--- Run one input action. All but the toggle do nothing while the board is closed; the toggle hides a pending
-- notice, or toggles `NOT_LOADED` on and off when no board view is loaded.
local function onAction(name, run)
    if name == "FAE_BOARD_TOGGLE" and guiBlocksToggle() then
        return
    end
    local view = Mod.state ~= nil and Mod.state.view or nil
    local notice = Mod.state ~= nil and Mod.state.notice or nil
    if name == "FAE_BOARD_TOGGLE" and Mod.state ~= nil then
        if view == nil and (notice == NOT_LOADED or Mod.state.unreadNotice) then
            Mod.state.unreadNotice = true
            Mod.state.notice = notice == nil and NOT_LOADED or nil
        else
            Mod.state.notice = nil
        end
    end
    if view == nil or (name ~= "FAE_BOARD_TOGGLE" and not view.open) then
        return
    end
    if name == "FAE_BOARD_TOGGLE" and Mod.state.dialog ~= nil then
        openDialog(Mod.state, notice)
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
-- takes these too. When the menu dialog is in use or no board view is loaded, only `FAE_BOARD_TOGGLE` stays
-- visible in the game's key help. Keep the latest hidden ids per live component for a later menu failure.
-- Text-board fallback with a loaded view leaves all seven actions visible.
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
    local hideOthers = Mod.state == nil or Mod.state.view == nil or Mod.state.dialog ~= nil
    local canHide = hideOthers and present(
        binding.setActionEventTextVisibility, "g_inputBinding.setActionEventTextVisibility", "hiding key help"
    )
    local hidden = {}
    if Mod.state ~= nil and Mod.state.dialog ~= nil then
        Mod.state.hiddenKeys = Mod.state.hiddenKeys or setmetatable({}, { __mode = "k" })
        Mod.state.hiddenKeys[component] = hidden
    end
    for _, action in ipairs(ACTIONS) do -- bound: seven actions
        local name, run = action[1], action[2]
        local callback = function() guarded(name, onAction, name, run) end
        guarded("registering " .. name, function()
            local registered, eventId =
                binding:registerActionEvent(name, component, callback, false, true, false, true)
            -- Documented as false on a binding collision; any other value says nothing.
            if registered == false then
                refused(name)
            elseif canHide and eventId ~= nil then
                binding:setActionEventTextVisibility(eventId, name == "FAE_BOARD_TOGGLE")
                if name ~= "FAE_BOARD_TOGGLE" then
                    hidden[#hidden + 1] = eventId
                end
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

--- From `draw`, reopen the menu or fall back to text once the add form has ended and no other GUI is visible.
local function reopenDialog(state)
    if state.dialog == nil then
        state.reopen = false
        return
    end
    if BoardView.field(state.view) ~= nil or guiBlocksToggle() then
        return
    end
    state.reopen = false
    local pending = state.notice
    state.notice = nil
    openDialog(state, pending, state.view.message)
end

--- Draw the notice and the open fallback board's lines, and open a pending dialog.
local function draw()
    local state = Mod.state
    if state == nil then
        return
    end
    local rows = {}
    if state.notice ~= nil then
        if not dialogOpen(state) then
            local text = BoardView.text(state.notice, translate)
            rows[1] = { y = TEXT_Y + TEXT_STEP, selected = true, text = text }
        end
    end
    if state.view ~= nil then
        if state.ask then
            state.ask = false
            ask()
        elseif state.reopen then
            reopenDialog(state)
        end
        if state.dialog == nil then
            boardRows(state, rows)
        end
    end
    if #rows > 0 then
        render(rows)
    end
end

--- Load the map, flag a raising load and try to keep any files identified before a refused or failed read.
function Mod.loadMap()
    if not guarded("loading the job board", load) then
        Mod.state.notice = NOT_LOADED
    end
    if Mod.state.carry ~= nil and #Mod.state.carry > 0 then
        guarded("keeping unread board files", keepUnread, Mod.state)
    end
end

--- Mod event: one frame is drawn.
function Mod.draw()
    guarded(DRAWING, draw)
end

--- Mod event: the map is closing.
function Mod.deleteMap()
    local state = Mod.state
    Mod.state = nil
    if state ~= nil then
        guarded("closing the menu board", closeDialog, state)
        state.dialog = nil
    end
end

--- Callback of the text dialog.
function Mod.onText(_, text, clickOk)
    guarded("adding a job", takeText, text, clickOk)
end

--- After FSCareerMissionInfo.saveToXMLFile, guard the menu refresh separately so a GUI error cannot fail the save.
local function onSave(missionInfo)
    if not guarded("saving the job board", save, missionInfo) and Mod.state ~= nil then
        Mod.state.notice = NOT_SAVED
    elseif dialogOpen(Mod.state) and Mod.state.notice == nil then
        guarded("refreshing the menu board", function() Mod.state.dialog:refresh() end)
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

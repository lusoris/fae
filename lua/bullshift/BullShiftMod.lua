-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- The bullshift mod's shell binds game globals to the board, network, guidance and helper.
-- BoardEvents registers once. Its network names have not been measured in a two-player game.
-- A server publishes the board to joined players. Single player also has a server but no peers.
-- Joined clients display host snapshots and send requests. They never look for or save board files,
-- run guidance or helpers, or place markers. Without a network link a host can still play locally.
-- The file, guidance and helper behaviour below applies to hosts and offline play.
--
-- Either BullShift filename excludes the FAE pair, even on damage. Otherwise both FAE files follow the same
-- recovery rules. A successful import leaves those files untouched and writes only BullShift files on save.
-- A refused import uses the original names for both the profile copies and the next career folder.
-- Version 2 saves the board and delivery receipts under one checksum. Version 1 (0.1.0) loads with an
-- empty ledger and upgrades on the next save. Both files keep their own board and receipts together
-- through read-back, recovery and restoration. Saving flushes any open transfer first. If flushing
-- raises, the error is logged and saving continues. A hand back or a step on the board (dialog button or key) and
-- guidance becoming unavailable flush the trip first too; a client never flushes.
--
-- Hosts load and save the job board with the savegame. All players open it as a menu dialog through
-- lua/bullshift/BoardDialog.lua (mod/gui/BullShiftProfiles.xml and mod/gui/BullShiftBoardDialog.xml) when the game's GUI classes are
-- there. A step or hand back follows the displayed job id even when earlier rows disappear.
-- When the job's next step differs from the button caption, the click only refreshes the dialog.
-- This check also applies to joined clients and has not been tried in the game yet.
-- A false result from loadProfiles stops setup before dialog creation. A nil or true result lets it proceed.
-- If setup or opening fails (including onCreate or onOpen), one fallback line names the reason. The mod
-- uses lua/bullshift/BoardView.lua for the text board, closing a possibly shown menu and opening the text board immediately
-- on an opening failure. Missing engine names checked by present switch off the affected feature and log once per
-- name. A saved file is read back and compared with the board; one that does not read back the same
-- counts as not saved. At each career save the game passes a new empty folder (tempsavegame), puts it in place of
-- the savegame folder afterwards, and moves the old folder to savegameBackup. Mod.state.stored keeps a separate
-- unmarked board object for what is last known on disk (read a second time at load, from the second file too, and taken
-- from checkWritten after a passed save). When the target folder holds neither board file, state.stored goes into the
-- second file first (logging one line and still saving the board file if that fails); when the target folder holds
-- either file, the in-place path copies the board file into the second file first and puts the second file's older
-- board back if the save fails while the board file stays whole (logging if the last repair try also fails). When a
-- failed save leaves a marked, readable wrong board file, the second file is rewritten with `bullshiftJobBoard#rejected` set
-- to that wrong file's checksum (holding state.stored in a new folder or what recover left in place; on the first save
-- of a new career with state.stored nil and no second file, nothing is written as there is nothing to protect; a failed
-- mark write logs once and runs the single unmarked repair try). At load, a board file whose checksum matches the
-- second file's `rejected` mark is refused in favour of the second file and stays marked; a passed save clears any
-- matching mark on the second file after verifying the board file so no stop between writes loses a good board. When a
-- saved board was refused at load (another format version included), the mod tries to keep each file under
-- modSettings/FS25_BullShift/unread/<slot>/ in the user profile, checking up to 1,000 names per file to avoid older copies.
-- A save into another folder uses copyFile for missing targets, taking the loaded file first and this session's copy
-- only if the original is gone. These copies are never loaded as boards. Failures are logged and no new board is
-- written.
-- The shell guards network updates separately from guidance, drawing and saving. When the menu dialog
-- is in use, only the open key and the helper key stay visible in the game's key help; when no board view is
-- loaded, only the open key does. Opening failures restore hidden keys across components and input contexts.
-- A board that was not read, cannot be saved or came from the second file is said in one line on screen while
-- the board is closed (and above the fallback text board), and in the menu dialog's message line when opened, until
-- the toggle key hides it; when no board view is loaded, the toggle key toggles the unread-board notice on and off.
-- A successful save clears that notice if it is still there and refreshes an open menu under a separate guard.
-- Hosts reopen saved player: and helper claims through SharedBoard and AutoShell. Without AutoShell or
-- HelperDriver, or if setup fails, log once and keep the board and guidance.
-- With no menu open, BULLSHIFT_HELPER refreshes live bindings and offers the guided job in the player's vehicle to
-- the game's own helper or takes a running job back.
-- The native helper checks discharge nodes for a single crop before a direct delivery. This is untried in game.
-- Native delivery of cargo already aboard uses the same single-line logger as helper refusals.
-- Mod.update advances helper time, ticks AutoShell (or DriveShell without AutoShell),
-- keeps polling a running helper even when guidance is unavailable or raises, and
-- tracks the helper's vehicle before the player's for cargo, position and the map marker. Drawing shows guidance and
-- any helper status line below the notice while the board is closed. A marker failure leaves text guidance
-- available, and a guidance failure leaves the board and helper handover available.
--
-- Load JobLifecycle, JobBoard, Handover, HelperDriver, Receipts, BoardSave, SharedBoard, BoardView,
-- BoardEvents, BoardDialog, GameCargo, DriveShell and AutoShell first.
-- `source()` defines the global `BullShiftMod` and installs its hooks once. `dofile` also returns the table.

if not (BullShiftJobBoard and BullShiftBoardSave and BullShiftBoardView and BullShiftBoardDialog) then
    print("BullShift: JobBoard, BoardSave, BoardView or BoardDialog is not loaded, the job board is off")
    return nil
end

local JobBoard, BoardSave, BoardView, BoardDialog = BullShiftJobBoard, BullShiftBoardSave, BullShiftBoardView, BullShiftBoardDialog
local DriveShell, Receipts = BullShiftDriveShell, BullShiftReceipts
local SharedBoard, BoardEvents = BullShiftSharedBoard, BullShiftBoardEvents
local AutoShell, HelperDriver, GameCargo = BullShiftAutoShell, BullShiftHelperDriver, BullShiftGameCargo

--- The listener table; a second load of this file reuses it, so the hooks stay installed once.
local Mod = BullShiftMod or { reported = {} }
if g_currentModDirectory ~= nil or Mod.modDirectory == nil then
    Mod.modDirectory = g_currentModDirectory
end

local XML_NAME = "bullshiftJobBoardXML"
local DIALOG_NAME = "BullShiftBoardDialog"
local PROFILES_XML = "gui/BullShiftProfiles.xml"
local DIALOG_XML = "gui/BullShiftBoardDialog.xml"
local MENU_BOARD = "the menu board"
--- What `draw` is called in a failure line; it runs every frame.
local DRAWING = "drawing the job board"
local UPDATING, MARKER, HELPER = "updating guidance", "the guidance marker", "the hired helper"
local NETWORK = "the board network"
local WAITING, NO_ANSWER = "bullshift_notice_waiting", "bullshift_notice_no_answer"
local HELLO_INTERVAL_MS, MAX_HELLOS = 5000, 24
--- Most characters the text dialog takes.
local MAX_CHARACTERS = 64
--- Left edge, top, line height and size of the board text, in screen fractions from the bottom left. The left edge
-- lies right of the game's key help list (x 0.015 to 0.187); the top row, the notice at TEXT_Y + TEXT_STEP, is at 0.95.
local TEXT_X, TEXT_Y, TEXT_STEP, TEXT_SIZE = 0.2, 0.928, 0.022, 0.016
--- Offset right and down and alpha of the black shadow under each text row, for contrast on a bright sky.
local SHADOW, SHADOW_ALPHA = 0.001, 0.75
--- The l10n keys of the notice line: this save left the board out, this session cannot save it, it was not read.
local NOT_SAVED, SAVE_OFF, NOT_LOADED = "bullshift_notice_not_saved", "bullshift_notice_save_off", "bullshift_notice_not_loaded"
--- The l10n key of the notice line for a board loaded from the second file.
local FROM_PREVIOUS = "bullshift_notice_previous"

--- Print one log line, the only print of this file after the load guard. A reason can carry saved text, so every
-- control character becomes a backslash and its byte number: no text starts a line of its own.
local function log(line)
    print((string.gsub(line, "%c", function(byte) return string.format("\\%03d", string.byte(byte)) end)))
end

--- Print the line for a missing engine name, once per name.
local function missing(name, what)
    if not Mod.reported[name] then
        Mod.reported[name] = true
        log("BullShift: " .. name .. " is missing in this game version, " .. what .. " is off")
    end
end

--- Check an engine name against its expected type (a function by default).
local function present(value, name, what, kind)
    if type(value) == (kind or "function") then
        return true
    end
    missing(name, what)
    return false
end

--- Return pcall status and up to two results. Log failures of per-frame and network callbacks only once.
local function guarded(what, fn, ...)
    local ok, problem, reason = pcall(fn, ...)
    local repeated = what == DRAWING or what == UPDATING or what == MARKER or what == NETWORK
    if not ok and not (repeated and Mod.reported[what]) then
        Mod.reported[what] = true
        log("BullShift: " .. what .. " failed: " .. tostring(problem))
    end
    return ok, problem, reason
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

--- Use the same root for the version check, both snapshots and the optional rejection mark.
local function fileReaders(BoardSave)
    --- Return the board, ledger, checksum and any rejected mark as one snapshot, or nil, the reason and whether the
    -- format is unsupported.
    local function readBoard(path)
        local otherFormat = false
        --- Inspect the version and read the complete snapshot before closing the document.
        local snapshot, reason = withXml(loadXMLFile(XML_NAME, path), function(xml)
            otherFormat = BoardSave.otherFormat(xml)
            local board, ledger, checksum, rejected = BoardSave.read(xml)
            if not board then
                return nil, ledger
            end
            return { board = board, ledger = ledger, checksum = checksum, rejected = rejected }
        end)
        return snapshot, reason, otherFormat
    end

    --- Return the snapshot at `previous`, or nil when the file is missing, unreadable or raises.
    local function olderBoard(previous)
        --- A failed optional lookup must leave the readable main file usable.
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

    return readBoard, olderBoard
end

--- Bind both file readers to one root and derive its filenames together.
local function boardSource(root)
    local source = { main = root .. ".xml", previous = root .. "Previous.xml", root = root }
    source.readBoard, source.olderBoard = fileReaders({
        --- Read only the root belonging to this pair.
        read = function(xml) return BoardSave.read(xml, root) end,
        --- Check that same root before deciding whether recovery is allowed.
        otherFormat = function(xml) return BoardSave.otherFormat(xml, root) end,
    })
    return source
end

local CURRENT = boardSource(BoardSave.ROOT)
local ORIGINAL = boardSource(BoardSave.OLD_ROOT)
--- Save verification and in-place backup always use the current names and root.
local FILE_NAME, PREVIOUS_NAME = CURRENT.main, CURRENT.previous
local readBoard, olderBoard = CURRENT.readBoard, CURRENT.olderBoard

--- Write `snapshot` (including any `rejected` checksum mark) to `path` through a fresh XML document.
-- Returns true, or nil and the reason.
local function writeBoard(snapshot, path)
    return withXml(createXMLFile(XML_NAME, path, CURRENT.root), function(xml, id)
        local written, reason = BoardSave.write(snapshot.board, xml, snapshot.ledger, snapshot.rejected)
        if not written then
            return nil, reason
        end
        if not saveXMLFile(id) then
            return nil, "the XML document could not be saved"
        end
        return true
    end)
end

--- Read the file just written back from `path` and compare its board, ledger and any `rejected` mark with `snapshot`.
-- Returns true, nil and the snapshot read back, or nil and the reason.
local function checkWritten(snapshot, path)
    if not fileExists(path) then
        return nil, "the written file is not there"
    end
    local stored, reason = readBoard(path)
    if stored == nil then
        return nil, "the written file cannot be read: " .. tostring(reason)
    end
    local same, mismatch = BoardSave.matches(snapshot.board, stored.board, snapshot.ledger, stored.ledger)
    if same and snapshot.rejected ~= stored.rejected then
        return nil, "the rejected mark differs"
    end
    return same, mismatch, same and stored or nil
end

--- Write `snapshot` to `path` and check the file, both under one pcall: a raise is a failed write and its text the
-- reason. Returns true, nil and the snapshot read back, or nil and the reason.
local function writeAndCheck(snapshot, path)
    local written, reason, stored
    local ran, problem = pcall(function()
        written, reason = writeBoard(snapshot, path)
        if written then
            written, reason, stored = checkWritten(snapshot, path)
        end
    end)
    if not ran then
        written, reason, stored = nil, tostring(problem), nil
    end
    return written, reason, stored
end

--- Report whether the file at `path` is there and reads as `snapshot`. A raise, or no board, is a no.
local function holds(snapshot, path)
    local ran, same = pcall(checkWritten, snapshot, path)
    return ran and same == true
end

--- Return the directory of the loaded savegame, or nil after printing why there is none: a new savegame may have no
-- folder yet; an absent missionInfo or a directory that is no string is a missing engine name, told by a second
-- result of true.
local function loadDirectory()
    local info = g_currentMission ~= nil and g_currentMission.missionInfo or nil
    if info ~= nil and info.savegameDirectory == nil then
        log("BullShift: this savegame has no folder yet, starting an empty board")
        return nil
    end
    local directory = info ~= nil and info.savegameDirectory or nil
    if type(directory) ~= "string" then
        missing("g_currentMission.missionInfo.savegameDirectory", "loading the saved board")
        return nil, true
    end
    return directory
end

local setupAuto, setupDialog

local function emptySnapshot()
    return { board = JobBoard.new(), ledger = assert(Receipts.new("bullshift")) }
end

--- Send only to the host. A missing or failing link must never turn a client action into a local edit.
local function sendRequest(request)
    if not Mod.link then return nil, NO_ANSWER end
    local ok, sent, reason = guarded(NETWORK, BoardEvents.send, Mod.link, request)
    if not ok then return nil, "bullshift_shared_bad" end
    return sent, reason
end

--- Build a request-only client view or reopen remote and helper claims on the live host board.
-- Keep the last disk snapshot separate. Report the source name and count once on import.
-- Both roles use the same menu dialog.
local function ready(snapshot, canSave, unread, stored, client)
    local view = assert(BoardView.new(snapshot.board))
    Mod.state = {
        view = view, ledger = snapshot.ledger, stored = stored, canSave = canSave, unread = unread,
        wrote = {}, marked = {}, now = 0, client = client,
    }
    if client then
        view.send = sendRequest
        Mod.state.notice = Mod.link and WAITING or NO_ANSWER
        Mod.state.hellos, Mod.state.helloInMs = 0, 0
    else
        if not canSave or not Mod.saveHooked then
            Mod.state.notice = SAVE_OFF
        end
        if stored then
            guarded(NETWORK, function() assert(SharedBoard.reopen(view.shared, "player:")) end)
        end
        setupAuto(Mod.state, snapshot.board)
    end
    local message = snapshot.imported and "imported " .. snapshot.imported or "job board ready"
    log("BullShift: " .. message .. ", " .. #assert(JobBoard.list(snapshot.board)) .. " jobs")
    setupDialog(Mod.state)
end

--- Load the board of the save before, for a board file at `path` that is missing, damaged or marked rejected,
-- reading a second unmarked board object from `previous` into `state.stored`. Returns whether `previous` was there and
-- read, and the reason when it is there and does not read.
local function loadPrevious(path, previous, reason, source)
    if not fileExists(previous) then
        return false
    end
    local readBoard = source.readBoard
    local snapshot, why = readBoard(previous)
    local stored
    if snapshot ~= nil then
        stored, why = readBoard(previous)
        if stored ~= nil then
            stored.rejected = nil
        end
    end
    if snapshot == nil or stored == nil then
        return false, why
    end
    log("BullShift: " .. path .. " was not read: " .. tostring(reason)
        .. "; the board of the save before was loaded from " .. previous)
    if source == ORIGINAL then snapshot.imported = source.previous end
    ready(snapshot, true, false, stored)
    Mod.state.notice = Mod.state.notice or FROM_PREVIOUS
    return true
end

--- Select the original pair only if both current names are absent, before opening any document.
local function loadSource(directory)
    local found = fileExists(directory .. "/" .. CURRENT.main)
    local hasPrevious = fileExists(directory .. "/" .. CURRENT.previous)
    if found or hasPrevious then return CURRENT, found, hasPrevious end
    return ORIGINAL, fileExists(directory .. "/" .. ORIGINAL.main), fileExists(directory .. "/" .. ORIGINAL.previous)
end

--- Clients start empty without looking for files. Hosts and offline players select one pair for the entire load
-- and read the savegame's board or start an empty one. Record the folder and the files found there so a career
-- save after a refused read can carry them across the game's folder swap. Read the selected file a second time
-- into an unmarked `state.stored` so live changes cannot affect the backup. A new career with neither file
-- starts with `state.stored` nil. A missing or damaged board file, checksum mismatch included, or a board file whose
-- checksum matches the `rejected` mark in a readable second file, gives way to the second file when that one reads
-- (keeping the rejected board file marked in `state.marked`); a file of another format version or an unreadable saved
-- board leaves `state.view` nil and the `NOT_LOADED` notice.
local function load(client)
    Mod.state = {}
    if client then return ready(emptySnapshot(), false, false, nil, true) end
    local canRelease = present(delete, "delete", "loading and saving the board")
    local canLook = present(fileExists, "fileExists", "loading and saving the board")
    if not (canRelease and canLook) then return ready(emptySnapshot(), false, true) end
    local directory, nameMissing = loadDirectory()
    if directory == nil then
        ready(emptySnapshot(), true, true)
        if nameMissing and Mod.state.notice == nil then
            Mod.state.notice = NOT_LOADED
        end
        return
    end
    local source, found, hasPrevious = loadSource(directory)
    local path, previous = directory .. "/" .. source.main, directory .. "/" .. source.previous
    local carry = found and { source.main } or {}
    if hasPrevious then carry[#carry + 1] = source.previous end
    Mod.state = { directory = directory, carry = carry }
    local snapshot, stored, reason, otherFormat, rejected
    if found then
        snapshot, reason, otherFormat = source.readBoard(path)
        if snapshot ~= nil then
            local second = hasPrevious and source.olderBoard(previous) or nil
            if second ~= nil and second.rejected == snapshot.checksum then
                snapshot, reason, rejected = nil, "the file failed the check of the save before", true
            else
                stored, reason, otherFormat = source.readBoard(path)
                if stored ~= nil then stored.rejected = nil end
                snapshot = stored ~= nil and snapshot or nil
            end
        end
    end
    if snapshot == nil and not otherFormat then
        local loaded, why = loadPrevious(path, previous, found and reason or "the file is not there", source)
        if loaded then
            Mod.state.marked[path] = rejected
            return
        end
        if why ~= nil and found then
            log("BullShift: " .. previous .. " was not read: " .. tostring(why))
        elseif why ~= nil then
            -- With no board file, the second file is the saved board: it is refused below.
            path, reason, found = previous, why, true
        end
    end
    if not found then return ready(emptySnapshot(), true, false) end
    if snapshot == nil then
        Mod.state.notice = NOT_LOADED
        log("BullShift: " .. path .. " was not read: " .. tostring(reason)
            .. "; the job board and saving are off; "
            .. "a career save carries the file over unchanged; back it up before you repair or remove it")
        return
    end
    if source == ORIGINAL then snapshot.imported = source.main end
    ready(snapshot, true, false, stored)
end

--- Write the earlier board into the second file at `previous` and check it. At a career save the game passes a new
-- empty folder (tempsavegame) before putting it in place of the savegame folder and moving the old folder to
-- savegameBackup: when neither `path` nor `previous` is in the target folder, `state.stored` is written to `previous`
-- without any rejected mark (nothing when `state.stored` is nil; one log line and true on failure so the board file is
-- still saved). When the target folder holds either file, the in-place path runs: a `path` marked by this session,
-- missing or unreadable leaves `previous` alone; otherwise `path` is copied unmarked to `previous` after reading
-- `previous`'s older board so it can be put back, returning `kept, why, copied`.
local function keepPrevious(state, path, previous)
    if not fileExists(path) and not fileExists(previous) then
        if state.stored ~= nil then
            local storedOk, why = writeAndCheck(state.stored, previous)
            if not storedOk then
                log("BullShift: the earlier board was not kept in " .. previous .. ": " .. tostring(why))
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
    local copied = { current = earlier, older = olderBoard(previous) }
    earlier = { board = earlier.board, ledger = earlier.ledger }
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
    if not holds(copied.current, path) then
        return false
    end
    if copied.older == nil then
        return true
    end
    local restored, why = writeAndCheck(copied.older, previous)
    if not restored then
        log("BullShift: the older board was not put back into " .. previous .. ": " .. tostring(why))
    end
    return true, not restored
end

--- Write `current` into `previous` once more as the last repair attempt, logging one line when that fails.
local function repairPrevious(current, previous)
    local repaired, why = writeAndCheck(current, previous)
    if not repaired then
        log("BullShift: the second board file was not repaired in " .. previous .. ": " .. tostring(why))
    end
end

--- After a failed write of the board file at `path`: when the file still reads as the copied board, put the second
-- file back and end the mark, so the next save copies that board again. When the put-back failed and the second file
-- reads as neither board, `repairPrevious` writes the copied board into it once more and logs if that also fails.
local function recover(state, copied, path, previous)
    local whole, failed = putBack(copied, path, previous)
    if not whole then
        return
    end
    state.marked[path] = nil
    if failed and not holds(copied.current, previous) and not holds(copied.older, previous) then
        repairPrevious(copied.current, previous)
    end
end

--- After `writeChecked` left `path` marked and readable as a wrong board, write the second file at `previous` with
-- `rejected` set to that wrong board's checksum (holding `state.stored` in a new folder, or what `previous` holds on
-- the in-place path). On the first save of a new career (`state.stored` nil and no second file), writes nothing as
-- there is no earlier board to protect. Logs once on failure and runs the single unmarked repair try when needed.
local function markRejected(state, newFolder, path, previous)
    if not state.marked[path] then
        return
    end
    local wrong = olderBoard(path)
    local base = wrong ~= nil and (newFolder and state.stored or olderBoard(previous)) or nil
    if base == nil then
        return
    end
    local marked = { board = base.board, ledger = base.ledger, rejected = wrong.checksum }
    if holds(marked, previous) then
        return
    end
    local markedOk, why = writeAndCheck(marked, previous)
    if not markedOk then
        log("BullShift: the rejected board was not marked in " .. previous .. ": " .. tostring(why))
        local unmarked = { board = base.board, ledger = base.ledger }
        if not holds(unmarked, previous) then
            repairPrevious(unmarked, previous)
        end
    end
end

--- After an in-place save wrote and checked `path` without rewriting `previous`, clear `previous` when its `rejected`
-- mark equals `stored.checksum`. Runs after `path` is verified so a stop between the two writes loses no good board;
-- returns false only when clearing failed and `previous` still carries that matching mark.
local function clearRejected(state, stored, path, previous)
    local second = olderBoard(previous)
    if second == nil or second.rejected ~= stored.checksum then
        return true
    end
    local clean = { board = second.board, ledger = second.ledger }
    local cleared, why = writeAndCheck(clean, previous)
    if not cleared then
        log("BullShift: the rejected mark was not cleared in " .. previous .. ": " .. tostring(why))
        local remaining = olderBoard(previous)
        if remaining ~= nil and remaining.rejected == stored.checksum then
            state.marked[path] = true
            state.notice = NOT_SAVED
            return false
        end
    end
    return true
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
    for _, level in ipairs({ "modSettings", "FS25_BullShift", "unread", slot }) do -- bound: four folder levels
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
            log("BullShift: " .. name .. " was not carried to " .. target .. "; check savegameBackup")
            return
        end
    end
    local copied, problem
    if present(copyFile, "copyFile", "carrying an unread board") then
        copied, problem = copyUnread(source, target)
    end
    if not copied then
        local why = problem and (": " .. problem) or ""
        log("BullShift: " .. source .. " was not carried to " .. target .. why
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
    local live = { board = state.view.board, ledger = state.ledger }
    local written, reason, stored = writeAndCheck(live, path)
    state.marked[path] = not written or nil
    local ran, there = pcall(fileExists, path)
    if ran then
        state.wrote[path] = there
        state.marked[path] = there and state.marked[path] or nil
    end
    return written, reason, stored
end

--- Close the trip's open transfer on the host or offline, logging a raise; a client never flushes.
local function flushTrip(state)
    if state ~= nil and not state.client and state.drive and state.view then
        guarded("flushing the current transfer", DriveShell.flush, state.drive, state.view.board)
    end
end

--- A client save leaves files and notices alone. Hosts and offline players flush and save the board.
-- At each career save the game passes a new empty folder (tempsavegame), puts it
-- in place of the savegame folder afterwards, and moves the old folder to savegameBackup. When `state.view` is nil
-- after a refused load (another format version included), `carryUnread` tries to fill missing files in a different
-- folder from the originals or this session's copies. `NOT_LOADED` stays set and no new board is written. When
-- `state.canSave` is false, `SAVE_OFF` is set and nothing is written. When the target folder holds neither board file,
-- `keepPrevious` writes unmarked `state.stored` to the second file (if any, logging one line and going on if it fails)
-- and `writeChecked` writes the live board to the board file. When the target folder holds either file, the in-place
-- path runs: `unreadFile` leaves unread files alone unless this session wrote the board file, `keepPrevious` copies an
-- unmarked readable board file into the second file (stopping the save and putting the older board back if that fails),
-- and `writeChecked` writes the board file (putting the older board back through `recover` if that fails while the
-- board file stays whole). When `writeChecked` fails leaving a marked, readable wrong board file, `markRejected`
-- records that file's checksum on the second file (or does nothing on a new career's first save). A passed write clears
-- any matching `rejected` mark on an untouched second file after verifying `path`, updates `state.stored` to the board
-- `checkWritten` read back and clears `state.unread`, `state.notice` and any notice still on the view from openDialog;
-- a failed write keeps `state.stored` as it was and sets `NOT_SAVED`.
local function save(missionInfo)
    local state = Mod.state
    if state == nil or state.client then
        return
    end
    if state.view == nil then
        carryUnread(state, missionInfo)
        state.notice = NOT_LOADED
        return
    end
    flushTrip(state)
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
        log("BullShift: the board was not saved: " .. held .. " holds a board that was not read")
        state.notice = NOT_SAVED
        return
    end
    local newFolder = not fileExists(path) and not fileExists(previous)
    local kept, why, copied = keepPrevious(state, path, previous)
    if not kept then
        log("BullShift: the board was not saved: the earlier board was not kept in " .. previous .. ": "
            .. tostring(why))
        state.notice = NOT_SAVED
        putBack(copied, path, previous)
        return
    end
    local written, reason, stored = writeChecked(state, path)
    if not written then
        log("BullShift: the board was not saved to " .. path .. ": " .. tostring(reason))
        state.notice = NOT_SAVED
        if copied then
            recover(state, copied, path, previous)
        end
        markRejected(state, newFolder, path, previous)
        return
    end
    if not newFolder and copied == nil and not clearRejected(state, stored, path, previous) then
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

local function networkLog(reason)
    local line = "BullShift: " .. NETWORK .. ": " .. tostring(reason)
    if Mod.reported[line] then return end
    Mod.reported[line] = true
    log(line)
end

local function refreshDialog(state)
    if dialogOpen(state) then state.dialog:refresh() end
end

local function received(board)
    local state = Mod.state
    if not state or not state.client then return end
    local view = state.view
    assert(BoardView.show(view, board))
    state.helloInMs = nil
    if state.notice == WAITING or state.notice == NO_ANSWER then state.notice = nil end
    if view.message == WAITING or view.message == NO_ANSWER then BoardView.say(view, nil) end
    refreshDialog(state)
end

local function refusedRequest(key)
    -- A refused request cannot authorize acting on a later replacement row.
    local state = Mod.state
    if not state or not state.client then return end
    assert(BoardView.say(state.view, key))
    if state.dialog then state.dialog.clearingId = nil end
    refreshDialog(state)
end

local function installNetwork()
    if not BoardEvents then return networkLog("missing BullShiftBoardEvents") end
    local link, reason = BoardEvents.new(_G, {
        board = function()
            local view = currentView()
            -- Tick skips empty peer sets. Remember the first hello's board before a helper can change it.
            if view and Mod.link.count == 0 then
                local ok, revision, problem = guarded(NETWORK, SharedBoard.refresh, view.shared)
                if not ok then return nil end
                if not revision then
                    networkLog(problem)
                    return nil
                end
            end
            return view
        end,
        received = function(board) guarded(NETWORK, received, board) end,
        refused = function(key) guarded(NETWORK, refusedRequest, key) end,
        log = networkLog,
    })
    if not link then return networkLog(reason) end
    Mod.link = link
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

--- Restore hidden keys in every retained context. One bad event cannot block the others.
local function restoreKeyHelp(state)
    local binding = g_inputBinding
    if state.hiddenKeys == nil or binding == nil or not present(
        binding.setActionEventTextVisibility, "g_inputBinding.setActionEventTextVisibility", "restoring key help"
    ) then
        return
    end
    for _, contexts in pairs(state.hiddenKeys) do -- bound: live input components registered for this map
        for _, ids in pairs(contexts) do -- bound: registered context names and two unnamed registrations
            for _, id in ipairs(ids) do -- bound: six hidden actions
                guarded("restoring key help", binding.setActionEventTextVisibility, binding, id, true)
            end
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
    log("BullShift: menu board unavailable (" .. tostring(part) .. "), the text board is used")
end

--- Remember only the notice, since reopening after Add can also carry a refusal. A raise, nil result or guarded
-- onOpen failure opens text with the same message.
local function openDialog(state, notice, refusal)
    state.openNotice = notice
    BoardView.say(state.view, notice or refusal)
    local ok, shown = pcall(function() return g_gui:showDialog(DIALOG_NAME) end)
    if state.dialog.bullshiftFailure ~= nil then
        fallback(state, state.dialog.bullshiftFailure)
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
    local ok, problem = pcall(TextInputDialog.show, Mod.onText, Mod, "", prompt, prompt, MAX_CHARACTERS,
        BoardView.text("bullshift_confirm", translate))
    if not ok then
        -- Drop the unfinished form so draw can reopen the board.
        BoardView.cancelAdd(state.view)
        error(problem, 0)
    end
end

--- Start the add form and open its first dialog. Returns the field, or nil and the reason.
local function add(view)
    if TextInputDialog == nil or not present(TextInputDialog.show, "TextInputDialog.show", "adding jobs") then
        return nil, "bullshift_reason_no_dialog"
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

--- Ignore a stale dialog step before flushing. The text board reads live rows and supplies no step key.
-- A flush that starts or finishes the job already did the requested step.
local function stepJob(view, displayedStep)
    local before = BoardView.nextStep(view)
    if displayedStep ~= nil and displayedStep ~= before then
        return true
    end
    flushTrip(Mod.state)
    if BoardView.nextStep(view) ~= before then
        return true
    end
    return BoardView.act(view)
end

--- Close a settling transfer, then hand the job back. A job this finished is no longer held and is refused.
local function releaseJob(view)
    flushTrip(Mod.state)
    return BoardView.release(view)
end

--- Resolve the displayed id against the current board before running a single-job action.
local function actAt(id, fn, displayedStep)
    local view = currentView()
    if view == nil then
        return
    end
    local jobs, reason = JobBoard.list(view.board)
    if not jobs then
        BoardView.say(view, reason)
        return
    end
    local index
    for i, job in ipairs(jobs) do -- bound: JobBoard.MAX_JOBS
        if job.id == id then
            index = i
            break
        end
    end
    if not index then
        BoardView.say(view, "bullshift_reason_no_job")
        return
    end
    local selected, problem = BoardView.select(view, index)
    if selected == nil then
        BoardView.say(view, problem)
        return
    end
    local outcome, why = fn(view, displayedStep)
    if outcome ~= nil then
        why = nil
    end
    BoardView.say(view, why)
end

--- Return the selected finished id only if the clear succeeded locally or was sent to the server.
local function clearAt(index, id)
    local view = currentView()
    if view == nil then
        return
    end
    if type(index) == "number" then
        BoardView.select(view, index)
    end
    local job = id and JobBoard.get(view.board, id)
    local removed, why = BoardView.clear(view)
    if removed ~= nil then
        why = nil
    end
    BoardView.say(view, why)
    if removed ~= nil and job and job.state == "finished" then return id end
end

--- Return the translated labels and the untranslated step key for `index`.
local function dialogLabels(index)
    local view = currentView()
    local stepKey = view ~= nil and BoardView.nextStep(view, index) or nil
    return {
        cargo = BoardView.text("bullshift_column_cargo", translate),
        quantity = BoardView.text("bullshift_column_quantity", translate),
        source = BoardView.text("bullshift_column_source", translate),
        destination = BoardView.text("bullshift_column_destination", translate),
        state = BoardView.text("bullshift_column_state", translate),
        claimant = BoardView.text("bullshift_column_claimant", translate),
        empty = BoardView.text("bullshift_empty_board", translate),
        step = stepKey,
        act = BoardView.text(stepKey or "bullshift_button_act", translate),
        release = BoardView.text("bullshift_button_release", translate),
        add = BoardView.text("bullshift_button_add", translate),
        clear = BoardView.text("bullshift_button_clear", translate),
        back = BoardView.text("bullshift_button_back", translate),
    }
end

--- Return the translated dialog title with the current job count and singular or plural job word.
local function dialogTitle()
    local view = currentView()
    local count, word
    if view ~= nil then
        count, word = BoardView.jobCount(view, translate)
    end
    return BoardView.text("bullshift_dialog_title", translate) .. " - " .. (count or 0) .. " "
        .. (word or BoardView.text("bullshift_jobs", translate))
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
        -- Resolve the row by id and compare its step with the displayed one.
        act = function(id, step) actAt(id, stepJob, step) end,
        release = function(id) actAt(id, releaseJob) end,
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
                    controller.bullshiftFailure = name .. ": " .. tostring(problem)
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
        if g_gui:loadGui(dialogPath, DIALOG_NAME, created) == nil or created.bullshiftFailure ~= nil then
            failedPart = created.bullshiftFailure or dialogPath
            return
        end
        controller = created
    end)
    if not ok or controller == nil then
        fallback(state, failedPart or "loading the menu board")
        return
    end
    state.dialog = controller
    log("BullShift: menu board ready")
end

--- Return the vehicle the player currently occupies, never the helper's vehicle.
local function playerVehicle()
    local player = g_localPlayer
    if type(player) == "table" and type(player.getIsInVehicle) == "function"
        and type(player.getCurrentVehicle) == "function" and player:getIsInVehicle() then
        return player:getCurrentVehicle()
    end
end

--- Bind native job control separately from limits, job creation and farm information.
local function fillNative(engine, mission)
    local player, stop = g_localPlayer, AIMessageSuccessStoppedByUser
    local ai = mission.aiSystem
    local types = mission.aiJobTypeManager
    if not (present(ai, "g_currentMission.aiSystem", HELPER, "table")
        and present(ai.startJob, "g_currentMission.aiSystem.startJob", HELPER)
        and present(ai.stopJob, "g_currentMission.aiSystem.stopJob", HELPER)
        and present(ai.activeJobs, "g_currentMission.aiSystem.activeJobs", HELPER, "table")
        and present(stop, "AIMessageSuccessStoppedByUser", HELPER, "table")
        and present(stop.new, "AIMessageSuccessStoppedByUser.new", HELPER)) then
        return
    end
    engine.system = ai
    engine.stopMessage = function() return stop.new() end
    if not (present(ai.getAILimitedReached, "g_currentMission.aiSystem.getAILimitedReached", HELPER)
        and present(types, "g_currentMission.aiJobTypeManager", HELPER, "table")
        and present(types.getJobTypeIndexByName,
            "g_currentMission.aiJobTypeManager.getJobTypeIndexByName", HELPER)
        and present(types.createJob, "g_currentMission.aiJobTypeManager.createJob", HELPER)
        and present(player, "g_localPlayer", HELPER, "table")
        and present(player.farmId, "g_localPlayer.farmId", HELPER, "number")) then
        return
    end
    engine.limitReached = function() return ai:getAILimitedReached() end
    engine.types, engine.mission = types, mission
    engine.farmId = function() return player.farmId end
end

--- Refresh server and cargo bindings even when the native AI interface is incomplete.
local function fillHelper(engine)
    engine.isServer, engine.limitReached, engine.types, engine.mission = nil, nil, nil, nil
    engine.farmId, engine.station, engine.fillType = nil, nil, nil
    engine.system, engine.stopMessage, engine.canDeliver = nil, nil, nil
    local mission = g_currentMission
    if not present(mission, "g_currentMission", HELPER, "table") then return end
    fillNative(engine, mission)
    if not (present(mission.getIsServer, "g_currentMission.getIsServer", HELPER)
        and present(GameCargo, "BullShiftGameCargo", HELPER, "table")
        and present(mission.storageSystem, "g_currentMission.storageSystem", HELPER, "table")
        and present(g_fillTypeManager, "g_fillTypeManager", HELPER, "table")
        and present(g_fillTypeManager.getFillTypeIndexByName,
            "g_fillTypeManager.getFillTypeIndexByName", HELPER)
        and present(FillType and FillType.UNKNOWN, "FillType.UNKNOWN", HELPER, "number")) then
        return
    end
    local game = { storageSystem = mission.storageSystem, fillTypeManager = g_fillTypeManager,
        unknownFillType = FillType.UNKNOWN }
    local ok, isServer = pcall(mission.getIsServer, mission)
    engine.isServer = ok and isServer or nil
    engine.station = function(kind, id) return (GameCargo.find(game, kind, id)) end
    engine.canDeliver = GameCargo.canDeliver
    engine.fillType = function(name) return (GameCargo.fillType(game, name)) end
end

--- Register the game's helper and reopen saved claims from any helper.
setupAuto = function(state, board)
    if not AutoShell or not HelperDriver then
        log("BullShift: AutoShell or HelperDriver is not loaded, the hired helper is off")
        return
    end
    local helper = { now = function() return state.now end, log = log }
    local auto, why = AutoShell.new(board, { HelperDriver.new(helper) }, { log = log })
    if not auto then
        log("BullShift: the hired helper is off: " .. tostring(why))
        return
    end
    state.auto, state.helper = auto, helper
end

local function toggleHelper(state)
    if not state or not state.view or not state.auto then
        return
    end
    fillHelper(state.helper)
    AutoShell.toggle(state.auto, state.drive, state.view.claimant, playerVehicle())
end

--- Input actions in registration order; view actions return a result, or nil and a reason.
local ACTIONS = {
    { "BULLSHIFT_BOARD_TOGGLE", BoardView.toggle },
    { "BULLSHIFT_BOARD_UP", function(view) return BoardView.move(view, -1) end },
    { "BULLSHIFT_BOARD_DOWN", function(view) return BoardView.move(view, 1) end },
    { "BULLSHIFT_BOARD_ACT", stepJob },
    { "BULLSHIFT_BOARD_RELEASE", releaseJob },
    { "BULLSHIFT_BOARD_ADD", addFromBoard },
    { "BULLSHIFT_BOARD_CLEAR", BoardView.clear },
    { "BULLSHIFT_HELPER" },
}

--- Open game menus block toggle and helper. Clients get a host-only notice for the helper.
-- Other board actions wait for an open board. Toggle keeps the pending host notice until a board arrives.
local function onAction(name, run)
    if name == "BULLSHIFT_HELPER" then
        if guiBlocksToggle() then
            return
        end
        if Mod.state and Mod.state.client then
            Mod.state.notice = "bullshift_notice_host_only"
        else
            toggleHelper(Mod.state)
        end
        return
    end
    if name == "BULLSHIFT_BOARD_TOGGLE" and guiBlocksToggle() then
        return
    end
    local view = Mod.state ~= nil and Mod.state.view or nil
    local notice = Mod.state ~= nil and Mod.state.notice or nil
    if name == "BULLSHIFT_BOARD_TOGGLE" and Mod.state ~= nil then
        if view == nil and (notice == NOT_LOADED or Mod.state.unreadNotice) then
            Mod.state.unreadNotice = true
            Mod.state.notice = notice == nil and NOT_LOADED or nil
        elseif notice ~= WAITING and notice ~= NO_ANSWER then
            Mod.state.notice = nil
        end
    end
    if view == nil or (name ~= "BULLSHIFT_BOARD_TOGGLE" and not view.open) then
        return
    end
    if name == "BULLSHIFT_BOARD_TOGGLE" and Mod.state.dialog ~= nil then
        openDialog(Mod.state, notice)
        return
    end
    local result, reason = run(view)
    if result ~= nil then
        reason = nil
    end
    BoardView.say(view, reason)
end

--- The Mod.reported mark of an action that registered or whose refusal was printed since the map load.
local function keyMark(name)
    return "key " .. name
end

--- Print the line for a key the game refused to register, once per action and map load. An action that registered
-- since the map load stays silent: the game registers again and again and answers false while the earlier event
-- is still there.
local function refused(name)
    local seen = keyMark(name)
    if not Mod.reported[seen] then
        Mod.reported[seen] = true
        log("BullShift: the key for " .. name .. " was not registered; another action may use its key")
    end
end

--- Replace only the named context. Without a name, retain the last two sets for on-foot and vehicle input.
local function rememberHidden(component, context, hidden)
    Mod.state.hiddenKeys = Mod.state.hiddenKeys or setmetatable({}, { __mode = "k" })
    local contexts = Mod.state.hiddenKeys[component] or {}
    Mod.state.hiddenKeys[component] = contexts
    if type(context) == "string" and context ~= "" then
        contexts[context] = hidden
    else
        contexts[1], contexts[2] = hidden, contexts[1]
    end
end

local function prioritize(binding, eventId)
    local what = "key help priority"
    if present(binding.setActionEventTextPriority, "g_inputBinding.setActionEventTextPriority", what)
        and present(GS_PRIO_VERY_HIGH, "GS_PRIO_VERY_HIGH", what, "number") then
        binding:setActionEventTextPriority(eventId, GS_PRIO_VERY_HIGH)
    end
end

--- Register the board's input actions in whatever context the game has open; opening or closing one here would
-- move the game's later registrations. `component` is the target, so the game's removal of the component's events
-- takes these too. When the menu dialog is in use, only `BULLSHIFT_BOARD_TOGGLE` and `BULLSHIFT_HELPER` stay visible in the
-- game's key help; with no board view loaded, only `BULLSHIFT_BOARD_TOGGLE` does. Text-board fallback with a loaded view
-- leaves all eight actions visible.
local function registerActions(component, context)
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
    local helperUsable = Mod.state ~= nil and Mod.state.view ~= nil
    local canHide = hideOthers and present(
        binding.setActionEventTextVisibility, "g_inputBinding.setActionEventTextVisibility", "hiding key help"
    )
    local hidden = {}
    if Mod.state ~= nil and Mod.state.dialog ~= nil then
        rememberHidden(component, context, hidden)
    end
    for _, action in ipairs(ACTIONS) do -- bound: eight actions
        local name, run = action[1], action[2]
        local callback = function() guarded(name, onAction, name, run) end
        guarded("registering " .. name, function()
            local registered, eventId =
                binding:registerActionEvent(name, component, callback, false, true, false, true)
            -- Documented as false on a binding collision; any other value says nothing.
            if registered == true then
                Mod.reported[keyMark(name)] = true
            end
            if registered == false then
                refused(name)
                return
            end
            if eventId == nil then return end
            if name == "BULLSHIFT_BOARD_TOGGLE" or name == "BULLSHIFT_HELPER" then
                guarded("setting key help priority", prioritize, binding, eventId)
            end
            if canHide then
                local visible = name == "BULLSHIFT_BOARD_TOGGLE" or (helperUsable and name == "BULLSHIFT_HELPER")
                binding:setActionEventTextVisibility(eventId, visible)
                if not visible then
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

--- Follow the helper's vehicle while a helper trip is active or stopping, otherwise the player's vehicle.
local function guidedVehicle()
    local auto = Mod.state and Mod.state.auto
    return (auto and AutoShell.vehicle(auto)) or playerVehicle()
end

local function hasRoadSplines(ai)
    return type(ai) == "table" and type(ai.getRoadSplines) == "function"
end

--- Require the game's road spline interface for every vehicle before attempting road import.
local function guidanceAvailable()
    local player, mission = g_localPlayer, g_currentMission
    local ai = mission and mission.aiSystem
    local what = "guidance"
    return present(DriveShell, "BullShiftDriveShell", what, "table")
        and present(player, "g_localPlayer", what, "table")
        and present(player.getCurrentVehicle, "g_localPlayer.getCurrentVehicle", what)
        and present(player.getIsInVehicle, "g_localPlayer.getIsInVehicle", what)
        and present(player.getPosition, "g_localPlayer.getPosition", what)
        and present(getWorldTranslation, "getWorldTranslation", what)
        and present(localDirectionToWorld, "localDirectionToWorld", what)
        and present(ai, "g_currentMission.aiSystem", what, "table")
        and present(ai.getRoadSplines, "g_currentMission.aiSystem.getRoadSplines", what)
        and present(getSplineLength, "getSplineLength", what)
        and present(getSplinePosition, "getSplinePosition", what)
        and present(getIsSplineClosed, "getIsSplineClosed", what)
        and present(getUserAttribute, "getUserAttribute", what)
        and present(mission.storageSystem, "g_currentMission.storageSystem", what, "table")
        and present(g_fillTypeManager, "g_fillTypeManager", what, "table")
        and present(FillType and FillType.UNKNOWN, "FillType.UNKNOWN", what, "number")
end

local function playerPlace()
    local vehicle = guidedVehicle()
    if vehicle then
        local x, _, z = getWorldTranslation(vehicle.rootNode)
        local dx, _, dz = localDirectionToWorld(vehicle.rootNode, 0, 0, 1)
        return { x = x, z = z, dirX = dx, dirZ = dz }
    end
    local x, _, z = g_localPlayer:getPosition()
    return { x = x, z = z }
end

--- Engine adapter for DriveShell: cargo and position follow the helper's vehicle first, else the player's.
local ENGINE = {
    log = log, vehicle = guidedVehicle, place = playerPlace,
    cargo = function()
        local groundDischarge = Dischargeable and Dischargeable.DISCHARGE_STATE_GROUND
        if groundDischarge == nil then
            missing("Dischargeable.DISCHARGE_STATE_GROUND", "ground discharge detection")
        end
        return { storageSystem = g_currentMission.storageSystem, fillTypeManager = g_fillTypeManager,
            unknownFillType = FillType.UNKNOWN, groundDischarge = groundDischarge }
    end,
    splines = function()
        assert(hasRoadSplines(g_currentMission.aiSystem), "native road splines unavailable")
        local adapter = { getSplineLength = getSplineLength, getSplinePosition = getSplinePosition,
            getIsSplineClosed = getIsSplineClosed, getUserAttribute = getUserAttribute }
        return adapter, g_currentMission.aiSystem:getRoadSplines(), { width = 6, height = 10, step = 5 }
    end,
}

--- Release both resources even if the mission refuses to remove the hotspot.
local function removeMarker(state)
    local marker = state.marker
    state.target = nil
    if not marker then
        return
    end
    state.marker, state.markerPlaceable = nil, nil
    local mission = state.markerMission
    if mission then
        state.markerMission = nil
        if not guarded(MARKER, function() mission:removeMapHotspot(marker) end) then
            state.markerOff = true
        end
    end
    if not guarded(MARKER, function() marker:delete() end) then
        state.markerOff = true
    end
end

local function newMarker(state, placeable)
    if not (present(PlaceableHotspot and PlaceableHotspot.new, "PlaceableHotspot.new", MARKER)
        and present(g_currentMission.addMapHotspot, "g_currentMission.addMapHotspot", MARKER)
        and present(g_currentMission.removeMapHotspot, "g_currentMission.removeMapHotspot", MARKER)) then
        return false
    end
    local marker = assert(PlaceableHotspot.new(), "PlaceableHotspot.new returned nil")
    if not present(marker.delete, "PlaceableHotspot.delete", MARKER) then
        return false
    end
    state.marker = marker
    local types = PlaceableHotspot.TYPE
    local iconType = type(types) == "table" and types.EXCLAMATION_MARK or nil
    if not (present(marker.setWorldPosition, "PlaceableHotspot.setWorldPosition", MARKER)
        and present(marker.setName, "PlaceableHotspot.setName", MARKER)
        and present(marker.setPlaceable, "PlaceableHotspot.setPlaceable", MARKER)
        and present(marker.setPlaceableType, "PlaceableHotspot.setPlaceableType", MARKER)
        and present(iconType, "PlaceableHotspot.TYPE.EXCLAMATION_MARK", MARKER, "number")) then
        return false
    end
    -- Type alone supplies only the minimap icon. The full map needs the owner first.
    marker:setPlaceable(placeable)
    marker:setPlaceableType(iconType)
    if marker.icon == nil then
        missing("PlaceableHotspot.icon", MARKER)
        return false
    end
    state.markerPlaceable = placeable
    return true
end

local function createMarker(state, target)
    -- DriveShell selects trip.place when it builds this target.
    local trip = state.drive.trip
    local kind = trip.place == trip.places.source and "loading" or "unloading"
    local station = GameCargo.find(ENGINE.cargo(), kind, trip.place.id)
    local placeable = station and station.owningPlaceable
    if state.marker and state.markerPlaceable ~= placeable then
        removeMarker(state)
        if state.markerOff then return end
    end
    -- Remember a miss for this target only. A different target gets its own lookup.
    state.target = target
    if not placeable then return end
    if not state.marker and not newMarker(state, placeable) then
        state.markerOff = true
        removeMarker(state)
        return
    end
    state.marker:setWorldPosition(target.x, target.z)
    state.marker:setName(target.name)
    if not state.markerMission then
        state.markerMission = g_currentMission
        g_currentMission:addMapHotspot(state.marker)
    end
end

--- Wait five seconds after each hello, including the last. Count down in the game's milliseconds.
local function updateClient(state, dt)
    if not state.helloInMs then return end
    state.helloInMs = state.helloInMs - dt
    if state.helloInMs > 0 then return end
    if state.hellos >= MAX_HELLOS then
        state.helloInMs, state.notice = nil, NO_ANSWER
        log("BullShift: the host sent no job board")
        refreshDialog(state)
        return
    end
    state.hellos, state.helloInMs = state.hellos + 1, HELLO_INTERVAL_MS
    local _, reason = BoardEvents.hello(Mod.link)
    if reason then networkLog(reason) end
end

--- Retry client hello or tick the server even without guidance. Hosts and offline players
-- tick AutoShell or DriveShell, poll the helper without guidance and update markers.
local function update(dt)
    local state = Mod.state
    if not state or not state.view then
        return
    end
    if state.client then
        if Mod.link then guarded(NETWORK, updateClient, state, dt) end
        return
    end
    local seconds = dt / 1000
    if state.server then
        local ok, _, reason = guarded(NETWORK, BoardEvents.tick, Mod.link, seconds)
        if ok and reason then networkLog(reason) end
    end
    state.now = state.now + seconds
    if not guidanceAvailable() then
        if state.drive then
            flushTrip(state)
            DriveShell.clear(state.drive)
            removeMarker(state)
        end
        if state.auto then
            AutoShell.tick(state.auto, nil, state.view.claimant, seconds)
        end
        return
    end
    state.drive = state.drive or DriveShell.new(ENGINE, { ledger = state.ledger })
    if state.auto then
        AutoShell.tick(state.auto, state.drive, state.view.claimant, seconds)
    else
        DriveShell.tick(state.drive, state.view.board, state.view.claimant, seconds)
    end
    local target = DriveShell.target(state.drive)
    if not target then
        removeMarker(state)
    elseif not state.markerOff and target ~= state.target and not guarded(MARKER, createMarker, state, target) then
        state.markerOff = true
        removeMarker(state)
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

--- Render `rows` at the left side, each first as its black shadow, then in its own colour.
local function renderRows(rows)
    setTextAlignment(RenderText.ALIGN_LEFT)
    for _, row in ipairs(rows) do -- bound: notice plus board lines or guidance, haul and helper lines
        setTextBold(row.selected)
        setTextColor(0, 0, 0, SHADOW_ALPHA)
        renderText(TEXT_X + SHADOW, row.y - SHADOW, TEXT_SIZE, row.text)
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
    if pending ~= WAITING and pending ~= NO_ANSWER then state.notice = nil end
    openDialog(state, pending, state.view.message)
end

--- Draw the notice, closed-board guidance and helper status or the open fallback board, and open a pending dialog.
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
        if not state.view.open then
            local lines = state.drive and DriveShell.lines(state.drive, translate) or {}
            for i, line in ipairs(lines) do -- bound: three guidance lines and one haul notice
                rows[#rows + 1] = { y = TEXT_Y - (i - 1) * TEXT_STEP, selected = false, text = line }
            end
            local helper, message
            if state.auto then helper, message = AutoShell.line(state.auto) end
            if helper then
                local text = BoardView.text(helper, translate)
                if message then text = text .. " - " .. message end
                rows[#rows + 1] = { y = TEXT_Y - #lines * TEXT_STEP, selected = false, text = text }
            end
        end
        if state.dialog == nil then
            boardRows(state, rows)
        end
    end
    if #rows > 0 then
        render(rows)
    end
end

--- Determine the role at map load. Even if registration failed, a joined player must not touch disk.
-- Key registrations and refusals count from here.
-- A raising load is flagged, and files identified before a refused or failed read are kept where possible.
function Mod.loadMap()
    for _, action in ipairs(ACTIONS) do -- bound: eight actions, each loses its key mark
        Mod.reported[keyMark(action[1])] = nil
    end
    local role
    if Mod.link then
        local ok, result = guarded(NETWORK, BoardEvents.role, Mod.link)
        if ok then role = result end
    end
    if not role and type(g_server) ~= "table" and type(g_client) == "table" then role = "client" end
    if not guarded("loading the job board", load, role == "client") then
        Mod.state.notice = NOT_LOADED
    end
    Mod.state.server = role == "server"
    if Mod.state.carry ~= nil and #Mod.state.carry > 0 then
        guarded("keeping unread board files", keepUnread, Mod.state)
    end
end

--- Mod event: advance the board network and local guidance by the elapsed milliseconds.
function Mod.update(_, dt)
    guarded(UPDATING, update, dt)
end

--- Mod event: one frame is drawn.
function Mod.draw()
    guarded(DRAWING, draw)
end

--- Drop this map's view, marker, dialog, peers, timers and mirror. Keep registered event classes.
function Mod.deleteMap()
    local state = Mod.state
    if state then
        guarded(MARKER, removeMarker, state)
    end
    Mod.state = nil
    if Mod.link then guarded(NETWORK, BoardEvents.reset, Mod.link) end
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
local function onRegisterActions(component, context)
    guarded("registering the key controls", registerActions, component, context)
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
    guarded(NETWORK, installNetwork)
    if not present(addModEventListener, "addModEventListener", "the job board") then
        return
    end
    addModEventListener(Mod)
    appendHooks()
end

guarded("installing the hooks", install)

BullShiftMod = Mod
return Mod

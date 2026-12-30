# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the mod shell spec and its planted defects on the installed Lua 5.1 runtimes."""

from __future__ import annotations

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "fae"
LIFECYCLE = SOURCE / "JobLifecycle.lua"
BOARD = SOURCE / "JobBoard.lua"
RECEIPTS = SOURCE / "Receipts.lua"
SAVE = SOURCE / "BoardSave.lua"
SHARED = SOURCE / "SharedBoard.lua"
EVENTS = SOURCE / "BoardEvents.lua"
VIEW = SOURCE / "BoardView.lua"
DIALOG = SOURCE / "BoardDialog.lua"
MOD = SOURCE / "FaeMod.lua"

# Each mutant plants one defect in FaeMod.lua the spec must catch: (name, original text, replacement).
MOD_MUTANTS = (
    ("native offered first", "drivers[#drivers + 1] = HelperDriver.new(helper)",
     "table.insert(drivers, 1, HelperDriver.new(helper))"),
    ("native AI required for both", "    fillNative(engine, mission)\n",
     "    fillNative(engine, mission)\n    if not engine.system then return end\n"),
    ("log unsupported vehicle", 'if name == "autodrive" and vehicle.spec_autodrive == nil then', "if false then"),
    ("client reads the file", "if client then return ready(emptySnapshot(),",
     "if client then fileExists(FILE_NAME) return ready(emptySnapshot(),"),
    ("client saves", "if state == nil or state.client then",
     "if state and state.client then state.canSave = true end\n    if state == nil then"),
    ("client save changes notice", "if state == nil or state.client then", "if state == nil then"),
    ("missing link permits files", "if not role and type(g_server)", "if false and type(g_server)"),
    ("tick reason flood", "if Mod.reported[line] then return end", ""),
    ("retry drifts on split frames", "state.helloInMs - dt", "state.helloInMs - dt * 0.99999"),
    ("reopen skipped", 'assert(SharedBoard.reopen(view.shared, "player:"))', ""),
    ("reopen takes host claim", 'SharedBoard.reopen(view.shared, "player:")',
     'SharedBoard.reopen(view.shared, "player")'),
    ("hello never repeated", "state.hellos + 1, HELLO_INTERVAL_MS", "state.hellos + 1, math.huge"),
    ("hello without limit", "state.hellos >= MAX_HELLOS", "false"),
    ("link retained across maps", "if Mod.link then guarded(NETWORK, BoardEvents.reset, Mod.link) end", ""),
    ("tick skipped without guidance", "if state.server then", "if state.server and guidanceAvailable() then"),
    ("network error stops guidance", "guarded(NETWORK, BoardEvents.tick, Mod.link, seconds)",
     "true, BoardEvents.tick(Mod.link, seconds)"),
    ("first hello has no baseline", "if view and Mod.link.count == 0 then", "if false then"),
    ("client applies locally", "view.send = sendRequest", "view.send = nil"),
    ("refusal ignored", "assert(BoardView.say(state.view, key))", ""),
    ("rows stale on arrival", "    refreshDialog(state)\nend\n\nlocal function refusedRequest",
     "end\n\nlocal function refusedRequest"),
    ("flush not called", '        guarded("flushing the current transfer", DriveShell.flush, state.drive, '
     'state.view.board)\n', ""),
    ("flush unguarded", 'guarded("flushing the current transfer", DriveShell.flush, state.drive, state.view.board)',
     "DriveShell.flush(state.drive, state.view.board)"),
    ("fresh ledger after reload", "DriveShell.new(ENGINE, { ledger = state.ledger })", "DriveShell.new(ENGINE)"),
    ("hand back unflushed", "    flushTrip(Mod.state)\n    return BoardView.release(view)",
     "    return BoardView.release(view)"),
    ("step unflushed", "    flushTrip(Mod.state)\n    if BoardView.nextStep", "    if BoardView.nextStep"),
    ("step taken twice",
     "    if BoardView.nextStep(view) ~= before then\n        return true\n    end\n", ""),
    ("guidance loss drops the transfer", "            flushTrip(state)\n            DriveShell.clear(state.drive)",
     "            DriveShell.clear(state.drive)"),
    ("ledger not put back", "writeAndCheck(copied.older, previous)",
     "writeAndCheck({ board = copied.older.board, ledger = copied.current.ledger }, previous)"),
    ("previous receipts discarded", "ready(snapshot, true, false, stored)\n    Mod.state.notice",
     'ready({ board = snapshot.board, ledger = assert(Receipts.new("fae")) }, true, false, stored)\n'
     '    Mod.state.notice'),
    ("ground state dropped", "groundDischarge = groundDischarge }", "groundDischarge = nil }"),
    ("missing ground silent", 'missing("Dischargeable.DISCHARGE_STATE_GROUND", "ground discharge detection")', ""),
    ("marker left on deleteMap", "        guarded(MARKER, removeMarker, state)\n", ""),
    ("milliseconds taken as seconds", "dt / 1000", "dt"),
    ("marker never moved", "target ~= state.target", "state.target == nil"),
    ("guidance over board", "        if not state.view.open then\n            local lines",
     "        if true then\n            local lines"),
    ("update flood", " or what == UPDATING", ""),
    ("missing spline name ignored", '        and present(getSplineLength, "getSplineLength", what)\n', ""),
    ("marker failure retried", "not state.markerOff and target ~= state.target", "target ~= state.target"),
    ("missing marker delete ignored", 'if not present(marker.delete, "PlaceableHotspot.delete", MARKER) then',
     "if false then"),
    ("document not released", "    delete(id)\n", ""),
    ("refused load starts empty", 'back it up before you repair or remove it")\n        return\n',
     'back it up before you repair or remove it")\n        ready(emptySnapshot(), true, false)\n        return\n'),
    ("refused load gives no hint",
     '"a career save carries the file over unchanged; back it up before you repair or remove it"', '""'),
    ("key flags changed", "callback, false, true, false, true)", "callback, false, true, true, true)"),
    ("refused key unreported", "if registered == false then", "if false then"),
    ("unknown result reported as refusal", "if registered == false then", "if registered ~= true then"),
    ("refused key reported every time", "        Mod.reported[seen] = true\n", ""),
    ("registered key not remembered", "                Mod.reported[keyMark(name)] = true\n", ""),
    ("key marks kept across maps", "        Mod.reported[keyMark(action[1])] = nil\n", ""),
    ("hotspot left untyped", "    marker:setPlaceableType(unloading)\n", ""),
    ("owner set after type", "    marker:setPlaceable(placeable)\n    marker:setPlaceableType(unloading)",
     "    marker:setPlaceableType(unloading)\n    marker:setPlaceable(placeable)"),
    ("missing owner setter ignored",
     '        and present(marker.setPlaceable, "PlaceableHotspot.setPlaceable", MARKER)\n', ""),
    ("missing owner disables all markers", "if not placeable then return end",
     "if not placeable then state.markerOff = true return end"),
    ("missing map icon ignored", "if marker.icon == nil then", "if false then"),
    ("marker kept across owners", "if state.marker and state.markerPlaceable ~= placeable then", "if false then"),
    ("marker added twice", "        g_currentMission:addMapHotspot(state.marker)\n",
     "        g_currentMission:addMapHotspot(state.marker)\n        g_currentMission:addMapHotspot(state.marker)\n"),
    ("marker deletes owner", "    state.marker, state.markerPlaceable = nil, nil",
     "    state.markerPlaceable:delete()\n    state.marker, state.markerPlaceable = nil, nil"),
    ("text over the key help", "0.2, 0.928, 0.022, 0.016", "0.02, 0.928, 0.022, 0.016"),
    ("no shadow", "        renderText(TEXT_X + SHADOW, row.y - SHADOW, TEXT_SIZE, row.text)\n", ""),
    ("own context opened", "    for _, action in ipairs(ACTIONS) do -- bound: eight actions\n",
     "    binding:beginActionEventsModification(nil)\n"
     "    for _, action in ipairs(ACTIONS) do -- bound: eight actions\n"),
    ("registration context closed", '    for _, action in ipairs(ACTIONS) do -- bound: eight actions\n',
     '    binding:endActionEventsModification()\n'
     '    for _, action in ipairs(ACTIONS) do -- bound: eight actions\n'),
    ("events outlive the game's removal", "registerActionEvent(name, component,", "registerActionEvent(name, Mod,"),
    ("absent input binding raises", "    if binding == nil then\n", "    if false then\n"),
    ("absent registration call unguarded",
     'if not present(binding.registerActionEvent, "g_inputBinding.registerActionEvent", what) then', "if false then"),
    ("unread board overwritten", "if held then", "if false then"),
    ("second file not guarded", " or fileExists(previous) and previous or nil", " or nil"),
    ("mark ignored", "if state.marked[path] or not fileExists(path) then", "if not fileExists(path) then"),
    ("mark never cleared", "state.marked[path] = not written or nil",
     "state.marked[path] = state.marked[path] or not written or nil"),
    ("failed write unmarked", "state.marked[path] = not written or nil",
     'state.marked[path] = not written and reason ~= "the XML document could not be saved" or nil'),
    ("mark kept without a file", "        state.marked[path] = there and state.marked[path] or nil\n", ""),
    ("raising probe stops the save", "local ran, there = pcall(fileExists, path)",
     "local ran, there = true, fileExists(path)"),
    ("raising probe ends the mark", "    if ran then\n        state.wrote[path] = there\n",
     "    if not ran then\n        state.marked[path] = nil\n    end\n"
     "    if ran then\n        state.wrote[path] = there\n"),
    ("passed write marked until the probe answers", "state.marked[path] = not written or nil",
     "state.marked[path] = true"),
    ("control characters printed", 'string.gsub(line, "%c",', 'string.gsub(line, "$^",'),
    ("raising write unmarked", "local function writeAndCheck(snapshot, path)\n",
     "local function writeAndCheck(snapshot, path)\n    local function pcall(fn) return true, fn() end\n"),
    ("written file not checked", "written, reason, stored = checkWritten(snapshot, path)", "written = true"),
    ("absent written file not named", "if not fileExists(path) then\n        return nil,",
     "if false then\n        return nil,"),
    ("unreadable written file accepted", 'return nil, "the written file cannot be read: " .. tostring(reason)',
     "return true"),
    ("own bad file blocks the retry", "        state.wrote[path] = there\n", ""),
    ("ownership taken without a file", "state.wrote[path] = there", "state.wrote[path] = true"),
    ("earlier board not kept", "local kept, why, copied = keepPrevious(state, path, previous)",
     "local kept, why, copied = true, nil, nil"),
    ("failed second file ignored", "    if not kept then\n", "    if false then\n"),
    ("second file not checked", "local kept, why = writeAndCheck(earlier, previous)",
     "local kept, why = writeBoard(earlier, previous)"),
    ("raising second file read stops the save", "local function olderBoard(previous)\n",
     "local function olderBoard(previous)\n    local function pcall(fn) return true, fn() end\n"),
    ("no put-back after a failed copy", "        putBack(copied, path, previous)\n", ""),
    ("no put-back after an unchanged board file", "            recover(state, copied, path, previous)\n", ""),
    ("put-back without the match check", "if not holds(copied.current, path) then", "if false then"),
    ("mark not cleared after the put-back", "    state.marked[path] = nil\n", ""),
    ("failed put-back unsaid",
     '        log("FAE: the older board was not put back into " .. previous .. ": " .. tostring(why))\n', ""),
    ("no second write after a failed put-back", "        repairPrevious(copied.current, previous)\n", ""),
    ("second write over a readable second file",
     "if failed and not holds(copied.current, previous) and not holds(copied.older, previous) then",
     "if failed then"),
    ("written file not compared",
     "local same, mismatch = BoardSave.matches(snapshot.board, stored.board, snapshot.ledger, stored.ledger)",
     "local same, mismatch = true, nil"),
    ("stored ledger not compared", "snapshot.ledger, stored.ledger)", "snapshot.ledger, snapshot.ledger)"),
    ("second file never loaded", "local snapshot, why = readBoard(previous)", "local snapshot, why = nil, nil"),
    ("unreadable second file unsaid",
     '            log("FAE: " .. previous .. " was not read: " .. tostring(why))\n', ""),
    ("unreadable second file gives way to an empty board",
     "            path, reason, found = previous, why, true\n", ""),
    ("missing board file skips the second file", "if snapshot == nil and not otherFormat",
     "if found and snapshot == nil and not otherFormat"),
    ("other format gives way", "snapshot == nil and not otherFormat", "snapshot == nil"),
    ("second file unsaid", "    Mod.state.notice = Mod.state.notice or FROM_PREVIOUS\n", ""),
    ("second file hides save off", "Mod.state.notice or FROM_PREVIOUS", "FROM_PREVIOUS"),
    ("save after a refused load unsaid", "        state.notice = NOT_LOADED\n        return\n",
     "        return\n"),
    ("any written file opens every path", "or state.wrote[path] then", "or next(state.wrote) then"),
    ("hooks installed twice", "    if Mod.installed then\n        return\n    end\n", ""),
    ("keys act on a closed board", 'if view == nil or (name ~= "FAE_BOARD_TOGGLE" and not view.open) then',
     "if view == nil then"),
    ("refusal not shown", "    BoardView.say(view, reason)\nend", "end"),
    ("state kept after deleteMap", "    Mod.state = nil\n", ""),
    ("failed save ignored", "if not saveXMLFile(id) then", "saveXMLFile(id)\n        if false then"),
    ("missing name printed each time", "        Mod.reported[name] = true\n", ""),
    ("cancel ignored", "    if not clickOk then\n", "    if false then\n"),
    ("closed board drawn", "    if not state.view.open then\n        return\n    end\n", ""),
    ("draw errors reach the game", "    guarded(DRAWING, draw)\n", "    draw()\n"),
    ("new savegame reported as missing name", "if info ~= nil and info.savegameDirectory == nil then",
     "if false then"),
    ("closed board hides the notice", "if state.notice ~= nil then",
     "if state.notice ~= nil and state.view ~= nil and state.view.open then"),
    ("notice over the title", "y = TEXT_Y + TEXT_STEP,", "y = TEXT_Y,"),
    ("save without directory unsaid", '"saving the board")\n        state.notice = NOT_SAVED\n',
     '"saving the board")\n'),
    ("unread file unsaid", 'was not read")\n        state.notice = NOT_SAVED\n', 'was not read")\n'),
    ("refused write unsaid", "tostring(reason))\n        state.notice = NOT_SAVED\n", "tostring(reason))\n"),
    ("raising save unsaid", "        Mod.state.notice = NOT_SAVED\n", ""),
    ("good save keeps the notice", "    state.notice = nil\nend", "end"),
    ("toggle keeps the notice", "            Mod.state.notice = nil\n", ""),
    ("toggle without a board keeps the notice", 'if name == "FAE_BOARD_TOGGLE" and Mod.state ~= nil then',
     'if name == "FAE_BOARD_TOGGLE" and Mod.state ~= nil and Mod.state.view ~= nil then'),
    ("unsavable session unsaid", "if not canSave or not Mod.saveHooked then", "if not Mod.saveHooked then"),
    ("missing save hook unsaid", "if not canSave or not Mod.saveHooked then", "if not canSave then"),
    ("unsavable save says not saved", "        state.notice = SAVE_OFF\n        return\n",
     "        state.notice = NOT_SAVED\n        return\n"),
    ("refused read unsaid", '        Mod.state.notice = NOT_LOADED\n        log(', "        log("),
    ("raising load unsaid", "        Mod.state.notice = NOT_LOADED\n    end\n", "    end\n"),
    ("raising draw keeps the style", "local drawn, problem = pcall(renderRows, rows)",
     "local drawn, problem = true, renderRows(rows)"),
    ("reset error hides the first", "    if not drawn then\n        error(problem, 0)\n    end\n    if not plain",
     "    if not plain"),
    ("missing savegame name unsaid", "            Mod.state.notice = NOT_LOADED\n        end\n", "        end\n"),
    ("new savegame noticed as unread", "if nameMissing and Mod.state.notice == nil then",
     "if Mod.state.notice == nil then"),
    ("missing name hides save off", "if nameMissing and Mod.state.notice == nil then", "if nameMissing then"),
    ("fallback log line removed",
     '    log("FAE: menu board unavailable (" .. tostring(part) .. "), the text board is used")\n', ""),
    ("reopen removed", "        state.reopen = true\n", ""),
    ("view.open left true after close", "                view.open = false\n", ""),
    ("wrong index passed to select", "local selected, problem = BoardView.select(view, index)",
     "local selected, problem = BoardView.select(view, 1)"),
    ("visible menu ignored on toggle", 'if name == "FAE_BOARD_TOGGLE" and guiBlocksToggle() then', "if false then"),
    ("deleteMap leaves dialog open", '        guarded("closing the menu board", closeDialog, state)\n', ""),
    ("pending notice omitted from dialog", "openDialog(Mod.state, notice)", "openDialog(Mod.state, nil)"),
    ("dialog title keeps plural", 'word or BoardView.text("fae_jobs", translate)',
     'BoardView.text("fae_jobs", translate)'),
    ("visibility swapped",
     'eventId, name == "FAE_BOARD_TOGGLE" or (helperUsable and name == "FAE_HELPER")',
     'eventId, name ~= "FAE_BOARD_TOGGLE" and name ~= "FAE_HELPER"'),
    ("helper key shown without a board", "helperUsable = Mod.state ~= nil and Mod.state.view ~= nil",
     "helperUsable = true"),
    ("refused key still sets visibility", "elseif canHide and eventId ~= nil then",
     "end\n            if canHide and eventId ~= nil then"),
    ("text board hides key help",
     "local hideOthers = Mod.state == nil or Mod.state.view == nil or Mod.state.dialog ~= nil",
     "local hideOthers = true"),
    ("nil state shows all keys", "local hideOthers = Mod.state == nil or ", "local hideOthers = "),
    ("unread board shows all keys", "or Mod.state.view == nil or", "or"),
    ("menu board shows all keys", "or Mod.state.view == nil or Mod.state.dialog ~= nil",
     "or Mod.state.view == nil"),
    ("notice dropped on first press", "            Mod.state.unreadNotice = true\n", ""),
    ("restore skipped", "if not AutoShell or not HelperDriver then",
     "if not guidanceAvailable() or not AutoShell or not HelperDriver then"),
    ("polling skipped without guidance",
     "        if state.auto then\n            AutoShell.tick(state.auto, nil, state.view.claimant, seconds)\n"
     "        end\n", ""),
    ("player's vehicle used during a trip", "return (auto and AutoShell.vehicle(auto)) or playerVehicle()",
     "return playerVehicle()"),
    ("helper's vehicle offered at toggle",
     "AutoShell.toggle(state.auto, state.drive, state.view.claimant, playerVehicle())",
     "AutoShell.toggle(state.auto, state.drive, state.view.claimant, AutoShell.vehicle(state.auto))"),
    ("menu check removed",
     '    if name == "FAE_HELPER" then\n        if guiBlocksToggle() then\n            return\n        end\n',
     '    if name == "FAE_HELPER" then\n'),
    ("direct DriveShell.tick kept besides AutoShell.tick",
     "    if state.auto then\n"
     "        AutoShell.tick(state.auto, state.drive, state.view.claimant, seconds)\n"
     "    else\n"
     "        DriveShell.tick(state.drive, state.view.board, state.view.claimant, seconds)\n"
     "    end",
     "    if state.auto then\n"
     "        AutoShell.tick(state.auto, state.drive, state.view.claimant, seconds)\n"
     "    end\n"
     "    DriveShell.tick(state.drive, state.view.board, state.view.claimant, seconds)"),
    ("live fields filled only at load",
     "    state.auto, state.helper = auto, helper\n"
     "end\n\n"
     "local function toggleHelper(state)\n"
     "    if not state or not state.view or not state.auto then\n"
     "        return\n"
     "    end\n"
     "    fillHelper(state.helper)",
     "    fillHelper(helper)\n"
     "    state.auto, state.helper = auto, helper\n"
     "end\n\n"
     "local function toggleHelper(state)\n"
     "    if not state or not state.view or not state.auto then\n"
     "        return\n"
     "    end"),
    ("line drawn over the first guidance line", "y = TEXT_Y - #lines * TEXT_STEP,", "y = TEXT_Y,"),
    ("stored is the live board", "stored = stored, canSave = canSave",
     "stored = stored and snapshot, canSave = canSave"),
    ("stored not updated after a save", "    state.stored = stored\n", ""),
    ("second file skipped in a new folder", "if state.stored ~= nil then", "if false then"),
    ("second file failure stops the save",
     'log("FAE: the earlier board was not kept in " .. previous .. ": " .. tostring(why))\n',
     'log("FAE: the earlier board was not kept in " .. previous .. ": " .. tostring(why))\n'
     "                return nil, why\n"),
    ("carry-over removed", "        carryUnread(state, missionInfo)\n", ""),
    ("absent target unnoticed", "if not (copied and fileExists(target)) then", "if not copied then"),
    ("carry-over into the same folder", " or directory == state.directory", ""),
    ("mark not written", "        markRejected(state, newFolder, path, previous)\n", ""),
    ("mark not read", "local board, ledger, checksum, rejected = BoardSave.read(xml)",
     "local board, ledger, checksum = BoardSave.read(xml)"),
    ("mark compared to the wrong file", "if second ~= nil and second.rejected == snapshot.checksum then",
     "if second ~= nil and second.rejected == second.checksum then"),
    ("rejected board unmarked at load", "            Mod.state.marked[path] = rejected\n", ""),
    ("mark refuses a different good board", "if second ~= nil and second.rejected == snapshot.checksum then",
     "if second ~= nil and second.rejected ~= nil then"),
    ("mark kept after a good save",
     "    if not newFolder and copied == nil and not clearRejected(state, stored, path, previous) then\n"
     "        return\n    end\n", ""),
    ("stored keeps rejected mark", "        if stored ~= nil then\n            stored.rejected = nil\n        end\n",
     ""),
    ("mark cleared before board write",
     "    local written, reason, stored = writeChecked(state, path)\n",
     "    if not newFolder and copied == nil then\n"
     "        local second = olderBoard(previous)\n"
     "        if second ~= nil and second.rejected ~= nil then\n"
     "            writeAndCheck({ board = second.board, ledger = second.ledger }, previous)\n"
     "        end\n    end\n    local written, reason, stored = writeChecked(state, path)\n"),
    ("mark written on first save",
     "local base = wrong ~= nil and (newFolder and state.stored or olderBoard(previous)) or nil",
     "local base = wrong ~= nil and (newFolder and (state.stored or emptySnapshot()) or olderBoard(previous)) or nil"),
    ("mark failure unsaid",
     '        log("FAE: the rejected board was not marked in " .. previous .. ": " .. tostring(why))\n', ""),
    ("written mark not checked",
     "    if same and snapshot.rejected ~= stored.rejected then\n"
     '        return nil, "the rejected mark differs"\n    end\n',
     ""),
    ("repair line removed",
     '        log("FAE: the second board file was not repaired in " .. previous .. ": " .. tostring(why))\n', ""),
)

# The spec case each mutant must fail, by mutant name.
MOD_CASES = {
    "native offered first": "AutoDrive gets the guided job before native and reopens it on load",
    "native AI required for both": "AutoDrive can start without native AI names",
    "log unsupported vehicle": "no AutoDrive vehicle stays quiet but missing markers log once and fall back",
    "client reads the file": "client load skips files and sends hello on the first update",
    "client saves": "client save touches no files or notices and helper and guidance stay off",
    "client save changes notice": "client save touches no files or notices and helper and guidance stay off",
    "missing link permits files": "a client without event registration cannot use files or edit locally",
    "tick reason flood": "server logs each tick refusal once and still publishes when guidance raises",
    "retry drifts on split frames": "client retries hello every five seconds only 24 times and accepts a late board",
    "reopen skipped": "host and offline reload reopen only remote player claims",
    "reopen takes host claim": "host and offline reload reopen only remote player claims",
    "hello never repeated": "client retries hello every five seconds only 24 times and accepts a late board",
    "hello without limit": "client retries hello every five seconds only 24 times and accepts a late board",
    "link retained across maps": "second map reuses registered classes and starts both peers clean",
    "tick skipped without guidance": "host tick publishes direct changes even without guidance",
    "network error stops guidance": "a tick error leaves guidance drawing and saving running",
    "first hello has no baseline": "helper handover before the first send interval reaches the client",
    "client applies locally": "client add act release and clear each wait for a server board",
    "refusal ignored": "a host refusal appears on the open client message line",
    "rows stale on arrival": "first board refreshes the open dialog and stops hello",
    "stored ledger not compared": "a valid file with the wrong receipts fails read-back and stays out of backup",
    "flush not called": "saving in mid-transfer flushes the latest reading once",
    "flush unguarded": "a raising flush is logged and saving continues",
    "hand back unflushed": "hand back during a settling load records the receipt, dialog and key",
    "step unflushed": "finish during the final settle",
    "step taken twice": "start during a settling load starts the job and goes no further, dialog and key",
    "guidance loss drops the transfer": "guidance lost during a settling unload",
    "fresh ledger after reload": "a half delivery resumes and finishes once across saves",
    "ledger not put back": "a failed main write puts back the older ledger with its board",
    "previous receipts discarded": "a damaged receipt restores the earlier board and its receipts",
    "ground state dropped": "ground discharge from the engine appears in guidance",
    "missing ground silent": "missing ground constant warns once and keeps guidance",
    "marker left on deleteMap": "deleteMap retires a live marker before dropping state",
    "milliseconds taken as seconds": "guidance adds moves and releases one marker",
    "marker never moved": "guidance adds moves and releases one marker",
    "guidance over board": "guidance sits below notices and hides behind either board",
    "update flood": "an update exception logs once across a hundred frames",
    "missing spline name ignored": "each missing guidance name logs once and leaves the board working",
    "marker failure retried": "a failed marker logs once and leaves guidance visible",
    "missing marker delete ignored": "each missing hotspot name leaves text guidance and the board working",
    "document not released": "a job added by hand survives save and load",
    "refused load starts empty": "a refused load keeps the board closed and saving off",
    "refused load gives no hint": "a refused load keeps the board closed and saving off",
    "key flags changed": "every key triggers on key down only and starts active",
    "refused key unreported": "a key the game refuses prints one line per action however often it registers",
    "unknown result reported as refusal": "an unknown or successful registration result prints no key line",
    "refused key reported every time": "a key the game refuses prints one line per action however often it registers",
    "registered key not remembered": "a key that registered since the map load stays silent on a later refusal",
    "key marks kept across maps": "a map reload forgets registered and reported keys",
    "hotspot left untyped": "the marker gets the unloading type before it goes on the map",
    "owner set after type": "the station owner precedes the type and map registration",
    "missing owner setter ignored": "a missing setPlaceable leaves the marker off",
    "missing owner disables all markers": "a missing placeable skips only this target",
    "missing map icon ignored": "a missing full map icon leaves the marker off",
    "marker kept across owners": "a new station owner replaces the marker",
    "marker added twice": "an unchanged target adds one marker",
    "marker deletes owner": "marker cleanup leaves the station owner alive",
    "text over the key help": "text rows start right of the key help with the notice at 0.95",
    "no shadow": "each text row is drawn first as a black shadow one thousandth right and down",
    "own context opened": "key events go into the context the game has open",
    "registration context closed": "a caller with another open context and an argument gets the events there",
    "events outlive the game's removal": "the game's removal takes the key events, so none doubles",
    "absent input binding raises": "each missing name prints one line and never raises",
    "absent registration call unguarded": "each missing name prints one line and never raises",
    "unread board overwritten": "a savegame without a directory never overwrites an unread board",
    "second file not guarded": "a savegame without a directory never overwrites an unread second file",
    "mark ignored": "a retry after a bad board file leaves the second file untouched and then saves",
    "mark never cleared": "a retry after a bad board file leaves the second file untouched and then saves",
    "failed write unmarked": "a failed write that leaves a well formed wrong file never reaches the second file",
    "raising write unmarked": "a raise after a wrong board file was written never lets it reach the second file",
    "mark kept without a file": "a board file put back after a marked path lost its file is kept in the second file",
    "raising probe stops the save":
        "a probe that raises after a failed write keeps a wrong board file out of the second file",
    "raising probe ends the mark":
        "a probe that raises after a failed write keeps a wrong board file out of the second file",
    "passed write marked until the probe answers":
        "a probe that raises after a passed write ends the mark of the board file",
    "control characters printed": "control characters of saved text never start a new log line",
    "written file not checked":
        "a file that does not read back as the board is not saved, and a later good save replaces it",
    "absent written file not named":
        "a file that does not read back as the board is not saved, and a later good save replaces it",
    "unreadable written file accepted": "a written file that cannot be opened is not saved",
    "own bad file blocks the retry":
        "a file this session wrote badly is written again although the board counts as not read",
    "any written file opens every path": "a bad write does not open another savegame's unread board to overwriting",
    "ownership taken without a file": "a board file put back after a write that left none is not written over",
    "earlier board not kept": "a later save keeps the board of the save before in the second file",
    "failed second file ignored": "the board file is not touched when the earlier board cannot be kept",
    "second file not checked": "the board file is not touched when the earlier board cannot be kept",
    "raising second file read stops the save": "a second file whose read raises is written over and the save goes on",
    "no put-back after a failed copy": "a failed copy puts the older board back into the second file",
    "no put-back after an unchanged board file":
        "a board write that leaves the board file alone puts the older board back",
    "put-back without the match check":
        "a board write that damages or replaces the board file keeps the copy in the second file",
    "mark not cleared after the put-back": "a board write that leaves the board file alone puts the older board back",
    "failed put-back unsaid": "a put-back that fails after a failed copy says so once and leaves the board file whole",
    "no second write after a failed put-back":
        "a put-back that fails after a failed board write writes the copy once more when nothing reads",
    "second write over a readable second file":
        "a put-back that fails after a failed board write writes the copy once more when nothing reads",
    "written file not compared":
        "a file that does not read back as the board is not saved, and a later good save replaces it",
    "second file never loaded": "a missing board file loads the second file",
    "unreadable second file unsaid": "a second file that does not read refuses the load as a board file would",
    "unreadable second file gives way to an empty board":
        "a second file that does not read refuses the load as a board file would",
    "missing board file skips the second file": "a missing board file loads the second file",
    "other format gives way": "a board file of another format never gives way to the second file",
    "second file unsaid": "a missing board file loads the second file",
    "second file hides save off": "a session that cannot save says that before the second file's notice",
    "save after a refused load unsaid":
        "a save after a refused or a raising load says again that the board was not read",
    "hooks installed twice": "hooks are installed once when the file is loaded twice",
    "keys act on a closed board": "the board is drawn only while open and other keys wait for it",
    "refusal not shown": "a refusal shows on the board's message line until the next success",
    "state kept after deleteMap": "deleteMap drops the state",
    "failed save ignored": "a good save clears the notice and a later failed one sets it again",
    "missing name printed each time": "each missing name prints one line and never raises",
    "cancel ignored": "a refused quantity is asked again and a cancelled dialog ends the form",
    "closed board drawn": "the board is drawn only while open and other keys wait for it",
    "draw errors reach the game": "an error inside the game's calls never reaches the game",
    "new savegame reported as missing name": "a new savegame without a folder starts empty and reports no missing name",
    "closed board hides the notice": "a save that leaves the board out says so while the board is closed",
    "notice over the title": "the notice is one line above the board",
    "save without directory unsaid": "a save that leaves the board out says so while the board is closed",
    "unread file unsaid": "a save that leaves the board out says so while the board is closed",
    "refused write unsaid": "a save that leaves the board out says so while the board is closed",
    "raising save unsaid": "a save that leaves the board out says so while the board is closed",
    "good save keeps the notice": "a good save clears the notice and a later failed one sets it again",
    "toggle keeps the notice": "the toggle hides a notice and still toggles the board",
    "toggle without a board keeps the notice": "a refused read says so without a board until the toggle",
    "unsavable session unsaid": "a session without the file calls says from load that it cannot save",
    "missing save hook unsaid": "a session without the save hook says from load that it cannot save",
    "unsavable save says not saved": "a session without the file calls says from load that it cannot save",
    "refused read unsaid": "a refused read says so without a board until the toggle",
    "raising load unsaid": "a load that raises says that the board was not read",
    "raising draw keeps the style": "a draw that raises still resets bold and colour and prints its error",
    "reset error hides the first": "a reset that raises does not hide the first error",
    "missing savegame name unsaid": "an absent missionInfo is a missing name",
    "new savegame noticed as unread": "a new savegame without a folder starts empty and reports no missing name",
    "missing name hides save off": "a session that cannot save says that before a missing savegame name",
    "fallback log line removed": "loadGui nil -> text board plus log line",
    "reopen removed": "add closes, asks, reopens",
    "view.open left true after close": "close through back sets view.open false",
    "wrong index passed to select": "each button acts once on the selected job",
    "visible menu ignored on toggle": "toggle does nothing while another menu is visible",
    "deleteMap leaves dialog open": "second loadMap",
    "pending notice omitted from dialog": "damaged board file notice visible in the dialog",
    "dialog title keeps plural": "titles of both boards use singular for one job and plural for zero and two",
    "visibility swapped": "key help shows only the open key when the menu dialog is in use",
    "helper key shown without a board": "key help hides other keys when no board view is loaded",
    "refused key still sets visibility": "key help shows only the open key when the menu dialog is in use",
    "text board hides key help": "key help shows only the open key when the menu dialog is in use",
    "nil state shows all keys": "key help hides other keys when no board view is loaded",
    "unread board shows all keys": "key help hides other keys when no board view is loaded",
    "menu board shows all keys": "key help shows only the open key when the menu dialog is in use",
    "notice dropped on first press":
        "unread board toggle hides and shows the notice again while keeping the board off",
    "restore skipped": "save while the helper drives, load again",
    "polling skipped without guidance": "guidance becomes unavailable during a trip",
    "player's vehicle used during a trip": "player leaves the vehicle, helper keeps driving",
    "helper's vehicle offered at toggle": "hand over in the vehicle",
    "menu check removed": "key on foot, without a job, with a menu open, with no view",
    "direct DriveShell.tick kept besides AutoShell.tick": "player leaves the vehicle, helper keeps driving",
    "live fields filled only at load": "hand over in the vehicle",
    "line drawn over the first guidance line": "hand over in the vehicle",
    "stored is the live board":
        "load, change a job, save: second file holds the board as loaded, not the changed one",
    "stored not updated after a save":
        "two swap saves with different jobs: second file holds the first board, board file the second",
    "second file skipped in a new folder":
        "two swap saves with different jobs: second file holds the first board, board file the second",
    "second file failure stops the save":
        "second file fails in a new folder: board saved, one line, stored still usable at the next save",
    "carry-over removed":
        "unread board, swap save: both files carried byte for byte; next load refuses again with the notice",
    "absent target unnoticed": "copyFile missing, raising, doing nothing: one line each, nothing raised",
    "carry-over into the same folder": "same directory as loaded: copyFile not called",
    "mark not written":
        "241 case 2: a failed board write stays refused after a restart and never overwrites the second file",
    "mark not read":
        "241 case 2: a failed board write stays refused after a restart and never overwrites the second file",
    "mark compared to the wrong file":
        "241 case 2: a failed board write stays refused after a restart and never overwrites the second file",
    "rejected board unmarked at load":
        "241 case 2: a failed board write stays refused after a restart and never overwrites the second file",
    "mark refuses a different good board": "a rejected mark lets a different good board file load without a notice",
    "mark kept after a good save":
        "a good save whose checksum equals the earlier rejected mark loads without a notice",
    "stored keeps rejected mark":
        "a good save whose checksum equals the earlier rejected mark loads without a notice",
    "mark cleared before board write":
        "stopping after each single write of a failed save and the good save after it loads a good board",
    "mark written on first save": "first save of a new career failing with a wrong board file writes no second file",
    "mark failure unsaid": "a failed mark write logs once and leaves a readable second or main board file",
    "written mark not checked": "a failed mark write logs once and leaves a readable second or main board file",
    "repair line removed": "a failed last repair write in recover logs once",
}

# Each mutant plants one defect in BoardDialog.lua the spec must catch: (name, original text, replacement).
DIALOG_MUTANTS = (
    ("wrong index passed to the hook", "hooks.act(selectedIndex(self))", "hooks.act(1)"),
    ("missing refresh",
     "    function Dialog:onClickAct()\n        hooks.act(selectedIndex(self))\n        self:refresh()\n",
     "    function Dialog:onClickAct()\n        hooks.act(selectedIndex(self))\n"),
    ("closed hook not called", "        hooks.closed()\n", ""),
    ("empty list keeps act enabled", "setDisabled(self.actButton, not hasJobs)", "setDisabled(self.actButton, false)"),
    ("selection callback empty",
     "        local labels = hooks.labels(index) or {}\n        setText(self.actButton, labels.act)\n", ""),
    ("callback calls refresh",
     "        local labels = hooks.labels(index) or {}\n        setText(self.actButton, labels.act)",
     "        self:refresh()"),
    ("empty list changes label", "        if #self.items == 0 then\n            return\n        end\n", ""),
)

DIALOG_CASES = {
    "wrong index passed to the hook": "each button acts once on the selected job",
    "missing refresh": "each button acts once on the selected job",
    "closed hook not called": "close through back sets view.open false",
    "empty list keeps act enabled": "rows match the board for 0, 1 and 40 jobs",
    "selection callback empty": "selection change updates the act label without reloading or changing the board",
    "callback calls refresh": "selection change updates the act label without reloading or changing the board",
    "empty list changes label": "selection change updates the act label without reloading or changing the board",
}


class FaeModSpecTest(lua_spec.LuaSpecCase):
    """The shell spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "fae_mod_spec.lua"
    MODULES = (LIFECYCLE, BOARD, RECEIPTS, SAVE, SHARED, VIEW, EVENTS, DIALOG, MOD)
    MUTATED = MOD
    MUTANTS = MOD_MUTANTS
    MUTANT_CASES = MOD_CASES


class BoardDialogSpecTest(lua_spec.LuaSpecCase):
    """The shell spec fails on every planted defect in BoardDialog.lua."""

    SPEC = FaeModSpecTest.SPEC
    MODULES = FaeModSpecTest.MODULES
    MUTATED = DIALOG
    MUTANTS = DIALOG_MUTANTS
    MUTANT_CASES = DIALOG_CASES


if __name__ == "__main__":
    unittest.main()

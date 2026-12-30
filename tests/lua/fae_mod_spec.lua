-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/fae/FaeMod.lua and lua/fae/BoardDialog.lua, run outside the game against stubbed globals.
-- usage: lua5.1 fae_mod_spec.lua <JobLifecycle.lua> <JobBoard.lua> <BoardSave.lua> <BoardView.lua>
--        <BoardDialog.lua> <FaeMod.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

dofile(arg[1])
local Board = dofile(arg[2])
dofile(arg[3])
local View = dofile(arg[4])
dofile(arg[5])
local modPath = arg[6]
assert(loadfile(modPath))
local specDir = string.match(arg[0], "^(.*)[/\\]") or "."
local Spec = dofile(specDir .. "/spec_harness.lua")
local expectEqual = Spec.expectEqual
local realPrint = print

local DIRECTORY = "/save"
local TEMP_DIRECTORY = "/tempsavegame"
local BACKUP_DIRECTORY = "/savegameBackup"
local MOD_DIRECTORY = "/mod/"
local DIALOG_NAME = "FaeBoardDialog"
local PATH = DIRECTORY .. "/faeJobBoard.xml"
local PREVIOUS = DIRECTORY .. "/faeJobBoardPrevious.xml"
local TEMP_PATH = TEMP_DIRECTORY .. "/faeJobBoard.xml"
local TEMP_PREVIOUS = TEMP_DIRECTORY .. "/faeJobBoardPrevious.xml"
local LEAVE_HINT = "; the job board and saving are off; "
    .. "a career save carries the file over unchanged; back it up before you repair or remove it"

--- Read the shipped FaeBoardDialog.xml once so the GUI stub binds the real element ids and cell attributes.
local function readDialogLayout()
    local handle = assert(io.open(specDir .. "/../../mod/gui/FaeBoardDialog.xml", "r"))
    local raw = assert(handle:read("*a"))
    handle:close()
    local clean = string.gsub(raw, "<!%-%-.-%-%->", "")
    local controls, columns = {}, {}
    for tag, attrs in string.gmatch(clean, "<(%w+)([^>]*)>") do -- bound: elements in FaeBoardDialog.xml
        local id = string.match(attrs, '%sid="([^"]+)"')
        if id ~= nil then
            controls[#controls + 1] = { tag = tag, id = id }
        end
    end
    local item = string.match(clean, "<ListItem[^>]*>(.-)</ListItem>") or ""
    for attrs in string.gmatch(item, "<Text([^>]*)>") do -- bound: columns in ListItem
        local name = string.match(attrs, '%sname="([^"]+)"')
        if name ~= nil then
            columns[#columns + 1] = name
        end
    end
    return { controls = controls, columns = columns }
end

local DIALOG_LAYOUT = readDialogLayout()

--- Register a case that restores `print` however it ends.
local function case(name, body)
    Spec.case(name, function()
        local ok, problem = pcall(body)
        print = realPrint
        if not ok then
            error(problem, 0)
        end
    end)
end

--- Return a copy of a flat table.
local function copy(values)
    local result = {}
    for key, value in pairs(values) do -- bound: keys given
        result[key] = value
    end
    return result
end

--- Install XML and file stubs over `world.files`, leaving profile storage absent unless a case supplies it.
-- Keep open documents in `world.open`. `world.failSave` and
-- `world.damage` act on every path, or on `world.only` alone when a case sets it; `copyFile` copies inside
-- `world.files` without returning a value.
local function stubXml(world)
    getUserProfileAppPath, createFolder = nil, nil
    local nextId = 0
    --- Open a document over `values` for `path` and return its id.
    local function openDocument(path, values)
        nextId = nextId + 1
        world.open[nextId] = { path = path, values = values }
        world.opened = world.opened + 1
        return nextId
    end
    createXMLFile = function(_, path) return openDocument(path, {}) end
    loadXMLFile = function(_, path)
        if world.unreadable or world.files[path] == nil then
            return 0
        end
        return openDocument(path, copy(world.files[path]))
    end
    saveXMLFile = function(id)
        local path = world.open[id].path
        local hit = world.only == nil or world.only == path
        if world.failSave and hit then
            return false
        end
        world.files[path] = copy(world.open[id].values)
        if world.damage and hit then
            world.damage(world.files, path)
        end
        return true
    end
    delete = function(id)
        assert(world.open[id], "deleted a document that is not open")
        world.open[id] = nil
    end
    fileExists = function(path) return world.files[path] ~= nil end
    copyFile = function(source, target, overwrite)
        if world.files[source] == nil or (world.files[target] ~= nil and not overwrite) then
            return
        end
        local item = world.files[source]
        world.files[target] = type(item) == "table" and copy(item) or item
    end
    local function set(id, path, value) world.open[id].values[path] = value end
    local function get(id, path) return world.open[id].values[path] end
    setXMLString, setXMLInt, getXMLString, getXMLInt = set, set, get, get
end

--- Install the input stubs. Each registration records the context open at that moment; begin opens a context and
-- end resets it. The game's own function keeps its own references, so a case can remove a name the mod uses.
local function stubInput(world)
    local function begin(_, context) world.context = context end
    local function finish() world.context = nil end
    --- Returns what the case set in `world.registered` and `world.eventIds` for the action.
    local function register(_, action, target, callback, ...)
        world.events[#world.events + 1] = { action = action, target = target, context = world.context, flags = { ... } }
        world.actions[action] = callback
        local id = world.eventIds[action]
        if id == nil and not world.noEventIds then
            world.nextEventId = world.nextEventId + 1
            id = "event-" .. world.nextEventId
        elseif id == false then
            id = nil
        end
        return world.registered[action], id
    end
    local function setVisibility(_, eventId, visible)
        world.visibility[#world.visibility + 1] = { id = eventId, visible = visible }
    end
    g_inputBinding = {
        beginActionEventsModification = begin,
        endActionEventsModification = finish,
        registerActionEvent = register,
        setActionEventTextVisibility = setVisibility,
    }
    PlayerInputComponent = { registerGlobalPlayerActionEvents = function() end }
    --- The game's registration, in the documented order, calling the component's method without an argument.
    world.gameRegister = function(component)
        begin(nil, "PLAYER")
        component:registerGlobalPlayerActionEvents()
        register(nil, "BASE_GAME", component, function() end)
        finish()
    end
end

--- Return a player input component; it takes its methods from PlayerInputComponent, hooks included.
local function newComponent()
    return setmetatable({}, { __index = PlayerInputComponent })
end

--- Remove every registered event of `target`, as the game's removeActionEventsByTarget does.
local function removeByTarget(world, target)
    local kept = {}
    for _, event in ipairs(world.events) do -- bound: registered events
        if event.target == target then
            world.actions[event.action] = nil
        else
            kept[#kept + 1] = event
        end
    end
    world.events = kept
end

--- Return how many registered fae events are in `context`, and how many there are at all.
local function faeEvents(world, context)
    local inContext, total = 0, 0
    for _, event in ipairs(world.events) do -- bound: registered events
        if string.find(event.action, "FAE_", 1, true) == 1 then
            total = total + 1
            inContext = inContext + (event.context == context and 1 or 0)
        end
    end
    return inContext, total
end

--- Build a text or button element stub for an XML element tag.
local function newControlStub(tag)
    local control = {
        text = "",
        setText = function(self, value) self.text = tostring(value) end,
    }
    if tag == "Button" then
        control.disabled = false
        control.setDisabled = function(self, flag) self.disabled = flag == true end
    end
    return control
end

--- Notify `list.delegate` of a selection at `index` when `onListSelectionChanged` is present.
local function notifySelection(list, index)
    if list.delegate ~= nil and type(list.delegate.onListSelectionChanged) == "function" then
        list.delegate:onListSelectionChanged(list, 1, index)
    end
end

--- Build a SmoothList stub that calls `getNumberOfItemsInSection`, `populateCellForItemInSection` and
-- `onListSelectionChanged` on reload.
local function newListStub(columns)
    return {
        selectedIndex = 0,
        cells = {},
        setDataSource = function(self, source) self.dataSource = source end,
        setDelegate = function(self, delegate) self.delegate = delegate end,
        getSelectedIndexInSection = function(self) return self.selectedIndex end,
        selectIndex = function(self, index)
            self.selectedIndex = index
            notifySelection(self, index)
        end,
        reloadData = function(self)
            self.cells = {}
            if self.dataSource == nil then
                self.selectedIndex = 0
                return
            end
            local count = self.dataSource:getNumberOfItemsInSection(self, 1)
            if count < 1 then
                self.selectedIndex = 0
                notifySelection(self, 0)
                return
            end
            if self.selectedIndex < 1 then
                self.selectedIndex = 1
            elseif self.selectedIndex > count then
                self.selectedIndex = count
            end
            for index = 1, count do -- bound: rows returned by getNumberOfItemsInSection
                local attrs = {}
                for _, name in ipairs(columns) do -- bound: six columns in ListItem
                    attrs[name] = newControlStub("Text")
                end
                local cell = { attributes = attrs }
                self.dataSource:populateCellForItemInSection(self, 1, index, cell)
                self.cells[index] = cell
            end
            notifySelection(self, self.selectedIndex)
        end,
    }
end

--- Bind every id control from FaeBoardDialog.xml onto `controller`.
local function bindControls(controller)
    for _, spec in ipairs(DIALOG_LAYOUT.controls) do -- bound: id elements in FaeBoardDialog.xml
        if spec.tag == "SmoothList" then
            controller[spec.id] = newListStub(DIALOG_LAYOUT.columns)
        else
            controller[spec.id] = newControlStub(spec.tag)
        end
    end
end

--- Install Class and DialogElement stubs recording superClass open and close calls into `world.gui`.
local function stubDialogClasses(world)
    Class = function(members, base)
        if base ~= nil then
            setmetatable(members, { __index = base })
            members.superClass = function() return base end
        end
        return { __index = members }
    end
    DialogElement = {
        new = function(target, mt) return setmetatable(target or {}, mt) end,
        onOpen = function(self)
            world.gui.superOpened = world.gui.superOpened + 1
            self.isOpen = true
        end,
        onClose = function(self)
            world.gui.superClosed = world.gui.superClosed + 1
            self.isOpen = false
        end,
        close = function(self)
            if g_gui ~= nil and self.name ~= nil then
                g_gui:closeDialogByName(self.name)
            end
        end,
        onClickBack = function(self) self:close() end,
    }
end

--- Install Class, DialogElement, g_currentModDirectory and g_gui stubs, recording into `world.gui`.
-- A case can remove setDataSource before onCreate by setting `world.brokenList`.
local function stubGui(world)
    world.gui = {
        profiles = {}, loaded = {}, dialogs = {}, current = nil, currentName = nil,
        otherVisible = false, superOpened = 0, superClosed = 0,
    }
    g_currentModDirectory = MOD_DIRECTORY
    stubDialogClasses(world)
    g_gui = {
        loadProfiles = function(_, path)
            world.gui.profiles[#world.gui.profiles + 1] = path
            return world.profileResult
        end,
        loadGui = function(_, path, name, controller)
            if world.failLoadGui then
                return nil
            end
            world.gui.loaded[#world.gui.loaded + 1] = { path = path, name = name, controller = controller }
            world.gui.dialogs[name] = controller
            controller.name = name
            bindControls(controller)
            if world.brokenList then
                controller.jobList.setDataSource = nil
            end
            if controller.onCreate then
                controller:onCreate()
            end
            return { name = name, controller = controller }
        end,
        showDialog = function(_, name)
            local controller = world.gui.dialogs[name]
            if controller == nil then
                return nil
            end
            world.gui.current, world.gui.currentName = controller, name
            if controller.onOpen then
                controller:onOpen()
            end
            return controller
        end,
        getIsGuiVisible = function()
            return world.gui.otherVisible or world.gui.current ~= nil
        end,
        closeDialogByName = function(_, name)
            if world.gui.currentName == name and world.gui.current ~= nil then
                local closing = world.gui.current
                world.gui.current, world.gui.currentName = nil, nil
                if closing.onClose then
                    closing:onClose()
                end
            end
        end,
    }
end

--- Switch off the menu dialog globals so a case exercises the fallback text board.
local function noGui()
    DialogElement = nil
end

--- Install the render, input, dialog and translation stubs, recording into `world`.
local function stubGame(world)
    RenderText = { ALIGN_LEFT = 0 }
    setTextAlignment = function() end
    setTextBold = function() end
    setTextColor = function() end
    renderText = function(x, y, _, text) world.drawn[#world.drawn + 1] = { x = x, y = y, text = text } end
    addModEventListener = function(listener) world.listeners[#world.listeners + 1] = listener end
    Utils = {
        appendedFunction = function(first, second)
            return function(...)
                first(...)
                second(...)
            end
        end,
    }
    stubInput(world)
    stubGui(world)
    FSCareerMissionInfo = { saveToXMLFile = function() world.gameSaves = world.gameSaves + 1 end }
    g_currentMission = { missionInfo = { savegameDirectory = DIRECTORY } }
    TextInputDialog = {
        show = function(callback, target, _, prompt)
            world.dialog = { callback = callback, target = target, prompt = prompt }
        end,
    }
    g_i18n = { getText = function(_, key) return "<" .. key .. ">" end }
end

--- Return a fresh game world over `files`, run `change` on its stubs, then load FaeMod into it.
local function newWorld(files, change)
    local world = {
        files = files or {}, open = {}, opened = 0, drawn = {}, listeners = {}, actions = {}, events = {},
        printed = {}, gameSaves = 0, registered = {}, eventIds = {}, nextEventId = 0, visibility = {},
    }
    stubXml(world)
    stubGame(world)
    print = function(text) world.printed[#world.printed + 1] = text end
    FaeMod = nil
    if change then
        change(world)
    end
    world.mod = dofile(modPath)
    -- The engine clears g_currentModDirectory after sourcing a mod's scripts.
    g_currentModDirectory = nil
    return world
end

--- Load the map and register the keys, as the game does.
local function start(world)
    world.mod:loadMap("map")
    world.component = newComponent()
    world.gameRegister(world.component)
end

--- Press the key of one action.
local function press(world, name)
    assert(world.actions[name], "no callback for " .. name)(world.mod, name, 1)
end

--- Answer the open dialog and draw one frame, which opens the next dialog.
local function typeText(world, text, clickOk)
    local dialog = assert(world.dialog, "no dialog")
    world.dialog = nil
    dialog.callback(dialog.target, text, clickOk ~= false)
    world.mod:draw()
end

--- Open the board and add one job by hand.
local function addJob(world)
    press(world, "FAE_BOARD_TOGGLE")
    press(world, "FAE_BOARD_ADD")
    for _, text in ipairs({ "Wheat", "12,5", "North", "South" }) do -- bound: four fields
        typeText(world, text)
    end
end

--- Save the game.
local function save(world)
    FSCareerMissionInfo.saveToXMLFile({ savegameDirectory = DIRECTORY })
end

--- Return everything drawn by one frame, joined with newlines.
local function frame(world)
    world.drawn = {}
    world.mod:draw()
    local texts = {}
    for index, entry in ipairs(world.drawn) do -- bound: drawn lines
        texts[index] = entry.text
    end
    return table.concat(texts, "\n")
end

--- Return how many printed lines contain `fragment`.
local function printed(world, fragment)
    local count = 0
    for _, line in ipairs(world.printed) do -- bound: printed lines
        if string.find(line, fragment, 1, true) then
            count = count + 1
        end
    end
    return count
end

--- Fail when a document is still open.
local function noLeak(world)
    expectEqual(next(world.open), nil, "open XML document")
end

--- Return the files of a game that saved one job.
local function savedFiles()
    local world = newWorld()
    start(world)
    addJob(world)
    save(world)
    return world.files
end

case("a job added by hand survives save and load", function()
    local world = newWorld()
    start(world)
    expectEqual(printed(world, "FAE: job board ready, 0 jobs"), 1, "empty load line")
    addJob(world)
    world.gui.current:onClickAct()
    save(world)
    expectEqual(world.gameSaves, 1, "the game's own save still runs")
    noLeak(world)
    local again = newWorld(world.files)
    start(again)
    expectEqual(printed(again, "FAE: job board ready, 1 jobs"), 1, "load line")
    press(again, "FAE_BOARD_TOGGLE")
    expectEqual(frame(again), "", "menu dialog draws no text rows")
    local cell = assert(again.gui.current.jobList.cells[1], "loaded row").attributes
    expectEqual(cell.cargo.text, "Wheat", "cargo")
    expectEqual(cell.quantity.text, "12.5", "quantity")
    expectEqual(cell.source.text, "North", "source")
    expectEqual(cell.destination.text, "South", "destination")
    expectEqual(cell.state.text, "<fae_state_claimed>", "state")
    expectEqual(cell.claimant.text, "<fae_claimant_player>", "claimant")
    noLeak(again)
end)

case("the board is drawn only while open and other keys wait for it", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "FAE_BOARD_ADD")
    expectEqual(world.dialog, nil, "add while closed")
    expectEqual(frame(world), "", "closed")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world) ~= "", true, "open")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "closed again")
end)

case("a refusal shows on the board's message line until the next success", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    press(world, "FAE_BOARD_ACT")
    expectEqual(string.find(frame(world), "<fae_reason_no_job>", 1, true) ~= nil, true, "shown")
    press(world, "FAE_BOARD_DOWN")
    expectEqual(string.find(frame(world), "<fae_reason_no_job>", 1, true), nil, "cleared")
end)

case("a refused quantity is asked again and a cancelled dialog ends the form", function()
    local world = newWorld()
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    press(world, "FAE_BOARD_ADD")
    typeText(world, "Wheat")
    typeText(world, "none")
    expectEqual(world.dialog.prompt, "<fae_reason_quantity> - <fae_field_quantity>", "prompt")
    typeText(world, "", false)
    expectEqual(world.dialog, nil, "no further dialog")
    expectEqual(string.find(frame(world), "Wheat", 1, true), nil, "no job")
end)

case("a refused load keeps the board closed and saving off", function()
    local files = savedFiles()
    local before = copy(files[PATH])
    files[PATH]["faeJobBoard#formatVersion"] = 2
    local world = newWorld(files)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "stays closed")
    save(world)
    expectEqual(files[PATH]["faeJobBoard#formatVersion"], 2, "file kept")
    expectEqual(files[PATH]["faeJobBoard#jobCount"], before["faeJobBoard#jobCount"], "jobs kept")
    expectEqual(printed(world, "format version 2"), 1, "reason")
    expectEqual(printed(world, PATH .. " was not read"), 1, "path")
    expectEqual(printed(world, LEAVE_HINT), 1, "hint")
    expectEqual(printed(world, "job board ready"), 0, "no ready line")
    noLeak(world)
end)

case("an unopenable board file or a raising XML call keeps saving off", function()
    local changes = {
        function(world) world.unreadable = true end,
        function() getXMLInt = function() error("broken") end end,
    }
    for _, change in ipairs(changes) do -- bound: two changes
        local files = savedFiles()
        local world = newWorld(files, change)
        start(world)
        save(world)
        expectEqual(world.opened <= 1, true, "no document written")
        expectEqual(printed(world, "was not read"), 1, "reason printed")
        expectEqual(printed(world, LEAVE_HINT), 1, "hint printed")
        noLeak(world)
    end
end)

case("a failed write prints the reason and releases the document", function()
    local changes = {
        function(world) world.failSave = true end,
        function() setXMLString = function() error("broken") end end,
        function() createXMLFile = function() return 0 end end,
    }
    for _, change in ipairs(changes) do -- bound: three changes
        local world = newWorld(nil, change)
        start(world)
        addJob(world)
        save(world)
        save(world)
        expectEqual(printed(world, "was not saved"), 2, "one line per failed write")
        expectEqual(world.files[PATH], nil, "nothing stored")
        noLeak(world)
    end
end)

case("hooks are installed once when the file is loaded twice", function()
    local world = newWorld()
    local second = dofile(modPath)
    expectEqual(second, world.mod, "same listener")
    expectEqual(#world.listeners, 1, "listeners")
    local registered = 0
    g_inputBinding.registerActionEvent = function() registered = registered + 1 end
    start(world)
    expectEqual(registered, 7, "one registration per action")
    save(world)
    expectEqual(world.opened, 2, "one document written and one read back per save")
end)

case("key events go into the context the game has open", function()
    local world = newWorld()
    start(world)
    local inContext, total = faeEvents(world, "PLAYER")
    expectEqual(total, 7, "fae events")
    expectEqual(inContext, 7, "fae events in PLAYER")
    local last = world.events[#world.events]
    expectEqual(last.action, "BASE_GAME", "the game's later registration")
    expectEqual(last.context, "PLAYER", "context of the game's later registration")
end)

case("the game's removal takes the key events, so none doubles", function()
    local world = newWorld()
    start(world)
    for _ = 1, 2 do -- bound: two rounds
        removeByTarget(world, world.component)
        expectEqual(select(2, faeEvents(world, "PLAYER")), 0, "fae events left after removal")
        world.gameRegister(world.component)
    end
    expectEqual(select(2, faeEvents(world, "PLAYER")), 7, "fae events after two rounds")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.mod.state.view.open, true, "keys still act")
end)

case("a caller with another open context and an argument gets the events there", function()
    local world = newWorld()
    world.mod:loadMap("map")
    g_inputBinding:beginActionEventsModification("VEHICLE")
    newComponent():registerGlobalPlayerActionEvents("OTHER")
    g_inputBinding:endActionEventsModification()
    expectEqual(faeEvents(world, "VEHICLE"), 7, "fae events in VEHICLE")
end)

case("every key triggers on key down only and starts active", function()
    local world = newWorld()
    start(world)
    local checked = 0
    for _, event in ipairs(world.events) do -- bound: registered events
        if string.find(event.action, "FAE_", 1, true) == 1 then
            checked = checked + 1
            local up, down, always, active = event.flags[1], event.flags[2], event.flags[3], event.flags[4]
            expectEqual(up, false, event.action .. " triggerUp")
            expectEqual(down, true, event.action .. " triggerDown")
            expectEqual(always, false, event.action .. " triggerAlways")
            expectEqual(active, true, event.action .. " startActive")
        end
    end
    expectEqual(checked, 7, "events checked")
end)

local REFUSED = "FAE: the key for FAE_BOARD_ADD was not registered; another action may use its key"

case("a key the game refuses prints one line per action however often it registers", function()
    local world = newWorld()
    world.registered = { FAE_BOARD_ADD = false, FAE_BOARD_UP = false, FAE_BOARD_ACT = true }
    start(world)
    world.gameRegister(newComponent())
    expectEqual(printed(world, REFUSED), 1, "refused add")
    expectEqual(printed(world, "the key for FAE_BOARD_UP was not registered"), 1, "refused up")
    expectEqual(printed(world, "was not registered"), 2, "refused keys only")
end)

case("an unknown or successful registration result prints no key line", function()
    for _, result in ipairs({ "none", true }) do -- bound: two results
        local world = newWorld()
        if result == true then
            world.registered = { FAE_BOARD_ADD = true }
        end
        start(world)
        expectEqual(printed(world, "was not registered"), 0, "no line for " .. tostring(result))
    end
end)

case("deleteMap drops the state", function()
    local world = newWorld()
    start(world)
    addJob(world)
    world.mod:deleteMap()
    expectEqual(frame(world), "", "nothing drawn")
    press(world, "FAE_BOARD_TOGGLE")
    save(world)
    expectEqual(world.files[PATH], nil, "nothing saved")
end)

case("a savegame without a directory never overwrites an unread board", function()
    local files = savedFiles()
    local world = newWorld(files, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(world)
    save(world)
    expectEqual(files[PATH]["faeJobBoard#jobCount"], 1, "board kept")
    expectEqual(printed(world, "was not read"), 1, "reason")
    local fresh = newWorld(nil, function() g_currentMission = nil end)
    start(fresh)
    save(fresh)
    save(fresh)
    expectEqual(fresh.files[PATH] ~= nil, true, "a new savegame is written")
    expectEqual(printed(fresh, "was not saved"), 0, "written twice")
end)

local NO_FOLDER = "FAE: this savegame has no folder yet, starting an empty board"
local NO_NAME = "FAE: g_currentMission.missionInfo.savegameDirectory is missing in this game version, "

case("a new savegame without a folder starts empty and reports no missing name", function()
    local world = newWorld(nil, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(world)
    expectEqual(printed(world, NO_FOLDER), 1, "folder line")
    expectEqual(printed(world, "is missing in this game version"), 0, "no missing line")
    expectEqual(printed(world, "FAE: job board ready, 0 jobs"), 1, "empty board")
    expectEqual(frame(world), "", "no notice for a new savegame")
    addJob(world)
    save(world)
    expectEqual(world.files[PATH]["faeJobBoard#jobCount"], 1, "saving is on")
    local files = savedFiles()
    files[PATH]["faeJobBoard#jobCount"] = 7
    local guardedWorld = newWorld(files, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(guardedWorld)
    save(guardedWorld)
    expectEqual(files[PATH]["faeJobBoard#jobCount"], 7, "unread board kept")
end)

case("an absent missionInfo is a missing name", function()
    local changes = {
        function() g_currentMission = nil end,
        function() g_currentMission.missionInfo = nil end,
    }
    for _, change in ipairs(changes) do -- bound: two changes
        local world = newWorld(nil, change)
        start(world)
        expectEqual(printed(world, NO_NAME), 1, "missing line")
        expectEqual(printed(world, NO_FOLDER), 0, "no folder line")
        expectEqual(frame(world), "<fae_notice_not_loaded>", "notice")
    end
end)

case("a savegame directory of another type is a missing name", function()
    for _, value in ipairs({ 5, false }) do -- bound: two values
        local world = newWorld(nil, function() g_currentMission.missionInfo.savegameDirectory = value end)
        start(world)
        expectEqual(printed(world, NO_NAME), 1, "missing line")
        expectEqual(printed(world, NO_FOLDER), 0, "no folder line")
        expectEqual(frame(world), "<fae_notice_not_loaded>", "notice")
    end
end)

--- What a world with one missing name must still do.
local function exercise(world)
    start(world)
    if world.actions.FAE_BOARD_TOGGLE then
        press(world, "FAE_BOARD_TOGGLE")
        press(world, "FAE_BOARD_ADD")
        world.mod:draw()
    end
    save(world)
    save(world)
    noLeak(world)
end

local MISSING = {
    { "addModEventListener", function() addModEventListener = nil end },
    { "Utils.appendedFunction", function() Utils.appendedFunction = nil end },
    { "PlayerInputComponent.registerGlobalPlayerActionEvents",
        function() PlayerInputComponent.registerGlobalPlayerActionEvents = nil end },
    { "g_inputBinding", function() g_inputBinding = nil end },
    { "g_inputBinding.registerActionEvent", function() g_inputBinding.registerActionEvent = nil end },
    { "FSCareerMissionInfo.saveToXMLFile", function() FSCareerMissionInfo.saveToXMLFile = nil end },
    { "g_currentMission.missionInfo.savegameDirectory",
        function() g_currentMission.missionInfo = nil end },
    { "TextInputDialog.show", function() TextInputDialog.show = nil end },
    { "g_i18n.getText", function() g_i18n.getText = nil end },
    { "fileExists", function() fileExists = nil end },
    { "delete", function() delete = nil end },
}

case("each missing name prints one line and never raises", function()
    for _, entry in ipairs(MISSING) do -- bound: names above
        local name = entry[1]
        local world = newWorld(nil, entry[2])
        if name == "addModEventListener" then
            expectEqual(#world.listeners, 0, "no listener")
        elseif name == "Utils.appendedFunction" or name == "FSCareerMissionInfo.saveToXMLFile" then
            start(world)
        elseif name == "PlayerInputComponent.registerGlobalPlayerActionEvents" then
            world.mod:loadMap("map")
            save(world)
        else
            exercise(world)
        end
        expectEqual(printed(world, "FAE: " .. name .. " is missing in this game version, "), 1, name)
        expectEqual(printed(world, " failed: "), 0, name .. " raised inside")
    end
end)

case("a missing name switches off only its own function", function()
    local world = newWorld(nil, function() TextInputDialog = nil end)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    press(world, "FAE_BOARD_ADD")
    world.mod:draw()
    expectEqual(world.gui.current.messageText.text, "<fae_reason_no_dialog>", "shown")
    save(world)
    expectEqual(world.files[PATH] ~= nil, true, "saving still works")
    local noKeys = newWorld(nil, function() PlayerInputComponent = nil end)
    noKeys.mod:loadMap("map")
    save(noKeys)
    expectEqual(noKeys.files[PATH] ~= nil, true, "saving without keys")
    for _, name in ipairs({ "fileExists", "delete" }) do -- bound: two names
        local files = savedFiles()
        local off = newWorld(files, function() _G[name] = nil end)
        start(off)
        save(off)
        expectEqual(off.opened, 0, "no document without " .. name)
        press(off, "FAE_BOARD_TOGGLE")
        expectEqual(off.mod.state.view.open, true, "the board still opens without " .. name)
    end
end)

case("a save without its own directory is skipped with a line", function()
    local world = newWorld()
    start(world)
    FSCareerMissionInfo.saveToXMLFile({})
    expectEqual(printed(world, "FAE: FSCareerMissionInfo.savegameDirectory is missing"), 1, "line")
    expectEqual(world.opened, 0, "no document")
end)

case("an error inside the game's calls never reaches the game", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    renderText = function() error("broken") end
    world.mod:draw()
    world.mod:draw()
    expectEqual(printed(world, "drawing the job board failed"), 1, "once")
end)

local NOT_SAVED = "<fae_notice_not_saved>"
local SAVE_OFF = "<fae_notice_save_off>"
local NOT_LOADED = "<fae_notice_not_loaded>"

--- Each way a save leaves the board out: a change before the load, and the mission info the save gets,
--- and the files on disk. The raising mission info is the one raise here that reaches the save hook's guard.
local UNSAVED = {
    { "no directory", nil, {} },
    { "no mission info", nil, false },
    { "refused write", function(world) world.failSave = true end },
    { "unopened document", function() createXMLFile = function() return 0 end end },
    { "raising call", function() createXMLFile = function() error("broken") end end },
    { "raising copy", function() createXMLFile = function() error("broken") end end, nil, savedFiles },
    { "unread file", function(world)
        g_currentMission.missionInfo.savegameDirectory = nil
        world.files[PATH] = {}
    end },
    { "raising mission info", nil, setmetatable({}, { __index = function() error("broken") end }) },
}

case("a save that leaves the board out says so while the board is closed", function()
    for _, entry in ipairs(UNSAVED) do -- bound: eight ways
        local world = newWorld(entry[4] and entry[4](), entry[2])
        start(world)
        expectEqual(frame(world), "", entry[1] .. " before the save")
        local info = { savegameDirectory = DIRECTORY }
        if entry[3] ~= nil then
            info = entry[3] or nil
        end
        FSCareerMissionInfo.saveToXMLFile(info)
        expectEqual(frame(world), NOT_SAVED, entry[1])
        expectEqual(world.gameSaves, 1, entry[1] .. " game save")
    end
end)

case("the notice is one line above the board", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    frame(world)
    local top = world.drawn[1].y
    world.failSave = true
    save(world)
    frame(world)
    expectEqual(world.drawn[1].text, NOT_SAVED, "notice")
    expectEqual(world.drawn[1].x, world.drawn[2].x, "left edge")
    expectEqual(world.drawn[1].y > top, true, "above the title")
    expectEqual(world.drawn[2].y, top, "the board stays in place")
end)

case("a good save clears the notice and a later failed one sets it again", function()
    local world = newWorld()
    start(world)
    world.failSave = true
    save(world)
    world.failSave = false
    save(world)
    expectEqual(frame(world), "", "cleared")
    world.failSave, world.only = true, PATH
    save(world)
    expectEqual(frame(world), NOT_SAVED, "set again")
end)

case("the toggle hides a notice and still toggles the board", function()
    local world = newWorld(nil, noGui)
    start(world)
    world.failSave = true
    save(world)
    press(world, "FAE_BOARD_UP")
    expectEqual(frame(world), NOT_SAVED, "another key keeps it")
    press(world, "FAE_BOARD_TOGGLE")
    local text = frame(world)
    expectEqual(string.find(text, NOT_SAVED, 1, true), nil, "hidden")
    expectEqual(string.find(text, "<fae_title>", 1, true) ~= nil, true, "board open")
    save(world)
    expectEqual(string.find(frame(world), NOT_SAVED, 1, true) ~= nil, true, "set again")
end)

case("a session without the file calls says from load that it cannot save", function()
    for _, name in ipairs({ "fileExists", "delete" }) do -- bound: two names
        local world = newWorld(nil, function() _G[name] = nil end)
        start(world)
        expectEqual(frame(world), SAVE_OFF, name)
        save(world)
        expectEqual(frame(world), SAVE_OFF, name .. " after a save")
        expectEqual(world.opened, 0, name .. " wrote")
        press(world, "FAE_BOARD_TOGGLE")
        expectEqual(world.gui.current.messageText.text, SAVE_OFF, name .. " in dialog")
        world.gui.current:onClickBack()
        expectEqual(string.find(frame(world), SAVE_OFF, 1, true), nil, name .. " hidden")
        save(world)
        expectEqual(string.find(frame(world), SAVE_OFF, 1, true) ~= nil, true, name .. " said again")
    end
end)

case("a session without the save hook says from load that it cannot save", function()
    local changes = {
        function() FSCareerMissionInfo.saveToXMLFile = nil end,
        function() FSCareerMissionInfo = nil end,
        function() Utils.appendedFunction = nil end,
        function() Utils = nil end,
    }
    for index, change in ipairs(changes) do -- bound: four changes
        local world = newWorld(nil, change)
        world.mod:loadMap("map")
        expectEqual(frame(world), SAVE_OFF, "change " .. index)
    end
end)

case("a session that cannot save says that before a missing savegame name", function()
    local world = newWorld(nil, function()
        FSCareerMissionInfo.saveToXMLFile = nil
        g_currentMission.missionInfo = nil
    end)
    start(world)
    expectEqual(frame(world), SAVE_OFF, "notice")
end)

case("a refused read says so without a board until the toggle", function()
    local files = savedFiles()
    files[PATH]["faeJobBoard#formatVersion"] = 2
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "refused")
    save(world)
    expectEqual(frame(world), NOT_LOADED, "kept over a save")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "hidden")
end)

case("a load that raises says that the board was not read", function()
    local world = newWorld(nil, function() fileExists = function() error("broken") end end)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "raised")
    expectEqual(printed(world, "loading the job board failed"), 1, "line")
end)

--- Stub the text style calls and make the bold, coloured notice line raise "first"; `reset` may raise on the reset.
local function brokenDraw(reset)
    local world = newWorld()
    local style = {}
    setTextBold = function(bold)
        style.bold = bold
        if reset and style.raised and not bold then
            error("second", 0)
        end
    end
    setTextColor = function(r, g, b, a) style.colour = table.concat({ r, g, b, a }, " ") end
    start(world)
    world.failSave = true
    save(world)
    renderText = function()
        style.raised = true
        error("first", 0)
    end
    world.mod:draw()
    return world, style
end

case("a draw that raises still resets bold and colour and prints its error", function()
    local world, style = brokenDraw(false)
    expectEqual(style.bold, false, "bold")
    expectEqual(style.colour, "1 1 1 1", "colour")
    expectEqual(printed(world, "drawing the job board failed: first"), 1, "line")
end)

case("a reset that raises does not hide the first error", function()
    local world, style = brokenDraw(true)
    expectEqual(style.colour, "1 1 1 1", "colour")
    expectEqual(printed(world, "drawing the job board failed: first"), 1, "first error")
    expectEqual(printed(world, "second"), 0, "no second error")
end)

--- Return the values of a well formed file that holds an empty board.
local function emptyBoardFile()
    local values = {}
    local function set(path, value) values[path] = value end
    assert(FaeBoardSave.write(Board.new(), { setString = set, setInt = set }))
    return values
end

--- Ways the stored file differs from the board although saveXMLFile reports success: name, damage, logged reason.
local DAMAGED = {
    { "truncated", function(files, path) files[path]["faeJobBoard#formatVersion"] = nil end,
        "cannot be read: the save has no format version" },
    { "one job short", function(files, path) files[path]["faeJobBoard#jobCount"] = 0 end,
        "cannot be read: the checksum of the save differs" },
    { "lost job fields", function(files, path) files[path]["faeJobBoard.jobs.job(0)#id"] = nil end,
        "cannot be read: record 1" },
    { "changed field", function(files, path) files[path]["faeJobBoard.jobs.job(0)#quantity"] = "12.500000000000002" end,
        "cannot be read: the checksum of the save differs" },
    { "extra retired id", function(files, path)
        files[path]["faeJobBoard#retiredCount"] = 1
        files[path]["faeJobBoard.retired.id(0)#value"] = "old"
    end, "cannot be read: the checksum of the save differs" },
    { "absent", function(files, path) files[path] = nil end, "the written file is not there" },
    { "another well formed board", function(files, path) files[path] = emptyBoardFile() end,
        "the number of jobs differs: 0 instead of 1" },
}

case("a file that does not read back as the board is not saved, and a later good save replaces it", function()
    for _, entry in ipairs(DAMAGED) do -- bound: seven ways
        local world = newWorld(nil, noGui)
        start(world)
        addJob(world)
        world.damage = entry[2]
        save(world)
        expectEqual(string.find(frame(world), NOT_SAVED, 1, true) ~= nil, true, entry[1] .. " notice")
        expectEqual(printed(world, "FAE: the board was not saved to " .. PATH), 1, entry[1] .. " line")
        expectEqual(printed(world, entry[3]), 1, entry[1] .. " reason")
        expectEqual(string.find(frame(world), "Wheat | 12.5", 1, true) ~= nil, true, entry[1] .. " live board")
        world.damage = nil
        save(world)
        expectEqual(string.find(frame(world), NOT_SAVED, 1, true), nil, entry[1] .. " cleared")
        expectEqual(world.files[PATH]["faeJobBoard.jobs.job(0)#quantity"], "12.5", entry[1] .. " stored")
        noLeak(world)
    end
end)

case("a written file that cannot be opened is not saved", function()
    local world = newWorld()
    start(world)
    world.unreadable = true
    save(world)
    expectEqual(frame(world), NOT_SAVED, "notice")
    expectEqual(printed(world, "cannot be read: the XML document could not be opened"), 1, "reason")
    noLeak(world)
end)

--- Return a world of a new savegame without a folder, so its board counts as not read.
local function unreadWorld()
    local world = newWorld(nil, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(world)
    return world
end

case("a file this session wrote badly is written again although the board counts as not read", function()
    local changes = {
        function(world) world.damage = DAMAGED[1][2] end,
        function(world) world.damage = DAMAGED[4][2] end,
        function(world)
            saveXMLFile = function(id)
                world.files[world.open[id].path] = {}
                return false
            end
        end,
    }
    for index, change in ipairs(changes) do -- bound: three changes
        local world = unreadWorld()
        addJob(world)
        local good = saveXMLFile
        change(world)
        save(world)
        expectEqual(world.files[PATH] ~= nil, true, "change " .. index .. " left a file")
        world.damage, saveXMLFile = nil, good
        save(world)
        expectEqual(printed(world, "was not read"), 0, "change " .. index .. " refused as unread")
        expectEqual(string.find(frame(world), NOT_SAVED, 1, true), nil, "change " .. index .. " cleared")
        expectEqual(world.files[PATH]["faeJobBoard#jobCount"], 1, "change " .. index .. " stored")
    end
end)

case("a bad write does not open another savegame's unread board to overwriting", function()
    local world = unreadWorld()
    world.damage = DAMAGED[1][2]
    save(world)
    local other = "/other/faeJobBoard.xml"
    world.files[other] = {}
    world.damage = nil
    FSCareerMissionInfo.saveToXMLFile({ savegameDirectory = "/other" })
    expectEqual(next(world.files[other]), nil, "kept")
    expectEqual(printed(world, other .. " holds a board that was not read"), 1, "reason")
    save(world)
    expectEqual(world.files[PATH]["faeJobBoard#formatVersion"], 1, "own file replaced")
end)

case("a savegame without a directory never overwrites an unread second file", function()
    local second = savedFiles()[PATH]
    local world = unreadWorld()
    world.files[PREVIOUS] = second
    for attempt = 1, 2 do -- bound: two saves
        save(world)
        expectEqual(frame(world), NOT_SAVED, attempt .. " notice")
        expectEqual(printed(world, PREVIOUS .. " holds a board that was not read"), attempt, attempt .. " line")
        expectEqual(world.files[PREVIOUS], second, attempt .. " second file")
        expectEqual(world.files[PATH], nil, attempt .. " no board file")
    end
    noLeak(world)
end)

case("a savegame without a directory saves into a folder with neither file", function()
    local world = unreadWorld()
    save(world)
    expectEqual(world.files[PATH]["faeJobBoard#jobCount"], 0, "board file")
    expectEqual(printed(world, "was not saved"), 0, "no line")
    expectEqual(frame(world), "", "no notice")
    noLeak(world)
end)

local FROM_PREVIOUS = "<fae_notice_previous>"

--- Close the open menu board dialog when present, as leaving the board before saving does.
local function closeBoard(world)
    if world.gui ~= nil and world.gui.current ~= nil then
        world.gui.current:onClickBack()
    end
end

--- Add one more job to the board, opening it first when closed and leaving it closed afterwards.
local function addAnother(world)
    if not world.mod.state.view.open then
        press(world, "FAE_BOARD_TOGGLE")
    end
    press(world, "FAE_BOARD_ADD")
    for _, text in ipairs({ "Barley", "3", "East", "West" }) do -- bound: four fields
        typeText(world, text)
    end
    closeBoard(world)
end

--- Return a world with one job saved and a second one added but not saved.
local function twoJobs()
    local world = newWorld()
    start(world)
    addJob(world)
    closeBoard(world)
    save(world)
    addAnother(world)
    return world
end

--- Return the files of a game that saved one job and then a second one.
local function twiceSaved()
    local world = twoJobs()
    save(world)
    return world.files
end

--- Return how many jobs the file at `path` says it holds.
local function jobs(files, path)
    return files[path] and files[path]["faeJobBoard#jobCount"]
end

--- Make the write of the board file leave an unreadable part and report failure. Returns the stub it replaced.
local function partialWrite(world)
    local good = saveXMLFile
    saveXMLFile = function(id)
        if world.open[id].path ~= PATH then
            return good(id)
        end
        world.files[PATH] = {}
        return false
    end
    return good
end

case("the first save writes the board file only", function()
    local world = newWorld()
    start(world)
    addJob(world)
    save(world)
    expectEqual(jobs(world.files, PATH), 1, "board file")
    expectEqual(world.files[PREVIOUS], nil, "no second file")
    expectEqual(frame(world):find("<fae_notice", 1, true), nil, "no notice")
    noLeak(world)
end)

case("a later save keeps the board of the save before in the second file", function()
    local files = twiceSaved()
    expectEqual(jobs(files, PATH), 2, "board file")
    expectEqual(jobs(files, PREVIOUS), 1, "second file")
    local world = newWorld(files)
    start(world)
    expectEqual(printed(world, "FAE: job board ready, 2 jobs"), 1, "board file wins")
    expectEqual(frame(world), "", "no notice")
end)

case("the board file is not touched when the earlier board cannot be kept", function()
    local faults = {
        { function(world) world.failSave = true end, "the XML document could not be saved" },
        { function(world) world.damage = function(files, path) files[path] = {} end end, "cannot be read" },
        { function(world) world.damage = function(files, path) files[path]["faeJobBoard#jobCount"] = 0 end end,
            "the checksum of the save differs" },
    }
    for index, fault in ipairs(faults) do -- bound: three faults
        local world = twoJobs()
        world.only = PREVIOUS
        fault[1](world)
        save(world)
        expectEqual(jobs(world.files, PATH), 1, index .. " board file")
        expectEqual(printed(world, "the earlier board was not kept in " .. PREVIOUS), 1, index .. " line")
        expectEqual(printed(world, fault[2]), 1, index .. " reason")
        expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, index .. " notice")
        world.failSave, world.damage = nil, nil
        save(world)
        expectEqual(jobs(world.files, PATH), 2, index .. " saved later")
        noLeak(world)
    end
end)

case("after a bad board file the next load gives the board of the save before", function()
    local faults = {
        { function(world) world.damage = DAMAGED[1][2] end, "the save has no format version" },
        { function(world) world.damage = DAMAGED[3][2] end, "record 1" },
        { function(world) world.damage = DAMAGED[6][2] end, "the file is not there" },
        { partialWrite, "the save has no format version" },
    }
    for index, fault in ipairs(faults) do -- bound: four faults
        local world = twoJobs()
        world.only = PATH
        local good = saveXMLFile
        fault[1](world)
        save(world)
        saveXMLFile = good
        local again = newWorld(world.files)
        start(again)
        expectEqual(printed(again, "FAE: job board ready, 1 jobs"), 1, index .. " earlier board")
        expectEqual(printed(again, PATH .. " was not read: "), 1, index .. " board file named")
        expectEqual(printed(again, fault[2]), 1, index .. " reason")
        expectEqual(printed(again, "loaded from " .. PREVIOUS), 1, index .. " second file named")
        expectEqual(frame(again), FROM_PREVIOUS, index .. " notice")
        save(again)
        expectEqual(jobs(again.files, PATH), 1, index .. " board file written")
        expectEqual(frame(again), "", index .. " notice cleared")
        noLeak(again)
    end
end)

case("a write that leaves the board file alone loads it again without a notice", function()
    local world = twoJobs()
    world.failSave, world.only = true, PATH
    save(world)
    local again = newWorld(world.files)
    start(again)
    expectEqual(printed(again, "FAE: job board ready, 1 jobs"), 1, "board file")
    expectEqual(frame(again), "", "no notice")
end)

case("a retry after a bad board file leaves the second file untouched and then saves", function()
    local faults = {
        function(world) world.damage = DAMAGED[1][2] end,
        function(world) world.damage = DAMAGED[2][2] end,
        function(world) world.damage = DAMAGED[4][2] end,
        function(world) world.damage = DAMAGED[7][2] end,
    }
    for index, fault in ipairs(faults) do -- bound: four faults
        local world = twoJobs()
        world.only = PATH
        fault(world)
        save(world)
        local kept = world.files[PREVIOUS]
        expectEqual(jobs(world.files, PREVIOUS), 1, index .. " kept")
        save(world)
        expectEqual(world.files[PREVIOUS], kept, index .. " untouched by a second bad write")
        world.damage = nil
        save(world)
        expectEqual(world.files[PREVIOUS], kept, index .. " untouched by the good retry")
        expectEqual(jobs(world.files, PATH), 2, index .. " saved")
        expectEqual(frame(world):find(NOT_SAVED, 1, true), nil, index .. " notice cleared")
        addAnother(world)
        save(world)
        expectEqual(jobs(world.files, PATH), 3, index .. " next save")
        expectEqual(jobs(world.files, PREVIOUS), 2, index .. " kept again after a good save")
        noLeak(world)
    end
end)

case("a board file put back after a marked path lost its file is kept in the second file", function()
    for index, older in ipairs({ false, emptyBoardFile() }) do -- bound: two second files
        local world = twoJobs()
        local earlier = copy(world.files[PATH])
        world.only = PATH
        for _, fault in ipairs({ DAMAGED[1], DAMAGED[6] }) do -- bound: two writes
            world.damage = fault[2]
            save(world)
        end
        expectEqual(world.files[PATH], nil, index .. " no file left")
        world.damage = nil
        world.files[PATH], world.files[PREVIOUS] = earlier, older or nil
        save(world)
        expectEqual(jobs(world.files, PREVIOUS), 1, index .. " put back board kept")
        expectEqual(jobs(world.files, PATH), 2, index .. " saved")
        noLeak(world)
    end
end)

case("a missing board file loads the second file", function()
    local files = twiceSaved()
    files[PATH] = nil
    local world = newWorld(files)
    start(world)
    expectEqual(printed(world, "FAE: job board ready, 1 jobs"), 1, "second file")
    expectEqual(printed(world, "the file is not there"), 1, "reason")
    expectEqual(frame(world), FROM_PREVIOUS, "notice")
    save(world)
    expectEqual(jobs(files, PATH), 1, "board file written")
    expectEqual(jobs(files, PREVIOUS), 1, "second file kept")
end)

case("a second file that does not read refuses the load as a board file would", function()
    local files = twiceSaved()
    files[PATH], files[PREVIOUS] = {}, {}
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "both damaged")
    expectEqual(printed(world, LEAVE_HINT), 1, "hint")
    expectEqual(printed(world, PATH .. " was not read: "), 1, "board file line")
    expectEqual(printed(world, PREVIOUS .. " was not read: the save has no format version"), 1, "second file line")
    expectEqual(printed(world, "job board ready"), 0, "no board")
    save(world)
    expectEqual(next(files[PATH]), nil, "board file kept")
    expectEqual(next(files[PREVIOUS]), nil, "second file kept")
    noLeak(world)
    local damaged = {
        { {}, "the save has no format version" },
        { { ["faeJobBoard#formatVersion"] = 2 }, "the save has format version 2" },
        { { ["faeJobBoard#formatVersion"] = 1 }, "the save has no count" },
    }
    for index, entry in ipairs(damaged) do -- bound: three second files
        local second = entry[1]
        local lone = newWorld({ [PREVIOUS] = second })
        start(lone)
        expectEqual(frame(lone), NOT_LOADED, index .. " refused")
        expectEqual(printed(lone, PREVIOUS .. " was not read: " .. entry[2]), 1, index .. " path and reason")
        expectEqual(printed(lone, "was not read"), 1, index .. " one line")
        expectEqual(printed(lone, LEAVE_HINT), 1, index .. " hint")
        expectEqual(printed(lone, "job board ready"), 0, index .. " no board")
        save(lone)
        save(lone)
        expectEqual(lone.files[PATH], nil, index .. " no board file written")
        expectEqual(lone.files[PREVIOUS], second, index .. " second file untouched")
        noLeak(lone)
    end
end)

case("a savegame with neither file starts an empty board without a line or a notice", function()
    local world = newWorld()
    start(world)
    expectEqual(printed(world, "FAE: job board ready, 0 jobs"), 1, "empty board")
    expectEqual(printed(world, "was not read"), 0, "no line")
    expectEqual(frame(world), "", "no notice")
end)

case("a board file of another format never gives way to the second file", function()
    for _, version in ipairs({ 0, 2 }) do -- bound: two versions
        local files = twiceSaved()
        files[PATH]["faeJobBoard#formatVersion"] = version
        local main, previous = files[PATH], files[PREVIOUS]
        local world = newWorld(files)
        start(world)
        expectEqual(frame(world), NOT_LOADED, version .. " refused")
        expectEqual(printed(world, "job board ready"), 0, version .. " no board")
        save(world)
        expectEqual(files[PATH], main, version .. " board file")
        expectEqual(files[PREVIOUS], previous, version .. " second file")
        noLeak(world)
    end
end)

case("a session that cannot save says that before the second file's notice", function()
    local files = twiceSaved()
    files[PATH] = {}
    local world = newWorld(files, function() FSCareerMissionInfo.saveToXMLFile = nil end)
    world.mod:loadMap("map")
    expectEqual(printed(world, "loaded from " .. PREVIOUS), 1, "second file loaded")
    expectEqual(frame(world), SAVE_OFF, "notice")
end)

case("a save after a refused or a raising load says again that the board was not read", function()
    local files = savedFiles()
    files[PATH]["faeJobBoard#formatVersion"] = 2
    local changes = { false, function() fileExists = function() error("broken") end end }
    for index, change in ipairs(changes) do -- bound: two changes
        local world = newWorld(files, change or nil)
        start(world)
        press(world, "FAE_BOARD_TOGGLE")
        expectEqual(frame(world), "", index .. " hidden")
        save(world)
        expectEqual(frame(world), NOT_LOADED, index .. " said again")
        expectEqual(world.opened <= 1, true, index .. " nothing written")
    end
end)

case("a board file put back after a write that left none is not written over", function()
    local faults = {
        { function(world) world.failSave = true end },
        { function() createXMLFile = function() return 0 end end },
        { partialWrite, function(world) world.damage = DAMAGED[6][2] end },
    }
    for index, rounds in ipairs(faults) do -- bound: three faults
        local world = unreadWorld()
        local good, create = saveXMLFile, createXMLFile
        for _, fault in ipairs(rounds) do -- bound: two rounds
            saveXMLFile = good
            fault(world)
            save(world)
        end
        expectEqual(world.files[PATH], nil, index .. " no file left")
        saveXMLFile, createXMLFile, world.failSave, world.damage = good, create, nil, nil
        local restored = {}
        world.files[PATH] = restored
        save(world)
        expectEqual(world.files[PATH], restored, index .. " kept")
        expectEqual(printed(world, "holds a board that was not read"), 1, index .. " line")
    end
end)

case("a restart after a write that lost jobs loads the second file and keeps it", function()
    local world = twoJobs()
    world.only = PATH
    world.damage = DAMAGED[2][2]
    save(world)
    local again = newWorld(world.files)
    start(again)
    expectEqual(frame(again), FROM_PREVIOUS, "notice")
    expectEqual(printed(again, "FAE: job board ready, 1 jobs"), 1, "earlier board")
    expectEqual(printed(again, "the checksum of the save differs"), 1, "reason")
    save(again)
    expectEqual(jobs(again.files, PREVIOUS), 1, "second file intact")
    expectEqual(jobs(again.files, PATH), 1, "board file written")
    noLeak(again)
end)

--- Ways a failed write can leave a board file with no job: with a checksum that differs, and with one that fits.
local WRONG_LEFT = {
    function(files)
        files[PATH]["faeJobBoard#jobCount"] = 0
        files[PATH]["faeJobBoard#retiredCount"] = 0
    end,
    function(files) files[PATH] = emptyBoardFile() end,
}

case("a failed write that leaves a well formed wrong file never reaches the second file", function()
    for index, leave in ipairs(WRONG_LEFT) do -- bound: two leftovers
        local world = twoJobs()
        local good = saveXMLFile
        saveXMLFile = function(id)
            local path = world.open[id].path
            local result = good(id)
            if path ~= PATH then
                return result
            end
            leave(world.files)
            return false
        end
        for attempt = 1, 2 do -- bound: two attempts
            save(world)
            expectEqual(jobs(world.files, PATH), 0, index .. "/" .. attempt .. " wrong board file")
            expectEqual(jobs(world.files, PREVIOUS), 1, index .. "/" .. attempt .. " second file")
        end
        saveXMLFile = good
        save(world)
        expectEqual(jobs(world.files, PATH), 2, index .. " saved")
        expectEqual(jobs(world.files, PREVIOUS), 1, index .. " second file after the good retry")
        expectEqual(frame(world):find(NOT_SAVED, 1, true), nil, index .. " notice cleared")
        noLeak(world)
    end
end)

--- Game calls made after the board file was written that can raise: the release and the read-back.
local LATE_RAISES = { "delete", "loadXMLFile" }

--- Make every write of the board file run `leave` on the files and then make the next `name` call raise, once.
-- Returns the function that puts the good calls back.
local function raiseAfterWrite(world, name, leave)
    local goodSave, goodCall = saveXMLFile, _G[name]
    saveXMLFile = function(id)
        local path = world.open[id].path
        local result = goodSave(id)
        if path == PATH then
            leave(world.files)
            _G[name] = function(...)
                _G[name] = goodCall
                if name == "delete" then
                    goodCall(...)
                end
                error(name .. " broke", 0)
            end
        end
        return result
    end
    return function() saveXMLFile, _G[name] = goodSave, goodCall end
end

case("a raise after a wrong board file was written never lets it reach the second file", function()
    for _, name in ipairs(LATE_RAISES) do -- bound: two calls
        local world = twoJobs()
        local restore = raiseAfterWrite(world, name, function(files) files[PATH] = emptyBoardFile() end)
        for attempt = 1, 2 do -- bound: two attempts
            save(world)
            expectEqual(jobs(world.files, PATH), 0, name .. "/" .. attempt .. " wrong board file")
            expectEqual(jobs(world.files, PREVIOUS), 1, name .. "/" .. attempt .. " second file")
            expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, name .. "/" .. attempt .. " notice")
        end
        local line = "FAE: the board was not saved to " .. PATH .. ": " .. name .. " broke"
        expectEqual(printed(world, line), 2, name .. " lines")
        restore()
        save(world)
        expectEqual(jobs(world.files, PATH), 2, name .. " saved")
        expectEqual(jobs(world.files, PREVIOUS), 1, name .. " second file after the good retry")
        expectEqual(frame(world):find(NOT_SAVED, 1, true), nil, name .. " notice cleared")
        noLeak(world)
    end
end)

case("a first write that left a file and raised does not block the next save as unread", function()
    for _, name in ipairs(LATE_RAISES) do -- bound: two calls
        local world = unreadWorld()
        addJob(world)
        local restore = raiseAfterWrite(world, name, function() end)
        save(world)
        expectEqual(world.files[PATH] ~= nil, true, name .. " left a file")
        restore()
        save(world)
        expectEqual(printed(world, "was not read"), 0, name .. " refused as unread")
        expectEqual(frame(world):find(NOT_SAVED, 1, true), nil, name .. " notice cleared")
        expectEqual(jobs(world.files, PATH), 1, name .. " stored")
        noLeak(world)
    end
end)

case("two wrong files are refused and neither is written over", function()
    local files = twiceSaved()
    files[PATH]["faeJobBoard#jobCount"] = 0
    files[PREVIOUS]["faeJobBoard#jobCount"] = 0
    local main, previous = files[PATH], files[PREVIOUS]
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "refused")
    expectEqual(printed(world, "job board ready"), 0, "no board")
    save(world)
    expectEqual(files[PATH], main, "board file")
    expectEqual(files[PREVIOUS], previous, "second file")
    noLeak(world)
end)

--- Return a world whose board file holds two jobs, whose second file holds one and whose live board holds three.
local function threeJobs()
    local world = twoJobs()
    save(world)
    addAnother(world)
    return world
end

--- Make writes `first` to `last` of the file at `target` store nothing themselves: each runs `leave` on the files,
-- when given, then returns `outcome`, or raises when that is "raise". Returns a table that counts the writes of
-- `target` and whose `restore` puts the good call back.
local function breakWrites(world, target, first, last, outcome, leave)
    local good, seen = saveXMLFile, { count = 0 }
    saveXMLFile = function(id)
        if world.open[id].path ~= target then
            return good(id)
        end
        seen.count = seen.count + 1
        if seen.count < first or seen.count > last then
            return good(id)
        end
        if leave then
            leave(world.files)
        end
        if outcome == "raise" then
            error("write broke", 0)
        end
        return outcome
    end
    seen.restore = function() saveXMLFile = good end
    return seen
end

--- Leave an unreadable second file.
local function spoilPrevious(files) files[PREVIOUS] = {} end

--- Save and expect the job counts of both files, the notice and no open document.
local function refusedSave(world, main, previous, what)
    save(world)
    expectEqual(jobs(world.files, PATH), main, what .. " board file")
    expectEqual(jobs(world.files, PREVIOUS), previous, what .. " second file")
    expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, what .. " notice")
    noLeak(world)
end

--- Load the files of `world` again and expect `count` jobs from the second file.
local function loadsSecond(world, count, what)
    local again = newWorld(world.files)
    start(again)
    expectEqual(printed(again, "FAE: job board ready, " .. count .. " jobs"), 1, what .. " loaded")
    expectEqual(frame(again), FROM_PREVIOUS, what .. " from the second file")
end

case("a failed copy puts the older board back into the second file", function()
    for _, outcome in ipairs({ false, true, "raise" }) do -- bound: three outcomes
        local what = tostring(outcome)
        local world = threeJobs()
        local broken = breakWrites(world, PREVIOUS, 1, 1, outcome, spoilPrevious)
        refusedSave(world, 2, 1, what)
        expectEqual(printed(world, "the earlier board was not kept in " .. PREVIOUS), 1, what .. " line")
        expectEqual(printed(world, "was not put back"), 0, what .. " put back")
        broken.restore()
        save(world)
        expectEqual(jobs(world.files, PATH), 3, what .. " next board file")
        expectEqual(jobs(world.files, PREVIOUS), 2, what .. " next second file")
        noLeak(world)
    end
end)

case("a board write that leaves the board file alone puts the older board back", function()
    for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
        local what = tostring(outcome)
        local world = threeJobs()
        local broken = breakWrites(world, PATH, 1, 1, outcome)
        refusedSave(world, 2, 1, what)
        expectEqual(printed(world, "the board was not saved to " .. PATH), 1, what .. " line")
        broken.restore()
        world.only, world.damage = PATH, DAMAGED[1][2]
        save(world)
        expectEqual(jobs(world.files, PREVIOUS), 2, what .. " copied again")
        loadsSecond(world, 2, what)
    end
end)

case("a board write that damages or replaces the board file keeps the copy in the second file", function()
    local left = {
        { "damaged", function(files) files[PATH] = {} end },
        { "missing", function(files) files[PATH] = nil end },
        { "other board", function(files) files[PATH] = emptyBoardFile() end },
    }
    for _, entry in ipairs(left) do -- bound: three leftovers
        local world = threeJobs()
        -- Made ahead: building a board file inside a write would replace the XML stubs.
        local files = {}
        entry[2](files)
        local broken = breakWrites(world, PATH, 1, 1, false, function(all) all[PATH] = files[PATH] end)
        save(world)
        expectEqual(jobs(world.files, PREVIOUS), 2, entry[1] .. " second file")
        expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, entry[1] .. " notice")
        noLeak(world)
        broken.restore()
        if entry[1] ~= "other board" then
            loadsSecond(world, 2, entry[1])
        end
    end
end)

local NOT_PUT_BACK = "FAE: the older board was not put back into " .. PREVIOUS .. ": "

--- Expect the one line of a failed put-back and no raise out of the save.
local function saidOnce(world, what)
    expectEqual(printed(world, NOT_PUT_BACK), 1, what .. " put-back line")
    expectEqual(printed(world, "saving the job board failed"), 0, what .. " raised")
end

case("a put-back that fails after a failed copy says so once and leaves the board file whole", function()
    for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
        local what = tostring(outcome)
        local world = threeJobs()
        local broken = breakWrites(world, PREVIOUS, 1, 9, outcome, spoilPrevious)
        save(world)
        saidOnce(world, what)
        expectEqual(broken.count, 2, what .. " writes of the second file")
        expectEqual(jobs(world.files, PATH), 2, what .. " board file")
        expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, what .. " notice")
        noLeak(world)
    end
end)

case("a put-back that fails after a failed board write writes the copy once more when nothing reads", function()
    for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
        local faults = {
            { "unreadable once", 2, spoilPrevious, 3, 2 },
            { "never readable", 9, spoilPrevious, 3, nil },
            { "copy still there", 9, nil, 2, 2 },
            { "older already back", 9, "older", 2, 1 },
        }
        for _, fault in ipairs(faults) do -- bound: four faults
            local what = fault[1] .. " " .. tostring(outcome)
            local world = threeJobs()
            local leave, older = fault[3], copy(world.files[PREVIOUS])
            if leave == "older" then
                leave = function(files) files[PREVIOUS] = copy(older) end
            end
            breakWrites(world, PATH, 1, 1, false)
            local broken = breakWrites(world, PREVIOUS, 2, fault[2], outcome, leave)
            save(world)
            saidOnce(world, what)
            expectEqual(broken.count, fault[4], what .. " writes of the second file")
            expectEqual(jobs(world.files, PATH), 2, what .. " board file")
            expectEqual(jobs(world.files, PREVIOUS), fault[5], what .. " second file")
            expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, what .. " notice")
            noLeak(world)
        end
    end
end)

case("a failed copy without a second file before puts nothing back", function()
    for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
        local what = tostring(outcome)
        local world = twoJobs()
        local broken = breakWrites(world, PREVIOUS, 1, 9, outcome, spoilPrevious)
        save(world)
        expectEqual(broken.count, 1, what .. " writes of the second file")
        expectEqual(jobs(world.files, PATH), 1, what .. " board file")
        expectEqual(printed(world, "was not put back"), 0, what .. " line")
        expectEqual(printed(world, "saving the job board failed"), 0, what .. " raised")
        expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, what .. " notice")
        noLeak(world)
    end
end)

case("a second file whose read raises is written over and the save goes on", function()
    local world = threeJobs()
    local old, good = world.files[PREVIOUS], loadXMLFile
    loadXMLFile = function(name, path)
        if path == PREVIOUS and world.files[PREVIOUS] == old then
            error("read broke", 0)
        end
        return good(name, path)
    end
    save(world)
    expectEqual(jobs(world.files, PATH), 3, "board file")
    expectEqual(jobs(world.files, PREVIOUS), 2, "second file")
    expectEqual(frame(world):find(NOT_SAVED, 1, true), nil, "notice")
    expectEqual(printed(world, "saving the job board failed"), 0, "raised")
    noLeak(world)
end)

--- Run `leave` after the next write of the board file, make it return `outcome` and make the `probe`th later
-- fileExists call for that file raise, once. Returns the function that puts the good calls back.
local function raiseProbe(world, outcome, probe, leave)
    local goodSave, goodProbe, seen = saveXMLFile, fileExists, 0
    saveXMLFile = function(id)
        local path = world.open[id].path
        local result = goodSave(id)
        if path ~= PATH then
            return result
        end
        leave(world.files)
        fileExists = function(asked)
            if asked == PATH then
                seen = seen + 1
                if seen == probe then
                    error("probe broke", 0)
                end
            end
            return goodProbe(asked)
        end
        return outcome
    end
    return function() saveXMLFile, fileExists = goodSave, goodProbe end
end

case("a probe that raises after a failed write keeps a wrong board file out of the second file", function()
    local world = twoJobs()
    local restore = raiseProbe(world, false, 1, function(files) files[PATH] = emptyBoardFile() end)
    save(world)
    expectEqual(printed(world, "FAE: the board was not saved to " .. PATH), 1, "failure line")
    expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, "notice")
    restore()
    save(world)
    expectEqual(jobs(world.files, PATH), 2, "saved")
    expectEqual(jobs(world.files, PREVIOUS), 1, "second file")
    noLeak(world)
end)

case("a probe that raises after a passed write ends the mark of the board file", function()
    local world = twoJobs()
    local broken = breakWrites(world, PATH, 1, 1, false, function(files) files[PATH] = emptyBoardFile() end)
    save(world)
    broken.restore()
    -- The read-back asks for the file first; the second ask is the probe.
    local restore = raiseProbe(world, true, 2, function() end)
    save(world)
    restore()
    expectEqual(frame(world):find(NOT_SAVED, 1, true), nil, "passed write")
    addAnother(world)
    save(world)
    expectEqual(jobs(world.files, PREVIOUS), 2, "copied again")
    noLeak(world)
end)

--- Line feed and carriage return in a saved retired id that repeats, so the refusal names it.
case("control characters of saved text never start a new log line", function()
    local files = savedFiles()
    files[PATH]["faeJobBoard#retiredCount"] = 2
    files[PATH]["faeJobBoard.retired.id(0)#value"] = "x\r\ny"
    files[PATH]["faeJobBoard.retired.id(1)#value"] = "x\r\ny"
    local world = newWorld(files)
    start(world)
    expectEqual(printed(world, "\n"), 0, "line feed")
    expectEqual(printed(world, "\r"), 0, "carriage return")
    expectEqual(printed(world, PATH .. " was not read: retired id x\\013\\010y repeats"), 1, "escaped reason")
end)

--- Seed `count` open jobs on `world`'s loaded board.
local function seedJobs(world, count)
    local board = world.mod.state.view.board
    for index = 1, count do -- bound: count given
        assert(Board.add(board, {
            id = "job-" .. index,
            cargo = "Cargo" .. index,
            quantity = 10 * index,
            source = "From" .. index,
            destination = "To" .. index,
        }))
    end
end

--- Assert that one dialog list cell matches one BoardView row field by field.
local function expectCellRow(cell, row, label)
    for _, field in ipairs(DIALOG_LAYOUT.columns) do -- bound: six columns
        expectEqual(cell.attributes[field].text, row[field], label .. " " .. field)
    end
end

case("board opens as dialog", function()
    local world = newWorld()
    start(world)
    expectEqual(printed(world, "FAE: menu board ready"), 1, "ready line")
    expectEqual(world.gui.profiles[1], MOD_DIRECTORY .. "gui/FaeProfiles.xml", "profiles path")
    expectEqual(world.gui.loaded[1].path, MOD_DIRECTORY .. "gui/FaeBoardDialog.xml", "dialog path")
    expectEqual(world.gui.loaded[1].name, DIALOG_NAME, "dialog name")
    expectEqual(world.gui.current, nil, "starts closed")
    press(world, "FAE_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "opened dialog")
    expectEqual(world.mod.state.view.open, true, "view open")
    expectEqual(world.gui.superOpened, 1, "super onOpen")
    expectEqual(frame(world), "", "no text rows drawn")
    expectEqual(dialog.dialogTitle.text, "<fae_dialog_title> - 0 <fae_jobs>", "dialog title")
    expectEqual(dialog.cargoHeader.text, "<fae_column_cargo>", "cargo header")
    expectEqual(dialog.claimantHeader.text, "<fae_column_claimant>", "claimant header")
    expectEqual(dialog.backButton.text, "<fae_button_back>", "back caption")
    expectEqual(dialog.addButton.text, "<fae_button_add>", "add caption")
    expectEqual(dialog.releaseButton.text, "<fae_button_release>", "release caption")
    expectEqual(dialog.clearButton.text, "<fae_button_clear>", "clear caption")
end)

case("rows match the board for 0, 1 and 40 jobs", function()
    for _, count in ipairs({ 0, 1, 40 }) do -- bound: three job counts
        local world = newWorld()
        start(world)
        seedJobs(world, count)
        press(world, "FAE_BOARD_TOGGLE")
        local dialog = assert(world.gui.current, "dialog for " .. count)
        local expected = assert(View.rows(world.mod.state.view, function(key) return "<" .. key .. ">" end))
        expectEqual(#dialog.jobList.cells, count, "cell count for " .. count)
        expectEqual(dialog.emptyText.text, count == 0 and "<fae_empty_board>" or "", "empty line for " .. count)
        expectEqual(dialog.actButton.disabled, count == 0, "act disabled for " .. count)
        expectEqual(dialog.releaseButton.disabled, count == 0, "release disabled for " .. count)
        expectEqual(dialog.clearButton.disabled, count == 0, "clear disabled for " .. count)
        expectEqual(dialog.addButton.disabled, false, "add enabled for " .. count)
        expectEqual(dialog.actButton.text, count == 0 and "<fae_button_act>" or "<fae_button_claim>", "act caption")
        for index = 1, count do -- bound: count <= 40
            expectCellRow(dialog.jobList.cells[index], expected[index], count .. "/" .. index)
        end
    end
end)

case("each button acts once on the selected job", function()
    local world = newWorld()
    start(world)
    seedJobs(world, 3)
    press(world, "FAE_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "dialog")
    dialog.jobList.selectedIndex = 2
    dialog:onClickAct()
    expectEqual(dialog.jobList.cells[1].attributes.state.text, "<fae_state_open>", "job 1 untouched")
    expectEqual(dialog.jobList.cells[2].attributes.state.text, "<fae_state_claimed>", "job 2 claimed")
    expectEqual(dialog.jobList.cells[2].attributes.claimant.text, "<fae_claimant_player>", "job 2 claimant")
    expectEqual(dialog.actButton.text, "<fae_button_start>", "next step after claim")
    dialog:onClickRelease()
    expectEqual(dialog.jobList.cells[2].attributes.state.text, "<fae_state_open>", "job 2 released")
    expectEqual(dialog.actButton.text, "<fae_button_claim>", "next step after release")
    dialog:onClickAct()
    dialog:onClickAct()
    expectEqual(dialog.actButton.text, "<fae_button_finish>", "next step while active")
    dialog:onClickAct()
    expectEqual(dialog.jobList.cells[2].attributes.state.text, "<fae_state_finished>", "job 2 finished")
    expectEqual(dialog.actButton.text, "<fae_button_act>", "fallback next step when finished")
    dialog:onClickAct()
    expectEqual(dialog.messageText.text, "<fae_reason_finished>", "finished refusal")
    dialog:onClickClear()
    expectEqual(#dialog.jobList.cells, 2, "one finished job cleared")
    expectEqual(dialog.jobList.cells[1].attributes.cargo.text, "Cargo1", "first remaining")
    expectEqual(dialog.jobList.cells[2].attributes.cargo.text, "Cargo3", "second remaining")
end)

case("add closes, asks, reopens", function()
    local world = newWorld()
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "dialog")
    dialog:onClickAdd()
    expectEqual(world.gui.current, nil, "closed before form")
    expectEqual(world.mod.state.view.open, false, "view closed during form")
    typeText(world, "Oats")
    typeText(world, "0")
    expectEqual(world.dialog.prompt, "<fae_reason_quantity> - <fae_field_quantity>", "refused answer prompt")
    typeText(world, "18.5")
    typeText(world, "Barn")
    local lastPrompt = assert(world.dialog, "destination prompt")
    world.dialog = nil
    lastPrompt.callback(lastPrompt.target, "Mill", true)
    expectEqual(world.gui.current, nil, "never reopened inside dialog callback")
    expectEqual(world.mod.state.view.open, false, "still closed inside callback")
    world.mod:draw()
    expectEqual(world.gui.current, dialog, "reopened from draw")
    expectEqual(world.mod.state.view.open, true, "view open again")
    expectEqual(#dialog.jobList.cells, 1, "added row shown")
    expectEqual(dialog.jobList.cells[1].attributes.cargo.text, "Oats", "added cargo")
end)

case("cancel reopens", function()
    local world = newWorld()
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "dialog")
    dialog:onClickAdd()
    typeText(world, "Rye")
    local prompt = assert(world.dialog, "quantity prompt")
    world.dialog = nil
    prompt.callback(prompt.target, "", false)
    expectEqual(world.gui.current, nil, "closed before draw")
    world.mod:draw()
    expectEqual(world.gui.current, dialog, "reopened from draw after cancel")
    expectEqual(world.mod.state.view.open, true, "view open after cancel")
    expectEqual(#dialog.jobList.cells, 0, "no job added")
end)

case("toggle does nothing while another menu is visible", function()
    local world = newWorld()
    start(world)
    world.failSave = true
    save(world)
    world.gui.otherVisible = true
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.gui.current, nil, "blocked by other menu")
    expectEqual(world.mod.state.view.open, false, "view stays closed")
    expectEqual(world.mod.state.notice ~= nil, true, "notice kept while blocked")
    world.gui.otherVisible = false
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.gui.current ~= nil, true, "opens once menu closes")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.gui.current ~= nil, true, "stays open while itself visible")
end)

case("loadProfiles false stops setup before creating or loading the dialog", function()
    local world = newWorld()
    world.profileResult = false
    local create, calls = Class, 0
    Class = function(...)
        calls = calls + 1
        return create(...)
    end
    start(world)
    expectEqual(#world.gui.loaded, 0, "loadGui calls after profile failure")
    expectEqual(calls, 0, "dialog classes created")
    expectEqual(world.mod.state.dialog, nil, "no menu")
    local path = "gui/FaeProfiles.xml"
    expectEqual(world.gui.profiles[1], MOD_DIRECTORY .. path, "profile load path")
    expectEqual(printed(world, "menu board unavailable (" .. path .. "), the text board is used"), 1, "profile path")
    expectEqual(#world.printed, 2, "board ready and one fallback line")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world):find("<fae_title>", 1, true) ~= nil, true, "text board opens")
end)

case("loadProfiles nil and true both allow the menu to open", function()
    for _, result in ipairs({ {}, { value = true } }) do -- bound: nil and true
        local world = newWorld()
        world.profileResult = result.value
        start(world)
        press(world, "FAE_BOARD_TOGGLE")
        expectEqual(#world.gui.loaded, 1, "dialog loaded")
        expectEqual(world.gui.currentName, DIALOG_NAME, "menu opened")
        expectEqual(printed(world, "the text board is used"), 0, "no fallback")
    end
end)

case("loadGui nil -> text board plus log line", function()
    local world = newWorld(nil, function(w) w.failLoadGui = true end)
    start(world)
    expectEqual(printed(world, "the text board is used"), 1, "fallback log line")
    expectEqual(printed(world, "gui/FaeBoardDialog.xml"), 1, "failed dialog named")
    expectEqual(printed(world, "FAE: menu board ready"), 0, "not ready")
    expectEqual(world.mod.state.dialog, nil, "no controller")
    addJob(world)
    press(world, "FAE_BOARD_ACT")
    local text = frame(world)
    local line = "Wheat | 12.5 | North -> South | <fae_state_claimed> | <fae_claimant_player>"
    expectEqual(string.find(text, line, 1, true) ~= nil, true, "fallback draws job line")
    expectEqual(world.drawn[1].x < 0.1, true, "left side")
    expectEqual(world.drawn[1].y > world.drawn[2].y, true, "lines go down")
end)

case("DialogElement missing -> text board plus log line", function()
    local world = newWorld(nil, noGui)
    start(world)
    expectEqual(printed(world, "FAE: DialogElement is missing in this game version, "), 1, "missing line")
    expectEqual(printed(world, "menu board unavailable (DialogElement), the text board is used"), 1, "fallback line")
    expectEqual(world.mod.state.dialog, nil, "no controller")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(string.find(frame(world), "<fae_title>", 1, true) ~= nil, true, "text board opens")
end)

--- Check one opening failure, the reason, the visible board and the next toggle.
local function expectOpenFallback(world, reason)
    local before = #world.printed
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.mod.state.dialog, nil, "controller cleared")
    expectEqual(world.gui.current, nil, "no menu left open")
    expectEqual(world.mod.state.view.open, true, "text board open")
    expectEqual(string.find(frame(world), "<fae_title>", 1, true) ~= nil, true, "text drawn")
    expectEqual(printed(world, "the text board is used"), 1, "fallback logged")
    expectEqual(printed(world, reason), 1, "reason logged")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "second toggle closes text board")
    expectEqual(#world.printed, before + 1, "one line across both toggles")
end

case("showDialog raises or returns nil after opening: text board takes over once", function()
    for _, raises in ipairs({ true, false }) do -- bound: raise and nil
        local world = newWorld()
        start(world)
        local show = g_gui.showDialog
        g_gui.showDialog = function(...)
            show(...)
            if raises then
                error("show broke")
            end
            return nil
        end
        expectOpenFallback(world, raises and "show broke" or DIALOG_NAME)
    end
end)

case("onCreate failure selects the text board before registration", function()
    local world = newWorld(nil, function(w) w.brokenList = true end)
    start(world)
    expectEqual(printed(world, "menu board ready"), 0, "no ready line")
    expectEqual(printed(world, "setDataSource"), 1, "creation error once")
    expectEqual(printed(world, "the text board is used"), 1, "fallback logged")
    expectEqual(world.mod.state.dialog, nil, "no dialog")
    expectEqual(#world.visibility, 0, "no hidden keys")
    expectEqual(frame(world), "", "starts closed")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(string.find(frame(world), "<fae_title>", 1, true) ~= nil, true, "text drawn")
end)

case("onOpen failure closes the shown menu before and after the opened hook", function()
    for _, method in ipairs({ "setDataSource", "reloadData" }) do -- bound: bind and refresh
        local world = newWorld()
        start(world)
        world.mod.state.dialog.jobList[method] = nil
        expectOpenFallback(world, method)
        expectEqual(world.gui.superClosed, 1, "dialog closed once")
    end
end)

case("fallback restores the latest hidden keys of each component", function()
    local world = newWorld()
    start(world)
    removeByTarget(world, world.component)
    world.gameRegister(world.component)
    local other = newComponent()
    g_inputBinding:beginActionEventsModification("VEHICLE")
    other:registerGlobalPlayerActionEvents()
    g_inputBinding:endActionEventsModification()
    local hidden = {}
    for index = 8, 21 do -- bound: last two sets of seven registrations
        local event = world.visibility[index]
        if not event.visible then
            hidden[event.id] = true
        end
    end
    world.visibility = {}
    g_gui.showDialog = function() return nil end
    expectOpenFallback(world, DIALOG_NAME)
    expectEqual(#world.visibility, 12, "six per component")
    for _, event in ipairs(world.visibility) do -- bound: twelve hidden actions
        expectEqual(hidden[event.id], true, "current hidden id " .. event.id)
        expectEqual(event.visible, true, "restored " .. event.id)
        hidden[event.id] = nil
    end
    expectEqual(next(hidden), nil, "all restored")
end)

case("missing or raising key help cannot interrupt fallback", function()
    for _, raises in ipairs({ false, true }) do -- bound: missing and raising method
        local world = newWorld()
        start(world)
        local change = g_inputBinding.setActionEventTextVisibility
        world.visibility = {}
        g_inputBinding.setActionEventTextVisibility = raises and function(self, id, visible)
            if id == "event-2" then
                error("one bad event")
            end
            change(self, id, visible)
        end or nil
        g_gui.showDialog = function() return nil end
        press(world, "FAE_BOARD_TOGGLE")
        expectEqual(world.mod.state.view.open, true, "fallback open")
        expectEqual(printed(world, "FAE_BOARD_TOGGLE failed"), 0, "failure contained")
        expectEqual(printed(world, raises and "one bad event" or "setActionEventTextVisibility is missing"),
            1, "key help error reported")
        expectEqual(#world.visibility, raises and 5 or 0, "other keys still restored")
    end
end)

case("second loadMap", function()
    local world = newWorld()
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.gui.current ~= nil, true, "open in first map")
    world.mod:deleteMap()
    expectEqual(world.gui.current, nil, "closed by deleteMap")
    expectEqual(world.mod.state, nil, "state dropped")
    world.mod:loadMap("map")
    seedJobs(world, 1)
    press(world, "FAE_BOARD_TOGGLE")
    local secondDialog = assert(world.gui.current, "dialog in second map")
    secondDialog:onClickAct()
    expectEqual(secondDialog.jobList.cells[1].attributes.state.text, "<fae_state_claimed>", "acted once")
end)

case("close through back sets view.open false", function()
    local world = newWorld()
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(world.mod.state.view.open, true, "open")
    world.gui.current:onClickBack()
    expectEqual(world.gui.current, nil, "dialog closed")
    expectEqual(world.gui.superClosed, 1, "super onClose")
    expectEqual(world.mod.state.view.open, false, "view.open false")
end)

--- Open a board with a failed save notice, optionally forcing the opening to fall back to text.
local function openAfterFailedSave(fallback)
    local world = newWorld()
    start(world)
    seedJobs(world, 1)
    world.failSave = true
    save(world)
    world.failSave = false
    if fallback then
        g_gui.showDialog = function() return nil end
    end
    press(world, "FAE_BOARD_TOGGLE")
    if not fallback then
        expectEqual(world.gui.current.messageText.text, NOT_SAVED, "warning on open")
    end
    return world
end

case("a good save clears the warning and refreshes only the open menu", function()
    local world = openAfterFailedSave()
    local dialog = world.gui.current
    local refresh, calls = dialog.refresh, 0
    dialog.refresh = function(self)
        calls = calls + 1
        refresh(self)
    end
    save(world)
    expectEqual(dialog.messageText.text, "", "warning cleared in open menu")
    expectEqual(world.mod.state.view.message, nil, "warning cleared on view")
    expectEqual(calls, 1, "one refresh")
    dialog:onClickBack()
    save(world)
    expectEqual(calls, 1, "no refresh while closed")
end)

case("a good save keeps the refusal that replaced the warning", function()
    local world = openAfterFailedSave()
    local dialog = world.gui.current
    dialog:onClickRelease()
    expectEqual(dialog.messageText.text, "<fae_reason_not_held>", "refusal shown")
    save(world)
    expectEqual(world.mod.state.view.message, "fae_reason_not_held", "refusal kept on view")
    expectEqual(dialog.messageText.text, "<fae_reason_not_held>", "refusal still shown")
end)

case("a good save keeps an add refusal passed back when the menu reopens", function()
    local world = newWorld(nil, function() TextInputDialog = nil end)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    world.gui.current:onClickAdd()
    world.mod:draw()
    expectEqual(world.gui.current.messageText.text, "<fae_reason_no_dialog>", "refusal on reopen")
    save(world)
    expectEqual(world.gui.current.messageText.text, "<fae_reason_no_dialog>", "refusal after save")
end)

case("a second failed save keeps the warning in the open menu", function()
    local world = openAfterFailedSave()
    world.failSave = true
    save(world)
    expectEqual(world.mod.state.notice, "fae_notice_not_saved", "pending warning")
    expectEqual(world.mod.state.view.message, "fae_notice_not_saved", "warning on view")
    expectEqual(world.gui.current.messageText.text, NOT_SAVED, "warning still shown")
end)

case("a refresh error cannot turn a good save into a failed save", function()
    local world = openAfterFailedSave()
    local before = #world.printed
    world.gui.current.refresh = function() error("refresh broke", 0) end
    save(world)
    expectEqual(world.mod.state.notice, nil, "save succeeded")
    expectEqual(world.files[PATH] ~= nil, true, "board file written")
    expectEqual(#world.printed, before + 1, "one refresh error")
    expectEqual(printed(world, "FAE: refreshing the menu board failed: refresh broke"), 1, "guarded refresh")
end)

case("a good save clears the warning on the text board after a failed opening", function()
    local world = openAfterFailedSave(true)
    expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, "warning on text board")
    save(world)
    local text = frame(world)
    expectEqual(text:find("<fae_title>", 1, true) ~= nil, true, "text board still open")
    expectEqual(text:find(NOT_SAVED, 1, true), nil, "warning cleared on text board")
end)

case("damaged board file notice visible in the dialog", function()
    local files = twiceSaved()
    files[PATH] = {}
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), FROM_PREVIOUS, "notice on screen while closed")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "no text rows while dialog is open")
    expectEqual(world.gui.current.messageText.text, FROM_PREVIOUS, "notice visible in dialog")
    world.gui.current:onClickBack()
    expectEqual(frame(world), "", "dismissed after opening")
end)

case("selection change updates the act label without reloading or changing the board", function()
    local realRows, rowsCalls = View.rows, 0
    View.rows = function(...)
        rowsCalls = rowsCalls + 1
        return realRows(...)
    end
    local ok, problem = pcall(function()
        local world = newWorld()
        start(world)
        seedJobs(world, 2)
        local board = world.mod.state.view.board
        assert(Board.claim(board, "job-1", "player"))
        local epoch = assert(Board.claim(board, "job-2", "player"))
        assert(Board.start(board, "job-2", "player", epoch))
        local snapshot = assert(Board.fromRecords(Board.toRecords(board)))
        press(world, "FAE_BOARD_TOGGLE")
        local dialog = assert(world.gui.current, "dialog")
        expectEqual(dialog.actButton.text, "<fae_button_start>", "claimed label")
        expectEqual(rowsCalls, 1, "rows called once on open")
        dialog.jobList:selectIndex(2)
        expectEqual(dialog.actButton.text, "<fae_button_finish>", "active label")
        expectEqual(rowsCalls, 1, "rows hook not called again")
        expectEqual(FaeBoardSave.matches(snapshot, board), true, "board records equal")
        dialog.jobList:selectIndex(3)
        expectEqual(dialog.actButton.text, "<fae_button_act>", "index beyond the list")
        expectEqual(rowsCalls, 1, "rows hook still not called")
        expectEqual(FaeBoardSave.matches(snapshot, board), true, "board unchanged beyond list")
        expectEqual(printed(world, " failed: "), 0, "no guarded failure")
        local empty = newWorld()
        start(empty)
        press(empty, "FAE_BOARD_TOGGLE")
        local emptyDialog = assert(empty.gui.current, "empty dialog")
        emptyDialog.actButton.text = "unchanged"
        emptyDialog.jobList:selectIndex(1)
        expectEqual(emptyDialog.actButton.text, "unchanged", "empty list keeps label")
    end)
    View.rows = realRows
    if not ok then
        error(problem, 0)
    end
end)

case("titles of both boards use singular for one job and plural for zero and two", function()
    local expected = {
        { 0, "0 <fae_jobs>" },
        { 1, "1 <fae_job>" },
        { 2, "2 <fae_jobs>" },
    }
    for _, row in ipairs(expected) do -- bound: three job counts
        local menuWorld = newWorld()
        start(menuWorld)
        seedJobs(menuWorld, row[1])
        press(menuWorld, "FAE_BOARD_TOGGLE")
        expectEqual(menuWorld.gui.current.dialogTitle.text, "<fae_dialog_title> - " .. row[2],
            "dialog title " .. row[1])
        local textWorld = newWorld(nil, noGui)
        start(textWorld)
        seedJobs(textWorld, row[1])
        press(textWorld, "FAE_BOARD_TOGGLE")
        frame(textWorld)
        expectEqual(textWorld.drawn[1].text, "<fae_title> - " .. row[2], "text title " .. row[1])
    end
end)

local ACTION_ORDER = {
    "FAE_BOARD_TOGGLE", "FAE_BOARD_UP", "FAE_BOARD_DOWN",
    "FAE_BOARD_ACT", "FAE_BOARD_RELEASE", "FAE_BOARD_ADD", "FAE_BOARD_CLEAR",
}

case("key help shows only the open key when the menu dialog is in use", function()
    local ids, allTrue = {}, {}
    for index, action in ipairs(ACTION_ORDER) do -- bound: seven actions
        ids[action] = "id-" .. index
        allTrue[action] = true
    end
    local world = newWorld(nil, function(w) w.eventIds, w.registered = copy(ids), copy(allTrue) end)
    start(world)
    expectEqual(#world.visibility, 7, "seven visibility calls")
    for index, action in ipairs(ACTION_ORDER) do -- bound: seven actions
        expectEqual(world.visibility[index].id, "id-" .. index, action .. " id")
        expectEqual(world.visibility[index].visible, action == "FAE_BOARD_TOGGLE", action .. " visible")
    end
    dofile(modPath)
    world.mod:deleteMap()
    world.visibility = {}
    world.mod:loadMap("map")
    world.gameRegister(newComponent())
    expectEqual(#world.visibility, 7, "second load visibility calls")
    expectEqual(world.visibility[1].visible, true, "second load toggle visible")
    expectEqual(world.visibility[7].visible, false, "second load clear hidden")
    local noMethod = newWorld(nil, function() g_inputBinding.setActionEventTextVisibility = nil end)
    start(noMethod)
    noMethod.gameRegister(newComponent())
    expectEqual(printed(noMethod,
        "FAE: g_inputBinding.setActionEventTextVisibility is missing in this game version, "), 1, "missing once")
    press(noMethod, "FAE_BOARD_TOGGLE")
    expectEqual(noMethod.gui.current ~= nil, true, "keys still work")
    local badKey = newWorld(nil, function(w)
        w.eventIds = copy(ids)
        w.eventIds.FAE_BOARD_UP = false
        w.registered = { FAE_BOARD_ADD = false, FAE_BOARD_TOGGLE = true }
    end)
    start(badKey)
    expectEqual(printed(badKey, REFUSED), 1, "first value false logged")
    expectEqual(#badKey.visibility, 5, "false and nil id skipped")
    local textWorld = newWorld(nil, noGui)
    start(textWorld)
    expectEqual(#textWorld.visibility, 0, "text board makes no visibility call")
end)

case("key help hides other keys when no board view is loaded", function()
    local ids, allTrue = {}, {}
    for index, action in ipairs(ACTION_ORDER) do -- bound: seven actions
        ids[action] = "id-" .. index
        allTrue[action] = true
    end
    local files = twiceSaved()
    files[PATH], files[PREVIOUS] = {}, {}
    local refusedWorld = newWorld(files, function(w) w.eventIds, w.registered = copy(ids), copy(allTrue) end)
    start(refusedWorld)
    expectEqual(refusedWorld.mod.state.view, nil, "no view after refused load")
    expectEqual(refusedWorld.mod.state.dialog, nil, "no dialog after refused load")
    expectEqual(#refusedWorld.visibility, 7, "refused load seven visibility calls")
    for index, action in ipairs(ACTION_ORDER) do -- bound: seven actions
        expectEqual(refusedWorld.visibility[index].id, "id-" .. index, "refused " .. action .. " id")
        expectEqual(refusedWorld.visibility[index].visible, action == "FAE_BOARD_TOGGLE",
            "refused " .. action .. " visible")
    end
    refusedWorld.mod:deleteMap()
    refusedWorld.visibility = {}
    refusedWorld.gameRegister(newComponent())
    expectEqual(refusedWorld.mod.state, nil, "nil state after deleteMap")
    expectEqual(#refusedWorld.visibility, 7, "nil state seven visibility calls")
    for index, action in ipairs(ACTION_ORDER) do -- bound: seven actions
        expectEqual(refusedWorld.visibility[index].visible, action == "FAE_BOARD_TOGGLE",
            "nil state " .. action .. " visible")
    end
end)

case("unread board toggle hides and shows the notice again while keeping the board off", function()
    local files = savedFiles()
    files[PATH]["faeJobBoard#formatVersion"] = 2
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "shown after load")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "hidden on first press")
    expectEqual(world.mod.state.view, nil, "no view on first press")
    expectEqual(world.gui.current, nil, "no dialog on first press")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), NOT_LOADED, "shown on second press")
    save(world)
    expectEqual(frame(world), NOT_LOADED, "save attempt keeps the text")
    expectEqual(files[PATH]["faeJobBoard#formatVersion"], 2, "damaged file untouched")
    press(world, "FAE_BOARD_TOGGLE")
    expectEqual(frame(world), "", "hidden on third press")
    expectEqual(world.mod.state.view, nil, "board stays off")
    local blank = newWorld()
    blank.gameRegister(newComponent())
    blank.mod.state = {}
    press(blank, "FAE_BOARD_TOGGLE")
    expectEqual(frame(blank), "", "no invented notice")
    local other = newWorld(nil, noGui)
    start(other)
    other.failSave = true
    save(other)
    expectEqual(frame(other), NOT_SAVED, "other notice shown")
    press(other, "FAE_BOARD_TOGGLE")
    press(other, "FAE_BOARD_TOGGLE")
    expectEqual(frame(other), "", "other notice stays hidden")
end)

--- Clear every file under `folder` from `files`, or move each file under `source` to `folder` when `source` is
-- given.
local function moveFolder(files, folder, source)
    local paths = {}
    for path in pairs(files) do -- bound: files in world
        paths[#paths + 1] = path
    end
    local targetPrefix = folder .. "/"
    for _, path in ipairs(paths) do -- bound: files in world
        if string.sub(path, 1, #targetPrefix) == targetPrefix then
            files[path] = nil
        end
    end
    if source == nil then
        return
    end
    local sourcePrefix = source .. "/"
    for _, path in ipairs(paths) do -- bound: files in world
        if string.sub(path, 1, #sourcePrefix) == sourcePrefix then
            files[folder .. string.sub(path, #source + 1)] = files[path]
            files[path] = nil
        end
    end
end

--- Save through a new empty folder, then move the career folder's old files to backup and put the new folder's files
-- in place of the career folder unless the game's save itself failed or stopped.
local function swapSave(world, targetDirectory)
    local career = targetDirectory or DIRECTORY
    moveFolder(world.files, TEMP_DIRECTORY)
    FSCareerMissionInfo.saveToXMLFile({ savegameDirectory = TEMP_DIRECTORY })
    if world.stopSave or (world.failSave and world.only == nil) then
        return
    end
    moveFolder(world.files, BACKUP_DIRECTORY, career)
    moveFolder(world.files, career, TEMP_DIRECTORY)
end

--- Report whether two flat tables exist and hold the exact same key-value pairs.
local function sameTable(left, right)
    if type(left) ~= "table" or type(right) ~= "table" then
        return false
    end
    for key, value in pairs(left) do -- bound: keys of left
        if right[key] ~= value then
            return false
        end
    end
    for key, value in pairs(right) do -- bound: keys of right
        if left[key] ~= value then
            return false
        end
    end
    return true
end

--- Return the XML map of a valid saved board holding one open job with `cargo`.
local function boardFileWith(cargo)
    local board = Board.new()
    assert(Board.add(board, { id = "job-1", cargo = cargo, quantity = 9, source = "A", destination = "B" }))
    local values = {}
    local function set(path, value) values[path] = value end
    assert(FaeBoardSave.write(board, { setString = set, setInt = set }))
    return values
end

--- Return a world that completed two swap saves: one job in the second file and two jobs in the board file.
local function twiceSwapped()
    local world = newWorld()
    start(world)
    addJob(world)
    closeBoard(world)
    swapSave(world)
    addAnother(world)
    swapSave(world)
    return world
end

case("two swap saves with different jobs: second file holds the first board, board file the second", function()
    local world = twiceSwapped()
    expectEqual(jobs(world.files, PREVIOUS), 1, "second file count")
    expectEqual(jobs(world.files, PATH), 2, "board file count")
    expectEqual(world.files[PREVIOUS]["faeJobBoard.jobs.job(0)#cargo"], "Wheat", "first board cargo")
    expectEqual(world.files[PREVIOUS]["faeJobBoard.jobs.job(1)#cargo"], nil, "first board has one job")
    expectEqual(world.files[PATH]["faeJobBoard.jobs.job(0)#cargo"], "Wheat", "second board first cargo")
    expectEqual(world.files[PATH]["faeJobBoard.jobs.job(1)#cargo"], "Barley", "second board second cargo")
    noLeak(world)
end)

case("first save of a new career: board file only", function()
    local empty = newWorld()
    start(empty)
    swapSave(empty)
    expectEqual(jobs(empty.files, PATH), 0, "empty board file")
    expectEqual(empty.files[PREVIOUS], nil, "no second file on empty career")
    expectEqual(printed(empty, "earlier board"), 0, "no second file line on empty career")
    expectEqual(frame(empty), "", "no notice on empty career")
    noLeak(empty)
    local withJob = newWorld()
    start(withJob)
    addJob(withJob)
    closeBoard(withJob)
    swapSave(withJob)
    expectEqual(jobs(withJob.files, PATH), 1, "one-job board file")
    expectEqual(withJob.files[PREVIOUS], nil, "no second file on first save")
    expectEqual(printed(withJob, "earlier board"), 0, "no second file line")
    expectEqual(frame(withJob), "", "no notice")
    noLeak(withJob)
end)

case("load, change a job, save: second file holds the board as loaded, not the changed one", function()
    local seed = newWorld()
    start(seed)
    addJob(seed)
    closeBoard(seed)
    swapSave(seed)
    local world = newWorld(seed.files)
    start(world)
    press(world, "FAE_BOARD_TOGGLE")
    world.gui.current:onClickAct()
    addAnother(world)
    swapSave(world)
    expectEqual(jobs(world.files, PREVIOUS), 1, "second file count as loaded")
    expectEqual(world.files[PREVIOUS]["faeJobBoard.jobs.job(0)#state"], "open", "second file job state as loaded")
    expectEqual(jobs(world.files, PATH), 2, "board file count after change")
    expectEqual(world.files[PATH]["faeJobBoard.jobs.job(0)#state"], "claimed", "board file job state changed")
    press(world, "FAE_BOARD_TOGGLE")
    world.gui.current.jobList:selectIndex(2)
    world.gui.current:onClickAct()
    closeBoard(world)
    swapSave(world)
    expectEqual(world.files[PREVIOUS]["faeJobBoard.jobs.job(1)#state"], "open", "stored after save stays separate")
    expectEqual(world.files[PATH]["faeJobBoard.jobs.job(1)#state"], "claimed", "board file reflects second change")
    noLeak(world)
end)

case("board file damaged after two saves: load gives the board before, with the notice; next swap save writes both",
    function()
        local saved = twiceSwapped()
        saved.files[PATH] = {}
        local world = newWorld(saved.files)
        start(world)
        expectEqual(printed(world, "FAE: job board ready, 1 jobs"), 1, "loaded from second file")
        expectEqual(printed(world, "loaded from " .. PREVIOUS), 1, "named second file")
        expectEqual(frame(world), FROM_PREVIOUS, "recovery notice")
        addAnother(world)
        swapSave(world)
        expectEqual(jobs(world.files, PREVIOUS), 1, "second file holds recovered board")
        expectEqual(jobs(world.files, PATH), 2, "board file holds updated live board")
        expectEqual(frame(world), "", "notice cleared after save")
        noLeak(world)
    end)

case("second file fails in a new folder: board saved, one line, stored still usable at the next save", function()
    local faults = {
        { false, nil, "the XML document could not be saved" },
        { true, function(files) files[TEMP_PREVIOUS] = {} end, "cannot be read" },
        { "raise", nil, "write broke" },
    }
    for index, fault in ipairs(faults) do -- bound: three faults
        local world = newWorld()
        start(world)
        addJob(world)
        closeBoard(world)
        swapSave(world)
        addAnother(world)
        local broken = breakWrites(world, TEMP_PREVIOUS, 1, 1, fault[1], fault[2])
        swapSave(world)
        broken.restore()
        expectEqual(jobs(world.files, PATH), 2, index .. " board saved despite second file failure")
        expectEqual(printed(world, "FAE: the earlier board was not kept in " .. TEMP_PREVIOUS), 1, index .. " line")
        expectEqual(printed(world, fault[3]), 1, index .. " reason")
        expectEqual(printed(world, "the board was not saved"), 0, index .. " not reported as unsaved")
        expectEqual(frame(world), "", index .. " no notice")
        addAnother(world)
        swapSave(world)
        expectEqual(jobs(world.files, PREVIOUS), 2, index .. " stored usable at next save")
        expectEqual(jobs(world.files, PATH), 3, index .. " third board saved")
        noLeak(world)
    end
end)

case("board file fails in a new folder: notice, next swap save writes the second file from the last good board",
    function()
        local faults = {
            { false, nil },
            { true, function(files) DAMAGED[1][2](files, TEMP_PATH) end },
        }
        for index, fault in ipairs(faults) do -- bound: two faults
            local world = newWorld()
            start(world)
            addJob(world)
            closeBoard(world)
            swapSave(world)
            addAnother(world)
            local broken = breakWrites(world, TEMP_PATH, 1, 1, fault[1], fault[2])
            swapSave(world)
            broken.restore()
            expectEqual(frame(world), NOT_SAVED, index .. " not saved notice")
            expectEqual(printed(world, "FAE: the board was not saved to " .. TEMP_PATH), 1, index .. " failure line")
            addAnother(world)
            swapSave(world)
            expectEqual(jobs(world.files, PREVIOUS), 1, index .. " second file from last good board")
            expectEqual(jobs(world.files, PATH), 3, index .. " board file has live board")
            expectEqual(frame(world), "", index .. " notice cleared")
            noLeak(world)
        end
    end)

case("241 case 1: save into a slot of another game: no job of that game in either file", function()
    local otherSlot = "/other"
    local otherMain = otherSlot .. "/faeJobBoard.xml"
    local otherPrev = otherSlot .. "/faeJobBoardPrevious.xml"
    local fresh = newWorld()
    fresh.files[otherMain] = boardFileWith("Corn")
    fresh.files[otherPrev] = boardFileWith("Oats")
    start(fresh)
    addJob(fresh)
    closeBoard(fresh)
    swapSave(fresh, otherSlot)
    expectEqual(fresh.files[otherPrev], nil, "fresh career leaves no second file")
    expectEqual(fresh.files[otherMain]["faeJobBoard.jobs.job(0)#cargo"], "Wheat", "fresh career board file")
    local ongoing = newWorld()
    start(ongoing)
    addJob(ongoing)
    closeBoard(ongoing)
    swapSave(ongoing)
    addAnother(ongoing)
    ongoing.files[otherMain] = boardFileWith("Corn")
    ongoing.files[otherPrev] = boardFileWith("Oats")
    swapSave(ongoing, otherSlot)
    expectEqual(ongoing.files[otherPrev]["faeJobBoard.jobs.job(0)#cargo"], "Wheat", "second file has own game only")
    expectEqual(jobs(ongoing.files, otherPrev), 1, "second file count")
    expectEqual(ongoing.files[otherMain]["faeJobBoard.jobs.job(0)#cargo"], "Wheat", "board file first job")
    expectEqual(ongoing.files[otherMain]["faeJobBoard.jobs.job(1)#cargo"], "Barley", "board file second job")
    noLeak(ongoing)
end)

case("241 case 3: save stops after the second file: career folder unchanged", function()
    local world = twiceSwapped()
    local beforeMain = copy(world.files[PATH])
    local beforePrev = copy(world.files[PREVIOUS])
    addAnother(world)
    local goodCreate = createXMLFile
    createXMLFile = function(name, path, root)
        if path == TEMP_PATH then
            world.stopSave = true
            return 0
        end
        return goodCreate(name, path, root)
    end
    swapSave(world)
    createXMLFile = goodCreate
    expectEqual(jobs(world.files, TEMP_PREVIOUS), 2, "second file written in temp folder")
    expectEqual(world.files[TEMP_PATH], nil, "board file not written before stop")
    expectEqual(sameTable(world.files[PATH], beforeMain), true, "career board file unchanged")
    expectEqual(sameTable(world.files[PREVIOUS], beforePrev), true, "career second file unchanged")
    noLeak(world)
end)

case("241 case 4: every write of one save fails: career folder unchanged, next good save writes both files",
    function()
        local world = twiceSwapped()
        local beforeMain = copy(world.files[PATH])
        local beforePrev = copy(world.files[PREVIOUS])
        addAnother(world)
        world.failSave = true
        swapSave(world)
        expectEqual(frame(world), NOT_SAVED, "failed save notice")
        expectEqual(sameTable(world.files[PATH], beforeMain), true, "career board file unchanged")
        expectEqual(sameTable(world.files[PREVIOUS], beforePrev), true, "career second file unchanged")
        world.failSave = false
        swapSave(world)
        expectEqual(jobs(world.files, PREVIOUS), 2, "next save second file")
        expectEqual(jobs(world.files, PATH), 3, "next save board file")
        expectEqual(frame(world), "", "notice cleared")
        noLeak(world)
    end)

case("unread board, swap save: both files carried byte for byte; next load refuses again with the notice",
    function()
        local setups = {
            function(files)
                files[PATH] = { raw = "corrupt-main-bytes" }
                files[PREVIOUS] = { raw = "corrupt-previous-bytes" }
            end,
            function(files) files[PATH]["faeJobBoard#formatVersion"] = 2 end,
        }
        for index, prepare in ipairs(setups) do -- bound: two refused setups
            local files = twiceSaved()
            prepare(files)
            local beforeMain, beforePrev = copy(files[PATH]), copy(files[PREVIOUS])
            local world = newWorld(files)
            start(world)
            expectEqual(frame(world), NOT_LOADED, index .. " refused at load")
            press(world, "FAE_BOARD_TOGGLE")
            swapSave(world)
            expectEqual(frame(world), NOT_LOADED, index .. " notice stays NOT_LOADED")
            expectEqual(sameTable(world.files[PATH], beforeMain), true, index .. " board file byte for byte")
            expectEqual(sameTable(world.files[PREVIOUS], beforePrev), true, index .. " second file byte for byte")
            expectEqual(printed(world, "was not carried"), 0, index .. " no carry failure")
            local again = newWorld(world.files)
            start(again)
            expectEqual(frame(again), NOT_LOADED, index .. " next load refuses again")
            expectEqual(printed(again, "job board ready"), 0, index .. " next load starts no board")
            noLeak(again)
        end
    end)

local UNREAD = "/profile/modSettings/FS25_FAE/unread/save/"
local KEPT = UNREAD .. "faeJobBoard.xml"
local KEPT_PREVIOUS = UNREAD .. "faeJobBoardPrevious.xml"

--- Supply a profile path and record the folders requested from the game.
local function profile(world)
    world.folders = {}
    getUserProfileAppPath = function() return "/profile/" end
    createFolder = function(path)
        world.folders[#world.folders + 1] = string.gsub(path, "/$", "")
    end
end

case("two unread files survive a failed carry and the next folder swap", function()
    local main, earlier = { raw = "bad\000main" }, { raw = "bad\000previous" }
    local world = newWorld({ [PATH] = copy(main), [PREVIOUS] = copy(earlier) }, profile)
    start(world)
    local working = copyFile
    copyFile = function() error("first save failed") end
    swapSave(world)
    expectEqual(world.files[PATH], nil, "first swap lost main")
    expectEqual(world.files[PREVIOUS], nil, "first swap lost previous")
    expectEqual(sameTable(world.files[BACKUP_DIRECTORY .. "/faeJobBoard.xml"], main), true, "original intact")
    copyFile = working
    swapSave(world)
    expectEqual(sameTable(world.files[PATH], main), true, "second swap restored main bytes")
    expectEqual(sameTable(world.files[PREVIOUS], earlier), true, "second swap restored previous bytes")
    expectEqual(sameTable(world.files[KEPT], main), true, "main copy intact")
    expectEqual(sameTable(world.files[KEPT_PREVIOUS], earlier), true, "previous copy intact")
    expectEqual(frame(world), NOT_LOADED, "never loaded as a board")
    expectEqual(printed(world, "was not carried"), 2, "one failure per file")
    expectEqual(table.concat(world.folders, " "), "/profile/modSettings /profile/modSettings/FS25_FAE "
        .. "/profile/modSettings/FS25_FAE/unread /profile/modSettings/FS25_FAE/unread/save", "all levels once")
    world.files[PATH].raw = "changed"
    swapSave(world)
    expectEqual(world.files[PATH].raw, "changed", "loaded file takes priority")
    expectEqual(world.files[KEPT].raw, main.raw, "kept copy unchanged")
end)

case("failed carry from the kept copy names that copy", function()
    local world = newWorld({ [PATH] = { raw = "unread" } }, profile)
    start(world)
    copyFile = function() return false end
    swapSave(world)
    swapSave(world)
    expectEqual(printed(world, KEPT .. " was not carried"), 1, "second failure names kept file")
    expectEqual(world.files[KEPT].raw, "unread", "named source still present")
    expectEqual(printed(world, "savegameBackup still has it"), 1, "only true for first swap")
end)

case("missing profile logs once and the loaded folder still supplies the carry", function()
    local world = newWorld({ [PATH] = { raw = "one" }, [PREVIOUS] = { raw = "two" } })
    start(world)
    expectEqual(printed(world, "getUserProfileAppPath is missing"), 1, "missing profile reported")
    swapSave(world)
    expectEqual(world.files[PATH].raw, "one", "main carried")
    expectEqual(world.files[PREVIOUS].raw, "two", "second carried")
    expectEqual(frame(world), NOT_LOADED, "refusal unchanged")
end)

case("a stale profile file cannot supply a new session after a failed copy", function()
    local world = newWorld({ [PATH] = { raw = "stale" } }, profile)
    start(world)
    world.mod:deleteMap()
    world.files[PATH] = { raw = "new" }
    world.printed = {}
    local working = copyFile
    copyFile = function() end
    start(world)
    local atLoad = #world.printed
    swapSave(world)
    copyFile = working
    swapSave(world)
    expectEqual(world.files[PATH], nil, "stale bytes not carried")
    expectEqual(world.files[KEPT].raw, "stale", "old copy left alone")
    expectEqual(frame(world), NOT_LOADED, "no board loaded")
    expectEqual(atLoad, 2, "one copy error plus refusal")
end)

case("a fresh copy beside an old one supplies only the new bytes", function()
    local world = newWorld({ [PATH] = { raw = "new" }, [KEPT] = { raw = "old" } }, profile)
    start(world)
    world.files[PATH] = nil
    swapSave(world)
    expectEqual(world.files[PATH].raw, "new", "current bytes restored")
    expectEqual(world.files[KEPT].raw, "old", "old copy unchanged")
    expectEqual(world.files[KEPT .. ".2"].raw, "new", "new copy unchanged")
end)

case("missing or failed folder creation leaves normal carry available", function()
    local faults = {
        function() createFolder = nil end,
        function() createFolder = function() return false end end,
        function() createFolder = function() error("folder denied") end end,
    }
    for _, fault in ipairs(faults) do -- bound: three folder faults
        local world = newWorld({ [PATH] = { raw = "one" } }, profile)
        fault()
        start(world)
        expectEqual(#world.printed, 2, "one folder error plus refusal")
        expectEqual(world.files[KEPT], nil, "no profile copy")
        swapSave(world)
        expectEqual(world.files[PATH].raw, "one", "original carried")
        expectEqual(frame(world), NOT_LOADED, "refusal unchanged")
    end
end)

case("profile failure on one file leaves the other available for the next save", function()
    local world = newWorld({ [PATH] = { raw = "a" }, [PREVIOUS] = { raw = "b" } }, profile)
    local working = copyFile
    copyFile = function(source, target, overwrite)
        if source == PATH then
            error("main copy denied")
        end
        working(source, target, overwrite)
    end
    start(world)
    expectEqual(printed(world, "main copy denied"), 1, "one error")
    expectEqual(printed(world, LEAVE_HINT), 1, "normal refusal")
    copyFile = function() end
    swapSave(world)
    copyFile = working
    swapSave(world)
    expectEqual(world.files[PATH], nil, "main unavailable")
    expectEqual(world.files[PREVIOUS].raw, "b", "second kept independently")
end)

case("copyFile missing, raising, doing nothing: one line each, nothing raised", function()
    local faults = {
        { "missing", function() copyFile = nil end },
        { "raising", function() copyFile = function() error("copy broke") end end },
        { "doing nothing", function() copyFile = function() return true end end },
    }
    for _, entry in ipairs(faults) do -- bound: three copyFile faults
        local label = entry[1]
        local files = savedFiles()
        files[PATH]["faeJobBoard#formatVersion"] = 2
        local world = newWorld(files, entry[2])
        start(world)
        swapSave(world)
        expectEqual(printed(world, "saving the job board failed"), 0, label .. " nothing raised")
        expectEqual(frame(world), NOT_LOADED, label .. " notice stays NOT_LOADED")
        expectEqual(world.files[PATH], nil, label .. " no rewritten fallback file")
        expectEqual(world.files[BACKUP_DIRECTORY .. "/faeJobBoard.xml"] ~= nil, true, label .. " backup has file")
        expectEqual(printed(world, PATH .. " was not carried"), 1, label .. " one line naming source")
        expectEqual(printed(world, "savegameBackup"), 1, label .. " names savegameBackup")
        if label == "missing" then
            expectEqual(printed(world, "FAE: copyFile is missing in this game version, "), 1, "missing reported")
        elseif label == "raising" then
            expectEqual(printed(world, "copy broke"), 1, "raise reason logged")
        end
        noLeak(world)
    end
end)

case("same directory as loaded: copyFile not called", function()
    local calls = 0
    local files = twiceSaved()
    files[PATH]["faeJobBoard#formatVersion"] = 2
    local world = newWorld(files, function(w)
        local realCopy = copyFile
        copyFile = function(...)
            calls = calls + 1
            return realCopy(...)
        end
        w.files["/other/faeJobBoard.xml"] = { kept = "already-there" }
    end)
    start(world)
    save(world)
    expectEqual(calls, 0, "same folder with files there")
    world.files[PATH], world.files[PREVIOUS] = nil, nil
    save(world)
    expectEqual(calls, 0, "same folder after files moved away")
    expectEqual(printed(world, "was not carried"), 0, "no carry error for same folder")
    expectEqual(frame(world), NOT_LOADED, "notice stays NOT_LOADED")
    world.files[PREVIOUS] = { raw = "second-file" }
    FSCareerMissionInfo.saveToXMLFile({ savegameDirectory = "/other" })
    expectEqual(calls, 1, "different folder skips file already held there")
    expectEqual(world.files["/other/faeJobBoard.xml"].kept, "already-there", "target file untouched")
    expectEqual(world.files["/other/faeJobBoardPrevious.xml"].raw, "second-file", "absent file carried")
end)

Spec.run()

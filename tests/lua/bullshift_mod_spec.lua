-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/BullShiftMod.lua and lua/bullshift/BoardDialog.lua, run outside the game against stubbed globals.
-- Two mod environments exchange registered events through queued byte counts and strings.
-- usage: lua5.1 bullshift_mod_spec.lua <JobLifecycle.lua> <JobBoard.lua> <Receipts.lua> <BoardSave.lua>
--        <SharedBoard.lua> <BoardView.lua> <BoardEvents.lua> <BoardDialog.lua> <BullShiftMod.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
dofile(arg[4])
dofile(arg[5])
local View = dofile(arg[6])
local Events = dofile(arg[7])
dofile(arg[8])
local modPath = arg[9]
assert(loadfile(modPath))
local specDir = string.match(arg[0], "^(.*)[/\\]") or "."
local Spec = dofile(specDir .. "/spec_harness.lua")
local expectEqual = Spec.expectEqual
local realPrint = print

local DIRECTORY = "/save"
local TEMP_DIRECTORY = "/tempsavegame"
local BACKUP_DIRECTORY = "/savegameBackup"
local MOD_DIRECTORY = "/mod/"
local DIALOG_NAME = "BullShiftBoardDialog"
local PATH = DIRECTORY .. "/bullshiftJobBoard.xml"
local PREVIOUS = DIRECTORY .. "/bullshiftJobBoardPrevious.xml"
local TEMP_PATH = TEMP_DIRECTORY .. "/bullshiftJobBoard.xml"
local TEMP_PREVIOUS = TEMP_DIRECTORY .. "/bullshiftJobBoardPrevious.xml"
local LEAVE_HINT = "; the job board and saving are off; "
    .. "a career save carries the file over unchanged; back it up before you repair or remove it"

--- Read the shipped BullShiftBoardDialog.xml once so the GUI stub binds the real element ids and cell attributes.
local function readDialogLayout()
    local handle = assert(io.open(specDir .. "/../../mod/gui/BullShiftBoardDialog.xml", "r"))
    local raw = assert(handle:read("*a"))
    handle:close()
    local clean = string.gsub(raw, "<!%-%-.-%-%->", "")
    local controls, columns = {}, {}
    for tag, attrs in string.gmatch(clean, "<(%w+)([^>]*)>") do -- bound: elements in BullShiftBoardDialog.xml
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
    GS_PRIO_VERY_HIGH = 42
    world.priorities = {}
    g_inputBinding = {
        beginActionEventsModification = begin,
        endActionEventsModification = finish,
        registerActionEvent = register,
        setActionEventTextVisibility = setVisibility,
        setActionEventTextPriority = function(self, id, priority)
            assert(self == g_inputBinding and priority == GS_PRIO_VERY_HIGH)
            world.priorities[#world.priorities + 1] = id
        end,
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

--- Return how many registered bullshift events are in `context`, and how many there are at all.
local function bullshiftEvents(world, context)
    local inContext, total = 0, 0
    for _, event in ipairs(world.events) do -- bound: registered events
        if string.find(event.action, "BULLSHIFT_", 1, true) == 1 then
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

--- Bind every id control from BullShiftBoardDialog.xml onto `controller`.
local function bindControls(controller)
    for _, spec in ipairs(DIALOG_LAYOUT.controls) do -- bound: id elements in BullShiftBoardDialog.xml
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

--- The colour of the shadow drawn under each text row, as the colour stub records it.
local SHADOW = "0 0 0 0.75"

--- Install the render, input, dialog and translation stubs, recording into `world`. A row drawn in the shadow
-- colour goes to `world.shadows`, every other row to `world.drawn`; `order` counts both.
local function stubGame(world)
    RenderText = { ALIGN_LEFT = 0 }
    setTextAlignment = function(alignment) world.alignment = alignment end
    setTextBold = function() end
    setTextColor = function(r, g, b, a) world.colour = table.concat({ r, g, b, a }, " ") end
    renderText = function(x, y, _, text)
        local list = world.colour == SHADOW and world.shadows or world.drawn
        world.renders = world.renders + 1
        list[#list + 1] = { x = x, y = y, text = text, order = world.renders }
    end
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
    AIMessageSuccessStoppedByUser = nil
    g_i18n = { getText = function(_, key) return "<" .. key .. ">" end }
end

local function stubNetwork(world, env)
    world.classes, world.registrations = {}, 0
    env.Event = { new = function(mt) return setmetatable({}, mt) end }
    env.InitEventClass = function(class, name)
        world.registrations = world.registrations + 1
        assert(not world.classes[name], "duplicate " .. name)
        world.classes[name], class.name = class, name
    end
    env.streamWriteUInt8 = function(queue, n)
        assert(n >= 0 and n <= 255 and n % 1 == 0)
        queue[#queue + 1] = n
    end
    env.streamWriteString = function(queue, value)
        expectEqual(type(value), "string", "wire value")
        queue[#queue + 1] = value
    end
    local function read(queue) return table.remove(queue, 1) end
    env.streamReadUInt8, env.streamReadString = read, read
end

--- Return a fresh game world over `files`, run `change` on its stubs, then load BullShiftMod into it.
local function newWorld(files, change)
    local world = {
        files = files or {}, open = {}, opened = 0, drawn = {}, shadows = {}, renders = 0, listeners = {}, actions = {},
        events = {},
        printed = {}, gameSaves = 0, registered = {}, eventIds = {}, nextEventId = 0, visibility = {},
    }
    stubXml(world)
    stubGame(world)
    stubNetwork(world, _G)
    g_server, g_client, BullShiftBoardEvents = nil, nil, Events
    print = function(text) world.printed[#world.printed + 1] = text end
    BullShiftMod = nil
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
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    press(world, "BULLSHIFT_BOARD_ADD")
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
    expectEqual(printed(world, "BullShift: job board ready, 0 jobs"), 1, "empty load line")
    addJob(world)
    world.gui.current:onClickAct()
    save(world)
    expectEqual(world.gameSaves, 1, "the game's own save still runs")
    noLeak(world)
    local again = newWorld(world.files)
    start(again)
    expectEqual(printed(again, "BullShift: job board ready, 1 jobs"), 1, "load line")
    press(again, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(again), "", "menu dialog draws no text rows")
    local cell = assert(again.gui.current.jobList.cells[1], "loaded row").attributes
    expectEqual(cell.cargo.text, "Wheat", "cargo")
    expectEqual(cell.quantity.text, "12.5", "quantity")
    expectEqual(cell.source.text, "North", "source")
    expectEqual(cell.destination.text, "South", "destination")
    expectEqual(cell.state.text, "<bullshift_state_claimed>", "state")
    expectEqual(cell.claimant.text, "<bullshift_claimant_player>", "claimant")
    noLeak(again)
end)

case("the board is drawn only while open and other keys wait for it", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "BULLSHIFT_BOARD_ADD")
    expectEqual(world.dialog, nil, "add while closed")
    expectEqual(frame(world), "", "closed")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world) ~= "", true, "open")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world), "", "closed again")
end)

case("a refusal shows on the board's message line until the next success", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    press(world, "BULLSHIFT_BOARD_ACT")
    expectEqual(string.find(frame(world), "<bullshift_reason_no_job>", 1, true) ~= nil, true, "shown")
    press(world, "BULLSHIFT_BOARD_DOWN")
    expectEqual(string.find(frame(world), "<bullshift_reason_no_job>", 1, true), nil, "cleared")
end)

case("a refused quantity is asked again and a cancelled dialog ends the form", function()
    local world = newWorld()
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    press(world, "BULLSHIFT_BOARD_ADD")
    typeText(world, "Wheat")
    typeText(world, "none")
    expectEqual(world.dialog.prompt, "<bullshift_reason_quantity> - <bullshift_field_quantity>", "prompt")
    typeText(world, "", false)
    expectEqual(world.dialog, nil, "no further dialog")
    expectEqual(string.find(frame(world), "Wheat", 1, true), nil, "no job")
end)

case("a refused load keeps the board closed and saving off", function()
    local files = savedFiles()
    local before = copy(files[PATH])
    files[PATH]["bullshiftJobBoard#formatVersion"] = 3
    local world = newWorld(files)
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world), "", "stays closed")
    save(world)
    expectEqual(files[PATH]["bullshiftJobBoard#formatVersion"], 3, "file kept")
    expectEqual(files[PATH]["bullshiftJobBoard#jobCount"], before["bullshiftJobBoard#jobCount"], "jobs kept")
    expectEqual(printed(world, "format version 3"), 1, "reason")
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
    expectEqual(registered, 8, "one registration per action")
    save(world)
    expectEqual(world.opened, 2, "one document written and one read back per save")
end)

case("key events go into the context the game has open", function()
    local world = newWorld()
    start(world)
    local inContext, total = bullshiftEvents(world, "PLAYER")
    expectEqual(total, 8, "bullshift events")
    expectEqual(inContext, 8, "bullshift events in PLAYER")
    local last = world.events[#world.events]
    expectEqual(last.action, "BASE_GAME", "the game's later registration")
    expectEqual(last.context, "PLAYER", "context of the game's later registration")
end)

case("the game's removal takes the key events, so none doubles", function()
    local world = newWorld()
    start(world)
    for _ = 1, 2 do -- bound: two rounds
        removeByTarget(world, world.component)
        expectEqual(select(2, bullshiftEvents(world, "PLAYER")), 0, "bullshift events left after removal")
        world.gameRegister(world.component)
    end
    expectEqual(select(2, bullshiftEvents(world, "PLAYER")), 8, "bullshift events after two rounds")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(world.mod.state.view.open, true, "keys still act")
end)

case("a caller with another open context and an argument gets the events there", function()
    local world = newWorld()
    world.mod:loadMap("map")
    g_inputBinding:beginActionEventsModification("VEHICLE")
    newComponent():registerGlobalPlayerActionEvents("OTHER")
    g_inputBinding:endActionEventsModification()
    expectEqual(bullshiftEvents(world, "VEHICLE"), 8, "bullshift events in VEHICLE")
end)

case("every key triggers on key down only and starts active", function()
    local world = newWorld()
    start(world)
    local checked = 0
    for _, event in ipairs(world.events) do -- bound: registered events
        if string.find(event.action, "BULLSHIFT_", 1, true) == 1 then
            checked = checked + 1
            local up, down, always, active = event.flags[1], event.flags[2], event.flags[3], event.flags[4]
            expectEqual(up, false, event.action .. " triggerUp")
            expectEqual(down, true, event.action .. " triggerDown")
            expectEqual(always, false, event.action .. " triggerAlways")
            expectEqual(active, true, event.action .. " startActive")
        end
    end
    expectEqual(checked, 8, "events checked")
end)

local REFUSED = "BullShift: the key for BULLSHIFT_BOARD_ADD was not registered; another action may use its key"

case("a key the game refuses prints one line per action however often it registers", function()
    local world = newWorld()
    world.registered = { BULLSHIFT_BOARD_ADD = false, BULLSHIFT_BOARD_UP = false, BULLSHIFT_BOARD_ACT = true }
    start(world)
    world.gameRegister(newComponent())
    expectEqual(printed(world, REFUSED), 1, "refused add")
    expectEqual(printed(world, "the key for BULLSHIFT_BOARD_UP was not registered"), 1, "refused up")
    expectEqual(printed(world, "was not registered"), 2, "refused keys only")
end)

case("an unknown or successful registration result prints no key line", function()
    for _, result in ipairs({ "none", true }) do -- bound: two results
        local world = newWorld()
        if result == true then
            world.registered = { BULLSHIFT_BOARD_ADD = true }
        end
        start(world)
        expectEqual(printed(world, "was not registered"), 0, "no line for " .. tostring(result))
    end
end)

case("a key that registered since the map load stays silent on a later refusal", function()
    local world = newWorld()
    world.registered = { BULLSHIFT_BOARD_ADD = true }
    start(world)
    world.registered.BULLSHIFT_BOARD_ADD = false
    world.gameRegister(newComponent())
    world.gameRegister(newComponent())
    expectEqual(printed(world, "was not registered"), 0, "silent after a registration")
end)

case("a map reload forgets registered and reported keys", function()
    local world = newWorld()
    world.registered = { BULLSHIFT_BOARD_ADD = true }
    start(world)
    world.mod:deleteMap()
    world.registered.BULLSHIFT_BOARD_ADD = false
    start(world)
    expectEqual(printed(world, REFUSED), 1, "refused in the new map")
    world.mod:deleteMap()
    start(world)
    expectEqual(printed(world, REFUSED), 2, "once per map load")
end)

case("deleteMap drops the state", function()
    local world = newWorld()
    start(world)
    addJob(world)
    world.mod:deleteMap()
    expectEqual(frame(world), "", "nothing drawn")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    save(world)
    expectEqual(world.files[PATH], nil, "nothing saved")
end)

case("a savegame without a directory never overwrites an unread board", function()
    local files = savedFiles()
    local world = newWorld(files, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(world)
    save(world)
    expectEqual(files[PATH]["bullshiftJobBoard#jobCount"], 1, "board kept")
    expectEqual(printed(world, "was not read"), 1, "reason")
    local fresh = newWorld(nil, function() g_currentMission = nil end)
    start(fresh)
    save(fresh)
    save(fresh)
    expectEqual(fresh.files[PATH] ~= nil, true, "a new savegame is written")
    expectEqual(printed(fresh, "was not saved"), 0, "written twice")
end)

local NO_FOLDER = "BullShift: this savegame has no folder yet, starting an empty board"
local NO_NAME = "BullShift: g_currentMission.missionInfo.savegameDirectory is missing in this game version, "

case("a new savegame without a folder starts empty and reports no missing name", function()
    local world = newWorld(nil, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(world)
    expectEqual(printed(world, NO_FOLDER), 1, "folder line")
    expectEqual(printed(world, "is missing in this game version"), 0, "no missing line")
    expectEqual(printed(world, "BullShift: job board ready, 0 jobs"), 1, "empty board")
    expectEqual(frame(world), "", "no notice for a new savegame")
    addJob(world)
    save(world)
    expectEqual(world.files[PATH]["bullshiftJobBoard#jobCount"], 1, "saving is on")
    local files = savedFiles()
    files[PATH]["bullshiftJobBoard#jobCount"] = 7
    local guardedWorld = newWorld(files, function() g_currentMission.missionInfo.savegameDirectory = nil end)
    start(guardedWorld)
    save(guardedWorld)
    expectEqual(files[PATH]["bullshiftJobBoard#jobCount"], 7, "unread board kept")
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
        expectEqual(frame(world), "<bullshift_notice_not_loaded>", "notice")
    end
end)

case("a savegame directory of another type is a missing name", function()
    for _, value in ipairs({ 5, false }) do -- bound: two values
        local world = newWorld(nil, function() g_currentMission.missionInfo.savegameDirectory = value end)
        start(world)
        expectEqual(printed(world, NO_NAME), 1, "missing line")
        expectEqual(printed(world, NO_FOLDER), 0, "no folder line")
        expectEqual(frame(world), "<bullshift_notice_not_loaded>", "notice")
    end
end)

--- What a world with one missing name must still do.
local function exercise(world)
    start(world)
    if world.actions.BULLSHIFT_BOARD_TOGGLE then
        press(world, "BULLSHIFT_BOARD_TOGGLE")
        press(world, "BULLSHIFT_BOARD_ADD")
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
        expectEqual(printed(world, "BullShift: " .. name .. " is missing in this game version, "), 1, name)
        expectEqual(printed(world, " failed: "), 0, name .. " raised inside")
    end
end)

case("a missing name switches off only its own function", function()
    local world = newWorld(nil, function() TextInputDialog = nil end)
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    press(world, "BULLSHIFT_BOARD_ADD")
    world.mod:draw()
    expectEqual(world.gui.current.messageText.text, "<bullshift_reason_no_dialog>", "shown")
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
        press(off, "BULLSHIFT_BOARD_TOGGLE")
        expectEqual(off.mod.state.view.open, true, "the board still opens without " .. name)
    end
end)

case("a save without its own directory is skipped with a line", function()
    local world = newWorld()
    start(world)
    FSCareerMissionInfo.saveToXMLFile({})
    expectEqual(printed(world, "BullShift: FSCareerMissionInfo.savegameDirectory is missing"), 1, "line")
    expectEqual(world.opened, 0, "no document")
end)

case("an error inside the game's calls never reaches the game", function()
    local world = newWorld(nil, noGui)
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    renderText = function() error("broken") end
    world.mod:draw()
    world.mod:draw()
    expectEqual(printed(world, "drawing the job board failed"), 1, "once")
end)

local NOT_SAVED = "<bullshift_notice_not_saved>"
local SAVE_OFF = "<bullshift_notice_save_off>"
local NOT_LOADED = "<bullshift_notice_not_loaded>"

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
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    press(world, "BULLSHIFT_BOARD_UP")
    expectEqual(frame(world), NOT_SAVED, "another key keeps it")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    local text = frame(world)
    expectEqual(string.find(text, NOT_SAVED, 1, true), nil, "hidden")
    expectEqual(string.find(text, "<bullshift_title>", 1, true) ~= nil, true, "board open")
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
        press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    files[PATH]["bullshiftJobBoard#formatVersion"] = 3
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "refused")
    save(world)
    expectEqual(frame(world), NOT_LOADED, "kept over a save")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    assert(BullShiftBoardSave.write(Board.new(), { setString = set, setInt = set }, assert(Receipts.new("bullshift"))))
    return values
end

--- Ways the stored file differs from the board although saveXMLFile reports success: name, damage, logged reason.
local DAMAGED = {
    { "truncated", function(files, path) files[path]["bullshiftJobBoard#formatVersion"] = nil end,
        "cannot be read: the save has no format version" },
    { "one job short", function(files, path) files[path]["bullshiftJobBoard#jobCount"] = 0 end,
        "cannot be read: the checksum of the save differs" },
    { "lost job fields", function(files, path) files[path]["bullshiftJobBoard.jobs.job(0)#id"] = nil end,
        "cannot be read: record 1" },
    { "changed field", function(files, path) files[path]["bullshiftJobBoard.jobs.job(0)#quantity"] = "12.500000000000002" end,
        "cannot be read: the checksum of the save differs" },
    { "extra retired id", function(files, path)
        files[path]["bullshiftJobBoard#retiredCount"] = 1
        files[path]["bullshiftJobBoard.retired.id(0)#value"] = "old"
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
        expectEqual(printed(world, "BullShift: the board was not saved to " .. PATH), 1, entry[1] .. " line")
        expectEqual(printed(world, entry[3]), 1, entry[1] .. " reason")
        expectEqual(string.find(frame(world), "Wheat | 12.5", 1, true) ~= nil, true, entry[1] .. " live board")
        world.damage = nil
        save(world)
        expectEqual(string.find(frame(world), NOT_SAVED, 1, true), nil, entry[1] .. " cleared")
        expectEqual(world.files[PATH]["bullshiftJobBoard.jobs.job(0)#quantity"], "12.5", entry[1] .. " stored")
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
        expectEqual(world.files[PATH]["bullshiftJobBoard#jobCount"], 1, "change " .. index .. " stored")
    end
end)

case("a bad write does not open another savegame's unread board to overwriting", function()
    local world = unreadWorld()
    world.damage = DAMAGED[1][2]
    save(world)
    local other = "/other/bullshiftJobBoard.xml"
    world.files[other] = {}
    world.damage = nil
    FSCareerMissionInfo.saveToXMLFile({ savegameDirectory = "/other" })
    expectEqual(next(world.files[other]), nil, "kept")
    expectEqual(printed(world, other .. " holds a board that was not read"), 1, "reason")
    save(world)
    expectEqual(world.files[PATH]["bullshiftJobBoard#formatVersion"], 2, "own file replaced")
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
    expectEqual(world.files[PATH]["bullshiftJobBoard#jobCount"], 0, "board file")
    expectEqual(printed(world, "was not saved"), 0, "no line")
    expectEqual(frame(world), "", "no notice")
    noLeak(world)
end)

local FROM_PREVIOUS = "<bullshift_notice_previous>"

--- Close the open menu board dialog when present, as leaving the board before saving does.
local function closeBoard(world)
    if world.gui ~= nil and world.gui.current ~= nil then
        world.gui.current:onClickBack()
    end
end

--- Add one more job to the board, opening it first when closed and leaving it closed afterwards.
local function addAnother(world)
    if not world.mod.state.view.open then
        press(world, "BULLSHIFT_BOARD_TOGGLE")
    end
    press(world, "BULLSHIFT_BOARD_ADD")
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
    return files[path] and files[path]["bullshiftJobBoard#jobCount"]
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
    expectEqual(frame(world):find("<bullshift_notice", 1, true), nil, "no notice")
    noLeak(world)
end)

case("a later save keeps the board of the save before in the second file", function()
    local files = twiceSaved()
    expectEqual(jobs(files, PATH), 2, "board file")
    expectEqual(jobs(files, PREVIOUS), 1, "second file")
    local world = newWorld(files)
    start(world)
    expectEqual(printed(world, "BullShift: job board ready, 2 jobs"), 1, "board file wins")
    expectEqual(frame(world), "", "no notice")
end)

case("the board file is not touched when the earlier board cannot be kept", function()
    local faults = {
        { function(world) world.failSave = true end, "the XML document could not be saved" },
        { function(world) world.damage = function(files, path) files[path] = {} end end, "cannot be read" },
        { function(world) world.damage = function(files, path) files[path]["bullshiftJobBoard#jobCount"] = 0 end end,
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
        expectEqual(printed(again, "BullShift: job board ready, 1 jobs"), 1, index .. " earlier board")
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
    expectEqual(printed(again, "BullShift: job board ready, 1 jobs"), 1, "board file")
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
    expectEqual(printed(world, "BullShift: job board ready, 1 jobs"), 1, "second file")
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
        { { ["bullshiftJobBoard#formatVersion"] = 3 }, "the save has format version 3" },
        { { ["bullshiftJobBoard#formatVersion"] = 1 }, "the save has no count" },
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
    expectEqual(printed(world, "BullShift: job board ready, 0 jobs"), 1, "empty board")
    expectEqual(printed(world, "was not read"), 0, "no line")
    expectEqual(frame(world), "", "no notice")
end)

case("a board file of another format never gives way to the second file", function()
    for _, version in ipairs({ 0, 3 }) do -- bound: two versions
        local files = twiceSaved()
        files[PATH]["bullshiftJobBoard#formatVersion"] = version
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
    files[PATH]["bullshiftJobBoard#formatVersion"] = 3
    local changes = { false, function() fileExists = function() error("broken") end end }
    for index, change in ipairs(changes) do -- bound: two changes
        local world = newWorld(files, change or nil)
        start(world)
        press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    expectEqual(printed(again, "BullShift: job board ready, 1 jobs"), 1, "earlier board")
    expectEqual(printed(again, "the checksum of the save differs"), 1, "reason")
    save(again)
    expectEqual(jobs(again.files, PREVIOUS), 1, "second file intact")
    expectEqual(jobs(again.files, PATH), 1, "board file written")
    noLeak(again)
end)

--- Ways a failed write can leave a board file with no job: with a checksum that differs, and with one that fits.
local WRONG_LEFT = {
    function(files, target)
        local path = target or PATH
        files[path]["bullshiftJobBoard#jobCount"] = 0
        files[path]["bullshiftJobBoard#retiredCount"] = 0
    end,
    function(files, target) files[target or PATH] = emptyBoardFile() end,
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
        local line = "BullShift: the board was not saved to " .. PATH .. ": " .. name .. " broke"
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
    files[PATH]["bullshiftJobBoard#jobCount"] = 0
    files[PREVIOUS]["bullshiftJobBoard#jobCount"] = 0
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
    expectEqual(printed(again, "BullShift: job board ready, " .. count .. " jobs"), 1, what .. " loaded")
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

local NOT_PUT_BACK = "BullShift: the older board was not put back into " .. PREVIOUS .. ": "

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
    expectEqual(printed(world, "BullShift: the board was not saved to " .. PATH), 1, "failure line")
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
    files[PATH]["bullshiftJobBoard#retiredCount"] = 2
    files[PATH]["bullshiftJobBoard.retired.id(0)#value"] = "x\r\ny"
    files[PATH]["bullshiftJobBoard.retired.id(1)#value"] = "x\r\ny"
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
    expectEqual(printed(world, "BullShift: menu board ready"), 1, "ready line")
    expectEqual(world.gui.profiles[1], MOD_DIRECTORY .. "gui/BullShiftProfiles.xml", "profiles path")
    expectEqual(world.gui.loaded[1].path, MOD_DIRECTORY .. "gui/BullShiftBoardDialog.xml", "dialog path")
    expectEqual(world.gui.loaded[1].name, DIALOG_NAME, "dialog name")
    expectEqual(world.gui.current, nil, "starts closed")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "opened dialog")
    expectEqual(world.mod.state.view.open, true, "view open")
    expectEqual(world.gui.superOpened, 1, "super onOpen")
    expectEqual(frame(world), "", "no text rows drawn")
    expectEqual(dialog.dialogTitle.text, "<bullshift_dialog_title> - 0 <bullshift_jobs>", "dialog title")
    expectEqual(dialog.cargoHeader.text, "<bullshift_column_cargo>", "cargo header")
    expectEqual(dialog.claimantHeader.text, "<bullshift_column_claimant>", "claimant header")
    expectEqual(dialog.backButton.text, "<bullshift_button_back>", "back caption")
    expectEqual(dialog.addButton.text, "<bullshift_button_add>", "add caption")
    expectEqual(dialog.releaseButton.text, "<bullshift_button_release>", "release caption")
    expectEqual(dialog.clearButton.text, "<bullshift_button_clear>", "clear caption")
end)

case("rows match the board for 0, 1 and 40 jobs", function()
    for _, count in ipairs({ 0, 1, 40 }) do -- bound: three job counts
        local world = newWorld()
        start(world)
        seedJobs(world, count)
        press(world, "BULLSHIFT_BOARD_TOGGLE")
        local dialog = assert(world.gui.current, "dialog for " .. count)
        local expected = assert(View.rows(world.mod.state.view, function(key) return "<" .. key .. ">" end))
        expectEqual(#dialog.jobList.cells, count, "cell count for " .. count)
        expectEqual(dialog.emptyText.text, count == 0 and "<bullshift_empty_board>" or "", "empty line for " .. count)
        expectEqual(dialog.actButton.disabled, count == 0, "act disabled for " .. count)
        expectEqual(dialog.releaseButton.disabled, count == 0, "release disabled for " .. count)
        expectEqual(dialog.clearButton.disabled, count == 0, "clear disabled for " .. count)
        expectEqual(dialog.addButton.disabled, false, "add enabled for " .. count)
        expectEqual(dialog.actButton.text, count == 0 and "<bullshift_button_act>" or "<bullshift_button_claim>", "act caption")
        for index = 1, count do -- bound: count <= 40
            expectCellRow(dialog.jobList.cells[index], expected[index], count .. "/" .. index)
        end
    end
end)

case("dialog actions follow the displayed job when an earlier row disappears", function()
    for _, release in ipairs({ false, true }) do -- bound: claim and hand back
        local w = newWorld()
        start(w)
        seedJobs(w, 3)
        local view = w.mod.state.view
        for _ = 1, 3 do -- bound: claim, start, finish A
            assert(View.act(view))
        end
        if release then
            assert(View.select(view, 2))
            assert(View.act(view))
        end
        press(w, "BULLSHIFT_BOARD_TOGGLE")
        local dialog = assert(w.gui.current)
        dialog.jobList:selectIndex(2)
        expectEqual(dialog.jobList.cells[2].attributes.cargo.text, "Cargo2", "B displayed")
        expectEqual(View.clear(view), 1, "A removed behind dialog")
        if release then dialog:onClickRelease() else dialog:onClickAct() end
        expectEqual(Board.get(view.board, "job-2").state, release and "open" or "claimed", "B acted on")
        expectEqual(Board.get(view.board, "job-3").state, "open", "C untouched")
        expectEqual(#dialog.jobList.cells, 2, "rows refreshed")
        expectEqual(dialog.items[1].id, "job-2", "B moved to first row")
    end
end)

--- Remove A with B selected and C following it, then refresh while the dialog is open.
local function shiftedList(setter)
    local w = newWorld()
    start(w)
    seedJobs(w, 3)
    local view = w.mod.state.view
    for _ = 1, 3 do -- bound: claim, start, finish A
        assert(View.act(view))
    end
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(w.gui.current)
    local list = dialog.jobList
    list:selectIndex(2)
    if setter == "working" then list.setSelectedIndex = list.selectIndex end
    -- Ignore or reject an unconfirmed list method.
    if setter == "ignored" then list.setSelectedIndex = function() end end
    -- Simulate a binding error.
    if setter == "raises" then list.setSelectedIndex = function() error("unknown method") end end
    expectEqual(View.clear(view), 1, "removed A")
    dialog:refresh()
    return dialog, view.board
end

--- Restore the highlighted id before the next action.
case("refresh follows the selected job to its new row", function()
    local dialog, board = shiftedList("working")
    expectEqual(dialog.jobList.selectedIndex, 1, "B remains selected")
    dialog:onClickAct()
    expectEqual(Board.get(board, "job-2").state, "claimed", "B claimed")
    expectEqual(Board.get(board, "job-3").state, "open", "C untouched")
end)

--- Programmatic reload callbacks must never unlock an unintended action.
case("failed selection restoration blocks actions until reselection", function()
    for _, method in ipairs({ "missing", "ignored", "raises" }) do -- bound: three failed bindings
        local dialog, board = shiftedList(method)
        dialog:onClickAct()
        expectEqual(Board.get(board, "job-3").state, "open", method .. " keeps C untouched")
        expectEqual(dialog.messageText.text, "<bullshift_reason_no_job>", "selection refusal")
        dialog:onClickRelease()
        expectEqual(dialog.messageText.text, "<bullshift_reason_no_job>", "still blocked")
        dialog.jobList:selectIndex(1)
        dialog:onClickAct()
        expectEqual(Board.get(board, "job-2").state, "claimed", "new selection accepted")
    end
end)

--- Keep the first row selected while a second job can replace it.
local function finishedSelection(count)
    local w = newWorld()
    start(w)
    seedJobs(w, count)
    local view = w.mod.state.view
    for _ = 1, 3 do -- bound: claim, start, finish the first job
        assert(View.act(view))
    end
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    return w, assert(w.gui.current), view
end

--- A reload callback and a second refresh must not count as player selections.
case("refresh blocks the neighbour of a vanished selection", function()
    for _, release in ipairs({ false, true }) do -- bound: claim and hand back
        local w, dialog, view = finishedSelection(2)
        if release then assert(Board.claim(view.board, "job-2", "player")) end
        expectEqual(View.clear(view), 1, "selected job removed elsewhere")
        dialog:refresh()
        dialog:refresh()
        if release then dialog:onClickRelease() else dialog:onClickAct() end
        local job = Board.get(view.board, "job-2")
        expectEqual(job.state, release and "claimed" or "open", "neighbour untouched")
        expectEqual(dialog.messageText.text, "<bullshift_reason_no_job>", "vanished selection refusal")
        if release then
            dialog:onClickBack()
            press(w, "BULLSHIFT_BOARD_TOGGLE")
            dialog:onClickRelease()
        else
            dialog.jobList:selectIndex(1)
            dialog:onClickAct()
        end
        expectEqual(job.state, release and "open" or "claimed", "fresh choice accepted")
    end
end)

--- A fresh list does not inherit a stale selection, even if the old job vanished while closed.
case("opening and repopulating an empty board allow the first action", function()
    local w, dialog, view = finishedSelection(2)
    dialog:onClickBack()
    expectEqual(View.clear(view), 1, "removed while closed")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    dialog:onClickAct()
    expectEqual(Board.get(view.board, "job-2").state, "claimed", "fresh opening")
    w, dialog, view = finishedSelection(2)
    assert(View.clear(view))
    dialog:refresh()
    for _ = 1, 3 do -- bound: finish the last job behind the dialog
        assert(View.act(view))
    end
    assert(View.clear(view))
    dialog:refresh()
    expectEqual(#dialog.items, 0, "empty")
    assert(Board.add(view.board, { id = "new", source = "A", destination = "B", cargo = "Rye", quantity = 1 }))
    dialog:refresh()
    dialog:onClickAct()
    expectEqual(Board.get(view.board, "new").state, "claimed", "first job after empty")
end)

--- Deliberately clearing the highlighted finished job permits the next action.
case("remove finished leaves the next job available", function()
    local _, dialog, view = finishedSelection(2)
    dialog:onClickClear()
    dialog:onClickAct()
    expectEqual(Board.get(view.board, "job-2").state, "claimed", "next job after clear")
end)

--- Preserve the reload error and accept real selection callbacks after recovery.
case("a failed reload releases the refresh guard", function()
    local _, dialog, view = finishedSelection(3)
    expectEqual(View.clear(view), 1, "first row disappeared before reload")
    local list = dialog.jobList
    local reload = list.reloadData
    -- Simulate a list binding failure.
    list.reloadData = function() error("reload broke", 0) end
    local ok, problem = pcall(dialog.refresh, dialog)
    expectEqual(ok, false, "reload error propagated")
    expectEqual(problem, "reload broke", "original reload error")
    expectEqual(dialog.refreshing, false, "refresh guard after reload error")
    list.reloadData = reload
    dialog:onClickAct()
    expectEqual(dialog.messageText.text, "<bullshift_reason_no_job>", "failed reload protects replacement")
    expectEqual(Board.get(view.board, "job-2").state, "open", "replacement untouched after error")
    assert(Board.claim(view.board, "job-3", "player"))
    list:selectIndex(2)
    expectEqual(dialog.actButton.text, "<bullshift_button_start>", "selection caption recovered")
    dialog:onClickAct()
    expectEqual(Board.get(view.board, "job-3").state, "active", "action after reload error")
end)

case("a vanished dialog job refuses both actions and refreshes the rows", function()
    for _, button in ipairs({ "onClickAct", "onClickRelease" }) do -- bound: two single-job buttons
        local w = newWorld()
        start(w)
        seedJobs(w, 2)
        local view = w.mod.state.view
        press(w, "BULLSHIFT_BOARD_TOGGLE")
        local dialog = assert(w.gui.current)
        dialog.jobList:selectIndex(1)
        for _ = 1, 3 do -- bound: claim, start, finish A
            assert(View.act(view))
        end
        expectEqual(View.clear(view), 1, "displayed job gone")
        dialog[button](dialog)
        expectEqual(dialog.messageText.text, "<bullshift_reason_no_job>", "missing job notice")
        expectEqual(Board.get(view.board, "job-2").state, "open", "replacement untouched")
        expectEqual(#dialog.jobList.cells, 1, "only B remains")
        expectEqual(dialog.jobList.cells[1].attributes.cargo.text, "Cargo2", "replacement displayed")
    end
end)

case("each button acts once on the selected job", function()
    local world = newWorld()
    start(world)
    seedJobs(world, 3)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "dialog")
    dialog.jobList.selectedIndex = 2
    dialog:onClickAct()
    expectEqual(dialog.jobList.cells[1].attributes.state.text, "<bullshift_state_open>", "job 1 untouched")
    expectEqual(dialog.jobList.cells[2].attributes.state.text, "<bullshift_state_claimed>", "job 2 claimed")
    expectEqual(dialog.jobList.cells[2].attributes.claimant.text, "<bullshift_claimant_player>", "job 2 claimant")
    expectEqual(dialog.actButton.text, "<bullshift_button_start>", "next step after claim")
    dialog:onClickRelease()
    expectEqual(dialog.jobList.cells[2].attributes.state.text, "<bullshift_state_open>", "job 2 released")
    expectEqual(dialog.actButton.text, "<bullshift_button_claim>", "next step after release")
    dialog:onClickAct()
    dialog:onClickAct()
    expectEqual(dialog.actButton.text, "<bullshift_button_finish>", "next step while active")
    dialog:onClickAct()
    expectEqual(dialog.jobList.cells[2].attributes.state.text, "<bullshift_state_finished>", "job 2 finished")
    expectEqual(dialog.actButton.text, "<bullshift_button_act>", "fallback next step when finished")
    dialog:onClickAct()
    expectEqual(dialog.messageText.text, "<bullshift_reason_finished>", "finished refusal")
    dialog:onClickClear()
    expectEqual(#dialog.jobList.cells, 2, "one finished job cleared")
    expectEqual(dialog.jobList.cells[1].attributes.cargo.text, "Cargo1", "first remaining")
    expectEqual(dialog.jobList.cells[2].attributes.cargo.text, "Cargo3", "second remaining")
end)

case("add closes, asks, reopens", function()
    local world = newWorld()
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(world.gui.current, "dialog")
    dialog:onClickAdd()
    expectEqual(world.gui.current, nil, "closed before form")
    expectEqual(world.mod.state.view.open, false, "view closed during form")
    typeText(world, "Oats")
    typeText(world, "0")
    expectEqual(world.dialog.prompt, "<bullshift_reason_quantity> - <bullshift_field_quantity>", "refused answer prompt")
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

case("a raising text prompt drops the form and reopens the board once", function()
    for step = 1, 2 do -- bound: first prompt and one deferred prompt
        local world = newWorld()
        start(world)
        press(world, "BULLSHIFT_BOARD_TOGGLE")
        local dialog = assert(world.gui.current, "dialog")
        if step == 2 then dialog:onClickAdd() end
        TextInputDialog.show = function() error("prompt failed") end
        if step == 1 then
            dialog:onClickAdd()
        else
            typeText(world, "Oats")
        end
        expectEqual(printed(world, "prompt failed"), 1, "original error logged")
        expectEqual(world.gui.current, nil, "closed until draw")
        world.mod:draw()
        expectEqual(world.gui.current, dialog, "board reopened")
        expectEqual(View.field(world.mod.state.view), nil, "form dropped")
        expectEqual(#dialog.jobList.cells, 0, "no job added")
        dialog:onClickBack()
        world.mod:draw()
        expectEqual(world.gui.current, nil, "no second reopen")
    end
end)

case("cancel reopens", function()
    local world = newWorld()
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(world.gui.current, nil, "blocked by other menu")
    expectEqual(world.mod.state.view.open, false, "view stays closed")
    expectEqual(world.mod.state.notice ~= nil, true, "notice kept while blocked")
    world.gui.otherVisible = false
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(world.gui.current ~= nil, true, "opens once menu closes")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    local path = "gui/BullShiftProfiles.xml"
    expectEqual(world.gui.profiles[1], MOD_DIRECTORY .. path, "profile load path")
    expectEqual(printed(world, "menu board unavailable (" .. path .. "), the text board is used"), 1, "profile path")
    expectEqual(printed(world, "job board ready"), 1, "board ready")
    expectEqual(printed(world, "menu board"), 1, "one fallback line")
    expectEqual(printed(world, "the hired helper is off"), 1, "no helper modules in this world")
    expectEqual(#world.printed, 3, "no other line")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world):find("<bullshift_title>", 1, true) ~= nil, true, "text board opens")
end)

case("loadProfiles nil and true both allow the menu to open", function()
    for _, result in ipairs({ {}, { value = true } }) do -- bound: nil and true
        local world = newWorld()
        world.profileResult = result.value
        start(world)
        press(world, "BULLSHIFT_BOARD_TOGGLE")
        expectEqual(#world.gui.loaded, 1, "dialog loaded")
        expectEqual(world.gui.currentName, DIALOG_NAME, "menu opened")
        expectEqual(printed(world, "the text board is used"), 0, "no fallback")
    end
end)

case("loadGui nil -> text board plus log line", function()
    local world = newWorld(nil, function(w) w.failLoadGui = true end)
    start(world)
    expectEqual(printed(world, "the text board is used"), 1, "fallback log line")
    expectEqual(printed(world, "gui/BullShiftBoardDialog.xml"), 1, "failed dialog named")
    expectEqual(printed(world, "BullShift: menu board ready"), 0, "not ready")
    expectEqual(world.mod.state.dialog, nil, "no controller")
    addJob(world)
    press(world, "BULLSHIFT_BOARD_ACT")
    local text = frame(world)
    local line = "Wheat | 12.5 | North -> South | <bullshift_state_claimed> | <bullshift_claimant_player>"
    expectEqual(string.find(text, line, 1, true) ~= nil, true, "fallback draws job line")
    expectEqual(world.drawn[1].x, 0.2, "right of the key help")
    expectEqual(world.drawn[1].y > world.drawn[2].y, true, "lines go down")
end)

case("DialogElement missing -> text board plus log line", function()
    local world = newWorld(nil, noGui)
    start(world)
    expectEqual(printed(world, "BullShift: DialogElement is missing in this game version, "), 1, "missing line")
    expectEqual(printed(world, "menu board unavailable (DialogElement), the text board is used"), 1, "fallback line")
    expectEqual(world.mod.state.dialog, nil, "no controller")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(string.find(frame(world), "<bullshift_title>", 1, true) ~= nil, true, "text board opens")
end)

--- Check one opening failure, the reason, the visible board and the next toggle.
local function expectOpenFallback(world, reason)
    local before = #world.printed
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(world.mod.state.dialog, nil, "controller cleared")
    expectEqual(world.gui.current, nil, "no menu left open")
    expectEqual(world.mod.state.view.open, true, "text board open")
    expectEqual(string.find(frame(world), "<bullshift_title>", 1, true) ~= nil, true, "text drawn")
    expectEqual(printed(world, "the text board is used"), 1, "fallback logged")
    expectEqual(printed(world, reason), 1, "reason logged")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(string.find(frame(world), "<bullshift_title>", 1, true) ~= nil, true, "text drawn")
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

local function expectLatestKeys(world, stale)
    local hidden = {}
    for index = 1, 24 do -- bound: three sets of eight registrations
        local event = world.visibility[index]
        if math.ceil(index / 8) ~= stale and not event.visible then
            hidden[event.id] = true
        end
    end
    world.visibility = {}
    g_gui.showDialog = function() return nil end
    expectOpenFallback(world, DIALOG_NAME)
    expectEqual(#world.visibility, 12, "six per registration")
    for _, event in ipairs(world.visibility) do -- bound: twelve hidden actions
        expectEqual(hidden[event.id], true, "current hidden id " .. event.id)
        expectEqual(event.visible, true, "restored " .. event.id)
        hidden[event.id] = nil
    end
    expectEqual(next(hidden), nil, "all restored")
end

local function registerContext(component, context, named)
    g_inputBinding:beginActionEventsModification(context)
    component:registerGlobalPlayerActionEvents(named and context or nil)
    g_inputBinding:endActionEventsModification()
end

case("fallback restores the latest hidden keys of each component", function()
    local world = newWorld()
    world.mod:loadMap("map")
    local player, other = newComponent(), newComponent()
    registerContext(player, "PLAYER", true)
    removeByTarget(world, player)
    registerContext(player, "PLAYER", true)
    registerContext(other, "VEHICLE", false)
    expectLatestKeys(world, 1)
end)

case("fallback restores both contexts of the same component", function()
    for _, named in ipairs({ true, false }) do -- bound: with and without context names
        local world = newWorld()
        world.mod:loadMap("map")
        local component = newComponent()
        registerContext(component, "PLAYER", named)
        registerContext(component, "VEHICLE", named)
        registerContext(component, named and "VEHICLE" or "PLAYER", named)
        expectLatestKeys(world, named and 2 or 1)
    end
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
        press(world, "BULLSHIFT_BOARD_TOGGLE")
        expectEqual(world.mod.state.view.open, true, "fallback open")
        expectEqual(printed(world, "BULLSHIFT_BOARD_TOGGLE failed"), 0, "failure contained")
        expectEqual(printed(world, raises and "one bad event" or "setActionEventTextVisibility is missing"),
            1, "key help error reported")
        expectEqual(#world.visibility, raises and 5 or 0, "other keys still restored")
    end
end)

case("second loadMap", function()
    local world = newWorld()
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(world.gui.current ~= nil, true, "open in first map")
    world.mod:deleteMap()
    expectEqual(world.gui.current, nil, "closed by deleteMap")
    expectEqual(world.mod.state, nil, "state dropped")
    world.mod:loadMap("map")
    seedJobs(world, 1)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    local secondDialog = assert(world.gui.current, "dialog in second map")
    secondDialog:onClickAct()
    expectEqual(secondDialog.jobList.cells[1].attributes.state.text, "<bullshift_state_claimed>", "acted once")
end)

case("close through back sets view.open false", function()
    local world = newWorld()
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    press(world, "BULLSHIFT_BOARD_TOGGLE")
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
    expectEqual(dialog.messageText.text, "<bullshift_reason_not_held>", "refusal shown")
    save(world)
    expectEqual(world.mod.state.view.message, "bullshift_reason_not_held", "refusal kept on view")
    expectEqual(dialog.messageText.text, "<bullshift_reason_not_held>", "refusal still shown")
end)

case("a good save keeps an add refusal passed back when the menu reopens", function()
    local world = newWorld(nil, function() TextInputDialog = nil end)
    start(world)
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    world.gui.current:onClickAdd()
    world.mod:draw()
    expectEqual(world.gui.current.messageText.text, "<bullshift_reason_no_dialog>", "refusal on reopen")
    save(world)
    expectEqual(world.gui.current.messageText.text, "<bullshift_reason_no_dialog>", "refusal after save")
end)

case("a second failed save keeps the warning in the open menu", function()
    local world = openAfterFailedSave()
    world.failSave = true
    save(world)
    expectEqual(world.mod.state.notice, "bullshift_notice_not_saved", "pending warning")
    expectEqual(world.mod.state.view.message, "bullshift_notice_not_saved", "warning on view")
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
    expectEqual(printed(world, "BullShift: refreshing the menu board failed: refresh broke"), 1, "guarded refresh")
end)

case("a good save clears the warning on the text board after a failed opening", function()
    local world = openAfterFailedSave(true)
    expectEqual(frame(world):find(NOT_SAVED, 1, true) ~= nil, true, "warning on text board")
    save(world)
    local text = frame(world)
    expectEqual(text:find("<bullshift_title>", 1, true) ~= nil, true, "text board still open")
    expectEqual(text:find(NOT_SAVED, 1, true), nil, "warning cleared on text board")
end)

case("damaged board file notice visible in the dialog", function()
    local files = twiceSaved()
    files[PATH] = {}
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), FROM_PREVIOUS, "notice on screen while closed")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world), "", "no text rows while dialog is open")
    expectEqual(world.gui.current.messageText.text, FROM_PREVIOUS, "notice visible in dialog")
    world.gui.current:onClickBack()
    expectEqual(frame(world), "", "dismissed after opening")
end)

--- Use the shipped guidance and helper modules with the same board the dialog cases loaded.
local function loadDrive()
    if not BullShiftAutoShell then
        local names = { "Units", "RoadGraph", "RoadImport", "Guidance", "GameCargo", "JobDrive",
            "Haul", "DriveShell", "Handover", "HelperDriver", "AutoShell" }
        for _, name in ipairs(names) do -- bound: eleven guidance and helper modules
            dofile(specDir .. "/../../lua/bullshift/" .. name .. ".lua")
        end
    end
end

local function stubHotspot(w)
    w.adds, w.moves, w.removes, w.deletes = 0, 0, 0, 0
    local methods = {
        order = "",
        setWorldPosition = function(self, x, z)
            w.moves = w.moves + 1
            self.x, self.z = x, z
        end,
        setName = function(self, name) self.name = name end,
        setPlaceable = function(self, placeable)
            assert(self ~= w.onMap)
            self.placeable, self.order = placeable, self.order .. "placeable "
        end,
        setPlaceableType = function(self, kind)
            self.kind, self.order = kind, self.order .. "type "
            if self.placeable and not w.noIcon then self.icon = {} end
        end,
        delete = function(self)
            assert(self ~= w.onMap)
            self.deleted, w.deletes = true, w.deletes + 1
        end,
    }
    w.hotspot = copy(methods)
    local first = w.hotspot
    PlaceableHotspot = { TYPE = { UNLOADING = 7, EXCLAMATION_MARK = 11 } }
    function PlaceableHotspot.new()
        local marker = first or copy(methods)
        first = nil
        return marker
    end
    --- Fail at registration as the full map would at draw time.
    function g_currentMission:addMapHotspot(marker)
        if marker.kind == nil or marker.icon == nil then
            error("PlaceableHotspot.lua:225: attempt to index nil with 'width'", 0)
        end
        marker.order = marker.order .. "add"
        w.adds, w.onMap = w.adds + 1, marker
    end
    function g_currentMission:removeMapHotspot(marker)
        assert(w.onMap == marker)
        w.removes, w.onMap = w.removes + 1, nil
        w.removedBeforeClear = w.mod.state ~= nil
    end
end

local function stubDrive(w)
    stubHotspot(w)
    w.litres, w.samples, w.imports = 0, 0, 0
    local vehicle = {
        rootNode = 17, getUniqueId = function() return "tractor" end,
        getDischargeState = function() return w.discharge end,
        getChildVehicles = function(self) return { self } end,
        getFillUnits = function() return { {} } end,
        getFillUnitFillType = function() return w.litres > 0 and 1 or 0 end,
        getFillUnitSupportsFillType = function(_, _, index) return index == 1 end,
        getFillUnitFreeCapacity = function() return 100 - w.litres end,
        getFillUnitFillLevel = function()
            w.samples = w.samples + 1
            return w.litres
        end,
    }
    g_localPlayer = {
        getIsInVehicle = function() return not w.walking end,
        getCurrentVehicle = function() return vehicle end,
        getPosition = function() return 30, 400, -195 end,
    }
    getWorldTranslation = function(node) assert(node == 17) return 30, 400, 0 end
    localDirectionToWorld = function(node, x, y, z)
        assert(node == 17 and x == 0 and y == 0 and z == 1)
        return 0, 0, -1
    end
    g_currentMission.aiSystem = { getRoadSplines = function()
        w.imports = w.imports + 1
        return { 1 }
    end }
    getSplineLength = function() return 200 end
    getSplinePosition = function(_, t) return 30, 0, -200 * t end
    getIsSplineClosed = function() return false end
    getUserAttribute = function() return nil end
    FillType = { UNKNOWN = 0 }
    Dischargeable = { DISCHARGE_STATE_GROUND = 42 }
    g_fillTypeManager = { getFillTypeByIndex = function() return { name = "Wheat" } end,
        getFillTypeIndexByName = function(_, name) return name == "Wheat" and 1 or 0 end }
    local function station(name, z, id)
        return { supportedFillTypes = { true }, getName = function() return name end,
            owningPlaceable = { getUniqueId = function() return id end },
            getAITargetPositionAndDirection = function() return 30, z end }
    end
    w.northStation = station("North", -200, "north-id")
    w.southStation = station("South", 250, "south-id")
    g_currentMission.storageSystem = {
        getLoadingStations = function() return { w.northStation } end,
        getUnloadingStations = function() return { w.southStation } end,
    }
end

local function driveWorld(change)
    loadDrive()
    local w = newWorld(nil, function(world)
        stubDrive(world)
        if change then change(world) end
    end)
    start(w)
    local view = w.mod.state.view
    assert(Board.add(view.board, { id = "j", source = "North", destination = "South", cargo = "Wheat", quantity = 50 }))
    assert(View.act(view))
    return w
end

--- Take a reading at the source or destination, then optionally wait for the transfer to settle.
local function sampleAt(w, z, litres, settle)
    getWorldTranslation = function() return 30, 400, z end
    w.litres = litres
    w.mod:update(500)
    if settle then
        w.mod:update(2000)
    end
end

local function halfDelivered()
    local w = driveWorld()
    sampleAt(w, -200, 0)
    sampleAt(w, -200, 50, true)
    sampleAt(w, 250, 50)
    sampleAt(w, 250, 25, true)
    save(w)
    return w
end

local function resume(files)
    local w = newWorld(files, stubDrive)
    start(w)
    return w
end

local function expectHaul(w, loaded, delivered, count)
    local state = w.mod.state
    local totals = assert(Receipts.totals(state.ledger, "j"))
    local job = assert(Board.get(state.view.board, "j"))
    expectEqual(totals.loaded, loaded, "ledger loaded")
    expectEqual(totals.delivered, delivered, "ledger delivered")
    expectEqual(totals.onCarrier, loaded - delivered, "ledger remaining")
    expectEqual(job.delivered, delivered, "job delivered")
    expectEqual(#assert(Receipts.list(state.ledger)), count, "receipts")
    expectEqual(Receipts.nextId(state.ledger, "j"), "j/" .. (count + 1), "next transfer")
end

case("a half delivery resumes and finishes once across saves", function()
    local w = halfDelivered()
    expectHaul(w, 50, 25, 2)
    local again = resume(w.files)
    expectHaul(again, 50, 25, 2)
    sampleAt(again, 250, 25)
    expectEqual(BullShiftDriveShell.ledger(again.mod.state.drive), again.mod.state.ledger, "shared ledger")
    sampleAt(again, 250, 0, true)
    expectHaul(again, 50, 50, 3)
    expectEqual(Board.get(again.mod.state.view.board, "j").state, "finished", "job")
    save(again)
    local last = resume(again.files)
    sampleAt(last, 250, 0, true)
    expectHaul(last, 50, 50, 3)
    expectEqual(Board.get(last.mod.state.view.board, "j").state, "finished", "saved job")
end)

case("saving in mid-transfer flushes the latest reading once", function()
    local w = driveWorld()
    sampleAt(w, -200, 0)
    sampleAt(w, -200, 25)
    expectEqual(#Receipts.list(BullShiftDriveShell.ledger(w.mod.state.drive)), 0, "still open")
    save(w)
    expectEqual(w.files[PATH]["bullshiftJobBoard#receiptCount"], 1, "flushed")
    save(w)
    expectHaul(resume(w.files), 25, 0, 1)
end)

case("a raising flush is logged and saving continues", function()
    local w = driveWorld()
    sampleAt(w, -200, 0)
    local flush = BullShiftDriveShell.flush
    BullShiftDriveShell.flush = function() error("flush broke", 0) end
    save(w)
    BullShiftDriveShell.flush = flush
    expectEqual(printed(w, "failed: flush broke"), 1, "logged")
    expectEqual(w.mod.state.notice, nil, "saved")
    expectEqual(w.files[PATH]["bullshiftJobBoard#receiptCount"], 0, "ledger saved")
    expectEqual(w.files[PATH]["bullshiftJobBoard#jobCount"], 1, "job saved")
end)

--- Start a load at North that has not settled yet: 25 l aboard, no receipt, board open.
local function settlingLoad(textBoard)
    local w = driveWorld(textBoard and noGui or nil)
    sampleAt(w, -200, 0)
    sampleAt(w, -200, 25)
    expectEqual(#Receipts.list(w.mod.state.ledger), 0, "still settling")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    return w
end

--- Deliver all 50 l to South without letting the unload settle; a second open job k waits below job j.
local function finalSettle(textBoard)
    local w = driveWorld(textBoard and noGui or nil)
    local board = w.mod.state.view.board
    assert(Board.add(board, { id = "k", source = "North", destination = "South", cargo = "Wheat", quantity = 5 }))
    sampleAt(w, -200, 0)
    sampleAt(w, -200, 50, true)
    sampleAt(w, 250, 50)
    sampleAt(w, 250, 0)
    expectEqual(Board.get(board, "j").state, "active", "unload still settling")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    return w, board
end

case("hand back during a settling load records the receipt, dialog and key", function()
    for _, textBoard in ipairs({ false, true }) do -- bound: dialog and text board
        local w = settlingLoad(textBoard)
        if textBoard then press(w, "BULLSHIFT_BOARD_RELEASE") else w.gui.current:onClickRelease() end
        expectEqual(Board.get(w.mod.state.view.board, "j").state, "open", "handed back")
        expectHaul(w, 25, 0, 1)
    end
end)

case("start during a settling load starts the job and goes no further, dialog and key", function()
    for _, textBoard in ipairs({ false, true }) do -- bound: dialog and text board
        local w = settlingLoad(textBoard)
        expectEqual(Board.get(w.mod.state.view.board, "j").state, "claimed", "not started yet")
        if textBoard then press(w, "BULLSHIFT_BOARD_ACT") else w.gui.current:onClickAct() end
        expectEqual(Board.get(w.mod.state.view.board, "j").state, "active", "started, not finished")
        expectHaul(w, 25, 0, 1)
    end
end)

--- A stale Start click must refresh the dialog before a separate click can finish the job.
case("a load settles while the dialog still shows Start", function()
    local w = settlingLoad(false)
    local dialog, board = assert(w.gui.current), w.mod.state.view.board
    w.mod:update(2000)
    expectEqual(Board.get(board, "j").state, "active", "load started job")
    expectEqual(dialog.actButton.text, "<bullshift_button_start>", "caption stays put")
    sampleAt(w, -200, 30)
    -- Reload need not fire a selection callback. Refresh must store the new step on its own.
    dialog.jobList:setDelegate(nil)
    dialog:onClickAct()
    expectEqual(Board.get(board, "j").state, "active", "stale Start must not finish")
    expectHaul(w, 25, 0, 1)
    expectEqual(dialog.jobList.cells[1].attributes.state.text, "<bullshift_state_active>", "row refreshed")
    expectEqual(dialog.actButton.text, "<bullshift_button_finish>", "Finish now displayed")
    expectEqual(dialog.messageText.text, "", "no refusal")
    dialog:onClickAct()
    expectEqual(Board.get(board, "j").state, "finished", "explicit Finish")
    expectHaul(w, 30, 0, 2)
end)

case("finish during the final settle", function()
    local w, board = finalSettle(true)
    press(w, "BULLSHIFT_BOARD_ACT")
    expectEqual(Board.get(board, "j").state, "finished", "finished by the delivery")
    expectHaul(w, 50, 50, 2)
end)

case("flush finishes the job, then the action", function()
    for _, button in ipairs({ "onClickAct", "onClickRelease" }) do -- bound: two board buttons
        local w, board = finalSettle(false)
        local dialog = assert(w.gui.current, "dialog")
        dialog[button](dialog)
        expectEqual(Board.get(board, "j").state, "finished", button .. " finished job kept")
        expectEqual(Board.get(board, "k").state, "open", button .. " other job untouched")
        expectEqual(Board.get(board, "k").claimant, nil, button .. " other job unclaimed")
        local reason = button == "onClickRelease" and "bullshift_reason_not_held" or nil
        expectEqual(w.mod.state.view.message, reason, button .. " refusal")
        expectHaul(w, 50, 50, 2)
    end
end)

case("guidance lost during a settling unload", function()
    local w = driveWorld()
    sampleAt(w, -200, 0)
    sampleAt(w, -200, 50, true)
    sampleAt(w, 250, 50)
    sampleAt(w, 250, 20)
    getSplineLength = nil
    w.mod:update(16)
    expectEqual(BullShiftDriveShell.target(w.mod.state.drive), nil, "guidance cleared")
    expectHaul(w, 50, 30, 2)
end)

--- The 0.1.0 checksum for two zero counts, with no ledger fields.
local function legacyFile()
    return { ["bullshiftJobBoard#formatVersion"] = 1, ["bullshiftJobBoard#jobCount"] = 0,
        ["bullshiftJobBoard#retiredCount"] = 0, ["bullshiftJobBoard#checksum"] = 354320300 }
end

case("a 0.1.0 board upgrades with an empty ledger in both files", function()
    local w = newWorld({ [PATH] = legacyFile() })
    start(w)
    expectEqual(#assert(Receipts.list(w.mod.state.ledger)), 0, "legacy ledger")
    addJob(w)
    save(w)
    for _, path in ipairs({ PATH, PREVIOUS }) do -- bound: two files
        expectEqual(w.files[path]["bullshiftJobBoard#formatVersion"], 2, path)
        expectEqual(w.files[path]["bullshiftJobBoard#receiptCount"], 0, "empty")
        expectEqual(w.files[path]["bullshiftJobBoard#receiptScope"], "bullshift", "scope")
    end
    expectEqual(w.files[PATH]["bullshiftJobBoard#jobCount"], 1, "live board")
    expectEqual(w.files[PREVIOUS]["bullshiftJobBoard#jobCount"], 0, "legacy board")
end)

local function twoDeliveries()
    local w = halfDelivered()
    sampleAt(w, 250, 0, true)
    save(w)
    expectHaul(w, 50, 50, 3)
    return w
end

case("a damaged receipt restores the earlier board and its receipts", function()
    local w = twoDeliveries()
    w.files[PATH]["bullshiftJobBoard.receipts.receipt(2)#quantity"] = "24"
    local again = resume(w.files)
    expectEqual(frame(again), FROM_PREVIOUS, "notice")
    expectHaul(again, 50, 25, 2)
    save(again)
    expectHaul(resume(again.files), 50, 25, 2)
end)

case("a valid file with the wrong receipts fails read-back and stays out of backup", function()
    local w = halfDelivered()
    local records = assert(Receipts.toRecords(w.mod.state.ledger))
    local original = records.entries[1].claimant
    records.entries[1].claimant = original .. "-changed"
    local other = assert(Receipts.fromRecords(records, records.scope))
    local values = {}
    local function set(path, value) values[path] = value end
    assert(BullShiftBoardSave.write(w.mod.state.view.board, { setString = set, setInt = set }, other))
    w.only = PATH
    w.damage = function(files, path) files[path] = values end
    save(w)
    expectEqual(w.mod.state.notice, "bullshift_notice_not_saved", "refused")
    expectEqual(printed(w, "receipt 1 field claimant differs"), 1, "reason")
    w.damage = nil
    save(w)
    expectEqual(w.mod.state.notice, nil, "retry")
    for _, path in ipairs({ PATH, PREVIOUS }) do -- bound: two files
        expectEqual(w.files[path]["bullshiftJobBoard.receipts.receipt(0)#claimant"], original, path)
    end
end)

case("a failed main write puts back the older ledger with its board", function()
    local w = twoDeliveries()
    local earlier = copy(w.files[PREVIOUS])
    w.only, w.failSave = PATH, true
    save(w)
    expectEqual(w.mod.state.notice, "bullshift_notice_not_saved", "refused")
    for path, value in pairs(earlier) do -- bound: fields of the earlier board and two receipts
        expectEqual(w.files[PREVIOUS][path], value, path)
    end
    expectHaul(resume(w.files), 50, 50, 3)
    expectHaul(resume({ [PREVIOUS] = w.files[PREVIOUS] }), 50, 25, 2)
end)

case("a failed write restores a version 1 backup with an empty ledger", function()
    local w = halfDelivered()
    w.files[PREVIOUS] = legacyFile()
    w.only, w.failSave = PATH, true
    save(w)
    local again = resume({ [PREVIOUS] = w.files[PREVIOUS] })
    expectEqual(frame(again), FROM_PREVIOUS, "loaded")
    expectEqual(#assert(Receipts.list(again.mod.state.ledger)), 0, "empty ledger")
    expectEqual(#assert(Board.list(again.mod.state.view.board)), 0, "older board")
end)

case("guidance adds moves and releases one marker", function()
    local w = driveWorld()
    w.southStation.owningPlaceable = w.northStation.owningPlaceable
    expectEqual(w.imports, 0, "lazy roads")
    w.mod:update(16)
    expectEqual(w.onMap, w.hotspot, "added")
    expectEqual(w.onMap.x, 30, "x")
    expectEqual(w.onMap.z, -200, "z")
    expectEqual(w.onMap.name, "North", "name")
    expectEqual(printed(w, "BullShift: roads 1, nodes 2, edges 2"), 1, "bidirectional road")
    expectEqual(printed(w, "BullShift: guidance to_source North, 200 m"), 1, "phase log")
    getWorldTranslation = function() return 30, 400, -200 end
    w.mod:update(499)
    expectEqual(w.samples, 1, "milliseconds")
    expectEqual(w.moves, 1, "unchanged")
    w.mod:update(1)
    expectEqual(w.samples, 2, "half a second")
    expectEqual(w.onMap.name, "North", "still empty")
    sampleAt(w, -200, 50, true)
    expectEqual(w.onMap.name, "South", "delivery")
    expectEqual(w.onMap.z, 250, "moved")
    expectEqual(w.adds, 1, "reused")
    expectEqual(w.moves, 2, "one move")
    expectEqual(printed(w, "BullShift: guidance to_destination South,"), 1, "new phase")
    expectEqual(printed(w, "BullShift: guidance to_source"), 1, "no repeat")
    assert(View.release(w.mod.state.view))
    w.mod:update(16)
    expectEqual(w.removes, 1, "removed")
    expectEqual(w.deletes, 1, "deleted")
    expectEqual(frame(w), "", "guidance ended")
    w.mod:deleteMap()
    expectEqual(w.deletes, 1, "no double deletion")
end)

case("missing ground constant warns once and keeps guidance", function()
    for _, value in ipairs({ false, {} }) do -- bound: absent table and absent field
        local w = driveWorld()
        Dischargeable = value or nil
        w.mod:update(16)
        w.mod:update(500)
        expectEqual(printed(w, "Dischargeable.DISCHARGE_STATE_GROUND is missing"), 1, "warning")
        expectEqual(w.samples, 2, "cargo still read")
        expectEqual(w.onMap.name, "North", "guidance")
    end
end)

case("ground discharge from the engine appears in guidance", function()
    local w = driveWorld()
    getWorldTranslation = function() return 30, 400, 250 end
    w.litres = 40
    w.mod:update(16)
    w.litres, w.discharge = 20, 42
    w.mod:update(500)
    w.mod:update(2000)
    assert(frame(w):find("<bullshift_haul_ground>", 1, true))
    expectEqual(printed(w, "Dischargeable.DISCHARGE_STATE_GROUND is missing"), 0, "available")
end)

case("deleteMap retires a live marker before dropping state", function()
    local w = driveWorld()
    w.mod:update(16)
    g_currentMission = nil
    w.mod:deleteMap()
    expectEqual(w.removedBeforeClear, true, "order")
    expectEqual(w.removes, 1, "removed")
    expectEqual(w.deletes, 1, "deleted")
    expectEqual(w.onMap, nil, "off map")
    w.mod:update(16)
    expectEqual(w.adds, 1, "no more updates")
end)

case("guidance sits below notices and hides behind either board", function()
    for _, textBoard in ipairs({ true, false }) do -- bound: text board and dialog
        local w = driveWorld(textBoard and noGui or nil)
        w.mod:update(16)
        w.mod.state.notice = "bullshift_notice_save_off"
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
        expectEqual(w.drawn[1].text, "<bullshift_notice_save_off>", "notice")
        expectEqual(w.drawn[2].y, 0.928, "guidance")
        assert(w.drawn[1].y > w.drawn[2].y and w.drawn[2].y > w.drawn[3].y)
        press(w, "BULLSHIFT_BOARD_TOGGLE")
        expectEqual(frame(w):find("bullshift_drive_", 1, true), nil, "hidden")
        if w.gui.current then
            w.gui.current:onClickBack()
        else
            press(w, "BULLSHIFT_BOARD_TOGGLE")
        end
        w.walking = true
        w.mod:update(500)
        assert(frame(w):find("<bullshift_drive_loading>", 1, true))
        expectEqual(w.samples, 1, "on foot")
        expectEqual(w.moves, 1, "same station")
    end
end)

local function boardStillWorks(w)
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(w.gui.current)
    dialog:onClickAct()
    expectEqual(dialog.jobList.cells[1].attributes.state.text, "<bullshift_state_active>", "board acts")
    dialog:onClickBack()
end

case("each missing guidance name logs once and leaves the board working", function()
    local names = {
        "g_localPlayer", "g_localPlayer.getCurrentVehicle", "g_localPlayer.getIsInVehicle", "g_localPlayer.getPosition",
        "getWorldTranslation", "localDirectionToWorld", "g_currentMission.aiSystem", "aiSystem.getRoadSplines",
        "getSplineLength", "getSplinePosition", "getIsSplineClosed", "getUserAttribute",
        "g_currentMission.storageSystem", "g_fillTypeManager", "FillType.UNKNOWN",
    }
    for _, name in ipairs(names) do -- bound: fifteen engine names
        local w = driveWorld()
        local owner, field = name:match("^([^.]+)%.(.+)$")
        local object = owner == "aiSystem" and g_currentMission.aiSystem or _G[owner] or _G
        object[field or name] = nil
        local count = #w.printed
        w.mod:update(16)
        w.mod:update(16)
        expectEqual(printed(w, name .. " is missing"), 1, name)
        expectEqual(#w.printed, count + 1, "one line")
        expectEqual(frame(w), "", "guidance off")
        expectEqual(w.adds, 0, "marker off")
        boardStillWorks(w)
    end
end)

case("an update exception logs once across a hundred frames", function()
    local w = driveWorld()
    local saved = BullShiftDriveShell.tick
    BullShiftDriveShell.tick = function() error("update exploded") end
    local ok, problem = pcall(function()
        for _ = 1, 100 do w.mod:update(16) end -- bound: 100 frames
    end)
    BullShiftDriveShell.tick = saved
    assert(ok, problem)
    expectEqual(printed(w, "update exploded"), 1, "one update error")
    boardStillWorks(w)
end)

case("each missing hotspot name leaves text guidance and the board working", function()
    local names = { "new", "setWorldPosition", "setName", "delete", "addMapHotspot", "removeMapHotspot" }
    for _, name in ipairs(names) do -- bound: six marker names
        local w = driveWorld()
        local owner = name == "new" and PlaceableHotspot or w.hotspot[name] and w.hotspot or g_currentMission
        owner[name] = nil
        w.mod:update(10)
        w.mod:update(10)
        expectEqual(printed(w, "." .. name .. " is missing"), 1, name)
        expectEqual(w.adds, 0, "no incomplete marker")
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
        boardStillWorks(w)
    end
end)

case("a failed marker logs once and leaves guidance visible", function()
    local function fail() error("marker exploded") end
    local changes = {
        function() PlaceableHotspot.new = fail end,
        function(w) w.hotspot.setWorldPosition = fail end,
        function(w) w.hotspot.setName = fail end,
        function() g_currentMission.addMapHotspot = fail end,
        function() g_currentMission.removeMapHotspot = fail end,
        function(w) w.hotspot.delete = fail end,
    }
    for _, change in ipairs(changes) do -- bound: six marker calls
        local w = driveWorld(change)
        w.mod:update(10)
        w.mod:update(10)
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
        assert(View.release(w.mod.state.view))
        w.mod:update(10)
        assert(View.act(w.mod.state.view))
        w.mod:update(10)
        expectEqual(printed(w, "marker exploded"), 1, "one marker error")
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
        assert(w.adds <= 1, "disabled after failure")
    end
end)

case("the marker gets the exclamation mark before it goes on the map", function()
    local w = driveWorld()
    w.mod:update(16)
    expectEqual(w.adds, 1, "on the map")
    expectEqual(w.hotspot.kind, PlaceableHotspot.TYPE.EXCLAMATION_MARK, "job marker")
    expectEqual(printed(w, "guidance marker failed"), 0, "no marker error")
end)

case("the station owner precedes the type and map registration", function()
    local w = driveWorld()
    function g_currentMission.storageSystem:getLoadingStations() return { w.southStation, w.northStation } end
    w.mod:update(16)
    assert(w.onMap, table.concat(w.printed, " | "))
    expectEqual(w.onMap.placeable, w.northStation.owningPlaceable, "loading station owner")
    expectEqual(w.onMap.order, "placeable type add", "map icon setup")
end)

case("an unchanged target adds one marker", function()
    local w = driveWorld()
    for _ = 1, 3 do w.mod:update(16) end -- bound: three frames
    expectEqual(w.adds, 1, "one add")
    expectEqual(w.moves, 1, "one position")
    expectEqual(w.deletes, 0, "still live")
end)

case("a new station owner replaces the marker", function()
    local w = driveWorld()
    sampleAt(w, -200, 0)
    local source = assert(w.onMap)
    sampleAt(w, -200, 50, true)
    expectEqual(w.removes, 1, "source removed")
    expectEqual(source.deleted, true, "source deleted")
    expectEqual(w.adds, 2, "destination added")
    assert(w.onMap ~= source)
    expectEqual(w.onMap.placeable, w.southStation.owningPlaceable, "unloading station owner")
end)

case("marker cleanup leaves the station owner alive", function()
    local w = driveWorld()
    local owner = w.northStation.owningPlaceable
    function owner:delete() self.deleted = true end
    w.mod:update(16)
    w.mod:deleteMap()
    expectEqual(w.deletes, 1, "hotspot deleted")
    expectEqual(owner.deleted, nil, "owner untouched")
end)

case("a missing placeable skips only this target", function()
    for _, sold in ipairs({ false, true }) do -- bound: no id and sold after the snapshot
        local w = driveWorld()
        local reads = 0
        function g_currentMission.storageSystem:getLoadingStations()
            reads = reads + 1
            if sold and reads > 1 then return {} end
            return { w.northStation }
        end
        if not sold then w.northStation.owningPlaceable.getUniqueId = nil end
        for _ = 1, 3 do w.mod:update(16) end -- bound: three frames
        expectEqual(w.adds, 0, "no marker")
        expectEqual(printed(w, "guidance marker"), 0, "no marker error")
        assert(reads <= 2, "no repeated lookup")
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
        sampleAt(w, -200, 0)
        sampleAt(w, -200, 50, true)
        expectEqual(w.onMap.placeable, w.southStation.owningPlaceable, "next target")
    end
end)

--- Missing hotspot name or icon disables the marker and leaves text guidance available.
local function untypedMarker(name, change)
    local w = driveWorld(change)
    w.mod:update(10)
    w.mod:update(10)
    expectEqual(printed(w, name .. " is missing"), 1, name)
    expectEqual(printed(w, "the guidance marker"), 1, "one marker diagnostic")
    expectEqual(w.adds, 0, "marker off")
    expectEqual(w.mod.state.markerOff, true, "marker disabled")
    expectEqual(w.deletes, 1, "made marker deleted as before")
    expectEqual(printed(w, "guidance marker failed"), 0, "no raise")
    assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
    boardStillWorks(w)
end

case("a missing hotspot type table or exclamation mark leaves the marker off", function()
    local name = "PlaceableHotspot.TYPE.EXCLAMATION_MARK"
    untypedMarker(name, function() PlaceableHotspot.TYPE = nil end)
    untypedMarker(name, function() PlaceableHotspot.TYPE = {} end)
    untypedMarker(name, function() PlaceableHotspot.TYPE.EXCLAMATION_MARK = "11" end)
end)

case("a missing setPlaceableType leaves the marker off", function()
    untypedMarker("PlaceableHotspot.setPlaceableType", function(w) w.hotspot.setPlaceableType = nil end)
end)

case("a missing setPlaceable leaves the marker off", function()
    untypedMarker("PlaceableHotspot.setPlaceable", function(w) w.hotspot.setPlaceable = nil end)
end)

case("a missing full map icon leaves the marker off", function()
    untypedMarker("PlaceableHotspot.icon", function(w) w.noIcon = true end)
end)

case("text rows start right of the key help with the notice at 0.95", function()
    local w = driveWorld()
    w.mod:update(16)
    w.mod.state.notice = "bullshift_notice_save_off"
    frame(w)
    expectEqual(w.drawn[1].text, "<bullshift_notice_save_off>", "notice first")
    expectEqual(math.abs(w.drawn[1].y - 0.95) < 1e-9, true, "notice row at 0.95")
    for i, row in ipairs(w.drawn) do -- bound: notice and guidance rows
        expectEqual(row.x, 0.2, "right of the key help, row " .. i)
    end
end)

case("each text row is drawn first as a black shadow one thousandth right and down", function()
    local w = driveWorld()
    w.mod:update(16)
    w.mod.state.notice = "bullshift_notice_save_off"
    w.shadows = {}
    frame(w)
    expectEqual(#w.drawn > 1, true, "rows drawn")
    expectEqual(#w.shadows, #w.drawn, "one shadow per row")
    for i, row in ipairs(w.drawn) do -- bound: notice and guidance rows
        local shadow = w.shadows[i]
        expectEqual(shadow.text, row.text, "same text, row " .. i)
        expectEqual(shadow.order < row.order, true, "shadow first, row " .. i)
        expectEqual(math.abs(shadow.x - row.x - 0.001) < 1e-9, true, "right, row " .. i)
        expectEqual(math.abs(row.y - shadow.y - 0.001) < 1e-9, true, "down, row " .. i)
    end
    expectEqual(w.colour, "1 1 1 1", "colour back to white")
end)

case("a raise in the shadow call still resets bold colour and alignment", function()
    local w = driveWorld()
    w.mod:update(16)
    w.mod.state.notice = "bullshift_notice_save_off"
    local bold
    setTextBold = function(value) bold = value end
    renderText = function()
        if w.colour == SHADOW then
            error("shadow", 0)
        end
    end
    w.mod:draw()
    expectEqual(bold, false, "bold")
    expectEqual(w.colour, "1 1 1 1", "colour")
    expectEqual(w.alignment, RenderText.ALIGN_LEFT, "alignment")
    expectEqual(printed(w, "drawing the job board failed: shadow"), 1, "line")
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
        local board, ledger = world.mod.state.view.board, world.mod.state.ledger
        assert(Board.claim(board, "job-1", "player"))
        local epoch = assert(Board.claim(board, "job-2", "player"))
        assert(Board.start(board, "job-2", "player", epoch))
        local snapshot = assert(Board.fromRecords(Board.toRecords(board)))
        press(world, "BULLSHIFT_BOARD_TOGGLE")
        local dialog = assert(world.gui.current, "dialog")
        expectEqual(dialog.actButton.text, "<bullshift_button_start>", "claimed label")
        expectEqual(rowsCalls, 1, "rows called once on open")
        dialog.jobList:selectIndex(2)
        expectEqual(dialog.actButton.text, "<bullshift_button_finish>", "active label")
        expectEqual(rowsCalls, 1, "rows hook not called again")
        expectEqual(BullShiftBoardSave.matches(snapshot, board, ledger, ledger), true, "board records equal")
        dialog.jobList:selectIndex(3)
        expectEqual(dialog.actButton.text, "<bullshift_button_act>", "index beyond the list")
        expectEqual(rowsCalls, 1, "rows hook still not called")
        expectEqual(BullShiftBoardSave.matches(snapshot, board, ledger, ledger), true, "board unchanged beyond list")
        expectEqual(printed(world, " failed: "), 0, "no guarded failure")
        local empty = newWorld()
        start(empty)
        press(empty, "BULLSHIFT_BOARD_TOGGLE")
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
        { 0, "0 <bullshift_jobs>" },
        { 1, "1 <bullshift_job>" },
        { 2, "2 <bullshift_jobs>" },
    }
    for _, row in ipairs(expected) do -- bound: three job counts
        local menuWorld = newWorld()
        start(menuWorld)
        seedJobs(menuWorld, row[1])
        press(menuWorld, "BULLSHIFT_BOARD_TOGGLE")
        expectEqual(menuWorld.gui.current.dialogTitle.text, "<bullshift_dialog_title> - " .. row[2],
            "dialog title " .. row[1])
        local textWorld = newWorld(nil, noGui)
        start(textWorld)
        seedJobs(textWorld, row[1])
        press(textWorld, "BULLSHIFT_BOARD_TOGGLE")
        frame(textWorld)
        expectEqual(textWorld.drawn[1].text, "<bullshift_title> - " .. row[2], "text title " .. row[1])
    end
end)

local ACTION_ORDER = {
    "BULLSHIFT_BOARD_TOGGLE", "BULLSHIFT_BOARD_UP", "BULLSHIFT_BOARD_DOWN",
    "BULLSHIFT_BOARD_ACT", "BULLSHIFT_BOARD_RELEASE", "BULLSHIFT_BOARD_ADD", "BULLSHIFT_BOARD_CLEAR", "BULLSHIFT_HELPER",
}

case("only toggle and helper get very high priority even without visibility control", function()
    for _, mode in ipairs({ "menu", "text", "no visibility" }) do -- bound: three key help modes
        local w = newWorld(nil, mode == "text" and noGui or nil)
        if mode == "no visibility" then g_inputBinding.setActionEventTextVisibility = nil end
        start(w)
        expectEqual(table.concat(w.priorities, ","), "event-1,event-8", mode)
    end
    local w = newWorld()
    w.registered.BULLSHIFT_HELPER, w.eventIds.BULLSHIFT_BOARD_TOGGLE = false, false
    start(w)
    expectEqual(#w.priorities, 0, "skip refusal and absent id")
end)

case("missing or raising priority leaves the keys registered", function()
    for _, name in ipairs({ "setActionEventTextPriority", "GS_PRIO_VERY_HIGH", "raise" }) do -- bound: three faults
        local w = newWorld()
        if name == "raise" then
            g_inputBinding.setActionEventTextPriority = function() error("priority failed") end
        elseif name == "GS_PRIO_VERY_HIGH" then
            GS_PRIO_VERY_HIGH = nil
        else
            g_inputBinding.setActionEventTextPriority = nil
        end
        start(w)
        w.gameRegister(w.component)
        if name == "raise" then
            assert(printed(w, "priority failed") > 0)
        else
            expectEqual(printed(w, name .. " is missing"), 1, name)
        end
        expectEqual(#w.visibility, 16, "visibility independent")
        assert(w.actions.BULLSHIFT_HELPER)
        press(w, "BULLSHIFT_BOARD_TOGGLE")
        assert(w.gui.current)
    end
end)

case("key help shows only the open key when the menu dialog is in use", function()
    local ids, allTrue = {}, {}
    for index, action in ipairs(ACTION_ORDER) do -- bound: eight actions
        ids[action] = "id-" .. index
        allTrue[action] = true
    end
    local world = newWorld(nil, function(w) w.eventIds, w.registered = copy(ids), copy(allTrue) end)
    start(world)
    expectEqual(#world.visibility, 8, "eight visibility calls")
    for index, action in ipairs(ACTION_ORDER) do -- bound: eight actions
        local shown = action == "BULLSHIFT_BOARD_TOGGLE" or action == "BULLSHIFT_HELPER"
        expectEqual(world.visibility[index].id, "id-" .. index, action .. " id")
        expectEqual(world.visibility[index].visible, shown, action .. " visible")
    end
    dofile(modPath)
    world.mod:deleteMap()
    world.visibility = {}
    world.mod:loadMap("map")
    world.gameRegister(newComponent())
    expectEqual(#world.visibility, 8, "second load visibility calls")
    expectEqual(world.visibility[1].visible, true, "second load toggle visible")
    expectEqual(world.visibility[7].visible, false, "second load clear hidden")
    expectEqual(world.visibility[8].visible, true, "second load helper visible")
    local noMethod = newWorld(nil, function() g_inputBinding.setActionEventTextVisibility = nil end)
    start(noMethod)
    noMethod.gameRegister(newComponent())
    expectEqual(printed(noMethod,
        "BullShift: g_inputBinding.setActionEventTextVisibility is missing in this game version, "), 1, "missing once")
    press(noMethod, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(noMethod.gui.current ~= nil, true, "keys still work")
    local badKey = newWorld(nil, function(w)
        w.eventIds = copy(ids)
        w.eventIds.BULLSHIFT_BOARD_UP = false
        w.registered = { BULLSHIFT_BOARD_ADD = false, BULLSHIFT_BOARD_TOGGLE = true }
    end)
    start(badKey)
    expectEqual(printed(badKey, REFUSED), 1, "first value false logged")
    expectEqual(#badKey.visibility, 6, "false and nil id skipped")
    local textWorld = newWorld(nil, noGui)
    start(textWorld)
    expectEqual(#textWorld.visibility, 0, "text board makes no visibility call")
end)

case("key help hides other keys when no board view is loaded", function()
    local ids, allTrue = {}, {}
    for index, action in ipairs(ACTION_ORDER) do -- bound: eight actions
        ids[action] = "id-" .. index
        allTrue[action] = true
    end
    local files = twiceSaved()
    files[PATH], files[PREVIOUS] = {}, {}
    local refusedWorld = newWorld(files, function(w) w.eventIds, w.registered = copy(ids), copy(allTrue) end)
    start(refusedWorld)
    expectEqual(refusedWorld.mod.state.view, nil, "no view after refused load")
    expectEqual(refusedWorld.mod.state.dialog, nil, "no dialog after refused load")
    expectEqual(#refusedWorld.visibility, 8, "refused load eight visibility calls")
    for index, action in ipairs(ACTION_ORDER) do -- bound: eight actions
        expectEqual(refusedWorld.visibility[index].id, "id-" .. index, "refused " .. action .. " id")
        expectEqual(refusedWorld.visibility[index].visible, action == "BULLSHIFT_BOARD_TOGGLE",
            "refused " .. action .. " visible")
    end
    refusedWorld.mod:deleteMap()
    refusedWorld.visibility = {}
    refusedWorld.gameRegister(newComponent())
    expectEqual(refusedWorld.mod.state, nil, "nil state after deleteMap")
    expectEqual(#refusedWorld.visibility, 8, "nil state eight visibility calls")
    for index, action in ipairs(ACTION_ORDER) do -- bound: eight actions
        expectEqual(refusedWorld.visibility[index].visible, action == "BULLSHIFT_BOARD_TOGGLE",
            "nil state " .. action .. " visible")
    end
end)

case("unread board toggle hides and shows the notice again while keeping the board off", function()
    local files = savedFiles()
    files[PATH]["bullshiftJobBoard#formatVersion"] = 3
    local world = newWorld(files)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "shown after load")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world), "", "hidden on first press")
    expectEqual(world.mod.state.view, nil, "no view on first press")
    expectEqual(world.gui.current, nil, "no dialog on first press")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world), NOT_LOADED, "shown on second press")
    save(world)
    expectEqual(frame(world), NOT_LOADED, "save attempt keeps the text")
    expectEqual(files[PATH]["bullshiftJobBoard#formatVersion"], 3, "damaged file untouched")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(world), "", "hidden on third press")
    expectEqual(world.mod.state.view, nil, "board stays off")
    local blank = newWorld()
    blank.gameRegister(newComponent())
    blank.mod.state = {}
    press(blank, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(blank), "", "no invented notice")
    local other = newWorld(nil, noGui)
    start(other)
    other.failSave = true
    save(other)
    expectEqual(frame(other), NOT_SAVED, "other notice shown")
    press(other, "BULLSHIFT_BOARD_TOGGLE")
    press(other, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(other), "", "other notice stays hidden")
end)

local function makeAiJob(w, vehicle)
    local job = {}
    job.vehicleParameter = { setVehicle = function(self, v)
        assert(self == job.vehicleParameter)
        w.startedPlan.vehicle = v
    end }
    job.loadingStationParameter = { setLoadingStation = function(self, s)
        assert(self == job.loadingStationParameter)
        w.startedPlan.loading = s
    end }
    job.unloadingStationParameter = { setUnloadingStation = function(self, s)
        assert(self == job.unloadingStationParameter)
        w.startedPlan.unloading = s
    end }
    job.fillTypeParameter = { setFillTypeIndex = function(self, idx)
        assert(self == job.fillTypeParameter)
        w.startedPlan.fillType = idx
    end }
    job.loopingParameter = { setIsLooping = function(self, flag)
        assert(self == job.loopingParameter)
        w.startedPlan.looping = flag
    end }
    function job:getIsAvailableForVehicle(v) assert(self == job) return v == vehicle end
    function job:applyCurrentState(v, m, f, direct)
        assert(self == job and direct == false)
        w.startedPlan.applied = { vehicle = v, mission = m, farm = f }
    end
    function job:setValues() assert(self == job) w.startedPlan.valuesSet = true end
    function job:validate(f)
        assert(self == job and w.startedPlan.valuesSet)
        w.startedPlan.validatedFarm = f
        if w.validation then return false, w.validation end
        return true
    end
    return job
end

local function attachHelperStationsAndVehicles(w)
    local vehicle = g_localPlayer:getCurrentVehicle()
    w.vehicle, w.currentVehicle = vehicle, vehicle
    w.helperZ, w.lastNode = 0, nil
    w.otherVehicle = {
        rootNode = 99, getUniqueId = function() return "pickup" end,
        getChildVehicles = function(self) return { self } end,
        getFillUnits = function() return { {} } end,
        getFillUnitFillType = function() return 0 end,
        getFillUnitSupportsFillType = function(_, _, index) return index == 1 end,
        getFillUnitFreeCapacity = function() return 100 end,
        getFillUnitFillLevel = function() return 0 end,
    }
    g_localPlayer.getCurrentVehicle = function() return w.currentVehicle end
    g_localPlayer.farmId = 7
    vehicle.getIsAIActive = function(self) assert(self == vehicle) return w.aiActive == true end
    vehicle.getCanStartAIVehicle = function(self) assert(self == vehicle) return w.canStartAI ~= false end
    getWorldTranslation = function(node)
        w.lastNode = node
        if node == 17 then return 30, 400, w.helperZ end
        assert(node == 99)
        return 900, 400, 900
    end
    localDirectionToWorld = function(node, x, y, z)
        assert((node == 17 or node == 99) and x == 0 and y == 0 and z == 1)
        return 0, 0, -1
    end
    g_fillTypeManager.getFillTypeIndexByName = function(self, name)
        assert(self == g_fillTypeManager)
        return name == "Wheat" and 1 or FillType.UNKNOWN
    end
end

local function attachHelper(w)
    attachHelperStationsAndVehicles(w)
    w.helperStarts, w.helperStops, w.startedPlan = 0, 0, {}
    w.stopMessage = { kind = "stopped_by_user" }
    AIMessageSuccessStoppedByUser = { new = function() return w.stopMessage end }
    g_currentMission.getIsServer = function(self)
        assert(self == g_currentMission)
        return not w.clientOnly
    end
    local ai = g_currentMission.aiSystem
    ai.activeJobs = {}
    function ai:getAILimitedReached() assert(self == ai) return w.limitReached == true end
    function ai:startJob(job, farm)
        assert(self == ai)
        w.helperStarts, w.startedJob, w.startedFarm = w.helperStarts + 1, job, farm
        self.activeJobs, w.aiActive = { job }, true
        return true
    end
    function ai:stopJob(job, message)
        assert(self == ai)
        w.helperStops, w.stoppedJob, w.stoppedMessage = w.helperStops + 1, job, message
        self.activeJobs, w.aiActive = {}, false
    end
    g_currentMission.aiJobTypeManager = {
        getJobTypeIndexByName = function(self, name)
            assert(self == g_currentMission.aiJobTypeManager and name == "LOAD_AND_DELIVER")
            return 3
        end,
        createJob = function(self, index)
            assert(self == g_currentMission.aiJobTypeManager and index == 3)
            w.startedPlan = {}
            return makeAiJob(w, w.vehicle)
        end,
    }
end

local function helperWorld(after)
    local w = driveWorld()
    attachHelper(w)
    if after then after(w) end
    return w
end

local function helperSample(w, z, litres, settle)
    w.helperZ, w.litres = z, litres
    w.mod:update(500)
    if settle then
        w.mod:update(2000)
    end
end

--- Count calls even if a driver catches errors during a check or stop.
local function watchAutoDrive(w)
    w.foreignCalls = 0
    -- Record any attempt to use the other mod's vehicle hooks.
    local function called() w.foreignCalls = w.foreignCalls + 1 end
    w.vehicle.spec_autodrive = { GetAvailableDestinations = called, StartDriving = called }
    w.vehicle.ad = { stateModule = { isActive = called } }
    w.vehicle.stopAutoDrive = called
end

--- The native helper owns the whole trip even with another vehicle specialization present.
case("a vehicle with spec_autodrive uses only the native helper", function()
    local w = helperWorld(watchAutoDrive)
    w.mod:update(500)
    local before = #w.printed
    press(w, "BULLSHIFT_HELPER")
    expectEqual(w.helperStarts, 1, "native start")
    expectEqual(w.startedPlan.vehicle, w.vehicle, "native vehicle")
    expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "helper:native", "native claim")
    expectEqual(#w.printed, before, "no adapter refusal")
    expectEqual(#w.mod.state.auto.names, 1, "only one driver")
    assert(frame(w):find("<bullshift_auto_driving>", 1, true))
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    expectEqual(w.helperStops, 1, "native stop")
    expectEqual(w.aiActive, false, "manual takeover")
    expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "player", "claim returned")
    expectEqual(w.foreignCalls, 0, "no AutoDrive calls")
end)

--- Vehicle specializations cannot replace the game's road spline interface.
case("missing road bindings disable guidance with spec_autodrive", function()
    for _, name in ipairs({ "aiSystem", "aiSystem.getRoadSplines" }) do -- bound: missing system or method
        local w = helperWorld(watchAutoDrive)
        if name == "aiSystem" then g_currentMission.aiSystem = nil
        else g_currentMission.aiSystem.getRoadSplines = nil end
        w.mod:update(500)
        w.mod:update(500)
        expectEqual(printed(w, name .. " is missing"), 1, "road binding reported")
        expectEqual(frame(w), "", "no guidance")
        press(w, "BULLSHIFT_HELPER")
        expectEqual(w.helperStarts, 0, "no unguided start")
        expectEqual(w.foreignCalls, 0, "no other driver")
        expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "player", "player keeps job")
    end
end)

--- Save a real legacy claim so the checksum and load path both cover the old claimant.
case("a saved helper:autodrive job reopens without the adapter", function()
    local w = driveWorld()
    local board = w.mod.state.view.board
    local epoch = Board.get(board, "j").claimEpoch
    assert(Board.handOff(board, "j", "player", epoch, "helper:autodrive"))
    save(w)
    expectEqual(w.files[PATH]["bullshiftJobBoard.jobs.job(0)#claimant"], "helper:autodrive", "saved")
    local again = resume(w.files)
    local job = assert(Board.get(again.mod.state.view.board, "j"))
    expectEqual(job.state, "open", "reopened")
    expectEqual(job.claimant, nil, "released")
    assert(View.act(again.mod.state.view))
    expectEqual(job.claimant, "player", "claimable")
end)

--- A plain vehicle starts quietly, and its claimed job is available again after reload.
case("native handover starts quietly and reopens on load", function()
    local w = helperWorld()
    w.mod:update(500)
    local before = #w.printed
    press(w, "BULLSHIFT_HELPER")
    expectEqual(w.aiActive, true, "driving")
    expectEqual(w.helperStarts, 1, "one native job")
    expectEqual(#w.printed, before, "no refusal")
    expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "helper:native", "claim")
    save(w)
    expectEqual(w.files[PATH]["bullshiftJobBoard.jobs.job(0)#claimant"], "helper:native", "saved")
    local again = resume(w.files)
    local job = assert(Board.get(again.mod.state.view.board, "j"))
    expectEqual(job.state, "open", "reopened")
    expectEqual(job.claimant, nil, "released")
end)

case("hand over in the vehicle", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    expectEqual(w.helperStarts, 1, "helper job started")
    expectEqual(w.startedPlan.vehicle, w.vehicle, "vehicle")
    expectEqual(w.startedPlan.loading, w.northStation, "loading station")
    expectEqual(w.startedPlan.unloading, w.southStation, "unloading station")
    expectEqual(w.startedPlan.fillType, 1, "fill type")
    expectEqual(w.startedPlan.looping, false, "single trip")
    expectEqual(w.startedPlan.applied.mission, g_currentMission, "mission")
    expectEqual(w.startedPlan.applied.farm, 7, "applied farm")
    expectEqual(w.startedPlan.validatedFarm, 7, "validated farm")
    expectEqual(w.startedFarm, 7, "started farm")
    w.mod.state.notice = "bullshift_notice_save_off"
    local drawn = frame(w)
    assert(drawn:find("<bullshift_drive_to_source>", 1, true), "guidance line")
    expectEqual(w.drawn[1].text, "<bullshift_notice_save_off>", "notice line")
    expectEqual(w.drawn[#w.drawn].text, "<bullshift_auto_driving>", "helper line below guidance")
    for i = 1, #w.drawn - 1 do -- bound: notice, guidance and helper lines
        expectEqual(w.drawn[i].y > w.drawn[i + 1].y, true, "non-overlapping row " .. i)
    end
    expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "helper:native", "claimant")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(frame(w), "", "hidden while dialog open")
    local cell = assert(w.gui.current.jobList.cells[1]).attributes
    expectEqual(cell.claimant.text, "<bullshift_claimant_helper>", "dialog helper claimant")
    w.gui.current:onClickBack()
    w.mod.state.dialog = nil
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    assert(frame(w):find("<bullshift_claimant_helper>", 1, true), "text board helper claimant")
end)

case("player leaves the vehicle, helper keeps driving", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    w.walking = true
    helperSample(w, -200, 0)
    helperSample(w, -200, 50, true)
    expectEqual(w.lastNode, 17, "helper vehicle tracked on foot")
    expectEqual(w.onMap.name, "South", "marker moved to destination")
    expectEqual(Board.get(w.mod.state.view.board, "j").state, "active", "active after load")
    w.walking, w.currentVehicle = false, w.otherVehicle
    helperSample(w, 250, 50)
    expectEqual(w.lastNode, 17, "helper vehicle tracked while player drives another")
    helperSample(w, 250, 0, true)
    expectHaul(w, 50, 50, 2)
    expectEqual(Board.get(w.mod.state.view.board, "j").state, "finished", "delivery finished job")
    expectEqual(w.helperStops, 1, "stopped on completion")
end)

case("take back", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    helperSample(w, -200, 0)
    helperSample(w, -200, 50, true)
    helperSample(w, 250, 50)
    helperSample(w, 250, 25)
    w.walking = true
    press(w, "BULLSHIFT_HELPER")
    expectEqual(w.helperStops, 1, "stopJob called once")
    expectEqual(w.stoppedJob, w.startedJob, "stopped active job")
    expectEqual(w.stoppedMessage, w.stopMessage, "stop message passed")
    local job = assert(Board.get(w.mod.state.view.board, "j"))
    expectEqual(job.claimant, "player", "held by player again")
    expectEqual(job.state, "active", "active state kept")
    expectHaul(w, 50, 25, 2)
    assert(frame(w):find("<bullshift_auto_manual>", 1, true), "manual takeover line")
    w.mod:update(500)
    expectEqual(w.helperStops, 1, "not stopped twice")
end)

case("game ends the helper job", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    w.mod:update(16)
    g_currentMission.aiSystem.activeJobs, w.aiActive = {}, false
    w.mod:update(16)
    w.mod:update(2900)
    local job = assert(Board.get(w.mod.state.view.board, "j"))
    expectEqual(job.claimant, "helper:native", "settling before 3 seconds")
    assert(frame(w):find("<bullshift_auto_driving>", 1, true), "still driving during settle")
    w.mod:update(100)
    expectEqual(job.state, "open", "handed back after settle")
    expectEqual(job.claimant, nil, "open on board")
    assert(frame(w):find("<bullshift_auto_ended>", 1, true), "ended reason shown on exit frame")
    w.mod:update(10)
    expectEqual(frame(w), "<bullshift_auto_ended>", "ended reason stays after guidance clears")
    w.mod:update(9980)
    expectEqual(frame(w), "<bullshift_auto_ended>", "reason still shown before 10 seconds")
    w.mod:update(10)
    expectEqual(frame(w), "", "reason gone after 10 seconds")
end)

case("key on foot, without a job, with a menu open, with no view", function()
    local noJob = newWorld(nil, stubDrive)
    start(noJob)
    attachHelper(noJob)
    press(noJob, "BULLSHIFT_HELPER")
    expectEqual(noJob.helperStarts, 0, "no job started")
    expectEqual(frame(noJob), "<bullshift_auto_job>", "shown without drive shell")
    local onFoot = helperWorld()
    onFoot.mod:update(500)
    onFoot.walking = true
    press(onFoot, "BULLSHIFT_HELPER")
    expectEqual(onFoot.helperStarts, 0, "on foot refused")
    assert(frame(onFoot):find("<bullshift_auto_vehicle>", 1, true), "vehicle prompt")
    local menuOpen = helperWorld()
    menuOpen.mod:update(500)
    menuOpen.gui.otherVisible = true
    press(menuOpen, "BULLSHIFT_HELPER")
    expectEqual(menuOpen.helperStarts, 0, "blocked by open menu")
    expectEqual(Board.get(menuOpen.mod.state.view.board, "j").claimant, "player", "claimant unchanged")
    expectEqual(BullShiftAutoShell.line(menuOpen.mod.state.auto), nil, "no helper line while menu open")
    local files = savedFiles()
    files[PATH]["bullshiftJobBoard#formatVersion"] = 3
    local noView = newWorld(files)
    start(noView)
    press(noView, "BULLSHIFT_HELPER")
    expectEqual(printed(noView, " failed: "), 0, "no error without view")
    expectEqual(frame(noView), NOT_LOADED, "unread notice untouched")
end)

local HELPER_MISSING = {
    { "g_currentMission.getIsServer", function() g_currentMission.getIsServer = nil end },
    { "g_currentMission.aiSystem.getAILimitedReached",
        function() g_currentMission.aiSystem.getAILimitedReached = nil end },
    { "g_currentMission.aiSystem.startJob", function() g_currentMission.aiSystem.startJob = nil end },
    { "g_currentMission.aiSystem.stopJob", function() g_currentMission.aiSystem.stopJob = nil end },
    { "g_currentMission.aiSystem.activeJobs", function() g_currentMission.aiSystem.activeJobs = nil end },
    { "g_currentMission.aiJobTypeManager", function() g_currentMission.aiJobTypeManager = nil end },
    { "g_currentMission.aiJobTypeManager.getJobTypeIndexByName",
        function() g_currentMission.aiJobTypeManager.getJobTypeIndexByName = nil end },
    { "g_currentMission.aiJobTypeManager.createJob",
        function() g_currentMission.aiJobTypeManager.createJob = nil end },
    { "AIMessageSuccessStoppedByUser", function() AIMessageSuccessStoppedByUser = nil end },
    { "AIMessageSuccessStoppedByUser.new", function() AIMessageSuccessStoppedByUser.new = nil end },
    { "g_localPlayer.farmId", function() g_localPlayer.farmId = nil end },
    { "g_fillTypeManager.getFillTypeIndexByName",
        function() g_fillTypeManager.getFillTypeIndexByName = nil end },
}

case("native check refusal logs detail and displays safe text after the translation", function()
    local w = helperWorld()
    w.validation = "Hof\n gesperrt %s"
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    expectEqual(printed(w, "BullShift: native refused: Hof\\010 gesperrt %s"), 1, "escaped log")
    assert(frame(w):find("<bullshift_auto_check> - Hof gesperrt %s", 1, true))
    expectEqual(w.helperStarts, 0, "no start")
end)

case("helper limit reached; not the server; each engine name missing", function()
    for _, flag in ipairs({ "limitReached", "clientOnly" }) do -- bound: two refusal flags
        local w = helperWorld()
        w[flag] = true
        w.mod:update(500)
        press(w, "BULLSHIFT_HELPER")
        expectEqual(w.helperStarts, 0, flag .. " refused")
        expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "player", flag .. " claimant")
        local drawn = frame(w)
        assert(drawn:find("<bullshift_drive_to_source>", 1, true), flag .. " guidance")
        assert(drawn:find("<bullshift_auto_check>", 1, true), flag .. " reason")
        boardStillWorks(w)
    end
    for _, entry in ipairs(HELPER_MISSING) do -- bound: twelve helper engine names
        local name = entry[1]
        local w = helperWorld()
        w.mod:update(500)
        entry[2]()
        local before = #w.printed
        press(w, "BULLSHIFT_HELPER")
        -- Without the lookup the flush loses empty-unit capacity, so neither press reaches a driver.
        local missingLookup = name == "g_fillTypeManager.getFillTypeIndexByName"
        local checks = missingLookup and 0 or 2
        local plan = assert(BullShiftDriveShell.plan(w.mod.state.drive))
        expectEqual(plan.capacity, missingLookup and 0 or 100, name .. " capacity after flush")
        expectEqual(printed(w, "BullShift: native refused: "), checks / 2, name .. " checks after first press")
        press(w, "BULLSHIFT_HELPER")
        expectEqual(w.helperStarts, 0, name .. " refused")
        expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "player", name .. " claimant")
        expectEqual(printed(w, "BullShift: " .. name .. " is missing in this game version, "), 1, name .. " line")
        expectEqual(printed(w, "BullShift: native refused: "), checks, name .. " once per check")
        expectEqual(#w.printed, before + 1 + checks, name .. " one missing name plus refusals")
        w.mod:update(16)
        local drawn = frame(w)
        assert(drawn:find("<bullshift_drive_to_source>", 1, true), name .. " guidance")
        assert(drawn:find("<bullshift_auto_check>", 1, true), name .. " reason")
        boardStillWorks(w)
    end
end)

case("save while the helper drives, load again", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    helperSample(w, -200, 0)
    helperSample(w, -200, 50, true)
    helperSample(w, 250, 50)
    helperSample(w, 250, 25, true)
    expectEqual(Board.get(w.mod.state.view.board, "j").claimant, "helper:native", "driving before save")
    save(w)
    expectEqual(w.files[PATH]["bullshiftJobBoard.jobs.job(0)#claimant"], "helper:native", "saved helper claim")
    for _, withGuidance in ipairs({ true, false }) do -- bound: reload with and without guidance
        local again = withGuidance and resume(w.files) or newWorld(w.files, function() g_localPlayer = nil end)
        if not withGuidance then start(again) end
        local job = assert(Board.get(again.mod.state.view.board, "j"))
        expectEqual(job.state, "open", "job reopened")
        expectEqual(job.claimant, nil, "nobody holds it")
        expectHaul(again, 50, 25, 2)
    end
end)

case("guidance becomes unavailable during a trip", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    w.mod:update(16)
    expectEqual(w.onMap, w.hotspot, "marker active")
    getSplineLength = nil
    w.mod:update(16)
    expectEqual(w.onMap, nil, "marker cleaned up")
    expectEqual(frame(w), "<bullshift_auto_driving>", "helper line stays without guidance")
    g_currentMission.aiSystem.activeJobs, w.aiActive = {}, false
    w.mod:update(16)
    w.mod:update(3000)
    local job = assert(Board.get(w.mod.state.view.board, "j"))
    expectEqual(job.state, "open", "handed back without guidance")
    expectEqual(job.claimant, nil, "unclaimed")
    expectEqual(frame(w), "<bullshift_auto_ended>", "exit reason shown")
end)

case("guidance raises during a trip", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    w.mod:update(16)
    local realTick = BullShiftDriveShell.tick
    BullShiftDriveShell.tick = function() error("guidance broke mid-trip") end
    local ok, problem = pcall(function()
        g_currentMission.aiSystem.activeJobs, w.aiActive = {}, false
        for _ = 1, 4 do w.mod:update(1000) end -- bound: four one-second frames
    end)
    BullShiftDriveShell.tick = realTick
    assert(ok, problem)
    expectEqual(printed(w, "guidance broke mid-trip"), 1, "logged once")
    local job = assert(Board.get(w.mod.state.view.board, "j"))
    expectEqual(job.state, "open", "still polled and handed back")
    expectEqual(job.claimant, nil, "unclaimed")
    assert(frame(w):find("<bullshift_auto_ended>", 1, true), "exit line shown")
end)

case("AutoShell or HelperDriver not loaded", function()
    for _, globalName in ipairs({ "BullShiftAutoShell", "BullShiftHelperDriver" }) do -- bound: two helper modules
        loadDrive()
        local saved = _G[globalName]
        local w = newWorld(nil, function(world)
            stubDrive(world)
            _G[globalName] = nil
        end)
        _G[globalName] = saved
        start(w)
        expectEqual(printed(w, "AutoShell or HelperDriver is not loaded"), 1, globalName .. " line")
        expectEqual(w.mod.state.auto, nil, globalName .. " auto nil")
        local view = w.mod.state.view
        assert(Board.add(view.board,
            { id = "j", source = "North", destination = "South", cargo = "Wheat", quantity = 50 }))
        assert(View.act(view))
        press(w, "BULLSHIFT_HELPER")
        w.mod:update(500)
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true), globalName .. " guidance works")
        expectEqual(w.onMap.name, "North", globalName .. " marker works")
        boardStillWorks(w)
    end
    local realNew = BullShiftAutoShell.new
    BullShiftAutoShell.new = function() return nil, "bullshift_auto_driver" end
    local ok, w = pcall(driveWorld)
    BullShiftAutoShell.new = realNew
    assert(ok, w)
    expectEqual(printed(w, "bullshift_auto_driver"), 1, "nil reason logged")
    expectEqual(w.mod.state.auto, nil, "helper off for session")
    w.mod:update(500)
    assert(frame(w):find("<bullshift_drive_to_source>", 1, true), "guidance works on nil auto")
    boardStillWorks(w)
end)

case("map closes during a trip", function()
    local w = helperWorld()
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    w.mod:update(16)
    expectEqual(w.onMap, w.hotspot, "marker live")
    w.mod:deleteMap()
    expectEqual(w.mod.state, nil, "no state left")
    expectEqual(w.onMap, nil, "marker removed")
    expectEqual(w.removes, 1, "hotspot removed")
    expectEqual(w.deletes, 1, "hotspot deleted")
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    expectEqual(frame(w), "", "nothing drawn after close")
    expectEqual(printed(w, " failed: "), 0, "nothing raised")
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
    assert(BullShiftBoardSave.write(board, { setString = set, setInt = set }, assert(Receipts.new("bullshift"))))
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
    expectEqual(world.files[PREVIOUS]["bullshiftJobBoard.jobs.job(0)#cargo"], "Wheat", "first board cargo")
    expectEqual(world.files[PREVIOUS]["bullshiftJobBoard.jobs.job(1)#cargo"], nil, "first board has one job")
    expectEqual(world.files[PATH]["bullshiftJobBoard.jobs.job(0)#cargo"], "Wheat", "second board first cargo")
    expectEqual(world.files[PATH]["bullshiftJobBoard.jobs.job(1)#cargo"], "Barley", "second board second cargo")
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
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    world.gui.current:onClickAct()
    addAnother(world)
    swapSave(world)
    expectEqual(jobs(world.files, PREVIOUS), 1, "second file count as loaded")
    expectEqual(world.files[PREVIOUS]["bullshiftJobBoard.jobs.job(0)#state"], "open", "second file job state as loaded")
    expectEqual(jobs(world.files, PATH), 2, "board file count after change")
    expectEqual(world.files[PATH]["bullshiftJobBoard.jobs.job(0)#state"], "claimed", "board file job state changed")
    press(world, "BULLSHIFT_BOARD_TOGGLE")
    world.gui.current.jobList:selectIndex(2)
    world.gui.current:onClickAct()
    closeBoard(world)
    swapSave(world)
    expectEqual(world.files[PREVIOUS]["bullshiftJobBoard.jobs.job(1)#state"], "open", "stored after save stays separate")
    expectEqual(world.files[PATH]["bullshiftJobBoard.jobs.job(1)#state"], "claimed", "board file reflects second change")
    noLeak(world)
end)

case("board file damaged after two saves: load gives the board before, with the notice; next swap save writes both",
    function()
        local saved = twiceSwapped()
        saved.files[PATH] = {}
        local world = newWorld(saved.files)
        start(world)
        expectEqual(printed(world, "BullShift: job board ready, 1 jobs"), 1, "loaded from second file")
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
        expectEqual(printed(world, "BullShift: the earlier board was not kept in " .. TEMP_PREVIOUS), 1, index .. " line")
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
            expectEqual(printed(world, "BullShift: the board was not saved to " .. TEMP_PATH), 1, index .. " failure line")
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
    local otherMain = otherSlot .. "/bullshiftJobBoard.xml"
    local otherPrev = otherSlot .. "/bullshiftJobBoardPrevious.xml"
    local fresh = newWorld()
    fresh.files[otherMain] = boardFileWith("Corn")
    fresh.files[otherPrev] = boardFileWith("Oats")
    start(fresh)
    addJob(fresh)
    closeBoard(fresh)
    swapSave(fresh, otherSlot)
    expectEqual(fresh.files[otherPrev], nil, "fresh career leaves no second file")
    expectEqual(fresh.files[otherMain]["bullshiftJobBoard.jobs.job(0)#cargo"], "Wheat", "fresh career board file")
    local ongoing = newWorld()
    start(ongoing)
    addJob(ongoing)
    closeBoard(ongoing)
    swapSave(ongoing)
    addAnother(ongoing)
    ongoing.files[otherMain] = boardFileWith("Corn")
    ongoing.files[otherPrev] = boardFileWith("Oats")
    swapSave(ongoing, otherSlot)
    expectEqual(ongoing.files[otherPrev]["bullshiftJobBoard.jobs.job(0)#cargo"], "Wheat", "second file has own game only")
    expectEqual(jobs(ongoing.files, otherPrev), 1, "second file count")
    expectEqual(ongoing.files[otherMain]["bullshiftJobBoard.jobs.job(0)#cargo"], "Wheat", "board file first job")
    expectEqual(ongoing.files[otherMain]["bullshiftJobBoard.jobs.job(1)#cargo"], "Barley", "board file second job")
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
            function(files) files[PATH]["bullshiftJobBoard#formatVersion"] = 3 end,
        }
        for index, prepare in ipairs(setups) do -- bound: two refused setups
            local files = twiceSaved()
            prepare(files)
            local beforeMain, beforePrev = copy(files[PATH]), copy(files[PREVIOUS])
            local world = newWorld(files)
            start(world)
            expectEqual(frame(world), NOT_LOADED, index .. " refused at load")
            press(world, "BULLSHIFT_BOARD_TOGGLE")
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

local UNREAD = "/profile/modSettings/FS25_BullShift/unread/save/"
local KEPT = UNREAD .. "bullshiftJobBoard.xml"
local KEPT_PREVIOUS = UNREAD .. "bullshiftJobBoardPrevious.xml"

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
    expectEqual(sameTable(world.files[BACKUP_DIRECTORY .. "/bullshiftJobBoard.xml"], main), true, "original intact")
    copyFile = working
    swapSave(world)
    expectEqual(sameTable(world.files[PATH], main), true, "second swap restored main bytes")
    expectEqual(sameTable(world.files[PREVIOUS], earlier), true, "second swap restored previous bytes")
    expectEqual(sameTable(world.files[KEPT], main), true, "main copy intact")
    expectEqual(sameTable(world.files[KEPT_PREVIOUS], earlier), true, "previous copy intact")
    expectEqual(frame(world), NOT_LOADED, "never loaded as a board")
    expectEqual(printed(world, "was not carried"), 2, "one failure per file")
    expectEqual(table.concat(world.folders, " "), "/profile/modSettings /profile/modSettings/FS25_BullShift "
        .. "/profile/modSettings/FS25_BullShift/unread /profile/modSettings/FS25_BullShift/unread/save", "all levels once")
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
        files[PATH]["bullshiftJobBoard#formatVersion"] = 3
        local world = newWorld(files, entry[2])
        start(world)
        swapSave(world)
        expectEqual(printed(world, "saving the job board failed"), 0, label .. " nothing raised")
        expectEqual(frame(world), NOT_LOADED, label .. " notice stays NOT_LOADED")
        expectEqual(world.files[PATH], nil, label .. " no rewritten fallback file")
        expectEqual(world.files[BACKUP_DIRECTORY .. "/bullshiftJobBoard.xml"] ~= nil, true, label .. " backup has file")
        expectEqual(printed(world, PATH .. " was not carried"), 1, label .. " one line naming source")
        expectEqual(printed(world, "savegameBackup"), 1, label .. " names savegameBackup")
        if label == "missing" then
            expectEqual(printed(world, "BullShift: copyFile is missing in this game version, "), 1, "missing reported")
        elseif label == "raising" then
            expectEqual(printed(world, "copy broke"), 1, "raise reason logged")
        end
        noLeak(world)
    end
end)

case("same directory as loaded: copyFile not called", function()
    local calls = 0
    local files = twiceSaved()
    files[PATH]["bullshiftJobBoard#formatVersion"] = 3
    local world = newWorld(files, function(w)
        local realCopy = copyFile
        copyFile = function(...)
            calls = calls + 1
            return realCopy(...)
        end
        w.files["/other/bullshiftJobBoard.xml"] = { kept = "already-there" }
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
    expectEqual(world.files["/other/bullshiftJobBoard.xml"].kept, "already-there", "target file untouched")
    expectEqual(world.files["/other/bullshiftJobBoardPrevious.xml"].raw, "second-file", "absent file carried")
end)

--- Copy every file map entry so an independent restart cannot mutate a snapshot table in place.
local function cloneFiles(files)
    local out = {}
    for path, item in pairs(files) do -- bound: files in world
        out[path] = type(item) == "table" and copy(item) or item
    end
    return out
end

do
local OLD = DIRECTORY .. "/faeJobBoard.xml"
local OLD_PREVIOUS = DIRECTORY .. "/faeJobBoardPrevious.xml"

--- Read the two BOM-prefixed game files as text. Change only the first quantity digit in a damaged copy.
local function fixture(name, damaged)
    local file = assert(io.open(specDir .. "/../fixtures/fae_0_1_0_" .. name .. ".xml", "rb"))
    local text = assert(file:read("*a"))
    assert(file:close())
    text = text:gsub("^\239\187\191", "")
    if damaged then
        local digit = assert(text:match('quantity="(%d)'))
        text = text:gsub('quantity="%d', 'quantity="' .. (tonumber(digit) % 9 + 1), 1)
    end
    local root, attrs = text:match("<(%w+)%s+([^>]*)>")
    expectEqual(root, "faeJobBoard", "fixture root")
    local xml, records = {}, {}
    for key, value in attrs:gmatch('(%w+)="([^"]*)"') do -- bound: root attributes in one fixture
        xml[root .. "#" .. key] = assert(tonumber(value))
    end
    for job in text:gmatch("<job%s+([^>]+)/>") do -- bound: job tags in one fixture
        local prefix = root .. ".jobs.job(" .. #records .. ")#"
        local row = {}
        for key, value in job:gmatch('(%w+)="([^"]*)"') do -- bound: job attributes in one tag
            xml[prefix .. key] = value
            row[key] = tonumber(value) or value
        end
        records[#records + 1] = row
    end
    expectEqual(#records, xml[root .. "#jobCount"], "fixture count")
    return xml, records
end

--- Compare every saved field in both directions, including job ids and absent optional fields.
local function expectImported(world, records, name)
    local actual = assert(Board.toRecords(world.mod.state.view.board))
    expectEqual(#actual, #records, "imported job count")
    for index, row in ipairs(records) do -- bound: fixture jobs
        expectEqual(sameTable(actual[index], row), true, "all fields of " .. row.id)
    end
    expectEqual(printed(world, "imported " .. name .. ", " .. #records .. " jobs"), 1, "import log")
    expectEqual(printed(world, "imported "), 1, "one import")
    noLeak(world)
end

--- Exercise both release saves without generating any expected fields through the writer.
case("both release boards import every job field from the old main file", function()
    for _, name in ipairs({ "open", "claimed" }) do -- bound: two release fixtures
        local xml, records = fixture(name)
        local world = newWorld({ [OLD] = xml })
        start(world)
        expectImported(world, records, "faeJobBoard.xml")
        expectEqual(world.mod.state.notice, nil, "main load")
        expectEqual(#assert(Receipts.list(world.mod.state.ledger)), 0, "empty ledger")
    end
end)

--- A plausible quantity still has to match the checksum written by the game.
case("one changed quantity digit refuses each release board with the checksum reason", function()
    for _, name in ipairs({ "open", "claimed" }) do -- bound: two release fixtures
        local world = newWorld({ [OLD] = fixture(name, true) })
        start(world)
        expectEqual(printed(world, OLD .. " was not read: the checksum of the save differs"), 1, "checksum log")
        expectEqual(frame(world), NOT_LOADED, "refusal notice")
        expectEqual(world.mod.state.view, nil, "board off")
        expectEqual(printed(world, "imported "), 0, "no import")
    end
end)

--- A missing, damaged or rejected old main must use the matching old second file.
case("old second file recovers a missing damaged or marked main", function()
    for _, mode in ipairs({ "missing", "damaged", "marked" }) do -- bound: three recovery causes
        local second, records = fixture("claimed")
        local files = { [OLD_PREVIOUS] = second }
        if mode ~= "missing" then files[OLD] = fixture("open", mode == "damaged") end
        if mode == "marked" then second["faeJobBoard#rejected"] = files[OLD]["faeJobBoard#checksum"] end
        local world = newWorld(files)
        start(world)
        expectImported(world, records, "faeJobBoardPrevious.xml")
        expectEqual(frame(world), FROM_PREVIOUS, mode)
        swapSave(world)
        expectEqual(jobs(files, PREVIOUS), #records, "stored second")
        expectEqual(files[PREVIOUS]["bullshiftJobBoard#rejected"], nil, "mark cleared")
        expectEqual(jobs(files, PATH), #records, "live board")
    end
end)

--- A future format blocks recovery. Other roots cannot supply a board under the old name.
case("old main refuses format three even with backup and refuses foreign roots", function()
    local future = fixture("open")
    future["faeJobBoard#formatVersion"] = 3
    local cases = {
        { [OLD] = future, [OLD_PREVIOUS] = fixture("claimed") },
        { [OLD] = { ["otherBoard#formatVersion"] = 1 } },
        { [OLD] = boardFileWith("wrong root") },
    }
    for index, files in ipairs(cases) do -- bound: three refused sources
        local world = newWorld(files)
        start(world)
        expectEqual(frame(world), NOT_LOADED, "refusal " .. index)
        expectEqual(world.mod.state.view, nil, "board off")
        local why = index == 1 and "format version 3" or "no format version"
        expectEqual(printed(world, why), 1, "refusal reason")
    end
end)

--- Count lookups as well as opens so even a speculative search of the old pair fails the case.
case("either current file excludes the old pair even on damage", function()
    for _, path in ipairs({ PATH, PREVIOUS }) do -- bound: two possible sole files
        for _, damaged in ipairs({ false, true }) do -- bound: readable and damaged
            local files = { [OLD] = fixture("open"), [OLD_PREVIOUS] = fixture("claimed") }
            files[path] = damaged and {} or boardFileWith("current")
            local world = newWorld(files)
            local exists, open, oldCalls = fileExists, loadXMLFile, 0
            --- Record any existence check on a legacy name.
            fileExists = function(file)
                if file == OLD or file == OLD_PREVIOUS then oldCalls = oldCalls + 1 end
                return exists(file)
            end
            --- Record any attempt to open a legacy file.
            loadXMLFile = function(id, file)
                if file == OLD or file == OLD_PREVIOUS then oldCalls = oldCalls + 1 end
                return open(id, file)
            end
            start(world)
            expectEqual(oldCalls, 0, "old file calls")
            expectEqual(printed(world, "imported "), 0, "no import")
            if damaged then
                expectEqual(frame(world), NOT_LOADED, "current refusal")
                expectEqual(world.mod.state.view, nil, "no stale board")
            else
                expectEqual(Board.get(world.mod.state.view.board, "job-1").cargo, "current", "current job")
                expectEqual(frame(world), path == PATH and "" or FROM_PREVIOUS, "notice")
            end
        end
    end
end)

--- Verify both independent copies and the next load after the game replaces the save directory.
case("both refused old files keep their names through the profile and folder swap", function()
    local main, earlier = fixture("open", true), fixture("claimed", true)
    local files = { [OLD] = copy(main), [OLD_PREVIOUS] = copy(earlier) }
    local world = newWorld(files, profile)
    start(world)
    expectEqual(frame(world), NOT_LOADED, "refused old pair")
    expectEqual(sameTable(files[UNREAD .. "faeJobBoard.xml"], main), true, "kept main")
    expectEqual(sameTable(files[UNREAD .. "faeJobBoardPrevious.xml"], earlier), true, "kept previous")
    swapSave(world)
    expectEqual(sameTable(files[OLD], main), true, "carried main")
    expectEqual(sameTable(files[OLD_PREVIOUS], earlier), true, "carried second")
    expectEqual(files[PATH], nil, "no new main")
    expectEqual(files[PREVIOUS], nil, "no new second")
    local again = newWorld(files)
    start(again)
    expectEqual(frame(again), NOT_LOADED, "refused again")
    expectEqual(again.mod.state.view, nil, "still off")
end)

--- Exercise the current writer on both destinations with a live change after import.
case("first save writes separate stored and live boards and leaves the old pair intact", function()
    for _, write in ipairs({ save, swapSave }) do -- bound: same folder and fresh folder
        local main, rows = fixture("claimed")
        local earlier = fixture("open")
        local files = { [OLD] = copy(main), [OLD_PREVIOUS] = copy(earlier) }
        local world = newWorld(files)
        start(world)
        expectImported(world, rows, "faeJobBoard.xml")
        expectEqual(Board.removeFinished(world.mod.state.view.board), 1, "retire first job")
        local create, roots = createXMLFile, {}
        --- Check the document root requested from the game as well as the attribute paths.
        createXMLFile = function(name, path, root)
            roots[path] = root
            return create(name, path, root)
        end
        write(world)
        expectEqual(world.mod.state.notice, nil, "save passed")
        expectEqual(roots[write == save and PATH or TEMP_PATH], "bullshiftJobBoard", "main root")
        expectEqual(roots[write == save and PREVIOUS or TEMP_PREVIOUS], "bullshiftJobBoard", "previous root")
        local folder = write == save and DIRECTORY or BACKUP_DIRECTORY
        expectEqual(sameTable(files[folder .. "/faeJobBoard.xml"], main), true, "original main")
        expectEqual(sameTable(files[folder .. "/faeJobBoardPrevious.xml"], earlier), true, "original second")
        if write == swapSave then
            expectEqual(files[OLD], nil, "no old main carried")
            expectEqual(files[OLD_PREVIOUS], nil, "no old second carried")
        end
        for _, path in ipairs({ PATH, PREVIOUS }) do -- bound: two new files
            expectEqual(files[path]["bullshiftJobBoard#formatVersion"], 2, "new root")
            expectEqual(files[path]["faeJobBoard#formatVersion"], nil, "no old root")
            local again = newWorld({ [path] = files[path] })
            start(again)
            local jobsNow, retired = Board.toRecords(again.mod.state.view.board)
            local removed = path == PATH and 1 or 0
            expectEqual(#jobsNow, #rows - removed, "saved count")
            expectEqual(#retired, removed, "retired count")
            expectEqual(retired[1], removed == 1 and rows[1].id or nil, "retired id")
            for index, job in ipairs(jobsNow) do -- bound: remaining fixture jobs
                expectEqual(sameTable(job, rows[index + removed]), true, "reloaded " .. job.id)
            end
        end
    end
end)

--- Failed writes must report the loss and leave both import sources alone.
case("failed import save reports the failure and never writes an old file", function()
    local main, earlier = fixture("open"), fixture("claimed")
    local files = { [OLD] = copy(main), [OLD_PREVIOUS] = copy(earlier) }
    local world = newWorld(files)
    start(world)
    world.only, world.failSave = PATH, true
    save(world)
    expectEqual(frame(world), NOT_SAVED, "failed save")
    expectEqual(jobs(files, PREVIOUS), 1, "imported backup")
    expectEqual(sameTable(files[OLD], main), true, "old main unchanged")
    expectEqual(sameTable(files[OLD_PREVIOUS], earlier), true, "old previous unchanged")
end)

--- A save that stops between its two files leaves the second one, and the next load takes that one alone.
case("import save that stops after the second file loads it next time and imports nothing twice", function()
    local main, rows = fixture("claimed")
    local files = { [OLD] = main }
    local world = newWorld(files)
    start(world)
    world.only, world.failSave = PATH, true
    save(world)
    expectEqual(files[PATH], nil, "no main file")
    local again = newWorld(files)
    start(again)
    expectEqual(frame(again), FROM_PREVIOUS, "second file")
    expectEqual(printed(again, "imported "), 0, "no second import")
    local loaded = assert(Board.toRecords(again.mod.state.view.board))
    expectEqual(#loaded, #rows, "every job once")
    for index, row in ipairs(rows) do -- bound: fixture jobs
        expectEqual(sameTable(loaded[index], row), true, "reloaded " .. row.id)
    end
end)

--- The checksum is the one the released 0.1.0 writer gives a board without jobs and retired ids.
case("an empty release board imports as an empty board that takes jobs", function()
    local world = newWorld({ [OLD] = {
        ["faeJobBoard#formatVersion"] = 1, ["faeJobBoard#jobCount"] = 0,
        ["faeJobBoard#retiredCount"] = 0, ["faeJobBoard#checksum"] = 354320300,
    } })
    start(world)
    expectImported(world, {}, "faeJobBoard.xml")
    expectEqual(world.mod.state.notice, nil, "no notice")
    addJob(world)
    closeBoard(world)
    save(world)
    expectEqual(jobs(world.files, PATH), 1, "new job saved")
    expectEqual(jobs(world.files, PREVIOUS), 0, "empty import kept as second file")
end)

--- Give a half delivery the test build's scope before computing its checksum, then move the XML paths.
local function oldDelivery()
    local state = halfDelivered().mod.state
    local records = assert(Receipts.toRecords(state.ledger))
    records.scope = "fae"
    local old, current = {}, {}
    --- Keep both root spellings for testing a valid but incorrectly scoped read-back.
    local function set(path, value)
        current[path] = value
        old[path:gsub("^bullshiftJobBoard", "faeJobBoard")] = value
    end
    local ledger = assert(Receipts.fromRecords(records, "fae"))
    local jobsBefore = assert(Board.toRecords(state.view.board))
    local board = assert(Board.fromRecords(jobsBefore, { "retired-before-import" }))
    assert(BullShiftBoardSave.write(board, { setString = set, setInt = set }, ledger))
    return old, current
end

--- A nonempty old ledger retains its measurements and id sequence in both new files.
case("old receipts survive a folder swap and still require an exact read back", function()
    local old, wrong = oldDelivery()
    local world = resume({ [OLD] = old })
    expectHaul(world, 50, 25, 2)
    swapSave(world)
    expectEqual(world.mod.state.notice, nil, "verified save")
    for _, path in ipairs({ PATH, PREVIOUS }) do -- bound: both new files
        expectEqual(world.files[path]["bullshiftJobBoard#receiptScope"], "bullshift", "upgraded scope")
        local again = resume({ [path] = world.files[path] })
        expectHaul(again, 50, 25, 2)
        local _, retired = Board.toRecords(again.mod.state.view.board)
        expectEqual(table.concat(retired), "retired-before-import", "old retired id")
    end
    local failed = resume({ [OLD] = copy(old) })
    failed.only = PATH
    --- Substitute a valid document with the original scope after the write.
    failed.damage = function(files, path) files[path] = wrong end
    save(failed)
    expectEqual(frame(failed), NOT_SAVED, "wrong scope")
    expectEqual(printed(failed, "the receipt scope differs"), 1, "scope compared")
    expectEqual(sameTable(failed.files[OLD], old), true, "old source intact")
end)
end

--- Finish and clear the selected job through the menu dialog, then close the board.
local function finishAndClearFirst(world)
    if not world.mod.state.view.open then
        press(world, "BULLSHIFT_BOARD_TOGGLE")
    end
    local dialog = assert(world.gui.current, "dialog")
    dialog.jobList:selectIndex(1)
    for _ = 1, 3 do -- bound: claim, start, finish
        dialog:onClickAct()
    end
    dialog:onClickClear()
    closeBoard(world)
end

--- Return the saved board file of a career that added one Wheat job, finished it and cleared it (0 jobs, 1 retired id).
local function clearedOneJobFile()
    local seed = newWorld()
    start(seed)
    addJob(seed)
    finishAndClearFirst(seed)
    save(seed)
    return copy(seed.files[PATH])
end

case("241 case 2: a failed board write stays refused after a restart and never overwrites the second file",
    function()
        local modes = { { "in-place", save, PATH }, { "swap", swapSave, TEMP_PATH } }
        for _, mode in ipairs(modes) do -- bound: two save modes
            local modeName, runSave, target = mode[1], mode[2], mode[3]
            for index, leave in ipairs(WRONG_LEFT) do -- bound: two leftovers
                local label = modeName .. "/" .. index
                local world = newWorld()
                start(world)
                addJob(world)
                closeBoard(world)
                runSave(world)
                addAnother(world)
                local empty = emptyBoardFile()
                local good = saveXMLFile
                saveXMLFile = function(id)
                    local path = world.open[id].path
                    local result = good(id)
                    if path ~= target then
                        return result
                    end
                    if index == 2 then
                        world.files[target] = copy(empty)
                    else
                        leave(world.files, target)
                    end
                    return false
                end
                runSave(world)
                saveXMLFile = good
                expectEqual(jobs(world.files, PATH), 0, label .. " wrong board left")
                expectEqual(jobs(world.files, PREVIOUS), 1, label .. " second file kept")
                expectEqual(frame(world), NOT_SAVED, label .. " failed save notice")
                local again = newWorld(cloneFiles(world.files))
                start(again)
                expectEqual(frame(again), FROM_PREVIOUS, label .. " recovery notice")
                expectEqual(printed(again, "BullShift: job board ready, 1 jobs"), 1, label .. " job kept")
                local why = index == 1 and "the checksum of the save differs" or "failed the check of the save before"
                expectEqual(printed(again, why), 1, label .. " reason")
                runSave(again)
                expectEqual(jobs(again.files, PATH), 1, label .. " saved main")
                expectEqual(jobs(again.files, PREVIOUS), 1, label .. " second file never overwritten")
                expectEqual(again.files[PREVIOUS]["bullshiftJobBoard.jobs.job(0)#cargo"], "Wheat", label .. " second cargo")
                expectEqual(frame(again), "", label .. " notice cleared")
                local third = newWorld(cloneFiles(again.files))
                start(third)
                expectEqual(frame(third), "", label .. " clean reload")
                expectEqual(printed(third, "BullShift: job board ready, 1 jobs"), 1, label .. " reload count")
                noLeak(third)
            end
        end
    end)

case("a rejected mark lets a different good board file load without a notice", function()
    local empty, oats = emptyBoardFile(), boardFileWith("Oats")
    local world = newWorld()
    start(world)
    addJob(world)
    closeBoard(world)
    swapSave(world)
    addAnother(world)
    local broken = breakWrites(world, TEMP_PATH, 1, 1, false, function(files) files[TEMP_PATH] = copy(empty) end)
    swapSave(world)
    broken.restore()
    expectEqual(world.files[PREVIOUS]["bullshiftJobBoard#rejected"], empty["bullshiftJobBoard#checksum"], "mark present")
    world.files[PATH] = oats
    local again = newWorld(cloneFiles(world.files))
    start(again)
    expectEqual(frame(again), "", "no notice")
    expectEqual(printed(again, "BullShift: job board ready, 1 jobs"), 1, "loaded main")
    expectEqual(printed(again, "loaded from " .. PREVIOUS), 0, "second file not used")
    press(again, "BULLSHIFT_BOARD_TOGGLE")
    expectEqual(again.gui.current.jobList.cells[1].attributes.cargo.text, "Oats", "main board cargo")
    noLeak(again)
end)

case("a good save whose checksum equals the earlier rejected mark loads without a notice", function()
    local cleared = clearedOneJobFile()
    local modes = { { "in-place", save, PATH }, { "swap", swapSave, TEMP_PATH } }
    for _, mode in ipairs(modes) do -- bound: two save modes
        local modeName, runSave, target = mode[1], mode[2], mode[3]
        local world = newWorld()
        start(world)
        addJob(world)
        closeBoard(world)
        runSave(world)
        addAnother(world)
        local broken = breakWrites(world, target, 1, 1, false, function(files) files[target] = copy(cleared) end)
        runSave(world)
        broken.restore()
        expectEqual(world.files[PREVIOUS]["bullshiftJobBoard#rejected"], cleared["bullshiftJobBoard#checksum"], modeName .. " mark")
        local again = newWorld(cloneFiles(world.files))
        start(again)
        expectEqual(frame(again), FROM_PREVIOUS, modeName .. " recovered")
        finishAndClearFirst(again)
        runSave(again)
        expectEqual(again.files[PATH]["bullshiftJobBoard#checksum"], cleared["bullshiftJobBoard#checksum"], modeName .. " same sum")
        expectEqual(again.files[PREVIOUS]["bullshiftJobBoard#rejected"], nil, modeName .. " mark cleared")
        local reloaded = newWorld(cloneFiles(again.files))
        start(reloaded)
        expectEqual(frame(reloaded), "", modeName .. " no notice")
        expectEqual(printed(reloaded, "BullShift: job board ready, 0 jobs"), 1, modeName .. " empty board loaded")
        expectEqual(printed(reloaded, "loaded from " .. PREVIOUS), 0, modeName .. " main file loaded")
        noLeak(reloaded)
    end
end)

case("first save of a new career failing with a wrong board file writes no second file", function()
    local empty = emptyBoardFile()
    local modes = { { "in-place", save, PATH }, { "swap", swapSave, TEMP_PATH } }
    for _, mode in ipairs(modes) do -- bound: two save modes
        for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
            local label = mode[1] .. "/" .. tostring(outcome)
            local world = newWorld()
            start(world)
            addJob(world)
            closeBoard(world)
            local broken = breakWrites(world, mode[3], 1, 1, outcome, function(files)
                files[mode[3]] = copy(empty)
            end)
            mode[2](world)
            broken.restore()
            expectEqual(world.files[PREVIOUS], nil, label .. " no second file")
            expectEqual(world.files[TEMP_PREVIOUS], nil, label .. " no temp second file")
            expectEqual(printed(world, "not marked"), 0, label .. " no mark line")
            expectEqual(printed(world, "not repaired"), 0, label .. " no repair line")
            expectEqual(printed(world, "saving the job board failed"), 0, label .. " nothing raised")
            expectEqual(frame(world), NOT_SAVED, label .. " notice")
            noLeak(world)
        end
    end
end)

--- Run one in-place failed save leaving `empty` at PATH while breaking writes `2..last` of PREVIOUS.
local function brokenMarkSave(empty, last, outcome, leave)
    local world = twoJobs()
    breakWrites(world, PATH, 1, 1, false, function(files) files[PATH] = copy(empty) end)
    local broken = breakWrites(world, PREVIOUS, 2, last, outcome, leave)
    save(world)
    return world, broken.count
end

case("a failed mark write logs once and leaves a readable second or main board file", function()
    local empty = emptyBoardFile()
    local markLine = "BullShift: the rejected board was not marked in " .. PREVIOUS .. ": "
    local repairLine = "BullShift: the second board file was not repaired in " .. PREVIOUS .. ": "
    for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
        local label = tostring(outcome)
        local unspoiled, tries1 = brokenMarkSave(empty, 9, outcome)
        expectEqual(tries1, 2, label .. " unspoiled tries")
        expectEqual(printed(unspoiled, markLine), 1, label .. " unspoiled line")
        expectEqual(printed(unspoiled, "not repaired"), 0, label .. " unspoiled repair line")
        expectEqual(printed(unspoiled, "saving the job board failed"), 0, label .. " unspoiled raised")
        expectEqual(jobs(unspoiled.files, PREVIOUS), 1, label .. " readable second file")
        noLeak(unspoiled)
        local repaired, tries2 = brokenMarkSave(empty, 2, outcome, spoilPrevious)
        expectEqual(tries2, 3, label .. " repaired tries")
        expectEqual(printed(repaired, markLine), 1, label .. " repaired mark line")
        expectEqual(printed(repaired, "not repaired"), 0, label .. " repaired quiet")
        expectEqual(jobs(repaired.files, PREVIOUS), 1, label .. " repaired second file")
        noLeak(repaired)
        local bothBroken, tries3 = brokenMarkSave(empty, 9, outcome, spoilPrevious)
        expectEqual(tries3, 3, label .. " single repair try only")
        expectEqual(printed(bothBroken, markLine), 1, label .. " both mark line")
        expectEqual(printed(bothBroken, repairLine), 1, label .. " both repair line")
        expectEqual(printed(bothBroken, "saving the job board failed"), 0, label .. " both raised")
        expectEqual(jobs(bothBroken.files, PATH), 0, label .. " readable board file left")
        noLeak(bothBroken)
    end
    local badMark = twoJobs()
    breakWrites(badMark, PATH, 1, 1, false, function(files) files[PATH] = copy(empty) end)
    badMark.only = PREVIOUS
    local count = 0
    badMark.damage = function(files, path)
        count = count + 1
        if count == 2 then files[path]["bullshiftJobBoard#rejected"] = nil end
    end
    save(badMark)
    expectEqual(printed(badMark, "the rejected mark differs"), 1, "unchecked mark caught")
    expectEqual(jobs(badMark.files, PREVIOUS), 1, "repaired unmarked second file")
    noLeak(badMark)
end)

--- Snapshot every file immediately after the chosen write. Later repairs and folder swaps run on live files only.
local function filesAfterWrite(world, stopAt, sequence)
    local write, writes, snapshot = saveXMLFile, 0, nil
    saveXMLFile = function(id)
        local result = write(id)
        writes = writes + 1
        if writes == stopAt then
            snapshot = cloneFiles(world.files)
        end
        return result
    end
    sequence(world)
    saveXMLFile = write
    return assert(snapshot, "missing write " .. stopAt)
end

--- Fail the first temporary main write, leaving a readable wrong board, then save normally.
local function runUntilWrite(stopAt, empty)
    local world = twiceSwapped()
    addAnother(world)
    local broken = breakWrites(world, TEMP_PATH, 1, 1, false, function(files) files[TEMP_PATH] = copy(empty) end)
    local snapshot = filesAfterWrite(world, stopAt, function(w)
        swapSave(w)
        swapSave(w)
    end)
    broken.restore()
    return snapshot
end

--- Snapshot the in-place save that clears a matching rejection mark just after write `stopAt`.
local function stopInPlaceClear(cleared, stopAt)
    local seed = newWorld()
    start(seed)
    addJob(seed)
    closeBoard(seed)
    save(seed)
    addAnother(seed)
    local failFirst = breakWrites(seed, PATH, 1, 1, false, function(files) files[PATH] = copy(cleared) end)
    save(seed)
    failFirst.restore()
    local resumed = newWorld(cloneFiles(seed.files))
    start(resumed)
    finishAndClearFirst(resumed)
    return filesAfterWrite(resumed, stopAt, save)
end

case("stopping after each single write of a failed save and the good save after it loads a good board", function()
    local empty, cleared = emptyBoardFile(), clearedOneJobFile()
    for stopAt = 1, 5 do -- bound: three writes in failed swap save plus two in good swap save
        local files = runUntilWrite(stopAt, empty)
        expectEqual(jobs(files, TEMP_PREVIOUS), 2, "temporary backup at cutoff " .. stopAt)
        expectEqual(jobs(files, PATH), stopAt <= 3 and 2 or 0, "career at cutoff " .. stopAt)
        local temporary = { [2] = 0, [3] = 0, [5] = 3 }
        expectEqual(jobs(files, TEMP_PATH), temporary[stopAt], "temporary main at cutoff " .. stopAt)
        expectEqual(files[TEMP_PREVIOUS]["bullshiftJobBoard#rejected"] ~= nil, stopAt == 3, "mark at cutoff " .. stopAt)
        local again = newWorld(files)
        start(again)
        expectEqual(#assert(Board.list(again.mod.state.view.board)) >= 2, true, "swap stop " .. stopAt)
        noLeak(again)
    end
    for stopAt = 1, 2 do -- bound: two writes of an in-place good save clearing a matching mark
        local files = stopInPlaceClear(cleared, stopAt)
        expectEqual(files[PREVIOUS]["bullshiftJobBoard#rejected"] ~= nil, stopAt == 1, "in-place mark " .. stopAt)
        local restarted = newWorld(files)
        start(restarted)
        local expectedJobs = stopAt == 1 and 1 or 0
        expectEqual(#assert(Board.list(restarted.mod.state.view.board)), expectedJobs, "in-place stop " .. stopAt)
        expectEqual(frame(restarted), stopAt == 1 and FROM_PREVIOUS or "", "in-place notice " .. stopAt)
        noLeak(restarted)
    end
end)

case("a failed last repair write in recover logs once", function()
    for _, outcome in ipairs({ false, "raise" }) do -- bound: two outcomes
        local label = tostring(outcome)
        local world = threeJobs()
        breakWrites(world, PATH, 1, 1, false)
        local broken = breakWrites(world, PREVIOUS, 2, 9, outcome, spoilPrevious)
        save(world)
        saidOnce(world, label)
        expectEqual(broken.count, 3, label .. " single repair try")
        expectEqual(printed(world, "BullShift: the second board file was not repaired in " .. PREVIOUS .. ": "), 1,
            label .. " repair line")
        noLeak(world)
    end
end)

local function host()
    g_server = {}
    g_currentMission.userManager = { getUserByUserId = function(_, id) return id == 17 and {} or nil end }
end

-- The primary mod uses the full stub game. The other has a separate listener, mission and event registry.
local function connect(w)
    local other, queue = {}, {}
    local env = setmetatable({
        BullShiftMod = false, g_currentModDirectory = false, g_localPlayer = false,
        g_currentMission = { missionInfo = {}, playerUserId = 17, userManager = g_currentMission.userManager },
        g_client = {}, g_server = not g_server and {}, Utils = {}, addModEventListener = function() end,
        fileExists = function() return false end, print = function() end,
    }, { __index = _G })
    env._G = env
    stubNetwork(other, env)
    other.mod = setfenv(assert(loadfile(modPath)), env)()
    other.mod:loadMap("other")
    local server, client = g_server and w or other, g_server and other or w
    local up = { getIsServer = function() return true end }
    local down = { getIsServer = function() return false end }
    local function enqueue(event, from, to, target)
        local stream = {}
        event:writeStream(stream, from)
        expectEqual(stream[1], #stream - 1, "byte count")
        queue[#queue + 1] = { class = target.classes[event.name], stream = stream, connection = to }
    end
    function up:sendEvent(event) enqueue(event, self, down, server) end
    function down:sendEvent(event) enqueue(event, self, up, client) end
    local transport = g_server and env.g_client or g_client
    transport.getServerConnection = function() return up end
    w.server, w.client, w.queue = server.mod, client.mod, queue
end

local function drain(w)
    for _ = 1, 256 do -- bound: two boards of 117 parts plus requests and answers
        local packet = table.remove(w.queue, 1)
        if not packet then return end
        local event = assert(packet.class).emptyNew()
        event:readStream(packet.stream, packet.connection)
        expectEqual(#packet.stream, 0, "consumed")
    end
    error("loopback did not drain")
end

local function clientWorld()
    loadDrive()
    local w = newWorld(nil, function(world)
        stubDrive(world)
        attachHelper(world)
        g_client, g_currentMission.playerUserId = {}, 17
        g_currentMission.userManager = { getUserByUserId = function() return {} end }
        world.fileCalls = 0
        local function forbidden()
            world.fileCalls = world.fileCalls + 1
            error("client file call")
        end
        fileExists, loadXMLFile, createXMLFile = forbidden, forbidden, forbidden
        saveXMLFile, copyFile = forbidden, forbidden
    end)
    start(w)
    connect(w)
    return w
end

local function request(w, action)
    expectEqual(#w.queue, 1, "single " .. action)
    expectEqual(w.queue[1].class, w.server.link.ask, "request event")
    expectEqual(w.queue[1].stream[2], action, "action")
    drain(w)
end

local function publish(w)
    w.server:update(1000)
    drain(w)
end

case("single player sends no board events", function()
    local w = driveWorld(host)
    expectEqual(w.registrations, 3, "classes ready before join")
    local sends = 0
    g_client = { getServerConnection = function() sends = sends + 1 end }
    g_currentMission.playerUserId = 17
    for _ = 1, 10 do w.mod:update(1000) end -- bound: ten seconds
    expectEqual(sends, 0, "no hello")
    expectEqual(w.mod.link.count, 0, "no recipients")
    assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
end)

case("client load skips files and sends hello on the first update", function()
    local w = clientWorld()
    expectEqual(w.fileCalls, 0, "no lookup or load")
    expectEqual(w.mod.state.client, true, "client")
    expectEqual(w.mod.state.canSave, false, "save disabled")
    expectEqual(#Board.list(w.mod.state.view.board), 0, "empty")
    expectEqual(frame(w), "<bullshift_notice_waiting>", "waiting")
    expectEqual(#w.queue, 0, "no early hello")
    w.mod:update(16)
    request(w, "hello")
end)

case("first board refreshes the open dialog and stops hello", function()
    local w = clientWorld()
    seedJobs({ mod = w.server }, 2)
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(w.gui.current)
    expectEqual(dialog.messageText.text, "<bullshift_notice_waiting>", "pending")
    w.mod:update(16)
    request(w, "hello")
    expectEqual(#dialog.jobList.cells, 2, "rows")
    expectEqual(dialog.jobList.cells[2].attributes.cargo.text, "Cargo2", "second cargo")
    expectEqual(dialog.messageText.text, "", "cleared")
    expectEqual(w.mod.state.notice, nil, "no waiting")
    for _ = 1, 26 do w.mod:update(5000) end -- bound: beyond retry window
    expectEqual(#w.queue, 0, "no more hello")
end)

case("client retries hello every five seconds only 24 times and accepts a late board", function()
    local w = clientWorld()
    w.mod:update(16)
    for i = 1, 24 do -- bound: initial hello and 23 retries
        expectEqual(#w.queue, i, "attempt " .. i)
        expectEqual(w.queue[i].stream[2], "hello", "request kind")
        w.mod:update(4999)
        expectEqual(#w.queue, i, "too early")
        w.mod:update(1)
    end
    for _ = 1, 4 do w.mod:update(5000) end -- bound: four extra intervals
    expectEqual(#w.queue, 24, "no more attempts")
    expectEqual(frame(w), "<bullshift_notice_no_answer>", "timeout")
    expectEqual(printed(w, "no job board"), 1, "one timeout")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    drain(w)
    expectEqual(w.gui.current.messageText.text, "", "late board")
    expectEqual(w.mod.state.notice, nil, "late answer clears timeout")
end)

case("client add act release and clear each wait for a server board", function()
    local w = clientWorld()
    w.mod:update(16)
    request(w, "hello")
    local view = w.mod.state.view
    addJob(w)
    request(w, "add")
    expectEqual(#Board.list(view.board), 0, "pending add")
    publish(w)
    local dialog = assert(w.gui.current)
    expectEqual(#dialog.jobList.cells, 1, "added")
    for _, action in ipairs({ "claim", "handBack", "claim", "start", "finish" }) do -- bound: five steps
        local old = Board.get(view.board, "job-1").state
        if action == "handBack" then dialog:onClickRelease() else dialog:onClickAct() end
        request(w, action)
        expectEqual(Board.get(view.board, "job-1").state, old, "pending " .. action)
        publish(w)
        local job = Board.get(view.board, "job-1")
        expectEqual(job.state, Board.get(w.server.state.view.board, "job-1").state, action)
        assert(job.state ~= old, action .. " accepted")
    end
    dialog:onClickClear()
    request(w, "clear")
    expectEqual(#Board.list(view.board), 1, "pending clear")
    publish(w)
    expectEqual(#dialog.jobList.cells, 0, "cleared")
end)

--- Only the client that requested removal may act immediately on the replacement row.
case("a client distinguishes its clear from another player's clear", function()
    for _, mode in ipairs({ "remote", "own", "refused" }) do -- bound: three clear outcomes
        local w = clientWorld()
        seedJobs({ mod = w.server }, 2)
        local view = w.server.state.view
        for _ = 1, 3 do assert(View.act(view)) end -- bound: claim, start, finish
        w.mod:update(16)
        request(w, "hello")
        press(w, "BULLSHIFT_BOARD_TOGGLE")
        local dialog = assert(w.gui.current)
        if mode == "own" then
            dialog:onClickClear()
            request(w, "clear")
        else
            if mode == "refused" then
                dialog:onClickClear()
                w.queue[1].stream[2] = "invalid"
                drain(w)
                expectEqual(dialog.messageText.text, "<bullshift_shared_bad>", "server refused the request")
            end
            assert(View.clear(view))
        end
        publish(w)
        expectEqual(dialog.items[1].id, "job-2", "replacement row")
        dialog:onClickAct()
        if mode == "own" then
            request(w, "claim")
            expectEqual(Board.get(view.board, "job-2").state, "claimed", "accepted after own clear")
        else
            expectEqual(#w.queue, 0, "no request for neighbour")
            expectEqual(dialog.messageText.text, "<bullshift_reason_no_job>", "client refusal")
        end
    end
end)

--- Change the mirror behind the selected row to exercise the guard before any request is sent.
case("a client sends only the step displayed after selection", function()
    local w = clientWorld()
    seedJobs({ mod = w.server }, 2)
    local server = w.server.state.view.board
    local epoch = assert(Board.claim(server, "job-1", "driver"))
    assert(Board.start(server, "job-1", "driver", epoch))
    assert(Board.claim(server, "job-2", "driver"))
    w.mod:update(16)
    request(w, "hello")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    local dialog = assert(w.gui.current)
    expectEqual(dialog.actButton.text, "<bullshift_button_finish>", "initial step")
    dialog.jobList:selectIndex(2)
    expectEqual(dialog.actButton.text, "<bullshift_button_start>", "selected step")
    local mirror = w.mod.state.view.board
    assert(Board.start(mirror, "job-2", "driver", Board.get(mirror, "job-2").claimEpoch))
    dialog:onClickAct()
    expectEqual(#w.queue, 0, "no stale request")
    expectEqual(dialog.actButton.text, "<bullshift_button_finish>", "updated mirror step")
end)

case("a client board action never flushes", function()
    local w = clientWorld()
    w.mod:update(16)
    request(w, "hello")
    addJob(w)
    request(w, "add")
    publish(w)
    local flushes, flush = 0, BullShiftDriveShell.flush
    BullShiftDriveShell.flush = function(...)
        flushes = flushes + 1
        return flush(...)
    end
    local ok, problem = pcall(function()
        w.gui.current:onClickAct()
        request(w, "claim")
        publish(w)
        w.gui.current:onClickRelease()
        request(w, "handBack")
    end)
    BullShiftDriveShell.flush = flush
    assert(ok, problem)
    expectEqual(flushes, 0, "no flush on a client")
    expectEqual(w.mod.state.drive, nil, "no trip on a client")
end)

case("a host refusal appears on the open client message line", function()
    local w = clientWorld()
    seedJobs({ mod = w.server }, 1)
    assert(View.act(w.server.state.view))
    w.mod:update(16)
    request(w, "hello")
    press(w, "BULLSHIFT_BOARD_TOGGLE")
    w.gui.current:onClickRelease()
    request(w, "handBack")
    expectEqual(w.gui.current.messageText.text, "<bullshift_shared_taken>", "host owns job")
end)

case("client save touches no files or notices and helper and guidance stay off", function()
    local w = clientWorld()
    save(w)
    expectEqual(w.mod.state.notice, "bullshift_notice_waiting", "save while waiting")
    w.mod:update(16)
    request(w, "hello")
    save(w)
    expectEqual(w.gameSaves, 2, "game saves")
    expectEqual(w.fileCalls, 0, "no client files")
    expectEqual(w.mod.state.notice, nil, "no save notice")
    press(w, "BULLSHIFT_HELPER")
    expectEqual(frame(w), "<bullshift_notice_host_only>", "helper notice")
    expectEqual(w.helperStarts, 0, "no start")
    expectEqual(w.mod.state.auto, nil, "no auto")
    expectEqual(w.mod.state.drive, nil, "no drive")
    expectEqual(w.adds, 0, "no marker")
end)

case("a host delivery reaches the client and ten idle seconds send nothing", function()
    local w = driveWorld(host)
    connect(w)
    w.client:update(16)
    request(w, "hello")
    sampleAt(w, -200, 0)
    sampleAt(w, -200, 50, true)
    sampleAt(w, 250, 50)
    sampleAt(w, 250, 0, true)
    publish(w)
    expectHaul(w, 50, 50, 2)
    expectEqual(Board.get(w.client.state.view.board, "j").state, "finished", "delivered")
    for _ = 1, 10 do w.mod:update(1000) end -- bound: ten seconds
    expectEqual(#w.queue, 0, "no duplicate")
end)

case("helper handover before the first send interval reaches the client", function()
    local w = driveWorld(host)
    attachHelper(w)
    connect(w)
    w.client:update(16)
    request(w, "hello")
    w.mod:update(500)
    press(w, "BULLSHIFT_HELPER")
    expectEqual(w.helperStarts, 1, "started")
    publish(w)
    expectEqual(Board.get(w.client.state.view.board, "j").claimant, "helper:native", "handover")
end)

case("host tick publishes direct changes even without guidance", function()
    local w = driveWorld(host)
    connect(w)
    w.client:update(16)
    request(w, "hello")
    g_localPlayer = nil
    publish(w)
    assert(Board.start(w.mod.state.view.board, "j", "player", 1))
    publish(w)
    expectEqual(Board.get(w.client.state.view.board, "j").state, "active", "without guidance")
end)

case("host and offline reload reopen only remote player claims", function()
    local w = newWorld()
    start(w)
    seedJobs(w, 3)
    for i, claimant in ipairs({ "player", "player:1", "player:2" }) do -- bound: three holders
        assert(Board.claim(w.mod.state.view.board, "job-" .. i, claimant))
    end
    save(w)
    assert(w.files[PATH])
    for _, setup in ipairs({ host, false }) do -- bound: server and no role
        local again = newWorld(w.files, setup)
        start(again)
        local board = again.mod.state.view.board
        expectEqual(Board.get(board, "job-1").claimant, "player", "host")
        expectEqual(Board.get(board, "job-2").state, "open", "first guest")
        expectEqual(Board.get(board, "job-3").state, "open", "second guest")
    end
end)

case("second map reuses registered classes and starts both peers clean", function()
    local w = clientWorld()
    seedJobs({ mod = w.server }, 1)
    w.client:update(16)
    request(w, "hello")
    assert(View.act(w.client.state.view))
    request(w, "claim")
    publish(w)
    expectEqual(Board.get(w.client.state.view.board, "job-1").claimant, "player:1", "first map")
    w.server:deleteMap()
    w.client:deleteMap()
    expectEqual(next(w.server.link.clients), nil, "old clients")
    expectEqual(w.server.link.count, 0, "count")
    expectEqual(w.client.link.mirror.board, nil, "old board")
    expectEqual(dofile(modPath), w.client, "same mod")
    w.server:loadMap("next")
    start(w)
    expectEqual(w.registrations, 3, "one registration per class")
    seedJobs({ mod = w.server }, 2)
    w.client:update(16)
    request(w, "hello")
    expectEqual(#Board.list(w.client.state.view.board), 2, "lower revision on second map")
    assert(View.act(w.client.state.view))
    request(w, "claim")
    expectEqual(Board.get(w.server.state.view.board, "job-1").claimant, "player:1", "new first claimant")
end)

case("each missing network name leaves the host board save and guidance running", function()
    local names = { "BullShiftBoardEvents", "Event", "Event.new", "InitEventClass", "Class",
        "streamReadUInt8", "streamReadString", "streamWriteUInt8", "streamWriteString" }
    for _, name in ipairs(names) do -- bound: nine network dependencies
        local w = driveWorld(function()
            host()
            if name == "Event.new" then Event.new = nil else _G[name] = nil end
        end)
        expectEqual(w.mod.link, nil, name)
        expectEqual(printed(w, "board network"), 1, "one network line")
        expectEqual(printed(w, "board network: missing " .. name), 1, "reason " .. name)
        w.mod:update(500)
        assert(frame(w):find("<bullshift_drive_to_source>", 1, true), name)
        assert(View.act(w.mod.state.view))
        save(w)
        assert(w.files[PATH], name)
    end
end)

case("a tick error leaves guidance drawing and saving running", function()
    local w = driveWorld(host)
    local tick = Events.tick
    Events.tick = function() error("tick exploded") end
    w.mod:update(500)
    w.mod:update(500)
    Events.tick = tick
    expectEqual(printed(w, "tick exploded"), 1, "one network failure")
    expectEqual(w.adds, 1, "marker")
    assert(frame(w):find("<bullshift_drive_to_source>", 1, true))
    save(w)
    assert(w.files[PATH])
end)

case("server logs each tick refusal once and still publishes when guidance raises", function()
    local w = driveWorld(host)
    connect(w)
    w.client:update(16)
    request(w, "hello")
    local tick = Events.tick
    Events.tick = function(_, seconds) return nil, "tick refused " .. seconds end
    for _ = 1, 2 do -- bound: two repeats per reason
        w.mod:update(1000)
        w.mod:update(2000)
    end
    Events.tick = tick
    expectEqual(printed(w, "tick refused 1"), 1, "first reason")
    expectEqual(printed(w, "tick refused 2"), 1, "second reason")
    assert(View.release(w.mod.state.view))
    local drive = BullShiftDriveShell.tick
    BullShiftDriveShell.tick = function() error("guidance failed while publishing") end
    w.mod:update(1000)
    BullShiftDriveShell.tick = drive
    drain(w)
    expectEqual(printed(w, "guidance failed while publishing"), 1, "guidance ran")
    expectEqual(Board.get(w.client.state.view.board, "j").state, "open", "still published")
end)

case("a client without event registration cannot use files or edit locally", function()
    local w = newWorld(nil, function()
        g_client, InitEventClass = {}, nil
        fileExists = function() error("unexpected file lookup") end
    end)
    start(w)
    save(w)
    expectEqual(printed(w, "unexpected file lookup"), 0, "no lookup")
    expectEqual(w.mod.state.notice, "bullshift_notice_no_answer", "unavailable")
    addJob(w)
    expectEqual(#Board.list(w.mod.state.view.board), 0, "no local job")
    expectEqual(w.opened, 0, "no documents")
end)

Spec.run()

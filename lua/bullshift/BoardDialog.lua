-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Menu dialog controller of the bullshift job board.
--
-- Builds a DialogElement controller for mod/gui/BullShiftBoardDialog.xml without touching game globals:
-- `create(engine, hooks)` takes `{ Class, DialogElement }` in `engine` and the ten board callbacks in `hooks`
-- (`title`, `rows`, `message`, `labels`, `act`, `release`, `add`, `clear`, `opened`, `closed`). The controller
-- defines the dialog and SmoothList callbacks `onCreate`, `onOpen`, `onClose`, `getNumberOfItemsInSection`,
-- `populateCellForItemInSection`, `onListSelectionChanged`, `refresh`, `onClickAct`, `onClickRelease`,
-- `onClickAdd` and `onClickClear`. `onCreate` and `onOpen` wire the controller as `jobList`'s data source and
-- delegate. Every visible text in the dialog is written from Lua through `setText` on `onOpen` and `refresh`, so no
-- XML element relies on `$l10n_`; `onListSelectionChanged` updates `actButton`'s label from `hooks.labels(index)`
-- when the list holds jobs, without reloading, refreshing or changing the board. The `act`, `release` and `clear`
-- buttons are disabled when the list holds no job. Each action click reads `jobList:getSelectedIndexInSection()` at
-- click time. Act and release pass the displayed row's job id. Act also passes the step key stored with
-- the button caption on refresh or selection. Add and clear pass the index. Clear also passes the
-- selected id and returns it for a requested removal of that finished job. The dialog
-- refreshes after each click. No double-click handler is registered, so menu accept cannot fire twice.
--
-- Refresh tries to follow the selected job id. SmoothList:setSelectedIndex is unconfirmed in the public
-- documentation and has not been tried in the game. If the job moves and the list cannot select it,
-- or the job vanished unexpectedly, act and release pass nil until a new selection, opening or empty list.
--
-- Returns the controller, or `nil` plus a reason when `engine` or `hooks` is incomplete. Loaded with `source()` this
-- module defines the global `BullShiftBoardDialog`; loaded with `dofile` it also returns the table.

local BoardDialog = {}

local HOOK_NAMES = { "title", "rows", "message", "labels", "act", "release", "add", "clear", "opened", "closed" }
local COLUMNS = { "cargo", "quantity", "source", "destination", "state", "claimant" }

--- Check that `engine` provides `Class` and `DialogElement.new`; return nil when valid, else a reason.
local function engineProblem(engine)
    if type(engine) ~= "table" then
        return "engine must be a table"
    end
    if type(engine.Class) ~= "function" then
        return "engine.Class must be a function"
    end
    if type(engine.DialogElement) ~= "table" or type(engine.DialogElement.new) ~= "function" then
        return "engine.DialogElement.new must be a function"
    end
    return nil
end

--- Check that `hooks` is a table providing all ten callbacks; return nil when valid, else a reason.
local function hooksProblem(hooks)
    if type(hooks) ~= "table" then
        return "hooks must be a table"
    end
    for _, name in ipairs(HOOK_NAMES) do -- bound: ten hook names
        if type(hooks[name]) ~= "function" then
            return "hooks." .. name .. " must be a function"
        end
    end
    return nil
end

--- Set `element`'s text when the control is bound, replacing nil with the empty string.
local function setText(element, value)
    if element ~= nil then
        element:setText(value or "")
    end
end

--- Enable or disable a button control when it is bound.
local function setDisabled(button, disabled)
    if button ~= nil then
        button:setDisabled(disabled)
    end
end

--- Return the currently selected 1-based row index from `self.jobList`, or nil when no list is bound.
local function selectedIndex(self)
    if self.jobList == nil then
        return nil
    end
    return self.jobList:getSelectedIndexInSection()
end

--- A failed reselection uses the same refusal as a missing job.
local function selectedId(self)
    if self.selectionBlocked then return nil end
    local row = self.items[selectedIndex(self)]
    return row and row.id
end

--- Keep the untranslated step key with the caption that the player sees.
local function setActLabel(self, labels)
    setText(self.actButton, labels.act)
    self.displayedStep = labels.step
end

--- Write column headers, button captions, the empty-list line and button states onto `self`.
local function applyLabels(self, labels, hasJobs)
    setText(self.cargoHeader, labels.cargo)
    setText(self.quantityHeader, labels.quantity)
    setText(self.sourceHeader, labels.source)
    setText(self.destinationHeader, labels.destination)
    setText(self.stateHeader, labels.state)
    setText(self.claimantHeader, labels.claimant)
    setText(self.emptyText, not hasJobs and labels.empty or "")
    setText(self.backButton, labels.back)
    setActLabel(self, labels)
    setText(self.releaseButton, labels.release)
    setText(self.addButton, labels.add)
    setText(self.clearButton, labels.clear)
    setDisabled(self.actButton, not hasJobs)
    setDisabled(self.releaseButton, not hasJobs)
    setDisabled(self.clearButton, not hasJobs)
    setDisabled(self.addButton, false)
end

--- Wire `self` as `self.jobList`'s data source and delegate when the list control is bound.
local function bindList(self)
    local list = self.jobList
    if list == nil then
        return
    end
    list:setDataSource(self)
    if type(list.setDelegate) == "function" then
        list:setDelegate(self)
    end
end

--- Attach lifecycle, list data-source and delegate methods (`onCreate`, `onOpen`, `onClose`, list callbacks)
-- to `Dialog`.
local function attachLifecycle(Dialog, hooks)
    function Dialog:onCreate()
        bindList(self)
    end

    --- Start a fresh selection even when the previous row vanished while the dialog was closed.
    function Dialog:onOpen()
        local super = Dialog:superClass()
        if super ~= nil and type(super.onOpen) == "function" then
            super.onOpen(self)
        end
        bindList(self)
        self.items, self.selectionBlocked, self.clearingId = {}, false, nil
        hooks.opened()
        self:refresh()
    end

    function Dialog:onClose()
        hooks.closed()
        local super = Dialog:superClass()
        if super ~= nil and type(super.onClose) == "function" then
            super.onClose(self)
        end
    end

    function Dialog:getNumberOfItemsInSection()
        return #self.items
    end

    function Dialog:populateCellForItemInSection(_, _, index, cell)
        local row = self.items[index]
        local attributes = cell ~= nil and cell.attributes or nil
        if row == nil or attributes == nil then
            return
        end
        for _, column in ipairs(COLUMNS) do -- bound: six columns
            setText(attributes[column], row[column])
        end
    end

    --- Update the step for a new selection without reloading the list.
    -- Ignore callbacks from reload and programmatic selection until the final index is known.
    function Dialog:onListSelectionChanged(_, _, index)
        if self.refreshing then return end
        if #self.items == 0 then
            return
        end
        self.selectionBlocked = false
        setActLabel(self, hooks.labels(index) or {})
    end
end

--- Verify moves by reading the index back. A client can receive its own clear on a later refresh.
local function restoreSelection(self, id)
    if #self.items == 0 then
        self.selectionBlocked, self.clearingId = false, nil
        return
    end
    if not id or selectedId(self) == id then return end
    local list = self.jobList
    for index, row in ipairs(self.items) do -- bound: JobBoard.MAX_JOBS rows
        if row.id == id then
            if type(list.setSelectedIndex) == "function" then
                pcall(list.setSelectedIndex, list, index)
            end
            self.selectionBlocked = selectedIndex(self) ~= index
            return
        end
    end
    self.selectionBlocked = id ~= self.clearingId
    self.clearingId = nil
end

--- Ignore list callbacks throughout reload and any programmatic selection.
local function reloadList(self, id)
    self.jobList:reloadData()
    restoreSelection(self, id)
end

--- Attach `refresh` and the four button click handlers to `Dialog`.
local function attachActions(Dialog, hooks)
    --- Capture the previous id before replacing the rows. Always release the guard before rethrowing.
    function Dialog:refresh()
        local id = selectedId(self)
        local rows = hooks.rows()
        self.items = type(rows) == "table" and rows or {}
        if self.jobList ~= nil then
            self.refreshing = true
            local ok, problem = pcall(reloadList, self, id)
            self.refreshing = false
            if not ok then
                self.selectionBlocked = #self.items > 0
                error(problem, 0)
            end
        end
        local labels = hooks.labels(selectedIndex(self)) or {}
        setText(self.dialogTitle, hooks.title())
        setText(self.messageText, hooks.message())
        applyLabels(self, labels, #self.items > 0)
    end

    --- Submit the displayed action, then show the latest rows even when the action was stale.
    function Dialog:onClickAct()
        hooks.act(selectedId(self), self.displayedStep)
        self:refresh()
    end

    function Dialog:onClickRelease()
        hooks.release(selectedId(self))
        self:refresh()
    end

    function Dialog:onClickAdd()
        hooks.add(selectedIndex(self))
        self:refresh()
    end

    --- Only a deliberate clear may leave the replacement row immediately actionable.
    function Dialog:onClickClear()
        self.clearingId = hooks.clear(selectedIndex(self), selectedId(self))
        self:refresh()
    end
end

--- Create and return a DialogElement controller wired to `hooks`, or nil and the reason.
function BoardDialog.create(engine, hooks)
    local problem = engineProblem(engine) or hooksProblem(hooks)
    if problem ~= nil then
        return nil, problem
    end
    local Dialog = {}
    local dialogMt = engine.Class(Dialog, engine.DialogElement)
    attachLifecycle(Dialog, hooks)
    attachActions(Dialog, hooks)
    local controller = engine.DialogElement.new(nil, dialogMt)
    controller.items = {}
    return controller
end

BullShiftBoardDialog = BoardDialog
return BoardDialog

-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Board transport for BullShiftMod (issue 152, VS08). Load after SharedBoard and BoardView.
-- For BullShiftMod integration, call new with game names and four hooks, then check role. On a client,
-- call hello on join and route view.send to BoardEvents.send. On a server, call tick with elapsed
-- seconds and supply the current view through board().
-- Only the server assigns claimants and applies requests. Clients may ask and display complete boards
-- via received, never edit their copies. refused gets a reason key. log gets transport diagnostics.
-- A hello sends all parts immediately. With peers, tick refreshes host changes and sends at most one
-- batch per second, checking departures every two seconds for up to 64 connections. Reset between maps
-- keeps the event classes. The reported user id is only a leave hint.
-- Farm rights, client receipts and measured delivery on clients are outside this module.
--
-- PlayerSetFarmEvent pattern. InitEventClass, userManager:getUserByUserId, connection:sendEvent and
-- g_client:getServerConnection():sendEvent are not on the public pages and have not been measured
-- in a two-player game. The g_currentMission.playerUserId field is also an unverified assumption.
-- Registration needs no live mission. Role, mission and connection methods are checked when used.

local Shared = BullShiftSharedBoard
local BoardEvents = {}
local BAD, MAX_CLIENTS, MAX_ASK = "bullshift_shared_bad", 64, 5

function BoardEvents.role(link)
    if type(link.env.g_server) == "table" then return "server" end
    if type(link.env.g_client) == "table" then return "client" end
end

-- Keep no disconnected peer alive just to suppress a repeat diagnostic.
local function logOnce(link, connection, text)
    connection = connection or link
    if link.logged[connection] then return end
    link.logged[connection] = true
    link.hooks.log(text)
end

local function canSend(link, connection)
    if type(connection) == "table" and type(connection.sendEvent) == "function" then return true end
    logOnce(link, connection, "missing connection.sendEvent")
    return nil, "missing connection.sendEvent"
end

local function transmit(link, connection, event)
    local ready, reason = canSend(link, connection)
    if not ready then return nil, reason end
    local ok, sent = pcall(connection.sendEvent, connection, event)
    if not ok or sent == false then
        logOnce(link, connection, "board sendEvent failed")
        return nil, "board sendEvent failed"
    end
    return true
end

local function sendParts(link, connection, peer, parts)
    for _, part in ipairs(parts) do -- bound: 117 SharedBoard parts
        if not transmit(link, connection, link.part.new(part)) then return end
    end
    peer.revision = tonumber(parts[1][1])
end

local function answer(link, connection, reason)
    -- Lower layers may return free text. Only keys and the empty success string cross the wire.
    if reason and not reason:match("^bullshift_[a-z_]+$") then reason = BAD end
    if reason == BAD then logOnce(link, connection, BAD) end
    return transmit(link, connection, link.answer.new({ reason or "" }))
end

local function ask(link, connection, payload)
    if not canSend(link, connection) then return end
    local peer = link.clients[connection]
    local view = link.hooks.board()
    if not view then return answer(link, connection, BAD) end
    if payload[1] == "hello" then
        local id = payload[2]
        if #payload ~= 2 or #id == 0 or #id > 256 or id:find("%c") then
            return answer(link, connection, BAD)
        end
        if not peer then
            if link.count >= MAX_CLIENTS then return answer(link, connection, BAD) end
            link.serial = link.serial + 1
            peer = { claimant = "player:" .. link.serial, userId = tonumber(id) or id, revision = 0 }
            link.clients[connection] = peer
            link.count = link.count + 1
        end
        local parts, reason = Shared.parts(view.shared)
        if not parts then return answer(link, connection, reason) end
        return sendParts(link, connection, peer, parts)
    end
    if not peer then return answer(link, connection, BAD) end
    local _, reason = Shared.apply(view.shared, peer.claimant, payload)
    return answer(link, connection, reason)
end

local function receivePart(link, connection, payload)
    local board, reason = Shared.receive(link.mirror, payload)
    if board == nil then logOnce(link, connection, reason) end
    if board then link.hooks.received(board) end
end

local function receiveAnswer(link, connection, payload)
    local key = payload[1]
    if key == "" then return end
    if not key:match("^bullshift_[a-z_]+$") then return logOnce(link, connection, BAD) end
    link.hooks.refused(key)
end

-- A bad byte count consumes no strings. A missing string must never shorten a request into a valid one.
local function readPayload(env, streamId, limit)
    local count = env.streamReadUInt8(streamId)
    if type(count) ~= "number" or count < 1 or count > limit or count % 1 ~= 0 then return nil end
    local payload = {}
    for i = 1, count do -- bound: event limit, at most 195 strings
        local value = env.streamReadString(streamId)
        if type(value) ~= "string" then return nil end
        payload[i] = value
    end
    return payload
end

-- Each registration binds incoming events to the receiving game environment.
local function register(link, name, limit, fromServer, dispatch)
    local env, class = link.env, {}
    local mt = env.Class(class, env.Event)

    function class.emptyNew()
        return env.Event.new(mt)
    end

    function class.new(payload)
        local event = class.emptyNew()
        event.payload = payload
        return event
    end

    function class:writeStream(streamId, connection)
        env.streamWriteUInt8(streamId, #self.payload)
        for i = 1, #self.payload do -- bound: five ask, 195 board or one answer string
            env.streamWriteString(streamId, self.payload[i])
        end
    end

    function class:readStream(streamId, connection)
        self.payload = readPayload(env, streamId, limit)
        self.bad = self.payload == nil
        self:run(connection)
    end

    function class:run(connection)
        if self.bad or type(connection) ~= "table" or type(connection.getIsServer) ~= "function"
            or connection:getIsServer() ~= fromServer
            or BoardEvents.role(link) ~= (fromServer and "client" or "server") then
            return logOnce(link, connection, "dropped " .. name)
        end
        dispatch(link, connection, self.payload)
    end

    env.InitEventClass(class, name)
    return class
end

function BoardEvents.reset(link)
    link.clients, link.count, link.serial = {}, 0, 0
    link.elapsed, link.poll = 0, 0
    link.logged = setmetatable({}, { __mode = "k" })
    link.mirror = Shared.mirror()
end

function BoardEvents.new(env, hooks)
    if type(env) ~= "table" then return nil, "missing env" end
    if type(env.Event) ~= "table" or type(env.Event.new) ~= "function" then return nil, "missing Event.new" end
    local names = { "Class", "InitEventClass", "streamWriteUInt8", "streamReadUInt8",
        "streamWriteString", "streamReadString" }
    for _, name in ipairs(names) do -- bound: six engine functions
        if type(env[name]) ~= "function" then return nil, "missing " .. name end
    end
    if type(hooks) ~= "table" then return nil, "missing hooks" end
    for _, name in ipairs({ "board", "received", "refused", "log" }) do -- bound: four callbacks
        if type(hooks[name]) ~= "function" then return nil, "missing hooks." .. name end
    end
    local link = { env = env, hooks = hooks }
    BoardEvents.reset(link)
    link.ask = register(link, "BullShiftBoardAskEvent", MAX_ASK, false, ask)
    link.part = register(link, "BullShiftBoardEvent", 195, true, receivePart)
    link.answer = register(link, "BullShiftBoardAnswerEvent", 1, true, receiveAnswer)
    return link
end

function BoardEvents.send(link, request)
    if BoardEvents.role(link) ~= "client" then return nil, "missing joined client" end
    local client = link.env.g_client
    if type(client.getServerConnection) ~= "function" then return nil, "missing g_client.getServerConnection" end
    -- Serialising only the array prefix would silently discard sparse or named fields.
    if type(request) ~= "table" or getmetatable(request) ~= nil or #request < 1 or #request > MAX_ASK then
        return nil, BAD
    end
    local count = 0
    for i, value in pairs(request) do -- bound: five valid slots and the first invalid key
        if type(i) ~= "number" or i < 1 or i > #request or i % 1 ~= 0 or type(value) ~= "string" then
            return nil, BAD
        end
        count = count + 1
    end
    if count ~= #request then return nil, BAD end
    local ok, connection = pcall(client.getServerConnection, client)
    if not ok then return nil, "g_client.getServerConnection failed" end
    return transmit(link, connection, link.ask.new(request))
end

function BoardEvents.hello(link)
    local mission = link.env.g_currentMission
    local id = type(mission) == "table" and mission.playerUserId
    if type(id) ~= "number" and type(id) ~= "string" then return nil, "missing g_currentMission.playerUserId" end
    return BoardEvents.send(link, { "hello", tostring(id) })
end

function BoardEvents.tick(link, seconds)
    if BoardEvents.role(link) ~= "server" or link.count == 0 then return end
    link.elapsed, link.poll = link.elapsed + seconds, link.poll + seconds
    local view = link.hooks.board()
    if not view then return nil, BAD end
    local shared = view.shared
    if link.poll >= 2 then
        link.poll = link.poll % 2
        local mission = link.env.g_currentMission
        local manager = type(mission) == "table" and mission.userManager
        if type(manager) ~= "table" or type(manager.getUserByUserId) ~= "function" then
            return nil, "missing g_currentMission.userManager.getUserByUserId"
        end
        for connection, peer in pairs(link.clients) do -- bound: MAX_CLIENTS
            if manager:getUserByUserId(peer.userId) == nil then
                local released, reason = Shared.leave(shared, peer.claimant)
                if released then
                    link.clients[connection] = nil
                    link.count = link.count - 1
                else
                    logOnce(link, connection, reason)
                end
            end
        end
    end
    if link.elapsed < 1 or link.count == 0 then return end
    link.elapsed = 0
    local revision, problem = Shared.refresh(shared)
    if not revision then return nil, problem end
    local parts, reason
    for connection, peer in pairs(link.clients) do -- bound: MAX_CLIENTS
        if shared.revision > peer.revision then
            if not parts then
                parts, reason = Shared.parts(shared)
                if not parts then return nil, reason end
            end
            sendParts(link, connection, peer, parts)
        end
    end
end

BullShiftBoardEvents = BoardEvents
return BoardEvents

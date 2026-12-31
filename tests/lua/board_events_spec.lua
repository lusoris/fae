-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Loop back registered events through byte counts and string queues, without game globals.
dofile(arg[1])
local Board = dofile(arg[2])
local Receipts = dofile(arg[3])
local Save = dofile(arg[4])
local Shared = dofile(arg[5])
local View = dofile(arg[6])
local Events = dofile(arg[7])
local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, equal, refused = Spec.case, Spec.expectEqual, Spec.expectRefused
local ASK, PART, ANSWER = "BullShiftBoardAskEvent", "BullShiftBoardEvent", "BullShiftBoardAnswerEvent"
local BAD, empty = "bullshift_shared_bad", assert(Receipts.new("bullshift"))

local function read(queue)
    queue.reads = (queue.reads or 0) + 1
    return table.remove(queue, 1)
end

local function endpoint()
    local node = { classes = {}, logs = {}, refusals = {}, received = 0, parts = 0, answers = {} }
    node.env = {
        Class = function(class, base)
            equal(base, node.env.Event, "base")
            return { __index = class }
        end,
        Event = { new = function(mt) return setmetatable({}, mt) end },
        InitEventClass = function(class, name)
            assert(not node.classes[name], "duplicate registration")
            node.classes[name], class.name = class, name
        end,
        streamWriteUInt8 = function(queue, n)
            assert(n >= 0 and n <= 255 and n % 1 == 0)
            queue[#queue + 1] = n
        end,
        streamWriteString = function(queue, value)
            equal(type(value), "string", "wire value")
            queue[#queue + 1] = value
        end,
        streamReadUInt8 = read, streamReadString = read,
    }
    node.hooks = {
        log = function(text) node.logs[#node.logs + 1] = assert(text) end,
        board = function() return node.view end,
        refused = function(key) node.refusals[#node.refusals + 1] = key end,
        received = function(board)
            node.received = node.received + 1
            node.board = board
        end,
    }
    return node
end

local function world(count)
    local server, users = endpoint(), {}
    server.view = assert(View.new(Board.new()))
    for i = 1, count or 2 do -- bound: Board.MAX_JOBS
        assert(Board.add(server.view.board, { id = "job-" .. i, cargo = "Wheat", quantity = i,
            source = "Farm", destination = "Mill" }))
    end
    server.env.g_server = {}
    server.env.g_currentMission = { userManager = { getUserByUserId = function(_, id) return users[id] end } }
    server.link = assert(Events.new(server.env, server.hooks))
    return { server = server, users = users, queue = {}, view = server.view }
end

-- Queue replies too. No nested send calls or shared event objects between nodes.
local function enqueue(w, target, incoming, event, outgoing)
    local stream = {}
    event:writeStream(stream, outgoing)
    equal(stream[1], #stream - 1, "wire count")
    w.queue[#w.queue + 1] = { target = target, connection = incoming, name = event.name, stream = stream }
end

local function drain(w)
    for _ = 1, 256 do -- bound: two boards of at most 117 parts plus requests and answers
        local packet = table.remove(w.queue, 1)
        if not packet then return end
        local node, stream = packet.target, packet.stream
        if packet.name == PART then node.parts = node.parts + 1 end
        if packet.name == ANSWER then node.answers[#node.answers + 1] = stream[2] end
        local event = assert(node.classes[packet.name]).emptyNew()
        event:readStream(stream, packet.connection)
        equal(#stream, 0, "consumed")
    end
    error("loopback did not drain")
end

local function client(w, id)
    local node = endpoint()
    w.users[id] = {}
    node.up = { getIsServer = function() return true end }
    node.down = { getIsServer = function() return false end }
    function node.up:sendEvent(event) enqueue(w, w.server, node.down, event, self) end
    function node.down:sendEvent(event) enqueue(w, node, node.up, event, self) end
    node.env.g_client = { getServerConnection = function() return node.up end }
    node.env.g_currentMission = { playerUserId = id }
    node.link = assert(Events.new(node.env, node.hooks))
    return node
end

local function join(w, id)
    local node = client(w, id)
    assert(Events.hello(node.link))
    drain(w)
    return node
end

local function claim(w, node, index)
    local job = assert(Board.get(node.board or w.view.board, "job-" .. index))
    assert(Events.send(node.link, assert(Shared.request(job, "claim"))))
    drain(w)
    return assert(Board.get(w.view.board, job.id))
end

local function tick(w, seconds)
    Events.tick(w.server.link, seconds)
    drain(w)
end

local function matches(w, node)
    assert(node.board and node.board ~= w.view.board)
    assert(Save.matches(w.view.board, node.board, empty, empty))
end

case("VS08 two hellos and a claim race converge on the first connection", function()
    local w = world()
    local a, b = join(w, 91), join(w, 72)
    matches(w, a)
    matches(w, b)
    local job = claim(w, a, 1)
    claim(w, b, 1)
    equal(job.claimant, "player:1", "first connection")
    equal(job.claimEpoch, 1, "one grant")
    equal(a.answers[1], "", "done")
    equal(#a.refusals, 0, "winner")
    equal(b.refusals[1], "bullshift_shared_taken", "loser")
    equal(a.board.order[1].state, "open", "wait for tick")
    tick(w, 1)
    matches(w, a)
    matches(w, b)
end)

case("a joined view waits for server snapshots through the full job lifecycle", function()
    local w = world(0)
    local a = client(w, 6)
    local view = assert(View.new(Board.new()))
    view.send = function(request) return Events.send(a.link, request) end
    a.hooks.received = function(board) assert(View.show(view, board)) end
    assert(Events.hello(a.link))
    drain(w)
    assert(View.startAdd(view))
    for _, value in ipairs({ "Wheat", "2", "Farm", "Mill" }) do -- bound: four fields
        assert(View.answer(view, value))
    end
    drain(w)
    equal(#assert(Board.list(view.board)), 0, "client awaits update")
    equal(#assert(Board.list(w.view.board)), 1, "added on server")
    tick(w, 1)
    local states = { "claimed", "open", "claimed", "active", "finished" }
    for i, state in ipairs(states) do -- bound: five job transitions
        local action = i == 2 and View.release or View.act
        local old = Board.get(view.board, "job-1").state
        assert(action(view))
        drain(w)
        equal(Board.get(view.board, "job-1").state, old, "pending")
        tick(w, 1)
        equal(Board.get(view.board, "job-1").state, state, "published")
    end
    equal(View.clear(view), 0, "no local removal")
    drain(w)
    tick(w, 1)
    equal(#assert(Board.list(view.board)), 0, "cleared")
    equal(#a.refusals, 0, "all accepted")
    assert(Save.matches(w.view.board, view.board, empty, empty))
end)

case("a request before hello is refused", function()
    local w = world()
    local a = client(w, 12)
    equal(claim(w, a, 1).state, "open", "no grant")
    equal(a.refusals[1], BAD, "no hello")
    equal(w.view.shared.revision, 1, "no change")
end)

case("repeat hello resends every part under the same claimant", function()
    local w = world(20)
    local a = join(w, 11)
    local parts = a.parts
    assert(parts > 1)
    local first = claim(w, a, 1)
    assert(Events.hello(a.link))
    drain(w)
    equal(a.parts, 2 * parts, "all parts again")
    matches(w, a)
    equal(claim(w, a, 2).claimant, first.claimant, "same player")
end)

case("a departed user releases only that connection's jobs and loses access", function()
    local w = world()
    local a, b = join(w, 41), join(w, 42)
    local first, second = claim(w, a, 1), claim(w, b, 2)
    w.users[41] = nil
    tick(w, 1.5)
    equal(first.state, "claimed", "before poll")
    tick(w, 0.5)
    equal(first.state, "open", "handed back")
    equal(second.claimant, "player:2", "other stays")
    claim(w, a, 1)
    equal(a.refusals[1], BAD, "forgotten")
    tick(w, 1)
    matches(w, b)
end)

case("equal user ids still mean two claimants and two releases", function()
    local w = world()
    local a, b = join(w, 9), join(w, 9)
    local first, second = claim(w, a, 1), claim(w, b, 2)
    equal(first.claimant, "player:1", "first")
    equal(second.claimant, "player:2", "second")
    w.users[9] = nil
    tick(w, 2)
    equal(first.state, "open", "first gone")
    equal(second.state, "open", "second gone")
    equal(w.view.shared.revision, 5, "two leaves")
end)

case("the sixty fifth connection waits for a slot and gets a fresh claimant", function()
    local w = world()
    local first = join(w, 1)
    for i = 2, 64 do -- bound: 63 more clients
        matches(w, join(w, i))
    end
    assert(Events.hello(first.link))
    drain(w)
    equal(first.parts, 2, "repeat at capacity")
    local extra = join(w, 65)
    equal(extra.board, nil, "full")
    equal(extra.refusals[1], BAD, "limit")
    w.users[1] = nil
    tick(w, 2)
    assert(Events.hello(extra.link))
    drain(w)
    equal(claim(w, extra, 1).claimant, "player:65", "never recycle")
end)

case("a claimant smuggled into a request is refused", function()
    local w = world()
    local a = join(w, 19)
    assert(Events.send(a.link, { "claim", "job-1", "open", "0", "player:77" }))
    drain(w)
    equal(a.refusals[1], BAD, "extra string")
    equal(w.view.shared.revision, 1, "unchanged")
    matches(w, a)
end)

case("a late join receives all 256 jobs once", function()
    local w = world(Board.MAX_JOBS)
    local a = join(w, 14)
    claim(w, a, Board.MAX_JOBS)
    tick(w, 1)
    local b = join(w, 15)
    equal(b.received, 1, "one publication")
    equal(b.parts, #assert(Shared.parts(w.view.shared)), "all parts")
    equal(#assert(Board.list(b.board)), 256, "full board")
    matches(w, b)
end)

case("tick only refreshes a joined board at the send interval", function()
    local w = world()
    tick(w, 2)
    assert(Board.claim(w.view.board, "job-1", "player"))
    tick(w, 1)
    equal(w.view.shared.revision, 1, "no clients")
    local a = join(w, 11)
    matches(w, a)
    tick(w, 1)
    assert(Board.start(w.view.board, "job-1", "player", 1))
    tick(w, 0.75)
    equal(w.view.shared.revision, 1, "too early")
    tick(w, 0.25)
    equal(w.view.shared.revision, 2, "external change")
    equal(a.received, 2, "published")
    matches(w, a)
    tick(w, 1)
    equal(a.received, 2, "unchanged")
end)

case("reset drops connections timers and the client mirror without registering again", function()
    local w = world()
    local a = join(w, 11)
    tick(w, 0.5)
    local link = w.server.link
    Events.reset(link)
    equal(next(link.clients), nil, "clients")
    equal(link.count, 0, "count")
    equal(link.elapsed, 0, "elapsed")
    equal(link.poll, 0, "poll")
    Events.reset(a.link)
    equal(a.link.mirror.board, nil, "no old board")
    equal(a.link.mirror.revision, 0, "new career")
    assert(Events.hello(a.link))
    drain(w)
    equal(a.received, 2, "same revision accepted again")
    equal(claim(w, a, 1).claimant, "player:1", "first claimant")
end)

case("tick remembers the sent revision and sends a touch", function()
    local w = world()
    local a = join(w, 11)
    tick(w, 1)
    equal(a.parts, 1, "no initial repeat")
    assert(Shared.touch(w.view.shared))
    tick(w, 1)
    equal(a.parts, 2, "touch")
    tick(w, 2)
    equal(a.parts, 2, "no change")
end)

case("tick batches two changes within a second", function()
    local w = world()
    local a = join(w, 7)
    assert(View.act(w.view))
    tick(w, 0.25)
    equal(a.parts, 1, "too early")
    assert(View.act(w.view))
    tick(w, 0.75)
    equal(a.parts, 2, "one update")
    matches(w, a)
    assert(View.release(w.view))
    tick(w, 0.75)
    equal(a.parts, 2, "next interval")
    tick(w, 0.25)
    equal(a.parts, 3, "new second")
end)

case("one raising connection does not block the other and can recover", function()
    local w = world(10)
    local a, b = join(w, 1), join(w, 2)
    local send = a.down.sendEvent
    a.down.sendEvent = function() error("gone") end
    assert(View.act(w.view))
    tick(w, 1)
    equal(#w.server.logs, 1, "one line")
    matches(w, b)
    equal(a.received, 1, "failed update")
    a.down.sendEvent = send
    tick(w, 1)
    matches(w, a)
    equal(b.parts, 2 * #Shared.parts(w.view.shared), "healthy client not retried")
end)

case("a failed first part on hello is retried without losing the connection", function()
    local w = world(20)
    local a = client(w, 6)
    local send = a.down.sendEvent
    a.down.sendEvent = function() error("unavailable") end
    assert(Events.hello(a.link))
    drain(w)
    equal(#w.server.logs, 1, "failed join logged")
    equal(a.received, 0, "no partial board")
    a.down.sendEvent = send
    tick(w, 1)
    matches(w, a)
    equal(claim(w, a, 1).claimant, "player:1", "same peer after retry")
end)

case("missing connection methods drop requests before applying them", function()
    local w = world()
    local a, b = join(w, 1), join(w, 2)
    a.down.sendEvent, b.down.getIsServer = nil, nil
    equal(claim(w, a, 1).state, "open", "no reply path")
    equal(claim(w, b, 2).state, "open", "no direction")
    equal(#w.server.logs, 2, "both missing methods diagnosed")
    equal(w.view.shared.revision, 1, "no changes")
end)

case("oversized counts stop after the byte for each class", function()
    local w = world()
    local a = join(w, 1)
    for name, count in pairs({ [ASK] = 6, [PART] = 196, [ANSWER] = 2 }) do -- bound: three events
        local node = name == ASK and w.server or a
        local stream = { count, "unread" }
        local event = node.classes[name].emptyNew()
        event:readStream(stream, name == ASK and a.down or a.up)
        equal(stream.reads, 1, name)
        equal(stream[1], "unread", "body untouched")
        equal(event.bad, true, "marked")
    end
    equal(#w.server.logs, 1, "bad ask")
    equal(#a.logs, 1, "bad replies")
    equal(#w.queue, 0, "no response")
    matches(w, a)
end)

case("truncated values and wrong kinds do not change either board", function()
    local w = world()
    local a = join(w, 12)
    local bad = { {}, { 0 }, { "1" }, { 1, false }, { 2, "clear" }, { 1, "bogus" }, { 2, "hello", "" } }
    for _, stream in ipairs(bad) do -- bound: seven malformed asks
        w.server.classes[ASK].emptyNew():readStream(stream, a.down)
    end
    drain(w)
    a.classes[ANSWER].emptyNew():readStream({ 1 }, a.up)
    a.classes[ANSWER].emptyNew():readStream({ 1, "wrong" }, a.up)
    a.classes[PART].emptyNew():readStream({ 6, "2", "1", "1", "path", "float", "1" }, a.up)
    a.classes[PART].emptyNew():readStream({ 6, "2" }, a.up)
    equal(a.received, 1, "no new board")
    equal(#a.refusals, 2, "only invalid request and hello answered")
    equal(a.refusals[1], BAD, "wrong kind")
    equal(a.refusals[2], BAD, "invalid hello")
    equal(w.view.shared.revision, 1, "unchanged")
    matches(w, a)
end)

case("bad input logs once per connection even before hello", function()
    local w = world()
    local a, b = client(w, 1), client(w, 2)
    for _ = 1, 3 do -- bound: three repeats
        w.server.classes[ASK].emptyNew():readStream({ 99 }, a.down)
        w.server.classes[ASK].emptyNew():readStream({ 1 }, b.down)
    end
    equal(#w.server.logs, 2, "one per connection")
end)

case("wrong direction drops ask board and answer before dispatch", function()
    local w = world()
    local a, b = client(w, 1), client(w, 2)
    local part = assert(Shared.parts(w.view.shared))[1]
    local stream = { #part, unpack(part) }
    w.server.classes[PART].emptyNew():readStream(stream, a.down)
    w.server.classes[ANSWER].emptyNew():readStream({ 1, BAD }, b.down)
    a.classes[ASK].emptyNew():readStream({ 2, "hello", "1" }, a.up)
    equal(#w.server.logs, 2, "dropped board and answer")
    equal(#a.logs, 1, "dropped ask")
    equal(#w.queue, 0, "no send")
    equal(w.server.received, 0, "no server mirror")
    equal(#w.server.refusals, 0, "no server refusal")
    a.classes[ANSWER].emptyNew():readStream({ 1, BAD }, a.down)
    equal(#a.refusals, 0, "client cannot answer another client")
    w.server.classes[ASK].emptyNew():readStream({ 2, "hello", "2" }, b.up)
    equal(#w.queue, 0, "server cannot ask itself")
end)

case("new names every missing registration stream or hook dependency", function()
    equal(BullShiftBoardEvents, Events, "global")
    refused("env", Events.new(nil, {}))
    local names = { "Class", "Event", "InitEventClass", "streamWriteUInt8", "streamReadUInt8",
        "streamWriteString", "streamReadString" }
    for _, name in ipairs(names) do -- bound: seven engine names
        local node = endpoint()
        node.env[name] = nil
        refused(name, Events.new(node.env, node.hooks))
        equal(next(node.classes), nil, "no partial class registration")
    end
    local node = endpoint()
    node.env.Event.new = nil
    refused("Event.new", Events.new(node.env, node.hooks))
    refused("hooks", Events.new(endpoint().env, nil))
    for _, name in ipairs({ "board", "received", "refused", "log" }) do -- bound: four hooks
        node = endpoint()
        node.hooks[name] = false
        refused(name, Events.new(node.env, node.hooks))
    end
end)

case("role and mission follow the current environment and missing methods fail closed", function()
    local w = world()
    local a = client(w, 33)
    equal(Events.role(a.link), "client", "joined")
    a.env.g_server = {}
    equal(Events.role(a.link), "server", "host")
    refused("client", Events.hello(a.link))
    a.env.g_server, a.env.g_client = nil, nil
    equal(Events.role(a.link), nil, "detached")
    a.env.g_client = {}
    refused("getServerConnection", Events.send(a.link, { "clear" }))
    a.env.g_client.getServerConnection = function() error("offline") end
    refused("getServerConnection", Events.send(a.link, { "clear" }))
    a.env.g_client.getServerConnection = function() return {} end
    refused("sendEvent", Events.send(a.link, { "clear" }))
    a.env.g_client.getServerConnection = function() return a.up end
    a.env.g_currentMission = {}
    refused("playerUserId", Events.hello(a.link))
    a.env.g_currentMission = { playerUserId = 44 }
    w.users[44] = {}
    assert(Events.hello(a.link))
    drain(w)
    local job = claim(w, a, 1)
    w.server.env.g_currentMission = { userManager = {} }
    refused("getUserByUserId", Events.tick(w.server.link, 2))
    equal(job.state, "claimed", "missing lookup is not departure")
    w.server.env.g_currentMission = { userManager = { getUserByUserId = function(_, id)
        equal(id, 44, "new mission id")
        return nil
    end } }
    tick(w, 2)
    equal(job.state, "open", "new lookup")
end)

case("send refuses nonarrays instead of dropping hidden claimant fields", function()
    local w = world()
    local a = client(w, 1)
    local invalid = { false, {}, { "clear", claimant = "player:1" }, { "add", 1 }, { "a", "b", "c", "d", "e", "f" } }
    for _, request in ipairs(invalid) do -- bound: five invalid arrays
        refused(BAD, Events.send(a.link, request))
    end
    equal(#w.queue, 0, "no malformed send")
    a.up.sendEvent = function() return false end
    refused("sendEvent", Events.send(a.link, { "clear" }))
    a.up.sendEvent = function() error("offline") end
    refused("sendEvent", Events.send(a.link, { "clear" }))
end)

Spec.run()
